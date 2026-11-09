"""Phase B 原型：把前视单目图像反投影成水平面鸟瞰图(BEV)，再做 2D 空间谱。

目的：检验"空间波长/波峰线朝向"能否在不依赖长时窗和多普勒修正的情况下，
      直接给出 Tp 与波向（差 180° 符号）。

坐标约定（Unity 世界系）：x 右、y 上、z 前。
相机矩阵 cam0_world 的列 = 右/上/前 轴，第 4 列 = 光心位置。
  u = cx + fx * xc/zc
  v = cy - fy * yc/zc      （v 向下增大）

用法：
  python -m viat.bev_spectrum <run_dir> [frame_index] [--save out.png]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np


def _load_camera(run: Path, frame: int):
    man = json.loads((run / "manifest.json").read_text())
    poses = json.loads((run / "metadata" / "poses.json").read_text())
    p = poses[frame]
    M = np.asarray(p["cam0_world"], dtype=np.float64)   # 4x4
    return man, M


def make_bev(img: np.ndarray, M: np.ndarray, man: dict,
             x_range=(-80.0, 80.0), z_range=(5.0, 200.0),
             cell=0.5, sea_level=0.0):
    """把图像重采样到水平面 (x,z) 网格，返回 (bev, mask, xs, zs)。"""
    fx, fy = man["fx"], man["fy"]
    cx, cy = man["cx"], man["cy"]
    H, W = img.shape[:2]

    R = M[:3, :3]
    C = M[:3, 3]
    right, up, fwd = R[:, 0], R[:, 1], R[:, 2]

    xs = np.arange(x_range[0], x_range[1] + 1e-9, cell)
    zs = np.arange(z_range[0], z_range[1] + 1e-9, cell)
    X, Z = np.meshgrid(xs, zs)

    P = np.stack([X, np.full_like(X, sea_level), Z], axis=-1)
    d = P - C[None, None, :]
    xc = d @ right
    yc = d @ up
    zc = d @ fwd

    with np.errstate(divide="ignore", invalid="ignore"):
        u = cx + fx * xc / zc
        v = cy - fy * yc / zc

    valid = (zc > 0.1) & (u >= 0) & (u < W - 1) & (v >= 0) & (v < H - 1)
    mapx = np.where(valid, u, 0).astype(np.float32)
    mapy = np.where(valid, v, 0).astype(np.float32)
    bev = cv2.remap(np.asarray(img, np.float32), mapx, mapy,
                    interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return bev, valid, xs, zs


def spatial_peak(bev: np.ndarray, mask: np.ndarray, xs: np.ndarray, zs: np.ndarray,
                 kmin_frac=0.02, kmax_frac=0.35):
    """在 BEV 上做 2D FFT，返回主波长、波峰线法向角（deg，mod 180）与相干度。"""
    a = np.asarray(bev, np.float64).copy()
    # 用有效区均值填补空洞，避免边界强边
    m = mask.astype(bool)
    if m.sum() < 100:
        return np.nan, np.nan, np.nan
    a[~m] = a[m].mean()
    a -= a.mean()
    a *= np.outer(np.hanning(a.shape[0]), np.hanning(a.shape[1]))

    F = np.fft.fftshift(np.fft.fft2(a))
    P = np.abs(F) ** 2
    ny, nx = a.shape
    dx = xs[1] - xs[0]
    dz = zs[1] - zs[0]
    kx = np.fft.fftshift(np.fft.fftfreq(nx, d=dx)) * 2 * np.pi
    kz = np.fft.fftshift(np.fft.fftfreq(ny, d=dz)) * 2 * np.pi
    KX, KZ = np.meshgrid(kx, kz)
    K = np.hypot(KX, KZ)

    kmin = 2 * np.pi / max(xs[-1] - xs[0], zs[-1] - zs[0]) * 2
    kmax = np.pi / dx * kmax_frac
    band = (K >= kmin) & (K <= kmax)
    if band.sum() < 10:
        return np.nan, np.nan, np.nan
    idx = np.argmax(np.where(band, P, 0))
    j, i = np.unravel_index(idx, P.shape)
    kxv, kzv = KX[j, i], KZ[j, i]
    lam = 2 * np.pi / max(np.hypot(kxv, kzv), 1e-12)
    ang = np.degrees(np.arctan2(kzv, kxv)) % 180.0
    # 主瓣能量占比
    coh = P[j, i] / P[band].sum()
    return lam, ang, coh


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="BEV + 2D 空间谱原型")
    p.add_argument("run")
    p.add_argument("frame", nargs="?", type=int, default=100)
    p.add_argument("--cell", type=float, default=0.5)
    p.add_argument("--save", default="")
    args = p.parse_args(argv)

    run = Path(args.run)
    man, M = _load_camera(run, args.frame)
    files = sorted((run / "input" / "cam0").glob("*.png"))
    img = cv2.imread(str(files[args.frame]), cv2.IMREAD_GRAYSCALE)
    bev, mask, xs, zs = make_bev(img, M, man, cell=args.cell)
    lam, ang, coh = spatial_peak(bev, mask, xs, zs)
    print(f"frame={args.frame}  有效像素 {mask.mean()*100:.1f}%")
    print(f"主波长 λ = {lam:.1f} m  -> Tp = {np.sqrt(2*np.pi*lam/9.81):.2f} s")
    print(f"波峰线法向角 = {ang:.1f}° (mod 180)  主瓣能量占比 {coh:.4f}")
    if args.save:
        b = np.asarray(bev, np.float32)
        lo, hi = np.percentile(b[mask], [1, 99])
        b = np.clip((b - lo) / max(hi - lo, 1e-6), 0, 1) * 255
        cv2.imwrite(args.save, b.astype(np.uint8))
        print("saved", args.save)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
