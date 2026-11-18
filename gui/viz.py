"""结果可视化（matplotlib）。"""

from __future__ import annotations

import json
from pathlib import Path

import netCDF4 as nc
import numpy as np
import matplotlib
from matplotlib.figure import Figure

# 让 matplotlib 能渲染中文标签（本机有文鼎/AR 系列中文字体）
matplotlib.rcParams["font.sans-serif"] = ["AR PL UMing CN", "AR PL UKai CN", "DejaVu Sans"]
matplotlib.rcParams["axes.unicode_minus"] = False


def _load_region(path: str | Path, near: float, far: float, axis: str):
    """按前向距离选区域，返回 (z, fwd, lat)，z 为 (count, 前向, 横向) 的米。"""
    with nc.Dataset(str(path)) as ds:
        X = np.array(ds.variables["X_grid"][:]) / 1000.0
        Y = np.array(ds.variables["Y_grid"][:]) / 1000.0
        Z = np.array(ds.variables["Z"][:]) / 1000.0
    if axis == "truth":
        fwd = X[0, :]
        lat = Y[:, 0]
        sel = (fwd >= near) & (fwd <= far)
        z = Z[:, :, sel]
        z = np.transpose(z, (0, 2, 1))
    else:
        fwd = -Y[:, 0]
        lat = X[0, :]
        sel = (fwd >= near) & (fwd <= far)
        z = Z[:, sel, :]
    return z, fwd[sel], lat


def _downsample_2d(m, f):
    n0, n1 = m.shape
    n0c, n1c = (n0 // f) * f, (n1 // f) * f
    return m[:n0c, :n1c].reshape(n0c // f, f, n1c // f, f).mean(axis=(1, 3))


def _downsample_1d(v, f):
    v = np.asarray(v, dtype=float)
    n = (len(v) // f) * f
    return v[:n].reshape(n // f, f).mean(axis=1)


def surface_figure(truth_nc: str | Path, recon_nc: str | Path,
                   near: float = 15.0, far: float = 35.0, fig: Figure | None = None) -> Figure:
    """真值与重建的波面并排（各取某一帧，降采样到 ≤64x64）。"""
    zt, fwdt, latt = _load_region(truth_nc, near, far, "truth")
    zr, fwdr, latr = _load_region(recon_nc, near, far, "wass")

    fig = fig or Figure(figsize=(10, 4.2), dpi=100)
    for idx, (z, fwd, lat, title) in enumerate(
        [(zt, fwdt, latt, "真值"), (zr, fwdr, latr, "重建")]
    ):
        frame = z[min(z.shape[0] // 2, z.shape[0] - 1)]
        f = max(1, int(np.ceil(max(frame.shape) / 64)))
        frame = _downsample_2d(frame, f)
        fwd_ds = _downsample_1d(fwd, f)
        lat_ds = _downsample_1d(lat, f)
        ll, ff = np.meshgrid(lat_ds, fwd_ds)
        ax = fig.add_subplot(1, 2, idx + 1, projection="3d")
        ax.plot_surface(ll, ff, frame, cmap="viridis", linewidth=0, antialiased=True)
        ax.set_title(title)
        ax.set_xlabel("横向 (m)")
        ax.set_ylabel("前向 (m)")
        ax.set_zlabel("高度 (m)")
    fig.tight_layout()
    return fig


def _temporal_psd(z: np.ndarray, dt: float):
    """对波面逐点做时序 FFT 后空间平均，返回 (f, S)。"""
    count = z.shape[0]
    flat = z.reshape(count, -1) - z.reshape(count, -1).mean(axis=0, keepdims=True)
    win = np.hanning(count)[:, None]
    spec = np.abs(np.fft.rfft(flat * win, axis=0)) ** 2
    psd = spec.mean(axis=1)
    f = np.fft.rfftfreq(count, d=dt)
    # 单边谱密度归一化（与 stats.py 近似）
    norm = (win[:, 0] ** 2).sum() * (1.0 / dt)
    psd = psd * 2.0 / max(norm, 1e-12)
    psd[0] /= 2.0
    return f, psd


def spectrum_figure(stats_json: str | Path, recon_nc: str | Path, dt: float,
                    fig: Figure | None = None) -> Figure:
    """真值一维谱（来自 stats.json）与重建一维谱对比。"""
    s = json.loads(Path(stats_json).read_text(encoding="utf-8"))
    f_truth = np.array(s["spectrum_1d"]["f_hz"])
    S_truth = np.array(s["spectrum_1d"]["S_m2_per_hz"])

    with nc.Dataset(str(recon_nc)) as ds:
        z = np.array(ds.variables["Z"][:]) / 1000.0
    f_recon, S_recon = _temporal_psd(z, dt)

    fig = fig or Figure(figsize=(7, 4), dpi=100)
    ax = fig.add_subplot(111)
    ax.plot(f_truth, S_truth, label="真值", lw=1.5)
    ax.plot(f_recon, S_recon, label="重建", lw=1.5)
    ax.set_xlabel("频率 (Hz)")
    ax.set_ylabel("谱密度 S(f) (m²/Hz)")
    ax.set_title("一维频谱对比")
    ax.legend()
    ax.grid(True, alpha=0.3)
    fig.tight_layout()
    return fig
