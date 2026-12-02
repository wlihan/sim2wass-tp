"""Compare integrated-heave and acceleration-equivalent heave features."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np
from scipy.signal import detrend, welch

from .tp_context_audit import default_splits, is_main_run
from .tp_error_anatomy import _read_csv, _write_csv
from .tp_external_validation import (
    _metrics as _external_metrics,
    _persistence_rows,
    load_validation_data,
)
from .tp_heave_upper_bound import (
    DT_S,
    LAMBDA,
    FREQUENCY_HIGH_HZ,
    FREQUENCY_LOW_HZ,
    window_starts,
)
from .tp_imu_chain import _build_heave_matrix, load_run_imu
from .tp_nonlinear_comparison import (
    _group_indices,
    _group_metric,
    _ridge_fit,
    _ridge_predict,
    load_data,
)


HEAVE_HIGHPASS_HZ = 0.05


def acceleration_equivalent_features(
    acceleration: np.ndarray,
    sequence_length: int = 60,
) -> np.ndarray:
    values = detrend(np.asarray(acceleration, dtype=np.float64), type="linear")
    nperseg = min(sequence_length, len(values))
    frequency, power = welch(
        values,
        fs=1.0 / DT_S,
        window="hann",
        nperseg=nperseg,
        noverlap=nperseg // 2,
        nfft=128,
        detrend=False,
        scaling="density",
    )
    heave_power = np.full_like(power, 1e-20)
    valid = frequency >= HEAVE_HIGHPASS_HZ
    omega = 2.0 * np.pi * frequency[valid]
    heave_power[valid] = np.maximum(power[valid], 1e-20) / (omega ** 4)
    band = (
        (frequency >= FREQUENCY_LOW_HZ)
        & (frequency <= FREQUENCY_HIGH_HZ)
    )
    band_frequency = frequency[band]
    band_power = np.maximum(heave_power[band], 1e-20)
    if len(band_power) < 4:
        raise ValueError("too few acceleration PSD bins")
    normalized = band_power / band_power.sum()
    peak_index = int(np.argmax(band_power))
    peak_frequency = float(band_frequency[peak_index])
    centroid = float(np.sum(band_frequency * normalized))
    bandwidth = float(np.sqrt(np.sum(
        (band_frequency - centroid) ** 2 * normalized)))
    entropy = float(
        -np.sum(normalized * np.log(normalized))
        / math.log(len(normalized))
    )
    return np.asarray([
        *np.log10(band_power),
        peak_frequency,
        1.0 / max(peak_frequency, 1e-8),
        centroid,
        bandwidth,
        entropy,
    ], dtype=np.float32)


def _build_acceleration_matrix(
    audit_runs: Path,
    audit_groups: Path,
    validation: bool,
    seed: int,
    imu_mode: str = "auto",
) -> np.ndarray:
    if validation:
        visual = load_validation_data(audit_runs, audit_groups)
        candidates = {
            row["group_id"] for row in _read_csv(audit_groups)
            if row["candidate"].lower() == "true"
        }
        runs = [
            row for row in _read_csv(audit_runs)
            if row["status"] == "usable" and row["group_id"] in candidates
        ]
    else:
        visual = load_data(audit_runs, audit_groups)
        runs = [
            row for row in _read_csv(audit_runs)
            if row["status"] == "usable"
            and row["group_id"]
            and is_main_run(row["name"])
        ]
    matrices = []
    for run_index, run in enumerate(runs):
        path = Path(run["path"])
        poses = json.loads(
            (path / "metadata" / "poses.json").read_text(encoding="utf-8"))
        simulation, _ = load_run_imu(
            poses,
            realistic=True,
            seed=seed + 1000 + run_index,
            run_dir=path,
            imu_mode=imu_mode,
        )
        acceleration = simulation["vertical_acceleration"]
        starts = window_starts(len(acceleration), sequence_length=60)
        matrices.append(np.stack([
            acceleration_equivalent_features(
                acceleration[start:start + 60], 60)
            for start in starts
        ]))
    matrix = np.concatenate(matrices, axis=0)
    if len(matrix) != len(visual["truth"]):
        raise ValueError("acceleration/visual row count mismatch")
    return matrix


def _predict(
    X_train: np.ndarray,
    y_train: np.ndarray,
    X_all: np.ndarray,
    rows: np.ndarray,
) -> np.ndarray:
    model = _ridge_fit(X_train, y_train, LAMBDA)
    output = np.full(len(X_all), np.nan, dtype=np.float64)
    output[rows] = _ridge_predict(X_all[rows], model)
    return output


def _metric(
    groups: list[str],
    group_rows: dict[str, np.ndarray],
    truth: np.ndarray,
    prediction: np.ndarray,
) -> dict[str, float | int]:
    return _group_metric(groups, group_rows, truth, prediction)


def _decision(summary: dict[str, object]) -> str:
    baseline_overall = float(summary["integrated_overall_mae"])
    baseline_long = float(summary["integrated_long_mae"])

    def passes(prefix: str) -> bool:
        return (
            float(summary[f"{prefix}_overall_mae"]) <= baseline_overall + 0.02
            and float(summary[f"{prefix}_long_mae"]) <= baseline_long - 0.03
            and float(summary[f"{prefix}_overall_mae"])
            < float(summary["visual_overall_mae"])
            and float(summary[f"{prefix}_long_mae"])
            < float(summary["visual_long_mae"])
            and float(summary[f"{prefix}_long_mae"])
            < float(summary["persistence_long_mae"])
        )

    if passes("acc"):
        return "ACCEL_SPECTRUM_SUPPORTED"
    if passes("combined"):
        return "ACCEL_PLUS_INTEGRATION_SUPPORTED"
    return "ACCEL_SPECTRUM_NOT_SUPPORTED"


def run(
    reports: Path,
    development_audit_runs: Path,
    development_audit_groups: Path,
    validation_audit_runs: Path,
    validation_audit_groups: Path,
    t016_reference: Path,
    seed: int = 20261118,
) -> tuple[list[dict[str, object]], list[dict[str, object]], dict[str, object]]:
    development = load_data(
        development_audit_runs, development_audit_groups)
    integrated_dev, _ = _build_heave_matrix(
        development_audit_runs,
        development_audit_groups,
        validation=False,
        realistic=True,
        seed=seed,
    )
    acceleration_dev = _build_acceleration_matrix(
        development_audit_runs,
        development_audit_groups,
        validation=False,
        seed=seed,
    )
    visual = development["X"]
    matrices = {
        "visual": visual,
        "integrated": np.concatenate([visual, integrated_dev], axis=1),
        "acc": np.concatenate([visual, acceleration_dev], axis=1),
        "combined": np.concatenate(
            [visual, integrated_dev, acceleration_dev], axis=1),
    }

    split_rows = []
    for split in default_splits(reports):
        summary = _read_csv(split.summary)
        if len(summary) != 1:
            raise ValueError(f"{split.summary}: expected one summary row")
        selected = summary[0]["selected"].split(";")
        holdout = summary[0]["holdout"].split(";")
        train_rows = _group_indices(selected, development["group_rows"])
        test_rows = _group_indices(holdout, development["group_rows"])
        for method, matrix in matrices.items():
            prediction = _predict(
                matrix[train_rows],
                development["truth"][train_rows],
                matrix,
                test_rows,
            )
            metric = _metric(
                holdout,
                development["group_rows"],
                development["truth"],
                prediction,
            )
            split_rows.append({
                "split": split.name,
                "method": method,
                **metric,
            })

    validation = load_validation_data(
        validation_audit_runs, validation_audit_groups)
    integrated_val, _ = _build_heave_matrix(
        validation_audit_runs,
        validation_audit_groups,
        validation=True,
        realistic=True,
        seed=seed,
    )
    acceleration_val = _build_acceleration_matrix(
        validation_audit_runs,
        validation_audit_groups,
        validation=True,
        seed=seed,
    )
    validation_matrices = {
        "visual": validation["X"],
        "integrated": np.concatenate(
            [validation["X"], integrated_val], axis=1),
        "acc": np.concatenate(
            [validation["X"], acceleration_val], axis=1),
        "combined": np.concatenate(
            [validation["X"], integrated_val, acceleration_val], axis=1),
    }
    dev_rows = _group_indices(
        sorted(development["group_rows"]), development["group_rows"])
    val_rows = _group_indices(
        sorted(validation["group_rows"]), validation["group_rows"])
    external_rows = []
    external_metrics = {}
    for method, matrix in validation_matrices.items():
        model = _ridge_fit(
            matrices[method][dev_rows],
            development["truth"][dev_rows],
            LAMBDA,
        )
        prediction = np.full(
            len(validation["truth"]), np.nan, dtype=np.float64)
        prediction[val_rows] = _ridge_predict(
            matrix[val_rows], model)
        for subset, min_tp in (("all", 0.0), ("tp>=7.5", 7.5)):
            groups = [
                group for group in sorted(validation["group_rows"])
                if float(validation["group_tp"][group]) >= min_tp
            ]
            metric = _metric(
                groups,
                validation["group_rows"],
                validation["truth"],
                prediction,
            )
            external_metrics[(method, subset)] = metric
            external_rows.append({
                "method": method,
                "subset": subset,
                **metric,
            })

    persistence = _persistence_rows(validation, development)
    for subset, min_tp in (("all", 0.0), ("tp>=7.5", 7.5)):
        metric = _external_metrics(persistence, min_tp)
        external_metrics[("persistence", subset)] = metric
        external_rows.append({
            "method": "persistence",
            "subset": subset,
            **metric,
        })

    reference = json.loads(t016_reference.read_text(encoding="utf-8"))
    integrated_all = external_metrics[("integrated", "all")]
    integrated_long = external_metrics[("integrated", "tp>=7.5")]
    if (
        abs(float(integrated_all["mae"])
            - float(reference["realistic_fusion_overall_mae"])) > 1e-4
        or abs(float(integrated_long["mae"])
               - float(reference["realistic_fusion_long_mae"])) > 1e-4
    ):
        raise ValueError("integrated T016 reference did not reproduce")

    visual_all = external_metrics[("visual", "all")]
    visual_long = external_metrics[("visual", "tp>=7.5")]
    acc_all = external_metrics[("acc", "all")]
    acc_long = external_metrics[("acc", "tp>=7.5")]
    combined_all = external_metrics[("combined", "all")]
    combined_long = external_metrics[("combined", "tp>=7.5")]
    persistence_long = external_metrics[("persistence", "tp>=7.5")]
    summary = {
        "integrated_overall_mae": float(integrated_all["mae"]),
        "integrated_long_mae": float(integrated_long["mae"]),
        "visual_overall_mae": float(visual_all["mae"]),
        "visual_long_mae": float(visual_long["mae"]),
        "acc_overall_mae": float(acc_all["mae"]),
        "acc_long_mae": float(acc_long["mae"]),
        "combined_overall_mae": float(combined_all["mae"]),
        "combined_long_mae": float(combined_long["mae"]),
        "persistence_long_mae": float(persistence_long["mae"]),
    }
    summary["verdict"] = _decision(summary)
    return split_rows, external_rows, summary


def _report(
    split_rows: list[dict[str, object]],
    external_rows: list[dict[str, object]],
    summary: dict[str, object],
) -> str:
    lines = [
        "# T017: 加速度谱与积分 heave 对比",
        "",
        "日期：2026-11-18",
        "",
        "## 结论",
        "",
        f"- Verdict：`{summary['verdict']}`。",
        "- tpblind overall MAE：integrated "
        f"`{float(summary['integrated_overall_mae']):.4f}`，acc "
        f"`{float(summary['acc_overall_mae']):.4f}`，combined "
        f"`{float(summary['combined_overall_mae']):.4f} s`。",
        "- tpblind long MAE：integrated "
        f"`{float(summary['integrated_long_mae']):.4f}`，acc "
        f"`{float(summary['acc_long_mae']):.4f}`，combined "
        f"`{float(summary['combined_long_mae']):.4f} s`。",
        "",
        "## tpblind",
        "",
        "| method | subset | n | MAE | RMSE | MAPE | R2 | Bias | ≤0.5 s | ≤10% |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in external_rows:
        lines.append(
            f"| {row['method']} | {row['subset']} | {row['n']} | "
            f"{float(row['mae']):.4f} | {float(row['rmse']):.4f} | "
            f"{float(row['mape']):.1%} | {float(row['r2']):.3f} | "
            f"{float(row['bias']):+.3f} | "
            f"{float(row['within_0p5s']):.1%} | "
            f"{float(row['within_10pct']):.1%} |")

    lines += [
        "",
        "## 判定",
        "",
        "- Acc-spectrum 必须相对 integrated：overall 退化≤0.02 s、long 改善≥0.03 s。",
        "- 候选还必须优于 visual，且 long 优于 persistence。",
        "- 若 acc 单支失败而 combined 通过，则采用联合候选。",
        "",
        "## 限制",
        "",
        "- Acceleration-equivalent PSD 不包含时域相位，适合当前 PSD ridge。",
        "- 未搜索频率变换指数、cutoff 或特征维度。",
        "- tpblind 已查看，本报告只作开发诊断。",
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
        "--t016-reference",
        type=Path,
        default=Path("reports/tp_imu_chain_20261118.json"),
    )
    parser.add_argument(
        "--split-output",
        type=Path,
        default=Path("reports/tp_acceleration_spectrum_20261118_splits.csv"),
    )
    parser.add_argument(
        "--external-output",
        type=Path,
        default=Path("reports/tp_acceleration_spectrum_20261118_external.csv"),
    )
    parser.add_argument(
        "--summary-output",
        type=Path,
        default=Path("reports/tp_acceleration_spectrum_20261118.json"),
    )
    parser.add_argument(
        "--report-output",
        type=Path,
        default=Path("reports/tp_acceleration_spectrum_20261118.md"),
    )
    parser.add_argument("--seed", type=int, default=20261118)
    args = parser.parse_args(argv)

    split_rows, external_rows, summary = run(
        args.reports,
        args.development_audit_runs,
        args.development_audit_groups,
        args.validation_audit_runs,
        args.validation_audit_groups,
        args.t016_reference,
        args.seed,
    )
    _write_csv(args.split_output, split_rows)
    _write_csv(args.external_output, external_rows)
    args.summary_output.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    args.report_output.write_text(
        _report(split_rows, external_rows, summary), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"report -> {args.report_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
