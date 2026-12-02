"""One-shot independent blind validation for the frozen T024 model."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from .tp_error_anatomy import _read_csv, _write_csv
from .tp_external_validation import (
    _metrics as _external_metrics,
    _persistence_rows,
    load_validation_data,
)
from .tp_nonlinear_comparison import (
    _group_indices,
    _group_metric,
    _ridge_fit,
    _ridge_predict,
    load_data,
    paired_bootstrap_abs_difference,
)
from .tp_temporal_longwave_aggregate import aggregate_longwave_features


LAMBDA = 30.0
MIN_CORE_GROUPS = 12
MIN_LONG_GROUPS = 6
MIN_OVERALL_GAIN_S = 0.02
MIN_LONG_GAIN_S = 0.05


def _decision(summary: dict[str, object]) -> tuple[str, dict[str, bool]]:
    checks = {
        "enough_core_groups": int(summary["core_groups"]) >= MIN_CORE_GROUPS,
        "enough_long_groups": int(summary["long_groups"]) >= MIN_LONG_GROUPS,
        "fusion_beats_visual_overall": (
            float(summary["visual+longwave24_overall_mae"])
            < float(summary["visual_overall_mae"])),
        "fusion_beats_visual_long": (
            float(summary["visual+longwave24_long_mae"])
            < float(summary["visual_long_mae"])),
        "overall_gain_at_least_threshold": (
            float(summary["overall_gain_s"]) >= MIN_OVERALL_GAIN_S),
        "long_gain_at_least_threshold": (
            float(summary["long_gain_s"]) >= MIN_LONG_GAIN_S),
        "fusion_beats_persistence_overall": (
            float(summary["visual+longwave24_overall_mae"])
            < float(summary["persistence_overall_mae"])),
        "fusion_beats_persistence_long": (
            float(summary["visual+longwave24_long_mae"])
            < float(summary["persistence_long_mae"])),
        "overall_bootstrap_noninferior": (
            float(summary["overall_bootstrap"]["ci_low"]) > 0.0),
        "long_bootstrap_positive": (
            float(summary["long_bootstrap"]["ci_low"]) > 0.0),
    }
    visual_gain = (
        checks["fusion_beats_visual_overall"]
        and checks["fusion_beats_visual_long"]
        and checks["overall_gain_at_least_threshold"]
        and checks["long_gain_at_least_threshold"]
    )
    if not checks["enough_core_groups"] or not checks["enough_long_groups"]:
        return "LONGWAVE_BLIND_INSUFFICIENT", checks
    if all(checks.values()):
        return "LONGWAVE_BLIND_SUPPORTED", checks
    if visual_gain:
        return "LONGWAVE_BLIND_PARTIAL", checks
    return "LONGWAVE_BLIND_NOT_SUPPORTED", checks


def run(
    reports: Path,
    development_audit_runs: Path,
    development_audit_groups: Path,
    validation_audit_runs: Path,
    validation_audit_groups: Path,
) -> tuple[
    list[dict[str, object]],
    list[dict[str, object]],
    dict[str, object],
]:
    development = load_data(
        development_audit_runs, development_audit_groups)
    validation = load_validation_data(
        validation_audit_runs, validation_audit_groups)
    dev_visual = development["X"]
    val_visual = validation["X"]
    dev_longwave, _ = aggregate_longwave_features(dev_visual)
    val_longwave, _ = aggregate_longwave_features(val_visual)
    dev_rows = _group_indices(
        sorted(development["group_rows"]), development["group_rows"])
    val_rows = _group_indices(
        sorted(validation["group_rows"]), validation["group_rows"])
    dev_matrices = {
        "visual": dev_visual,
        "longwave24": dev_longwave,
        "visual+longwave24": np.concatenate(
            [dev_visual, dev_longwave], axis=1),
    }
    val_matrices = {
        "visual": val_visual,
        "longwave24": val_longwave,
        "visual+longwave24": np.concatenate(
            [val_visual, val_longwave], axis=1),
    }
    prediction_rows = []
    metric_rows = []
    predictions_by_model = {}
    for method in dev_matrices:
        model = _ridge_fit(
            dev_matrices[method][dev_rows],
            development["truth"][dev_rows],
            LAMBDA,
        )
        prediction = np.full(
            len(validation["truth"]), np.nan, dtype=np.float64)
        prediction[val_rows] = _ridge_predict(
            val_matrices[method][val_rows], model)
        predictions_by_model[method] = prediction
        for subset, min_tp in (("all", 0.0), ("tp>=7.5", 7.5)):
            groups = [
                group for group in sorted(validation["group_rows"])
                if float(validation["group_tp"][group]) >= min_tp
            ]
            metric = _group_metric(
                groups,
                validation["group_rows"],
                validation["truth"],
                prediction,
            )
            metric_rows.append({
                "method": method,
                "subset": subset,
                **metric,
            })
        prediction_rows.extend({
            "model": method,
            "group": group,
            "tp_truth": float(np.mean(validation["truth"][rows])),
            "tp_pred": float(np.mean(prediction[rows])),
            "error": float(
                np.mean(prediction[rows])
                - np.mean(validation["truth"][rows])),
        } for group, rows in sorted(validation["group_rows"].items()))

    persistence = _persistence_rows(validation, development)
    for subset, min_tp in (("all", 0.0), ("tp>=7.5", 7.5)):
        metric = _external_metrics(persistence, min_tp)
        metric_rows.append({
            "method": "persistence",
            "subset": subset,
            **metric,
        })
    prediction_rows.extend({
        "model": "persistence",
        "group": str(row["group"]),
        "tp_truth": float(row["tp_truth"]),
        "tp_pred": float(row["tp_pred"]),
        "error": float(row["error"]),
    } for row in persistence)

    metric = {
        (row["method"], row["subset"]): row
        for row in metric_rows
    }
    visual_all = metric[("visual", "all")]
    visual_long = metric[("visual", "tp>=7.5")]
    fusion_all = metric[("visual+longwave24", "all")]
    fusion_long = metric[("visual+longwave24", "tp>=7.5")]
    persistence_all = metric[("persistence", "all")]
    persistence_long = metric[("persistence", "tp>=7.5")]
    summary = {
        "core_groups": len(validation["group_rows"]),
        "long_groups": sum(
            float(tp) >= 7.5
            for tp in validation["group_tp"].values()),
        "lambda": LAMBDA,
        "visual_overall_mae": float(visual_all["mae"]),
        "visual_long_mae": float(visual_long["mae"]),
        "longwave24_overall_mae": float(
            metric[("longwave24", "all")]["mae"]),
        "longwave24_long_mae": float(
            metric[("longwave24", "tp>=7.5")]["mae"]),
        "visual+longwave24_overall_mae": float(fusion_all["mae"]),
        "visual+longwave24_long_mae": float(fusion_long["mae"]),
        "persistence_overall_mae": float(persistence_all["mae"]),
        "persistence_long_mae": float(persistence_long["mae"]),
        "overall_gain_s": float(visual_all["mae"]) - float(fusion_all["mae"]),
        "long_gain_s": float(visual_long["mae"]) - float(fusion_long["mae"]),
        "overall_bootstrap": paired_bootstrap_abs_difference(
            prediction_rows,
            candidate="visual+longwave24",
            reference="visual",
            min_tp=0.0,
        ),
        "long_bootstrap": paired_bootstrap_abs_difference(
            prediction_rows,
            candidate="visual+longwave24",
            reference="visual",
            min_tp=7.5,
        ),
    }
    summary["verdict"], summary["checks"] = _decision(summary)
    return metric_rows, prediction_rows, summary


def _report(
    metric_rows: list[dict[str, object]],
    summary: dict[str, object],
) -> str:
    lines = [
        "# T025: 固定长波聚合表征独立盲测",
        "",
        "日期：2026-11-30",
        "",
        "## 结论",
        "",
        f"- Verdict：`{summary['verdict']}`。",
        f"- 核心组：{summary['core_groups']}；长周期组："
        f"{summary['long_groups']}。",
        f"- visual mean overall/long："
        f"`{float(summary['visual_overall_mae']):.4f}/"
        f"{float(summary['visual_long_mae']):.4f} s`。",
        f"- visual+longwave24："
        f"`{float(summary['visual+longwave24_overall_mae']):.4f}/"
        f"{float(summary['visual+longwave24_long_mae']):.4f} s`。",
        f"- persistence：`{float(summary['persistence_overall_mae']):.4f}/"
        f"{float(summary['persistence_long_mae']):.4f} s`。",
        f"- overall/long gain：`{float(summary['overall_gain_s']):+.4f}/"
        f"{float(summary['long_gain_s']):+.4f} s`。",
        "",
        "## 指标",
        "",
        "| method | subset | n | MAE | RMSE | MAPE | R2 | Bias | ≤0.5 s | ≤10% |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in metric_rows:
        lines.append(
            f"| {row['method']} | {row['subset']} | {row['n']} | "
            f"{float(row['mae']):.4f} | {float(row['rmse']):.4f} | "
            f"{float(row['mape']):.1%} | {float(row['r2']):.3f} | "
            f"{float(row['bias']):+.4f} | "
            f"{float(row['within_0p5s']):.1%} | "
            f"{float(row['within_10pct']):.1%} |")
    lines += [
        "",
        "## 检查",
        "",
        *[
            f"- {'PASS' if passed else 'FAIL'}：`{name}`"
            for name, passed in summary["checks"].items()
        ],
        "",
        "## 证据边界",
        "",
        "- T024 的 24 维聚合、λ=30 和 30 秒窗口在本批运行前已冻结。",
        "- seed `34001–34018` 未参与 T022–T024 的选择或查看。",
        "- 本报告是一次独立 blind；不根据结果调整模型。",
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
        "--development-audit-groups",
        type=Path,
        default=Path("reports/data_audit_groups.csv"),
    )
    parser.add_argument(
        "--validation-audit-runs",
        type=Path,
        default=Path("reports/tplongwave_blind_audit_20261130_runs.csv"),
    )
    parser.add_argument(
        "--validation-audit-groups",
        type=Path,
        default=Path("reports/tplongwave_blind_audit_20261130_groups.csv"),
    )
    parser.add_argument(
        "--metrics-output",
        type=Path,
        default=Path("reports/tp_longwave_blind_20261130_external.csv"),
    )
    parser.add_argument(
        "--predictions-output",
        type=Path,
        default=Path("reports/tp_longwave_blind_20261130_predictions.csv"),
    )
    parser.add_argument(
        "--summary-output",
        type=Path,
        default=Path("reports/tp_longwave_blind_20261130.json"),
    )
    parser.add_argument(
        "--report-output",
        type=Path,
        default=Path("reports/tp_longwave_blind_20261130.md"),
    )
    args = parser.parse_args(argv)
    metric_rows, prediction_rows, summary = run(
        args.reports,
        args.development_audit_runs,
        args.development_audit_groups,
        args.validation_audit_runs,
        args.validation_audit_groups,
    )
    _write_csv(args.metrics_output, metric_rows)
    _write_csv(args.predictions_output, prediction_rows)
    args.summary_output.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    args.report_output.write_text(
        _report(metric_rows, summary), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"report -> {args.report_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
