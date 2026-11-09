"""端到端冒烟测试：读 sim2wass 的 run 目录 -> 训练 -> 评估 -> 滑窗推理。

用法（在 ~/sim2wass 下）：

  # 用现成的两个 run（注意：它俩其实是同一个海况，只验证链路是否通）
  ~/miniconda3/envs/sim2wass/bin/python -m viat.run_smoke

  # 指定目录与参数
  ~/miniconda3/envs/sim2wass/bin/python -m viat.run_smoke \
      datasets/paperb_run_000 datasets/paperb_run_001 \
      --image-size 96 --epochs 15 --d-model 128

只有 2 个海况时，每一折只有 1 个测试海况、训练集也可能只剩 1 个海况，
指标没有科学意义；这里只用来确认「读数据 -> 前向 -> 反向 -> 评估 -> 滑窗」整条链能跑通。
"""

from __future__ import annotations

import argparse
import sys

import numpy as np

from . import metrics as M
from .config import ViAtConfig
from .dataset import default_dataset_dirs, load_runs
from .slidewin import sliding_window_predict
from .train import train_and_eval


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="ViAt 复现 -- 端到端冒烟测试")
    p.add_argument("runs", nargs="*", help="run 目录；不给则自动取 datasets/paperb_run_*")
    p.add_argument("--pattern", default="paperb_run_*", help="自动找目录时的 glob")
    p.add_argument("--image-size", type=int, default=224,
                   help="预训练 ResNet-18 建议 224；用自研骨干时可调小")
    p.add_argument("--sequence-length", type=int, default=7)
    p.add_argument("--stride", type=int, default=2)
    p.add_argument("--d-model", type=int, default=128)
    p.add_argument("--heads", type=int, default=8)
    p.add_argument("--resnet-width", type=float, default=0.5)
    p.add_argument("--backbone", choices=["torchvision", "scratch"], default="torchvision")
    p.add_argument("--no-pretrained", action="store_true", help="不加载 ImageNet 预训练权重")
    p.add_argument("--use-ffn", action="store_true", help="时序编码加前馈层（官方 TransformerEncoder）")
    p.add_argument("--label-mode", choices=["paper", "buoy", "grid"], default="grid",
                   help="paper/buoy=定点浮标过零+谱矩；grid=4*sqrt(var)(空间真值)。冒烟默认 grid 更稳")
    p.add_argument("--epochs", type=int, default=20)
    p.add_argument("--batch-size", type=int, default=8)
    p.add_argument("--lr", type=float, default=1e-3)
    p.add_argument("--k-folds", type=int, default=0)
    p.add_argument("--trainer", choices=["basic", "lightning"], default="basic",
                   help="basic=自带训练循环；lightning=PyTorch Lightning")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--quiet", action="store_true")
    return p.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)

    cfg = ViAtConfig(
        image_size=args.image_size,
        sequence_length=args.sequence_length,
        stride=args.stride,
        d_model=args.d_model,
        n_heads=args.heads,
        resnet_width=args.resnet_width,
        backbone=args.backbone,
        pretrained=not args.no_pretrained,
        use_ffn=args.use_ffn,
        label_mode=args.label_mode,
        epochs=args.epochs,
        batch_size=args.batch_size,
        lr=args.lr,
        k_folds=args.k_folds,
        seed=args.seed,
    )

    run_dirs = args.runs or [str(p) for p in default_dataset_dirs(".", args.pattern)]
    if not run_dirs:
        print("没找到任何 run 目录（datasets/paperb_run_*）", file=sys.stderr)
        return 2

    print("=" * 74)
    print(" ViAt 复现 -- 端到端冒烟测试")
    print("=" * 74)
    runs = load_runs(run_dirs, cfg)
    for r in runs:
        d = r.label_detail
        print(f"  - {r.name}: 帧 {r.n_frames}  dt {r.dt}s  "
              f"Hs={r.tgt_hs:.3f}m  Tp={r.tgt_tp:.2f}s  波向={r.tgt_dir_deg:.1f}°  "
              f"（{d.get('label_source', '?')}）")

    if len(runs) < 5:
        print("\n[!] 海况数 < 5：以下指标仅验证链路，不具备科学意义。\n")

    if args.trainer == "lightning":
        from .train_pl import train_and_eval_lightning
        res = train_and_eval_lightning(runs, cfg, verbose=not args.quiet)
    else:
        res = train_and_eval(runs, cfg, verbose=not args.quiet)

    if not res.folds:
        print("\n[!] 海况数不足，没能构成任何交叉验证折（至少需要 2 个海况）。")
        return 0

    t, p, rids = res.merged()
    print("\n" + "-" * 74)
    print(" 三任务指标（所有折合并）:")
    print("   ", M.format_multi(M.evaluate_multi(t, p)))
    print(f" 可训练参数量             : {res.param_count:,}")

    demo = runs[0]
    est = sliding_window_predict(res.model, demo.frames, demo.attitudes, cfg)
    print(f"\n 滑窗推理 {demo.name}：逐帧估计 {est.shape[0]} 帧，"
          f"Hs 均值 {np.nanmean(est[:,0]):.3f} m（真值 {demo.tgt_hs:.3f}），"
          f"Tp 均值 {np.nanmean(est[:,1]):.2f} s（真值 {demo.tgt_tp:.2f}）")
    print("=" * 74)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
