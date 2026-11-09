"""论文 2.4 节：滑动窗口推理（Eq.25）。

把一段连续数据流切成重叠窗口，每个窗口单独预测，再把覆盖同一帧的估计
按权重合并，得到逐帧连续的 Hs 序列。
"""

from __future__ import annotations

import numpy as np
import torch

from .config import ViAtConfig


def _weights(T: int, mode: str) -> np.ndarray:
    if mode == "triangular":
        idx = np.arange(T, dtype=np.float64)
        return 1.0 - 0.9 * np.abs(idx - (T - 1) / 2.0) / ((T - 1) / 2.0 + 1e-9)
    if mode == "exponential":
        return np.exp(np.linspace(-1.0, 0.0, T))
    return np.ones(T)


@torch.no_grad()
def sliding_window_predict(model, frames: np.ndarray, attitudes: np.ndarray,
                           cfg: ViAtConfig, device=None) -> np.ndarray:
    """frames [N,3,S,S] uint8 或 float、attitudes [N,3]；返回逐帧估计 [N]。"""
    device = device or next(model.parameters()).device
    model.eval()
    T, S = cfg.sequence_length, max(1, cfg.slide_stride)
    n = min(len(frames), len(attitudes))

    f = frames.astype(np.float32)
    if f.max() > 1.5:
        f = f / 255.0

    starts = list(range(0, n - T + 1, S))
    if not starts:
        raise ValueError("帧数少于窗口长度，无法推理。")

    xb = np.stack([f[s:s + T] for s in starts])
    ab = np.stack([attitudes[s:s + T] for s in starts])
    x = torch.from_numpy(xb).to(device)
    a = torch.from_numpy(np.ascontiguousarray(ab)).float().to(device)
    preds = model(x, a).cpu().numpy()                       # [num_windows, 4]

    accum = np.zeros((n, preds.shape[1]))
    wsum = np.zeros(n)
    for wi, s in enumerate(starts):
        w = _weights(T, cfg.slide_weighting)
        accum[s:s + T] += preds[wi][None, :] * w[:, None]
        wsum[s:s + T] += w
    wsum[wsum == 0] = 1.0
    return accum / wsum[:, None]
