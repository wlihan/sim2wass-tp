"""Evaluate a training-fold-selected low-dimensional temporal long-wave model."""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy.stats import pearsonr

from .tp_context_audit import default_splits, persistence_sources
from .tp_error_anatomy import _read_csv, _write_csv
from .tp_longwave_separability import candidate_descriptors
from .tp_nonlinear_comparison import (
    _group_indices,
    _group_metric,
    _ridge_fit,
    _ridge_predict,
    load_data,
)


LAMBDA = 30.0
SELECTED_FEATURES = 8
CORRELATION_PRUNE = 0.95
MIN_MEAN_OVERALL_GAIN_S = 0.02
MIN_MEAN_LONG_GAIN_S = 0.05
MAX_WORST_SPLIT_DEGRADATION_S = 0.02


def select_longwave_features(
    X: np.ndarray,
    truth: np.ndarray,
    group_rows: dict[str, np.ndarray],
    selected_groups: list[str],
    candidate_index: np.ndarray,
    candidate_names: list[str],
    count: int = SELECTED_FEATURES,
    correlation_prune: float = CORRELATION_PRUNE,
) -> list[dict[str, object]]:
    groups = sorted(selected_groups)
    feature_means = np.stack([
        X[group_rows[group]][:, candidate_index].mean(axis=0)
        for group in groups
    ])
    target = np.asarray([
        float(np.mean(truth[group_rows[group]])) for group in groups
    ])
    correlations = np.asarray([
        abs(float(pearsonr(feature_means[:, index], target).statistic))
        if feature_means[:, index].std() > 1e-12
        else 0.0
        for index in range(feature_means.shape[1])
    ])
    order = np.argsort(correlations)[::-1]
    selected: list[int] = []
    selected_rows: list[dict[str, object]] = []
    for candidate_position in order:
        if len(selected) >= count:
            break
        if selected:
            between = np.asarray([
                abs(float(pearsonr(
                    feature_means[:, candidate_position],
                    feature_means[:, existing],
                ).statistic))
                if (
                    feature_means[:, candidate_position].std() > 1e-12
                    and feature_means[:, existing].std() > 1e-12
                )
                else 0.0
                for existing in selected
            ])
            if float(between.max()) >= correlation_prune:
                continue
        selected.append(int(candidate_position))
        selected_rows.append({
            "rank": len(selected),
            "index": int(candidate_index[candidate_position]),
            "name": candidate_names[candidate_position],
            "training_abs_pearson": float(
                correlations[candidate_position]),
        })
    if len(selected) < count:
        raise ValueError(
            f"only {len(selected)} low-correlation features available")
    return selected_rows


def _predict(
    X_train: np.ndarray,
    y_train: np.ndarray,
    X_all: np.ndarray,
    rows: np.ndarray,
) -> np.ndarray:
    model = _ridge_fit(X_train, y_train, LAMBDA)
    prediction = np.full(len(X_all), np.nan, dtype=np.float64)
    prediction[rows] = _ridge_predict(X_all[rows], model)
    return prediction


def _long_groups(
    groups: list[str],
    group_rows: dict[str, np.ndarray],
    truth: np.ndarray,
) -> list[str]:
    return [
        group for group in groups
        if float(np.mean(truth[group_rows[group]])) >= 7.5
    ]


def _decision(summary: dict[str, object]) -> str:
    overall_gain = float(summary["fusion_mean_overall_gain_s"])
    long_gain = float(summary["fusion_mean_long_gain_s"])
    worst = float(summary["fusion_worst_split_degradation_s"])
    beats_persistence = (
        float(summary["visual+lowwave_all_mean_mae"])
        < float(summary["persistence_all_mean_mae"])
    )
    if (
        overall_gain >= MIN_MEAN_OVERALL_GAIN_S
        and long_gain >= MIN_MEAN_LONG_GAIN_S
        and worst <= MAX_WORST_SPLIT_DEGRADATION_S
        and beats_persistence
    ):
        return "LONGWAVE_DEV_SUPPORTED"
    if overall_gain > 0.0:
        return "LONGWAVE_DEV_PARTIAL"
    return "LONGWAVE_DEV_NOT_SUPPORTED"


def run(
    reports: Path,
    audit_runs: Path,
    audit_groups: Path,
    seed: int = 20261130,
) -> tuple[
    list[dict[str, object]],
    list[dict[str, object]],
    list[dict[str, object]],
    dict[str, object],
]:
    data = load_data(audit_runs, audit_groups)
    X = data["X"]
    truth = data["truth"]
    group_rows = data["group_rows"]
    group_tp = {
        group: float(np.mean(truth[rows]))
        for group, rows in group_rows.items()
    }
    recorded = data["recorded"]
    descriptors = candidate_descriptors()
    split_rows = []
    selected_rows = []
    prediction_rows = []
    split_gains = []

    methods = ("visual", "lowwave", "visual+lowwave", "persistence")
    for split in default_splits(reports):
        summary = _read_csv(split.summary)
        if len(summary) != 1:
            raise ValueError(f"{split.summary}: expected one summary row")
        selected_groups = summary[0]["selected"].split(";")
        holdout_groups = summary[0]["holdout"].split(";")
        if set(selected_groups) & set(holdout_groups):
            raise ValueError(f"{split.name}: train/holdout overlap")
        selected = select_longwave_features(
            X,
            truth,
            group_rows,
            selected_groups,
            descriptors["index"],
            descriptors["name"],
        )
        selected_index = np.asarray([
            int(row["index"]) for row in selected
        ], dtype=int)
        selected_rows.extend({
            "split": split.name,
            **row,
        } for row in selected)

        train_rows = _group_indices(selected_groups, group_rows)
        test_rows = _group_indices(holdout_groups, group_rows)
        matrices = {
            "visual": X,
            "lowwave": X[:, selected_index],
            "visual+lowwave": np.concatenate(
                [X, X[:, selected_index]], axis=1),
        }
        predictions = {}
        for method, matrix in matrices.items():
            predictions[method] = _predict(
                matrix[train_rows],
                truth[train_rows],
                matrix,
                test_rows,
            )
        persistence = np.full(len(truth), np.nan, dtype=np.float64)
        sources = persistence_sources(
            selected_groups, holdout_groups, recorded)
        for group, source in sources.items():
            persistence[group_rows[group]] = group_tp[source]
        predictions["persistence"] = persistence

        holdout_long = _long_groups(
            holdout_groups, group_rows, truth)
        for method in methods:
            for subset, groups in (
                ("all", holdout_groups),
                ("long", holdout_long),
            ):
                if not groups:
                    continue
                metric = _group_metric(
                    groups, group_rows, truth, predictions[method])
                split_rows.append({
                    "split": split.name,
                    "method": method,
                    "subset": subset,
                    **metric,
                })
        visual_all = float(next(
            row["mae"] for row in split_rows
            if row["split"] == split.name
            and row["method"] == "visual"
            and row["subset"] == "all"
        ))
        fusion_all = float(next(
            row["mae"] for row in split_rows
            if row["split"] == split.name
            and row["method"] == "visual+lowwave"
            and row["subset"] == "all"
        ))
        split_gains.append(visual_all - fusion_all)
        for group in holdout_groups:
            rows = group_rows[group]
            target = float(np.mean(truth[rows]))
            for method in methods:
                predicted = float(np.mean(predictions[method][rows]))
                prediction_rows.append({
                    "split": split.name,
                    "method": method,
                    "group": group,
                    "tp_truth": target,
                    "tp_pred": predicted,
                    "error": predicted - target,
                })

    metric_summary = {}
    for method in methods:
        for subset in ("all", "long"):
            values = [
                float(row["mae"]) for row in split_rows
                if row["method"] == method and row["subset"] == subset
            ]
            if not values:
                continue
            metric_summary[f"{method}_{subset}_mean_mae"] = float(
                np.mean(values))
            metric_summary[f"{method}_{subset}_mean_bias"] = float(
                np.mean([
                    float(row["bias"]) for row in split_rows
                    if row["method"] == method and row["subset"] == subset
                ]))

    summary = {
        "development_groups": int(len(group_rows)),
        "selected_features": SELECTED_FEATURES,
        "lambda": LAMBDA,
        "correlation_prune": CORRELATION_PRUNE,
        **metric_summary,
        "fusion_mean_overall_gain_s": (
            float(metric_summary["visual_all_mean_mae"])
            - float(metric_summary["visual+lowwave_all_mean_mae"])),
        "fusion_mean_long_gain_s": (
            float(metric_summary["visual_long_mean_mae"])
            - float(metric_summary["visual+lowwave_long_mean_mae"])),
        "fusion_worst_split_degradation_s": float(
            -min(split_gains)),
        "split_overall_gains_s": {
            split.name: gain
            for split, gain in zip(default_splits(reports), split_gains)
        },
        "seed": seed,
    }
    summary["verdict"] = _decision(summary)
    return split_rows, selected_rows, prediction_rows, summary


def _report(
    split_rows: list[dict[str, object]],
    selected_rows: list[dict[str, object]],
    summary: dict[str, object],
) -> str:
    lines = [
        "# T023: 低维 temporal 长波表征开发集验证",
        "",
        "日期：2026-11-30",
        "",
        "## 结论",
        "",
        f"- Verdict：`{summary['verdict']}`。",
        f"- 每个 split 只使用训练组，从 T022 的 156 个候选中选出 "
        f"{summary['selected_features']} 个去冗余特征。",
        f"- ridge λ 固定为 {float(summary['lambda']):g}；未读取 blind。",
        f"- visual+lowwave 平均 overall 改善："
        f"`{float(summary['fusion_mean_overall_gain_s']):+.4f} s`；"
        f"long 改善：`{float(summary['fusion_mean_long_gain_s']):+.4f} s`。",
        "",
        "## 四套开发划分",
        "",
        "| method | subset | mean MAE | mean Bias |",
        "|---|---|---:|---:|",
    ]
    for method in ("visual", "lowwave", "visual+lowwave", "persistence"):
        for subset in ("all", "long"):
            key = f"{method}_{subset}_mean_mae"
            if key not in summary:
                continue
            lines.append(
                f"| {method} | {subset} | "
                f"{float(summary[key]):.4f} | "
                f"{float(summary[f'{method}_{subset}_mean_bias']):+.4f} |")
    lines += [
        "",
        f"- visual+lowwave 最差 split 退化："
        f"`{float(summary['fusion_worst_split_degradation_s']):+.4f} s`。",
        "",
        "## 各 split 选择的 8 个特征",
        "",
        "| split | rank | index | name | training |r| |",
        "|---|---:|---:|---|---:|",
    ]
    for row in selected_rows:
        lines.append(
            f"| {row['split']} | {row['rank']} | {row['index']} | "
            f"{row['name']} | "
            f"{float(row['training_abs_pearson']):.4f} |")
    lines += [
        "",
        "## 证据边界",
        "",
        "- 特征筛选只使用每个 split 的训练组，不接触 holdout。",
        "- 四套划分使用的波浪组有重叠，只用于开发稳健性判断，不能当作独立验收。",
        "- 本轮不启动 blind；只有开发门槛通过后再进入独立 native 验证。",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, default=Path("reports"))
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
        "--split-output",
        type=Path,
        default=Path(
            "reports/tp_temporal_longwave_20261130_splits.csv"),
    )
    parser.add_argument(
        "--selected-output",
        type=Path,
        default=Path(
            "reports/tp_temporal_longwave_20261130_selected.csv"),
    )
    parser.add_argument(
        "--predictions-output",
        type=Path,
        default=Path(
            "reports/tp_temporal_longwave_20261130_predictions.csv"),
    )
    parser.add_argument(
        "--summary-output",
        type=Path,
        default=Path("reports/tp_temporal_longwave_20261130.json"),
    )
    parser.add_argument(
        "--report-output",
        type=Path,
        default=Path("reports/tp_temporal_longwave_20261130.md"),
    )
    parser.add_argument("--seed", type=int, default=20261130)
    args = parser.parse_args(argv)
    split_rows, selected_rows, predictions, summary = run(
        args.reports, args.audit_runs, args.audit_groups, args.seed)
    _write_csv(args.split_output, split_rows)
    _write_csv(args.selected_output, selected_rows)
    _write_csv(args.predictions_output, predictions)
    args.summary_output.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    args.report_output.write_text(
        _report(split_rows, selected_rows, summary),
        encoding="utf-8",
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"report -> {args.report_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
