"""Tp 浅层频率/空间尺度基线。

该脚本不使用 ResNet，目的是判断单目图像中是否存在稳定的周期信息：
  · temporal_peak: 只看图像粗网格时序谱峰，完全不训练；
  · image_ridge: 时序谱 + 多尺度空间能量 + 分带径向谱的岭回归；
  · constant / persistence: 与深度模型相同的基线。

所有评测先按 sea_state_group_id 聚合，再跨波浪组计算。
"""

from __future__ import annotations

import argparse
import csv
import glob
from pathlib import Path

import cv2
import numpy as np

from . import metrics as M
from .config import ViAtConfig
from .dataset import load_runs
from .cv_benchmark import make_folds
from .temporal_features import extract_run_features as extract_temporal_run_features


def _spatial_features(gray: np.ndarray) -> np.ndarray:
    """gray: [T,S,S]，返回平均空间尺度/径向谱特征。"""
    t = gray.shape[0]
    picks = np.linspace(0, t - 1, min(5, t)).astype(int)
    rows = []
    scale_energy = []
    for idx in picks:
        g = gray[idx]
        h, w = g.shape
        g = g[:max(16, int(h * 0.80))]       # 去掉最下方船体/近场强边缘
        g = cv2.resize(g, (96, 96), interpolation=cv2.INTER_AREA)

        # 多尺度细节能量。
        e = []
        for sigma in (1.0, 2.0, 4.0, 8.0):
            b = cv2.GaussianBlur(g, (0, 0), sigma)
            e.append(float(np.mean(np.abs(g - b))))
        scale_energy.append(e)

        # 四个纵向分带的 2D 径向谱，保留透视造成的尺度变化。
        bands = np.array_split(g, 4, axis=0)
        for band in bands:
            a = band - band.mean()
            a *= np.outer(np.hanning(a.shape[0]), np.hanning(a.shape[1]))
            P = np.abs(np.fft.fftshift(np.fft.fft2(a))) ** 2
            yy, xx = np.indices(P.shape)
            kr = np.hypot(yy - P.shape[0] // 2, xx - P.shape[1] // 2)
            bins = np.linspace(1, min(P.shape) / 2 - 1, 9)
            prof = []
            for lo, hi in zip(bins[:-1], bins[1:]):
                m = (kr >= lo) & (kr < hi)
                prof.append(float(P[m].mean()) if m.any() else 0.0)
            prof = np.asarray(prof)
            total = prof.sum() + 1e-12
            prof /= total
            ir = np.arange(len(prof))
            centroid = float(np.sum(ir * prof))
            entropy = float(-np.sum(prof * np.log(prof + 1e-12)) / np.log(len(prof)))
            rows.extend(np.concatenate([prof, [centroid, entropy]]).tolist())

    scale_energy = np.asarray(scale_energy)
    scale_norm = scale_energy / (scale_energy.sum(axis=1, keepdims=True) + 1e-12)
    return np.concatenate([
        np.asarray(rows), scale_norm.mean(axis=0), scale_norm.std(axis=0),
    ]).astype(np.float32)


def extract_run_features(run, cfg: ViAtConfig):
    temporal, direct_tp = extract_temporal_run_features(
        run.frames, run.dt, cfg.sequence_length, cfg.stride)
    x_rows = []
    T, S = cfg.sequence_length, cfg.stride
    for start in range(0, run.n_frames - T + 1, S):
        imgs = np.asarray(run.frames[start:start + T])
        gray = imgs.astype(np.float32).mean(axis=1) / 255.0
        sf = _spatial_features(gray)
        x_rows.append(sf)
    spatial = np.asarray(x_rows, np.float32)
    x_rows = np.concatenate([temporal, spatial], axis=1)
    return np.asarray(x_rows, np.float32), np.asarray(direct_tp, np.float32)


def _ridge_fit_predict(Xtr, ytr, Xte, lam, wtr=None, n_components: int = 0):
    mu = Xtr.mean(axis=0)
    sd = Xtr.std(axis=0)
    sd[sd < 1e-8] = 1.0
    Z = (Xtr - mu) / sd
    Zte = (Xte - mu) / sd
    if n_components > 0:
        n_components = min(n_components, Z.shape[0] - 1, Z.shape[1])
        _, _, vt = np.linalg.svd(Z, full_matrices=False)
        Z = Z @ vt[:n_components].T
        Zte = Zte @ vt[:n_components].T
    ym = float(np.average(ytr, weights=wtr))
    if wtr is None:
        wtr = np.ones_like(ytr)
    A = Z.T @ (Z * wtr[:, None]) + lam * np.eye(Z.shape[1])
    b = Z.T @ (wtr * (ytr - ym))
    coef = np.linalg.solve(A, b)
    return Zte @ coef + ym


def _group_mean(run_indices, runs, values):
    groups = {}
    for i, value in zip(run_indices, values):
        groups.setdefault(runs[i].sea_state_group_id, []).append(float(value))
    return {g: float(np.mean(v)) for g, v in groups.items()}


def _metrics(run_indices, runs, pred):
    gm = _group_mean(run_indices, runs, pred)
    t = np.array([next(r.tgt_tp for r in runs
                       if r.sea_state_group_id == g) for g in gm])
    p = np.array(list(gm.values()))
    return M.evaluate(t, p)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Tp 图像频率/空间尺度基线")
    p.add_argument("--runs", nargs="+", required=True)
    p.add_argument("--image-size", type=int, default=192)
    p.add_argument(
        "--sequence-length", type=int, default=60,
        help="时间窗帧数；默认 60 帧 = 30 s @ 2 Hz",
    )
    p.add_argument("--stride", type=int, default=32)
    p.add_argument("--folds", type=int, default=11)
    p.add_argument("--feature-set", choices=["both", "temporal", "spatial"],
                   default="both")
    p.add_argument("--temporal-parts", nargs="+",
                   choices=["peak", "centroid", "entropy", "bands"],
                   default=None, help="只使用指定 temporal 特征组")
    p.add_argument("--predictions-csv", default="")
    p.add_argument("--permutations", type=int, default=0)
    p.add_argument("--permutation-lambda", type=float, default=0.03)
    p.add_argument("--pca-components", type=int, default=0)
    args = p.parse_args(argv)

    cfg = ViAtConfig(image_size=args.image_size,
                     sequence_length=args.sequence_length,
                     stride=args.stride)
    dirs = sorted({d for pat in args.runs for d in glob.glob(pat)})
    runs = load_runs(dirs, cfg)
    windows, labels, run_ids, direct = [], [], [], []
    for ri, run in enumerate(runs):
        X, tp_direct = extract_run_features(run, cfg)
        windows.append(X)
        labels.extend([run.tgt_tp] * len(X))
        run_ids.extend([ri] * len(X))
        direct.extend(tp_direct)
        print(f"features {ri + 1}/{len(runs)} {run.name} {X.shape}")
    Xall = np.concatenate(windows)
    # 3 个全局统计 + 6x6 网格，每列 7 个谱摘要。
    n_series = 3 + 36
    temporal_dim = n_series * 7
    part_slices = {
        "peak": slice(0, n_series),
        "centroid": slice(n_series, 2 * n_series),
        "entropy": slice(2 * n_series, 3 * n_series),
        "bands": slice(3 * n_series, 7 * n_series),
    }
    selected_temporal = (
        np.concatenate([
            Xall[:, part_slices[p]]
            for p in (args.temporal_parts or list(part_slices))
        ], axis=1)
    )
    if args.feature_set == "temporal":
        Xall = selected_temporal
    elif args.feature_set == "spatial":
        Xall = Xall[:, temporal_dim:]
    else:
        Xall = np.concatenate([selected_temporal, Xall[:, temporal_dim:]], axis=1)
    y = np.asarray(labels, np.float64)
    run_ids = np.asarray(run_ids)
    direct = np.asarray(direct, np.float64)

    groups = [r.sea_state_group_id for r in runs]
    k = min(args.folds, len(set(groups)))
    folds = make_folds(runs, k)
    lambdas = (0.01, 0.03, 0.1, 0.3, 1.0, 3.0, 10.0, 30.0)
    final_truth = []
    final_pred = {k: [] for k in ("constant", "persistence",
                                   "temporal_peak", "image_ridge")}
    method_preds = {
        "temporal_peak": np.zeros(len(y)),
        "image_ridge": np.zeros(len(y)),
    }
    method_preds["temporal_peak"][:] = direct
    fold_rows = {k: [] for k in ["constant", "persistence", "temporal_peak", "image_ridge"]}

    chrono = sorted(range(len(runs)), key=lambda i: runs[i].recorded_at or runs[i].name)
    cpos = {r: i for i, r in enumerate(chrono)}
    for fold in range(k):
        test_runs = folds[fold]
        test_set = set(test_runs)
        train_runs = [i for i in range(len(runs)) if i not in test_set]
        tr_rows = np.where(np.isin(run_ids, train_runs))[0]
        te_rows = np.where(np.isin(run_ids, test_runs))[0]

        # 用训练组内的留组验证选择正则强度。
        train_groups = sorted({runs[i].sea_state_group_id for i in train_runs})
        best_lam, best_loss = lambdas[0], np.inf
        for lam in lambdas:
            losses = []
            for gv in train_groups:
                va_runs = {i for i in train_runs if runs[i].sea_state_group_id == gv}
                fit_runs = set(train_runs) - va_runs
                fit_rows = np.where(np.isin(run_ids, list(fit_runs)))[0]
                val_rows = np.where(np.isin(run_ids, list(va_runs)))[0]
                if not len(fit_rows) or not len(val_rows):
                    continue
                pred = _ridge_fit_predict(Xall[fit_rows], y[fit_rows],
                                          Xall[val_rows], lam,
                                          n_components=args.pca_components)
                losses.append(_metrics(run_ids[val_rows], runs, pred)["mae"])
            if losses and np.mean(losses) < best_loss:
                best_loss, best_lam = float(np.mean(losses)), lam

        pred = _ridge_fit_predict(
            Xall[tr_rows], y[tr_rows], Xall[te_rows], best_lam,
            n_components=args.pca_components)
        method_preds["image_ridge"][te_rows] = pred
        fitted = {}
        for name, pred_all in method_preds.items():
            fitted[name] = pred_all[te_rows]
        # constant 使用训练组的组均值。
        train_group_tp = {}
        for i in train_runs:
            train_group_tp.setdefault(runs[i].sea_state_group_id, []).append(
                runs[i].tgt_tp)
        const = float(np.mean([np.mean(v) for v in train_group_tp.values()]))
        # persistence 使用时间上最近的另一组。
        prev = {}
        for i in test_runs:
            pos = cpos[i]
            j = next((x for x in reversed(chrono[:pos])
                      if runs[x].sea_state_group_id != runs[i].sea_state_group_id),
                     chrono[max(0, pos - 1)])
            prev[i] = runs[j].tgt_tp
        fold_predictions = {"constant": {}, "persistence": {},
                            "temporal_peak": {}, "image_ridge": {}}
        for i in test_runs:
            m = run_ids[te_rows] == i
            fold_predictions["constant"][i] = const
            fold_predictions["persistence"][i] = prev[i]
            for name in ("temporal_peak", "image_ridge"):
                fold_predictions[name][i] = float(np.mean(fitted[name][m]))
        print(f"\nfold {fold + 1}/{k} test_groups=" +
              ",".join(runs[i].sea_state_group_id for i in test_runs) +
              f" lambda={best_lam:g}")
        for name in fold_rows:
            vals = [fold_predictions[name][i] for i in test_runs]
            m = _metrics(test_runs, runs, vals)
            fold_rows[name].append(m)
            print(f"  {name:<14} Tp MAE={m['mae']:.3f}  R2={m['r2']:.3f}")
        for group_id in sorted({runs[i].sea_state_group_id for i in test_runs}):
            members = [i for i in test_runs
                       if runs[i].sea_state_group_id == group_id]
            final_truth.append(float(np.mean([runs[i].tgt_tp for i in members])))
            for name in final_pred:
                final_pred[name].append(float(np.mean(
                    [fold_predictions[name][i] for i in members])))

    print(f"\nGroup-balanced pooled ({args.feature_set})")
    truth = np.asarray(final_truth)
    for name in final_pred:
        m = M.evaluate(truth, final_pred[name])
        print(f"{name:<14} MAE={m['mae']:.3f}  R2={m['r2']:.3f}")

    if args.permutations > 0:
        fold_inputs = []
        for fold in range(k):
            test_runs = folds[fold]
            test_set = set(test_runs)
            train_runs = [i for i in range(len(runs)) if i not in test_set]
            tr_rows = np.where(np.isin(run_ids, train_runs))[0]
            te_rows = np.where(np.isin(run_ids, test_runs))[0]
            mu = Xall[tr_rows].mean(axis=0)
            sd = Xall[tr_rows].std(axis=0)
            sd[sd < 1e-8] = 1.0
            Z = (Xall[tr_rows] - mu) / sd
            Zte = (Xall[te_rows] - mu) / sd
            if args.pca_components > 0:
                kp = min(args.pca_components, Z.shape[0] - 1, Z.shape[1])
                _, _, vt = np.linalg.svd(Z, full_matrices=False)
                Z = Z @ vt[:kp].T
                Zte = Zte @ vt[:kp].T
            A = Z.T @ Z + args.permutation_lambda * np.eye(Z.shape[1])
            fold_inputs.append((test_runs, tr_rows, te_rows, Z, Zte, A))

        group_labels = {}
        for i, run in enumerate(runs):
            group_labels.setdefault(run.sea_state_group_id, []).append(run.tgt_tp)
        group_ids = sorted(group_labels)
        group_y = np.array([np.mean(group_labels[g]) for g in group_ids])
        rng = np.random.default_rng(20261103)

        def permuted_mae(y_groups):
            y_by_group = dict(zip(group_ids, y_groups))
            yp = np.array([y_by_group[runs[i].sea_state_group_id] for i in run_ids])
            gt, pp = [], []
            for test_runs, tr_rows, te_rows, Z, Zte, A in fold_inputs:
                ym = float(yp[tr_rows].mean())
                coef = np.linalg.solve(A, Z.T @ (yp[tr_rows] - ym))
                pred = Zte @ coef + ym
                for gid in sorted({runs[i].sea_state_group_id for i in test_runs}):
                    members = [i for i in test_runs
                               if runs[i].sea_state_group_id == gid]
                    gt.append(y_by_group[gid])
                    pp.append(float(np.mean([
                        pred[run_ids[te_rows] == i].mean() for i in members
                    ])))
            return M.mae(gt, pp)

        observed = permuted_mae(group_y)
        null = np.array([
            permuted_mae(rng.permutation(group_y))
            for _ in range(args.permutations)
        ])
        pval = (1 + np.sum(null <= observed)) / (1 + len(null))
        print(f"Permutation ({args.permutations}, lambda={args.permutation_lambda:g}): "
              f"observed MAE={observed:.3f}, null median={np.median(null):.3f}, "
              f"p={pval:.4f}")

    if args.predictions_csv:
        out = Path(args.predictions_csv)
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["group", "run", "speed_mps", "tp_truth",
                        "temporal_peak", "image_ridge"])
            for i, run in enumerate(runs):
                m = run_ids == i
                w.writerow([
                    run.sea_state_group_id, run.name,
                    run.label_detail.get("commanded_speed_mps"),
                    run.tgt_tp, direct[m].mean(), method_preds["image_ridge"][m].mean(),
                ])
        print(f"predictions -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
