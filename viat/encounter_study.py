"""遭遇频率 / 船速研究。

训练集：27 个主海况（船速 0.5 m/s）
评估集：同一海况、不同船速的 4 个 run（0.5 / 1 / 3 / 6 m/s）

对照两种模型：
  · 有速度输入（运动学 8 维：sin/cos 姿态 + vx,vz）
  · 无速度输入（运动学 6 维：只有 sin/cos 姿态）

若"无速度"模型的 Tp/波向误差随船速显著增大，而"有速度"模型更稳，
就说明速度输入确实在学习遭遇频率的多普勒修正。

用法：
  python -m viat.encounter_study \
      --main "/media/.../tier1b_tp*_..._153947" \
      --speed "/media/.../tier1b_speed*_..._153947" \
      --image-size 224 --epochs 40
"""

from __future__ import annotations

import argparse
import copy
import glob

import numpy as np
import torch
from torch.utils.data import DataLoader

from .config import ViAtConfig
from .dataset import WindowDataset, WindowIndex, build_windows, load_runs
from .model import ViAt
from .train import (
    HS_SCALE, TP_SCALE, amp_context, loader_kwargs, multitask_loss,
    pick_device, seed_everything,
)


def _loader(runs, windows, cfg, shuffle):
    return DataLoader(WindowDataset(runs, windows, cfg),
                      **loader_kwargs(cfg, pick_device(), shuffle))


def _epoch_loss(model, loader, optimizer, device, train: bool):
    model.train(train)
    total, n = 0.0, 0
    for x, a, y, _ in loader:
        x, a, y = x.to(device), a.to(device), y.to(device)
        with torch.set_grad_enabled(train):
            with amp_context(model.cfg, device):
                out = model(x, a)
                loss = multitask_loss(
                    out.float(), y, model.cfg.loss_weights, model.cfg.tp_loss)
            if train:
                optimizer.zero_grad(set_to_none=True)
                loss.backward()
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                optimizer.step()
        total += float(loss.detach()) * x.size(0)
        n += x.size(0)
    return total / max(1, n)


def train_model(train_runs, val_runs, cfg, device, verbose=True):
    seed_everything(cfg.seed)
    windows = build_windows(train_runs, cfg)
    tr = _loader(train_runs, windows, cfg, True)
    va = (_loader(val_runs, build_windows(val_runs, cfg), cfg, False)
          if val_runs else None)

    model = ViAt(cfg).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=cfg.lr, weight_decay=cfg.weight_decay)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(1, cfg.epochs))
    best_loss, best_state = float("inf"), None
    for ep in range(1, cfg.epochs + 1):
        trl = _epoch_loss(model, tr, opt, device, True)
        sched.step()
        vl = _epoch_loss(model, va, None, device, False) if va is not None else trl
        if vl < best_loss:
            best_loss = vl
            best_state = copy.deepcopy(model.state_dict())
        if verbose and (ep % 5 == 0 or ep == 1):
            print(f"    epoch {ep:3d}: train={trl:.4f}  val={vl:.4f}")
    if best_state is not None:
        model.load_state_dict(best_state)
    return model, best_loss


@torch.no_grad()
def predict_run(model, run, cfg, device, stride=8):
    T = cfg.sequence_length
    wins = [WindowIndex(0, s) for s in range(0, run.n_frames - T + 1, max(1, stride))]
    ds = WindowDataset([run], wins, cfg)
    kwargs = loader_kwargs(cfg, device, False)
    kwargs["batch_size"] = 16
    loader = DataLoader(ds, **kwargs)
    model.eval()
    preds = []
    for x, a, y, _ in loader:
        with amp_context(cfg, device):
            preds.append(model(x.to(device), a.to(device)).float().cpu().numpy())
    p = np.concatenate(preds, axis=0)
    return p.mean(axis=0), p


def _dir_deg(sin_cos):
    return float(np.degrees(np.arctan2(sin_cos[0], sin_cos[1])))


def _ang_err(a, b):
    return (a - b + 180.0) % 360.0 - 180.0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="船速/遭遇频率研究")
    p.add_argument("--main", required=True, nargs="+", help="主数据集 glob（可多个）")
    p.add_argument("--speed", required=True, nargs="+", help="船速研究集 glob（可多个）")
    p.add_argument("--image-size", type=int, default=224)
    p.add_argument("--sequence-length", type=int, default=50)
    p.add_argument("--stride", type=int, default=8)
    p.add_argument("--epochs", type=int, default=40)
    p.add_argument("--d-model", type=int, default=128)
    p.add_argument("--val-states", type=int, default=3)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--variants", nargs="+", choices=["vel", "nove"], default=["vel", "nove"],
                   help="vel=有速度输入，nove=无速度输入")
    args = p.parse_args(argv)

    base = ViAtConfig(image_size=args.image_size, sequence_length=args.sequence_length,
                      stride=args.stride,
                      d_model=args.d_model, epochs=args.epochs, seed=args.seed)
    main_dirs = sorted({d for pat in args.main for d in glob.glob(pat)})
    speed_dirs = sorted({d for pat in args.speed for d in glob.glob(pat)})
    if not main_dirs or not speed_dirs:
        print("找不到数据：", args.main, args.speed)
        return 2

    main_runs = load_runs(main_dirs, base)
    speed_runs = load_runs(speed_dirs, base)

    # 按 Hs 排序后均匀抽出验证海况
    order = list(np.argsort([r.tgt_hs for r in main_runs]))
    n_val = max(1, args.val_states)
    val_idx = set(order[:: max(1, len(order) // n_val)][:n_val])
    train_runs = [r for i, r in enumerate(main_runs) if i not in val_idx]
    val_runs = [r for i, r in enumerate(main_runs) if i in val_idx]

    device = pick_device()
    print(f"设备 {device}｜训练海况 {len(train_runs)}｜验证海况 {len(val_runs)}｜"
          f"速度评估 {len(speed_runs)}")
    print(f"参考海况标签: " +
          ", ".join(f"{r.name.split('_')[1]} Hs={r.tgt_hs:.2f}/Tp={r.tgt_tp:.2f}" for r in speed_runs))

    results = {}
    for use_vel in [v == "vel" for v in args.variants]:
        cfg = base.clone(use_velocity=use_vel)
        tag = "有速度输入" if use_vel else "无速度输入"
        print(f"\n=== {tag} ===")
        model, vloss = train_model(train_runs, val_runs, cfg, device)
        print(f"  最佳验证损失 {vloss:.4f}")
        rows = []
        for run in speed_runs:
            p_mean, _ = predict_run(model, run, cfg, device)
            hs_err = p_mean[0] - run.tgt_hs
            tp_err = p_mean[1] - run.tgt_tp
            d_err = _ang_err(_dir_deg(p_mean[2:4]), run.tgt_dir_deg)
            rows.append((run.name, hs_err, tp_err, d_err, p_mean[0], p_mean[1], _dir_deg(p_mean[2:4])))
            print(f"  {run.name:>26}: Hs={p_mean[0]:.2f}({hs_err:+.2f})  "
                  f"Tp={p_mean[1]:.2f}({tp_err:+.2f}s)  方向={_dir_deg(p_mean[2:4]):+.1f}°({d_err:+.1f}°)")
        results[tag] = rows

    print("\n=== 汇总（MAE）===")
    print(f"{'模型':<12}{'Hs MAE':>9}{'Tp MAE':>9}{'方向 MAE':>11}")
    for tag, rows in results.items():
        hs = np.mean([abs(r[1]) for r in rows])
        tp = np.mean([abs(r[2]) for r in rows])
        dd = np.mean([abs(r[3]) for r in rows])
        print(f"{tag:<12}{hs:>9.3f}{tp:>9.3f}{dd:>11.1f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
