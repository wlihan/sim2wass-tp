"""严格基准评测：按海况分组划分 + 多基线。

为什么需要它：
  · 之前的评测里，速度研究集的 Tp 标签是常数，常数预测器也能拿低 MAE；
  · 时序窗口高度重叠，按窗口随机划分会泄漏；
  · 没有 trivial baseline，无法判断模型是否真的学到了东西。

本脚本：
  1) 按「海况(run)」分组，按 (Hs, Tp, dir) 排序后轮转划分 train/val/test，
     保证测试集覆盖不同的 Hs/Tp/方向；
  2) 同一测试集上比较：
       constant        训练集均值（方向用圆周均值）
       persistence     按 run 的时间顺序，预测上一个 run 的标签
       image-only      屏蔽姿态/速度输入
       kinematics-only 屏蔽图像输入
       full            完整 ViAt
  3) 以「每个海况一个样本」为主指标（窗口先平均），避免重复窗口放大样本量。

用法：
  python -m viat.benchmark \
    --runs "…/tier1b_tp*_…" "…/dir_*_…" \
    --image-size 160 --sequence-length 50 --stride 24 --epochs 20
"""

from __future__ import annotations

import argparse
import glob

import numpy as np
import torch

from . import metrics as M
from .config import ViAtConfig
from .dataset import build_windows, load_runs
from .encounter_study import predict_run, train_model
from .train import pick_device

VARIANT_CFG = {
    "full": dict(ablate="none", tp_image_only=True),
    "full_shared": dict(ablate="none", tp_image_only=False),
    "image_only": dict(ablate="image_only"),
    "kinematics_only": dict(ablate="kinematics_only"),
    "full_frozen": dict(ablate="none", tp_image_only=True, freeze_backbone=True),
    "full_shared_frozen": dict(ablate="none", tp_image_only=False, freeze_backbone=True),
}


def split_runs(runs):
    """按 (Hs, Tp, dir) 排序后轮转分配，使每个 split 都覆盖参数范围。"""
    order = sorted(range(len(runs)),
                   key=lambda i: (round(runs[i].tgt_hs, 2),
                                  round(runs[i].tgt_tp, 2),
                                  runs[i].tgt_dir_deg))
    train, val, test = [], [], []
    for k, i in enumerate(order):
        b = k % 5
        if b <= 2:
            train.append(i)
        elif b == 3:
            val.append(i)
        else:
            test.append(i)
    return ([runs[i] for i in train], [runs[i] for i in val], [runs[i] for i in test],
            [runs[i] for i in order])


def _const_pred(runs):
    hs = np.mean([r.tgt_hs for r in runs])
    tp = np.mean([r.tgt_tp for r in runs])
    s = np.mean([np.sin(np.radians(r.tgt_dir_deg)) for r in runs])
    c = np.mean([np.cos(np.radians(r.tgt_dir_deg)) for r in runs])
    n = np.hypot(s, c) + 1e-12
    return np.array([hs, tp, s / n, c / n])


def _per_run_truth(runs):
    out = []
    for r in runs:
        rad = np.radians(r.tgt_dir_deg)
        out.append([r.tgt_hs, r.tgt_tp, np.sin(rad), np.cos(rad)])
    return np.array(out, float)


def eval_preds(truth, pred):
    return M.evaluate_multi(truth, pred)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="ViAt 严格基准评测")
    p.add_argument("--runs", nargs="+", required=True)
    p.add_argument("--image-size", type=int, default=160)
    p.add_argument("--sequence-length", type=int, default=50)
    p.add_argument("--stride", type=int, default=24)
    p.add_argument("--epochs", type=int, default=20)
    p.add_argument("--d-model", type=int, default=128)
    p.add_argument("--variants", nargs="+",
                   choices=list(VARIANT_CFG),
                   default=["full", "full_shared", "image_only"])
    args = p.parse_args(argv)

    dirs = sorted({d for pat in args.runs for d in glob.glob(pat)})
    base = ViAtConfig(image_size=args.image_size, sequence_length=args.sequence_length,
                      stride=args.stride, d_model=args.d_model, epochs=args.epochs)
    runs = load_runs(dirs, base)
    train, val, test, chrono = split_runs(runs)
    device = pick_device()

    print(f"设备 {device}｜总海况 {len(runs)}｜train {len(train)} / val {len(val)} / test {len(test)}")
    print("测试集:")
    for r in test:
        print(f"  {r.name:>40}  Hs={r.tgt_hs:.2f}  Tp={r.tgt_tp:.2f}  dir={r.tgt_dir_deg:+.0f}")
    # Tp 是否真的变化
    tps = sorted({round(r.tgt_tp, 2) for r in test})
    print(f"测试集 Tp 档位: {tps}")

    truth = _per_run_truth(test)
    results = {}

    # ---- trivial baselines ----
    c = _const_pred(train)
    results["constant"] = np.tile(c[None, :], (len(test), 1))

    # persistence：按 run 名称（含时间戳）排序，用前一个 run 的标签
    pos = {id(r): i for i, r in enumerate(chrono)}
    pers = []
    for r in test:
        i = pos[id(r)]
        src = chrono[max(0, i - 1)]
        rad = np.radians(src.tgt_dir_deg)
        pers.append([src.tgt_hs, src.tgt_tp, np.sin(rad), np.cos(rad)])
    results["persistence"] = np.array(pers, float)

    # ---- learned variants ----
    for v in args.variants:
        print(f"\n=== 训练 {v} ===")
        cfg = base.clone(**VARIANT_CFG[v])
        model, vloss = train_model(train, val, cfg, device)
        print(f"  最佳验证损失 {vloss:.4f}")
        preds = []
        for r in test:
            pm, _ = predict_run(model, r, cfg, device, stride=cfg.stride)
            preds.append(pm)
        results[v] = np.array(preds, float)

    # ---- report ----
    print("\n" + "=" * 100)
    print(f"{'方法':<18}{'Hs MAE':>9}{'Hs R2':>8}{'Tp MAE':>9}{'Tp R2':>8}"
          f"{'Dir MAE':>9}{'<10°':>7}")
    print("-" * 100)
    for name in ["constant", "persistence"] + args.variants:
        m = eval_preds(truth, results[name])
        print(f"{name:<18}{m['hs']['mae']:>9.3f}{m['hs']['r2']:>8.3f}"
              f"{m['tp']['mae']:>9.3f}{m['tp']['r2']:>8.3f}"
              f"{m['dir']['mae_deg']:>8.1f}°{100*m['dir']['within_10deg']:>6.0f}%")
    print("=" * 100)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
