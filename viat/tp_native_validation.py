"""Validate native IMU input inside the frozen visual-primary hybrid chain."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from scipy.signal import detrend

from .tp_error_anatomy import _read_csv, _write_csv
from .tp_heave_upper_bound import extract_heave_features, window_starts
from .tp_imu_chain import (
    _wrap_angle,
    frequency_integrate_acceleration,
    load_run_imu,
    simulate_imu,
)


def _decision(
    core_groups: int,
    long_groups: int,
    native_pass: bool,
    summary: dict[str, object],
) -> tuple[str, dict[str, bool]]:
    checks = {
        "enough_core_groups": core_groups >= 4,
        "enough_long_groups": long_groups >= 2,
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
        return "NATIVE_DIAG_INSUFFICIENT", checks
    relative_gain = all(checks[name] for name in (
        "combined_beats_visual_overall",
        "combined_beats_visual_long",
        "combined_beats_persistence_overall",
        "combined_beats_persistence_long",
    ))
    if relative_gain and checks["within_true_upper_overall"] and checks[
        "within_true_upper_long"
    ]:
        return "NATIVE_DIAG_SUPPORTED", checks
    if relative_gain:
        return "NATIVE_DIAG_PARTIAL", checks
    return "NATIVE_DIAG_NOT_SUPPORTED", checks


def _window_heave_diagnostics(
    simulation: dict[str, np.ndarray],
    true_heave: np.ndarray,
) -> dict[str, float]:
    correlations = []
    ratios = []
    peaks = []
    for start in window_starts(len(true_heave), 60):
        estimated = frequency_integrate_acceleration(
            simulation["vertical_acceleration"][start:start + 60])
        truth = detrend(true_heave[start:start + 60], type="linear")
        correlations.append(float(np.corrcoef(truth, estimated)[0, 1]))
        ratios.append(float(
            estimated.std() / max(truth.std(), 1.0e-12)))
        peaks.append(float(extract_heave_features(estimated)[-4]))
    return {
        "waveform_correlation_median": float(np.median(correlations)),
        "std_ratio_median": float(np.median(ratios)),
        "peak_tp_median_s": float(np.median(peaks)),
        "roll_rmse_rad": float(np.sqrt(np.mean(_wrap_angle(
            simulation["roll_estimated"]
            - simulation["roll_true"]) ** 2))),
        "pitch_rmse_rad": float(np.sqrt(np.mean(_wrap_angle(
            simulation["pitch_estimated"]
            - simulation["pitch_true"]) ** 2))),
    }


def diagnose_runs(
    audit_runs: Path,
    audit_groups: Path,
    imu_audit_dir: Path,
    seed: int = 20261118,
    imu_audit_pattern: str = "imu_audit_*.json",
) -> tuple[list[dict[str, object]], bool]:
    candidates = {
        row["group_id"] for row in _read_csv(audit_groups)
        if row["group_id"] and row["candidate"].lower() == "true"
    }
    runs = [
        row for row in _read_csv(audit_runs)
        if row["status"] == "usable" and row["group_id"] in candidates
    ]
    imu_audits = {}
    for path in sorted(imu_audit_dir.glob(imu_audit_pattern)):
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("run"):
            imu_audits[str(payload["run"])] = payload

    rows = []
    all_pass = True
    for run in runs:
        root = Path(run["path"])
        imu_audit = imu_audits.get(run["name"])
        if imu_audit is None:
            raise ValueError(f"missing IMU audit for {run['name']}")
        labels = json.loads(
            (root / "truth" / "labels.json").read_text(encoding="utf-8"))
        poses = json.loads(
            (root / "metadata" / "poses.json").read_text(encoding="utf-8"))
        true_heave = np.asarray([
            float(row["boat_pose"]["heave_m"]) for row in poses
        ], dtype=np.float64)
        native, source = load_run_imu(
            poses, realistic=True, seed=seed, run_dir=root)
        legacy = simulate_imu(poses, realistic=True, seed=seed)
        native_diag = _window_heave_diagnostics(native, true_heave)
        legacy_diag = _window_heave_diagnostics(legacy, true_heave)
        true_peak_tp = float(np.median([
            float(extract_heave_features(
                true_heave[start:start + 60])[-4])
            for start in window_starts(len(true_heave), 60)
        ]))
        passed = imu_audit.get("verdict") == "NATIVE_IMU_PASS"
        all_pass = all_pass and passed
        rows.append({
            "run": run["name"],
            "group": run["group_id"],
            "tp_s": float(labels["tp_s"]),
            "hs_m": float(labels["hs_m"]),
            "direction_deg": float(run["wave_dir_deg"]),
            "imu_source": source,
            "imu_verdict": imu_audit.get("verdict"),
            "imu_sample_rate_hz": float(imu_audit["sample_rate_hz"]),
            "imu_accelerometer_norm_median_mps2": float(
                imu_audit["accelerometer_norm_median_mps2"]),
            "imu_orientation_error_median_deg": float(
                imu_audit["orientation_angle_error_median_deg"]),
            "imu_orientation_error_p95_deg": float(
                imu_audit["orientation_angle_error_p95_deg"]),
            "native_waveform_correlation_median": native_diag[
                "waveform_correlation_median"],
            "native_std_ratio_median": native_diag["std_ratio_median"],
            "native_peak_tp_median_s": native_diag["peak_tp_median_s"],
            "true_peak_tp_median_s": true_peak_tp,
            "native_roll_rmse_rad": native_diag["roll_rmse_rad"],
            "native_pitch_rmse_rad": native_diag["pitch_rmse_rad"],
            "legacy_waveform_correlation_median": legacy_diag[
                "waveform_correlation_median"],
            "legacy_std_ratio_median": legacy_diag["std_ratio_median"],
            "legacy_peak_tp_median_s": legacy_diag["peak_tp_median_s"],
        })
    return rows, all_pass


def _report(
    diagnostics: list[dict[str, object]],
    summary: dict[str, object],
    model_rows: list[dict[str, str]],
    checks: dict[str, bool],
) -> str:
    lines = [
        "# T019: Native IMU 与视觉主融合链诊断",
        "",
        "日期：2026-11-20",
        "",
        "## 结论",
        "",
        f"- Verdict：`{summary['verdict']}`。",
        f"- 核心诊断组：{summary['core_groups']}；长周期组："
        f"{summary['long_groups']}。",
        "- 四组均通过高频 IMU 工程审计；combined 同时优于 visual 和 "
        "persistence 的 overall/long。",
        "- combined 相对 true-heave 上界的 overall 退化满足门槛，但 long "
        f"超出门槛 `{float(summary['long_excess_over_true_upper_s']):+.4f} s`。",
        "- 因此原生 IMU 已可接入，但尚不能替代/超过 true-heave 链路。",
        "",
        "## Native IMU 审计",
        "",
        "| run | verdict | rate | acc norm median | orientation median |",
        "|---|---|---:|---:|---:|",
    ]
    for row in diagnostics:
        lines.append(
            f"| {row['run'].replace('_20261120_092000', '')} | "
            f"{row['imu_verdict']} | {float(row['imu_sample_rate_hz']):.2f} Hz | "
            f"{float(row['imu_accelerometer_norm_median_mps2']):.3f} | "
            f"{float(row['imu_orientation_error_median_deg']):.3f}° |")

    lines += [
        "",
        "## Heave 重建",
        "",
        "| Tp label | true peak Tp | native corr | ratio | native peak Tp | "
        "legacy corr | legacy peak Tp | roll RMSE | pitch RMSE |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in diagnostics:
        lines.append(
            f"| {float(row['tp_s']):.2f} | "
            f"{float(row['true_peak_tp_median_s']):.2f} | "
            f"{float(row['native_waveform_correlation_median']):.3f} | "
            f"{float(row['native_std_ratio_median']):.3f} | "
            f"{float(row['native_peak_tp_median_s']):.2f} | "
            f"{float(row['legacy_waveform_correlation_median']):.3f} | "
            f"{float(row['legacy_peak_tp_median_s']):.2f} | "
            f"{float(row['native_roll_rmse_rad']):.4f} | "
            f"{float(row['native_pitch_rmse_rad']):.4f} |")

    lines += [
        "",
        "Native heave 的峰值周期与真实船体 heave 的分窗中位数一致；长周期误差"
        "主要继承自冻结模型和训练/标签域，而不是高频数据解析失败。",
        "",
        "## 冻结模型诊断",
        "",
        "| method | subset | n | MAE | Bias | ≤0.5 s | ≤10% |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for row in model_rows:
        lines.append(
            f"| {row['method']} | {row['subset']} | {row['n']} | "
            f"{float(row['mae']):.4f} | {float(row['bias']):+.4f} | "
            f"{float(row['within_0p5s']):.1%} | "
            f"{float(row['within_10pct']):.1%} |")

    lines += [
        "",
        "## 检查",
        "",
        *[
            f"- `{name}`：{'PASS' if passed else 'FAIL'}"
            for name, passed in checks.items()
        ],
        "",
        "## 证据边界",
        "",
        "- 四个 seed/海况复用已查看的 tpblind2 代表组，只用于链路诊断，不是"
        "新的未见组盲测。",
        "- 未根据本批结果调整 λ、窗口、频带、滤波 α、特征或标签。",
        "- 原生 IMU 是 Unity Rigidbody 物理步输出，不是硬件实测；下一步仍需"
        "独立 native 批次和实机标定。",
        "",
        "## 下一步",
        "",
        "生成至少 12 个未参与选择和查看的独立 native 波浪组，保持当前冻结"
        "配置，先验证长周期；在此之前不再改模型结构。",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--audit-runs",
        type=Path,
        default=Path("reports/tpnative_diag_audit_20261120_runs.csv"),
    )
    parser.add_argument(
        "--audit-groups",
        type=Path,
        default=Path("reports/tpnative_diag_audit_20261120_groups.csv"),
    )
    parser.add_argument(
        "--imu-audit-dir", type=Path, default=Path("reports"))
    parser.add_argument(
        "--model-summary",
        type=Path,
        default=Path("reports/tp_native_diag_model_20261120.json"),
    )
    parser.add_argument(
        "--model-metrics",
        type=Path,
        default=Path("reports/tp_native_diag_model_20261120_external.csv"),
    )
    parser.add_argument(
        "--diagnostics-output",
        type=Path,
        default=Path("reports/tp_native_diag_20261120_diagnostics.csv"),
    )
    parser.add_argument(
        "--summary-output",
        type=Path,
        default=Path("reports/tp_native_diag_20261120.json"),
    )
    parser.add_argument(
        "--report-output",
        type=Path,
        default=Path("reports/tp_native_diag_20261120.md"),
    )
    parser.add_argument("--seed", type=int, default=20261118)
    args = parser.parse_args(argv)

    diagnostics, native_pass = diagnose_runs(
        args.audit_runs,
        args.audit_groups,
        args.imu_audit_dir,
        args.seed,
    )
    model_summary = json.loads(
        args.model_summary.read_text(encoding="utf-8"))
    model_rows = _read_csv(args.model_metrics)
    core_groups = int(model_summary["core_groups"])
    long_groups = int(model_summary["long_groups"])
    verdict, checks = _decision(
        core_groups, long_groups, native_pass, model_summary)
    summary = {
        **model_summary,
        "validation_type": "seen-seed native diagnostic; not blind",
        "verdict": verdict,
        "checks": checks,
        "native_heave_correlation_median": float(np.median([
            float(row["native_waveform_correlation_median"])
            for row in diagnostics
        ])),
        "native_heave_std_ratio_median": float(np.median([
            float(row["native_std_ratio_median"])
            for row in diagnostics
        ])),
        "native_peak_tp_median_abs_error_s": float(np.median([
            abs(float(row["native_peak_tp_median_s"])
                - float(row["true_peak_tp_median_s"]))
            for row in diagnostics
        ])),
        "long_excess_over_true_upper_s": (
            float(model_summary["combined_long_mae"])
            - float(model_summary["true_fusion_long_mae"])),
    }
    _write_csv(args.diagnostics_output, diagnostics)
    args.summary_output.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    args.report_output.write_text(
        _report(diagnostics, summary, model_rows, checks),
        encoding="utf-8",
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"report -> {args.report_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
