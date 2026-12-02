"""Stress-test the frozen visual+heave Tp model with corrupted IMU signals."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np

from .tp_error_anatomy import _read_csv, _write_csv
from .tp_external_validation import (
    _metrics as _external_metrics,
    _persistence_rows,
    load_validation_data,
)
from .tp_heave_upper_bound import (
    DT_S,
    LAMBDA,
    build_development_heave,
    extract_heave_features,
    window_starts,
)
from .tp_nonlinear_comparison import (
    _group_indices,
    _group_metric,
    _ridge_fit,
    _ridge_predict,
    load_data,
)


REFERENCE_JSON = "reports/tp_blind_fusion_20261118.json"
CONDITIONS = {
    "clean": {},
    "noise_0p01": {"noise_std_m": 0.01},
    "noise_0p03": {"noise_std_m": 0.03},
    "noise_0p05": {"noise_std_m": 0.05},
    "gain_m5": {"gain": 0.95},
    "gain_p5": {"gain": 1.05},
    "gain_m10": {"gain": 0.90},
    "gain_p10": {"gain": 1.10},
    "latency_0p5": {"latency_s": 0.5},
    "latency_1p0": {"latency_s": 1.0},
    "dropout_5": {"dropout": 0.05},
    "dropout_10": {"dropout": 0.10},
    "drift_0p02": {"drift_std_m": 0.02},
    "typical": {
        "gain": 1.05,
        "noise_std_m": 0.01,
        "latency_s": 0.5,
        "dropout": 0.05,
    },
    "severe": {
        "gain": 1.10,
        "noise_std_m": 0.03,
        "latency_s": 1.0,
        "dropout": 0.10,
        "drift_std_m": 0.02,
    },
}


def corrupt_heave(
    heave: np.ndarray,
    transform: dict[str, float],
    seed: int,
) -> np.ndarray:
    values = np.asarray(heave, dtype=np.float64).copy()
    rng = np.random.default_rng(seed)
    values *= float(transform.get("gain", 1.0))
    drift_std = float(transform.get("drift_std_m", 0.0))
    if drift_std > 0.0:
        walk = np.cumsum(rng.normal(0.0, 1.0, len(values)))
        walk -= walk.mean()
        scale = walk.std()
        if scale > 1e-12:
            values += walk / scale * drift_std
    noise_std = float(transform.get("noise_std_m", 0.0))
    if noise_std > 0.0:
        values += rng.normal(0.0, noise_std, len(values))
    dropout = float(transform.get("dropout", 0.0))
    if dropout > 0.0:
        missing = rng.random(len(values)) < dropout
        if missing.any() and (~missing).any():
            indices = np.arange(len(values))
            values[missing] = np.interp(
                indices[missing],
                indices[~missing],
                values[~missing],
            )
    latency_s = float(transform.get("latency_s", 0.0))
    if latency_s > 0.0:
        samples = int(round(latency_s / DT_S))
        if samples > 0:
            values = np.pad(values, (samples, 0), mode="edge")[:len(values)]
    return values


def _validation_heave(
    audit_runs: Path,
    audit_groups: Path,
    transform: dict[str, float],
    seed: int,
    sequence_length: int = 60,
) -> np.ndarray:
    validation = load_validation_data(
        audit_runs, audit_groups, sequence_length)
    candidates = {
        row["group_id"] for row in _read_csv(audit_groups)
        if row["candidate"].lower() == "true"
    }
    runs = [
        row for row in _read_csv(audit_runs)
        if row["status"] == "usable" and row["group_id"] in candidates
    ]
    output = []
    for run_index, run in enumerate(runs):
        path = Path(run["path"])
        poses = json.loads(
            (path / "metadata" / "poses.json").read_text(encoding="utf-8"))
        heave = np.asarray([
            float(pose["boat_pose"]["heave_m"]) for pose in poses
        ], dtype=np.float64)
        corrupted = corrupt_heave(
            heave, transform, seed + run_index)
        starts = window_starts(len(corrupted), sequence_length)
        temporal = np.load(
            path / "cache"
            / f"temporal_cam0_s192_T{sequence_length}_S32_c00000.npy",
            mmap_mode="r",
        )
        if len(starts) != len(temporal):
            raise ValueError(f"{run['name']}: heave/cache window mismatch")
        output.append(np.stack([
            extract_heave_features(
                corrupted[start:start + sequence_length],
                sequence_length,
            )
            for start in starts
        ]))
    matrix = np.concatenate(output, axis=0)
    if len(matrix) != len(validation["truth"]):
        raise ValueError("corrupted heave/visual row count mismatch")
    return matrix


def _metric_rows(
    method: str,
    condition: str,
    validation: dict[str, object],
    prediction: np.ndarray,
) -> list[dict[str, object]]:
    output = []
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
        output.append({
            "condition": condition,
            "method": method,
            "subset": subset,
            **metric,
        })
    return output


def _condition_passes(
    rows: list[dict[str, object]],
    condition: str,
) -> bool:
    by_key = {
        (str(row["condition"]), str(row["method"]), str(row["subset"])): row
        for row in rows
    }
    clean = {
        subset: by_key[("clean", "visual+heave", subset)]
        for subset in ("all", "tp>=7.5")
    }
    current = {
        subset: by_key[(condition, "visual+heave", subset)]
        for subset in ("all", "tp>=7.5")
    }
    visual = {
        subset: by_key[(condition, "visual", subset)]
        for subset in ("all", "tp>=7.5")
    }
    overall_degradation = (
        float(current["all"]["mae"]) - float(clean["all"]["mae"]))
    long_degradation = (
        float(current["tp>=7.5"]["mae"])
        - float(clean["tp>=7.5"]["mae"]))
    return (
        overall_degradation <= 0.10
        and long_degradation <= 0.20
        and float(current["all"]["mae"]) < float(visual["all"]["mae"])
        and float(current["tp>=7.5"]["mae"])
        < float(visual["tp>=7.5"]["mae"])
    )


def run(
    reports: Path,
    development_audit_runs: Path,
    development_audit_groups: Path,
    validation_audit_runs: Path,
    validation_audit_groups: Path,
    reference_json: Path,
    seed: int = 20261118,
) -> tuple[
    list[dict[str, object]],
    list[dict[str, object]],
    dict[str, object],
]:
    development = load_data(
        development_audit_runs, development_audit_groups)
    development_heave = build_development_heave(
        development_audit_runs, development_audit_groups)
    full_rows = _group_indices(
        sorted(development["group_rows"]), development["group_rows"])
    visual = development["X"]
    fused = np.concatenate([visual, development_heave], axis=1)
    visual_model = _ridge_fit(
        visual[full_rows], development["truth"][full_rows], LAMBDA)
    fusion_model = _ridge_fit(
        fused[full_rows], development["truth"][full_rows], LAMBDA)

    validation = load_validation_data(
        validation_audit_runs, validation_audit_groups)
    visual_prediction = np.full(
        len(validation["truth"]), np.nan, dtype=np.float64)
    validation_rows = _group_indices(
        sorted(validation["group_rows"]), validation["group_rows"])
    visual_prediction[validation_rows] = _ridge_predict(
        validation["X"][validation_rows], visual_model)

    condition_rows = []
    prediction_rows = []
    for condition_index, (condition, transform) in enumerate(CONDITIONS.items()):
        heave = _validation_heave(
            validation_audit_runs,
            validation_audit_groups,
            transform,
            seed + condition_index * 1000,
        )
        fused_prediction = np.full(
            len(validation["truth"]), np.nan, dtype=np.float64)
        fused_prediction[validation_rows] = _ridge_predict(
            np.concatenate(
                [validation["X"], heave], axis=1)[validation_rows],
            fusion_model,
        )
        condition_rows.extend(_metric_rows(
            "visual", condition, validation, visual_prediction))
        condition_rows.extend(_metric_rows(
            "visual+heave", condition, validation, fused_prediction))
        prediction_rows.extend([
            {
                "condition": condition,
                "method": "visual+heave",
                "group": group,
                "tp_truth": float(np.mean(validation["truth"][rows])),
                "tp_pred": float(np.mean(fused_prediction[rows])),
                "error": float(
                    np.mean(fused_prediction[rows])
                    - np.mean(validation["truth"][rows])),
            }
            for group, rows in sorted(validation["group_rows"].items())
        ])

    persistence = _persistence_rows(validation, development)
    for condition in CONDITIONS:
        for subset, min_tp in (("all", 0.0), ("tp>=7.5", 7.5)):
            metric = _external_metrics(persistence, min_tp)
            condition_rows.append({
                "condition": condition,
                "method": "persistence",
                "subset": subset,
                **metric,
            })

    clean_rows = [
        row for row in condition_rows
        if row["condition"] == "clean" and row["method"] == "visual+heave"
    ]
    clean_all = next(row for row in clean_rows if row["subset"] == "all")
    clean_long = next(
        row for row in clean_rows if row["subset"] == "tp>=7.5")
    reference = json.loads(reference_json.read_text(encoding="utf-8"))
    if (
        abs(float(clean_all["mae"])
            - float(reference["fusion_external_overall_mae"])) > 1e-4
        or abs(float(clean_long["mae"])
               - float(reference["fusion_external_long_mae"])) > 1e-4
    ):
        raise ValueError("clean condition does not reproduce T013 fusion")

    typical_ok = _condition_passes(condition_rows, "typical")
    severe_ok = _condition_passes(condition_rows, "severe")
    if typical_ok and severe_ok:
        verdict = "IMU_ROBUST"
    elif typical_ok:
        verdict = "IMU_TYPICAL_ONLY"
    else:
        verdict = "IMU_FRAGILE"

    summary = {
        "verdict": verdict,
        "typical_condition_passed": typical_ok,
        "severe_condition_passed": severe_ok,
        "conditions": list(CONDITIONS),
        "clean_fusion_overall_mae": float(clean_all["mae"]),
        "clean_fusion_long_mae": float(clean_long["mae"]),
        "corruption_seed": seed,
    }
    return condition_rows, prediction_rows, summary


def _report(
    condition_rows: list[dict[str, object]],
    summary: dict[str, object],
) -> str:
    by_key = {
        (str(row["condition"]), str(row["method"]), str(row["subset"])): row
        for row in condition_rows
    }
    clean_all = float(summary["clean_fusion_overall_mae"])
    clean_long = float(summary["clean_fusion_long_mae"])
    lines = [
        "# T015: IMU 鲁棒性",
        "",
        "日期：2026-11-18",
        "",
        "## 结论",
        "",
        f"- Verdict：`{summary['verdict']}`。",
        f"- Typical passed：`{summary['typical_condition_passed']}`；"
        f"severe passed：`{summary['severe_condition_passed']}`。",
        f"- Clean fusion：overall `{clean_all:.4f} s`，"
        f"long `{clean_long:.4f} s`。",
        "",
        "## 逐条件结果",
        "",
        "| condition | fusion overall | Δoverall | fusion long | Δlong | "
        "visual long | persistence long |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for condition in summary["conditions"]:
        fusion_all = by_key[(condition, "visual+heave", "all")]
        fusion_long = by_key[(condition, "visual+heave", "tp>=7.5")]
        visual_long = by_key[(condition, "visual", "tp>=7.5")]
        persistence_long = by_key[(condition, "persistence", "tp>=7.5")]
        lines.append(
            f"| {condition} | {float(fusion_all['mae']):.4f} | "
            f"{float(fusion_all['mae']) - clean_all:+.4f} | "
            f"{float(fusion_long['mae']):.4f} | "
            f"{float(fusion_long['mae']) - clean_long:+.4f} | "
            f"{float(visual_long['mae']):.4f} | "
            f"{float(persistence_long['mae']):.4f} |")

    lines += [
        "",
        "## 判定规则",
        "",
        "- Typical 和 severe 同时满足：overall 退化≤0.10 s、long 退化≤0.20 s，"
        "且 fusion 仍优于 visual，则为 `IMU_ROBUST`。",
        "- 仅 typical 满足为 `IMU_TYPICAL_ONLY`。",
        "- Typical 失败为 `IMU_FRAGILE`。",
        "",
        "## 限制",
        "",
        "- 这是对真值 heave 的合成腐化，不等价于真实 IMU 的加速度积分误差。",
        "- tpblind 已在前序任务使用，本报告只作鲁棒性诊断。",
        "- 未重新训练或调整模型。",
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
        default=Path("reports/tpblind_audit_20261118_runs.csv"),
    )
    parser.add_argument(
        "--validation-audit-groups",
        type=Path,
        default=Path("reports/tpblind_audit_20261118_groups.csv"),
    )
    parser.add_argument(
        "--reference-json",
        type=Path,
        default=Path("reports/tp_blind_fusion_20261118.json"),
    )
    parser.add_argument(
        "--metrics-output",
        type=Path,
        default=Path("reports/tp_imu_robustness_20261118.csv"),
    )
    parser.add_argument(
        "--predictions-output",
        type=Path,
        default=Path("reports/tp_imu_robustness_20261118_predictions.csv"),
    )
    parser.add_argument(
        "--summary-output",
        type=Path,
        default=Path("reports/tp_imu_robustness_20261118.json"),
    )
    parser.add_argument(
        "--report-output",
        type=Path,
        default=Path("reports/tp_imu_robustness_20261118.md"),
    )
    parser.add_argument("--seed", type=int, default=20261118)
    args = parser.parse_args(argv)

    rows, predictions, summary = run(
        args.reports,
        args.development_audit_runs,
        args.development_audit_groups,
        args.validation_audit_runs,
        args.validation_audit_groups,
        args.reference_json,
        args.seed,
    )
    _write_csv(args.metrics_output, rows)
    _write_csv(args.predictions_output, predictions)
    args.summary_output.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    args.report_output.write_text(_report(rows, summary), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"report -> {args.report_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
