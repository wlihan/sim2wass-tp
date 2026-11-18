"""Controlled scale-feature subgroup ablation on frozen group splits."""

from __future__ import annotations

import argparse
import csv
import json
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .group_learning_curve import (
    _fit_model,
    _group_metric,
    _group_windows,
    _predict_model,
    _select_lambda,
)
from .tp_context_audit import SplitSpec, is_main_run
from .tp_error_anatomy import _read_csv, _write_csv, load_predictions


TEMPORAL_DIM = 273
SCALE_DIM = 37
SCALE_GROUPS = {
    "radial": tuple(range(0, 32)),
    "peak": (32, 33),
    "entropy": (34,),
    "direction": (35, 36),
    "descriptors": tuple(range(32, 37)),
    "radial+peak": tuple(range(0, 34)),
    "no_direction": tuple(range(0, 35)),
}


@dataclass(frozen=True)
class FeatureVariant:
    name: str
    scale_indices: tuple[int, ...]


VARIANTS = (
    FeatureVariant("temporal", ()),
    FeatureVariant("temporal+scale_radial", SCALE_GROUPS["radial"]),
    FeatureVariant("temporal+scale_peak", SCALE_GROUPS["peak"]),
    FeatureVariant("temporal+scale_entropy", SCALE_GROUPS["entropy"]),
    FeatureVariant("temporal+scale_direction", SCALE_GROUPS["direction"]),
    FeatureVariant("temporal+scale_descriptors", SCALE_GROUPS["descriptors"]),
    FeatureVariant(
        "temporal+scale_radial+peak", SCALE_GROUPS["radial+peak"]),
    FeatureVariant(
        "temporal+scale_no_direction", SCALE_GROUPS["no_direction"]),
    FeatureVariant("temporal+scale_full", tuple(range(SCALE_DIM))),
)

SPLITS = (
    SplitSpec(
        name="20261111",
        summary=Path("reports/tp_group_window30_20261111.csv"),
        temporal_predictions=Path(
            "reports/tp_group_window30_20261111_predictions.csv"),
        scale_predictions=Path(
            "reports/tp_group_temporal_scale_v2_fixed_20261112_predictions.csv"),
    ),
    SplitSpec(
        name="20261112",
        summary=Path("reports/tp_group_window30_seed20261112.csv"),
        temporal_predictions=Path(
            "reports/tp_group_window30_seed20261112_predictions.csv"),
        scale_predictions=Path(
            "reports/tp_group_temporal_scale_v2_fixed_seed20261112_predictions.csv"),
    ),
    SplitSpec(
        name="20261113",
        summary=Path("reports/tp_group_window30_seed20261113.csv"),
        temporal_predictions=Path(
            "reports/tp_group_window30_seed20261113_predictions.csv"),
        scale_predictions=Path(
            "reports/tp_group_temporal_scale_v2_seed20261113_predictions.csv"),
    ),
    SplitSpec(
        name="20261114",
        summary=Path("reports/tp_group_window30_seed20261114.csv"),
        temporal_predictions=Path(
            "reports/tp_group_window30_seed20261114_predictions.csv"),
        scale_predictions=Path(
            "reports/tp_group_temporal_scale_v2_seed20261114_predictions.csv"),
    ),
)

SCALE_SUMMARIES = {
    "20261111": "tp_group_temporal_scale_v2_fixed_20261112.csv",
    "20261112": "tp_group_temporal_scale_v2_fixed_seed20261112.csv",
    "20261113": "tp_group_temporal_scale_v2_seed20261113.csv",
    "20261114": "tp_group_temporal_scale_v2_seed20261114.csv",
}


def variant_matrix(
    temporal: np.ndarray,
    scale: np.ndarray,
    variant: FeatureVariant,
) -> np.ndarray:
    if temporal.ndim != 2 or temporal.shape[1] != TEMPORAL_DIM:
        raise ValueError(f"unexpected temporal shape {temporal.shape}")
    if scale.ndim != 2 or scale.shape[1] != SCALE_DIM:
        raise ValueError(f"unexpected scale shape {scale.shape}")
    if len(temporal) != len(scale):
        raise ValueError("temporal and scale window counts differ")
    if not variant.scale_indices:
        return temporal
    return np.concatenate([
        temporal,
        scale[:, variant.scale_indices],
    ], axis=1).astype(np.float32)


def _cache_paths(run_path: Path) -> tuple[Path, Path]:
    cache = run_path / "cache"
    return (
        cache / "temporal_cam0_s192_T60_S32_c00000.npy",
        cache / "scale_v2_s192_T60_S32_crop_top0.npy",
    )


def _validate_cache_meta(path: Path) -> int:
    candidates = sorted(path.parent.glob(path.stem + "*_meta.json"))
    if len(candidates) != 1:
        raise FileNotFoundError(
            f"{path}: expected one metadata file, found {candidates}")
    meta = json.loads(candidates[0].read_text(encoding="utf-8"))
    expected_dim = TEMPORAL_DIM if path.name.startswith("temporal") else SCALE_DIM
    if (
        meta.get("image_size") != 192
        or meta.get("sequence_length") != 60
        or meta.get("stride") != 32
        or meta.get("feature_dim") != expected_dim
    ):
        raise ValueError(f"{path}: cache metadata mismatch")
    if path.name.startswith("scale") and meta.get("fit") != "crop":
        raise ValueError(f"{path}: scale fit mismatch")
    frame_count = int(meta["frame_count"])
    expected_windows = (frame_count - 60) // 32 + 1
    if expected_windows < 1:
        raise ValueError(f"{path}: too few frames")
    return expected_windows


def load_cached_rows(
    audit_runs_path: Path,
    group_metadata_path: Path,
) -> dict[str, object]:
    runs = [
        row for row in _read_csv(audit_runs_path)
        if row["status"] == "usable"
        and row["group_id"]
        and is_main_run(row["name"])
    ]
    metadata = {
        row["group_id"]: row
        for row in _read_csv(group_metadata_path)
        if row["group_id"]
    }
    temporal_rows: list[np.ndarray] = []
    scale_rows: list[np.ndarray] = []
    truth_rows: list[float] = []
    hs_rows: list[float] = []
    group_rows_raw: list[str] = []
    for run in runs:
        run_path = Path(run["path"])
        temporal_path, scale_path = _cache_paths(run_path)
        if not temporal_path.exists() or not scale_path.exists():
            raise FileNotFoundError(
                f"missing cache for {run['name']}: "
                f"{temporal_path.exists()=} {scale_path.exists()=}")
        temporal_windows = _validate_cache_meta(temporal_path)
        scale_windows = _validate_cache_meta(scale_path)
        temporal = np.load(temporal_path).astype(np.float32)
        scale = np.load(scale_path).astype(np.float32)
        if (
            len(temporal) != temporal_windows
            or len(scale) != scale_windows
            or len(temporal) != len(scale)
        ):
            raise ValueError(f"{run['name']}: cache window counts differ")
        label_path = run_path / "truth" / "labels.json"
        if label_path.exists():
            label = json.loads(label_path.read_text(encoding="utf-8"))
            tp = float(label["tp_s"])
            hs = float(label["hs_m"])
        else:
            group = metadata[run["group_id"]]
            tp = float(group["tp_s"])
            hs = float(group["hs_m"])
        temporal_rows.append(temporal)
        scale_rows.append(scale)
        truth_rows.extend([tp] * len(temporal))
        hs_rows.extend([hs] * len(temporal))
        group_rows_raw.extend([run["group_id"]] * len(temporal))

    temporal = np.concatenate(temporal_rows, axis=0)
    scale = np.concatenate(scale_rows, axis=0)
    truth = np.asarray(truth_rows, dtype=np.float64)
    hs = np.asarray(hs_rows, dtype=np.float64)
    run_group = np.asarray(group_rows_raw, dtype=object)
    group_rows = {
        str(group): np.flatnonzero(run_group == group)
        for group in np.unique(run_group)
    }
    group_tp = {
        group: float(np.mean(truth[rows]))
        for group, rows in group_rows.items()
    }
    group_hs = {
        group: float(np.mean(hs[rows]))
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
        "temporal": temporal,
        "scale": scale,
        "truth": truth,
        "hs": hs,
        "group_rows": group_rows,
        "group_tp": {group: group_tp[group] for group in keep},
        "group_hs": {group: group_hs[group] for group in keep},
        "run_count": len(runs),
        "group_count": len(keep),
    }


def _split_metric(
    holdout: list[str],
    group_rows: dict[str, np.ndarray],
    truth: np.ndarray,
    pred: np.ndarray,
) -> dict[str, float | int]:
    return _group_metric(holdout, group_rows, truth, pred)


def _long_metrics(
    predictions: list[dict[str, object]],
    variant: str,
) -> dict[str, float | int]:
    grouped: dict[str, list[dict[str, object]]] = {}
    for row in predictions:
        if row["variant"] == variant:
            grouped.setdefault(str(row["group"]), []).append(row)
    target, output = [], []
    for members in grouped.values():
        truth = float(np.mean([float(row["tp_truth"]) for row in members]))
        if truth < 7.0:
            continue
        target.append(truth)
        output.append(float(np.mean([
            float(row["tp_pred"]) for row in members
        ])))
    if not target:
        return {
            "n_groups": 0,
            "mae_long7": float("nan"),
            "bias_long7": float("nan"),
            "within_0p5s_long7": float("nan"),
            "within_10pct_long7": float("nan"),
        }
    target_array = np.asarray(target)
    output_array = np.asarray(output)
    error = output_array - target_array
    absolute = np.abs(error)
    relative = absolute / np.maximum(np.abs(target_array), 1e-8)
    return {
        "n_groups": len(target),
        "mae_long7": float(absolute.mean()),
        "bias_long7": float(error.mean()),
        "within_0p5s_long7": float(np.mean(absolute <= 0.5)),
        "within_10pct_long7": float(np.mean(relative <= 0.10)),
    }


def _summary_rows(metrics_rows: list[dict[str, object]]) -> list[dict[str, object]]:
    variants = list(dict.fromkeys(str(row["variant"]) for row in metrics_rows))
    output = []
    for variant in variants:
        rows = [row for row in metrics_rows if row["variant"] == variant]
        row: dict[str, object] = {"variant": variant}
        for name in (
            "features", "mae", "rmse", "mape", "within_0p5s",
            "within_10pct", "r2", "bias",
        ):
            values = np.asarray([float(item[name]) for item in rows])
            row[f"{name}_mean"] = float(np.nanmean(values))
            row[f"{name}_std"] = float(np.nanstd(values))
        output.append(row)
    return output


def _write_predictions(
    path: Path,
    rows: list[dict[str, object]],
) -> None:
    _write_csv(path, rows)


def run(
    reports: Path,
    audit_runs: Path,
    group_metadata: Path,
    metrics_output: Path,
    predictions_output: Path,
    report_output: Path,
) -> dict[str, object]:
    data = load_cached_rows(audit_runs, group_metadata)
    temporal = data["temporal"]
    scale = data["scale"]
    truth = data["truth"]
    group_rows = data["group_rows"]
    group_tp = data["group_tp"]
    group_hs = data["group_hs"]

    metrics_rows: list[dict[str, object]] = []
    prediction_rows: list[dict[str, object]] = []
    full_reproduced = True
    for split in SPLITS:
        summary = _read_csv(reports / split.summary.name)[0]
        scale_summary = _read_csv(
            reports / SCALE_SUMMARIES[split.name])[0]
        selected = summary["selected"].split(";")
        holdout = summary["holdout"].split(";")
        missing = (set(selected) | set(holdout)) - set(group_rows)
        if missing:
            raise ValueError(f"{split.name}: missing groups {sorted(missing)}")
        saved_scale = load_predictions(reports / split.scale_predictions.name)
        if {row.group for row in saved_scale} != set(holdout):
            raise ValueError(f"{split.name}: saved scale holdout differs")
        saved_truth = {row.group: row.truth for row in saved_scale}
        saved_prediction = {row.group: row.pred for row in saved_scale}
        for group in holdout:
            if not math.isclose(
                saved_truth[group], group_tp[group],
                rel_tol=0.0, abs_tol=1e-9,
            ):
                raise ValueError(f"{split.name}: truth mismatch for {group}")

        test_rows = _group_windows(group_rows, holdout)
        for variant in VARIANTS:
            X = variant_matrix(temporal, scale, variant)
            lam = _select_lambda(
                selected, group_rows, truth, X, DEFAULT_LAMBDAS)
            model = _fit_model(
                selected, group_rows, truth, X, lam, "ridge")
            pred = _predict_model(X[test_rows], model)
            full_pred = np.full(len(truth), np.nan, dtype=np.float64)
            full_pred[test_rows] = pred
            metric = _split_metric(
                holdout, group_rows, truth, full_pred)
            row = {
                "variant": variant.name,
                "split": split.name,
                "features": int(X.shape[1]),
                "lambda": float(lam),
                **metric,
            }
            metrics_rows.append(row)
            for group in holdout:
                rows = group_rows[group]
                tp_truth = float(np.mean(truth[rows]))
                tp_pred = float(np.mean(full_pred[rows]))
                prediction_rows.append({
                    "variant": variant.name,
                    "split": split.name,
                    "group": group,
                    "tp_truth": tp_truth,
                    "tp_pred": tp_pred,
                    "error": tp_pred - tp_truth,
                    "hs_truth": float(np.mean([
                        float(data["hs"][index]) for index in rows
                    ])),
                })
            if variant.name in ("temporal", "temporal+scale_full"):
                expected_summary = (
                    summary
                    if variant.name == "temporal"
                    else scale_summary
                )
                expected = {
                    "mae": expected_summary["mae"],
                    "bias": expected_summary["bias"],
                    "rmse": expected_summary["rmse"],
                    "mape": expected_summary["mape"],
                    "within_0p5s": expected_summary["within_0p5s"],
                    "within_10pct": expected_summary["within_10pct"],
                    "r2": expected_summary["r2"],
                }
                for key, value in expected.items():
                    if not math.isclose(
                        float(metric[key]), float(value),
                        rel_tol=1e-8, abs_tol=1e-8,
                    ):
                        full_reproduced = False
                        raise ValueError(
                            f"{split.name}: full reproduction failed "
                            f"{key}: {metric[key]} vs {value}")
                if variant.name == "temporal+scale_full":
                    for group in holdout:
                        rows = group_rows[group]
                        predicted = float(np.mean(full_pred[rows]))
                        if not math.isclose(
                            predicted,
                            saved_prediction[group],
                            rel_tol=1e-8,
                            abs_tol=1e-8,
                        ):
                            raise ValueError(
                                f"{split.name}: group prediction mismatch "
                                f"for {group}")

    metrics_output.parent.mkdir(parents=True, exist_ok=True)
    _write_csv(metrics_output, metrics_rows)
    _write_predictions(predictions_output, prediction_rows)
    summary_rows = _summary_rows(metrics_rows)
    long_rows = {
        variant.name: _long_metrics(prediction_rows, variant.name)
        for variant in VARIANTS
    }
    report_output.parent.mkdir(parents=True, exist_ok=True)
    report_output.write_text(
        _report_markdown(
            data,
            metrics_rows,
            summary_rows,
            long_rows,
            full_reproduced,
        ),
        encoding="utf-8",
    )
    return {
        "run_count": data["run_count"],
        "group_count": data["group_count"],
        "full_reproduced": full_reproduced,
        "summary": summary_rows,
        "long": long_rows,
        "metrics_output": metrics_output,
        "predictions_output": predictions_output,
        "report_output": report_output,
    }


def _report_markdown(
    data: dict[str, object],
    metrics_rows: list[dict[str, object]],
    summary: list[dict[str, object]],
    long_metrics: dict[str, dict[str, float | int]],
    full_reproduced: bool,
) -> str:
    lines = [
        "# T002: scale 特征子组消融",
        "",
        "日期：2026-11-18",
        "",
        "## 数据与口径",
        "",
        f"- 主 run：{data['run_count']}；核心独立组：{data['group_count']}。",
        "- 仅使用现有 temporal/scale cache；未重新读取图像或提取特征。",
        "- 四套冻结 split 的历史 holdout 和 selected 组保持不变。",
        "- 每个 variant 独立在训练组内部选择 ridge λ，外部测试组不参与选择。",
        f"- full temporal+scale 复现：{'PASS' if full_reproduced else 'FAIL'}。",
        "",
        "## 四套划分汇总",
        "",
        "| variant | 维度 | MAE | MAPE | ≤0.5 s | ≤10% | R2 | Bias |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in summary:
        lines.append(
            f"| {row['variant']} | {int(row['features_mean'])} | "
            f"{float(row['mae_mean']):.3f} | "
            f"{100 * float(row['mape_mean']):.1f}% | "
            f"{100 * float(row['within_0p5s_mean']):.1f}% | "
            f"{100 * float(row['within_10pct_mean']):.1f}% | "
            f"{float(row['r2_mean']):.3f} | "
            f"{float(row['bias_mean']):+.3f} |"
        )
    lines += [
        "",
        "## 长周期唯一组诊断（Tp>=7 s）",
        "",
        "| variant | n | MAE | Bias | ≤0.5 s | ≤10% |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for variant in [item.name for item in VARIANTS]:
        row = long_metrics[variant]
        lines.append(
            f"| {variant} | {row['n_groups']} | "
            f"{float(row['mae_long7']):.3f} | "
            f"{float(row['bias_long7']):+.3f} | "
            f"{100 * float(row['within_0p5s_long7']):.1f}% | "
            f"{100 * float(row['within_10pct_long7']):.1f}% |"
        )
    temporal = next(
        row for row in summary if row["variant"] == "temporal")
    full = next(
        row for row in summary if row["variant"] == "temporal+scale_full")
    best = min(summary, key=lambda row: float(row["mae_mean"]))
    full_by_split = {
        str(row["split"]): float(row["mae"])
        for row in metrics_rows
        if row["variant"] == "temporal+scale_full"
    }
    eligible = []
    comparison_rows = []
    for row in summary:
        variant = str(row["variant"])
        if variant in ("temporal+scale_full", "temporal"):
            continue
        mean_improvement = (
            float(full["mae_mean"]) - float(row["mae_mean"]))
        split_mae = {
            str(item["split"]): float(item["mae"])
            for item in metrics_rows if item["variant"] == variant
        }
        worst_split_degradation = max(
            split_mae[split] - full_by_split[split]
            for split in full_by_split
        )
        long_improvement = (
            float(long_metrics["temporal+scale_full"]["mae_long7"])
            - float(long_metrics[variant]["mae_long7"])
        )
        passed = (
            mean_improvement >= 0.0
            and worst_split_degradation <= 0.02
            and long_improvement >= 0.0
        )
        if passed:
            eligible.append(variant)
        comparison_rows.append({
            "variant": variant,
            "mean_improvement": mean_improvement,
            "worst_split_degradation": worst_split_degradation,
            "long_improvement": long_improvement,
            "passed": passed,
        })
    lines += [
        "",
        "## 简化配置晋级检查",
        "",
        "| variant | 平均 MAE 改善 | 最差 split 退化 | 长周期改善 | 结论 |",
        "|---|---:|---:|---:|---|",
    ]
    for row in comparison_rows:
        lines.append(
            f"| {row['variant']} | "
            f"{float(row['mean_improvement']):+.4f} s | "
            f"{float(row['worst_split_degradation']):+.4f} s | "
            f"{float(row['long_improvement']):+.4f} s | "
            f"{'PASS' if row['passed'] else 'RETURN'} |"
        )
    lines += [
        "",
        "## 判断",
        "",
        f"- temporal MAE：`{float(temporal['mae_mean']):.3f} s`；"
        f"full scale MAE：`{float(full['mae_mean']):.3f} s`。",
        f"- 当前四套平均 MAE 最低的配置：`{best['variant']}`。",
        "- 只有当简化配置在 MAE 和长周期误差上同时不退化时，才把它作为"
        "后续候选；单一划分的小幅变化不构成晋级证据。",
        "",
    ]
    if not eligible:
        lines.append(
            "没有简化子组同时满足“平均 MAE 不差于 full、最差 split 退化不超过"
            " `0.02 s`、长周期 MAE 不退化”。因此不晋级新的 scale 子集；下一步"
            "应把资源放在长波可观测性或多帧空间孔径，而不是继续在当前单帧 scale "
            "特征内做特征选择。")
    else:
        lines.append(
            f"通过预注册门槛的简化配置：`{', '.join(eligible)}`。可作为下一轮"
            "候选，但仍需在未触碰测试组验证。")
    lines += [
        "",
        "## 证据",
        "",
        "- `reports/tp_scale_ablation_20261118.csv`",
        "- `reports/tp_scale_ablation_20261118_predictions.csv`",
        "",
    ]
    return "\n".join(lines)


DEFAULT_LAMBDAS = [
    0.01, 0.03, 0.1, 0.3, 1.0, 3.0, 10.0, 30.0,
]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, default=Path("reports"))
    parser.add_argument(
        "--audit-runs", type=Path, default=Path("reports/data_audit_runs.csv"))
    parser.add_argument(
        "--group-metadata",
        type=Path,
        default=Path("reports/data_audit_groups.csv"),
    )
    parser.add_argument(
        "--metrics-output",
        type=Path,
        default=Path("reports/tp_scale_ablation_20261118.csv"),
    )
    parser.add_argument(
        "--predictions-output",
        type=Path,
        default=Path("reports/tp_scale_ablation_20261118_predictions.csv"),
    )
    parser.add_argument(
        "--report-output",
        type=Path,
        default=Path("reports/tp_scale_ablation_20261118.md"),
    )
    args = parser.parse_args(argv)
    result = run(
        reports=args.reports,
        audit_runs=args.audit_runs,
        group_metadata=args.group_metadata,
        metrics_output=args.metrics_output,
        predictions_output=args.predictions_output,
        report_output=args.report_output,
    )
    print(
        f"runs={result['run_count']} groups={result['group_count']} "
        f"full_reproduced={result['full_reproduced']}"
    )
    for row in sorted(result["summary"], key=lambda item: item["mae_mean"]):
        print(
            f"{row['variant']:<35} "
            f"features={int(row['features_mean']):3d} "
            f"MAE={float(row['mae_mean']):.4f} "
            f"R2={float(row['r2_mean']):.4f}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
