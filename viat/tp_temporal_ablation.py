"""Controlled temporal spectral feature ablation on frozen group splits."""

from __future__ import annotations

import argparse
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
from .tp_error_anatomy import _read_csv, _write_csv, load_predictions
from .tp_scale_ablation import (
    DEFAULT_LAMBDAS,
    SPLITS,
    _long_metrics,
    _summary_rows,
    load_cached_rows,
)


TEMPORAL_DIM = 273
CHANNELS = 39
PEAK = tuple(range(0, CHANNELS))
CENTROID = tuple(range(CHANNELS, 2 * CHANNELS))
ENTROPY = tuple(range(2 * CHANNELS, 3 * CHANNELS))
BAND_START = 3 * CHANNELS


def band_indices(band: int) -> tuple[int, ...]:
    if band not in range(4):
        raise ValueError("band must be in 0..3")
    return tuple(BAND_START + 4 * channel + band for channel in range(CHANNELS))


BAND_POWER = tuple(sorted(
    index for band in range(4) for index in band_indices(band)
))
SHAPE = tuple(range(0, BAND_START))


@dataclass(frozen=True)
class Variant:
    name: str
    indices: tuple[int, ...]


VARIANTS = (
    Variant("temporal_all", tuple(range(TEMPORAL_DIM))),
    Variant("no_peak", CENTROID + ENTROPY + BAND_POWER),
    Variant("no_centroid", PEAK + ENTROPY + BAND_POWER),
    Variant("no_entropy", PEAK + CENTROID + BAND_POWER),
    Variant("no_band_power", SHAPE),
    Variant("peak_only", PEAK),
    Variant("spectral_shape_only", SHAPE),
    Variant("band_power_only", BAND_POWER),
    Variant("band_0_4s", band_indices(0)),
    Variant("band_4_6s", band_indices(1)),
    Variant("band_6_9s", band_indices(2)),
    Variant("band_ge9s", band_indices(3)),
)


def temporal_matrix(
    temporal: np.ndarray,
    variant: Variant,
) -> np.ndarray:
    if temporal.ndim != 2 or temporal.shape[1] != TEMPORAL_DIM:
        raise ValueError(f"unexpected temporal shape {temporal.shape}")
    if not variant.indices:
        raise ValueError("variant must contain at least one feature")
    return temporal[:, variant.indices]


def _report(
    data: dict[str, object],
    metrics_rows: list[dict[str, object]],
    summary: list[dict[str, object]],
    long_metrics: dict[str, dict[str, float | int]],
) -> str:
    all_summary = next(
        row for row in summary if row["variant"] == "temporal_all")
    all_long = float(long_metrics["temporal_all"]["mae_long7"])
    all_by_split = {
        str(row["split"]): float(row["mae"])
        for row in metrics_rows if row["variant"] == "temporal_all"
    }
    gates = []
    for row in summary:
        variant = str(row["variant"])
        if variant == "temporal_all":
            continue
        by_split = {
            str(item["split"]): float(item["mae"])
            for item in metrics_rows if item["variant"] == variant
        }
        mean_improvement = (
            float(all_summary["mae_mean"]) - float(row["mae_mean"]))
        long_improvement = (
            all_long - float(long_metrics[variant]["mae_long7"]))
        worst = max(
            by_split[split] - all_by_split[split] for split in all_by_split)
        passed = (
            mean_improvement >= 0.0
            and long_improvement >= 0.0
            and worst <= 0.02
        )
        gates.append({
            "variant": variant,
            "mean_improvement": mean_improvement,
            "long_improvement": long_improvement,
            "worst_split_degradation": worst,
            "passed": passed,
        })

    lines = [
        "# T004: temporal 特征子组消融",
        "",
        "日期：2026-11-18",
        "",
        "## 口径",
        "",
        f"- 主 run：{data['run_count']}；核心组：{data['group_count']}。",
        "- 只使用现有 temporal cache，不读取图像或重建特征。",
        "- 四套 split、训练组内 λ 选择和组级指标与冻结基线相同。",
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
        "## 长周期唯一组诊断",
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
    lines += [
        "",
        "## 简化晋级检查",
        "",
        "| variant | 平均 MAE 改善 | 长周期改善 | 最差 split 退化 | 结论 |",
        "|---|---:|---:|---:|---|",
    ]
    for row in gates:
        lines.append(
            f"| {row['variant']} | {float(row['mean_improvement']):+.4f} s | "
            f"{float(row['long_improvement']):+.4f} s | "
            f"{float(row['worst_split_degradation']):+.4f} s | "
            f"{'PASS' if row['passed'] else 'RETURN'} |"
        )
    eligible = [row["variant"] for row in gates if row["passed"]]
    best = min(summary, key=lambda row: float(row["mae_mean"]))
    lines += [
        "",
        "## 判断",
        "",
        f"- temporal_all 平均 MAE：`{float(all_summary['mae_mean']):.3f} s`；"
        f"长周期 MAE：`{all_long:.3f} s`。",
        f"- 总体最低配置：`{best['variant']}`。",
    ]
    if eligible:
        lines.append(
            f"通过晋级门槛的配置：`{', '.join(eligible)}`。需在未触碰测试集确认。")
    else:
        lines.append(
            "没有简化配置同时满足总体误差、长周期误差和划分稳定性门槛。继续保留"
            " temporal_all，下一轮不再做同类特征子集搜索。")
    lines += [
        "",
        "## 证据",
        "",
        "- `reports/tp_temporal_ablation_20261118.csv`",
        "- `reports/tp_temporal_ablation_20261118_predictions.csv`",
        "",
    ]
    return "\n".join(lines)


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
    truth = data["truth"]
    group_rows = data["group_rows"]
    metrics_rows: list[dict[str, object]] = []
    prediction_rows: list[dict[str, object]] = []

    for split in SPLITS:
        summary = _read_csv(reports / split.summary.name)[0]
        selected = summary["selected"].split(";")
        holdout = summary["holdout"].split(";")
        test_rows = _group_windows(group_rows, holdout)
        saved = load_predictions(reports / split.temporal_predictions.name)
        if {row.group for row in saved} != set(holdout):
            raise ValueError(f"{split.name}: temporal holdout differs")
        saved_prediction = {row.group: row.pred for row in saved}
        for variant in VARIANTS:
            X = temporal_matrix(temporal, variant)
            lam = _select_lambda(
                selected, group_rows, truth, X, DEFAULT_LAMBDAS)
            model = _fit_model(
                selected, group_rows, truth, X, lam, "ridge")
            pred = _predict_model(X[test_rows], model)
            full_pred = np.full(len(truth), np.nan, dtype=np.float64)
            full_pred[test_rows] = pred
            metric = _group_metric(
                holdout, group_rows, truth, full_pred)
            metrics_rows.append({
                "variant": variant.name,
                "split": split.name,
                "features": int(X.shape[1]),
                "lambda": float(lam),
                **metric,
            })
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
            if variant.name == "temporal_all":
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
                            f"{split.name}: temporal prediction mismatch "
                            f"for {group}")

    summary_rows = _summary_rows(metrics_rows)
    long_rows = {
        variant.name: _long_metrics(prediction_rows, variant.name)
        for variant in VARIANTS
    }
    metrics_output.parent.mkdir(parents=True, exist_ok=True)
    _write_csv(metrics_output, metrics_rows)
    _write_csv(predictions_output, prediction_rows)
    report_output.write_text(
        _report(data, metrics_rows, summary_rows, long_rows),
        encoding="utf-8",
    )
    return {
        "data": data,
        "summary": summary_rows,
        "long": long_rows,
        "metrics_output": metrics_output,
        "predictions_output": predictions_output,
        "report_output": report_output,
    }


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
        default=Path("reports/tp_temporal_ablation_20261118.csv"),
    )
    parser.add_argument(
        "--predictions-output",
        type=Path,
        default=Path("reports/tp_temporal_ablation_20261118_predictions.csv"),
    )
    parser.add_argument(
        "--report-output",
        type=Path,
        default=Path("reports/tp_temporal_ablation_20261118.md"),
    )
    args = parser.parse_args(argv)
    result = run(
        args.reports,
        args.audit_runs,
        args.group_metadata,
        args.metrics_output,
        args.predictions_output,
        args.report_output,
    )
    print(
        f"runs={result['data']['run_count']} "
        f"groups={result['data']['group_count']}")
    for row in sorted(result["summary"], key=lambda item: item["mae_mean"]):
        print(
            f"{row['variant']:<24} features={int(row['features_mean']):3d} "
            f"MAE={float(row['mae_mean']):.4f} R2={float(row['r2_mean']):.4f}")
    print(f"report -> {result['report_output']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
