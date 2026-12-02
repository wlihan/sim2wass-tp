"""Development-only long-wave separability audit for T022."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from scipy.stats import pearsonr, spearmanr

from .tp_error_anatomy import _write_csv
from .tp_heave_upper_bound import build_development_heave
from .tp_nonlinear_comparison import load_data


TEMPORAL_DIM = 273
SCALE_OFFSET = TEMPORAL_DIM
SCALE_DIM = 37
VISUAL_DIM = TEMPORAL_DIM + SCALE_DIM
HEAVE_PEAK_PERIOD_INDEX = 21
HEAVE_CENTROID_INDEX = 22
SCALE_LOG_PEAK_LAMBDA_INDEX = SCALE_OFFSET + 32
SCALE_LOG_DISPERSION_TP_INDEX = SCALE_OFFSET + 33
MIN_ABS_PEARSON = 0.30


def candidate_descriptors() -> dict[str, np.ndarray]:
    indices = []
    names = []

    # Temporal peak-period and centroid-period descriptors.
    for offset, prefix in ((0, "temporal_peak"), (39, "temporal_centroid")):
        for channel in range(39):
            indices.append(offset + channel)
            names.append(f"{prefix}_ch{channel}")

    # Temporal power in long-period bands: 6-9 s and >=9 s.
    for channel in range(39):
        for band, band_name in ((2, "6-9s"), (3, ">=9s")):
            index = 117 + channel * 4 + band
            indices.append(index)
            names.append(f"temporal_band_{band_name}_ch{channel}")

    return {
        "index": np.asarray(indices, dtype=int),
        "name": names,
    }


def _group_mean_matrix(
    features: np.ndarray,
    group_rows: dict[str, np.ndarray],
) -> tuple[np.ndarray, np.ndarray]:
    groups = sorted(group_rows)
    matrix = np.stack([
        features[group_rows[group]].mean(axis=0)
        for group in groups
    ])
    return np.asarray(matrix, dtype=np.float64), np.asarray(
        groups, dtype=object)


def _bootstrap_pearson(
    x: np.ndarray,
    y: np.ndarray,
    seed: int,
    repeats: int = 2000,
) -> dict[str, float]:
    if len(x) < 3 or x.std() <= 1e-12 or y.std() <= 1e-12:
        return {
            "pearson": float("nan"),
            "ci_low": float("nan"),
            "ci_high": float("nan"),
        }
    observed = float(pearsonr(x, y).statistic)
    rng = np.random.default_rng(seed)
    rng = np.random.default_rng(seed)
    chosen = rng.integers(0, len(x), (repeats, len(x)))
    sampled_x = x[chosen]
    sampled_y = y[chosen]
    centered_x = sampled_x - sampled_x.mean(axis=1, keepdims=True)
    centered_y = sampled_y - sampled_y.mean(axis=1, keepdims=True)
    denominator = (
        np.linalg.norm(centered_x, axis=1)
        * np.linalg.norm(centered_y, axis=1)
    )
    samples = np.sum(
        centered_x * centered_y, axis=1) / np.maximum(
            denominator, 1e-12)
    finite = samples[np.isfinite(samples)]
    if len(finite) < 10:
        return {
            "pearson": observed,
            "ci_low": float("nan"),
            "ci_high": float("nan"),
        }
    low, high = np.percentile(finite, [2.5, 97.5])
    return {
        "pearson": observed,
        "ci_low": float(low),
        "ci_high": float(high),
    }


def _family_permutation_p(
    candidates: np.ndarray,
    truth: np.ndarray,
    seed: int,
    repeats: int = 2000,
) -> tuple[float, float]:
    valid = np.isfinite(candidates).all(axis=1) & np.isfinite(truth)
    candidates = candidates[valid]
    truth = truth[valid]
    centered = candidates - candidates.mean(axis=0, keepdims=True)
    centered_truth = truth - truth.mean()
    denominator = (
        np.linalg.norm(centered, axis=0)
        * np.linalg.norm(centered_truth)
    )
    observed_vector = (centered.T @ centered_truth) / np.maximum(
        denominator, 1e-12)
    observed = float(np.max(np.abs(observed_vector)))
    rng = np.random.default_rng(seed)
    extreme = 0
    for _ in range(repeats):
        permuted = rng.permutation(truth)
        centered_permuted = permuted - permuted.mean()
        vector = (centered.T @ centered_permuted) / np.maximum(
            denominator, 1e-12)
        maximum = float(np.max(np.abs(vector)))
        if maximum >= observed:
            extreme += 1
    return observed, (extreme + 1.0) / (repeats + 1.0)


def _feature_rows(
    candidates: dict[str, np.ndarray],
    matrix: np.ndarray,
    truth: np.ndarray,
    long_mask: np.ndarray,
    seed: int,
) -> list[dict[str, object]]:
    rows = []
    for index, name in zip(candidates["index"], candidates["name"]):
        values = matrix[:, index]
        overall = _bootstrap_pearson(values, truth, seed)
        long_values = values[long_mask]
        long_truth = truth[long_mask]
        long_r = (
            float(pearsonr(long_values, long_truth).statistic)
            if len(long_values) >= 3
            and long_values.std() > 1e-12
            and long_truth.std() > 1e-12
            else float("nan")
        )
        spearman = (
            float(spearmanr(values, truth).statistic)
            if values.std() > 1e-12 and truth.std() > 1e-12
            else float("nan")
        )
        rows.append({
            "index": int(index),
            "name": name,
            "pearson": overall["pearson"],
            "ci_low": overall["ci_low"],
            "ci_high": overall["ci_high"],
            "spearman": spearman,
            "long_pearson": long_r,
        })
    return rows


def _decision(summary: dict[str, object]) -> str:
    top = summary["top_descriptor"]
    p_value = float(summary["family_wise_permutation_p"])
    ci_low = float(top["ci_low"])
    ci_high = float(top["ci_high"])
    same_sign = (
        np.isfinite(ci_low)
        and np.isfinite(ci_high)
        and ci_low * ci_high > 0.0
    )
    if (
        p_value < 0.05
        and same_sign
        and abs(float(top["pearson"])) >= MIN_ABS_PEARSON
    ):
        return "LONGWAVE_VISUAL_SIGNAL_PRESENT"
    if p_value < 0.10 or same_sign:
        return "LONGWAVE_VISUAL_SIGNAL_MARGINAL"
    return "LONGWAVE_VISUAL_SIGNAL_WEAK"


def run(
    audit_runs: Path,
    audit_groups: Path,
    seed: int = 20261130,
) -> tuple[list[dict[str, object]], dict[str, object]]:
    development = load_data(audit_runs, audit_groups)
    X = development["X"]
    truth = development["truth"]
    group_rows = development["group_rows"]
    group_matrix, group_names = _group_mean_matrix(X, group_rows)
    group_truth = np.asarray([
        float(np.mean(truth[group_rows[group]]))
        for group in group_names
    ])
    heave = build_development_heave(audit_runs, audit_groups)
    heave_matrix, heave_names = _group_mean_matrix(heave, group_rows)
    heave_truth = np.asarray([
        float(np.mean(truth[group_rows[group]]))
        for group in heave_names
    ])
    if not np.array_equal(group_names, heave_names):
        raise ValueError("visual and heave group ordering mismatch")

    descriptors = candidate_descriptors()
    candidate_matrix = group_matrix[:, descriptors["index"]]
    candidate_rows = _feature_rows(
        descriptors,
        group_matrix,
        group_truth,
        group_truth >= 7.5,
        seed,
    )
    top_rows = sorted(
        candidate_rows,
        key=lambda row: abs(float(row["pearson"])),
        reverse=True,
    )[:30]
    long_best_rows = sorted(
        candidate_rows,
        key=lambda row: abs(float(row["long_pearson"])),
        reverse=True,
    )[:10]
    top_descriptor = top_rows[0]
    family_max, family_p = _family_permutation_p(
        candidate_matrix, group_truth, seed)

    heave_peak = _bootstrap_pearson(
        heave_matrix[:, HEAVE_PEAK_PERIOD_INDEX],
        heave_truth,
        seed,
    )
    heave_centroid = _bootstrap_pearson(
        heave_matrix[:, HEAVE_CENTROID_INDEX],
        heave_truth,
        seed,
    )
    scale_log_lambda = _bootstrap_pearson(
        group_matrix[:, SCALE_LOG_PEAK_LAMBDA_INDEX],
        group_truth,
        seed,
    )
    scale_log_dispersion = _bootstrap_pearson(
        group_matrix[:, SCALE_LOG_DISPERSION_TP_INDEX],
        group_truth,
        seed,
    )
    long_mask = group_truth >= 7.5
    long_count = int(long_mask.sum())
    long_top = {
        "name": top_descriptor["name"],
        "pearson": float(top_descriptor["long_pearson"]),
    }
    best_long_r = {
        "name": long_best_rows[0]["name"],
        "pearson": float(long_best_rows[0]["long_pearson"]),
        "overall_pearson": float(long_best_rows[0]["pearson"]),
    }
    summary = {
        "development_groups": int(len(group_names)),
        "long_groups": long_count,
        "candidate_feature_count": int(len(descriptors["index"])),
        "family_wise_max_abs_pearson": family_max,
        "family_wise_permutation_p": family_p,
        "top_descriptor": top_descriptor,
        "long_top_descriptor": long_top,
        "best_long_r_descriptor": best_long_r,
        "true_heave_peak_period": heave_peak,
        "true_heave_centroid_period": heave_centroid,
        "scale_log_peak_lambda": scale_log_lambda,
        "scale_log_dispersion_tp": scale_log_dispersion,
    }
    summary["verdict"] = _decision(summary)
    return top_rows, summary


def _report(
    top_rows: list[dict[str, object]],
    summary: dict[str, object],
) -> str:
    top = summary["top_descriptor"]
    lines = [
        "# T022: 开发集长波可分性审计",
        "",
        "日期：2026-11-30",
        "",
        "## 结论",
        "",
        f"- Verdict：`{summary['verdict']}`。",
        f"- 开发集独立组：{summary['development_groups']}；"
        f"`Tp>=7.5 s` 组：{summary['long_groups']}。",
        f"- 候选视觉长波描述符：{summary['candidate_feature_count']} 个。",
        f"- 候选族最大 |Pearson|："
        f"`{float(summary['family_wise_max_abs_pearson']):+.3f}`，"
        f"置换检验 p=`{float(summary['family_wise_permutation_p']):.4f}`。",
        f"- 最佳单特征：`{top['name']}`，r="
        f"`{float(top['pearson']):+.3f}`，95% CI "
        f"`[{float(top['ci_low']):+.3f}, {float(top['ci_high']):+.3f}]`。",
        f"- 长周期子集最强单特征："
        f"`{summary['best_long_r_descriptor']['name']}`，long r="
        f"`{float(summary['best_long_r_descriptor']['pearson']):+.3f}`，"
        f"overall r="
        f"`{float(summary['best_long_r_descriptor']['overall_pearson']):+.3f}`。",
        "",
        "## 正对照",
        "",
        f"- true-heave peak period 与 Tp：r="
        f"`{float(summary['true_heave_peak_period']['pearson']):+.3f}`，"
        f"CI `[{float(summary['true_heave_peak_period']['ci_low']):+.3f}, "
        f"{float(summary['true_heave_peak_period']['ci_high']):+.3f}]`。",
        f"- scale log peak lambda：r="
        f"`{float(summary['scale_log_peak_lambda']['pearson']):+.3f}`，"
        f"CI `[{float(summary['scale_log_peak_lambda']['ci_low']):+.3f}, "
        f"{float(summary['scale_log_peak_lambda']['ci_high']):+.3f}]`。",
        f"- scale log dispersion Tp：r="
        f"`{float(summary['scale_log_dispersion_tp']['pearson']):+.3f}`，"
        f"CI `[{float(summary['scale_log_dispersion_tp']['ci_low']):+.3f}, "
        f"{float(summary['scale_log_dispersion_tp']['ci_high']):+.3f}]`。",
        "",
        "## Top 30 候选",
        "",
        "| index | name | Pearson | CI low | CI high | Spearman | long r |",
        "|---:|---|---:|---:|---:|---:|---:|",
    ]
    for row in top_rows:
        lines.append(
            f"| {row['index']} | {row['name']} | "
            f"{float(row['pearson']):+.3f} | "
            f"{float(row['ci_low']):+.3f} | "
            f"{float(row['ci_high']):+.3f} | "
            f"{float(row['spearman']):+.3f} | "
            f"{float(row['long_pearson']):+.3f} |")
    lines += [
        "",
        "## 解释",
        "",
        "本审计只读开发集组级特征，不训练、不筛选模型超参数。family-wise "
        "置换检验控制了同时扫描多个描述符带来的多重比较；true-heave 和 "
        "scale 物理量是正对照。",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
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
        "--features-output",
        type=Path,
        default=Path("reports/tp_longwave_separability_20261130_features.csv"),
    )
    parser.add_argument(
        "--summary-output",
        type=Path,
        default=Path("reports/tp_longwave_separability_20261130.json"),
    )
    parser.add_argument(
        "--report-output",
        type=Path,
        default=Path("reports/tp_longwave_separability_20261130.md"),
    )
    parser.add_argument("--seed", type=int, default=20261130)
    args = parser.parse_args(argv)
    top_rows, summary = run(args.audit_runs, args.audit_groups, args.seed)
    _write_csv(args.features_output, top_rows)
    args.summary_output.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    args.report_output.write_text(
        _report(top_rows, summary), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"report -> {args.report_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
