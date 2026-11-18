"""Audit saved group-level Tp predictions without rebuilding model features."""

from __future__ import annotations

import argparse
import csv
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

import numpy as np


@dataclass(frozen=True)
class SplitSpec:
    name: str
    temporal_summary: Path
    temporal_predictions: Path
    scale_summary: Path
    scale_predictions: Path


@dataclass(frozen=True)
class Prediction:
    group: str
    truth: float
    pred: float
    hs: float

    @property
    def error(self) -> float:
        return self.pred - self.truth


TP_BINS = (
    ("<4 s", -math.inf, 4.0),
    ("4-5.5 s", 4.0, 5.5),
    ("5.5-7 s", 5.5, 7.0),
    ("7-8 s", 7.0, 8.0),
    (">=8 s", 8.0, math.inf),
    (">=7.5 s", 7.5, math.inf),
)
HS_BINS = (
    ("<1 m", -math.inf, 1.0),
    ("1-2 m", 1.0, 2.0),
    (">=2 m", 2.0, math.inf),
)


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _finite(value: str, field: str, path: Path) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{path}: non-finite {field}={value!r}")
    return number


def load_predictions(path: Path) -> list[Prediction]:
    rows = _read_csv(path)
    required = {"group", "tp_truth", "tp_pred", "hs_truth"}
    if not rows or not required.issubset(rows[0]):
        raise ValueError(f"{path}: missing columns {sorted(required)}")
    predictions = [
        Prediction(
            group=row["group"],
            truth=_finite(row["tp_truth"], "tp_truth", path),
            pred=_finite(row["tp_pred"], "tp_pred", path),
            hs=_finite(row["hs_truth"], "hs_truth", path),
        )
        for row in rows
    ]
    groups = [row.group for row in predictions]
    if len(groups) != len(set(groups)):
        raise ValueError(f"{path}: duplicate prediction groups")
    return predictions


def validate_prediction_pair(
    temporal: list[Prediction],
    scale: list[Prediction],
) -> None:
    temporal_by_group = {row.group: row for row in temporal}
    scale_by_group = {row.group: row for row in scale}
    if temporal_by_group.keys() != scale_by_group.keys():
        raise ValueError("temporal and temporal+scale holdouts differ")
    for group, left in temporal_by_group.items():
        right = scale_by_group[group]
        if not math.isclose(left.truth, right.truth, rel_tol=0.0, abs_tol=1e-12):
            raise ValueError(f"Tp truth differs for group {group}")
        if not math.isclose(left.hs, right.hs, rel_tol=0.0, abs_tol=1e-12):
            raise ValueError(f"Hs truth differs for group {group}")


def prediction_metrics(
    truth: Iterable[float],
    pred: Iterable[float],
) -> dict[str, float | int]:
    target = np.asarray(list(truth), dtype=np.float64)
    output = np.asarray(list(pred), dtype=np.float64)
    if target.shape != output.shape or target.ndim != 1 or len(target) == 0:
        raise ValueError("truth and pred must be non-empty equal-length vectors")
    error = output - target
    abs_error = np.abs(error)
    relative_error = abs_error / np.maximum(np.abs(target), 1e-12)
    denominator = float(np.sum((target - target.mean()) ** 2))
    return {
        "n_groups": int(len(target)),
        "mae": float(abs_error.mean()),
        "rmse": float(np.sqrt(np.mean(error ** 2))),
        "bias": float(error.mean()),
        "mape": float(relative_error.mean()),
        "within_0p5s": float(np.mean(abs_error <= 0.5)),
        "within_10pct": float(np.mean(relative_error <= 0.10)),
        "r2": (
            float(1.0 - np.sum(error ** 2) / denominator)
            if denominator > 1e-12 else float("nan")
        ),
    }


def _parse_speeds(value: str) -> tuple[float, ...]:
    return tuple(sorted({
        float(item) for item in value.split(";") if item.strip()
    }))


def speed_category(value: str) -> str:
    speeds = _parse_speeds(value)
    if not speeds:
        return "unknown"
    if all(abs(speed) <= 1e-12 for speed in speeds):
        return "stationary"
    if len(speeds) == 1:
        return "single_speed"
    return "speed_sweep"


def _bin_name(value: float, bins: tuple[tuple[str, float, float], ...]) -> str:
    for name, low, high in bins:
        if low <= value < high:
            return name
    raise ValueError(f"value {value} is outside all bins")


def _summary_mismatches(
    computed: dict[str, float | int],
    expected: dict[str, str],
    path: Path,
) -> list[str]:
    mismatches = []
    for key in (
        "mae", "rmse", "bias", "mape",
        "within_0p5s", "within_10pct", "r2",
    ):
        actual = float(computed[key])
        expected_value = float(expected[key])
        if not math.isclose(actual, expected_value, rel_tol=1e-10, abs_tol=1e-10):
            mismatches.append(
                f"{path.name}: {key}={actual:.12g}, "
                f"summary={expected_value:.12g}"
            )
    return mismatches


def _metric_row(
    *,
    split: str,
    scope: str,
    stratum_type: str,
    stratum: str,
    method: str,
    metrics: dict[str, float | int],
) -> dict[str, object]:
    return {
        "split": split,
        "scope": scope,
        "stratum_type": stratum_type,
        "stratum": stratum,
        "method": method,
        **{key: metrics[key] for key in (
            "n_groups", "mae", "rmse", "bias", "mape",
            "within_0p5s", "within_10pct", "r2",
        )},
    }


def _group_rows(
    split: str,
    method: str,
    predictions: list[Prediction],
    metadata: dict[str, dict[str, str]],
) -> list[dict[str, object]]:
    output = []
    for row in predictions:
        if row.group not in metadata:
            raise ValueError(f"{split}: missing metadata for {row.group}")
        meta = metadata[row.group]
        output.append({
            "split": split,
            "method": method,
            "group": row.group,
            "tp_truth": row.truth,
            "tp_pred": row.pred,
            "error": row.error,
            "abs_error": abs(row.error),
            "relative_error": abs(row.error) / max(abs(row.truth), 1e-12),
            "hs_truth": row.hs,
            "speeds": meta["speeds"],
            "speed_category": speed_category(meta["speeds"]),
            "direction_deg": meta["directions"],
            "platform_mode": meta["modes"],
            "tp_bin": _bin_name(row.truth, TP_BINS),
            "hs_bin": _bin_name(row.hs, HS_BINS),
        })
    return output


def _deduplicate_diagnostics(
    rows: list[dict[str, object]],
    method: str,
) -> list[dict[str, object]]:
    grouped: dict[str, list[dict[str, object]]] = {}
    for row in rows:
        if row["method"] == method:
            grouped.setdefault(str(row["group"]), []).append(row)
    output = []
    for group, members in sorted(grouped.items()):
        truth = float(np.mean([float(row["tp_truth"]) for row in members]))
        error = float(np.mean([float(row["error"]) for row in members]))
        output.append({
            "group": group,
            "tp_truth": truth,
            "tp_pred": truth + error,
            "error": error,
            "hs_truth": float(np.mean([
                float(row["hs_truth"]) for row in members
            ])),
            "speeds": str(members[0]["speeds"]),
            "speed_category": str(members[0]["speed_category"]),
            "direction_deg": str(members[0]["direction_deg"]),
            "platform_mode": str(members[0]["platform_mode"]),
            "repeat_count": len(members),
        })
    return output


def _strata(
    rows: list[dict[str, object]],
) -> list[tuple[str, str, Callable[[dict[str, object]], bool]]]:
    output: list[tuple[str, str, Callable[[dict[str, object]], bool]]] = []
    for name, low, high in TP_BINS:
        output.append((
            "tp", name,
            lambda row, low=low, high=high:
            low <= float(row["tp_truth"]) < high,
        ))
    for name, low, high in HS_BINS:
        output.append((
            "hs", name,
            lambda row, low=low, high=high:
            low <= float(row["hs_truth"]) < high,
        ))
    for name in sorted({str(row["speed_category"]) for row in rows}):
        output.append((
            "speed", name,
            lambda row, name=name: row["speed_category"] == name,
        ))
    for name in sorted(
        {str(row["direction_deg"]) for row in rows}, key=float
    ):
        output.append((
            "direction_deg", name,
            lambda row, name=name: row["direction_deg"] == name,
        ))
    for name in sorted({str(row["platform_mode"]) for row in rows}):
        output.append((
            "platform_mode", name,
            lambda row, name=name: row["platform_mode"] == name,
        ))
    return output


def _bin_rows(
    rows: list[dict[str, object]],
    split: str,
    scope: str,
    method: str,
) -> list[dict[str, object]]:
    output = []
    for stratum_type, stratum, predicate in _strata(rows):
        selected = [row for row in rows if predicate(row)]
        if not selected:
            continue
        metrics = prediction_metrics(
            [float(row["tp_truth"]) for row in selected],
            [float(row["tp_pred"]) for row in selected],
        )
        output.append(_metric_row(
            split=split,
            scope=scope,
            stratum_type=stratum_type,
            stratum=stratum,
            method=method,
            metrics=metrics,
        ))
    return output


def _fmt(value: object, digits: int = 3, percent: bool = False) -> str:
    if value is None or value == "":
        return "—"
    number = float(value)
    if not math.isfinite(number):
        return "—"
    return f"{100 * number:.1f}%" if percent else f"{number:.{digits}f}"


def _find_bin(
    rows: list[dict[str, object]],
    *,
    scope: str,
    stratum_type: str,
    stratum: str,
    method: str,
) -> dict[str, object] | None:
    return next((
        row for row in rows
        if row["scope"] == scope
        and row["stratum_type"] == stratum_type
        and row["stratum"] == stratum
        and row["method"] == method
    ), None)


def _markdown(
    split_results: list[dict[str, object]],
    bin_rows: list[dict[str, object]],
    groups: list[dict[str, object]],
    diagnostics: dict[str, list[dict[str, object]]],
    persistence: list[dict[str, object]],
) -> str:
    lines = [
        "# T001: temporal+scale Tp 分档误差分析",
        "",
        "日期：2026-11-16",
        "",
        "## 口径与数据可用性",
        "",
        "- 输入是四套已保存的 30 秒组级预测，本轮没有重新训练模型。",
        "- 四套 temporal 与 temporal+scale 使用相同 holdout、Tp truth 和 Hs truth；"
        "分档同时给出 split 口径与唯一组去重诊断。",
        "- 唯一组诊断先平均同一组在不同划分中的重复误差，只用于解释误差模式，"
        "不是新的模型验收分数。",
        "- 预测是整组平均值，不能识别同一波浪组内不同船速或航向的 run 级效应。",
        "- T001A 最初生成时数据盘未挂载。T001B 已于 2026-11-18 以只读方式"
        "挂载数据盘，并读取 `params.json` 与 `metadata/poses.json`；补充结果见"
        "`tp_error_anatomy_20261116_context.md`。",
        "- 当前数据可按 `_recorded_at` 确定性重建 persistence，但总体 MAE 相对"
        "历史 summary 有轻微漂移；对应分档标记为当前数据重建诊断，不冒充历史"
        "原始 persistence 预测。",
        "",
        "## 四套划分校验与总体结果",
        "",
        "| split | method | MAE | RMSE | MAPE | ≤0.5 s | ≤10% | R² | Bias |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in split_results:
        lines.append(
            f"| {row['split']} | {row['method']} | {_fmt(row['mae'])} | "
            f"{_fmt(row['rmse'])} | {_fmt(row['mape'], percent=True)} | "
            f"{_fmt(row['within_0p5s'], percent=True)} | "
            f"{_fmt(row['within_10pct'], percent=True)} | "
            f"{_fmt(row['r2'])} | {_fmt(row['bias'])} |"
        )
    lines += [
        "",
        "| split | persistence MAE |",
        "|---|---:|",
    ]
    for row in persistence:
        lines.append(f"| {row['split']} | {_fmt(row['mae'])} |")

    lines += [
        "",
        "四套总体指标均由预测 CSV 复算并与 summary 在 `1e-10` 内一致。"
        "四套共有 68 个唯一测试组，因此不能把 92 条 split-group 记录当作"
        "独立样本。",
        "",
        "## Tp 分档：唯一组诊断",
        "",
        "| Tp 档 | 唯一组数 | temporal MAE / Bias | "
        "temporal+scale MAE / Bias | ≤0.5 s | ≤10% |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for name, _, _ in TP_BINS:
        temporal = _find_bin(
            bin_rows, scope="unique_group_mean", stratum_type="tp",
            stratum=name, method="temporal")
        scale = _find_bin(
            bin_rows, scope="unique_group_mean", stratum_type="tp",
            stratum=name, method="temporal+scale")
        if scale is None:
            continue
        lines.append(
            f"| {name} | {scale['n_groups']} | "
            f"{_fmt(temporal['mae'])} / {_fmt(temporal['bias'])} | "
            f"{_fmt(scale['mae'])} / {_fmt(scale['bias'])} | "
            f"{_fmt(scale['within_0p5s'], percent=True)} | "
            f"{_fmt(scale['within_10pct'], percent=True)} |"
        )

    scales_by_tp = {
        name: _find_bin(
            bin_rows, scope="unique_group_mean", stratum_type="tp",
            stratum=name, method="temporal+scale")
        for name, _, _ in TP_BINS
    }
    temporal_ge8 = _find_bin(
        bin_rows, scope="unique_group_mean", stratum_type="tp",
        stratum=">=8 s", method="temporal")
    scale_ge8 = scales_by_tp[">=8 s"]
    long_groups = [
        row for row in diagnostics["temporal+scale"]
        if float(row["tp_truth"]) >= 7.0
    ]

    lines += [
        "",
        "## Hs 分档：唯一组诊断",
        "",
        "| Hs 档 | 唯一组数 | temporal+scale MAE | Bias | MAPE |",
        "|---|---:|---:|---:|---:|",
    ]
    for name, _, _ in HS_BINS:
        row = _find_bin(
            bin_rows, scope="unique_group_mean", stratum_type="hs",
            stratum=name, method="temporal+scale")
        if row is not None:
            lines.append(
                f"| {name} | {row['n_groups']} | {_fmt(row['mae'])} | "
                f"{_fmt(row['bias'])} | {_fmt(row['mape'], percent=True)} |"
            )

    lines += [
        "",
        "## 速度、方向与模式：唯一组诊断",
        "",
        "船速和波向来自 `data_audit_groups.csv`。下表的组级关联不能分解为同一组"
        "内不同 run 的因果效应。",
        "",
        "| 维度 | 类别 | 唯一组数 | temporal+scale MAE | Bias | "
        "≤0.5 s | ≤10% |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for stratum_type in ("speed", "direction_deg", "platform_mode"):
        for row in bin_rows:
            if (
                row["scope"] == "unique_group_mean"
                and row["stratum_type"] == stratum_type
                and row["method"] == "temporal+scale"
            ):
                lines.append(
                    f"| {stratum_type} | {row['stratum']} | "
                    f"{row['n_groups']} | {_fmt(row['mae'])} | "
                    f"{_fmt(row['bias'])} | "
                    f"{_fmt(row['within_0p5s'], percent=True)} | "
                    f"{_fmt(row['within_10pct'], percent=True)} |"
                )

    lines += [
        "",
        "## 长周期关联（Tp>=7 s，唯一组诊断）",
        "",
        "| 维度 | 类别 | 长周期组数 | temporal+scale MAE | Bias |",
        "|---|---|---:|---:|---:|",
    ]
    for stratum_type, stratum, predicate in _strata(long_groups):
        if stratum_type not in (
            "hs", "speed", "direction_deg", "platform_mode",
        ):
            continue
        selected = [row for row in long_groups if predicate(row)]
        if not selected:
            continue
        metrics = prediction_metrics(
            [float(row["tp_truth"]) for row in selected],
            [float(row["tp_pred"]) for row in selected],
        )
        lines.append(
            f"| {stratum_type} | {stratum} | {metrics['n_groups']} | "
            f"{_fmt(metrics['mae'])} | {_fmt(metrics['bias'])} |"
        )

    lines += [
        "",
        "## 长周期组明细",
        "",
        "| group | Tp truth | Tp pred | error | Hs | speeds | direction | mode |",
        "|---|---:|---:|---:|---:|---|---:|---|",
    ]
    for row in long_groups:
        lines.append(
            f"| {row['group']} | {_fmt(row['tp_truth'])} | "
            f"{_fmt(row['tp_pred'])} | {_fmt(row['error'])} | "
            f"{_fmt(row['hs_truth'])} | {row['speeds']} | "
            f"{row['direction_deg']} | {row['platform_mode']} |"
        )

    lines += [
        "",
        "## 解释",
        "",
        f"- `Tp>=8 s` 的 temporal 平均 Bias 为 "
        f"`{_fmt(temporal_ge8['bias'])} s`，temporal+scale 为 "
        f"`{_fmt(scale_ge8['bias'])} s`；尺度分支减弱但没有消除低估。",
        f"- 共有 {len(long_groups)} 个唯一组的 `Tp>=7 s`；"
        "当前结果不能支持“长周期低估只发生在某一方向或平台模式”。",
        "- `Hs<1 m` 和 `1–2 m` 都包含多个长周期组且 Bias 为负；"
        "`Hs>=2 m` 的长周期组只有 1 个，不能据此判断交互作用。",
        "- 波向 `0°` 和 `60°` 各有多个长周期组且 Bias 为负；"
        "其他方向的长周期样本不足以做稳定比较。",
        "- 大多数长周期组只有单一 0.5 m/s 航速，且预测已经按组平均；"
        "因此速度扫描与单速组的差异不能解释为遭遇频率效应。",
        "- T001B 已从 90 个主 run 的 `poses.json` 计算 roll、pitch、heave 和"
        "平动速度。整体 68 组的运动相关区间均跨过零；11 个长周期组的区间很宽，"
        "没有稳定证据表明平台运动是主因。详见补充报告。",
        "- 当前数据重建的 persistence 在 `Tp>=8 s` 上 MAE 约 `1.038 s`，"
        "temporal+scale 约 `1.438 s`；主模型在长周期段没有超过强基线。",
        "",
        "## 唯一推荐方向",
        "",
        "下一步优先验证**长波可观测性**：先对当前 37 维 scale 特征做受控子组"
        "消融，确认径向谱、峰值波长、谱熵和方向各自对长周期的贡献。只有现有尺度"
        "分支被证明对 `Tp>=7 s` 几乎没有信息后，再投入多帧世界系拼接。本轮不建议"
        "并行启动遭遇频率修正，原因是尚无 run 级证据表明速度是主因。",
        "",
        "## 证据文件",
        "",
        "- `reports/tp_error_anatomy_20261116_groups.csv`",
        "- `reports/tp_error_anatomy_20261116_bins.csv`",
        "- `reports/tp_error_anatomy_20261116_context.md`",
        "- `reports/tp_error_anatomy_20261116_context_bins.csv`",
        "- `reports/tp_error_anatomy_20261116_motion_correlations.csv`",
        "",
    ]
    return "\n".join(lines)


def _write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    if not rows:
        raise ValueError(f"refusing to write empty CSV: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def run(
    splits: list[SplitSpec],
    metadata_path: Path,
    groups_path: Path,
    bins_path: Path,
    report_path: Path,
) -> dict[str, object]:
    metadata = {
        row["group_id"]: row
        for row in _read_csv(metadata_path)
        if row["group_id"]
    }
    all_groups: list[dict[str, object]] = []
    all_bins: list[dict[str, object]] = []
    split_results: list[dict[str, object]] = []
    persistence: list[dict[str, object]] = []

    for spec in splits:
        temporal = load_predictions(spec.temporal_predictions)
        scale = load_predictions(spec.scale_predictions)
        validate_prediction_pair(temporal, scale)
        temporal_summary_rows = _read_csv(spec.temporal_summary)
        scale_summary_rows = _read_csv(spec.scale_summary)
        if len(temporal_summary_rows) != 1 or len(scale_summary_rows) != 1:
            raise ValueError(f"{spec.name}: expected one summary row per model")
        summaries = {
            "temporal": (temporal_summary_rows[0], spec.temporal_summary),
            "temporal+scale": (scale_summary_rows[0], spec.scale_summary),
        }
        for method, predictions in (
            ("temporal", temporal),
            ("temporal+scale", scale),
        ):
            metrics = prediction_metrics(
                [row.truth for row in predictions],
                [row.pred for row in predictions],
            )
            summary, summary_path = summaries[method]
            mismatches = _summary_mismatches(metrics, summary, summary_path)
            if mismatches:
                raise ValueError("; ".join(mismatches))
            split_results.append({
                "split": spec.name,
                "method": method,
                **metrics,
            })
            groups = _group_rows(spec.name, method, predictions, metadata)
            all_groups.extend(groups)
            all_bins.extend(_bin_rows(
                groups, split=spec.name, scope="split", method=method))

        temporal_persistence = float(
            temporal_summary_rows[0]["persistence_mae"])
        scale_persistence = float(scale_summary_rows[0]["persistence_mae"])
        if not math.isclose(
            temporal_persistence, scale_persistence,
            rel_tol=0.0, abs_tol=1e-12,
        ):
            raise ValueError(f"{spec.name}: persistence baseline differs")
        persistence.append({
            "split": spec.name,
            "scope": "split",
            "stratum_type": "all",
            "stratum": "all",
            "method": "persistence",
            "n_groups": len(temporal),
            "mae": temporal_persistence,
        })

    diagnostics = {
        method: _deduplicate_diagnostics(all_groups, method)
        for method in ("temporal", "temporal+scale")
    }
    for method, rows in diagnostics.items():
        all_bins.extend(_bin_rows(
            rows,
            split="all",
            scope="unique_group_mean",
            method=method,
        ))
    all_bins.extend(persistence)

    _write_csv(groups_path, all_groups)
    _write_csv(bins_path, all_bins)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        _markdown(
            split_results, all_bins, all_groups, diagnostics, persistence),
        encoding="utf-8",
    )
    return {
        "split_results": split_results,
        "unique_groups": len(diagnostics["temporal+scale"]),
        "groups_path": groups_path,
        "bins_path": bins_path,
        "report_path": report_path,
    }


def default_splits(reports: Path) -> list[SplitSpec]:
    return [
        SplitSpec(
            name="20261111",
            temporal_summary=reports / "tp_group_window30_20261111.csv",
            temporal_predictions=(
                reports / "tp_group_window30_20261111_predictions.csv"),
            scale_summary=(
                reports / "tp_group_temporal_scale_v2_fixed_20261112.csv"),
            scale_predictions=(
                reports
                / "tp_group_temporal_scale_v2_fixed_20261112_predictions.csv"),
        ),
        SplitSpec(
            name="20261112",
            temporal_summary=reports / "tp_group_window30_seed20261112.csv",
            temporal_predictions=(
                reports / "tp_group_window30_seed20261112_predictions.csv"),
            scale_summary=(
                reports
                / "tp_group_temporal_scale_v2_fixed_seed20261112.csv"),
            scale_predictions=(
                reports
                / "tp_group_temporal_scale_v2_fixed_seed20261112_predictions.csv"),
        ),
        SplitSpec(
            name="20261113",
            temporal_summary=reports / "tp_group_window30_seed20261113.csv",
            temporal_predictions=(
                reports / "tp_group_window30_seed20261113_predictions.csv"),
            scale_summary=(
                reports / "tp_group_temporal_scale_v2_seed20261113.csv"),
            scale_predictions=(
                reports / "tp_group_temporal_scale_v2_seed20261113_predictions.csv"),
        ),
        SplitSpec(
            name="20261114",
            temporal_summary=reports / "tp_group_window30_seed20261114.csv",
            temporal_predictions=(
                reports / "tp_group_window30_seed20261114_predictions.csv"),
            scale_summary=(
                reports / "tp_group_temporal_scale_v2_seed20261114.csv"),
            scale_predictions=(
                reports / "tp_group_temporal_scale_v2_seed20261114_predictions.csv"),
        ),
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, default=Path("reports"))
    parser.add_argument(
        "--metadata",
        type=Path,
        default=Path("reports/data_audit_groups.csv"),
    )
    parser.add_argument(
        "--groups-output",
        type=Path,
        default=Path("reports/tp_error_anatomy_20261116_groups.csv"),
    )
    parser.add_argument(
        "--bins-output",
        type=Path,
        default=Path("reports/tp_error_anatomy_20261116_bins.csv"),
    )
    parser.add_argument(
        "--report-output",
        type=Path,
        default=Path("reports/tp_error_anatomy_20261116.md"),
    )
    args = parser.parse_args(argv)
    splits = default_splits(args.reports)
    result = run(
        splits,
        metadata_path=args.metadata,
        groups_path=args.groups_output,
        bins_path=args.bins_output,
        report_path=args.report_output,
    )
    print(f"validated {len(splits) * 2} model/split summaries")
    print(f"unique groups={result['unique_groups']}")
    print(f"groups -> {result['groups_path']}")
    print(f"bins -> {result['bins_path']}")
    print(f"report -> {result['report_path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
