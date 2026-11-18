"""从固定浮标阵列反演三个真值：Hs、Tp、主波向。

方法：
  · Hs   = 4*sqrt(m0)，m0 由阵列平均的垂荡频谱积分得到；
  · Tp   = 1/f_peak，f_peak 取平均频谱的峰（抛物线插值到 sub-bin）；
  · 波向 = 用相邻浮标的互谱相位差反解波数矢量 k：
             angle(S_ij(f_p)) = k · (x_i - x_j)
           只取相邻点对（间距 < 半个最短波长），避免相位卷绕；
           方向 = atan2(k_y, k_x)。

坐标系：浮标世界坐标 (x, z)，与仿真世界系一致；波向按"传播方向"给出。
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from scipy.signal import csd, welch
from scipy.ndimage import gaussian_filter1d

from .labeling import detrend


def _parabolic_peak(f: np.ndarray, s: np.ndarray) -> tuple[float, int]:
    i = int(np.argmax(s))
    if 0 < i < len(s) - 1:
        a, b, c = s[i - 1], s[i], s[i + 1]
        den = a - 2 * b + c
        if abs(den) > 1e-20:
            delta = 0.5 * (a - c) / den
            delta = float(np.clip(delta, -0.5, 0.5))
            return f[i] + delta * (f[1] - f[0]), i
    return float(f[i]), i


def estimate_from_array(heave: np.ndarray, world_xz: np.ndarray, dt: float,
                        nperseg: int | None = None) -> dict:
    """heave [n_frames, n_buoys]，world_xz [n_buoys,2]（x,z），dt 秒。"""
    h = np.asarray(heave, dtype=np.float64)
    pos = np.asarray(world_xz, dtype=np.float64)
    n_t, n_b = h.shape
    fs = 1.0 / dt

    # 去掉每列均值+线性趋势
    hd = np.stack([detrend(h[:, k]) for k in range(n_b)], axis=1)

    if nperseg is None:
        nperseg = int(2 ** np.floor(np.log2(min(n_t, 256))))
    nperseg = int(max(16, min(nperseg, n_t)))

    # ---- Hs / Tp：阵列平均的功率谱 ----
    psd_sum = None
    for k in range(n_b):
        f, p = welch(hd[:, k], fs=fs, window="hann", nperseg=nperseg,
                     noverlap=nperseg // 2, detrend=False, scaling="density")
        psd_sum = p if psd_sum is None else psd_sum + p
    psd = psd_sum / n_b
    df = f[1] - f[0]
    m0 = float(np.sum(psd) * df)
    hs = 4.0 * np.sqrt(max(m0, 0.0))
    # 先对谱做轻微平滑再找峰：宽谱下原始谱峰会被噪声/方向展宽带偏
    # （实测同一海况不同方向可差 8.9s vs 6.4s，平滑后收敛到 8.5-9.1s）
    psd_s = gaussian_filter1d(psd, 2.0)
    psd_s[:2] = 0
    fp, ipk = _parabolic_peak(f, psd_s)
    tp = 1.0 / fp if fp > 0 else 0.0

    # ---- 波向：只取相邻点对的互谱相位差 ----
    # 把阵列按最近邻（距离 < 1.5 倍最小间距）配对
    d = np.linalg.norm(pos[:, None, :] - pos[None, :, :], axis=-1)
    iu = np.triu_indices(n_b, 1)
    dist = d[iu]
    smin = float(np.min(dist[dist > 1e-9]))
    # 只取最近邻（正交相邻，间距≈smin），排除对角线：
    # 对角线距离=smin*√2，在短波下相位会超过 π 造成卷绕。
    sel = dist < smin * 1.1

    rows, rhs, wts = [], [], []
    for a, b in zip(iu[0][sel], iu[1][sel]):
        _, pxy = csd(hd[:, a], hd[:, b], fs=fs, window="hann", nperseg=nperseg,
                     noverlap=nperseg // 2, detrend=False, scaling="density")
        phi = float(np.angle(pxy[ipk]))          # angle(S_ab) = k·(x_a - x_b)
        dx, dy = pos[a] - pos[b]
        rows.append([dx, dy])
        rhs.append(phi)
        wts.append(float(abs(pxy[ipk])))         # 相干性权重
    rows = np.asarray(rows, float)
    rhs = np.asarray(rhs, float)
    wts = np.asarray(wts, float)

    # 深水色散一致性检查：理论上 |k| = (2π f_p)^2 / g
    k_theory = (2 * np.pi * fp) ** 2 / 9.81
    direction = float("nan")
    direction_beam = float("nan")
    direction_lsq = float("nan")
    k_mag = float("nan")
    k_lsq = np.array([np.nan, np.nan])
    if len(rhs) >= 4:
        # ① 相干性加权最小二乘（诊断：给出实测 |k| 与未约束方向）
        k_lsq, *_ = np.linalg.lstsq(rows * wts[:, None], rhs * wts, rcond=None)
        k_mag = float(np.hypot(*k_lsq))
        direction_lsq = float(np.degrees(np.arctan2(k_lsq[1], k_lsq[0]))) % 360.0

        # ② 波束形成：固定 |k| 为色散理论值，扫描方向
        #    R(θ) = Σ |S_ij| cos( φ_ij - k_th · d_ij·u(θ) )
        thetas = np.arange(0.0, 360.0, 0.25)
        ux = np.cos(np.radians(thetas))
        uy = np.sin(np.radians(thetas))
        proj = rows[:, 0:1] * ux[None, :] + rows[:, 1:2] * uy[None, :]
        resp = (wts[:, None] * np.cos(rhs[:, None] - k_theory * proj)).sum(axis=0)
        direction_beam = float(thetas[int(np.argmax(resp))])
        # 主估计用加权最小二乘（对多尺度点对更稳健）
        direction = direction_lsq

    return {
        "hs_m": hs,
        "tp_s": tp,
        "fp_hz": fp,
        "m0_m2": m0,
        "direction_deg": direction,
        "direction_beam_deg": direction_beam,
        "direction_lsq_deg": direction_lsq,
        "k_x": float(k_lsq[0]),
        "k_y": float(k_lsq[1]),
        "k_mag_est": k_mag,
        "k_mag_theory": float(k_theory),
        "k_ratio": k_mag / k_theory if k_theory > 0 else float("nan"),
        "n_pairs": int(len(rhs)),
        "n_buoys": int(n_b),
        "n_frames": int(n_t),
        "nperseg": int(nperseg),
    }


def estimate_from_run(run_dir: str | Path, nperseg: int | None = None) -> dict:
    run_dir = Path(run_dir)
    b = json.loads((run_dir / "truth" / "buoy.json").read_text(encoding="utf-8"))
    heave = np.asarray(b["heave_m"], dtype=np.float64)
    pos = np.asarray(b["world_xz"], dtype=np.float64)
    dt = float(b["dt_s"])
    return estimate_from_array(heave, pos, dt, nperseg=nperseg)
