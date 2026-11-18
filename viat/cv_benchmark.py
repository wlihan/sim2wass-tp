"""按海况分组的 K 折交叉验证（稳定版基准）。

单次 17/5/5 划分的测试集只有 5 个海况，指标方差太大。
这里改成 K 折：每折留出 1/K 海况做测试，其余再切 fit/val；
最后同时报告：
  · 每折指标的 mean ± std
  · 所有折合并后的 pooled 指标

对照：constant / persistence / full（Tp 独立分支）/ full_shared（共享头）。

用法：
  python -m viat.cv_benchmark --runs "…/tpvar_*" "…/tier1b_tp6_*" "…/dir_tp6_*" \
    --folds 5 --image-size 128 --sequence-length 50 --stride 32 --epochs 15
"""

from __future__ import annotations

import argparse
import csv
import glob
from pathlib import Path

import numpy as np

from . import metrics as M
from .config import ViAtConfig
from .dataset import load_runs
from .encounter_study import predict_run, train_model
from .train import pick_device

VARIANT_CFG = {
    "full": dict(ablate="none", tp_image_only=True),
    "full_shared": dict(ablate="none", tp_image_only=False),
    "image_only": dict(ablate="image_only"),
    "full_frozen": dict(ablate="none", tp_image_only=True, freeze_backbone=True),
    "full_shared_frozen": dict(ablate="none", tp_image_only=False, freeze_backbone=True),
    "dir_only": dict(ablate="none", tp_image_only=False, freeze_backbone=True,
                     loss_weights=(0.0, 0.0, 1.0)),
    "hs_only": dict(ablate="none", tp_image_only=False, freeze_backbone=True,
                    loss_weights=(1.0, 0.0, 0.0)),
    "tp_only": dict(ablate="none", tp_image_only=False, freeze_backbone=True,
                    loss_weights=(0.0, 1.0, 0.0)),
    "tp_image": dict(ablate="image_only", tp_image_only=False, freeze_backbone=True,
                     loss_weights=(0.0, 1.0, 0.0)),
    "tp_kinematics": dict(ablate="kinematics_only", tp_image_only=False,
                          freeze_backbone=True, loss_weights=(0.0, 1.0, 0.0)),
    "tp_image_log": dict(ablate="image_only", tp_image_only=False, freeze_backbone=True,
                         loss_weights=(0.0, 1.0, 0.0), tp_loss="log_huber"),
    "tp_motion_log": dict(ablate="none", tp_image_only=False, freeze_backbone=True,
                          loss_weights=(0.0, 1.0, 0.0), tp_loss="log_huber"),
    "tp_freq": dict(ablate="image_only", tp_image_only=True, freeze_backbone=True,
                    loss_weights=(0.0, 1.0, 0.0), use_temporal_spectral=True),
    "tp_freq_motion": dict(ablate="none", tp_image_only=False, freeze_backbone=True,
                           loss_weights=(0.0, 1.0, 0.0),
                           use_temporal_spectral=True),
}


def _state_key(r):
    return (round(r.tgt_hs, 2), round(r.tgt_tp, 2), r.tgt_dir_deg)


def _group_key(gid, runs):
    members = [r for r in runs if r.sea_state_group_id == gid]
    return (
        round(float(np.mean([r.tgt_hs for r in members])), 3),
        round(float(np.mean([r.tgt_tp for r in members])), 3),
        gid,
    )


def _groups(runs):
    out = {}
    for i, r in enumerate(runs):
        out.setdefault(r.sea_state_group_id, []).append(i)
    return out


def make_folds(runs, k):
    """按完整波浪配置分折，同组的速度/航向观测绝不跨训练与测试。"""
    groups = _groups(runs)
    order = sorted(groups, key=lambda gid: _group_key(gid, runs))
    folds = [[] for _ in range(k)]
    for j, gid in enumerate(order):
        folds[j % k].extend(groups[gid])
    return folds


def split_fit_val(pool, runs):
    pool_set = set(pool)
    groups = {
        gid: [i for i in idx if i in pool_set]
        for gid, idx in _groups(runs).items()
    }
    groups = {gid: idx for gid, idx in groups.items() if idx}
    order = sorted(groups, key=lambda gid: _group_key(gid, runs))
    if len(order) < 3:
        # 去掉测试组后只剩一个波浪组时无法再做按组验证；
        # 此时用训练损失选轮，绝不拆同组观测制造泄漏。
        return sorted(pool), []
    n_val = max(1, round(len(order) * 0.2))
    step = max(1, len(order) // n_val)
    val_groups = set(order[::step][:n_val])
    fit = [i for gid, idx in groups.items() if gid not in val_groups for i in idx]
    val = [i for gid, idx in groups.items() if gid in val_groups for i in idx]
    return sorted(fit), sorted(val)


def _truth(runs, idx):
    out = []
    for i in idx:
        r = runs[i]
        a = np.radians(r.tgt_dir_deg)
        out.append([r.tgt_hs, r.tgt_tp, np.sin(a), np.cos(a)])
    return np.array(out, float)


def _mean_pred(runs, idx):
    # constant baseline 必须按波浪组等权，不能被含多个船速的组放大。
    groups = {}
    for i in idx:
        groups.setdefault(runs[i].sea_state_group_id, []).append(i)
    hs = np.mean([np.mean([runs[i].tgt_hs for i in members])
                  for members in groups.values()])
    tp = np.mean([np.mean([runs[i].tgt_tp for i in members])
                  for members in groups.values()])
    s = np.mean([np.mean([np.sin(np.radians(runs[i].tgt_dir_deg)) for i in members])
                 for members in groups.values()])
    c = np.mean([np.mean([np.cos(np.radians(runs[i].tgt_dir_deg)) for i in members])
                 for members in groups.values()])
    n = np.hypot(s, c) + 1e-12
    return np.array([hs, tp, s / n, c / n])


def _group_means(runs, indices, truth, pred):
    """把同组船速/航向观测聚合成一个海况样本。"""
    by_group = {}
    for row, i in enumerate(indices):
        by_group.setdefault(runs[i].sea_state_group_id, []).append(row)
    t, p = [], []
    for rows in by_group.values():
        t.append(truth[rows].mean(axis=0))
        p.append(pred[rows].mean(axis=0))
    return np.asarray(t), np.asarray(p)


def _fmt(m):
    return (f"Hs {m['hs']['mae']:.3f}/{m['hs']['r2']:.3f} | "
            f"Tp {m['tp']['mae']:.3f}/{m['tp']['r2']:.3f} | "
            f"Dir {m['dir']['mae_deg']:.1f}°/{100*m['dir']['within_10deg']:.0f}%")


def _tp_band(tp):
    if tp < 5.5:
        return "<5.5s"
    if tp < 7.0:
        return "5.5-7.0s"
    return ">=7.0s"


def _run_speed(run):
    value = run.label_detail.get("commanded_speed_mps", float("nan"))
    return float(value) if value == value else float("nan")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="ViAt K 折基准")
    p.add_argument("--runs", nargs="+", required=True)
    p.add_argument("--folds", type=int, default=5)
    p.add_argument("--image-size", type=int, default=128)
    p.add_argument("--sequence-length", type=int, default=50)
    p.add_argument("--stride", type=int, default=32)
    p.add_argument("--epochs", type=int, default=15)
    p.add_argument("--d-model", type=int, default=128)
    p.add_argument("--crop-bottom", type=float, default=0.0)
    p.add_argument("--batch-size", type=int, default=16)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--cache-frames", action="store_true",
                   help="缓存不存在时自动建立缩略图 memmap")
    p.add_argument("--amp", action=argparse.BooleanOptionalAction, default=True,
                   help="CUDA 自动混合精度（默认 BF16）")
    p.add_argument("--amp-dtype", choices=["bf16", "fp16"], default="bf16")
    p.add_argument("--predictions-csv", default=None,
                   help="逐 run 保存预测，便于检查船速和相对浪向趋势")
    p.add_argument("--variants", nargs="+", choices=list(VARIANT_CFG),
                   default=["full", "full_shared"])
    args = p.parse_args(argv)

    dirs = sorted({d for pat in args.runs for d in glob.glob(pat)})
    uses_temporal = any(
        VARIANT_CFG[v].get("use_temporal_spectral", False)
        for v in args.variants
    )
    base = ViAtConfig(image_size=args.image_size, sequence_length=args.sequence_length,
                      stride=args.stride, d_model=args.d_model, epochs=args.epochs,
                      crop_bottom=args.crop_bottom, batch_size=args.batch_size,
                      num_workers=args.workers, cache_frames=args.cache_frames,
                      use_amp=args.amp, amp_dtype=args.amp_dtype,
                      use_temporal_spectral=uses_temporal)
    runs = load_runs(dirs, base)
    n_groups = len({r.sea_state_group_id for r in runs})
    k = max(2, min(args.folds, n_groups))
    folds = make_folds(runs, k)
    chrono = sorted(range(len(runs)),
                    key=lambda i: runs[i].recorded_at or runs[i].name)
    chrono_pos = {idx: j for j, idx in enumerate(chrono)}
    device = pick_device()
    print(f"设备 {device}｜run {len(runs)}｜波浪分组 {n_groups}｜{k} 折")

    all_pred = {name: [] for name in ["constant", "persistence"] + args.variants}
    all_truth = []
    all_test_runs = []
    fold_metrics = {name: [] for name in all_pred}

    for f in range(k):
        test = folds[f]
        pool = [i for i in range(len(runs)) if i not in set(test)]
        fit, val = split_fit_val(pool, runs)
        print(f"\n=== 折 {f+1}/{k}: test {len(test)} / fit {len(fit)} / val {len(val)} ===")
        print("  test: " + ", ".join(f"{runs[i].name.split('_')[0]}(Hs={runs[i].tgt_hs:.1f},Tp={runs[i].tgt_tp:.1f})"
                                     for i in test))
        truth = _truth(runs, test)
        all_truth.append(truth)
        all_test_runs.extend(test)

        # constant
        cp = np.tile(_mean_pred(runs, fit)[None, :], (len(test), 1))
        # persistence：取时间上最近、但属于其他波浪分组的 run，避免同组泄漏
        pp = []
        for i in test:
            pos = chrono_pos[i]
            j = next(
                (x for x in reversed(chrono[:pos])
                 if runs[x].sea_state_group_id != runs[i].sea_state_group_id),
                chrono[max(0, pos - 1)],
            )
            a = np.radians(runs[j].tgt_dir_deg)
            pp.append([runs[j].tgt_hs, runs[j].tgt_tp, np.sin(a), np.cos(a)])
        pp = np.array(pp, float)
        preds = {"constant": cp, "persistence": pp}

        for v in args.variants:
            cfg = base.clone(**VARIANT_CFG[v])
            fit_runs = [runs[i] for i in fit]
            val_runs = [runs[i] for i in val]
            model, vloss = train_model(fit_runs, val_runs, cfg, device, verbose=False)
            rows = []
            for i in test:
                pm, _ = predict_run(model, runs[i], cfg, device, stride=cfg.stride)
                rows.append(pm)
            preds[v] = np.array(rows, float)
            print(f"  {v:<12} val_loss={vloss:.4f}")

        for name, pred in preds.items():
            gt, gp = _group_means(runs, test, truth, pred)
            m = M.evaluate_multi(gt, gp)
            all_pred[name].append(pred)
            fold_metrics[name].append(m)
            print(f"    {name:<12} {_fmt(m)}")

    print("\n" + "=" * 110)
    print("Pooled（所有折合并，按海况一个样本）")
    truth = np.concatenate(all_truth, axis=0)
    pooled_pred = {
        name: np.concatenate(all_pred[name], axis=0)
        for name in ["constant", "persistence"] + args.variants
    }
    if args.predictions_csv:
        out = Path(args.predictions_csv)
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow([
                "method", "run", "group", "speed_mps", "wave_dir_deg",
                "hs_truth", "tp_truth", "tp_pred", "tp_error",
            ])
            for name, pred in pooled_pred.items():
                for i, p in zip(all_test_runs, pred):
                    r = runs[i]
                    writer.writerow([
                        name, r.name, r.sea_state_group_id,
                        _run_speed(r), r.tgt_dir_deg, r.tgt_hs, r.tgt_tp,
                        p[1], p[1] - r.tgt_tp,
                    ])
        print(f"\n逐 run 预测已保存：{out}")
    pooled_group = {
        name: _group_means(runs, all_test_runs, truth, pred)
        for name, pred in pooled_pred.items()
    }
    print(f"{'方法':<14}{'Hs MAE':>9}{'Hs R2':>8}{'Tp MAE':>9}{'Tp R2':>8}{'Dir MAE':>9}{'<10°':>7}")
    print("-" * 110)
    for name in ["constant", "persistence"] + args.variants:
        group_truth, group_pred = pooled_group[name]
        m = M.evaluate_multi(group_truth, group_pred)
        print(f"{name:<14}{m['hs']['mae']:>9.3f}{m['hs']['r2']:>8.3f}"
              f"{m['tp']['mae']:>9.3f}{m['tp']['r2']:>8.3f}"
              f"{m['dir']['mae_deg']:>8.1f}°{100*m['dir']['within_10deg']:>6.0f}%")

    print("\nTp 按真实周期分档（只看 Tp）")
    print(f"{'周期档':<10}{'方法':<14}{'N':>5}{'MAE(s)':>10}{'R2':>9}")
    truth_group, _ = _group_means(
        runs, all_test_runs, truth, pooled_pred[list(pooled_pred)[0]])
    truth_tp = truth_group[:, 1]
    for band in ["<5.5s", "5.5-7.0s", ">=7.0s"]:
        mask = np.array([_tp_band(v) == band for v in truth_tp])
        if not mask.any():
            continue
        for name, (_, pred_group) in pooled_group.items():
            m = M.evaluate(truth_tp[mask], pred_group[mask, 1])
            print(f"{band:<10}{name:<14}{m['n']:>5}{m['mae']:>10.3f}{m['r2']:>9.3f}")

    speeds = np.array([_run_speed(runs[i]) for i in all_test_runs], dtype=float)
    valid_speed = np.isfinite(speeds)
    print("\nTp 误差随船速的线性斜率（越接近 0 越稳定）")
    speed_values = sorted(float(x) for x in np.unique(speeds[valid_speed]))
    speed_head = "".join(f"{'预测@'+format(x, 'g')+'m/s':>16}" for x in speed_values)
    print(f"{'方法':<14}{'N':>6}{'斜率':>12}{'MAE低':>10}{'MAE高':>10}{speed_head}")
    for name, pred in pooled_pred.items():
        err = pred[:, 1] - truth[:, 1]
        if valid_speed.sum() >= 3 and np.unique(speeds[valid_speed]).size >= 2:
            slope = float(np.polyfit(speeds[valid_speed], err[valid_speed], 1)[0])
        else:
            slope = float("nan")
        low = valid_speed & (speeds <= np.nanmedian(speeds))
        high = valid_speed & (speeds > np.nanmedian(speeds))
        low_mae = np.mean(np.abs(err[low])) if low.any() else float("nan")
        high_mae = np.mean(np.abs(err[high])) if high.any() else float("nan")
        means = "".join(
            f"{pred[valid_speed & np.isclose(speeds, x), 1].mean():>16.3f}"
            for x in speed_values
        )
        print(f"{name:<14}{valid_speed.sum():>6}{slope:>12.4f}"
              f"{low_mae:>10.3f}{high_mae:>10.3f}{means}")

    print("\n" + "=" * 110)
    print("每折 mean ± std")
    for name in ["constant", "persistence"] + args.variants:
        ms = fold_metrics[name]
        def stat(fn):
            v = np.array([fn(m) for m in ms], float)
            return v.mean(), v.std()
        hmae = stat(lambda m: m["hs"]["mae"]); hr2 = stat(lambda m: m["hs"]["r2"])
        tmae = stat(lambda m: m["tp"]["mae"]); tr2 = stat(lambda m: m["tp"]["r2"])
        dmae = stat(lambda m: m["dir"]["mae_deg"])
        print(f"{name:<14} Hs MAE {hmae[0]:.3f}±{hmae[1]:.3f} R2 {hr2[0]:.3f}±{hr2[1]:.3f} | "
              f"Tp MAE {tmae[0]:.3f}±{tmae[1]:.3f} R2 {tr2[0]:.3f}±{tr2[1]:.3f} | "
              f"Dir {dmae[0]:.1f}±{dmae[1]:.1f}°")
    print("=" * 110)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
