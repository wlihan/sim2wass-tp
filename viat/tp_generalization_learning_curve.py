"""Measure ridge Tp generalization as independent training-group count grows."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from .tp_error_anatomy import _read_csv, _write_csv
from .tp_external_validation import _metrics, load_validation_data
from .tp_nonlinear_comparison import (
    _group_indices,
    _ridge_fit,
    _ridge_predict,
    load_data,
)


DEFAULT_LAMBDA = 30.0
DEFAULT_SIZES = (12, 24, 36, 48, 60, 72, 84, 96, 114)
REPRODUCTION_TOLERANCE = 1.0e-4


def _balanced_cells(
    groups: list[str],
    values: dict[str, float],
    bands: int = 3,
) -> dict[int, int]:
    ordered = sorted(groups, key=lambda group: (values[group], group))
    output = {}
    for band, members in enumerate(np.array_split(ordered, bands)):
        for group in members:
            output[str(group)] = band
    return output


def stratified_group_sample(
    group_tp: dict[str, float],
    group_hs: dict[str, float],
    count: int,
    seed: int,
) -> list[str]:
    """Sample groups across Tp x Hs thirds with deterministic round-robin."""
    groups = sorted(group_tp)
    if not 0 < count <= len(groups):
        raise ValueError(f"count must be in [1, {len(groups)}], got {count}")
    if set(groups) != set(group_hs):
        raise ValueError("Tp and Hs group keys differ")
    tp_band = _balanced_cells(groups, group_tp)
    hs_band = _balanced_cells(groups, group_hs)
    cells: dict[tuple[int, int], list[str]] = {}
    for group in groups:
        cells.setdefault((tp_band[group], hs_band[group]), []).append(group)

    rng = np.random.default_rng(seed)
    keys = sorted(cells)
    rng.shuffle(keys)
    for key in keys:
        rng.shuffle(cells[key])
    chosen = []
    offset = 0
    while len(chosen) < count:
        advanced = False
        for key in keys:
            index = offset % len(cells[key])
            if len(cells[key]) > index and cells[key][index] not in chosen:
                chosen.append(cells[key][index])
                advanced = True
                if len(chosen) == count:
                    break
        if not advanced:
            break
        offset += 1
    if len(chosen) < count:
        remaining = [group for group in groups if group not in chosen]
        rng.shuffle(remaining)
        chosen.extend(remaining[:count - len(chosen)])
    if len(chosen) != count or len(set(chosen)) != count:
        raise ValueError("stratified sampling failed")
    return sorted(chosen)


def _prediction_metrics(
    validation: dict[str, object],
    model,
) -> dict[str, float | int]:
    rows = []
    for group in sorted(validation["group_rows"]):
        indices = validation["group_rows"][group]
        prediction = float(np.mean(_ridge_predict(validation["X"][indices], model)))
        truth = float(np.mean(validation["truth"][indices]))
        rows.append({
            "group": group,
            "tp_truth": truth,
            "tp_pred": prediction,
        })
    overall = _metrics(rows, 0.0)
    long = _metrics(rows, 7.5)
    return {
        **overall,
        "long_mae": long["mae"],
        "long_bias": long["bias"],
        "long_r2": long["r2"],
        "long_within_0p5s": long["within_0p5s"],
        "long_within_10pct": long["within_10pct"],
    }


def _aggregate(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    output = []
    metrics = (
        "mae", "rmse", "mape", "r2", "bias",
        "within_0p5s", "within_10pct",
        "long_mae", "long_bias", "long_r2",
        "long_within_0p5s", "long_within_10pct",
    )
    for size in sorted({int(row["training_groups"]) for row in rows}):
        members = [
            row for row in rows if int(row["training_groups"]) == size]
        item = {
            "training_groups": size,
            "repeats": len(members),
            "training_rows_mean": float(np.mean([
                int(row["training_rows"]) for row in members])),
        }
        for metric in metrics:
            values = np.asarray(
                [float(row[metric]) for row in members], dtype=np.float64)
            item[f"{metric}_mean"] = float(np.mean(values))
            item[f"{metric}_std"] = float(np.std(values, ddof=0))
            item[f"{metric}_q025"] = float(np.percentile(values, 2.5))
            item[f"{metric}_q975"] = float(np.percentile(values, 97.5))
        output.append(item)
    return output


def _decision(
    aggregate: list[dict[str, object]],
) -> tuple[str, dict[str, float]]:
    by_size = {int(row["training_groups"]): row for row in aggregate}
    mae72 = by_size[72]
    mae96 = by_size[96]
    mae114 = by_size[114]
    value114 = float(mae114["mae_mean"])
    delta_72 = float(mae72["mae_mean"]) - value114
    delta_96 = float(mae96["mae_mean"]) - value114
    delta_long_72 = (
        float(mae72["long_mae_mean"]) - float(mae114["long_mae_mean"]))
    delta_long_96 = (
        float(mae96["long_mae_mean"]) - float(mae114["long_mae_mean"]))
    disjoint_72 = float(mae72["mae_q025"]) > value114
    if delta_72 >= 0.05 and disjoint_72:
        decision = "DATA_QUANTITY_SUPPORTED"
    elif delta_72 < 0.05 or not disjoint_72:
        decision = "PLATEAU_OR_STRUCTURE"
    else:
        decision = "INCONCLUSIVE"
    return decision, {
        "mae_72_minus_114_s": delta_72,
        "mae_96_minus_114_s": delta_96,
        "mae_114_s": value114,
        "long_mae_72_minus_114_s": delta_long_72,
        "long_mae_96_minus_114_s": delta_long_96,
        "long_mae_114_s": float(mae114["long_mae_mean"]),
        "mae_72_q025_gt_mae_114": float(disjoint_72),
    }


def run(
    development_audit_runs: Path,
    development_groups: Path,
    validation_audit_runs: Path,
    validation_groups: Path,
    t006_metrics: Path,
    sizes: tuple[int, ...] = DEFAULT_SIZES,
    repeats: int = 40,
    seed: int = 20261118,
    lam: float = DEFAULT_LAMBDA,
) -> tuple[list[dict[str, object]], list[dict[str, object]], dict[str, object]]:
    development = load_data(development_audit_runs, development_groups)
    validation = load_validation_data(
        validation_audit_runs, validation_groups)
    dev_groups = sorted(development["group_rows"])
    val_groups = set(validation["group_rows"])
    if set(dev_groups) & val_groups:
        raise ValueError("development and validation groups overlap")
    if max(sizes) > len(dev_groups):
        raise ValueError("training size exceeds development pool")

    dev_group_hs = {
        group: float(np.mean(development["hs"][rows]))
        for group, rows in development["group_rows"].items()
    }
    repeat_rows = []
    for size in sizes:
        n_repeats = 1 if size == len(dev_groups) else repeats
        for repeat in range(n_repeats):
            subset = stratified_group_sample(
                development["group_tp"],
                dev_group_hs,
                size,
                seed + 1009 * int(size) + repeat,
            )
            if len(subset) != size or len(set(subset)) != size:
                raise ValueError(f"N={size}: invalid training subset")
            if set(subset) & val_groups:
                raise ValueError(f"N={size}: training subset overlaps validation")
            train_rows = _group_indices(subset, development["group_rows"])
            model = _ridge_fit(
                development["X"][train_rows],
                development["truth"][train_rows],
                lam,
            )
            metrics = _prediction_metrics(validation, model)
            repeat_rows.append({
                "training_groups": size,
                "repeat": repeat,
                "sample_seed": seed + 1009 * int(size) + repeat,
                "training_rows": int(train_rows.size),
                **metrics,
            })

    aggregate = _aggregate(repeat_rows)
    expected = next(
        row for row in _read_csv(t006_metrics)
        if row["model"] == "ridge" and row["subset"] == "all"
    )
    full = next(row for row in aggregate if row["training_groups"] == 114)
    reproduction_differences = {
        metric: abs(float(full[f"{metric}_mean"]) - float(expected[metric]))
        for metric in (
            "mae", "rmse", "mape", "r2", "bias",
            "within_0p5s", "within_10pct",
        )
    }
    if max(reproduction_differences.values()) > REPRODUCTION_TOLERANCE:
        raise ValueError(
            "N=114 does not reproduce T006 ridge: "
            f"{reproduction_differences}")

    decision, contrasts = _decision(aggregate)
    summary = {
        "decision": decision,
        "lambda": lam,
        "repeats_per_partial_size": repeats,
        "development_groups": len(dev_groups),
        "validation_groups": len(val_groups),
        "training_group_sizes": list(sizes),
        "test_is_blind": False,
        "t006_reproduction_max_abs_difference": max(
            reproduction_differences.values()),
        "t006_reproduction_tolerance": REPRODUCTION_TOLERANCE,
        **contrasts,
        "aggregate": aggregate,
        "t006_expected": {
            metric: float(expected[metric]) for metric in reproduction_differences
        },
    }
    return repeat_rows, aggregate, summary


def _report(
    aggregate: list[dict[str, object]],
    summary: dict[str, object],
) -> str:
    lines = [
        "# T008: 独立训练组数量学习曲线",
        "",
        "日期：2026-11-18",
        "",
        "## 结论",
        "",
        f"- Verdict：`{summary['decision']}`。",
        f"- N=114 MAE：`{float(summary['mae_114_s']):.4f} s`，"
        "与 T006 最大复现差："
        f"`{float(summary['t006_reproduction_max_abs_difference']):.3g}`。",
        f"- N=72 − N=114 MAE："
        f"`{float(summary['mae_72_minus_114_s']):+.4f} s`；"
        f"N=96 − N=114：`{float(summary['mae_96_minus_114_s']):+.4f} s`。",
        f"- `Tp>=7.5 s` 的 N=72 − N=114 MAE："
        f"`{float(summary['long_mae_72_minus_114_s']):+.4f} s`；"
        f"N=96 − N=114："
        f"`{float(summary['long_mae_96_minus_114_s']):+.4f} s`。",
        "",
        "所有规模使用同一 tpval20 18 组测试集、同一 310 维特征和固定 λ=30。"
        "tpval20 已在前序任务中使用，因此本曲线是数量诊断，不是新的盲测。",
        "",
        "## 学习曲线",
        "",
        "| 训练组 | 重复 | MAE mean [95%] | long MAE | MAPE | R2 | Bias | "
        "≤0.5 s | ≤10% |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in aggregate:
        lines.append(
            f"| {row['training_groups']} | {row['repeats']} | "
            f"{float(row['mae_mean']):.4f} "
            f"[{float(row['mae_q025']):.4f}, {float(row['mae_q975']):.4f}] | "
            f"{float(row['long_mae_mean']):.4f} | "
            f"{float(row['mape_mean']):.1%} | "
            f"{float(row['r2_mean']):.3f} | "
            f"{float(row['bias_mean']):+.3f} | "
            f"{float(row['within_0p5s_mean']):.1%} | "
            f"{float(row['within_10pct_mean']):.1%} |")

    lines += [
        "",
        "## 预注册判定",
        "",
        "- `DATA_QUANTITY_SUPPORTED`：72→114 平均 MAE 降幅至少 0.05 s，"
        "且 72 组重复的 2.5% 分位仍高于 114 组 MAE。",
        "- `PLATEAU_OR_STRUCTURE`：最后区间收益小于 0.05 s，或 114 组落在 72 组"
        "重复分布内。",
        "- 96→114 只作敏感性检查，不替换主门槛。",
        "",
        "## 解释限制",
        "",
        "- tpval20 的 Tp 分布偏长，绝对 MAE 高于开发集均值是预期现象；曲线只比较"
        "同一测试集上的训练规模变化。",
        "- 每个训练子集按 Tp×Hs 三分位单元分层，重复间差异代表子集组成敏感性。",
        "- 114 组固定曲线不能单独证明“质量无问题”；它只判断已冻结特征和模型是否"
        "仍从更多独立组获益。",
        "- 原始证据：`reports/tp_generalization_learning_curve_20261118_repeats.csv`、"
        "`reports/tp_generalization_learning_curve_20261118_summary.json`。",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--development-audit-runs",
        type=Path,
        default=Path("reports/data_audit_runs.csv"),
    )
    parser.add_argument(
        "--development-groups",
        type=Path,
        default=Path("reports/data_audit_groups.csv"),
    )
    parser.add_argument(
        "--validation-audit-runs",
        type=Path,
        default=Path("reports/tpval20_audit_20261118_runs.csv"),
    )
    parser.add_argument(
        "--validation-groups",
        type=Path,
        default=Path("reports/tpval20_audit_20261118_groups.csv"),
    )
    parser.add_argument(
        "--t006-metrics",
        type=Path,
        default=Path("reports/tp_external_validation_tpval20_20261118.csv"),
    )
    parser.add_argument(
        "--sizes",
        type=int,
        nargs="+",
        default=list(DEFAULT_SIZES),
    )
    parser.add_argument("--repeats", type=int, default=40)
    parser.add_argument("--seed", type=int, default=20261118)
    parser.add_argument("--lambda-value", type=float, default=DEFAULT_LAMBDA)
    parser.add_argument(
        "--repeats-output",
        type=Path,
        default=Path(
            "reports/tp_generalization_learning_curve_20261118_repeats.csv"),
    )
    parser.add_argument(
        "--aggregate-output",
        type=Path,
        default=Path(
            "reports/tp_generalization_learning_curve_20261118.csv"),
    )
    parser.add_argument(
        "--summary-output",
        type=Path,
        default=Path(
            "reports/tp_generalization_learning_curve_20261118_summary.json"),
    )
    parser.add_argument(
        "--report-output",
        type=Path,
        default=Path("reports/tp_generalization_learning_curve_20261118.md"),
    )
    args = parser.parse_args(argv)

    repeat_rows, aggregate, summary = run(
        args.development_audit_runs,
        args.development_groups,
        args.validation_audit_runs,
        args.validation_groups,
        args.t006_metrics,
        tuple(args.sizes),
        args.repeats,
        args.seed,
        args.lambda_value,
    )
    _write_csv(args.repeats_output, repeat_rows)
    _write_csv(args.aggregate_output, aggregate)
    args.summary_output.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    args.report_output.write_text(
        _report(aggregate, summary), encoding="utf-8")
    print(json.dumps({
        key: value for key, value in summary.items() if key != "aggregate"
    }, indent=2, ensure_ascii=False))
    print(f"report -> {args.report_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
