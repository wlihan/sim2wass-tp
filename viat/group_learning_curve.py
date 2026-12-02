"""Measure whether Tp performance improves with independent sea-state groups.

The curve fixes an external, stratified group holdout and repeatedly samples
smaller training-group sets. Windows from one wave group never cross fit,
validation, or test. This distinguishes a sample-size limit from a persistent
coverage/label/representation problem.
"""

from __future__ import annotations

import argparse
import csv
import glob
import json
from pathlib import Path

import numpy as np

from . import metrics as M
from .config import ViAtConfig
from .dataset import load_runs
from .dispersion_features import load_or_build_dispersion
from .local_dispersion_features import load_or_build_local_dispersion
from .phase_velocity_features import load_or_build_phase_velocity
from .scale_features import load_or_build_scale
from .temporal_features import load_or_build
from .temporal_features_v2 import load_or_build_interp, load_or_build_v2


def _ridge_fit(
    X: np.ndarray,
    y: np.ndarray,
    lam: float,
    weights: np.ndarray | None = None,
):
    if weights is None:
        weights = np.ones(len(y), dtype=np.float64)
    weights = np.asarray(weights, dtype=np.float64)
    weights = weights / max(float(weights.mean()), 1e-12)
    mean = np.average(X, axis=0, weights=weights)
    scale = np.sqrt(np.average((X - mean) ** 2, axis=0, weights=weights))
    scale[scale < 1e-8] = 1.0
    Z = (X - mean) / scale
    target_mean = float(np.average(y, weights=weights))
    coef = np.linalg.solve(
        Z.T @ (Z * weights[:, None]) + lam * np.eye(Z.shape[1]),
        Z.T @ (weights * (y - target_mean)),
    )
    return mean, scale, target_mean, coef


def _ridge_predict(X, model):
    mean, scale, target_mean, coef = model
    return ((X - mean) / scale) @ coef + target_mean


def _ridge_fit_multi(
    X: np.ndarray,
    y: np.ndarray,
    lam: float,
    weights: np.ndarray | None = None,
):
    if weights is None:
        weights = np.ones(len(y), dtype=np.float64)
    weights = np.asarray(weights, dtype=np.float64)
    weights = weights / max(float(weights.mean()), 1e-12)
    mean = np.average(X, axis=0, weights=weights)
    scale = np.sqrt(np.average((X - mean) ** 2, axis=0, weights=weights))
    scale[scale < 1e-8] = 1.0
    Z = (X - mean) / scale
    target_mean = np.average(y, axis=0, weights=weights)
    coef = np.linalg.solve(
        Z.T @ (Z * weights[:, None]) + lam * np.eye(Z.shape[1]),
        Z.T @ (weights[:, None] * (y - target_mean)),
    )
    return mean, scale, target_mean, coef


def _ridge_predict_multi(X, model):
    mean, scale, target_mean, coef = model
    return ((X - mean) / scale) @ coef + target_mean


def _band_labels(values: np.ndarray) -> np.ndarray:
    return np.searchsorted(np.asarray([5.0, 8.0]), values, side="right")


def _fit_band_mixture(
    selected: list[str],
    group_rows: dict[str, np.ndarray],
    truth: np.ndarray,
    X: np.ndarray,
    lam: float,
):
    train_rows = _group_windows(group_rows, selected)
    x_train = X[train_rows]
    y_train = truth[train_rows]
    bands = _band_labels(y_train)
    onehot = np.eye(3, dtype=np.float64)[bands]
    classifier = _ridge_fit_multi(x_train, onehot, lam)
    global_expert = _ridge_fit(x_train, y_train, lam)
    experts = []
    for band in range(3):
        rows = train_rows[bands == band]
        row_set = set(rows.tolist())
        group_count = sum(
            bool(row_set.intersection(np.asarray(indices).tolist()))
            for indices in group_rows.values()
        )
        experts.append(
            _ridge_fit(X[rows], truth[rows], lam)
            if rows.size >= 4 and group_count >= 2 else global_expert
        )
    return {"kind": "band_mixture", "classifier": classifier, "experts": experts}


def _predict_model(X: np.ndarray, model):
    if isinstance(model, dict) and model.get("kind") == "band_mixture":
        logits = _ridge_predict_multi(X, model["classifier"])
        logits -= logits.max(axis=1, keepdims=True)
        probability = np.exp(logits / 2.0)
        probability /= probability.sum(axis=1, keepdims=True)
        expert_pred = np.column_stack([
            _ridge_predict(X, expert) for expert in model["experts"]
        ])
        return np.sum(probability * expert_pred, axis=1)
    return _ridge_predict(X, model)


def _fit_model(
    selected: list[str],
    group_rows: dict[str, np.ndarray],
    truth: np.ndarray,
    X: np.ndarray,
    lam: float,
    model_kind: str,
    sample_weight: np.ndarray | None = None,
):
    if model_kind == "band-mixture":
        return _fit_band_mixture(selected, group_rows, truth, X, lam)
    train_rows = _group_windows(group_rows, selected)
    return _ridge_fit(
        X[train_rows],
        truth[train_rows],
        lam,
        sample_weight[train_rows] if sample_weight is not None else None,
    )


def _group_windows(groups: dict[str, list[int]], selected: list[str]) -> np.ndarray:
    return np.asarray(sorted(i for group in selected for i in groups[group]), dtype=int)


def _group_metric(
    test_groups: list[str],
    group_rows: dict[str, np.ndarray],
    truth: np.ndarray,
    pred: np.ndarray,
) -> dict:
    target, output = [], []
    for group in test_groups:
        rows = group_rows[group]
        target.append(float(np.mean(truth[rows])))
        output.append(float(np.mean(pred[rows])))
    target = np.asarray(target)
    output = np.asarray(output)
    abs_error = np.abs(output - target)
    relative_error = abs_error / np.maximum(np.abs(target), 1e-8)
    return {
        "n": len(target),
        "mae": M.mae(target, output),
        "rmse": M.rmse(target, output),
        "bias": M.bias(target, output),
        "mape": float(np.mean(relative_error)),
        "within_0p5s": float(np.mean(abs_error <= 0.5)),
        "within_10pct": float(np.mean(relative_error <= 0.10)),
        "r2": M.r2(target, output) if len(target) > 1 else float("nan"),
    }


def _quantile_bin(value: float, cuts: np.ndarray) -> int:
    return int(np.searchsorted(cuts, value, side="right"))


def _stratified_holdout(
    groups: dict[str, float],
    fraction: float,
    seed: int,
    secondary: dict[str, float] | None = None,
) -> list[str]:
    n_total = len(groups)
    n_holdout = max(2, int(round(n_total * fraction)))
    n_holdout = min(n_holdout, n_total - 2)
    if n_holdout < 1:
        return []
    rng = np.random.default_rng(seed)
    if secondary is None:
        ordered = sorted(groups, key=lambda group: (groups[group], group))
        bins = np.array_split(np.asarray(ordered, dtype=object), n_holdout)
        return sorted(str(rng.choice(bin)) for bin in bins if len(bin))

    primary_values = np.asarray([groups[group] for group in groups])
    secondary_values = np.asarray([secondary[group] for group in groups])
    primary_cuts = np.quantile(primary_values, [1 / 3, 2 / 3])
    secondary_cuts = np.quantile(secondary_values, [1 / 3, 2 / 3])
    cells = {}
    for group in groups:
        key = (
            _quantile_bin(groups[group], primary_cuts),
            _quantile_bin(secondary[group], secondary_cuts),
        )
        cells.setdefault(key, []).append(group)
    for values in cells.values():
        rng.shuffle(values)

    chosen = []
    keys = sorted(cells)
    while len(chosen) < n_holdout:
        advanced = False
        for key in keys:
            if cells[key] and len(chosen) < n_holdout:
                chosen.append(cells[key].pop())
                advanced = True
        if not advanced:
            break
    return sorted(chosen)


def _stratified_sample(
    groups: dict[str, float], count: int, seed: int, exclude: set[str]
) -> list[str]:
    candidates = [group for group in groups if group not in exclude]
    if count >= len(candidates):
        return sorted(candidates)
    ordered = sorted(candidates, key=lambda group: (groups[group], group))
    rng = np.random.default_rng(seed)
    # Sample within Tp quantile bins so small subsets do not collapse onto one band.
    bins = [bin for bin in np.array_split(np.asarray(ordered, dtype=object), min(count, 4))
            if len(bin)]
    chosen = [str(rng.choice(bin)) for bin in bins]
    remaining = [group for group in candidates if group not in chosen]
    need = count - len(chosen)
    if need > 0:
        chosen.extend(str(value) for value in rng.choice(remaining, need, replace=False))
    return sorted(chosen)


def _select_lambda(
    groups: list[str],
    group_rows: dict[str, np.ndarray],
    truth: np.ndarray,
    X: np.ndarray,
    lambdas: list[float],
    sample_weight: np.ndarray | None = None,
) -> float:
    if len(groups) < 3:
        return min(lambdas)
    losses = {lam: [] for lam in lambdas}
    # Cap the inner group-CV at five folds. Leave-one-group-out at 80 groups
    # would solve hundreds of 273x273 systems per sampled subset.
    n_folds = min(5, len(groups))
    for fold in range(n_folds):
        val_groups = set(groups[fold::n_folds])
        fit_groups = [group for group in groups if group not in val_groups]
        fit_rows = _group_windows(group_rows, fit_groups)
        val_rows = _group_windows(group_rows, sorted(val_groups))
        for lam in lambdas:
            weights = sample_weight[fit_rows] if sample_weight is not None else None
            model = _ridge_fit(X[fit_rows], truth[fit_rows], lam, weights)
            pred = _ridge_predict(X[val_rows], model)
            predicted = dict(zip(val_rows.tolist(), pred.tolist()))
            group_errors = []
            for group in val_groups:
                rows = group_rows[group]
                group_pred = np.asarray([predicted[int(row)] for row in rows])
                group_errors.append(float(np.mean(np.abs(
                    group_pred - np.mean(truth[rows])))))
            losses[lam].append(float(np.mean(group_errors)))
    return min(lambdas, key=lambda lam: float(np.mean(losses[lam])))


def _tp_balance_weights(
    selected: list[str],
    group_rows: dict[str, np.ndarray],
    group_tp: dict[str, float],
    n_rows: int,
) -> np.ndarray:
    edges = np.asarray([5.0, 7.0, 10.0])
    bins = {
        group: int(np.clip(np.searchsorted(edges, group_tp[group], side="right"), 0, 3))
        for group in selected
    }
    counts = {bin_id: sum(value == bin_id for value in bins.values())
              for bin_id in set(bins.values())}
    weights = np.zeros(n_rows, dtype=np.float64)
    for group in selected:
        weights[group_rows[group]] = 1.0 / max(counts[bins[group]], 1)
    active = weights > 0
    weights[active] /= float(weights[active].mean())
    return weights


def _variance_calibration(
    selected: list[str],
    group_rows: dict[str, np.ndarray],
    truth: np.ndarray,
    X: np.ndarray,
    lam: float,
    model_kind: str = "ridge",
) -> tuple[float, float, float]:
    """Fit an affine, variance-expanding calibration from training-group OOF."""
    n_folds = min(5, len(selected))
    full_pred = np.full(len(truth), np.nan, dtype=np.float64)
    for fold in range(n_folds):
        val_groups = set(selected[fold::n_folds])
        fit_groups = [group for group in selected if group not in val_groups]
        fit_rows = _group_windows(group_rows, fit_groups)
        val_rows = _group_windows(group_rows, sorted(val_groups))
        model = _fit_model(
            fit_groups, group_rows, truth, X, lam, model_kind)
        full_pred[val_rows] = _predict_model(X[val_rows], model)

    target, output = [], []
    for group in selected:
        rows = group_rows[group]
        target.append(float(np.mean(truth[rows])))
        output.append(float(np.mean(full_pred[rows])))
    target = np.asarray(target)
    output = np.asarray(output)
    target_mean = float(target.mean())
    output_mean = float(output.mean())
    denominator = float(np.sum((output - output_mean) ** 2))
    slope = (
        float(np.sum((output - output_mean) * (target - target_mean))
              / max(denominator, 1e-12))
        if denominator > 1e-12 else 1.0
    )
    return target_mean, output_mean, float(np.clip(slope, 0.5, 3.0))


def _apply_variance_calibration(
    pred: np.ndarray, params: tuple[float, float, float]
) -> np.ndarray:
    target_mean, output_mean, slope = params
    return target_mean + slope * (pred - output_mean)


def _extract_features(runs, cfg, feature_set: str):
    feature_rows, truth, run_group, run_hs, run_recorded = [], [], [], [], []
    for index, run in enumerate(runs, start=1):
        parts = []
        if feature_set in (
            "temporal_v2", "temporal_v2+scale",
            "temporal_v2+local_dispersion",
        ):
            parts.append(load_or_build_v2(
                run.path,
                run.frames,
                run.dt,
                cfg.image_size,
                cfg.sequence_length,
                cfg.stride,
                cfg.crop_bottom,
                cfg.cam,
                cfg.cache_dir,
            ))
        if feature_set in (
            "temporal_interp", "temporal_interp+scale",
            "temporal_interp+local_dispersion",
        ):
            parts.append(load_or_build_interp(
                run.path,
                run.frames,
                run.dt,
                cfg.image_size,
                cfg.sequence_length,
                cfg.stride,
                cfg.crop_bottom,
                cfg.cam,
                cfg.cache_dir,
            ))
        if feature_set in ("temporal", "temporal+scale",
                           "temporal+dispersion", "temporal+scale+dispersion",
                           "temporal+local_dispersion",
                           "temporal+phase_velocity",
                           "temporal+scale+local_dispersion"):
            parts.append(load_or_build(
                run.path,
                run.frames,
                run.dt,
                cfg.image_size,
                cfg.sequence_length,
                cfg.stride,
                cfg.crop_bottom,
                cfg.cam,
                cfg.cache_dir,
            ))
        if feature_set in (
            "scale", "temporal+scale", "temporal_v2+scale",
            "temporal_interp+scale",
            "temporal+scale+dispersion",
            "temporal+scale+local_dispersion",
        ):
            parts.append(load_or_build_scale(
                run,
                cfg.image_size,
                cfg.sequence_length,
                cfg.stride,
                cfg.fit,
                cfg.cache_dir,
            ))
        if feature_set in ("dispersion", "temporal+dispersion",
                           "temporal+scale+dispersion"):
            parts.append(load_or_build_dispersion(
                run,
                cfg.image_size,
                cfg.sequence_length,
                cfg.stride,
                cfg.fit,
                cfg.cache_dir,
            ))
        if feature_set in (
            "local_dispersion", "temporal+local_dispersion",
            "temporal_v2+local_dispersion",
            "temporal_interp+local_dispersion",
            "temporal+scale+local_dispersion",
        ):
            parts.append(load_or_build_local_dispersion(
                run,
                cfg.image_size,
                cfg.sequence_length,
                cfg.stride,
                cfg.fit,
                cfg.cache_dir,
            ))
        if feature_set in ("phase_velocity", "temporal+phase_velocity"):
            parts.append(load_or_build_phase_velocity(
                run,
                cfg.image_size,
                cfg.sequence_length,
                cfg.stride,
                cfg.fit,
                cfg.cache_dir,
            ))
        features = np.concatenate(parts, axis=1)
        if len(features) == 0:
            print(f"skip {run.name}: not enough frames")
            continue
        feature_rows.append(features)
        truth.extend([run.tgt_tp] * len(features))
        run_group.extend([run.sea_state_group_id] * len(features))
        run_hs.extend([run.tgt_hs] * len(features))
        run_recorded.extend([run.recorded_at or run.name] * len(features))
        print(f"features {index}/{len(runs)} {run.name} {features.shape}")
    if not feature_rows:
        raise RuntimeError("no usable feature windows")
    return (
        np.concatenate(feature_rows).astype(np.float32),
        np.asarray(truth, dtype=np.float64),
        np.asarray(run_group, dtype=object),
        np.asarray(run_hs, dtype=np.float64),
        np.asarray(run_recorded, dtype=object),
    )


def _persistence_mae(
    holdout: list[str],
    selected: list[str],
    group_recorded: dict[str, str],
    group_tp: dict[str, float],
) -> float:
    target, pred = [], []
    for group in holdout:
        prior = [
            source for source in selected
            if group_recorded[source] <= group_recorded[group]
        ]
        source = max(prior or selected, key=lambda value: group_recorded[value])
        target.append(group_tp[group])
        pred.append(group_tp[source])
    return M.mae(target, pred)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="按独立波浪组数量绘制 Tp 学习曲线")
    parser.add_argument("--runs", nargs="+", required=True)
    parser.add_argument("--image-size", type=int, default=192)
    parser.add_argument(
        "--sequence-length", type=int, default=60,
        help="时间窗帧数；默认 60 帧 = 30 s @ 2 Hz",
    )
    parser.add_argument("--stride", type=int, default=32)
    parser.add_argument("--group-counts", nargs="+", type=int,
                        default=[4, 6, 8, 10])
    parser.add_argument(
        "--feature-set",
        choices=[
            "temporal", "scale", "dispersion",
            "local_dispersion",
            "phase_velocity",
            "temporal_v2", "temporal_v2+scale",
            "temporal_v2+local_dispersion",
            "temporal_interp", "temporal_interp+scale",
            "temporal_interp+local_dispersion",
            "temporal+scale", "temporal+dispersion",
            "temporal+local_dispersion",
            "temporal+phase_velocity",
            "temporal+scale+local_dispersion",
            "temporal+scale+dispersion",
        ],
        default="temporal+scale",
    )
    parser.add_argument("--repeats", type=int, default=10)
    parser.add_argument("--holdout-fraction", type=float, default=0.2)
    parser.add_argument("--tp-range", nargs=2, type=float, default=[3.0, 10.0])
    parser.add_argument("--hs-range", nargs=2, type=float, default=[0.3, 3.0])
    parser.add_argument(
        "--balance-tp",
        action="store_true",
        help="按 3–5/5–7/7–10 s 分箱逆频率加权训练组",
    )
    parser.add_argument(
        "--variance-calibration",
        action="store_true",
        help="用训练组 OOF 预测拟合保序方差校准",
    )
    parser.add_argument(
        "--model",
        choices=["ridge", "band-mixture"],
        default="ridge",
    )
    parser.add_argument("--lambdas", nargs="+", type=float,
                        default=[0.01, 0.03, 0.1, 0.3, 1.0, 3.0, 10.0, 30.0])
    parser.add_argument("--seed", type=int, default=20261111)
    parser.add_argument("--output-csv", default="reports/tp_learning_curve.csv")
    parser.add_argument(
        "--predictions-csv",
        default="reports/tp_group_learning_curve_predictions.csv",
    )
    args = parser.parse_args(argv)

    cfg = ViAtConfig(
        image_size=args.image_size,
        sequence_length=args.sequence_length,
        stride=args.stride,
    )
    dirs = sorted({path for pattern in args.runs for path in glob.glob(pattern)})
    runs = load_runs(dirs, cfg)
    X, truth, run_group, run_hs, run_recorded = _extract_features(
        runs, cfg, args.feature_set)

    group_rows = {}
    for group in np.unique(run_group):
        group_rows[str(group)] = np.flatnonzero(run_group == group)
    group_tp = {
        group: float(np.mean(truth[rows]))
        for group, rows in group_rows.items()
    }
    group_hs = {
        group: float(np.mean(run_hs[rows]))
        for group, rows in group_rows.items()
    }
    group_recorded = {
        group: str(np.min(run_recorded[rows]))
        for group, rows in group_rows.items()
    }
    keep = [
        group for group in group_rows
        if args.tp_range[0] <= group_tp[group] <= args.tp_range[1]
        and args.hs_range[0] <= group_hs[group] <= args.hs_range[1]
    ]
    group_rows = {group: group_rows[group] for group in keep}
    group_tp = {group: group_tp[group] for group in keep}
    holdout = _stratified_holdout(
        group_tp, args.holdout_fraction, args.seed, secondary=group_hs)
    train_pool = sorted(set(group_rows) - set(holdout))
    if len(holdout) < 2 or len(train_pool) < 3:
        print(f"独立组不足：total={len(group_rows)}, holdout={len(holdout)}, train={len(train_pool)}")
        return 2
    test_rows = _group_windows(group_rows, holdout)
    print(f"independence groups={len(group_rows)} train_pool={len(train_pool)}")
    print(f"external holdout={', '.join(holdout)}")

    rows, prediction_rows = [], []
    for count in sorted(set(args.group_counts)):
        if count > len(train_pool):
            print(f"skip n={count}: only {len(train_pool)} non-holdout groups")
            continue
        for repeat in range(args.repeats):
            selected = _stratified_sample(
                group_tp, count, args.seed + 1009 * repeat, set(holdout))
            train_rows = _group_windows(group_rows, selected)
            sample_weight = (
                _tp_balance_weights(selected, group_rows, group_tp, len(truth))
                if args.balance_tp else None
            )
            lam = _select_lambda(
                selected, group_rows, truth, X, args.lambdas, sample_weight)
            model = _fit_model(
                selected, group_rows, truth, X, lam, args.model, sample_weight)
            pred = _predict_model(X[test_rows], model)
            raw_full_pred = np.full(len(truth), np.nan, dtype=np.float64)
            raw_full_pred[test_rows] = pred
            raw_metrics = _group_metric(
                holdout, group_rows, truth, raw_full_pred)
            variance_slope = float("nan")
            if args.variance_calibration:
                calibration = _variance_calibration(
                    selected, group_rows, truth, X, lam, args.model)
                variance_slope = calibration[2]
                pred = _apply_variance_calibration(pred, calibration)
            full_pred = np.full(len(truth), np.nan, dtype=np.float64)
            full_pred[test_rows] = pred
            m = _group_metric(holdout, group_rows, truth, full_pred)
            for group in holdout:
                group_test_rows = group_rows[group]
                tp_truth = float(np.mean(truth[group_test_rows]))
                tp_pred = float(np.mean(full_pred[group_test_rows]))
                prediction_rows.append({
                    "train_groups": count,
                    "repeat": repeat,
                    "group": group,
                    "tp_truth": tp_truth,
                    "tp_pred": tp_pred,
                    "error": tp_pred - tp_truth,
                    "hs_truth": group_hs[group],
                })
            constant = float(np.mean([group_tp[group] for group in selected]))
            constant_mae = M.mae(
                [group_tp[group] for group in holdout],
                np.full(len(holdout), constant),
            )
            persistence_mae = _persistence_mae(
                holdout, selected, group_recorded, group_tp)
            row = {
                "train_groups": count,
                "repeat": repeat,
                "lambda": lam,
                "holdout_groups": len(holdout),
                "features": X.shape[1],
                "feature_set": args.feature_set,
                "model": args.model,
                "variance_calibrated": args.variance_calibration,
                "variance_slope": variance_slope,
                "mae_uncalibrated": raw_metrics["mae"],
                "bias_uncalibrated": raw_metrics["bias"],
                "balance_tp": args.balance_tp,
                "mae": m["mae"],
                "rmse": m["rmse"],
                "bias": m["bias"],
                "mape": m["mape"],
                "within_0p5s": m["within_0p5s"],
                "within_10pct": m["within_10pct"],
                "r2": m["r2"],
                "constant_mae": constant_mae,
                "persistence_mae": persistence_mae,
                "improvement": constant_mae - m["mae"],
                "holdout": ";".join(holdout),
                "selected": ";".join(selected),
            }
            rows.append(row)
            print(
                f"n={count:2d} repeat={repeat:2d} lambda={lam:g} "
                f"MAE={m['mae']:.3f} bias={m['bias']:+.3f} constant={constant_mae:.3f}"
            )

    out = Path(args.output_csv)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    pred_out = Path(args.predictions_csv)
    pred_out.parent.mkdir(parents=True, exist_ok=True)
    with pred_out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=list(prediction_rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(prediction_rows)

    print("\n学习曲线汇总")
    print(
        f"{'groups':>8}{'repeats':>9}{'MAE':>9}{'std':>8}{'MAPE':>8}"
        f"{'<0.5s':>8}{'<10%':>8}{'bias':>9}{'persist':>9}"
    )
    for count in sorted({row["train_groups"] for row in rows}):
        subset = [row for row in rows if row["train_groups"] == count]
        mae = np.asarray([row["mae"] for row in subset])
        mape = np.asarray([row["mape"] for row in subset])
        hit = np.asarray([row["within_0p5s"] for row in subset])
        hit10 = np.asarray([row["within_10pct"] for row in subset])
        bias = np.asarray([row["bias"] for row in subset])
        persistence = np.asarray([row["persistence_mae"] for row in subset])
        print(
            f"{count:>8}{len(subset):>9}{mae.mean():>9.3f}{mae.std():>8.3f}"
            f"{100*mape.mean():>7.1f}%{100*hit.mean():>7.1f}%"
            f"{100*hit10.mean():>7.1f}%{bias.mean():>9.3f}"
            f"{persistence.mean():>9.3f}"
        )
    print(f"csv -> {out}")
    print(f"group predictions -> {pred_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
