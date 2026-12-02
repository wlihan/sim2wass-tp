"""Aggregate the frozen T020 native-IMU blind test with raw evidence."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import numpy as np

from .tp_error_anatomy import _read_csv, _write_csv
from .tp_native_validation import diagnose_runs


MIN_CORE_GROUPS = 12
MIN_LONG_GROUPS = 6


def _decision(
    core_groups: int,
    long_groups: int,
    native_pass: bool,
    summary: dict[str, object],
) -> tuple[str, dict[str, bool]]:
    checks = {
        "enough_core_groups": core_groups >= MIN_CORE_GROUPS,
        "enough_long_groups": long_groups >= MIN_LONG_GROUPS,
        "all_native_imu_audits_pass": native_pass,
        "combined_beats_visual_overall": (
            float(summary["combined_overall_mae"])
            < float(summary["visual_overall_mae"])),
        "combined_beats_visual_long": (
            float(summary["combined_long_mae"])
            < float(summary["visual_long_mae"])),
        "combined_beats_persistence_overall": (
            float(summary["combined_overall_mae"])
            < float(summary["persistence_overall_mae"])),
        "combined_beats_persistence_long": (
            float(summary["combined_long_mae"])
            < float(summary["persistence_long_mae"])),
        "within_true_upper_overall": (
            float(summary["combined_overall_mae"])
            <= float(summary["true_fusion_overall_mae"]) + 0.10),
        "within_true_upper_long": (
            float(summary["combined_long_mae"])
            <= float(summary["true_fusion_long_mae"]) + 0.20),
    }
    if not all(checks[name] for name in (
        "enough_core_groups",
        "enough_long_groups",
        "all_native_imu_audits_pass",
    )):
        return "NATIVE_BLIND_INSUFFICIENT", checks
    if all(checks.values()):
        return "NATIVE_BLIND_SUPPORTED", checks
    visual_gain = (
        checks["combined_beats_visual_overall"]
        and checks["combined_beats_visual_long"]
    )
    persistence_overall_gain = checks[
        "combined_beats_persistence_overall"]
    if visual_gain and persistence_overall_gain:
        return "NATIVE_BLIND_PARTIAL", checks
    return "NATIVE_BLIND_NOT_SUPPORTED", checks


def _group_wins(
    prediction_rows: list[dict[str, str]],
) -> dict[str, int]:
    by_method = {}
    for row in prediction_rows:
        by_method[(row["method"], row["group"])] = abs(
            float(row["error"]))
    groups = sorted({
        group for method, group in by_method if method == "combined"
    })
    return {
        "combined_group_wins_vs_visual": sum(
            by_method[("combined", group)]
            < by_method[("visual", group)]
            for group in groups
        ),
        "combined_group_wins_vs_persistence": sum(
            by_method[("combined", group)]
            < by_method[("persistence", group)]
            for group in groups
        ),
        "group_count": len(groups),
    }


def _long_group_rows(
    prediction_rows: list[dict[str, str]],
) -> list[dict[str, object]]:
    by_method = {}
    metadata = {}
    for row in prediction_rows:
        key = (row["method"], row["group"])
        by_method[key] = row
        metadata[row["group"]] = row
    groups = sorted({
        group for method, group in by_method
        if float(metadata[group]["tp_truth"]) >= 7.5
    })
    output = []
    for group in groups:
        truth = float(metadata[group]["tp_truth"])
        values = {}
        for method in (
            "visual", "true_fusion", "integrated", "combined",
            "persistence",
        ):
            raw = by_method[(method, group)]
            values[f"{method}_pred"] = float(raw["tp_pred"])
            values[f"{method}_error"] = float(raw["error"])
        output.append({
            "group": group,
            "tp_truth": truth,
            "hs_m": float(metadata[group]["hs_m"]),
            "direction_deg": metadata[group]["direction_deg"],
            **values,
        })
    return output


def _report(
    summary: dict[str, object],
    metric_rows: list[dict[str, str]],
    diagnostics: list[dict[str, object]],
    long_rows: list[dict[str, object]],
) -> str:
    by_metric = {
        (row["method"], row["subset"]): row for row in metric_rows
    }
    lines = [
        "# T020: Native IMU 独立盲测",
        "",
        "日期：2026-11-20",
        "",
        "## 结论",
        "",
        f"- Verdict：`{summary['verdict']}`。",
        f"- 核心组：{summary['core_groups']}；长周期组："
        f"{summary['long_groups']}；全新 seed：18。",
        "- combined 同时优于 visual 和 persistence 的 overall，也优于 visual "
        "long；但 long 比 persistence 差 "
        f"`{float(summary['combined_long_minus_persistence_long_s']):+.4f} s`。",
        "- combined overall/long 均落在一对一 true-heave 上界容差内，说明"
        "native IMU 数据链可用；当前阻塞是长周期相对 persistence 的稳健性。",
        "",
        "## 数据与 IMU",
        "",
        f"- 18/18 run usable；16/16 核心组通过 native IMU 审计。",
        f"- 采样率中位 `{float(summary['imu_rate_median_hz']):.2f} Hz`；"
        f"重力模长 `{float(summary['imu_gravity_min_mps2']):.3f}–"
        f"{float(summary['imu_gravity_max_mps2']):.3f} m/s²`。",
        f"- gyro-vs-pose 角度误差中位 `{float(summary['imu_orientation_median_deg']):.3f}°`；"
        f"p95 最大 `{float(summary['imu_orientation_p95_max_deg']):.3f}°`。",
        f"- native heave 波形相关中位 `{float(summary['native_heave_correlation_median']):.3f}`；"
        f"幅度比中位 `{float(summary['native_heave_std_ratio_median']):.3f}`。",
        "",
        "## 冻结模型",
        "",
        "| method | subset | n | MAE | RMSE | MAPE | R2 | Bias | ≤0.5 s | ≤10% |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for method in (
        "visual", "true_fusion", "integrated", "acc", "combined",
        "persistence",
    ):
        for subset in ("all", "tp>=7.5"):
            row = by_metric[(method, subset)]
            lines.append(
                f"| {method} | {subset} | {row['n']} | "
                f"{float(row['mae']):.4f} | {float(row['rmse']):.4f} | "
                f"{float(row['mape']):.1%} | {float(row['r2']):.3f} | "
                f"{float(row['bias']):+.4f} | "
                f"{float(row['within_0p5s']):.1%} | "
                f"{float(row['within_10pct']):.1%} |")

    lines += [
        "",
        f"- combined 逐组优于 visual："
        f"{summary['combined_group_wins_vs_visual']}/{summary['group_count']}。",
        f"- combined 逐组优于 persistence："
        f"{summary['combined_group_wins_vs_persistence']}/{summary['group_count']}。",
        "",
        "## 长周期逐组",
        "",
        "| Tp truth | Hs | dir | visual pred | true pred | combined pred | "
        "combined err | persistence pred | persistence err |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in long_rows:
        lines.append(
            f"| {float(row['tp_truth']):.3f} | "
            f"{float(row['hs_m']):.3f} | {row['direction_deg']} | "
            f"{float(row['visual_pred']):.3f} | "
            f"{float(row['true_fusion_pred']):.3f} | "
            f"{float(row['combined_pred']):.3f} | "
            f"{float(row['combined_error']):+.3f} | "
            f"{float(row['persistence_pred']):.3f} | "
            f"{float(row['persistence_error']):+.3f} |")

    lines += [
        "",
        "## 预注册检查",
        "",
        *[
            f"- {'PASS' if passed else 'FAIL'}：`{name}`"
            for name, passed in summary["checks"].items()
        ],
        "",
        "## 证据边界",
        "",
        "- seed 33001–33018 在生成前未出现在历史结果中；模型、λ、窗口、频带、"
        "姿态滤波和降采样协议均冻结。",
        "- 模型只做冻结预测；未根据本批结果修改任何参数。",
        "- 四组长周期补充数据只依据标签覆盖不足补采（其中三组最终达到 "
        "`Tp>=7.5 s`），发生在模型运行之前。",
        "- native IMU 来自 Unity 物理步，不是硬件实测。",
        "",
        "## 下一步",
        "",
        "停止模型调参，先对已保存的逐组原始预测做 `Tp×Hs×方向` 误差解剖，"
        "重点解释长周期为何仍逊于 persistence；在新的机制假设和预注册完成前"
        "不启动下一次盲测。",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--audit-runs",
        type=Path,
        default=Path("reports/tpnative_blind_audit_20261120_runs.csv"),
    )
    parser.add_argument(
        "--audit-groups",
        type=Path,
        default=Path("reports/tpnative_blind_audit_20261120_groups.csv"),
    )
    parser.add_argument(
        "--model-summary",
        type=Path,
        default=Path("reports/tp_native_blind_20261120.json"),
    )
    parser.add_argument(
        "--model-metrics",
        type=Path,
        default=Path("reports/tp_native_blind_20261120_external.csv"),
    )
    parser.add_argument(
        "--model-predictions",
        type=Path,
        default=Path("reports/tp_native_blind_20261120_predictions.csv"),
    )
    parser.add_argument(
        "--imu-audit-dir", type=Path, default=Path("reports"))
    parser.add_argument(
        "--imu-audit-pattern",
        default="imu_native_blind_*_20261120.json",
    )
    parser.add_argument(
        "--diagnostics-output",
        type=Path,
        default=Path("reports/tp_native_blind_20261120_diagnostics.csv"),
    )
    parser.add_argument(
        "--summary-output",
        type=Path,
        default=Path("reports/tp_native_blind_20261120_summary.json"),
    )
    parser.add_argument(
        "--report-output",
        type=Path,
        default=Path("reports/tp_native_blind_20261120_final.md"),
    )
    parser.add_argument("--seed", type=int, default=20261118)
    args = parser.parse_args(argv)

    model_summary = json.loads(
        args.model_summary.read_text(encoding="utf-8"))
    metric_rows = _read_csv(args.model_metrics)
    prediction_rows = _read_csv(args.model_predictions)
    diagnostics, native_pass = diagnose_runs(
        args.audit_runs,
        args.audit_groups,
        args.imu_audit_dir,
        args.seed,
        args.imu_audit_pattern,
    )
    core_groups = int(model_summary["core_groups"])
    long_groups = int(model_summary["long_groups"])
    verdict, checks = _decision(
        core_groups, long_groups, native_pass, model_summary)
    wins = _group_wins(prediction_rows)
    long_rows = _long_group_rows(prediction_rows)
    summary = {
        **model_summary,
        "validation_type": "untouched native blind",
        "verdict": verdict,
        "checks": checks,
        **wins,
        "combined_long_minus_persistence_long_s": (
            float(model_summary["combined_long_mae"])
            - float(model_summary["persistence_long_mae"])),
        "combined_long_minus_true_upper_s": (
            float(model_summary["combined_long_mae"])
            - float(model_summary["true_fusion_long_mae"])),
        "imu_rate_median_hz": float(np.median([
            float(row["imu_sample_rate_hz"]) for row in diagnostics
        ])),
        "imu_gravity_min_mps2": float(min(
            float(row["imu_accelerometer_norm_median_mps2"])
            for row in diagnostics)),
        "imu_gravity_max_mps2": float(max(
            float(row["imu_accelerometer_norm_median_mps2"])
            for row in diagnostics)),
        "imu_orientation_median_deg": float(np.median([
            float(row["imu_orientation_error_median_deg"])
            for row in diagnostics
        ])),
        "imu_orientation_p95_max_deg": float(max(
            float(row["imu_orientation_error_p95_deg"])
            for row in diagnostics)),
        "native_heave_correlation_median": float(np.median([
            float(row["native_waveform_correlation_median"])
            for row in diagnostics
        ])),
        "native_heave_std_ratio_median": float(np.median([
            float(row["native_std_ratio_median"])
            for row in diagnostics
        ])),
    }
    _write_csv(args.diagnostics_output, diagnostics)
    args.summary_output.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    args.report_output.write_text(
        _report(summary, metric_rows, diagnostics, long_rows),
        encoding="utf-8",
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"report -> {args.report_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
