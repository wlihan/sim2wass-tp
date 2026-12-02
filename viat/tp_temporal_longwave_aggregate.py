"""T024 fixed aggregate temporal long-wave descriptors."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from .tp_context_audit import default_splits, persistence_sources
from .tp_error_anatomy import _read_csv, _write_csv
from .tp_nonlinear_comparison import (
    _group_indices,
    _group_metric,
    load_data,
)
from .tp_temporal_longwave_model import (
    _decision,
    _long_groups,
    _predict,
)


TEMPORAL_DIM = 273
SCALE_DIM = 37
GRID_CHANNELS = 36
LONGWAVE_AGGREGATE_DIM = 24


def _logit(values: np.ndarray, epsilon: float = 1.0e-6) -> np.ndarray:
    clipped = np.clip(values, epsilon, 1.0 - epsilon)
    return np.log(clipped / (1.0 - clipped))


def aggregate_longwave_features(X: np.ndarray) -> tuple[np.ndarray, list[str]]:
    values = np.asarray(X, dtype=np.float64)
    if values.ndim != 2 or values.shape[1] < TEMPORAL_DIM:
        raise ValueError(
            f"visual matrix must have at least {TEMPORAL_DIM} columns")
    peak = values[:, 0:39]
    centroid = values[:, 39:78]
    # Each temporal channel contributes four bands: <4, 4-6, 6-9, >=9 s.
    bands = values[:, 117:TEMPORAL_DIM].reshape(
        len(values), 39, 4)
    grid_bands = bands[:, 3:39, :]
    total = np.maximum(grid_bands.sum(axis=2), 1.0e-12)
    fraction_6_9 = grid_bands[:, :, 2] / total
    fraction_ge9 = grid_bands[:, :, 3] / total
    grid_6_9 = _logit(fraction_6_9).reshape(len(values), 6, 6)
    grid_ge9 = _logit(fraction_ge9).reshape(len(values), 6, 6)

    rows = []
    names = []
    for band_name, grid in (("6_9", grid_6_9), ("ge9", grid_ge9)):
        for row in range(3):
            for column in range(3):
                rows.append(grid[:, row * 2:(row + 1) * 2,
                                  column * 2:(column + 1) * 2].mean(
                                      axis=(1, 2)))
                names.append(f"roi_{row}{column}_{band_name}_long_logit")
        rows.append(grid.mean(axis=(1, 2)))
        names.append(f"global_{band_name}_long_logit")

    rows.extend([
        centroid.mean(axis=1),
        centroid.std(axis=1),
        peak.mean(axis=1),
        peak.std(axis=1),
    ])
    names.extend([
        "centroid_period_mean",
        "centroid_period_std",
        "peak_period_mean",
        "peak_period_std",
    ])
    output = np.column_stack(rows).astype(np.float32)
    if output.shape[1] != LONGWAVE_AGGREGATE_DIM:
        raise ValueError("unexpected long-wave aggregate dimension")
    return output, names


def run(
    reports: Path,
    audit_runs: Path,
    audit_groups: Path,
    seed: int = 20261130,
) -> tuple[
    list[dict[str, object]],
    list[dict[str, object]],
    dict[str, object],
]:
    data = load_data(audit_runs, audit_groups)
    visual = data["X"]
    truth = data["truth"]
    group_rows = data["group_rows"]
    recorded = data["recorded"]
    group_tp = {
        group: float(np.mean(truth[rows]))
        for group, rows in group_rows.items()
    }
    aggregate, feature_names = aggregate_longwave_features(visual)
    split_rows = []
    prediction_rows = []
    split_gains = []
    methods = ("visual", "longwave24", "visual+longwave24", "persistence")

    for split in default_splits(reports):
        summary = _read_csv(split.summary)
        if len(summary) != 1:
            raise ValueError(f"{split.summary}: expected one summary row")
        selected_groups = summary[0]["selected"].split(";")
        holdout_groups = summary[0]["holdout"].split(";")
        if set(selected_groups) & set(holdout_groups):
            raise ValueError(f"{split.name}: train/holdout overlap")
        train_rows = _group_indices(selected_groups, group_rows)
        test_rows = _group_indices(holdout_groups, group_rows)
        matrices = {
            "visual": visual,
            "longwave24": aggregate,
            "visual+longwave24": np.concatenate(
                [visual, aggregate], axis=1),
        }
        predictions = {}
        for method, matrix in matrices.items():
            predictions[method] = _predict(
                matrix[train_rows],
                truth[train_rows],
                matrix,
                test_rows,
            )
        persistence = np.full(len(truth), np.nan, dtype=np.float64)
        sources = persistence_sources(
            selected_groups, holdout_groups, recorded)
        for group, source in sources.items():
            persistence[group_rows[group]] = group_tp[source]
        predictions["persistence"] = persistence

        holdout_long = _long_groups(
            holdout_groups, group_rows, truth)
        for method in methods:
            for subset, groups in (
                ("all", holdout_groups),
                ("long", holdout_long),
            ):
                if not groups:
                    continue
                metric = _group_metric(
                    groups, group_rows, truth, predictions[method])
                split_rows.append({
                    "split": split.name,
                    "method": method,
                    "subset": subset,
                    **metric,
                })
        visual_all = float(next(
            row["mae"] for row in split_rows
            if row["split"] == split.name
            and row["method"] == "visual"
            and row["subset"] == "all"
        ))
        fusion_all = float(next(
            row["mae"] for row in split_rows
            if row["split"] == split.name
            and row["method"] == "visual+longwave24"
            and row["subset"] == "all"
        ))
        split_gains.append(visual_all - fusion_all)
        for group in holdout_groups:
            rows = group_rows[group]
            target = float(np.mean(truth[rows]))
            for method in methods:
                predicted = float(np.mean(predictions[method][rows]))
                prediction_rows.append({
                    "split": split.name,
                    "method": method,
                    "group": group,
                    "tp_truth": target,
                    "tp_pred": predicted,
                    "error": predicted - target,
                })

    metric_summary = {}
    for method in methods:
        for subset in ("all", "long"):
            selected = [
                row for row in split_rows
                if row["method"] == method and row["subset"] == subset
            ]
            if not selected:
                continue
            metric_summary[f"{method}_{subset}_mean_mae"] = float(
                np.mean([float(row["mae"]) for row in selected]))
            metric_summary[f"{method}_{subset}_mean_bias"] = float(
                np.mean([float(row["bias"]) for row in selected]))

    summary = {
        "development_groups": int(len(group_rows)),
        "longwave_feature_dim": LONGWAVE_AGGREGATE_DIM,
        "lambda": 30.0,
        "feature_names": feature_names,
        **metric_summary,
        "fusion_mean_overall_gain_s": (
            float(metric_summary["visual_all_mean_mae"])
            - float(metric_summary["visual+longwave24_all_mean_mae"])),
        "fusion_mean_long_gain_s": (
            float(metric_summary["visual_long_mean_mae"])
            - float(metric_summary["visual+longwave24_long_mean_mae"])),
        "fusion_worst_split_degradation_s": float(-min(split_gains)),
        "split_overall_gains_s": {
            split.name: gain
            for split, gain in zip(default_splits(reports), split_gains)
        },
        "seed": seed,
    }
    summary["verdict"] = _decision({
        "fusion_mean_overall_gain_s": summary[
            "fusion_mean_overall_gain_s"],
        "fusion_mean_long_gain_s": summary[
            "fusion_mean_long_gain_s"],
        "fusion_worst_split_degradation_s": summary[
            "fusion_worst_split_degradation_s"],
        "visual+lowwave_all_mean_mae": summary[
            "visual+longwave24_all_mean_mae"],
        "persistence_all_mean_mae": summary[
            "persistence_all_mean_mae"],
    })
    return split_rows, prediction_rows, summary


def _report(
    split_rows: list[dict[str, object]],
    summary: dict[str, object],
) -> str:
    lines = [
        "# T024: 固定聚合 temporal 长波表征",
        "",
        "日期：2026-11-30",
        "",
        "## 结论",
        "",
        f"- Verdict：`{summary['verdict']}`。",
        f"- 固定 {summary['longwave_feature_dim']} 维长波特征；"
        "每套 split 使用相同物理聚合，不做标签驱动筛选。",
        f"- ridge λ 固定为 {float(summary['lambda']):g}；未读取 blind。",
        f"- visual+longwave24 平均 overall 改善："
        f"`{float(summary['fusion_mean_overall_gain_s']):+.4f} s`；"
        f"long 改善：`{float(summary['fusion_mean_long_gain_s']):+.4f} s`。",
        "",
        "## 四套开发划分",
        "",
        "| method | subset | mean MAE | mean Bias |",
        "|---|---|---:|---:|",
    ]
    for method in (
        "visual", "longwave24", "visual+longwave24", "persistence",
    ):
        for subset in ("all", "long"):
            key = f"{method}_{subset}_mean_mae"
            if key not in summary:
                continue
            lines.append(
                f"| {method} | {subset} | "
                f"{float(summary[key]):.4f} | "
                f"{float(summary[f'{method}_{subset}_mean_bias']):+.4f} |")
    lines += [
        "",
        f"- visual+longwave24 最差 split 退化："
        f"`{float(summary['fusion_worst_split_degradation_s']):+.4f} s`。",
        "",
        "## 特征",
        "",
        "24 维由 3x3 ROI 的 `6–9 s`/`>=9 s` 长波占比 logit、全局长波占比，"
        "以及 temporal 峰周期和质心周期的均值/标准差组成。",
        "",
        "## 证据边界",
        "",
        "- 四套划分共享部分波浪组，只用于开发稳健性判断。",
        "- 没有根据 holdout 选择特征或超参数。",
        "- 未启动 blind；开发门槛通过后才进入独立 native 验证。",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, default=Path("reports"))
    parser.add_argument(
        "--audit-runs",
        type=Path,
        default=Path("reports/data_audit_runs.csv"),
    )
    parser.add_argument(
        "--audit-groups",
        type=Path,
        default=Path("reports/data_audit_groups.csv"),
    )
    parser.add_argument(
        "--split-output",
        type=Path,
        default=Path(
            "reports/tp_temporal_longwave_aggregate_20261130_splits.csv"),
    )
    parser.add_argument(
        "--predictions-output",
        type=Path,
        default=Path(
            "reports/tp_temporal_longwave_aggregate_20261130_predictions.csv"),
    )
    parser.add_argument(
        "--summary-output",
        type=Path,
        default=Path(
            "reports/tp_temporal_longwave_aggregate_20261130.json"),
    )
    parser.add_argument(
        "--report-output",
        type=Path,
        default=Path(
            "reports/tp_temporal_longwave_aggregate_20261130.md"),
    )
    parser.add_argument("--seed", type=int, default=20261130)
    args = parser.parse_args(argv)
    split_rows, predictions, summary = run(
        args.reports, args.audit_runs, args.audit_groups, args.seed)
    _write_csv(args.split_output, split_rows)
    _write_csv(args.predictions_output, predictions)
    args.summary_output.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    args.report_output.write_text(
        _report(split_rows, summary), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"report -> {args.report_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
