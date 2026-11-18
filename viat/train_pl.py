"""PyTorch Lightning 版训练（替代 viat/train.py 里手写的 epoch 循环）。

损失、优化器、K 折逻辑与 train.py 一致，但循环、checkpoint、早停、日志
全部交给 Lightning，不再自己写 for epoch / 手动保存最佳权重。
"""

from __future__ import annotations

import numpy as np
import pytorch_lightning as pl
import torch
from torch.utils.data import DataLoader

from . import metrics as M
from .config import ViAtConfig
from .dataset import WindowDataset, build_windows
from .model import ViAt, count_parameters
from .train import (
    FoldResult, TrainResult, _make_loader, multitask_loss, predict, pick_device,
)


class ViAtLightning(pl.LightningModule):
    """把 ViAt 包成 LightningModule：只写各 step，其余交给 Lightning。"""

    def __init__(self, cfg: ViAtConfig):
        super().__init__()
        self.cfg = cfg
        self.model = ViAt(cfg)
        self._vt, self._vp, self._vr = [], [], []

    def forward(self, images, attitudes):
        return self.model(images, attitudes)

    def training_step(self, batch, _):
        x, a, y, _ = batch
        loss = multitask_loss(
            self(x, a), y, self.cfg.loss_weights, self.cfg.tp_loss)
        self.log("train_loss", loss, batch_size=x.size(0))
        return loss

    def validation_step(self, batch, _):
        x, a, y, r = batch
        out = self(x, a)
        self._vt.append(y.detach().cpu())
        self._vp.append(out.detach().cpu())
        self._vr.append(r.detach().cpu())
        self.log(
            "val_loss",
            multitask_loss(out, y, self.cfg.loss_weights, self.cfg.tp_loss),
            batch_size=x.size(0),
        )

    def on_validation_epoch_end(self):
        if self._vt:
            t = torch.cat(self._vt).numpy().reshape(-1)
            p = torch.cat(self._vp).numpy().reshape(-1)
            r = torch.cat(self._vr).numpy().reshape(-1)
            b = M.evaluate_by_sea_state(t, p, r)
            self.log("val_r2", b["r2"], prog_bar=True)
            self.log("val_mae", b["mae"], prog_bar=True)
        self._vt, self._vp, self._vr = [], [], []

    def configure_optimizers(self):
        opt = torch.optim.AdamW(self.parameters(), lr=self.cfg.lr,
                                weight_decay=self.cfg.weight_decay)
        sch = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(1, self.cfg.epochs))
        return {"optimizer": opt, "lr_scheduler": sch}


def train_and_eval_lightning(runs, cfg: ViAtConfig, verbose: bool = True,
                             folds_override: int | None = None) -> TrainResult:
    """与 train.train_and_eval 相同的接口与折划分，但用 Lightning 跑。"""
    windows = build_windows(runs, cfg)
    n_runs = len(runs)
    k = folds_override if folds_override is not None else (cfg.k_folds or n_runs)
    k = max(2, min(k, n_runs)) if n_runs >= 2 else 1

    run_ids = np.array([w.run_idx for w in windows])
    order = list(np.argsort([runs[i].label for i in range(n_runs)]))
    bucket = {rid: (order.index(rid) % k) for rid in range(n_runs)}

    result = TrainResult(device=str(pick_device()))
    if verbose:
        print(f"[Lightning] 海况 {n_runs}｜窗口 {len(windows)}｜{k} 折｜"
              f"T={cfg.sequence_length} 图 {cfg.image_size}^2｜标签 {cfg.label_mode}")

    for fold in range(k):
        test_mask = np.array([bucket[int(r)] == fold for r in run_ids])
        test_idx = np.where(test_mask)[0]
        train_idx = np.where(~test_mask)[0]
        if test_idx.size == 0 or train_idx.size == 0:
            continue

        # 从训练海里再切一块验证集（按海况）
        train_runs_in = sorted({int(run_ids[i]) for i in train_idx})
        if len(train_runs_in) >= 2:
            n_val = max(1, round(len(train_runs_in) * 0.25))
            step = max(1, len(train_runs_in) // n_val)
            val_runs = set(train_runs_in[::step][:n_val])
            fit_idx = np.array([i for i in train_idx if int(run_ids[i]) not in val_runs])
            val_idx = np.array([i for i in train_idx if int(run_ids[i]) in val_runs])
        else:
            fit_idx, val_idx = train_idx, np.array([], dtype=int)

        lit = ViAtLightning(cfg)
        result.param_count = count_parameters(lit.model)
        callbacks = []
        if val_idx.size:
            callbacks.append(pl.callbacks.ModelCheckpoint(
                monitor="val_r2", mode="max", save_top_k=1, filename=f"fold{fold}-best"))
            if cfg.early_stop_patience:
                callbacks.append(pl.callbacks.EarlyStopping(
                    monitor="val_r2", mode="max", patience=cfg.early_stop_patience))

        trainer = pl.Trainer(
            max_epochs=cfg.epochs, accelerator="auto", devices=1,
            logger=False, enable_progress_bar=False, enable_model_summary=False,
            callbacks=callbacks, deterministic=False,
        )
        trainer.fit(
            lit,
            train_dataloaders=_make_loader(runs, windows, cfg, True, fit_idx),
            val_dataloaders=(_make_loader(runs, windows, cfg, False, val_idx)
                             if val_idx.size else None),
        )

        # 用验证集最好的那份权重做测试
        best = lit
        if val_idx.size and trainer.checkpoint_callback.best_model_path:
            best = ViAtLightning.load_from_checkpoint(
                trainer.checkpoint_callback.best_model_path, cfg=cfg)

        test_ds = WindowDataset(runs, [windows[i] for i in test_idx], cfg)
        tt, tp, tr = predict(best.model, test_ds, trainer.strategy.root_device)
        best_epoch = int(trainer.current_epoch) + 1
        result.folds.append(FoldResult(
            fold=fold, test_runs=sorted({int(x) for x in tr}), best_epoch=best_epoch,
            val_r2=float("nan"), truth=tt, pred=tp, run_ids=tr))
        result.model = best.model
        if verbose:
            names = [runs[i].name for i in sorted({int(x) for x in tr})]
            print(f"  -> 折{fold} 测试: {M.format_metrics(M.evaluate(tt, tp))}（{names}）")

    return result
