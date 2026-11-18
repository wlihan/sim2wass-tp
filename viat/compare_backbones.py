"""骨干对照实验：预训练 vs 从头训练。

论文没有开源代码，也没说用不用预训练权重。本脚本在同一份数据上比较几种骨干，
回答"用 torchvision 的 ImageNet 预训练到底有没有帮助"。

用法（在 ~/sim2wass 下）：
    ~/miniconda3/envs/sim2wass/bin/python -m viat.compare_backbones \
        datasets/small_w150x*_* --image-size 128 --stride 8 --epochs 8 --k-folds 3
"""

from __future__ import annotations

import argparse
import glob

import numpy as np

from . import metrics as M
from .train import pick_device
from .config import ViAtConfig
from .dataset import load_runs
from .train import train_and_eval

VARIANTS = [
    ("tv-pretrained", dict(backbone="torchvision", pretrained=True)),
    ("tv-scratch   ", dict(backbone="torchvision", pretrained=False)),
    ("custom-0.5x  ", dict(backbone="scratch", pretrained=False, resnet_width=0.5)),
]


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="ViAt 骨干对照：预训练 vs 从头")
    p.add_argument("runs", nargs="*", help="run 目录或 glob")
    p.add_argument("--image-size", type=int, default=128)
    p.add_argument("--stride", type=int, default=8)
    p.add_argument("--epochs", type=int, default=8)
    p.add_argument("--k-folds", type=int, default=3)
    p.add_argument("--d-model", type=int, default=128)
    p.add_argument("--label-mode", default="paper")
    p.add_argument("--seed", type=int, default=42)
    args = p.parse_args(argv)

    dirs = []
    for a in args.runs:
        dirs.extend(sorted(glob.glob(a)) or [a])
    if not dirs:
        print("没给 run 目录")
        return 2

    base = ViAtConfig(image_size=args.image_size, stride=args.stride,
                      d_model=args.d_model, n_heads=8, n_encoder_layers=1,
                      epochs=args.epochs, k_folds=args.k_folds,
                      label_mode=args.label_mode, seed=args.seed)
    runs = load_runs(dirs, base)
    print(f"数据：{len(runs)} 个海况，Hs {min(r.label for r in runs):.3f}"
          f"~{max(r.label for r in runs):.3f} m，图 {args.image_size}²，T={base.sequence_length}，"
          f"设备 {pick_device()}")

    print(f"\n{'变体':<14}{'参数量':>12}  三任务指标")
    print("-" * 110)
    for name, kw in VARIANTS:
        cfg = base.clone(**kw)
        res = train_and_eval(runs, cfg, verbose=False)
        if not res.folds:
            print(f"{name:<14} 折数不足"); continue
        t, pr, rid = res.merged()
        print(f"{name:<14}{res.param_count:>12,}  {M.format_multi(M.evaluate_multi(t, pr))}")
    print("-" * 110)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
