"""Compare window-equal and group-balanced ridge training weights."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from .group_learning_curve import _ridge_fit as _weighted_ridge_fit
from .group_learning_curve import _ridge_predict as _weighted_ridge_predict
from .tp_context_audit import default_splits
from .tp_error_anatomy import _read_csv, _write_csv
from .tp_external_validation import load_validation_data
from .tp_nonlinear_comparison import (
    _group_indices,
    _group_metric,
    _ridge_fit,
    _ridge_predict,
    load_data,
    paired_bootstrap_abs_difference,
)


LAMBDA = 30.0
EXPECTED_SPLIT_MEAN_MAE = 0.6391932836271021


def group_window_weights(
    group_rows: dict[str, np.ndarray],
    training_groups: list[str],
    n_rows: int,
) -> np.ndarray:
    weights = np.zeros(n_rows, dtype=np.float64)
    for group in training_groups:
        rows = np.asarray(group_rows[group], dtype=int)
        if rows.size == 0:
            raise ValueError(f"{group}: empty group")
        weights[rows] = 1.0 / float(rows.size)
    return weights


def _full_predictions(
    X: np.ndarray,
    test_rows: np.ndarray,
    model,
    weighted: bool,
) -> np.ndarray:
    predict = _weighted_ridge_predict if weighted else _ridge_predict
    output = np.full(X.shape[0], np.nan, dtype=np.float64)
    output[test_rows] = predict(X[test_rows], model)
    return output


def _prediction_rows(
    method: str,
    groups: list[str],
    group_rows: dict[str, np.ndarray],
    truth: np.ndarray,
    full_prediction: np.ndarray,
) -> list[dict[str, object]]:
    rows = []
    for group in groups:
        indices = group_rows[group]
        target = float(np.mean(truth[indices]))
        prediction = float(np.mean(full_prediction[indices]))
        rows.append({
            "model": method,
            "group": group,
            "tp_truth": target,
            "tp_pred": prediction,
            "error": prediction - target,
        })
    return rows


def _metrics(
    groups: list[str],
    group_rows: dict[str, np.ndarray],
    truth: np.ndarray,
    prediction: np.ndarray,
) -> dict[str, float | int]:
    return _group_metric(groups, group_rows, truth, prediction)


def _decision(
    split_rows: list[dict[str, object]],
    external_rows: list[dict[str, object]],
) -> tuple[str, dict[str, float]]:
    split_mae = {
        (row["split"], row["method"]): float(row["mae"])
        for row in split_rows
    }
    splits = sorted({str(row["split"]) for row in split_rows})
    mean_changes = [
        split_mae[(split, "window_equal")]
        - split_mae[(split, "group_balanced")]
        for split in splits
    ]
    mean_candidate = float(np.mean([
        split_mae[(split, "group_balanced")] for split in splits]))
    mean_baseline = float(np.mean([
        split_mae[(split, "window_equal")] for split in splits]))
    worst_degradation = float(max(-change for change in mean_changes))

    external = {
        (row["subset"], row["method"]): row for row in external_rows
    }
    all_base = external[("all", "window_equal")]
    all_candidate = external[("all", "group_balanced")]
    long_base = external[("tp>=7.5", "window_equal")]
    long_candidate = external[("tp>=7.5", "group_balanced")]
    external_overall_gain = (
        float(all_base["mae"]) - float(all_candidate["mae"]))
    external_long_gain = (
        float(long_base["mae"]) - float(long_candidate["mae"]))
    hit_drop = (
        float(all_base["within_0p5s"])
        - float(all_candidate["within_0p5s"]))

    development_passed = (
        mean_candidate <= mean_baseline + 1e-12
        and worst_degradation <= 0.02
    )
    external_passed = (
        external_overall_gain > 0.0
        and external_long_gain > 0.0
        and hit_drop <= 0.05
    )
    if development_passed and external_passed:
        verdict = "GROUP_WEIGHT_CANDIDATE"
    elif external_passed:
        verdict = "EXTERNAL_ONLY"
    else:
        verdict = "REJECT"
    return verdict, {
        "mean_development_baseline_mae": mean_baseline,
        "mean_development_candidate_mae": mean_candidate,
        "development_gain_s": mean_baseline - mean_candidate,
        "worst_split_degradation_s": worst_degradation,
        "external_overall_gain_s": external_overall_gain,
        "external_long_gain_s": external_long_gain,
        "external_hit_drop": hit_drop,
    }


def run(
    reports: Path,
    development_audit_runs: Path,
    development_groups: Path,
    validation_audit_runs: Path,
    validation_groups: Path,
    seed: int = 20261118,
) -> tuple[
    list[dict[str, object]],
    list[dict[str, object]],
    dict[str, object],
]:
    development = load_data(development_audit_runs, development_groups)
    split_rows = []
    all_prediction_rows = []
    for spec in default_splits(reports):
        summary = _read_csv(spec.summary)
        if len(summary) != 1:
            raise ValueError(f"{spec.summary}: expected one summary row")
        selected = summary[0]["selected"].split(";")
        holdout = summary[0]["holdout"].split(";")
        if set(selected) & set(holdout):
            raise ValueError(f"{spec.name}: selected/holdout overlap")
        train_rows = _group_indices(selected, development["group_rows"])
        test_rows = _group_indices(holdout, development["group_rows"])
        weights = group_window_weights(
            development["group_rows"], selected, len(development["truth"]))
        baseline_model = _ridge_fit(
            development["X"][train_rows],
            development["truth"][train_rows],
            LAMBDA,
        )
        baseline_prediction = _full_predictions(
            development["X"], test_rows, baseline_model, weighted=False)
        candidate_model = _weighted_ridge_fit(
            development["X"][train_rows],
            development["truth"][train_rows],
            LAMBDA,
            weights[train_rows],
        )
        candidate_prediction = _full_predictions(
            development["X"], test_rows, candidate_model, weighted=True)
        for method, prediction in (
            ("window_equal", baseline_prediction),
            ("group_balanced", candidate_prediction),
        ):
            metric = _metrics(
                holdout, development["group_rows"],
                development["truth"], prediction)
            split_rows.append({
                "split": spec.name,
                "method": method,
                **metric,
            })
            all_prediction_rows.extend(_prediction_rows(
                method, holdout, development["group_rows"],
                development["truth"], prediction))

    split_means = {}
    for split in sorted({str(row["split"]) for row in split_rows}):
        members = [row for row in split_rows if row["split"] == split]
        split_means[split] = float(np.mean([
            float(row["mae"]) for row in members
            if row["method"] == "window_equal"
        ]))
    baseline_four_split_mean = float(np.mean(list(split_means.values())))
    if abs(baseline_four_split_mean - EXPECTED_SPLIT_MEAN_MAE) > 1e-5:
        raise ValueError(
            "window-equal baseline does not reproduce 0.639 s: "
            f"{baseline_four_split_mean}")

    validation = load_validation_data(
        validation_audit_runs, validation_groups)
    dev_groups = sorted(development["group_rows"])
    dev_rows = _group_indices(dev_groups, development["group_rows"])
    dev_weights = group_window_weights(
        development["group_rows"], dev_groups, len(development["truth"]))
    validation_rows = _group_indices(
        sorted(validation["group_rows"]), validation["group_rows"])
    baseline_model = _ridge_fit(
        development["X"][dev_rows],
        development["truth"][dev_rows],
        LAMBDA,
    )
    candidate_model = _weighted_ridge_fit(
        development["X"][dev_rows],
        development["truth"][dev_rows],
        LAMBDA,
        dev_weights[dev_rows],
    )
    external_rows = []
    external_predictions = []
    for method, model, weighted in (
        ("window_equal", baseline_model, False),
        ("group_balanced", candidate_model, True),
    ):
        prediction = _full_predictions(
            validation["X"], validation_rows, model, weighted=weighted)
        for subset, min_tp in (("all", 0.0), ("tp>=7.5", 7.5)):
            groups = [
                group for group in sorted(validation["group_rows"])
                if float(validation["group_tp"][group]) >= min_tp
            ]
            metric = _metrics(
                groups, validation["group_rows"],
                validation["truth"], prediction)
            external_rows.append({
                "subset": subset,
                "method": method,
                **metric,
            })
        external_predictions.extend(_prediction_rows(
            method, sorted(validation["group_rows"]),
            validation["group_rows"], validation["truth"], prediction))

    bootstrap = paired_bootstrap_abs_difference(
        external_predictions,
        candidate="group_balanced",
        reference="window_equal",
        repeats=4000,
        seed=seed,
    )
    verdict, contrasts = _decision(split_rows, external_rows)
    summary = {
        "verdict": verdict,
        "lambda": LAMBDA,
        "expected_split_mean_mae": EXPECTED_SPLIT_MEAN_MAE,
        "baseline_split_mean_mae": baseline_four_split_mean,
        "bootstrap": bootstrap,
        **contrasts,
        "split_mae": split_means,
    }
    return split_rows, external_rows, summary


def _report(
    split_rows: list[dict[str, object]],
    external_rows: list[dict[str, object]],
    summary: dict[str, object],
) -> str:
    lines = [
        "# T009: 组间等总权重 ridge",
        "",
        "日期：2026-11-18",
        "",
        "## 结论",
        "",
        f"- Verdict：`{summary['verdict']}`。",
        "- 四套开发平均 MAE："
        f"`{float(summary['mean_development_baseline_mae']):.4f}` → "
        f"`{float(summary['mean_development_candidate_mae']):.4f} s`。",
        "- 最差单套退化："
        f"`{float(summary['worst_split_degradation_s']):+.4f} s`。",
        "- tpval20 overall MAE 改善："
        f"`{float(summary['external_overall_gain_s']):+.4f} s`；"
        "`Tp>=7.5 s` 改善："
        f"`{float(summary['external_long_gain_s']):+.4f} s`。",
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
        "## tpval20 外部诊断",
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
        "## 配对不确定性",
        "",
        f"- tpval20 group bootstrap：window-equal MAE − group-balanced MAE = "
        f"`{float(bootstrap['mean_reference_minus_candidate']):+.4f} s`，"
        f"95% CI `[{float(bootstrap['ci_low']):+.4f}, "
        f"{float(bootstrap['ci_high']):+.4f}]`。",
        f"- Candidate 在 `{int(bootstrap['candidate_wins'])} / "
        f"{int(bootstrap['n_groups'])}` 组上优于 baseline。",
        "",
        "## 预注册门槛",
        "",
        "- 四套平均不退化，且最差单套退化不超过 0.02 s；",
        "- tpval20 overall 与 `Tp>=7.5 s` MAE 同时改善；",
        "- 外部 ≤0.5 s 命中率下降不超过 5 个百分点。",
        "",
        "tpval20 已在前序任务中使用，本结果只能作为候选诊断，不能单独晋级。",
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
        "--split-output",
        type=Path,
        default=Path("reports/tp_group_weight_splits_20261118.csv"),
    )
    parser.add_argument(
        "--external-output",
        type=Path,
        default=Path("reports/tp_group_weight_external_20261118.csv"),
    )
    parser.add_argument(
        "--summary-output",
        type=Path,
        default=Path("reports/tp_group_weight_comparison_20261118.json"),
    )
    parser.add_argument(
        "--report-output",
        type=Path,
        default=Path("reports/tp_group_weight_comparison_20261118.md"),
    )
    parser.add_argument("--seed", type=int, default=20261118)
    args = parser.parse_args(argv)

    split_rows, external_rows, summary = run(
        args.reports,
        args.development_audit_runs,
        args.development_groups,
        args.validation_audit_runs,
        args.validation_groups,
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
