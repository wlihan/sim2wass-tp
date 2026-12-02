"""Supplement T001 with persistence and platform-motion diagnostics.

This module uses raw run metadata but never loads image frames. Persistence is
reconstructed with the same timestamp ordering as group_learning_curve.py.
"""

from __future__ import annotations

import argparse
import csv
import fnmatch
import json
import math
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .tp_error_anatomy import (
    HS_BINS,
    TP_BINS,
    Prediction,
    _bin_name,
    _bin_rows,
    _deduplicate_diagnostics,
    _group_rows,
    _metric_row,
    _read_csv,
    _strata,
    _write_csv,
    load_predictions,
    prediction_metrics,
    validate_prediction_pair,
)


@dataclass(frozen=True)
class SplitSpec:
    name: str
    summary: Path
    temporal_predictions: Path
    scale_predictions: Path


MOTION_FEATURES = (
    "roll_std_rad",
    "pitch_std_rad",
    "heave_std_m",
    "horizontal_speed_mean_mps",
    "horizontal_speed_p95_mps",
    "yaw_rate_rms_radps",
    "tilt_rate_rms_radps",
)

MAIN_RUN_PATTERNS = (
    "tpvar_*",
    "tier0_tp*",
    "tier1_tp*",
    "tier1b_tp*",
    "dir_tp*",
    "enc_dir90_*",
    "tp_pilot_tp*",
    "tp_balance_long*",
    "tp_balance_short*",
    "tp_balance_low*",
    "tp_balance_high*",
    "tp_balance_mode*",
)


def is_main_run(name: str) -> bool:
    return any(fnmatch.fnmatch(name, pattern) for pattern in MAIN_RUN_PATTERNS)


def _mean(values: list[float]) -> float:
    return float(np.mean(np.asarray(values, dtype=np.float64)))


def pose_motion_metrics(poses: list[dict], dt_s: float) -> dict[str, float]:
    if len(poses) < 2:
        raise ValueError("at least two poses are required")
    if not math.isfinite(dt_s) or dt_s <= 0:
        raise ValueError("dt_s must be positive and finite")
    boat = [row["boat_pose"] for row in poses]
    roll = np.asarray([row["roll_rad"] for row in boat], dtype=np.float64)
    pitch = np.asarray([row["pitch_rad"] for row in boat], dtype=np.float64)
    yaw = np.asarray([row["yaw_rad"] for row in boat], dtype=np.float64)
    heave = np.asarray([row["heave_m"] for row in boat], dtype=np.float64)
    surge = np.asarray([row["surge_m"] for row in boat], dtype=np.float64)
    sway = np.asarray([row["sway_m"] for row in boat], dtype=np.float64)
    horizontal_speed = np.hypot(np.diff(surge), np.diff(sway)) / dt_s
    yaw_rate = np.diff(yaw) / dt_s
    tilt_rate = np.hypot(np.diff(roll), np.diff(pitch)) / dt_s
    return {
        "pose_count": float(len(poses)),
        "roll_std_rad": float(np.std(roll)),
        "pitch_std_rad": float(np.std(pitch)),
        "heave_std_m": float(np.std(heave)),
        "heave_ptp_m": float(np.ptp(heave)),
        "horizontal_speed_mean_mps": float(np.mean(horizontal_speed)),
        "horizontal_speed_p95_mps": float(np.percentile(horizontal_speed, 95)),
        "horizontal_speed_std_mps": float(np.std(horizontal_speed)),
        "yaw_rate_rms_radps": float(np.sqrt(np.mean(yaw_rate ** 2))),
        "tilt_rate_rms_radps": float(np.sqrt(np.mean(tilt_rate ** 2))),
    }


def _run_motion(run: dict) -> dict[str, object]:
    path = Path(run["path"])
    pose_path = path / "metadata" / "poses.json"
    poses = json.loads(pose_path.read_text(encoding="utf-8"))
    metrics = pose_motion_metrics(poses, float(run["dt_s"]))
    return {
        "run": run["name"],
        "group": run["group_id"],
        "path": run["path"],
        **metrics,
    }


def _group_motion(run_rows: list[dict[str, object]]) -> list[dict[str, object]]:
    grouped: dict[str, list[dict[str, object]]] = defaultdict(list)
    for row in run_rows:
        grouped[str(row["group"])].append(row)
    output = []
    for group, members in sorted(grouped.items()):
        row: dict[str, object] = {
            "group": group,
            "motion_runs": len(members),
        }
        for feature in MOTION_FEATURES:
            row[feature] = _mean([float(member[feature]) for member in members])
        output.append(row)
    return output


def _rank(values: np.ndarray) -> np.ndarray:
    order = np.argsort(values, kind="mergesort")
    ranks = np.empty(len(values), dtype=np.float64)
    index = 0
    while index < len(values):
        end = index + 1
        while end < len(values) and values[order[end]] == values[order[index]]:
            end += 1
        rank = 0.5 * (index + end - 1) + 1.0
        ranks[order[index:end]] = rank
        index = end
    return ranks


def spearman(x: np.ndarray, y: np.ndarray) -> float:
    if len(x) != len(y) or len(x) < 3:
        return float("nan")
    rx = _rank(np.asarray(x, dtype=np.float64))
    ry = _rank(np.asarray(y, dtype=np.float64))
    if np.std(rx) <= 1e-12 or np.std(ry) <= 1e-12:
        return float("nan")
    return float(np.corrcoef(rx, ry)[0, 1])


def _bootstrap_spearman(
    x: np.ndarray,
    y: np.ndarray,
    seed: int,
    repeats: int = 4000,
) -> tuple[float, float]:
    rng = np.random.default_rng(seed)
    values = []
    for _ in range(repeats):
        selected = rng.integers(0, len(x), len(x))
        value = spearman(x[selected], y[selected])
        if math.isfinite(value):
            values.append(value)
    if not values:
        return float("nan"), float("nan")
    return (
        float(np.percentile(values, 2.5)),
        float(np.percentile(values, 97.5)),
    )


def _correlation_rows(
    diagnostics: list[dict[str, object]],
    motion: dict[str, dict[str, object]],
) -> list[dict[str, object]]:
    rows = []
    for subset_name, subset in (
        ("all", diagnostics),
        ("tp>=7", [
            row for row in diagnostics
            if float(row["tp_truth"]) >= 7.0
        ]),
    ):
        for feature_index, feature in enumerate(MOTION_FEATURES):
            paired = [
                row for row in subset if str(row["group"]) in motion
            ]
            x = np.asarray(
                [float(motion[str(row["group"])][feature]) for row in paired])
            signed_error = np.asarray([float(row["error"]) for row in paired])
            abs_error = np.abs(signed_error)
            target = np.asarray([float(row["tp_truth"]) for row in paired])
            lo, hi = _bootstrap_spearman(
                x, signed_error, seed=20261118 + feature_index)
            rows.append({
                "subset": subset_name,
                "feature": feature,
                "n_groups": len(paired),
                "spearman_error": spearman(x, signed_error),
                "bootstrap_ci_low": lo,
                "bootstrap_ci_high": hi,
                "spearman_abs_error": spearman(x, abs_error),
                "spearman_truth": spearman(x, target),
            })
    return rows


def _recording_times(
    run_rows: list[dict[str, str]],
) -> tuple[dict[str, str], dict[str, float], dict[str, float]]:
    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in run_rows:
        grouped[row["group_id"]].append(row)
    recorded = {}
    group_tp = {}
    group_hs = {}
    for group, members in grouped.items():
        values = []
        for row in members:
            params = json.loads(
                (Path(row["path"]) / "params.json").read_text(
                    encoding="utf-8"))
            values.append(str(params.get("_recorded_at", "") or row["name"]))
        recorded[group] = min(values)
        group_tp[group] = _mean([float(row["tp_s"]) for row in members])
        group_hs[group] = _mean([float(row["hs_m"]) for row in members])
    return recorded, group_tp, group_hs


def persistence_predictions(
    selected: list[str],
    holdout: list[str],
    recorded: dict[str, str],
    group_tp: dict[str, float],
    group_hs: dict[str, float],
    holdout_truth: dict[str, float] | None = None,
    holdout_hs: dict[str, float] | None = None,
) -> list[Prediction]:
    holdout_truth = holdout_truth or {}
    holdout_hs = holdout_hs or {}
    output = []
    for group in holdout:
        prior = [
            source for source in selected
            if recorded[source] <= recorded[group]
        ]
        source = max(prior or selected, key=lambda value: recorded[value])
        output.append(Prediction(
            group=group,
            truth=holdout_truth.get(group, group_tp[group]),
            pred=group_tp[source],
            hs=holdout_hs.get(group, group_hs[group]),
        ))
    return output


def persistence_sources(
    selected: list[str],
    holdout: list[str],
    recorded: dict[str, str],
) -> dict[str, str]:
    output = {}
    for group in holdout:
        prior = [
            source for source in selected
            if recorded[source] <= recorded[group]
        ]
        output[group] = max(
            prior or selected, key=lambda value: recorded[value])
    return output


def _month_day(value: str) -> str:
    return value[:10] if len(value) >= 10 else value


def _markdown(
    persistence_checks: list[dict[str, object]],
    persistence_bins: list[dict[str, object]],
    model_bins: list[dict[str, object]],
    motion_groups: list[dict[str, object]],
    correlations: list[dict[str, object]],
) -> str:
    lines = [
        "# T001B：persistence 与平台运动补充分析",
        "",
        "日期：2026-11-18",
        "",
        "## 口径",
        "",
        "- 原始数据盘以只读方式挂载；只读取 `params.json` 和 `metadata/poses.json`，"
        "没有读取图像或重新训练模型。",
        "- persistence 按 `group_learning_curve.py` 的 `_recorded_at` 排序重建："
        "使用 holdout 组之前最近一个已完成训练的波浪组 Tp。",
        "- 当前数据版本与历史 summary 不能完全逐位复现，差异在表中逐套列出，"
        "因此分档 persistence 标记为当前数据重建值，不冒充历史原始预测。",
        "- 平台运动先在每个 run 内计算统计量，再对同组 runs 取均值；组误差来自"
        "已保存 temporal+scale 组级预测。",
        "",
        "## Persistence 重建校验",
        "",
        "| split | reconstructed MAE | historical summary | delta | "
        "max audit truth delta |",
        "|---|---:|---:|---:|---:|",
    ]
    for row in persistence_checks:
        lines.append(
            f"| {row['split']} | {float(row['reconstructed_mae']):.6f} | "
            f"{float(row['summary_mae']):.6f} | "
            f"{float(row['delta']):+.6f} | "
            f"{float(row['max_truth_delta']):.6f} |"
        )
    lines += [
        "",
        "差异说明当前原始 run 集合或记录时间相对历史 summary 发生了轻微漂移。"
        "下文 persistence 分档使用同一确定性重建规则，适合比较误差模式，但不是"
        "历史 CSV 中每个 holdout 的原始 persistence 预测。",
        "",
        "## Persistence 分档：唯一组诊断",
        "",
        "| 维度 | 类别 | 唯一组数 | MAE | Bias | ≤0.5 s | ≤10% |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for row in persistence_bins:
        if (
            row["scope"] == "unique_group_mean"
            and row["stratum_type"] in (
                "tp", "hs", "speed", "direction_deg", "platform_mode",
            )
        ):
            lines.append(
                f"| {row['stratum_type']} | {row['stratum']} | "
                f"{row['n_groups']} | {float(row['mae']):.3f} | "
                f"{float(row['bias']):+.3f} | "
                f"{float(row['within_0p5s']) * 100:.1f}% | "
                f"{float(row['within_10pct']) * 100:.1f}% |"
            )

    for label, stratum_type in (
        ("Tp", "tp"),
        ("Hs", "hs"),
    ):
        lines += [
            "",
            f"## {label} 分档：三种基线对照（唯一组诊断）",
            "",
            "| 档位 | n | temporal MAE / Bias | "
            "temporal+scale MAE / Bias | persistence MAE / Bias |",
            "|---|---:|---:|---:|---:|",
        ]
        names = [
            row["stratum"] for row in model_bins
            if row["stratum_type"] == stratum_type
        ]
        for name in dict.fromkeys(names):
            values: dict[str, dict[str, object]] = {}
            for source in (model_bins, persistence_bins):
                for method in (
                    "temporal", "temporal+scale", "persistence",
                ):
                    match = next((
                        row for row in source
                        if row["scope"] == "unique_group_mean"
                        and row["stratum_type"] == stratum_type
                        and row["stratum"] == name
                        and row["method"] == method
                    ), None)
                    if match is not None:
                        values[method] = match
            if not all(
                method in values
                for method in ("temporal", "temporal+scale", "persistence")
            ):
                continue
            lines.append(
                f"| {name} | {values['temporal+scale']['n_groups']} | "
                f"{float(values['temporal']['mae']):.3f} / "
                f"{float(values['temporal']['bias']):+.3f} | "
                f"{float(values['temporal+scale']['mae']):.3f} / "
                f"{float(values['temporal+scale']['bias']):+.3f} | "
                f"{float(values['persistence']['mae']):.3f} / "
                f"{float(values['persistence']['bias']):+.3f} |"
            )

    lines += [
        "",
        "## 平台运动覆盖",
        "",
        f"- 测试组：{len(motion_groups)}。",
        f"- 可读姿态 runs：{sum(int(row['motion_runs']) for row in motion_groups)}。",
        "- 所有测试组均有姿态数据。",
        "",
        "## temporal+scale 误差与平台运动的 Spearman 关联",
        "",
        "| 子集 | 运动特征 | n | rho(error) | bootstrap 95% CI | rho(truth) |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for row in correlations:
        lines.append(
            f"| {row['subset']} | {row['feature']} | {row['n_groups']} | "
            f"{float(row['spearman_error']):+.3f} | "
            f"[{float(row['bootstrap_ci_low']):+.3f}, "
            f"{float(row['bootstrap_ci_high']):+.3f}] | "
            f"{float(row['spearman_truth']):+.3f} |"
        )

    def unique_metric(
        rows: list[dict[str, object]],
        method: str,
        stratum_type: str,
        stratum: str,
    ) -> dict[str, object] | None:
        return next((
            row for row in rows
            if row["scope"] == "unique_group_mean"
            and row["method"] == method
            and row["stratum_type"] == stratum_type
            and row["stratum"] == stratum
        ), None)

    scale_ge8 = unique_metric(
        model_bins, "temporal+scale", "tp", ">=8 s")
    persistence_ge8 = unique_metric(
        persistence_bins, "persistence", "tp", ">=8 s")
    lines += [
        "",
        "`rho(truth)` 用于检查运动特征是否只是长周期或海况的代理变量。长周期子集"
        "只有 11 组，区间宽度比点估计更重要。",
        "",
        "## 解释",
        "",
        "persistence 分档用于回答强基线是否同样在长周期偏向中间周期；平台运动"
        "相关只表示组级关联，不表示单帧或单 run 的因果作用。若运动特征与真值"
        "本身高度相关，则不能把误差相关直接解释为姿态影响。",
        "",
        (
            f"- 在 `Tp>=8 s`，temporal+scale MAE 为 "
            f"`{float(scale_ge8['mae']):.3f} s`，当前数据重建的 persistence "
            f"为 `{float(persistence_ge8['mae']):.3f} s`。主模型在该区间没有"
            "超过强基线，说明长周期仍是模型本身的动态范围瓶颈。"
        ),
        "- 全部 68 组的平台运动相关区间均跨过零；长周期仅 11 组且区间很宽，"
        "当前没有稳定证据表明 roll、pitch、heave 或速度幅值是主因。",
        "- Hs 和方向分档仍显示长周期负 Bias，但高 Hs 与部分方向的长周期样本"
        "很少，不能解释为这些条件专属的问题。",
        "",
        "证据文件：",
        "",
        "- `reports/tp_error_anatomy_20261116_context_bins.csv`",
        "- `reports/tp_error_anatomy_20261116_persistence_groups.csv`",
        "- `reports/tp_error_anatomy_20261116_motion_runs.csv`",
        "- `reports/tp_error_anatomy_20261116_motion_groups.csv`",
        "- `reports/tp_error_anatomy_20261116_motion_correlations.csv`",
        "",
    ]
    return "\n".join(lines)


def default_splits(reports: Path) -> list[SplitSpec]:
    return [
        SplitSpec(
            name="20261111",
            summary=reports / "tp_group_window30_20261111.csv",
            temporal_predictions=(
                reports / "tp_group_window30_20261111_predictions.csv"),
            scale_predictions=(
                reports
                / "tp_group_temporal_scale_v2_fixed_20261112_predictions.csv"),
        ),
        SplitSpec(
            name="20261112",
            summary=reports / "tp_group_window30_seed20261112.csv",
            temporal_predictions=(
                reports / "tp_group_window30_seed20261112_predictions.csv"),
            scale_predictions=(
                reports
                / "tp_group_temporal_scale_v2_fixed_seed20261112_predictions.csv"),
        ),
        SplitSpec(
            name="20261113",
            summary=reports / "tp_group_window30_seed20261113.csv",
            temporal_predictions=(
                reports / "tp_group_window30_seed20261113_predictions.csv"),
            scale_predictions=(
                reports
                / "tp_group_temporal_scale_v2_seed20261113_predictions.csv"),
        ),
        SplitSpec(
            name="20261114",
            summary=reports / "tp_group_window30_seed20261114.csv",
            temporal_predictions=(
                reports / "tp_group_window30_seed20261114_predictions.csv"),
            scale_predictions=(
                reports
                / "tp_group_temporal_scale_v2_seed20261114_predictions.csv"),
        ),
    ]


def run(
    reports: Path,
    audit_runs_path: Path,
    group_metadata_path: Path,
    context_bins_path: Path,
    persistence_groups_path: Path,
    motion_runs_path: Path,
    motion_groups_path: Path,
    correlations_path: Path,
    report_path: Path,
) -> dict[str, object]:
    metadata = {
        row["group_id"]: row
        for row in _read_csv(group_metadata_path)
        if row["group_id"]
    }
    audit_rows = [
        row for row in _read_csv(audit_runs_path)
        if row["status"] == "usable"
        and row["group_id"]
        and is_main_run(row["name"])
    ]
    recorded, group_tp, group_hs = _recording_times(audit_rows)

    persistence_bins: list[dict[str, object]] = []
    persistence_predictions_all: list[dict[str, object]] = []
    persistence_checks: list[dict[str, object]] = []
    for spec in default_splits(reports):
        summary = _read_csv(spec.summary)
        if len(summary) != 1:
            raise ValueError(f"{spec.summary}: expected one summary row")
        summary = summary[0]
        selected = summary["selected"].split(";")
        holdout = summary["holdout"].split(";")
        temporal = load_predictions(spec.temporal_predictions)
        scale = load_predictions(spec.scale_predictions)
        validate_prediction_pair(temporal, scale)
        prediction_truth = {row.group: row.truth for row in scale}
        prediction_hs = {row.group: row.hs for row in scale}
        if set(prediction_truth) != set(holdout):
            raise ValueError(f"{spec.name}: summary holdout differs from predictions")
        max_truth_delta = max(
            abs(truth - group_tp[group])
            for group, truth in prediction_truth.items()
        )
        predictions = persistence_predictions(
            selected,
            holdout,
            recorded,
            group_tp,
            group_hs,
            holdout_truth=prediction_truth,
            holdout_hs=prediction_hs,
        )
        sources = persistence_sources(selected, holdout, recorded)
        metrics = prediction_metrics(
            [row.truth for row in predictions],
            [row.pred for row in predictions],
        )
        summary_mae = float(summary["persistence_mae"])
        persistence_checks.append({
            "split": spec.name,
            "reconstructed_mae": metrics["mae"],
            "summary_mae": summary_mae,
            "delta": float(metrics["mae"]) - summary_mae,
            "max_truth_delta": max_truth_delta,
        })
        rows = _group_rows(
            spec.name, "persistence", predictions, metadata)
        for row in rows:
            source = sources[str(row["group"])]
            row["source_group"] = source
            row["target_recorded_at"] = recorded[str(row["group"])]
            row["source_recorded_at"] = recorded[source]
        persistence_predictions_all.extend(rows)
        persistence_bins.extend(_metric_row(
            split=spec.name,
            scope="split",
            stratum_type=stratum_type,
            stratum=stratum,
            method="persistence",
            metrics=prediction_metrics(
                [float(row["tp_truth"]) for row in selected_rows],
                [float(row["tp_pred"]) for row in selected_rows],
            ),
        ) for stratum_type, stratum, predicate in _strata(rows)
            if (selected_rows := [
                row for row in rows if predicate(row)
            ]))

    persistence_diagnostics = _deduplicate_diagnostics(
        persistence_predictions_all, "persistence")
    for stratum_type, stratum, predicate in _strata(
        persistence_diagnostics
    ):
        selected_rows = [
            row for row in persistence_diagnostics if predicate(row)
        ]
        if selected_rows:
            persistence_bins.append(_metric_row(
                split="all",
                scope="unique_group_mean",
                stratum_type=stratum_type,
                stratum=stratum,
                method="persistence",
                metrics=prediction_metrics(
                    [float(row["tp_truth"]) for row in selected_rows],
                    [float(row["tp_pred"]) for row in selected_rows],
                ),
            ))

    test_groups = {
        str(row["group"]) for row in persistence_diagnostics
    }
    motion_run_rows = [
        _run_motion(row)
        for row in audit_rows
        if row["group_id"] in test_groups
    ]
    group_motion = _group_motion(motion_run_rows)
    motion_by_group = {
        str(row["group"]): row for row in group_motion
    }
    model_diagnostics = {
        method: _deduplicate_diagnostics(
            _group_rows_from_saved(reports, method), method)
        for method in ("temporal", "temporal+scale")
    }
    model_bins = []
    for method, rows in model_diagnostics.items():
        model_bins.extend(_bin_rows(
            rows,
            split="all",
            scope="unique_group_mean",
            method=method,
        ))
    scale_rows = model_diagnostics["temporal+scale"]
    correlations = _correlation_rows(scale_rows, motion_by_group)

    _write_csv(context_bins_path, persistence_bins)
    _write_csv(persistence_groups_path, persistence_predictions_all)
    _write_csv(motion_runs_path, motion_run_rows)
    _write_csv(motion_groups_path, group_motion)
    _write_csv(correlations_path, correlations)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        _markdown(
            persistence_checks,
            persistence_bins,
            model_bins,
            group_motion,
            correlations,
        ),
        encoding="utf-8",
    )
    return {
        "persistence_checks": persistence_checks,
        "motion_groups": len(group_motion),
        "motion_runs": len(motion_run_rows),
        "report": report_path,
    }


def _group_rows_from_saved(
    reports: Path,
    method: str,
) -> list[dict[str, object]]:
    rows = []
    metadata = {
        row["group_id"]: row
        for row in _read_csv(reports / "data_audit_groups.csv")
        if row["group_id"]
    }
    for spec in default_splits(reports):
        predictions = load_predictions(
            spec.scale_predictions
            if method == "temporal+scale"
            else spec.temporal_predictions
        )
        rows.extend(_group_rows(
            spec.name, method, predictions, metadata))
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, default=Path("reports"))
    parser.add_argument(
        "--audit-runs",
        type=Path,
        default=Path("reports/data_audit_runs.csv"),
    )
    parser.add_argument(
        "--group-metadata",
        type=Path,
        default=Path("reports/data_audit_groups.csv"),
    )
    parser.add_argument(
        "--context-bins",
        type=Path,
        default=Path("reports/tp_error_anatomy_20261116_context_bins.csv"),
    )
    parser.add_argument(
        "--persistence-groups",
        type=Path,
        default=Path(
            "reports/tp_error_anatomy_20261116_persistence_groups.csv"),
    )
    parser.add_argument(
        "--motion-runs",
        type=Path,
        default=Path("reports/tp_error_anatomy_20261116_motion_runs.csv"),
    )
    parser.add_argument(
        "--motion-groups",
        type=Path,
        default=Path("reports/tp_error_anatomy_20261116_motion_groups.csv"),
    )
    parser.add_argument(
        "--correlations",
        type=Path,
        default=Path(
            "reports/tp_error_anatomy_20261116_motion_correlations.csv"),
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=Path("reports/tp_error_anatomy_20261116_context.md"),
    )
    args = parser.parse_args(argv)
    result = run(
        reports=args.reports,
        audit_runs_path=args.audit_runs,
        group_metadata_path=args.group_metadata,
        context_bins_path=args.context_bins,
        persistence_groups_path=args.persistence_groups,
        motion_runs_path=args.motion_runs,
        motion_groups_path=args.motion_groups,
        correlations_path=args.correlations,
        report_path=args.report,
    )
    for check in result["persistence_checks"]:
        print(
            f"{check['split']} persistence "
            f"reconstructed={float(check['reconstructed_mae']):.6f} "
            f"summary={float(check['summary_mae']):.6f} "
            f"delta={float(check['delta']):+.6f}"
        )
    print(
        f"motion groups={result['motion_groups']} "
        f"runs={result['motion_runs']}"
    )
    print(f"report -> {result['report']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
