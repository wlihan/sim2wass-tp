"""Tp 输出形式对照：直接回归、硬分类、软分布和 EMD。"""

from __future__ import annotations

import argparse
import csv
import glob
import json
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from scipy.ndimage import gaussian_filter1d
from scipy.signal import welch
from scipy.stats import pearsonr, spearmanr

from . import metrics as M
from .array_truth import _parabolic_peak
from .config import ViAtConfig
from .cv_benchmark import make_folds, split_fit_val
from .dataset import load_runs
from .labeling import detrend


def _peak_uncertainty(run) -> tuple[float, float]:
    """从 49 个固定浮标的独立谱峰估计 fp 的稳健离散度。"""
    path = Path(run.path) / "truth" / "buoy.json"
    bj = json.loads(path.read_text(encoding="utf-8"))
    h = np.asarray(bj["heave_m"], dtype=np.float64)
    dt = float(bj["dt_s"])
    fs = 1.0 / dt
    nperseg = int(2 ** np.floor(np.log2(min(len(h), 256))))
    nperseg = max(16, min(nperseg, len(h)))
    peaks = []
    f_ref = None
    for k in range(h.shape[1]):
        f, p = welch(np.stack([detrend(h[:, k])], axis=1), fs=fs, axis=0,
                     nperseg=nperseg, noverlap=nperseg // 2,
                     detrend=False, scaling="density")
        p = gaussian_filter1d(p[:, 0], 2.0)
        p[:2] = 0
        fp, _ = _parabolic_peak(f, p)
        if np.isfinite(fp) and fp > 0:
            peaks.append(fp)
        f_ref = f
    if not peaks or f_ref is None:
        return float(run.tgt_tp), 0.1
    peaks = np.asarray(peaks)
    med = float(np.median(peaks))
    mad = float(1.4826 * np.median(np.abs(peaks - med)))
    df = float(f_ref[1] - f_ref[0])
    sigma_f = max(df, mad)
    fp = 1.0 / max(run.tgt_tp, 1e-6)
    sigma_log_t = sigma_f / max(fp, 1e-6)
    return sigma_f, float(np.clip(sigma_log_t, 0.01, 0.25))


def _soft_targets(log_grid, true_tp, sigma_log, k):
    dist = (log_grid - np.log(true_tp)) / max(sigma_log, 1e-6)
    q = np.exp(-0.5 * dist * dist)
    q /= q.sum()
    return q.astype(np.float32)


def _spectrum_target(run, period_grid: np.ndarray, gamma: float) -> np.ndarray:
    """49 个固定浮标的归一化平均 PSD，插值到目标周期网格。"""
    path = Path(run.path) / "truth" / "buoy.json"
    bj = json.loads(path.read_text(encoding="utf-8"))
    h = np.asarray(bj["heave_m"], dtype=np.float64)
    dt = float(bj["dt_s"])
    nperseg = int(2 ** np.floor(np.log2(min(len(h), 256))))
    nperseg = max(16, min(nperseg, len(h)))
    psd_sum = None
    for k in range(h.shape[1]):
        f, p = welch(detrend(h[:, k]), fs=1.0 / dt, nperseg=nperseg,
                     noverlap=nperseg // 2, detrend=False, scaling="density")
        psd_sum = p if psd_sum is None else psd_sum + p
    psd = gaussian_filter1d(psd_sum / h.shape[1], 2.0)
    psd[:2] = 0.0
    f_grid = 1.0 / period_grid
    # np.interp 的 xp 要求升序，但 x 本身可以降序；输出会保持 period_grid 顺序。
    q = np.interp(f_grid, f, psd)
    q = gaussian_filter1d(np.maximum(q, 0.0), 1.0)
    q = np.maximum(q, q.max() * 1e-4) ** max(gamma, 0.1)
    q /= q.sum()
    return q.astype(np.float32)


def _decode_distribution(prob, log_grid):
    i = int(np.argmax(prob))
    log_t = float(log_grid[i])
    if 0 < i < len(prob) - 1:
        a, b, c = prob[i - 1], prob[i], prob[i + 1]
        den = a - 2.0 * b + c
        if abs(den) > 1e-8:
            delta = float(np.clip(0.5 * (a - c) / den, -0.5, 0.5))
            log_t += delta * (log_grid[1] - log_grid[0])
    entropy = float(-np.sum(prob * np.log(prob + 1e-12)))
    return float(np.exp(log_t)), float(prob[i]), entropy


class SpectralMLP(nn.Module):
    def __init__(self, in_dim: int, out_dim: int, hidden: int = 128,
                 dropout: float = 0.2):
        super().__init__()
        self.net = nn.Sequential(
            nn.LayerNorm(in_dim),
            nn.Linear(in_dim, hidden),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(hidden, hidden // 2),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(hidden // 2, out_dim),
        )

    def forward(self, x):
        return self.net(x)


def _batch_loss(output, target_t, target_q, target_idx, mode):
    if mode == "regression":
        return F.mse_loss(output[:, 0] / 2.0, target_t / 2.0)
    logits = output
    logp = F.log_softmax(logits, dim=1)
    if mode == "hard":
        return F.nll_loss(logp, target_idx)
    if mode == "soft_ce":
        return -(target_q * logp).sum(dim=1).mean()
    if mode == "emd":
        p = torch.softmax(logits, dim=1)
        cdf_p = torch.cumsum(p, dim=1)
        cdf_q = torch.cumsum(target_q, dim=1)
        return torch.mean(torch.abs(cdf_p - cdf_q))
    raise ValueError(mode)


def _train_one(Xtr, ytr, qtr, itr, Xva, yva, qva, iva, mode, seed,
               epochs=100, architecture="mlp"):
    torch.manual_seed(seed)
    np.random.seed(seed)
    out_dim = 1 if mode == "regression" else qtr.shape[1]
    model = (nn.Linear(Xtr.shape[1], out_dim) if architecture == "linear"
             else SpectralMLP(Xtr.shape[1], out_dim))
    opt = torch.optim.AdamW(model.parameters(), lr=2e-3, weight_decay=1e-3)
    xt = torch.from_numpy(Xtr)
    yt = torch.from_numpy(ytr.astype(np.float32))
    qt = torch.from_numpy(qtr)
    it = torch.from_numpy(itr)
    xv = torch.from_numpy(Xva)
    yv = torch.from_numpy(yva.astype(np.float32))
    qv = torch.from_numpy(qva)
    iv = torch.from_numpy(iva)
    best_loss, best_state, bad = float("inf"), None, 0
    for _ in range(epochs):
        model.train()
        perm = torch.randperm(len(xt))
        for start in range(0, len(xt), 32):
            idx = perm[start:start + 32]
            opt.zero_grad(set_to_none=True)
            loss = _batch_loss(model(xt[idx]), yt[idx], qt[idx], it[idx], mode)
            loss.backward()
            opt.step()
        model.eval()
        with torch.no_grad():
            val = float(_batch_loss(model(xv), yv, qv, iv, mode))
        if val < best_loss - 1e-7:
            best_loss = val
            best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
            bad = 0
        else:
            bad += 1
            if bad >= 20:
                break
    if best_state is not None:
        model.load_state_dict(best_state)
    model.eval()
    return model, best_loss


def _predict(model, X, mode, log_grid):
    with torch.no_grad():
        out = model(torch.from_numpy(X)).numpy()
    if mode == "regression":
        return np.clip(out[:, 0], 0.5, 30.0), np.full(len(out), np.nan), np.full(len(out), np.nan)
    pred, conf, entropy = [], [], []
    for row in out:
        q = np.exp(row - row.max())
        q /= q.sum()
        t, c, e = _decode_distribution(q, log_grid)
        pred.append(t)
        conf.append(c)
        entropy.append(e)
    return np.asarray(pred), np.asarray(conf), np.asarray(entropy)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Tp soft-distribution 对照")
    p.add_argument("--runs", nargs="+", required=True)
    p.add_argument("--image-size", type=int, default=192)
    p.add_argument("--sequence-length", type=int, default=50)
    p.add_argument("--stride", type=int, default=32)
    p.add_argument("--folds", type=int, default=11)
    p.add_argument("--grid-min", type=float, default=2.0)
    p.add_argument("--grid-max", type=float, default=15.0)
    p.add_argument("--bins", type=int, default=48)
    p.add_argument("--target-mode", choices=["gaussian", "spectrum"], default="gaussian")
    p.add_argument("--spectrum-gamma", type=float, default=1.0,
                   help="实测谱目标锐化指数，1 表示原始 PSD")
    p.add_argument("--epochs", type=int, default=100)
    p.add_argument("--architecture", choices=["linear", "mlp"], default="mlp")
    p.add_argument("--seeds", nargs="+", type=int, default=[42, 43, 44])
    p.add_argument("--predictions-csv", default="")
    args = p.parse_args(argv)

    cfg = ViAtConfig(image_size=args.image_size, sequence_length=args.sequence_length,
                     stride=args.stride, use_temporal_spectral=True)
    dirs = sorted({d for pat in args.runs for d in glob.glob(pat)})
    runs = load_runs(dirs, cfg)
    X = np.concatenate([r.temporal_features for r in runs])
    y = np.concatenate([[r.tgt_tp] * len(r.temporal_features) for r in runs])
    run_ids = np.concatenate([
        np.full(len(r.temporal_features), i, dtype=int) for i, r in enumerate(runs)
    ])

    log_grid = np.linspace(np.log(args.grid_min), np.log(args.grid_max), args.bins)
    run_sigma = {}
    spectrum_target = {}
    period_grid = np.exp(log_grid)
    for gid in sorted({r.sea_state_group_id for r in runs}):
        members = [r for r in runs if r.sea_state_group_id == gid]
        ref = min(members, key=lambda r: r.label_detail.get("commanded_speed_mps", 0.5))
        sigma_f, sigma_log = _peak_uncertainty(ref)
        run_sigma[gid] = sigma_log
        spectrum_target[gid] = _spectrum_target(
            ref, period_grid, args.spectrum_gamma)
        peak_t = float(period_grid[int(np.argmax(spectrum_target[gid]))])
        print(f"target {gid}: scalar={ref.tgt_tp:.3f}s  "
              f"fp_sigma={sigma_f:.5f}Hz  spectrum_peak={peak_t:.3f}s")
    if args.target_mode == "gaussian":
        q = np.stack([
            _soft_targets(log_grid, t, run_sigma[runs[i].sea_state_group_id], args.bins)
            for t, i in zip(y, run_ids)
        ])
    else:
        q = np.stack([spectrum_target[runs[i].sea_state_group_id] for i in run_ids])
    nearest = np.argmax(q, axis=1)

    groups = [r.sea_state_group_id for r in runs]
    k = min(args.folds, len(set(groups)))
    folds = make_folds(runs, k)
    modes = ("regression", "hard", "soft_ce", "emd")
    all_rows = []
    summaries = {mode: [] for mode in modes}

    for seed in args.seeds:
        seed_group_pred = {m: {} for m in modes}
        seed_group_conf = {m: {} for m in modes}
        seed_group_ent = {m: {} for m in modes}
        for fold, test_runs in enumerate(folds):
            test_set = set(test_runs)
            pool = [i for i in range(len(runs)) if i not in test_set]
            fit_runs, val_runs = split_fit_val(pool, runs)
            tr = np.where(np.isin(run_ids, fit_runs))[0]
            va = np.where(np.isin(run_ids, val_runs))[0]
            te = np.where(np.isin(run_ids, test_runs))[0]
            mu = X[tr].mean(axis=0)
            sd = X[tr].std(axis=0)
            sd[sd < 1e-8] = 1.0
            Xtr, Xva, Xte = (X[tr] - mu) / sd, (X[va] - mu) / sd, (X[te] - mu) / sd
            for mode in modes:
                model, vloss = _train_one(
                    Xtr, y[tr], q[tr], nearest[tr],
                    Xva, y[va], q[va], nearest[va],
                    mode, seed, epochs=args.epochs,
                    architecture=args.architecture,
                )
                pred, conf, ent = _predict(model, Xte, mode, log_grid)
                for i in test_runs:
                    m = run_ids[te] == i
                    gid = runs[i].sea_state_group_id
                    seed_group_pred[mode].setdefault(gid, []).append(float(pred[m].mean()))
                    if np.isfinite(conf[m]).any():
                        seed_group_conf[mode].setdefault(gid, []).append(float(np.nanmean(conf[m])))
                        seed_group_ent[mode].setdefault(gid, []).append(float(np.nanmean(ent[m])))
                print(f"seed={seed} fold={fold + 1}/{k} {mode:<10} val={vloss:.5f}")
        truth = np.array([np.mean([r.tgt_tp for r in runs
                                  if r.sea_state_group_id == gid])
                          for gid in sorted(seed_group_pred["regression"])])
        gids = sorted(seed_group_pred["regression"])
        for mode in modes:
            pred = np.array([np.mean(seed_group_pred[mode][g]) for g in gids])
            met = M.evaluate(truth, pred)
            summaries[mode].append(met)
            print(f"seed={seed} {mode:<10} MAE={met['mae']:.3f} R2={met['r2']:.3f}")
            conf = np.array([np.mean(seed_group_conf[mode].get(g, [np.nan]))
                             for g in gids])
            ent = np.array([np.mean(seed_group_ent[mode].get(g, [np.nan]))
                            for g in gids])
            err = np.abs(pred - truth)
            if np.isfinite(ent).sum() >= 3 and np.std(ent[np.isfinite(ent)]) > 0:
                corr_s = spearmanr(ent, err).statistic
            else:
                corr_s = float("nan")
            print(f"         entropy-error Spearman={corr_s:.3f}")
            for g, t, pr, c, e in zip(gids, truth, pred, conf, ent):
                all_rows.append([seed, mode, g, t, pr, pr - t, c, e])

    print("\nAcross seeds")
    for mode in modes:
        maes = np.array([m["mae"] for m in summaries[mode]])
        r2s = np.array([m["r2"] for m in summaries[mode]])
        print(f"{mode:<10} MAE {maes.mean():.3f}±{maes.std():.3f}  "
              f"R2 {np.nanmean(r2s):.3f}±{np.nanstd(r2s):.3f}")

    if args.predictions_csv:
        out = Path(args.predictions_csv)
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(["seed", "method", "group", "tp_truth", "tp_pred",
                             "error", "confidence", "entropy"])
            writer.writerows(all_rows)
        print(f"predictions -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
