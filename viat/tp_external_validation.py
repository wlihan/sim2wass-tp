"""Frozen ridge vs RBF-kernel validation on the tpval20_20261118 batch."""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections import defaultdict
from pathlib import Path

import numpy as np

from .tp_error_anatomy import _read_csv, _write_csv
from .tp_nonlinear_comparison import (
    _fit_spec,
    _group_indices,
    _group_metric,
    _predict_spec,
    load_data,
    paired_bootstrap_abs_difference,
    select_model,
)


def load_validation_data(
    audit_runs_path: Path,
    audit_groups_path: Path,
    sequence_length: int = 60,
) -> dict[str, object]:
    group_rows_meta = {
        row["group_id"]: row
        for row in _read_csv(audit_groups_path)
        if row["group_id"] and row["candidate"].lower() == "true"
    }
    runs = [
        row for row in _read_csv(audit_runs_path)
        if row["group_id"] in group_rows_meta
        and row["status"] == "usable"
    ]
    X_temporal = []
    X_scale = []
    truth = []
    hs = []
    groups = []
    recorded = {}
    for run in runs:
        root = Path(run["path"])
        temporal = np.load(
            root / "cache"
            / f"temporal_cam0_s192_T{sequence_length}_S32_c00000.npy"
        ).astype(np.float32)
        scale = np.load(
            root / "cache"
            / f"scale_v2_s192_T{sequence_length}_S32_crop_top0.npy"
        ).astype(np.float32)
        if (
            temporal.shape[1] != 273
            or scale.shape[1] != 37
            or len(temporal) != len(scale)
        ):
            raise ValueError(f"{run['name']}: invalid feature caches")
        labels = json.loads(
            (root / "truth" / "labels.json").read_text(encoding="utf-8"))
        tp = float(labels["tp_s"])
        hs_value = float(labels["hs_m"])
        params = json.loads(
            (root / "params.json").read_text(encoding="utf-8"))
        group = run["group_id"]
        recorded[group] = str(
            params.get("_recorded_at", "") or run["name"])
        X_temporal.append(temporal)
        X_scale.append(scale)
        truth.extend([tp] * len(temporal))
        hs.extend([hs_value] * len(temporal))
        groups.extend([group] * len(temporal))
    X = np.concatenate([
        np.concatenate(X_temporal, axis=0),
        np.concatenate(X_scale, axis=0),
    ], axis=1)
    truth_array = np.asarray(truth, dtype=np.float64)
    hs_array = np.asarray(hs, dtype=np.float64)
    group_array = np.asarray(groups, dtype=object)
    group_rows = {
        str(group): np.flatnonzero(group_array == group)
        for group in np.unique(group_array)
    }
    group_tp = {
        group: float(np.mean(truth_array[rows]))
        for group, rows in group_rows.items()
    }
    group_hs = {
        group: float(np.mean(hs_array[rows]))
        for group, rows in group_rows.items()
    }
    keep = {
        group for group in group_rows
        if 3.0 <= group_tp[group] <= 10.0
        and 0.3 <= group_hs[group] <= 3.0
    }
    group_rows = {
        group: rows for group, rows in group_rows.items() if group in keep
    }
    return {
        "X": X,
        "truth": truth_array,
        "hs": hs_array,
        "group_rows": group_rows,
        "group_tp": {group: group_tp[group] for group in keep},
        "group_hs": {group: group_hs[group] for group in keep},
        "recorded": recorded,
        "run_count": len(runs),
        "group_count": len(keep),
    }


def _predictions_for_model(
    name: str,
    spec,
    model,
    X: np.ndarray,
    group_rows: dict[str, np.ndarray],
    truth: np.ndarray,
) -> list[dict[str, object]]:
    rows = []
    for group, indices in sorted(group_rows.items()):
        pred = _predict_spec(spec, model, X[indices])
        tp_truth = float(np.mean(truth[indices]))
        tp_pred = float(np.mean(pred))
        rows.append({
            "model": name,
            "group": group,
            "tp_truth": tp_truth,
            "tp_pred": tp_pred,
            "error": tp_pred - tp_truth,
        })
    return rows


def _metrics(rows: list[dict[str, object]], min_tp: float) -> dict[str, float | int]:
    selected = [
        row for row in rows if float(row["tp_truth"]) >= min_tp
    ]
    target = [float(row["tp_truth"]) for row in selected]
    output = [float(row["tp_pred"]) for row in selected]
    group_names = [f"g{i}" for i in range(len(selected))]
    return _group_metric(
        group_names,
        {f"g{i}": np.asarray([i]) for i in range(len(selected))},
        np.asarray(target),
        np.asarray(output),
    )


def _persistence_rows(
    validation: dict[str, object],
    development: dict[str, object],
) -> list[dict[str, object]]:
    val_groups = sorted(
        validation["group_rows"],
        key=lambda group: validation["recorded"][group],
    )
    dev_groups = sorted(
        development["group_rows"],
        key=lambda group: development.get("recorded", {}).get(group, ""),
    )
    previous = (
        float(development["group_tp"][dev_groups[-1]])
        if dev_groups else float(np.mean(
            [validation["group_tp"][group] for group in val_groups]))
    )
    rows = []
    for group in val_groups:
        truth = float(validation["group_tp"][group])
        rows.append({
            "model": "persistence",
            "group": group,
            "tp_truth": truth,
            "tp_pred": previous,
            "error": previous - truth,
        })
        previous = truth
    return rows


def feature_shift(
    development: dict[str, object],
    validation: dict[str, object],
) -> tuple[dict[str, float | int], list[dict[str, object]]]:
    dev_rows = sorted(development["group_rows"])
    val_rows = sorted(validation["group_rows"])
    dev_group_features = np.asarray([
        np.mean(development["X"][development["group_rows"][group]], axis=0)
        for group in dev_rows
    ])
    val_group_features = np.asarray([
        np.mean(validation["X"][validation["group_rows"][group]], axis=0)
        for group in val_rows
    ])
    dev_mean = dev_group_features.mean(axis=0)
    dev_std = dev_group_features.std(axis=0)
    dev_std[dev_std < 1e-8] = 1.0
    dev_z = (dev_group_features - dev_mean) / dev_std
    val_z = (val_group_features - dev_mean) / dev_std
    smd = val_z.mean(axis=0)

    dev_tp = np.asarray([
        float(development["group_tp"][group]) for group in dev_rows
    ])
    val_tp = np.asarray([
        float(validation["group_tp"][group]) for group in val_rows
    ])
    dev_hs = np.asarray([
        float(np.mean(development["hs"][development["group_rows"][group]]))
        for group in dev_rows
    ])
    val_hs = np.asarray([
        float(validation["group_hs"][group]) for group in val_rows
    ])

    # Raw feature SMD mixes a genuine rendering/version shift with different
    # wave-state sampling. Repeat nearest-neighbour distances inside matched
    # Tp/Hs neighbourhoods to test whether physical-condition differences
    # explain all of the raw shift.
    tp_tolerance = 0.5
    hs_tolerance = 0.5
    dev_physical_match = (
        (np.abs(dev_tp[:, None] - dev_tp[None, :]) <= tp_tolerance)
        & (np.abs(dev_hs[:, None] - dev_hs[None, :]) <= hs_tolerance)
    )
    np.fill_diagonal(dev_physical_match, False)
    val_physical_match = (
        (np.abs(val_tp[:, None] - dev_tp[None, :]) <= tp_tolerance)
        & (np.abs(val_hs[:, None] - dev_hs[None, :]) <= hs_tolerance)
    )
    feature_distance_dev = np.linalg.norm(
        dev_z[:, None, :] - dev_z[None, :, :], axis=2)
    feature_distance_val = np.linalg.norm(
        val_z[:, None, :] - dev_z[None, :, :], axis=2)
    conditional_dev_distances = [
        float(feature_distance_dev[index][mask].min())
        for index, mask in enumerate(dev_physical_match)
        if mask.any()
    ]
    conditional_val_by_group = {}
    for index, mask in enumerate(val_physical_match):
        if mask.any():
            conditional_val_by_group[val_rows[index]] = float(
                feature_distance_val[index][mask].min()
            )
    conditional_val_distances = list(
        conditional_val_by_group.values())

    dev_distances = []
    for index in range(len(dev_z)):
        distance = np.linalg.norm(
            dev_z - dev_z[index][None, :], axis=1)
        distance[index] = np.inf
        dev_distances.append(float(distance.min()))
    val_distances = np.min(
        np.linalg.norm(
            val_z[:, None, :] - dev_z[None, :, :], axis=2),
        axis=1,
    )
    summary = {
        "n_features": int(dev_group_features.shape[1]),
        "fraction_abs_smd_gt_0p5": float(np.mean(np.abs(smd) > 0.5)),
        "fraction_abs_smd_gt_1": float(np.mean(np.abs(smd) > 1.0)),
        "p95_abs_smd": float(np.percentile(np.abs(smd), 95)),
        "max_abs_smd": float(np.max(np.abs(smd))),
        "dev_nearest_neighbor_median": float(np.median(dev_distances)),
        "val_to_dev_nearest_median": float(np.median(val_distances)),
        "nearest_distance_ratio": (
            float(np.median(val_distances) / max(
                np.median(dev_distances), 1e-12))
        ),
        "tp_standardized_mean_difference": float(
            (val_tp.mean() - dev_tp.mean()) / max(dev_tp.std(), 1e-12)
        ),
        "hs_standardized_mean_difference": float(
            (val_hs.mean() - dev_hs.mean()) / max(dev_hs.std(), 1e-12)
        ),
        "conditional_nearest_tp_tolerance_s": tp_tolerance,
        "conditional_nearest_hs_tolerance_m": hs_tolerance,
        "conditional_validation_groups_with_match": len(
            conditional_val_distances
        ),
        "conditional_dev_nearest_neighbor_median": (
            float(np.median(conditional_dev_distances))
            if conditional_dev_distances else float("nan")
        ),
        "conditional_val_to_dev_nearest_median": (
            float(np.median(conditional_val_distances))
            if conditional_val_distances else float("nan")
        ),
        "conditional_nearest_distance_ratio": (
            float(
                np.median(conditional_val_distances)
                / max(np.median(conditional_dev_distances), 1e-12)
            )
            if conditional_dev_distances and conditional_val_distances
            else float("nan")
        ),
    }
    feature_rows = [
        {
            "feature_index": index,
            "dev_mean": float(dev_mean[index]),
            "dev_std": float(dev_std[index]),
            "validation_mean": float(val_group_features[:, index].mean()),
            "standardized_mean_difference": float(smd[index]),
        }
        for index in range(dev_group_features.shape[1])
    ]
    return summary, feature_rows


def _report(
    development: dict[str, object],
    validation: dict[str, object],
    selected: dict[str, tuple],
    prediction_rows: list[dict[str, object]],
    shift: dict[str, float | int],
) -> str:
    models = ("ridge", "kernel_rbf", "persistence")
    summary = {
        model: {
            "all": _metrics([
                row for row in prediction_rows if row["model"] == model
            ], 0.0),
            "long": _metrics([
                row for row in prediction_rows if row["model"] == model
            ], 7.5),
        }
        for model in models
    }
    kernel_diff = paired_bootstrap_abs_difference(
        prediction_rows, "kernel_rbf", seed=20261118)
    lines = [
        "# T006: 独立波浪组验证",
        "",
        "日期：2026-11-18",
        "",
        "## 数据",
        "",
        f"- Development：{development['group_count']} 个已有核心组。",
        f"- Validation：{validation['group_count']} 个全新波浪组、"
        f"{validation['run_count']} 个 run。",
        "- Validation 的真实 Tp 范围为 "
        f"{min(validation['group_tp'].values()):.2f}–"
        f"{max(validation['group_tp'].values()):.2f} s，"
        f"其中 Tp>=7.5 s 有 "
        f"{sum(x >= 7.5 for x in validation['group_tp'].values())} 组。",
        "- 模型与超参数只使用 development 组选择；validation 标签只计算最终指标。",
        "",
        "## 选定配置",
        "",
    ]
    for model, (spec, cv_mae) in selected.items():
        lines.append(
            f"- {model}: `{json.dumps(spec.params, sort_keys=True)}`，"
            f"development group-CV MAE `{cv_mae:.3f} s`。")
    lines += [
        "",
        "## Overall",
        "",
        "| model | n | MAE | RMSE | MAPE | R2 | Bias | <=0.5 s | <=10% |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for model in models:
        row = summary[model]["all"]
        lines.append(
            f"| {model} | {row['n']} | {row['mae']:.3f} | "
            f"{row['rmse']:.3f} | {row['mape']:.1%} | {row['r2']:.3f} | "
            f"{row['bias']:+.3f} | {row['within_0p5s']:.1%} | "
            f"{row['within_10pct']:.1%} |")
    lines += [
        "",
        "## Tp>=7.5 s",
        "",
        "| model | n | MAE | RMSE | MAPE | R2 | Bias | <=0.5 s | <=10% |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for model in models:
        row = summary[model]["long"]
        lines.append(
            f"| {model} | {row['n']} | {row['mae']:.3f} | "
            f"{row['rmse']:.3f} | {row['mape']:.1%} | {row['r2']:.3f} | "
            f"{row['bias']:+.3f} | {row['within_0p5s']:.1%} | "
            f"{row['within_10pct']:.1%} |")
    lines += [
        "",
        "## Kernel RBF vs ridge",
        "",
        f"- 配对组 bootstrap：ridge MAE − kernel MAE = "
        f"`{kernel_diff['mean_reference_minus_candidate']:+.3f} s`，"
        f"95% CI `[{kernel_diff['ci_low']:+.3f}, "
        f"{kernel_diff['ci_high']:+.3f}]`。",
        f"- Kernel 在 {kernel_diff['candidate_wins']} / "
        f"{kernel_diff['n_groups']} 个独立组上误差更低。",
        "",
        "## 判断",
        "",
    ]
    ridge_long = summary["ridge"]["long"]["mae"]
    kernel_long = summary["kernel_rbf"]["long"]["mae"]
    ridge_all = summary["ridge"]["all"]["mae"]
    kernel_all = summary["kernel_rbf"]["all"]["mae"]
    hit_drop = (
        summary["kernel_rbf"]["all"]["within_0p5s"]
        - summary["ridge"]["all"]["within_0p5s"]
    )
    relative_passed = (
        kernel_all <= ridge_all
        and kernel_long <= ridge_long
        and hit_drop >= -0.05
        and kernel_diff["ci_low"] > 0.0
    )
    project_target = (
        kernel_all <= 0.5
        and summary["kernel_rbf"]["all"]["mape"] <= 0.10
        and summary["kernel_rbf"]["all"]["r2"] >= 0.80
    )
    beats_persistence = (
        kernel_all <= summary["persistence"]["all"]["mae"]
        and kernel_long <= summary["persistence"]["long"]["mae"]
    )
    promoted = relative_passed and project_target and beats_persistence
    if relative_passed:
        lines.append(
            "Kernel RBF 相对 ridge 的独立验证改善成立，配对 bootstrap 区间不跨零。")
    else:
        lines.append(
            "Kernel RBF 没有通过相对 ridge 的独立验证门槛。")
    if not project_target:
        lines.append(
            "但 Kernel RBF 的绝对 MAE/MAPE/R2 仍未达到项目验收目标。")
    if not beats_persistence:
        lines.append(
            "Kernel RBF 的长周期或总体表现没有同时超过 persistence。")
    if promoted:
        lines.append(
            "最终判定：Kernel RBF 可以作为新的 canonical 候选。")
    else:
        lines.append(
            "最终判定：Kernel RBF 不能替换 canonical ridge；只能保留为“相对 ridge "
            "有改善但绝对性能不足”的研究结论。")
    lines += [
        "",
        "## 特征域检查",
        "",
        f"- `|SMD|>0.5` 的特征比例："
        f"`{shift['fraction_abs_smd_gt_0p5']:.1%}`；"
        f"`|SMD|>1`：`{shift['fraction_abs_smd_gt_1']:.1%}`。",
        f"- 特征 SMD 的 95 分位：`{shift['p95_abs_smd']:.2f}`。",
        f"- Development 最近邻距离中位数："
        f"`{shift['dev_nearest_neighbor_median']:.2f}`；"
        f"Validation 到 Development 的最近邻中位数："
        f"`{shift['val_to_dev_nearest_median']:.2f}`；"
        f"比值 `{shift['nearest_distance_ratio']:.2f}`。",
        f"- 波浪参数分布：Tp 的标准化均值差为 "
        f"`{shift['tp_standardized_mean_difference']:+.2f}`，Hs 为 "
        f"`{shift['hs_standardized_mean_difference']:+.2f}`，因此原始特征 "
        "SMD 同时包含物理条件分布差异。",
        "- 把最近邻候选限制在 "
        f"`|dTp|<= {shift['conditional_nearest_tp_tolerance_s']:.2f} s`、"
        f"`|dHs|<= {shift['conditional_nearest_hs_tolerance_m']:.2f} m` 后，"
        f"{shift['conditional_validation_groups_with_match']} / "
        f"{validation['group_count']} 个验证组有匹配候选；条件最近邻距离比值为 "
        f"`{shift['conditional_nearest_distance_ratio']:.2f}`。",
        f"- 因此，原始 `{shift['nearest_distance_ratio']:.2f}x` 距离部分受"
        "验证集偏长的 Tp 分布混杂，但物理条件"
        "匹配后残余特征差异仍然存在。现有证据仍不能把误差直接归因于仿真"
        "版本；要分离版本与波浪种子效应，需要复用开发集参数在当前构建上重录。",
        "",
    ]
    lines += [
        "",
        "证据：",
        "",
        "- `reports/tp_external_validation_tpval20_20261118_predictions.csv`",
        "- `reports/tp_external_validation_tpval20_20261118.csv`",
        "- `reports/tp_external_feature_shift_tpval20_20261118.csv`",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, default=Path("reports"))
    parser.add_argument(
        "--development-audit-runs",
        type=Path,
        default=Path("reports/data_audit_runs.csv"),
    )
    parser.add_argument(
        "--development-groups",
        type=Path,
        default=Path("reports/data_audit_groups.csv"),
    )
    parser.add_argument(
        "--validation-audit-runs",
        type=Path,
        default=Path("reports/tpval_audit_20261118_runs.csv"),
    )
    parser.add_argument(
        "--validation-groups",
        type=Path,
        default=Path("reports/tpval_audit_20261118_groups.csv"),
    )
    parser.add_argument(
        "--metrics-output",
        type=Path,
        default=Path("reports/tp_external_validation_20261118.csv"),
    )
    parser.add_argument(
        "--predictions-output",
        type=Path,
        default=Path("reports/tp_external_validation_20261118_predictions.csv"),
    )
    parser.add_argument(
        "--report-output",
        type=Path,
        default=Path("reports/tp_external_validation_20261118.md"),
    )
    parser.add_argument(
        "--feature-shift-output",
        type=Path,
        default=Path("reports/tp_external_feature_shift_tpval20_20261118.csv"),
    )
    parser.add_argument("--seed", type=int, default=20261118)
    args = parser.parse_args(argv)

    development = load_data(
        args.development_audit_runs, args.development_groups)
    validation = load_validation_data(
        args.validation_audit_runs, args.validation_groups)
    development_groups = sorted(development["group_rows"])
    selected = {}
    prediction_rows = []
    for name, family in (("ridge", "ridge"), ("kernel_rbf", "kernel_rbf")):
        spec, cv_mae = select_model(
            family,
            development_groups,
            development["group_rows"],
            development["X"],
            development["truth"],
            args.seed,
        )
        selected[name] = (spec, cv_mae)
        fit_rows = _group_indices(
            development_groups, development["group_rows"])
        model = _fit_spec(
            spec,
            development["X"][fit_rows],
            development["truth"][fit_rows],
            args.seed,
        )
        prediction_rows.extend(_predictions_for_model(
            name,
            spec,
            model,
            validation["X"],
            validation["group_rows"],
            validation["truth"],
        ))
    prediction_rows.extend(_persistence_rows(validation, development))
    shift, feature_shift_rows = feature_shift(development, validation)
    metrics_rows = []
    for model in ("ridge", "kernel_rbf", "persistence"):
        model_rows = [
            row for row in prediction_rows if row["model"] == model
        ]
        for name, min_tp in (("all", 0.0), ("tp>=7.5", 7.5)):
            metric = _metrics(model_rows, min_tp)
            metrics_rows.append({
                "model": model,
                "subset": name,
                **metric,
                "selected_params": (
                    json.dumps(selected[model][0].params, sort_keys=True)
                    if model in selected else ""
                ),
            })
    _write_csv(args.metrics_output, metrics_rows)
    _write_csv(args.predictions_output, prediction_rows)
    _write_csv(args.feature_shift_output, feature_shift_rows)
    args.report_output.write_text(
        _report(
            development, validation, selected, prediction_rows, shift),
        encoding="utf-8",
    )
    for row in metrics_rows:
        print(
            f"{row['model']:<12} {row['subset']:<8} "
            f"n={row['n']:2d} MAE={float(row['mae']):.4f} "
            f"Bias={float(row['bias']):+.4f} "
            f"hit={float(row['within_0p5s']):.3f}")
    print(f"report -> {args.report_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
