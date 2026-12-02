"""Quantify heave-only and visual+heave Tp prediction with frozen ridge."""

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
from .tp_nonlinear_comparison import (
    _group_indices,
    _group_metric,
    _ridge_fit,
    _ridge_predict,
    load_data,
    paired_bootstrap_abs_difference,
)


DEFAULT_SEQUENCE_LENGTH = 60
STRIDE = 32
DT_S = 0.5
LAMBDA = 30.0
FREQUENCY_LOW_HZ = 0.08
FREQUENCY_HIGH_HZ = 0.40
EXPECTED_VISUAL_MEAN_MAE = 0.6391932836271021
HEAVE_MIN_GAIN_S = 0.05


def window_starts(
    n_frames: int,
    sequence_length: int = DEFAULT_SEQUENCE_LENGTH,
) -> list[int]:
    return list(range(
        0, n_frames - sequence_length + 1, STRIDE))


def extract_heave_features(
    heave: np.ndarray,
    sequence_length: int = DEFAULT_SEQUENCE_LENGTH,
) -> np.ndarray:
    values = detrend(np.asarray(heave, dtype=np.float64), type="linear")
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
    band = (
        (frequency >= FREQUENCY_LOW_HZ)
        & (frequency <= FREQUENCY_HIGH_HZ)
    )
    band_frequency = frequency[band]
    band_power = np.maximum(power[band], 1e-12)
    if len(band_power) < 4:
        raise ValueError("too few heave PSD bins")
    normalized = band_power / band_power.sum()
    peak_index = int(np.argmax(band_power))
    peak_frequency = float(band_frequency[peak_index])
    centroid = float(np.sum(band_frequency * normalized))
    bandwidth = float(np.sqrt(np.sum(
        (band_frequency - centroid) ** 2 * normalized)))
    entropy = float(
        -np.sum(normalized * np.log(normalized))
        / math.log(len(normalized)))
    log_psd = np.log10(band_power)
    return np.asarray([
        *log_psd,
        peak_frequency,
        1.0 / max(peak_frequency, 1e-8),
        centroid,
        bandwidth,
        entropy,
    ], dtype=np.float32)


def _heave_windows_for_run(
    run: dict[str, str],
    n_windows: int,
    sequence_length: int,
) -> np.ndarray:
    path = Path(run["path"])
    poses = json.loads(
        (path / "metadata" / "poses.json").read_text(encoding="utf-8"))
    heave = np.asarray([
        float(pose["boat_pose"]["heave_m"]) for pose in poses
    ], dtype=np.float64)
    starts = window_starts(len(heave), sequence_length)
    if len(starts) != n_windows:
        raise ValueError(
            f"{run['name']}: pose windows={len(starts)} cache windows={n_windows}")
    return np.stack([
        extract_heave_features(
            heave[start:start + sequence_length], sequence_length)
        for start in starts
    ])


def build_development_heave(
    audit_runs: Path,
    audit_groups: Path,
    sequence_length: int = DEFAULT_SEQUENCE_LENGTH,
) -> np.ndarray:
    development = load_data(audit_runs, audit_groups, sequence_length)
    runs = [
        row for row in _read_csv(audit_runs)
        if row["status"] == "usable"
        and row["group_id"]
        and is_main_run(row["name"])
    ]
    output = []
    for run in runs:
        temporal = np.load(
            Path(run["path"]) / "cache"
            / f"temporal_cam0_s192_T{sequence_length}_S32_c00000.npy",
            mmap_mode="r",
        )
        output.append(_heave_windows_for_run(
            run, len(temporal), sequence_length))
    heave = np.concatenate(output, axis=0)
    if len(heave) != len(development["truth"]):
        raise ValueError("development heave/visual row count mismatch")
    return heave


def build_validation_heave(
    audit_runs: Path,
    audit_groups: Path,
    sequence_length: int = DEFAULT_SEQUENCE_LENGTH,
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
    for run in runs:
        temporal = np.load(
            Path(run["path"]) / "cache"
            / f"temporal_cam0_s192_T{sequence_length}_S32_c00000.npy",
            mmap_mode="r",
        )
        output.append(_heave_windows_for_run(
            run, len(temporal), sequence_length))
    heave = np.concatenate(output, axis=0)
    if len(heave) != len(validation["truth"]):
        raise ValueError("validation heave/visual row count mismatch")
    return heave


def _fit_predict(
    X_train: np.ndarray,
    y_train: np.ndarray,
    X_all: np.ndarray,
    test_rows: np.ndarray,
) -> np.ndarray:
    model = _ridge_fit(X_train, y_train, LAMBDA)
    output = np.full(X_all.shape[0], np.nan, dtype=np.float64)
    output[test_rows] = _ridge_predict(X_all[test_rows], model)
    return output


def _metric(
    groups: list[str],
    group_rows: dict[str, np.ndarray],
    truth: np.ndarray,
    prediction: np.ndarray,
) -> dict[str, float | int]:
    return _group_metric(groups, group_rows, truth, prediction)


def _decision(summary: dict[str, object]) -> str:
    visual_long = float(summary["visual_external_long_mae"])
    heave_long = float(summary["heave_external_long_mae"])
    fusion_development_ok = (
        float(summary["fusion_development_mean_mae"])
        <= float(summary["visual_development_mean_mae"]) + 1e-12
        and float(summary["fusion_worst_split_degradation_s"]) <= 0.02
    )
    fusion_external_ok = (
        float(summary["fusion_external_overall_gain_s"]) > 0.0
        and float(summary["fusion_external_long_gain_s"]) > 0.0
        and float(summary["fusion_external_hit_drop"]) <= 0.05
    )
    if fusion_development_ok and fusion_external_ok:
        return "HEAVE_HELPS_VISUAL"
    if visual_long - heave_long >= HEAVE_MIN_GAIN_S:
        return "HEAVE_UPPER_BOUND_ONLY"
    return "HEAVE_NOT_INFORMATIVE"


def run(
    reports: Path,
    development_audit_runs: Path,
    development_audit_groups: Path,
    validation_audit_runs: Path,
    validation_audit_groups: Path,
    seed: int = 20261118,
    external_name: str = "tpval20",
    sequence_length: int = DEFAULT_SEQUENCE_LENGTH,
) -> tuple[
    list[dict[str, object]],
    list[dict[str, object]],
    dict[str, object],
]:
    development = load_data(
        development_audit_runs,
        development_audit_groups,
        sequence_length,
    )
    development_heave = build_development_heave(
        development_audit_runs,
        development_audit_groups,
        sequence_length,
    )
    visualization = development["X"]
    fused = np.concatenate([visualization, development_heave], axis=1)

    split_rows = []
    predictions = []
    split_visual_mae = {}
    fusion_degradations = []
    for split in default_splits(reports):
        summary = _read_csv(split.summary)
        if len(summary) != 1:
            raise ValueError(f"{split.summary}: expected one summary row")
        selected = summary[0]["selected"].split(";")
        holdout = summary[0]["holdout"].split(";")
        if set(selected) & set(holdout):
            raise ValueError(f"{split.name}: selected/holdout overlap")
        train_rows = _group_indices(selected, development["group_rows"])
        test_rows = _group_indices(holdout, development["group_rows"])
        matrices = {
            "visual": visualization,
            "heave": development_heave,
            "visual+heave": fused,
        }
        split_metrics = {}
        for method, matrix in matrices.items():
            prediction = _fit_predict(
                matrix[train_rows], development["truth"][train_rows],
                matrix, test_rows)
            metric = _metric(
                holdout, development["group_rows"],
                development["truth"], prediction)
            split_metrics[method] = metric
            split_rows.append({
                "split": split.name,
                "method": method,
                **metric,
            })
            predictions.extend([
                {
                    "split": split.name,
                    "method": method,
                    "group": group,
                    "tp_truth": float(np.mean(development["truth"][
                        development["group_rows"][group]])),
                    "tp_pred": float(np.mean(prediction[
                        development["group_rows"][group]])),
                    "error": float(np.mean(prediction[
                        development["group_rows"][group]])
                        - np.mean(development["truth"][
                            development["group_rows"][group]])),
                }
                for group in holdout
            ])
        split_visual_mae[split.name] = float(split_metrics["visual"]["mae"])
        fusion_degradations.append(
            float(split_metrics["visual+heave"]["mae"])
            - float(split_metrics["visual"]["mae"]))

    visual_mean = float(np.mean(list(split_visual_mae.values())))
    if (
        sequence_length == DEFAULT_SEQUENCE_LENGTH
        and abs(visual_mean - EXPECTED_VISUAL_MEAN_MAE) > 1e-5
    ):
        raise ValueError(
            f"visual baseline mismatch: {visual_mean}")
    development_means = {
        method: float(np.mean([
            float(row["mae"]) for row in split_rows
            if row["method"] == method
        ]))
        for method in ("visual", "heave", "visual+heave")
    }

    validation = load_validation_data(
        validation_audit_runs,
        validation_audit_groups,
        sequence_length,
    )
    validation_heave = build_validation_heave(
        validation_audit_runs,
        validation_audit_groups,
        sequence_length,
    )
    validation_visual = validation["X"]
    validation_fused = np.concatenate(
        [validation_visual, validation_heave], axis=1)
    validation_rows = _group_indices(
        sorted(validation["group_rows"]), validation["group_rows"])
    full_rows = _group_indices(
        sorted(development["group_rows"]), development["group_rows"])
    external_rows = []
    external_predictions = []
    external_metrics = {}
    for method, matrix_dev, matrix_val in (
        ("visual", visualization, validation_visual),
        ("heave", development_heave, validation_heave),
        ("visual+heave", fused, validation_fused),
    ):
        prediction = _fit_predict(
            matrix_dev[full_rows],
            development["truth"][full_rows],
            matrix_val,
            validation_rows,
        )
        for subset, min_tp in (("all", 0.0), ("tp>=7.5", 7.5)):
            groups = [
                group for group in sorted(validation["group_rows"])
                if float(validation["group_tp"][group]) >= min_tp
            ]
            metric = _metric(
                groups, validation["group_rows"],
                validation["truth"], prediction)
            external_metrics[(method, subset)] = metric
            external_rows.append({
                "method": method,
                "subset": subset,
                **metric,
            })
        for group in sorted(validation["group_rows"]):
            rows = validation["group_rows"][group]
            truth = float(np.mean(validation["truth"][rows]))
            pred = float(np.mean(prediction[rows]))
            external_predictions.append({
                "model": method,
                "group": group,
                "tp_truth": truth,
                "tp_pred": pred,
                "error": pred - truth,
            })

    persistence_predictions = _persistence_rows(validation, development)
    for subset, min_tp in (("all", 0.0), ("tp>=7.5", 7.5)):
        metric = _external_metrics(persistence_predictions, min_tp)
        external_metrics[("persistence", subset)] = metric
        external_rows.append({
            "method": "persistence",
            "subset": subset,
            **metric,
        })

    bootstrap = paired_bootstrap_abs_difference(
        external_predictions,
        candidate="visual+heave",
        reference="visual",
        repeats=4000,
        seed=seed,
    )
    visual_all = external_metrics[("visual", "all")]
    visual_long = external_metrics[("visual", "tp>=7.5")]
    heave_long = external_metrics[("heave", "tp>=7.5")]
    fusion_all = external_metrics[("visual+heave", "all")]
    fusion_long = external_metrics[("visual+heave", "tp>=7.5")]
    summary = {
        "external_name": external_name,
        "sequence_length_frames": sequence_length,
        "sequence_duration_s": sequence_length * DT_S,
        "lambda": LAMBDA,
        "heave_feature_dim": int(development_heave.shape[1]),
        "visual_feature_dim": int(visualization.shape[1]),
        "visual_development_mean_mae": development_means["visual"],
        "heave_development_mean_mae": development_means["heave"],
        "fusion_development_mean_mae": development_means["visual+heave"],
        "fusion_worst_split_degradation_s": max(fusion_degradations),
        "visual_external_overall_mae": float(visual_all["mae"]),
        "heave_external_overall_mae": float(
            external_metrics[("heave", "all")]["mae"]),
        "fusion_external_overall_mae": float(fusion_all["mae"]),
        "visual_external_long_mae": float(visual_long["mae"]),
        "heave_external_long_mae": float(heave_long["mae"]),
        "fusion_external_long_mae": float(fusion_long["mae"]),
        "fusion_external_overall_gain_s": (
            float(visual_all["mae"]) - float(fusion_all["mae"])),
        "fusion_external_long_gain_s": (
            float(visual_long["mae"]) - float(fusion_long["mae"])),
        "fusion_external_hit_drop": (
            float(visual_all["within_0p5s"])
            - float(fusion_all["within_0p5s"])),
        "persistence_external_overall_mae": float(
            external_metrics[("persistence", "all")]["mae"]),
        "persistence_external_long_mae": float(
            external_metrics[("persistence", "tp>=7.5")]["mae"]),
        "fusion_vs_persistence_overall_gain_s": (
            float(external_metrics[("persistence", "all")]["mae"])
            - float(fusion_all["mae"])),
        "fusion_vs_persistence_long_gain_s": (
            float(external_metrics[("persistence", "tp>=7.5")]["mae"])
            - float(fusion_long["mae"])),
        "bootstrap": bootstrap,
    }
    summary["verdict"] = _decision(summary)
    external_group_count = int(visual_all["n"])
    external_long_count = int(visual_long["n"])
    external_supported = (
        external_group_count >= 15
        and external_long_count >= 6
        and float(summary["fusion_external_overall_gain_s"]) >= 0.05
        and float(summary["fusion_external_long_gain_s"]) >= 0.10
        and float(bootstrap["ci_low"]) > 0.0
        and float(summary["fusion_external_hit_drop"]) <= 0.05
        and float(summary["fusion_vs_persistence_overall_gain_s"]) >= 0.05
        and float(summary["fusion_vs_persistence_long_gain_s"]) >= 0.05
    )
    summary["external_group_count"] = external_group_count
    summary["external_long_count"] = external_long_count
    summary["external_validation_verdict"] = (
        "FUSION_EXTERNALLY_SUPPORTED"
        if external_supported else "FUSION_NOT_CONFIRMED"
    )
    return split_rows, external_rows, summary


def _report(
    split_rows: list[dict[str, object]],
    external_rows: list[dict[str, object]],
    summary: dict[str, object],
    report_title: str,
    external_name: str,
) -> str:
    displayed_verdict = (
        summary["external_validation_verdict"]
        if external_name != "tpval20"
        else summary["verdict"]
    )
    lines = [
        f"# {report_title}",
        "",
        "日期：2026-11-18",
        "",
        "## 结论",
        "",
        f"- Verdict：`{displayed_verdict}`。",
        f"- Heave feature dim：`{summary['heave_feature_dim']}`；"
        f"visual dim：`{summary['visual_feature_dim']}`；λ=`{LAMBDA}`。",
        "- 四套开发平均 MAE："
        f"visual `{float(summary['visual_development_mean_mae']):.4f}`，"
        f"heave `{float(summary['heave_development_mean_mae']):.4f}`，"
        "visual+heave "
        f"`{float(summary['fusion_development_mean_mae']):.4f} s`。",
        f"- {external_name} MAE："
        f"visual `{float(summary['visual_external_overall_mae']):.4f}`，"
        f"heave `{float(summary['heave_external_overall_mae']):.4f}`，"
        "visual+heave "
        f"`{float(summary['fusion_external_overall_mae']):.4f} s`。",
        f"- {external_name} `Tp>=7.5 s` MAE："
        f"visual `{float(summary['visual_external_long_mae']):.4f}`，"
        f"heave `{float(summary['heave_external_long_mae']):.4f}`，"
        "visual+heave "
        f"`{float(summary['fusion_external_long_mae']):.4f} s`。",
        "- 新批 persistence MAE："
        f"overall `{float(summary['persistence_external_overall_mae']):.4f} s`，"
        "`Tp>=7.5 s` "
        f"`{float(summary['persistence_external_long_mae']):.4f} s`。",
        "- Fusion 相对 persistence 改善："
        f"overall `{float(summary['fusion_vs_persistence_overall_gain_s']):+.4f} s`，"
        "长周期 "
        f"`{float(summary['fusion_vs_persistence_long_gain_s']):+.4f} s`。",
        "",
        "## 四套冻结开发划分",
        "",
        "| split | method | n | MAE | RMSE | MAPE | R2 | Bias | ≤0.5 s | ≤10% |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in split_rows:
        lines.append(
            f"| {row['split']} | {row['method']} | {row['n']} | "
            f"{float(row['mae']):.4f} | {float(row['rmse']):.4f} | "
            f"{float(row['mape']):.1%} | {float(row['r2']):.3f} | "
            f"{float(row['bias']):+.3f} | "
            f"{float(row['within_0p5s']):.1%} | "
            f"{float(row['within_10pct']):.1%} |")

    lines += [
        "",
        f"## {external_name}",
        "",
        "| subset | method | n | MAE | RMSE | MAPE | R2 | Bias | ≤0.5 s | ≤10% |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in external_rows:
        lines.append(
            f"| {row['subset']} | {row['method']} | {row['n']} | "
            f"{float(row['mae']):.4f} | {float(row['rmse']):.4f} | "
            f"{float(row['mape']):.1%} | {float(row['r2']):.3f} | "
            f"{float(row['bias']):+.3f} | "
            f"{float(row['within_0p5s']):.1%} | "
            f"{float(row['within_10pct']):.1%} |")
    bootstrap = summary["bootstrap"]
    lines += [
        "",
        "## Fusion 相对 Visual",
        "",
        f"- 配对 bootstrap：visual MAE − fusion MAE = "
        f"`{float(bootstrap['mean_reference_minus_candidate']):+.4f} s`，"
        f"95% CI `[{float(bootstrap['ci_low']):+.4f}, "
        f"{float(bootstrap['ci_high']):+.4f}]`。",
        f"- Fusion 在 `{int(bootstrap['candidate_wins'])} / "
        f"{int(bootstrap['n_groups'])}` 组获胜。",
        f"- 外部核心组 `{int(summary['external_group_count'])}`，"
        f"长周期组 `{int(summary['external_long_count'])}`。",
        "",
        "## 判定",
        "",
        "- Heave-only 只是长波信息上界，不是最终纯视觉方案。",
        "- Fusion 必须在四套开发集不明显退化，并同时改善外部 overall 与"
        "`Tp>=7.5 s`，才视为有稳健增量。",
        "- Heave-only 长周期改善不足 `0.05 s` 时判为无信息。",
        "",
        "## 限制",
        "",
        "- heave 是物理辅助信号；真实无人船能否稳定提供同质量 IMU 需另验。",
        f"- {external_name} 只按冻结协议评估一次；若名称不是 tpval20，"
        "则其未参与任何前序训练或选择。",
        "- 未搜索 heave PSD 维数、λ 或融合权重。",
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
        default=Path("reports/tpval20_audit_20261118_runs.csv"),
    )
    parser.add_argument(
        "--validation-audit-groups",
        type=Path,
        default=Path("reports/tpval20_audit_20261118_groups.csv"),
    )
    parser.add_argument(
        "--split-output",
        type=Path,
        default=Path("reports/tp_heave_upper_bound_20261118_splits.csv"),
    )
    parser.add_argument(
        "--external-output",
        type=Path,
        default=Path("reports/tp_heave_upper_bound_20261118_external.csv"),
    )
    parser.add_argument(
        "--summary-output",
        type=Path,
        default=Path("reports/tp_heave_upper_bound_20261118.json"),
    )
    parser.add_argument(
        "--report-output",
        type=Path,
        default=Path("reports/tp_heave_upper_bound_20261118.md"),
    )
    parser.add_argument("--seed", type=int, default=20261118)
    parser.add_argument(
        "--sequence-length",
        type=int,
        default=DEFAULT_SEQUENCE_LENGTH,
    )
    parser.add_argument("--external-name", default="tpval20")
    parser.add_argument(
        "--report-title",
        default="T012: Heave 频谱上界与视觉融合",
    )
    args = parser.parse_args(argv)

    split_rows, external_rows, summary = run(
        args.reports,
        args.development_audit_runs,
        args.development_audit_groups,
        args.validation_audit_runs,
        args.validation_audit_groups,
        args.seed,
        args.external_name,
        args.sequence_length,
    )
    _write_csv(args.split_output, split_rows)
    _write_csv(args.external_output, external_rows)
    args.summary_output.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    args.report_output.write_text(
        _report(
            split_rows,
            external_rows,
            summary,
            args.report_title,
            args.external_name,
        ),
        encoding="utf-8",
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"report -> {args.report_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
