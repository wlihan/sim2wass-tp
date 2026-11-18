"""论文 Stage IV：训练与评估。

损失 MSE(Eq.26)；按海况（run）分组做 K 折，避免同一片浪同时进训练和测试；
默认用验证集 R2 选最佳轮次，并支持早停。
"""

from __future__ import annotations

import copy
import random
from dataclasses import dataclass, field

import numpy as np
import torch
import torch.nn as nn
from torch.utils.data import DataLoader

from . import metrics as M
from .config import ViAtConfig
from .dataset import WindowDataset, build_windows
from .model import ViAt, count_parameters

# 多任务归一化尺度（让 Hs/Tp/方向三项损失量级相当）
HS_SCALE = 2.5
TP_SCALE = 2.0


def multitask_loss(pred: torch.Tensor, target: torch.Tensor,
                   weights=(1.0, 1.0, 1.0), tp_loss: str = "mse") -> torch.Tensor:
    """pred/target: [B,4] = [Hs, Tp, sin(dir), cos(dir)]。"""
    l_hs = nn.functional.mse_loss(pred[:, 0] / HS_SCALE, target[:, 0] / HS_SCALE)
    if tp_loss == "log_huber":
        l_tp = nn.functional.huber_loss(
            torch.log(pred[:, 1].clamp_min(0.1)),
            torch.log(target[:, 1].clamp_min(0.1)),
            delta=0.1,
        )
    else:
        l_tp = nn.functional.mse_loss(pred[:, 1] / TP_SCALE, target[:, 1] / TP_SCALE)
    l_dir = nn.functional.mse_loss(pred[:, 2:4], target[:, 2:4])
    return weights[0] * l_hs + weights[1] * l_tp + weights[2] * l_dir


def pick_device() -> torch.device:
    if torch.cuda.is_available():
        torch.backends.cuda.matmul.allow_tf32 = True
        torch.backends.cudnn.allow_tf32 = True
        torch.backends.cudnn.benchmark = True
        torch.set_float32_matmul_precision("high")
        return torch.device("cuda")
    mps = getattr(torch.backends, "mps", None)
    if mps is not None and mps.is_available():
        return torch.device("mps")
    return torch.device("cpu")


def seed_everything(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def amp_context(cfg: ViAtConfig, device: torch.device):
    dtype = torch.float16 if getattr(cfg, "amp_dtype", "bf16") == "fp16" else torch.bfloat16
    enabled = bool(getattr(cfg, "use_amp", False)) and device.type == "cuda"
    return torch.autocast(device_type=device.type, dtype=dtype, enabled=enabled)


def loader_kwargs(cfg: ViAtConfig, device: torch.device, shuffle: bool) -> dict:
    workers = int(getattr(cfg, "num_workers", 0))
    kwargs = {
        "batch_size": cfg.batch_size,
        "shuffle": shuffle,
        "num_workers": workers,
        "pin_memory": bool(getattr(cfg, "pin_memory", True)) and device.type == "cuda",
    }
    if workers > 0:
        kwargs["persistent_workers"] = bool(getattr(cfg, "persistent_workers", True))
        kwargs["prefetch_factor"] = int(getattr(cfg, "prefetch_factor", 2))
    return kwargs


def _run_epoch(model, loader, optimizer, device, train: bool):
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
                nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                optimizer.step()
        total += float(loss.detach()) * x.size(0)
        n += x.size(0)
    return total / max(1, n)


@torch.no_grad()
def predict(model, dataset, device, batch_size: int = 16):
    model.eval()
    kwargs = loader_kwargs(model.cfg, device, False)
    kwargs["batch_size"] = batch_size
    loader = DataLoader(dataset, **kwargs)
    truths, preds, rids = [], [], []
    for x, a, y, r in loader:
        with amp_context(model.cfg, device):
            out = model(x.to(device), a.to(device)).float().cpu().numpy()
        truths.append(y.numpy())
        preds.append(out)
        rids.append(r.numpy().reshape(-1))
    return (np.concatenate(truths), np.concatenate(preds), np.concatenate(rids))


@dataclass
class FoldResult:
    fold: int
    test_runs: list
    best_epoch: int
    val_r2: float
    val_loss: float = float("nan")
    truth: np.ndarray = field(default_factory=lambda: np.array([]))
    pred: np.ndarray = field(default_factory=lambda: np.array([]))
    run_ids: np.ndarray = field(default_factory=lambda: np.array([]))


@dataclass
class TrainResult:
    folds: list = field(default_factory=list)
    history: list = field(default_factory=list)
    param_count: int = 0
    device: str = ""
    model: object = None

    def merged(self):
        t = np.concatenate([f.truth for f in self.folds])
        p = np.concatenate([f.pred for f in self.folds])
        r = np.concatenate([f.run_ids for f in self.folds])
        return t, p, r


def _make_loader(runs, windows, cfg, shuffle, indices=None):
    if indices is not None:
        windows = [windows[i] for i in indices]
    ds = WindowDataset(runs, windows, cfg)
    device = pick_device()
    return DataLoader(ds, **loader_kwargs(cfg, device, shuffle))


def train_and_eval(runs, cfg: ViAtConfig, verbose: bool = True,
                   folds_override: int | None = None) -> TrainResult:
    """按海况做 K 折交叉验证训练 + 评估。"""
    device = pick_device()
    seed_everything(cfg.seed)
    windows = build_windows(runs, cfg)
    n_runs = len(runs)
    k = folds_override if folds_override is not None else (cfg.k_folds or n_runs)
    k = max(2, min(k, n_runs)) if n_runs >= 2 else 1

    run_ids = np.array([w.run_idx for w in windows])
    order = list(np.argsort([runs[i].tgt_hs for i in range(n_runs)]))   # 按浪高排序后轮转
    bucket = {rid: (order.index(rid) % k) for rid in range(n_runs)}

    result = TrainResult(device=str(device))
    if verbose:
        print(f"设备 {device}｜海况 {n_runs}｜窗口 {len(windows)}｜{k} 折｜"
              f"T={cfg.sequence_length} 图 {cfg.image_size}^2｜标签模式 {cfg.label_mode}")

    for fold in range(k):
        test_mask = np.array([bucket[int(r)] == fold for r in run_ids])
        test_idx = np.where(test_mask)[0]
        train_idx = np.where(~test_mask)[0]
        if test_idx.size == 0 or train_idx.size == 0:
            continue

        train_runs_in = sorted({int(run_ids[i]) for i in train_idx})
        if len(train_runs_in) >= 2:
            n_val = max(1, round(len(train_runs_in) * 0.25))
            step = max(1, len(train_runs_in) // n_val)
            val_runs = set(train_runs_in[::step][:n_val])
            fit_idx = np.array([i for i in train_idx if int(run_ids[i]) not in val_runs])
            val_idx = np.array([i for i in train_idx if int(run_ids[i]) in val_runs])
        else:
            fit_idx, val_idx = train_idx, np.array([], dtype=int)

        model = ViAt(cfg).to(device)
        result.param_count = count_parameters(model)
        opt = torch.optim.AdamW(model.parameters(), lr=cfg.lr, weight_decay=cfg.weight_decay)
        sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(1, cfg.epochs))
        fit_loader = _make_loader(runs, windows, cfg, True, fit_idx)

        best_score, best_state, best_epoch, since_best = -np.inf, None, 0, 0
        for epoch in range(1, cfg.epochs + 1):
            loss = _run_epoch(model, fit_loader, opt, device, train=True)
            sched.step()
            score, val_msg = -np.inf, ""
            if val_idx.size:
                vds = WindowDataset(runs, [windows[i] for i in val_idx], cfg)
                vtrue, vpred, vrid = predict(model, vds, device)
                vloss = float(np.mean(
                    ((vpred[:, 0] - vtrue[:, 0]) / HS_SCALE) ** 2
                    + ((vpred[:, 1] - vtrue[:, 1]) / TP_SCALE) ** 2
                    + (vpred[:, 2] - vtrue[:, 2]) ** 2
                    + (vpred[:, 3] - vtrue[:, 3]) ** 2))
                score = -vloss
                val_msg = f"  val_loss={vloss:.4f}"
            else:
                score = -loss
            if score > best_score:
                best_score, best_epoch, since_best = score, epoch, 0
                best_state = copy.deepcopy(model.state_dict())
            else:
                since_best += 1
            if verbose:
                print(f"  折{fold} epoch{epoch:3d}: loss={loss:.5f}{val_msg}")
            if cfg.early_stop_patience and val_idx.size and since_best >= cfg.early_stop_patience:
                if verbose:
                    print(f"  折{fold} 早停（验证连续 {since_best} 轮无改善），"
                          f"采用第 {best_epoch} 轮")
                break

        if best_state is not None:
            model.load_state_dict(best_state)

        test_ds = WindowDataset(runs, [windows[i] for i in test_idx], cfg)
        tt, tp, tr = predict(model, test_ds, device)
        fr = FoldResult(fold=fold, test_runs=sorted({int(x) for x in tr}),
                        best_epoch=best_epoch,
                        val_r2=float("nan"),
                        val_loss=float(-best_score) if val_idx.size else float("nan"),
                        truth=tt, pred=tp, run_ids=tr)
        result.folds.append(fr)
        result.model = model
        if verbose:
            names = [runs[i].name for i in fr.test_runs]
            print(f"  -> 折{fold} 测试: {M.format_multi(M.evaluate_multi(tt, tp))}"
                  f"  （测试海况 {names}）")

    return result
