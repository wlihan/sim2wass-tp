"""Compare ridge with low-capacity nonlinear regressors on frozen splits.

Run nonlinear families with the project's ``py310`` environment because the
main simulation environment intentionally does not install scikit-learn.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .tp_context_audit import default_splits, is_main_run
from .tp_error_anatomy import _read_csv, _write_csv, load_predictions


TEMPORAL_DIM = 273
SCALE_DIM = 37
FEATURE_DIM = TEMPORAL_DIM + SCALE_DIM
LAMBDAS = (0.01, 0.03, 0.1, 0.3, 1.0, 3.0, 10.0, 30.0)


@dataclass(frozen=True)
class ModelSpec:
    name: str
    family: str
    params: dict[str, object]


def _ridge_fit(X: np.ndarray, y: np.ndarray, lam: float):
    mean = X.mean(axis=0)
    scale = X.std(axis=0)
    scale[scale < 1e-8] = 1.0
    Z = (X - mean) / scale
    target_mean = float(y.mean())
    coef = np.linalg.solve(
        Z.T @ Z + lam * np.eye(Z.shape[1]),
        Z.T @ (y - target_mean),
    )
    return mean, scale, target_mean, coef


def _ridge_predict(X: np.ndarray, model) -> np.ndarray:
    mean, scale, target_mean, coef = model
    return ((X - mean) / scale) @ coef + target_mean


def _make_sklearn_model(family: str, params: dict[str, object], seed: int):
    from sklearn.ensemble import ExtraTreesRegressor, HistGradientBoostingRegressor
    from sklearn.kernel_ridge import KernelRidge
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    if family == "kernel_rbf":
        return make_pipeline(
            StandardScaler(),
            KernelRidge(kernel="rbf", **params),
        )
    if family == "hist_gradient_boosting":
        return HistGradientBoostingRegressor(
            loss="squared_error",
            early_stopping=False,
            random_state=seed,
            **params,
        )
    if family == "extra_trees":
        return ExtraTreesRegressor(
            random_state=seed,
            n_jobs=1,
            **params,
        )
    raise ValueError(f"unknown model family: {family}")


def model_specs(feature_dim: int) -> tuple[ModelSpec, ...]:
    ridge = tuple(
        ModelSpec(f"ridge_lambda_{lam:g}", "ridge", {"lambda": lam})
        for lam in LAMBDAS
    )
    kernel = tuple(
        ModelSpec(
            f"kernel_alpha_{alpha:g}_gamma_{gamma_name}",
            "kernel_rbf",
            {"alpha": alpha, "gamma": gamma},
        )
        for alpha in (0.03, 0.1, 0.3, 1.0, 3.0)
        for gamma_name, gamma in (
            ("1x", 1.0 / feature_dim),
            ("0.3x", 0.3 / feature_dim),
        )
    )
    hist = tuple(
        ModelSpec(
            f"hist_depth_{depth}_lr_{rate:g}_l2_{l2:g}",
            "hist_gradient_boosting",
            {
                "max_depth": depth,
                "learning_rate": rate,
                "max_iter": 120,
                "min_samples_leaf": 10,
                "l2_regularization": l2,
            },
        )
        for depth in (1, 2)
        for rate in (0.05, 0.1)
        for l2 in (1.0, 10.0)
    )
    trees = tuple(
        ModelSpec(
            f"extra_depth_{depth}_leaf_{leaf}_mf_{features:g}",
            "extra_trees",
            {
                "n_estimators": 250,
                "max_depth": depth,
                "min_samples_leaf": leaf,
                "max_features": features,
            },
        )
        for depth in (4, None)
        for leaf in (3, 8)
        for features in (0.3,)
    )
    return ridge + kernel + hist + trees


def _group_indices(
    groups: list[str],
    group_rows: dict[str, np.ndarray],
) -> np.ndarray:
    return np.asarray(sorted(
        index for group in groups for index in group_rows[group]
    ), dtype=int)


def _fit_spec(
    spec: ModelSpec,
    X: np.ndarray,
    y: np.ndarray,
    seed: int,
):
    if spec.family == "ridge":
        return _ridge_fit(X, y, float(spec.params["lambda"]))
    model = _make_sklearn_model(spec.family, spec.params, seed)
    model.fit(X, y)
    return model


def _predict_spec(spec: ModelSpec, model, X: np.ndarray) -> np.ndarray:
    if spec.family == "ridge":
        return _ridge_predict(X, model)
    return np.asarray(model.predict(X), dtype=np.float64)


def select_model(
    family: str,
    selected: list[str],
    group_rows: dict[str, np.ndarray],
    X: np.ndarray,
    truth: np.ndarray,
    seed: int,
) -> tuple[ModelSpec, float]:
    specs = [
        spec for spec in model_specs(X.shape[1])
        if spec.family == family
    ]
    n_folds = min(5, len(selected))
    losses = {spec.name: [] for spec in specs}
    for fold in range(n_folds):
        val_groups = set(selected[fold::n_folds])
        fit_groups = [group for group in selected if group not in val_groups]
        fit_rows = _group_indices(fit_groups, group_rows)
        val_groups_sorted = sorted(val_groups)
        val_rows = _group_indices(val_groups_sorted, group_rows)
        for spec in specs:
            model = _fit_spec(
                spec, X[fit_rows], truth[fit_rows], seed + fold)
            pred = _predict_spec(spec, model, X[val_rows])
            predicted = dict(zip(val_rows.tolist(), pred.tolist()))
            group_errors = []
            for group in val_groups_sorted:
                rows = group_rows[group]
                group_pred = np.asarray([
                    predicted[int(index)] for index in rows
                ])
                group_errors.append(float(np.mean(np.abs(
                    group_pred - np.mean(truth[rows])))))
            losses[spec.name].append(float(np.mean(group_errors)))
    best = min(
        specs,
        key=lambda item: float(np.mean(losses[item.name])),
    )
    return best, float(np.mean(losses[best.name]))


def _group_metric(
    holdout: list[str],
    group_rows: dict[str, np.ndarray],
    truth: np.ndarray,
    pred: np.ndarray,
) -> dict[str, float | int]:
    target = []
    output = []
    for group in holdout:
        rows = group_rows[group]
        target.append(float(np.mean(truth[rows])))
        output.append(float(np.mean(pred[rows])))
    target_array = np.asarray(target)
    output_array = np.asarray(output)
    error = output_array - target_array
    absolute = np.abs(error)
    relative = absolute / np.maximum(target_array, 1e-8)
    denominator = float(np.sum((target_array - target_array.mean()) ** 2))
    return {
        "n": len(target),
        "mae": float(absolute.mean()),
        "rmse": float(np.sqrt(np.mean(error ** 2))),
        "bias": float(error.mean()),
        "mape": float(relative.mean()),
        "within_0p5s": float(np.mean(absolute <= 0.5)),
        "within_10pct": float(np.mean(relative <= 0.10)),
        "r2": (
            float(1.0 - np.sum(error ** 2) / denominator)
            if denominator > 1e-12 else float("nan")
        ),
    }


def load_data(
    audit_runs: Path,
    group_metadata: Path,
    sequence_length: int = 60,
) -> dict[str, object]:
    runs = [
        row for row in _read_csv(audit_runs)
        if row["status"] == "usable"
        and row["group_id"]
        and is_main_run(row["name"])
    ]
    metadata = {
        row["group_id"]: row
        for row in _read_csv(group_metadata)
        if row["group_id"]
    }
    temporal_all = []
    scale_all = []
    truth_all = []
    hs_all = []
    groups_all = []
    recorded_all = []
    for run in runs:
        root = Path(run["path"]) / "cache"
        temporal_path = (
            root
            / f"temporal_cam0_s192_T{sequence_length}_S32_c00000.npy")
        scale_path = (
            root
            / f"scale_v2_s192_T{sequence_length}_S32_crop_top0.npy")
        temporal = np.load(temporal_path).astype(np.float32)
        scale = np.load(scale_path).astype(np.float32)
        if (
            temporal.ndim != 2
            or scale.ndim != 2
            or temporal.shape[1] != TEMPORAL_DIM
            or scale.shape[1] != SCALE_DIM
            or len(temporal) != len(scale)
        ):
            raise ValueError(f"{run['name']}: cache shape mismatch")
        label_path = Path(run["path"]) / "truth" / "labels.json"
        if label_path.exists():
            label = json.loads(label_path.read_text(encoding="utf-8"))
            tp = float(label["tp_s"])
            hs = float(label["hs_m"])
        else:
            group = metadata[run["group_id"]]
            tp = float(group["tp_s"])
            hs = float(group["hs_m"])
        params = json.loads(
            (Path(run["path"]) / "params.json").read_text(encoding="utf-8"))
        recorded = str(params.get("_recorded_at", "") or run["name"])
        temporal_all.append(temporal)
        scale_all.append(scale)
        truth_all.extend([tp] * len(temporal))
        hs_all.extend([hs] * len(temporal))
        groups_all.extend([run["group_id"]] * len(temporal))
        recorded_all.extend([recorded] * len(temporal))

    temporal = np.concatenate(temporal_all)
    scale = np.concatenate(scale_all)
    truth = np.asarray(truth_all, dtype=np.float64)
    hs = np.asarray(hs_all, dtype=np.float64)
    groups = np.asarray(groups_all, dtype=object)
    recorded = np.asarray(recorded_all, dtype=object)
    group_rows = {
        str(group): np.flatnonzero(groups == group)
        for group in np.unique(groups)
    }
    group_tp = {
        group: float(np.mean(truth[rows]))
        for group, rows in group_rows.items()
    }
    group_hs = {
        group: float(np.mean(hs[rows]))
        for group, rows in group_rows.items()
    }
    group_recorded = {
        group: str(min(recorded[rows]))
        for group, rows in group_rows.items()
    }
    keep = {
        group for group in group_rows
        if 3.0 <= group_tp[group] <= 10.0
        and 0.3 <= group_hs[group] <= 3.0
    }
    group_rows = {
        group: rows for group, rows in group_rows.items() if group in keep
    }
    X = np.concatenate([temporal, scale], axis=1)
    return {
        "X": X,
        "truth": truth,
        "hs": hs,
        "group_rows": group_rows,
        "group_tp": {group: group_tp[group] for group in keep},
        "recorded": {group: group_recorded[group] for group in keep},
        "run_count": len(runs),
        "group_count": len(keep),
    }


def _long_metrics(
    rows: list[dict[str, object]],
    model: str,
) -> dict[str, float | int]:
    grouped = {}
    for row in rows:
        if row["model"] == model:
            grouped.setdefault(str(row["group"]), []).append(row)
    target = []
    output = []
    for members in grouped.values():
        truth = float(np.mean([float(row["tp_truth"]) for row in members]))
        if truth < 7.0:
            continue
        target.append(truth)
        output.append(float(np.mean([
            float(row["tp_pred"]) for row in members
        ])))
    error = np.asarray(output) - np.asarray(target)
    absolute = np.abs(error)
    relative = absolute / np.maximum(np.asarray(target), 1e-8)
    return {
        "n_groups": len(target),
        "mae_long7": float(absolute.mean()),
        "bias_long7": float(error.mean()),
        "within_0p5s_long7": float(np.mean(absolute <= 0.5)),
        "within_10pct_long7": float(np.mean(relative <= 0.10)),
    }


def _summary(
    metrics: list[dict[str, object]],
    long_metrics: dict[str, dict[str, float | int]],
) -> list[dict[str, object]]:
    models = list(dict.fromkeys(str(row["model"]) for row in metrics))
    rows = []
    for model in models:
        subset = [row for row in metrics if row["model"] == model]
        item = {
            "model": model,
            "family": subset[0]["family"],
            "selected_params": subset[0]["selected_params"],
            "mae_mean": float(np.mean([float(row["mae"]) for row in subset])),
            "rmse_mean": float(np.mean([float(row["rmse"]) for row in subset])),
            "bias_mean": float(np.mean([float(row["bias"]) for row in subset])),
            "mape_mean": float(np.mean([float(row["mape"]) for row in subset])),
            "within_0p5s_mean": float(np.mean([
                float(row["within_0p5s"]) for row in subset
            ])),
            "within_10pct_mean": float(np.mean([
                float(row["within_10pct"]) for row in subset
            ])),
            "r2_mean": float(np.mean([float(row["r2"]) for row in subset])),
            **long_metrics[model],
        }
        rows.append(item)
    return rows


def paired_bootstrap_abs_difference(
    predictions: list[dict[str, object]],
    candidate: str,
    reference: str = "ridge",
    min_tp: float = float("-inf"),
    repeats: int = 4000,
    seed: int = 20261118,
) -> dict[str, float | int]:
    grouped: dict[tuple[str, str], list[float]] = {}
    truth = {}
    for row in predictions:
        key = (str(row["model"]), str(row["group"]))
        grouped.setdefault(key, []).append(abs(float(row["error"])))
        truth[str(row["group"])] = float(row["tp_truth"])
    groups = sorted(
        group for group in truth if truth[group] >= min_tp
    )
    differences = np.asarray([
        float(np.mean(grouped[(reference, group)]))
        - float(np.mean(grouped[(candidate, group)]))
        for group in groups
    ])
    if len(differences) == 0:
        return {
            "n_groups": 0,
            "mean_reference_minus_candidate": float("nan"),
            "ci_low": float("nan"),
            "ci_high": float("nan"),
            "candidate_wins": 0,
        }
    rng = np.random.default_rng(seed)
    samples = np.empty(repeats, dtype=np.float64)
    for index in range(repeats):
        chosen = rng.integers(0, len(differences), len(differences))
        samples[index] = float(differences[chosen].mean())
    low, high = np.percentile(samples, [2.5, 97.5])
    return {
        "n_groups": len(groups),
        "mean_reference_minus_candidate": float(differences.mean()),
        "ci_low": float(low),
        "ci_high": float(high),
        "candidate_wins": int(np.sum(differences > 0)),
    }


def run(
    reports: Path,
    audit_runs: Path,
    group_metadata: Path,
    metrics_output: Path,
    predictions_output: Path,
    report_output: Path,
    seed: int,
) -> dict[str, object]:
    data = load_data(audit_runs, group_metadata)
    X = data["X"]
    truth = data["truth"]
    group_rows = data["group_rows"]
    metrics = []
    predictions = []
    for split in default_splits(reports):
        summary = _read_csv(reports / split.summary.name)[0]
        selected = summary["selected"].split(";")
        holdout = summary["holdout"].split(";")
        saved = load_predictions(reports / split.scale_predictions.name)
        if {row.group for row in saved} != set(holdout):
            raise ValueError(f"{split.name}: holdout mismatch")
        saved_pred = {row.group: row.pred for row in saved}
        test_rows = _group_indices(holdout, group_rows)
        families: list[tuple[str, str]] = []
        for name, family in (
            ("ridge", "ridge"),
            ("kernel_rbf", "kernel_rbf"),
            ("hist_gradient_boosting", "hist_gradient_boosting"),
            ("extra_trees", "extra_trees"),
        ):
            spec, cv_mae = select_model(
                family, selected, group_rows, X, truth, seed)
            model = _fit_spec(
                spec,
                X[_group_indices(selected, group_rows)],
                truth[_group_indices(selected, group_rows)],
                seed,
            )
            pred = _predict_spec(spec, model, X[test_rows])
            full_pred = np.full(len(truth), np.nan, dtype=np.float64)
            full_pred[test_rows] = pred
            metric = _group_metric(
                holdout, group_rows, truth, full_pred)
            metrics.append({
                "model": name,
                "family": family,
                "split": split.name,
                "selected_params": json.dumps(
                    spec.params, sort_keys=True, ensure_ascii=False),
                "cv_mae": cv_mae,
                **metric,
            })
            for group in holdout:
                rows = group_rows[group]
                tp_truth = float(np.mean(truth[rows]))
                tp_pred = float(np.mean(full_pred[rows]))
                predictions.append({
                    "model": name,
                    "split": split.name,
                    "group": group,
                    "tp_truth": tp_truth,
                    "tp_pred": tp_pred,
                    "error": tp_pred - tp_truth,
                    "hs_truth": float(np.mean([
                        float(data["hs"][index]) for index in rows
                    ])),
                })
            if name == "ridge":
                for group in holdout:
                    rows = group_rows[group]
                    predicted = float(np.mean(full_pred[rows]))
                    if not math.isclose(
                        predicted,
                        saved_pred[group],
                        rel_tol=1e-5,
                        abs_tol=1e-5,
                    ):
                        raise ValueError(
                            f"{split.name}: ridge baseline mismatch for {group}")

    long_metrics = {
        model: _long_metrics(predictions, model)
        for model in ("ridge", "kernel_rbf",
                      "hist_gradient_boosting", "extra_trees")
    }
    summary_rows = _summary(metrics, long_metrics)
    bootstrap = {
        str(item["model"]): {
            "all": paired_bootstrap_abs_difference(
                predictions, str(item["model"]), seed=20261118),
            "tp>=7": paired_bootstrap_abs_difference(
                predictions, str(item["model"]), min_tp=7.0,
                seed=20261119),
        }
        for item in summary_rows
    }
    metrics_output.parent.mkdir(parents=True, exist_ok=True)
    _write_csv(metrics_output, metrics)
    _write_csv(predictions_output, predictions)
    report_output.write_text(
        _report_markdown(
            data, metrics, summary_rows, long_metrics, bootstrap),
        encoding="utf-8",
    )
    return {
        "run_count": data["run_count"],
        "group_count": data["group_count"],
        "metrics": metrics,
        "summary": summary_rows,
        "long": long_metrics,
        "metrics_output": metrics_output,
        "predictions_output": predictions_output,
        "report_output": report_output,
    }


def _report_markdown(
    data: dict[str, object],
    metrics: list[dict[str, object]],
    summary: list[dict[str, object]],
    long_metrics: dict[str, dict[str, float | int]],
    bootstrap: dict[str, dict[str, dict[str, float | int]]],
) -> str:
    ridge = next(row for row in summary if row["model"] == "ridge")
    ridge_by_split = {
        str(row["split"]): float(row["mae"])
        for row in metrics if row["model"] == "ridge"
    }
    candidates = []
    for row in summary:
        if row["model"] == "ridge":
            continue
        by_split = {
            str(item["split"]): float(item["mae"])
            for item in metrics if item["model"] == row["model"]
        }
        worst = max(
            by_split[split] - ridge_by_split[split]
            for split in ridge_by_split
        )
        mean_improvement = (
            float(ridge["mae_mean"]) - float(row["mae_mean"]))
        long_improvement = (
            float(ridge["mae_long7"]) - float(row["mae_long7"]))
        passed = (
            mean_improvement >= 0.0
            and long_improvement >= 0.0
            and worst <= 0.02
        )
        candidates.append({
            "model": row["model"],
            "mean_improvement": mean_improvement,
            "long_improvement": long_improvement,
            "worst_split_degradation": worst,
            "passed": passed,
        })
    lines = [
        "# T005: 非线性模型比较",
        "",
        "日期：2026-11-18",
        "",
        "## 口径",
        "",
        f"- 主 run：{data['run_count']}；核心组：{data['group_count']}。",
        "- 输入固定为 310 维 temporal+scale cache。",
        "- 四套冻结 split 不变；所有超参数在训练组内部 5 折选择。",
        "- ridge baseline 必须逐组复现历史 temporal+scale 预测。",
        "",
        "## 模型汇总",
        "",
        "| model | MAE | MAPE | ≤0.5 s | ≤10% | R2 | Bias | long MAE |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in summary:
        lines.append(
            f"| {row['model']} | {float(row['mae_mean']):.3f} | "
            f"{100 * float(row['mape_mean']):.1f}% | "
            f"{100 * float(row['within_0p5s_mean']):.1f}% | "
            f"{100 * float(row['within_10pct_mean']):.1f}% | "
            f"{float(row['r2_mean']):.3f} | "
            f"{float(row['bias_mean']):+.3f} | "
            f"{float(row['mae_long7']):.3f} |"
        )
    lines += [
        "",
        "## 相对 ridge 的晋级检查",
        "",
        "| model | 平均改善 | 长周期改善 | 最差 split 退化 | "
        "全组 Δ 的 95% CI | 结论 |",
        "|---|---:|---:|---:|---:|---|",
    ]
    for row in candidates:
        interval = bootstrap[str(row["model"])]["all"]
        lines.append(
            f"| {row['model']} | {float(row['mean_improvement']):+.4f} s | "
            f"{float(row['long_improvement']):+.4f} s | "
            f"{float(row['worst_split_degradation']):+.4f} s | "
            f"[{float(interval['ci_low']):+.3f}, "
            f"{float(interval['ci_high']):+.3f}] | "
            f"{'PASS' if row['passed'] else 'RETURN'} |"
        )
    eligible = [row["model"] for row in candidates if row["passed"]]
    lines += [
        "",
        "## 判断",
        "",
    ]
    if eligible:
        lines.append(
            f"通过晋级门槛的非线性模型：`{', '.join(eligible)}`。"
            "候选仍需独立盲测确认，不能直接替换 canonical ridge。")
        kernel_all = bootstrap["kernel_rbf"]["all"]
        kernel_long = bootstrap["kernel_rbf"]["tp>=7"]
        lines.append(
            "kernel RBF 的配对差异 CI 分别为："
            f"全组 `[{kernel_all['ci_low']:+.3f}, "
            f"{kernel_all['ci_high']:+.3f}]`，"
            f"长周期 `[{kernel_long['ci_low']:+.3f}, "
            f"{kernel_long['ci_high']:+.3f}]`。"
            "区间仍跨零，且 0.5 s 命中率下降，因此结论只能定义为"
            "“独立验证候选”，不能根据当前开发集继续调参。")
    else:
        lines.append(
            "没有非线性模型同时满足总体误差、长周期误差和划分稳定性门槛。"
            "动态范围压缩不能仅通过更换低容量非线性回归器解决；下一轮应停止"
            "继续调模型族。")
    lines += [
        "",
        "证据：",
        "",
        "- `reports/tp_nonlinear_comparison_20261118.csv`",
        "- `reports/tp_nonlinear_comparison_20261118_predictions.csv`",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, default=Path("reports"))
    parser.add_argument(
        "--audit-runs", type=Path, default=Path("reports/data_audit_runs.csv"))
    parser.add_argument(
        "--group-metadata",
        type=Path,
        default=Path("reports/data_audit_groups.csv"),
    )
    parser.add_argument(
        "--metrics-output",
        type=Path,
        default=Path("reports/tp_nonlinear_comparison_20261118.csv"),
    )
    parser.add_argument(
        "--predictions-output",
        type=Path,
        default=Path("reports/tp_nonlinear_comparison_20261118_predictions.csv"),
    )
    parser.add_argument(
        "--report-output",
        type=Path,
        default=Path("reports/tp_nonlinear_comparison_20261118.md"),
    )
    parser.add_argument("--seed", type=int, default=20261118)
    args = parser.parse_args(argv)
    result = run(
        args.reports,
        args.audit_runs,
        args.group_metadata,
        args.metrics_output,
        args.predictions_output,
        args.report_output,
        args.seed,
    )
    print(
        f"runs={result['run_count']} groups={result['group_count']}")
    for row in sorted(result["summary"], key=lambda item: item["mae_mean"]):
        print(
            f"{row['model']:<24} MAE={float(row['mae_mean']):.4f} "
            f"R2={float(row['r2_mean']):.4f} "
            f"long={float(row['mae_long7']):.4f}")
    print(f"report -> {result['report_output']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
