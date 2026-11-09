#!/usr/bin/env python3
"""把 WASS 重建的 gridded.nc 与真值 gridded.nc 对比。

用法:
    compare_result.py <真值.nc> <重建.nc> [--near 15] [--far 35]

两个文件用的坐标系不同，这里做映射：
    真值（船体坐标系）   X = 船头方向（正值向前）、Y = 右舷
    WASS（海面坐标系）   y 为负向前、x = 横向
所以 真值 X  <->  重建 -Y ； 真值 Y  <->  重建 X

两处必须遵守的约束（否则结论会被污染）：
  1. --near 用于**避开船体自身的扰动区**。船上的 SphereWaterInteraction 会把周围
     约 10 m 内的水面抬高约 1 m，混进来会让真值 Hs 虚高（实测 0.73 -> 1.75 m）。
  2. 对比前把重建**降采样到真值网格的分辨率**。重建网格通常细得多，会多解析出
     细尺度结构、把方差抬高约 15%。这本质上就是论文所说的"重建的低通效应"，
     对齐分辨率后差异才会消失。
"""

from __future__ import annotations

import argparse
import sys

import netCDF4 as nc
import numpy as np


def hs_of(path: str, near: float, far: float, target_dx: float | None, axis: str):
    """读取网格并返回 (Hs, 有效点数, 前向范围, 横向范围)。"""
    ds = nc.Dataset(path)
    X = np.array(ds.variables["X_grid"][:]) / 1000.0   # 毫米 -> 米
    Y = np.array(ds.variables["Y_grid"][:]) / 1000.0
    Z = np.array(ds.variables["Z"][:]) / 1000.0
    mask = np.array(ds.variables["maskZ"][:]) if "maskZ" in ds.variables else None
    ds.close()

    # 前向距离轴：真值用 X（沿列变化），WASS 用 -Y（沿行变化）
    if axis == "truth":
        fwd = X[0, :]                       # 沿列
        lat = Y[:, 0]                       # 沿行
        selF = (fwd >= near) & (fwd <= far)
        a = Z[:, :, selF]                   # (count, Ny, NselF)
        a = np.transpose(a, (0, 2, 1))      # -> (count, 前向, 横向)
        lat = lat                          # 横向由行决定
    else:
        fwd = -Y[:, 0]                      # 沿行
        lat = X[0, :]                       # 沿列
        selF = (fwd >= near) & (fwd <= far)
        a = Z[:, selF, :]                   # (count, NselF, 横向)

    if mask is not None and mask.min() <= 0:
        m = (mask > 0)
        mm = m[sel, :] if axis == "wass" else m[:, sel].T
        a = np.where(mm[None, :, :], a, np.nan)

    dx = float(np.abs(fwd[1] - fwd[0])) if len(fwd) > 1 else 0.0
    if target_dx and dx > 0:
        f = int(round(target_dx / dx))
        if f > 1:
            n0, n1, n2 = a.shape
            n1c, n2c = (n1 // f) * f, (n2 // f) * f
            a = a[:, :n1c, :n2c].reshape(n0, n1c // f, f, n2c // f, f).mean(axis=(2, 4))

    a = a.reshape(-1)
    a = a[~np.isnan(a)]
    if a.size == 0:
        return float("nan"), 0
    return 4.0 * float(a.std()), int(a.size), float(fwd[selF].min()), float(fwd[selF].max()), \
           float(lat.min()), float(lat.max())


def cut_lateral(path: str, axis: str, near: float, far: float, lat_lo: float, lat_hi: float,
                target_dx: float | None):
    """把网格裁到指定的前向/横向窗口，并降采样到 target_dx。"""
    ds = nc.Dataset(path)
    X = np.array(ds.variables["X_grid"][:]) / 1000.0
    Y = np.array(ds.variables["Y_grid"][:]) / 1000.0
    Z = np.array(ds.variables["Z"][:]) / 1000.0
    ds.close()

    if axis == "truth":
        fwd, lat = X[0, :], Y[:, 0]
        selF = (fwd >= near) & (fwd <= far)
        selL = (lat >= lat_lo) & (lat <= lat_hi)
        a = Z[:, selL, :][:, :, selF]               # (count, Nlat, Nfwd)
    else:
        fwd, lat = -Y[:, 0], X[0, :]
        selF = (fwd >= near) & (fwd <= far)
        selL = (lat >= lat_lo) & (lat <= lat_hi)
        a = Z[:, selF, :][:, :, selL]               # (count, Nfwd, Nlat)

    dx = float(np.abs(fwd[1] - fwd[0]))
    if target_dx and dx > 0:
        f = int(round(target_dx / dx))
        if f > 1:
            n0, n1, n2 = a.shape
            n1c, n2c = (n1 // f) * f, (n2 // f) * f
            a = a[:, :n1c, :n2c].reshape(n0, n1c // f, f, n2c // f, f).mean(axis=(2, 4))
    return 4.0 * float(a.std()), int(a.size)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("truth_nc")
    ap.add_argument("recon_nc")
    ap.add_argument("--near", type=float, default=15.0, help="前向距离下限（米），用于避开船体扰动")
    ap.add_argument("--far", type=float, default=35.0, help="前向距离上限（米）")
    args = ap.parse_args()

    # 以真值网格的步长作为统一分辨率
    ds = nc.Dataset(args.truth_nc)
    Xt = np.array(ds.variables["X_grid"][:]) / 1000.0
    ds.close()
    target_dx = float(abs(Xt[0, 1] - Xt[0, 0]))

    # 先各自探明覆盖范围，再取**公共区域**——真值与重建网格的横向范围可能不同
    # （本工程真值 20x20 m、重建 30x30 m），只对齐前向范围是不够的。
    _, _, tf0, tf1, tl0, tl1 = hs_of(args.truth_nc, args.near, args.far, None, "truth")
    _, _, rf0, rf1, rl0, rl1 = hs_of(args.recon_nc, args.near, args.far, None, "wass")

    near = max(args.near, tf0, rf0)
    far = min(args.far, tf1, rf1)
    lat_lo = max(tl0, rl0)
    lat_hi = min(tl1, rl1)

    hs_t, n_t = cut_lateral(args.truth_nc, "truth", near, far, lat_lo, lat_hi, target_dx)
    hs_r, n_r = cut_lateral(args.recon_nc, "wass", near, far, lat_lo, lat_hi, target_dx)

    print(f"对比区间: 前向 {near:.1f}~{far:.1f} m, 横向 {lat_lo:.1f}~{lat_hi:.1f} m（已避开船体扰动区）")
    print(f"统一分辨率: {target_dx:.3f} m")
    print(f"  真值     Hs = {hs_t:.3f} m   ({n_t} 点)")
    print(f"  重建     Hs = {hs_r:.3f} m   ({n_r} 点)")
    if hs_t > 0 and np.isfinite(hs_r):
        print(f"  偏差     {abs(hs_r - hs_t) / hs_t * 100:.1f}%")
    else:
        print("  偏差     无法计算（区间内没有有效数据）")
        sys.exit(1)


if __name__ == "__main__":
    main()
