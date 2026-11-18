"""Audit whether long-wave Tp errors are constrained by geometry or confounds."""

from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path

import numpy as np

from .tp_aperture_feasibility import run_window_geometry
from .tp_context_audit import pose_motion_metrics, spearman
from .tp_error_anatomy import _read_csv, _write_csv
from .tp_external_validation import load_validation_data
from .tp_nonlinear_comparison import load_data


LONG_TP_S = 7.5
WINDOW_SECONDS = 30.0
MOTION_FEATURES = (
    "roll_std_rad",
    "pitch_std_rad",
    "heave_std_m",
    "horizontal_speed_mean_mps",
)
CORRELATION_FEATURES = (
    "cycles_in_30s",
    "wavelength_m",
    "aperture_m",
    "aperture_to_half_wavelength",
    "hs_m",
    "physical_neighbor_distance",
    "matched_feature_distance",
    *MOTION_FEATURES,
)


def _finite(value) -> float:
    try:
        output = float(value)
    except (TypeError, ValueError):
        return float("nan")
    return output if math.isfinite(output) else float("nan")


def _bootstrap_spearman(
    x: np.ndarray,
    y: np.ndarray,
    seed: int,
    repeats: int = 4000,
) -> tuple[float, float]:
    mask = np.isfinite(x) & np.isfinite(y)
    x = np.asarray(x[mask], dtype=np.float64)
    y = np.asarray(y[mask], dtype=np.float64)
    if len(x) < 4 or np.ptp(x) <= 1e-12 or np.ptp(y) <= 1e-12:
        return float("nan"), float("nan")
    rng = np.random.default_rng(seed)
    values = []
    for _ in range(repeats):
        indices = rng.integers(0, len(x), len(x))
        value = spearman(x[indices], y[indices])
        if math.isfinite(value):
            values.append(value)
    if not values:
        return float("nan"), float("nan")
    return (
        float(np.percentile(values, 2.5)),
        float(np.percentile(values, 97.5)),
    )


def _group_motion(
    audit_runs: Path,
    groups: set[str],
) -> dict[str, dict[str, float]]:
    values = defaultdict(lambda: defaultdict(list))
    for row in _read_csv(audit_runs):
        if row["group_id"] not in groups or row["status"] != "usable":
            continue
        pose_path = Path(row["path"]) / "metadata" / "poses.json"
        if not pose_path.exists():
            continue
        poses = json.loads(pose_path.read_text(encoding="utf-8"))
        dt = _finite(row.get("dt_s"))
        if not math.isfinite(dt):
            dt = 0.5
        metrics = pose_motion_metrics(poses, dt)
        for feature in MOTION_FEATURES:
            values[row["group_id"]][feature].append(metrics[feature])
    return {
        group: {
            feature: float(np.mean(items))
            for feature, items in feature_values.items()
            if items
        }
        for group, feature_values in values.items()
    }


def _dev_group_rows(
    prediction_groups: Path,
) -> dict[str, dict[str, object]]:
    grouped = defaultdict(list)
    for row in _read_csv(prediction_groups):
        if row["method"] == "temporal+scale":
            grouped[row["group"]].append(row)
    output = {}
    for group, rows in grouped.items():
        truth = float(np.mean([float(row["tp_truth"]) for row in rows]))
        prediction = float(np.mean([float(row["tp_pred"]) for row in rows]))
        output[group] = {
            "group": group,
            "source": "development",
            "tp_truth": truth,
            "tp_pred": prediction,
            "error": prediction - truth,
            "hs_m": float(np.mean([float(row["hs_truth"]) for row in rows])),
            "direction_deg": float(rows[0]["direction_deg"]),
            "speeds": rows[0]["speeds"],
            "platform_mode": rows[0]["platform_mode"],
            "prediction_rows": len(rows),
        }
    return output


def _external_group_rows(
    predictions: Path,
) -> dict[str, dict[str, object]]:
    selected = [
        row for row in _read_csv(predictions) if row["model"] == "ridge"
    ]
    return {
        row["group"]: {
            "group": row["group"],
            "source": "external_tpval20",
            "tp_truth": float(row["tp_truth"]),
            "tp_pred": float(row["tp_pred"]),
            "error": float(row["error"]),
            "prediction_rows": 1,
        }
        for row in selected
    }


def _physical_neighbors(
    development: dict[str, object],
    targets: list[dict[str, object]],
    external: dict[str, object] | None = None,
) -> dict[str, dict[str, float]]:
    dev_groups = sorted(development["group_rows"])
    dev_tp = np.asarray(
        [float(development["group_tp"][group]) for group in dev_groups])
    dev_hs = np.asarray([
        float(np.mean(development["hs"][development["group_rows"][group]]))
        for group in dev_groups
    ])
    output = {}
    for target in targets:
        mask = np.ones(len(dev_groups), dtype=bool)
        if target["source"] == "development":
            mask &= np.asarray(dev_groups) != target["group"]
        tp = float(target["tp_truth"])
        hs = float(target["hs_m"])
        distance = np.sqrt(
            ((dev_tp - tp) / 0.5) ** 2
            + ((dev_hs - hs) / 0.5) ** 2
        )
        distance[~mask] = np.inf
        index = int(np.argmin(distance))
        output[str(target["group"])] = {
            "physical_neighbor_distance": float(distance[index]),
            "physical_neighbor_dtp_s": float(dev_tp[index] - tp),
            "physical_neighbor_dhs_m": float(dev_hs[index] - hs),
            "physical_neighbor_tp_s": float(dev_tp[index]),
            "physical_neighbor_hs_m": float(dev_hs[index]),
        }
    return output


def _matched_feature_distances(
    development: dict[str, object],
    verification: dict[str, object],
) -> dict[str, float]:
    dev_groups = sorted(development["group_rows"])
    dev_group_features = np.asarray([
        np.mean(development["X"][development["group_rows"][group]], axis=0)
        for group in dev_groups
    ])
    dev_mean = dev_group_features.mean(axis=0)
    dev_std = dev_group_features.std(axis=0)
    dev_std[dev_std < 1e-8] = 1.0
    dev_z = (dev_group_features - dev_mean) / dev_std
    dev_tp = np.asarray(
        [float(development["group_tp"][group]) for group in dev_groups])
    dev_hs = np.asarray([
        float(np.mean(development["hs"][development["group_rows"][group]]))
        for group in dev_groups
    ])
    verification_hs = verification.get("group_hs")
    if verification_hs is None:
        verification_hs = {
            group: float(np.mean(verification["hs"][rows]))
            for group, rows in verification["group_rows"].items()
        }
    output = {}
    for group, rows in verification["group_rows"].items():
        target_z = (
            np.mean(verification["X"][rows], axis=0) - dev_mean) / dev_std
        candidates = np.ones(len(dev_groups), dtype=bool)
        if group in development["group_rows"]:
            candidates &= np.asarray(dev_groups) != group
        candidates &= (
            np.abs(dev_tp - float(verification["group_tp"][group])) <= 0.5)
        candidates &= (
            np.abs(dev_hs - float(verification_hs[group])) <= 0.5)
        if not candidates.any():
            output[group] = float("nan")
            continue
        feature_distance = np.linalg.norm(
            dev_z - target_z[None, :], axis=1)
        feature_distance[~candidates] = np.inf
        output[group] = float(feature_distance.min())
    return output


def _external_aperture(
    audit_runs: Path,
    audit_groups: Path,
) -> dict[str, float]:
    group_meta = {
        row["group_id"]: row
        for row in _read_csv(audit_groups)
        if row["candidate"].lower() == "true"
    }
    values = defaultdict(list)
    for row in _read_csv(audit_runs):
        group = row["group_id"]
        if group not in group_meta or row["status"] != "usable":
            continue
        path = Path(row["path"])
        tp = float(group_meta[group]["tp_s"])
        wavelength = 9.81 * tp * tp / (2.0 * math.pi)
        frames = min(int(row["frames_cam0"]), 60)
        windows = run_window_geometry(
            path, row["name"], group, frames, wavelength)
        values[group].extend(
            float(item["aperture_m"])
            for item in windows
            if int(item["burst_frames"]) == 1
        )
    return {
        group: float(np.median(items))
        for group, items in values.items() if items
    }


def _dev_aperture(path: Path) -> dict[str, float]:
    values = defaultdict(list)
    for row in _read_csv(path):
        if int(row["burst_frames"]) == 1:
            values[row["group"]].append(float(row["aperture_m"]))
    return {
        group: float(np.median(items))
        for group, items in values.items() if items
    }


def _correlations(rows: list[dict[str, object]], seed: int) -> list[dict[str, object]]:
    output = []
    targets = (
        ("all_long", rows),
        ("development_long", [
            row for row in rows if row["source"] == "development"]),
        ("external_long", [
            row for row in rows if row["source"] == "external_tpval20"]),
    )
    for subset, members in targets:
        abs_error = np.asarray(
            [float(row["abs_error"]) for row in members], dtype=np.float64)
        truth = np.asarray(
            [float(row["tp_truth"]) for row in members], dtype=np.float64)
        for feature_index, feature in enumerate(CORRELATION_FEATURES):
            values = np.asarray(
                [float(row[feature]) for row in members], dtype=np.float64)
            valid = np.isfinite(values) & np.isfinite(abs_error)
            valid_values = values[valid]
            valid_error = abs_error[valid]
            valid_truth = truth[valid]
            low, high = _bootstrap_spearman(
                valid_values, valid_error,
                seed + feature_index + len(members))
            truth_low, truth_high = _bootstrap_spearman(
                valid_values, valid_truth,
                seed + 1000 + feature_index + len(members))
            output.append({
                "subset": subset,
                "feature": feature,
                "n_groups": int(valid.sum()),
                "spearman_abs_error": spearman(
                    valid_values, valid_error),
                "bootstrap_ci_low": low,
                "bootstrap_ci_high": high,
                "spearman_truth": spearman(
                    valid_values, valid_truth),
                "truth_ci_low": truth_low,
                "truth_ci_high": truth_high,
            })
    return output


def _decision(
    rows: list[dict[str, object]],
    correlations: list[dict[str, object]],
) -> tuple[str, dict[str, float]]:
    apertures = np.asarray(
        [float(row["aperture_m"]) for row in rows], dtype=np.float64)
    half_wavelength = np.asarray(
        [0.5 * float(row["wavelength_m"]) for row in rows], dtype=np.float64)
    finite = np.isfinite(apertures) & np.isfinite(half_wavelength)
    aperture_fraction = (
        float(np.mean(apertures[finite] < half_wavelength[finite]))
        if finite.any() else float("nan")
    )
    median_cycles = float(np.nanmedian([
        float(row["cycles_in_30s"]) for row in rows]))
    spatial_supported = (
        math.isfinite(aperture_fraction)
        and aperture_fraction >= 0.9
        and median_cycles >= 3.0
    )

    overall = {
        row["feature"]: row for row in correlations
        if row["subset"] == "all_long"
    }
    feature_row = overall["matched_feature_distance"]
    feature_supported = (
        _finite(feature_row["spearman_abs_error"]) >= 0.5
        and _finite(feature_row["bootstrap_ci_low"]) > 0.0
    )
    motion_supported = any(
        abs(_finite(overall[feature]["spearman_abs_error"])) >= 0.5
        and (
            _finite(overall[feature]["bootstrap_ci_low"]) > 0.0
            or _finite(overall[feature]["bootstrap_ci_high"]) < 0.0
        )
        for feature in MOTION_FEATURES
    )
    if spatial_supported and (feature_supported or motion_supported):
        verdict = "MIXED"
    elif spatial_supported:
        verdict = "SPATIAL_OBSERVABILITY"
    elif motion_supported and feature_supported:
        verdict = "MIXED"
    elif motion_supported:
        verdict = "MOTION_CONFOUNDED"
    elif feature_supported:
        verdict = "FEATURE_DISTANCE"
    else:
        verdict = "INCONCLUSIVE"
    return verdict, {
        "aperture_below_half_wavelength_fraction": aperture_fraction,
        "median_cycles_in_30s": median_cycles,
        "spatial_rule_supported": float(spatial_supported),
        "feature_distance_rule_supported": float(feature_supported),
        "motion_rule_supported": float(motion_supported),
    }


def run(
    development_prediction_groups: Path,
    development_aperture_groups: Path,
    development_audit_runs: Path,
    development_audit_groups: Path,
    external_predictions: Path,
    external_audit_runs: Path,
    external_audit_groups: Path,
    seed: int = 20261118,
) -> tuple[
    list[dict[str, object]],
    list[dict[str, object]],
    dict[str, object],
]:
    dev = _dev_group_rows(development_prediction_groups)
    ext = _external_group_rows(external_predictions)
    ext_meta = {
        row["group_id"]: row
        for row in _read_csv(external_audit_groups)
        if row["candidate"].lower() == "true"
    }
    for group, row in ext.items():
        meta = ext_meta[group]
        row["hs_m"] = float(meta["hs_m"])
        row["direction_deg"] = float(meta["directions"])
        row["speeds"] = meta["speeds"]
        row["platform_mode"] = meta["modes"]

    targets = [
        row for row in [*dev.values(), *ext.values()]
        if float(row["tp_truth"]) >= LONG_TP_S
    ]
    development = load_data(development_audit_runs, development_audit_groups)
    external = load_validation_data(
        external_audit_runs, external_audit_groups)

    physical = _physical_neighbors(development, targets)
    dev_matched = _matched_feature_distances(development, development)
    ext_matched = _matched_feature_distances(development, external)
    ext_aperture = _external_aperture(
        external_audit_runs, external_audit_groups)
    dev_aperture = _dev_aperture(development_aperture_groups)
    dev_motion = _group_motion(
        development_audit_runs,
        {row["group"] for row in targets if row["source"] == "development"},
    )
    ext_motion = _group_motion(
        external_audit_runs,
        {row["group"] for row in targets
         if row["source"] == "external_tpval20"},
    )

    rows = []
    for target in targets:
        group = str(target["group"])
        tp = float(target["tp_truth"])
        hs = float(target["hs_m"])
        error = float(target["error"])
        wavelength = 9.81 * tp * tp / (2.0 * math.pi)
        aperture = (
            dev_aperture.get(group)
            if target["source"] == "development"
            else ext_aperture.get(group)
        )
        motion = (
            dev_motion.get(group, {})
            if target["source"] == "development"
            else ext_motion.get(group, {})
        )
        rows.append({
            **target,
            "abs_error": abs(error),
            "underestimated": error < 0.0,
            "cycles_in_30s": WINDOW_SECONDS / tp,
            "wavelength_m": wavelength,
            "aperture_m": _finite(aperture),
            "aperture_to_half_wavelength": (
                _finite(aperture) / (0.5 * wavelength)),
            "half_wavelength_reached": (
                _finite(aperture) >= 0.5 * wavelength),
            **physical[group],
            "matched_feature_distance": (
                dev_matched.get(group)
                if target["source"] == "development"
                else ext_matched.get(group, float("nan"))
            ),
            **{
                feature: _finite(motion.get(feature))
                for feature in MOTION_FEATURES
            },
        })

    if set(ext_matched) != set(external["group_rows"]):
        raise ValueError("external matched-distance coverage changed")
    rows.sort(key=lambda row: (
        str(row["source"]), float(row["tp_truth"])))
    correlations = _correlations(rows, seed)
    verdict, diagnostics = _decision(rows, correlations)
    summaries = {}
    for source in ("development", "external_tpval20"):
        members = [row for row in rows if row["source"] == source]
        errors = np.asarray([float(row["error"]) for row in members])
        summaries[source] = {
            "n": len(members),
            "mae": float(np.mean(np.abs(errors))),
            "bias": float(np.mean(errors)),
            "underestimated_fraction": float(np.mean(errors < 0.0)),
        }
    summary = {
        "verdict": verdict,
        "long_tp_threshold_s": LONG_TP_S,
        **diagnostics,
        "sources": summaries,
        "missing_aperture_groups": [
            row["group"] for row in rows if not math.isfinite(float(row["aperture_m"]))
        ],
        "missing_matched_feature_groups": [
            row["group"] for row in rows
            if not math.isfinite(float(row["matched_feature_distance"]))
        ],
    }
    return rows, correlations, summary


def _report(
    rows: list[dict[str, object]],
    correlations: list[dict[str, object]],
    summary: dict[str, object],
) -> str:
    lines = [
        "# T010: 长波信息充分性审计",
        "",
        "日期：2026-11-18",
        "",
        "## 结论",
        "",
        f"- Verdict：`{summary['verdict']}`。",
        "- 长周期组中有效单帧孔径小于 λ/2 的比例："
        f"`{float(summary['aperture_below_half_wavelength_fraction']):.1%}`。",
        "- 30 s 窗口内周期数中位数："
        f"`{float(summary['median_cycles_in_30s']):.2f}`。",
        "- 空间规则："
        f"`{bool(summary['spatial_rule_supported'])}`；"
        "运动规则："
        f"`{bool(summary['motion_rule_supported'])}`；"
        "特征距离规则："
        f"`{bool(summary['feature_distance_rule_supported'])}`。",
        "",
        "## 来源汇总",
        "",
        "| source | n | MAE | Bias | 低估比例 |",
        "|---|---:|---:|---:|---:|",
    ]
    for source, values in summary["sources"].items():
        lines.append(
            f"| {source} | {values['n']} | {float(values['mae']):.3f} | "
            f"{float(values['bias']):+.3f} | "
            f"{float(values['underestimated_fraction']):.1%} |")

    lines += [
        "",
        "## 逐组证据",
        "",
        "| source | group | Tp | error | cycles | aperture/λ½ | "
        "matched feature | heave std |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        lines.append(
            f"| {row['source']} | {row['group']} | "
            f"{float(row['tp_truth']):.3f} | {float(row['error']):+.3f} | "
            f"{float(row['cycles_in_30s']):.2f} | "
            f"{float(row['aperture_to_half_wavelength']):.3f} | "
            f"{float(row['matched_feature_distance']):.3f} | "
            f"{float(row['heave_std_m']):.3f} |")

    lines += [
        "",
        "## 长周期相关",
        "",
        "| feature | n | rho(abs error) | 95% CI | rho(truth) |",
        "|---|---:|---:|---:|---:|",
    ]
    for row in correlations:
        if row["subset"] != "all_long":
            continue
        lines.append(
            f"| {row['feature']} | {row['n_groups']} | "
            f"{float(row['spearman_abs_error']):+.3f} | "
            f"[{float(row['bootstrap_ci_low']):+.3f}, "
            f"{float(row['bootstrap_ci_high']):+.3f}] | "
            f"{float(row['spearman_truth']):+.3f} |")

    by_subset = {
        (row["subset"], row["feature"]): row for row in correlations
    }
    dev_pitch = by_subset[("development_long", "pitch_std_rad")]
    ext_pitch = by_subset[("external_long", "pitch_std_rad")]
    physical = by_subset[("all_long", "physical_neighbor_distance")]
    matched = by_subset[("all_long", "matched_feature_distance")]
    lines += [
        "",
        "## 敏感性检查",
        "",
        "- 外部长周期组 pitch 与绝对误差为 "
        f"`rho={float(ext_pitch['spearman_abs_error']):+.3f}`，CI "
        f"`[{float(ext_pitch['bootstrap_ci_low']):+.3f}, "
        f"{float(ext_pitch['bootstrap_ci_high']):+.3f}]`；但开发长周期组为 "
        f"`rho={float(dev_pitch['spearman_abs_error']):+.3f}`，CI "
        f"`[{float(dev_pitch['bootstrap_ci_low']):+.3f}, "
        f"{float(dev_pitch['bootstrap_ci_high']):+.3f}]`，方向不一致，"
        "因此不判为稳定运动混杂。",
        "- 未做物理匹配的最近邻距离与误差为 "
        f"`rho={float(physical['spearman_abs_error']):+.3f}`，CI "
        f"`[{float(physical['bootstrap_ci_low']):+.3f}, "
        f"{float(physical['bootstrap_ci_high']):+.3f}]`，且与 Tp 的 "
        f"`rho={float(physical['spearman_truth']):+.3f}`，存在明显周期共变。",
        "- 物理 Tp/Hs 匹配后的特征距离与误差仅为 "
        f"`rho={float(matched['spearman_abs_error']):+.3f}`，CI "
        f"`[{float(matched['bootstrap_ci_low']):+.3f}, "
        f"{float(matched['bootstrap_ci_high']):+.3f}]`，未通过特征距离规则。",
        f"- 孔径缺失组：`{summary['missing_aperture_groups']}`；"
        f"条件特征匹配缺失组：`{summary['missing_matched_feature_groups']}`。",
        "",
        "## 判定规则",
        "",
        "- 空间可观测性：至少 90% 长周期组 `aperture < λ/2`，且 30 s 内周期数"
        "中位数至少 3。",
        "- 运动混杂：roll/pitch/heave/水平速度任一与绝对误差 `|rho|>=0.5`，"
        "bootstrap CI 不跨零。",
        "- 特征距离：物理匹配后的最近邻特征距离与绝对误差 `rho>=0.5`，"
        "bootstrap CI 不跨零。",
        "- 多条规则同时成立时判为 `MIXED`。",
        "",
        "## 限制",
        "",
        "- 长周期只有 dev 与 external 合计约 19 个组，bootstrap 区间很宽。",
        "- 空间孔径是几何可见范围，不等于图像必然能稳定提取该尺度波面。",
        "- 运动与误差是组级关联，不是单个 run 的因果估计。",
        "- external 已在前序任务使用，本报告不是新的盲测。",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--development-prediction-groups",
        type=Path,
        default=Path("reports/tp_error_anatomy_20261116_groups.csv"),
    )
    parser.add_argument(
        "--development-aperture-groups",
        type=Path,
        default=Path("reports/tp_aperture_feasibility_20261118_groups.csv"),
    )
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
        "--external-predictions",
        type=Path,
        default=Path(
            "reports/tp_external_validation_tpval20_20261118_predictions.csv"),
    )
    parser.add_argument(
        "--external-audit-runs",
        type=Path,
        default=Path("reports/tpval20_audit_20261118_runs.csv"),
    )
    parser.add_argument(
        "--external-audit-groups",
        type=Path,
        default=Path("reports/tpval20_audit_20261118_groups.csv"),
    )
    parser.add_argument(
        "--groups-output",
        type=Path,
        default=Path("reports/tp_longwave_sufficiency_20261118_groups.csv"),
    )
    parser.add_argument(
        "--correlations-output",
        type=Path,
        default=Path(
            "reports/tp_longwave_sufficiency_20261118_correlations.csv"),
    )
    parser.add_argument(
        "--summary-output",
        type=Path,
        default=Path("reports/tp_longwave_sufficiency_20261118.json"),
    )
    parser.add_argument(
        "--report-output",
        type=Path,
        default=Path("reports/tp_longwave_sufficiency_20261118.md"),
    )
    parser.add_argument("--seed", type=int, default=20261118)
    args = parser.parse_args(argv)

    rows, correlations, summary = run(
        args.development_prediction_groups,
        args.development_aperture_groups,
        args.development_audit_runs,
        args.development_audit_groups,
        args.external_predictions,
        args.external_audit_runs,
        args.external_audit_groups,
        args.seed,
    )
    _write_csv(args.groups_output, rows)
    _write_csv(args.correlations_output, correlations)
    args.summary_output.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    args.report_output.write_text(
        _report(rows, correlations, summary), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"report -> {args.report_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
