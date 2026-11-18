"""有效波高（Hs）标注 —— 复刻论文 B 的 2.2 节。

两种互补方法（论文 3.3 取二者平均作为最终标签）：
  1) 时域过零法  Eq.7   Hs = (1/Ns)*sum(最大的 1/3 个波高)，Ns = floor(N/3)
  2) 频域谱矩法  Eq.8-9 m0 = int S(f) df，Hs = 4*sqrt(m0)

另外提供从 Crest 真值波面网格直接算 Hs 的入口（空间统计），
用于和上面两种时序方法交叉核对。
"""

from __future__ import annotations

import numpy as np
from scipy.signal import welch


def detrend(x: np.ndarray) -> np.ndarray:
    """去均值 + 去线性趋势。

    浮标/船体记录里常含缓慢漂移与恒定吃水（sim2wass 的 heave 均值约 0.56 m），
    不剔除会破坏过零判据、并在频谱上造成巨大的零频泄漏。
    """
    x = np.asarray(x, dtype=np.float64)
    n = x.size
    if n < 2:
        return x - x.mean() if n else x
    t = np.arange(n, dtype=np.float64)
    b, a = np.polyfit(t, x, 1)
    return x - (a + b * t)


def zero_crossing_hs(heave: np.ndarray, fs: float) -> dict:
    """上跨零点法算有效波高（论文 Eq.7）。"""
    s = detrend(heave)
    out = {"hs": 0.0, "n_waves": 0, "n_selected": 0, "tz": 0.0}
    if s.size < 8 or fs <= 0:
        return out

    up = np.where((s[:-1] <= 0.0) & (s[1:] > 0.0))[0]
    if up.size < 2:
        return out

    n_waves = up.size - 1
    heights = np.empty(n_waves)
    for w in range(n_waves):
        seg = s[up[w]: up[w + 1] + 1]
        heights[w] = seg.max() - seg.min()      # 波峰 - 波谷

    order = np.sort(heights)[::-1]              # 从大到小
    ns = max(1, n_waves // 3)                   # Ns = floor(N/3)
    out["hs"] = float(order[:ns].mean())
    out["n_waves"] = int(n_waves)
    out["n_selected"] = int(ns)
    out["tz"] = float(n_waves / (up[-1] - up[0]) / fs) if up[-1] > up[0] else 0.0
    return out


def spectral_hs(heave: np.ndarray, fs: float, nperseg: int | None = None) -> dict:
    """Welch 谱 + 零阶谱矩算有效波高（论文 Eq.8-9）。"""
    s = detrend(heave)
    out = {"hs": 0.0, "m0": 0.0, "tp": 0.0}
    if s.size < 16 or fs <= 0:
        return out

    if nperseg is None:
        nperseg = int(2 ** np.floor(np.log2(min(s.size, 256))))
    nperseg = int(max(8, min(nperseg, s.size)))

    f, psd = welch(s, fs=fs, window="hann", nperseg=nperseg,
                   noverlap=nperseg // 2, detrend=False, scaling="density")
    df = f[1] - f[0] if f.size > 1 else 0.0
    m0 = float(np.sum(psd) * df)
    out["m0"] = m0
    out["hs"] = 4.0 * np.sqrt(max(m0, 0.0))        # Eq.9
    if f.size > 2:
        out["tp"] = float(1.0 / f[1:][np.argmax(psd[1:])])
    return out


def combine_hs(heave: np.ndarray, fs: float) -> dict:
    """论文 3.3：时域与频域两种方法取平均。"""
    td = zero_crossing_hs(heave, fs)
    fd = spectral_hs(heave, fs)
    return {
        "hs": 0.5 * (td["hs"] + fd["hs"]),
        "hs_time": td["hs"],
        "hs_spec": fd["hs"],
        "discrepancy": abs(td["hs"] - fd["hs"]),
        "tz": td["tz"],
        "tp": fd["tp"],
        "m0": fd["m0"],
        "n_waves": td["n_waves"],
    }


def grid_hs(z: np.ndarray) -> float:
    """空间波面的有效波高：Hs = 4*sqrt(var(z))。z 形状 (count, Ny, Nx)，单位米。"""
    z = np.asarray(z, dtype=np.float64)
    return float(4.0 * np.sqrt(np.var(z)))


def buoy_hs_from_grid(z: np.ndarray, dt: float, method: str = "combine",
                      max_points: int = 400) -> dict:
    """把真值网格当成一片虚拟浮标阵列，逐点算 Hs 后取中位数。

    注意：sim2wass 的真值网格定义在船体水平坐标系里，船在前进，
    所以网格点是随船移动的探针，不是固定的欧拉测点——
    做短时统计可以，做严格波谱分析时要换成固定世界点。
    """
    z = np.asarray(z, dtype=np.float64)
    count, ny, nx = z.shape
    flat = z.reshape(count, -1)
    if flat.shape[1] > max_points:
        idx = np.linspace(0, flat.shape[1] - 1, max_points).astype(int)
        flat = flat[:, idx]

    hs_list = []
    for k in range(flat.shape[1]):
        if method == "time":
            hs_list.append(zero_crossing_hs(flat[:, k], 1.0 / dt)["hs"])
        elif method == "spec":
            hs_list.append(spectral_hs(flat[:, k], 1.0 / dt)["hs"])
        else:
            hs_list.append(combine_hs(flat[:, k], 1.0 / dt)["hs"])
    hs = np.array([h for h in hs_list if h > 0])
    if hs.size == 0:
        return {"hs": 0.0, "n": 0, "median": 0.0, "mean": 0.0, "std": 0.0}
    return {
        "hs": float(np.median(hs)),
        "median": float(np.median(hs)),
        "mean": float(hs.mean()),
        "std": float(hs.std()),
        "n": int(hs.size),
    }
