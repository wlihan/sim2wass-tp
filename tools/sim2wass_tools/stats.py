"""从真值波面计算波浪统计量。

按 WASS 的惯例，用零阶谱矩定义有效波高：Hs = 4·sqrt(m0)。

同时给出**带限 Hs**：先把波面在空间波数域做带通，再算一次 Hs。
原因是 WASS 重建存在波长下限（由基线、距离与网格共同决定），
拿全谱真值去对比重建结果会显得重建很差，那是波段不匹配而不是算法问题。
对比时应当用带限的那一个。
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np


def _bandpass_spatial(z: np.ndarray, dx: float, dy: float, kmin: float, kmax: float) -> np.ndarray:
    """对 (count, Ny, Nx) 的波面逐帧做空间带通，返回同样形状的数据。"""
    count, ny, nx = z.shape
    kx = 2.0 * np.pi * np.fft.fftfreq(nx, d=dx)
    ky = 2.0 * np.pi * np.fft.fftfreq(ny, d=dy)
    kxx, kyy = np.meshgrid(kx, ky)
    kk = np.sqrt(kxx ** 2 + kyy ** 2)
    mask = ((kk >= kmin) & (kk <= kmax)).astype(np.float64)

    # 去均值再变换，避免直流分量泄漏
    zz = z - z.mean(axis=(1, 2), keepdims=True)
    spec = np.fft.fft2(zz, axes=(1, 2))
    out = np.fft.ifft2(spec * mask[None, :, :], axes=(1, 2)).real
    return out


def _temporal_spectrum(z: np.ndarray, dt: float, nperseg: int | None = None):
    """在网格点上平均的时序功率谱。返回 (f, S)。"""
    count = z.shape[0]
    n = nperseg or min(count, 64)
    n = max(8, min(n, count))

    freqs = np.fft.rfftfreq(n, d=dt)
    acc = np.zeros_like(freqs)
    win = np.hanning(n)
    win_norm = (win ** 2).sum()

    # 逐点做短时平均，得到空间平均的一维谱
    flat = z.reshape(count, -1)
    nseg = max(1, count // n)
    for s in range(nseg):
        seg = flat[s * n:(s + 1) * n, :]
        if seg.shape[0] < n:
            break
        seg = seg - seg.mean(axis=0, keepdims=True)
        spec = np.fft.rfft(seg * win[:, None], axis=0)
        acc += (np.abs(spec) ** 2).mean(axis=1)
    acc /= max(1, nseg)
    # 单边谱密度：乘以 2（除直流）并归一化窗
    psd = acc * 2.0 / (win_norm * (1.0 / dt))
    psd[0] /= 2.0
    return freqs, psd


def compute_stats(run_dir: Path, manifest: dict | None = None) -> dict:
    run_dir = Path(run_dir)
    truth_dir = run_dir / "truth"
    grid = json.loads((truth_dir / "grid.json").read_text(encoding="utf-8"))

    if manifest is None:
        manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))

    nx, ny, count = grid["nx"], grid["ny"], grid["count"]
    dt = float(manifest["dt_s"])
    dx = float(grid["dx_m"])
    dy = float(grid["dy_m"])

    z = np.fromfile(truth_dir / "Z_meters.bin", dtype="<f4").reshape(count, ny, nx).astype(np.float64)

    # ---- 全谱 ----
    m0_full = float(np.var(z))
    hs_full = 4.0 * np.sqrt(m0_full)

    # ---- 带限：默认用网格自身的可分辨极限 ----
    k_nyq = np.pi / max(dx, dy)                     # Nyquist
    k_min = 2.0 * np.pi / (max(nx * dx, ny * dy))   # 网格尺度下限
    z_band = _bandpass_spatial(z, dx, dy, k_min, k_nyq)
    m0_band = float(np.var(z_band))
    hs_band = 4.0 * np.sqrt(m0_band)

    # ---- 一维谱 ----
    f, S = _temporal_spectrum(z, dt)
    df = f[1] - f[0] if len(f) > 1 else 0.0
    m0_spec = float(np.sum(S) * df)
    m2_spec = float(np.sum(S * f ** 2) * df) if len(f) > 1 else 0.0
    hs_spec = 4.0 * np.sqrt(max(m0_spec, 0.0))
    tp = float(1.0 / f[1:][np.argmax(S[1:])]) if len(f) > 2 else 0.0
    tz = float(np.sqrt(m0_spec / m2_spec)) if m2_spec > 0 else 0.0

    stats = {
        "source": "sim2wass truth grid (Crest height queries)",
        "grid": {
            "nx": nx, "ny": ny, "count": count,
            "dx_m": dx, "dy_m": dy,
            "area_size_x_m": grid["area_size_x_m"],
            "area_size_y_m": grid["area_size_y_m"],
            "center_forward_m": grid["center_forward_m"],
        },
        "dt_s": dt,
        "hs_full_m": hs_full,
        "hs_from_temporal_spectrum_m": hs_spec,
        "hs_band_limited_m": hs_band,
        "band_limited": {
            "k_min_rad_per_m": k_min,
            "k_max_rad_per_m": k_nyq,
            "min_wavelength_m": 2.0 * np.pi / k_nyq,
            "max_wavelength_m": 2.0 * np.pi / k_min,
            "note": "默认按真值网格自身的可分辨极限取带；"
                    "与 WASS 重建对比时应改用重建的波长下限",
        },
        "tp_s": tp,
        "tz_s": tz,
        "spectrum_1d": {
            "f_hz": f.tolist(),
            "S_m2_per_hz": S.tolist(),
            "m0_m2": m0_spec,
            "m2_m2_per_s4": m2_spec,
        },
    }
    return stats


def write_stats(run_dir: Path) -> Path:
    run_dir = Path(run_dir)
    s = compute_stats(run_dir)
    out = run_dir / "truth" / "stats.json"
    out.write_text(json.dumps(s, indent=2, ensure_ascii=False), encoding="utf-8")
    return out
