"""把仿真的真值波面写成 WASS 的 gridded.nc。

格式严格对齐 WASS 仓库里的 gridding/wassgridsurface/netcdfoutput.py，
这样 postproc/wasspost/spectra.py 之类的下游工具能不加改动地同时读真值与重建结果。

与说明书 SIM2WASS_BRIEF.md 的差异（以源码为准，说明书有误）：
  - X_grid / Y_grid / maskZ 的形状是 (Y, X)，Z 是 (count, Y, X)，不是 (X, Y)
  - count 是**无限维**，不是固定长度
  - 变量 scale 存的是**双目基线**（源码：outdata.scale[:] = baseline），不是"网格尺度缩放"
  - 说明书漏掉了 inputpoints（f4, 米）与 cam0images / cam0masks（变长 u8）
  - X_grid / Y_grid / Z 的单位确实是毫米（源码里乘了 1000）
"""

from __future__ import annotations

import json
from pathlib import Path

import netCDF4 as nc
import numpy as np


def _make_kx_ky(nx: int, ny: int, dx: float, dy: float):
    """复刻 wassgridsurface 里 Kx/Ky 的算法。"""
    nmx, nmy = nx // 2, ny // 2
    kx = np.array([i / nx * (2.0 * np.pi / dx) for i in range(-nmx, nmx)])
    ky = np.array([i / ny * (2.0 * np.pi / dy) for i in range(-nmy, nmy)])
    kxx, kyy = np.meshgrid(kx, ky)  # 形状 (Ny, Nx)
    return kxx, kyy


def write_truth_netcdf(run_dir: Path, manifest: dict, out_path: Path | None = None) -> Path:
    run_dir = Path(run_dir)
    truth_dir = run_dir / "truth"
    grid = json.loads((truth_dir / "grid.json").read_text(encoding="utf-8"))

    nx, ny, count = grid["nx"], grid["ny"], grid["count"]

    # Unity 写出的是 C 序 (count, Ny, Nx) 的 float32 小端
    z_m = np.fromfile(truth_dir / "Z_meters.bin", dtype="<f4").reshape(count, ny, nx)

    dx = float(grid["dx_m"])
    dy = float(grid["dy_m"])
    x0 = float(grid["center_forward_m"]) - float(grid["area_size_x_m"]) / 2.0
    y0 = float(grid["center_lateral_m"]) - float(grid["area_size_y_m"]) / 2.0

    # 与 wassgridsurface 一致：meshgrid(linspace(xmin,xmax,Nx), linspace(ymin,ymax,Ny))
    xx, yy = np.meshgrid(np.linspace(x0, x0 + (nx - 1) * dx, nx),
                         np.linspace(y0, y0 + (ny - 1) * dy, ny))
    kxx, kyy = _make_kx_ky(nx, ny, dx, dy)

    out_path = Path(out_path) if out_path else (truth_dir / "gridded.nc")
    out_path.parent.mkdir(parents=True, exist_ok=True)

    ds = nc.Dataset(str(out_path), "w", format="NETCDF4")
    try:
        ds.createDimension("X", nx)
        ds.createDimension("Y", ny)
        ds.createDimension("count")  # 无限维
        meta = ds.createGroup("meta")

        def f8(name, dims, units):
            v = ds.createVariable(name, "f8", dims)
            v.units = units
            return v

        # scale 存的是双目基线（对齐源码 outdata.scale[:] = baseline）
        sc = ds.createVariable("scale", "f8")
        sc.units = "meter"
        sc[...] = float(manifest["baseline_m"])

        cnt = ds.createVariable("count", "u4", ("count",))
        cnt.units = "steps"
        cnt[:] = np.arange(count, dtype=np.uint32)

        tim = ds.createVariable("time", "f4", ("count",))
        tim.units = "seconds"
        tim[:] = np.arange(count, dtype=np.float32) * float(manifest["dt_s"])

        wd = ds.createVariable("workdir", "u8", ("count",))
        wd.units = "workdir"
        wd[:] = np.arange(count, dtype=np.uint64)

        f8("X_grid", ("Y", "X"), "millimeter")[:] = xx * 1000.0
        f8("Y_grid", ("Y", "X"), "millimeter")[:] = yy * 1000.0
        f8("Kx", ("Y", "X"), "wavenumbers")[:] = kxx
        f8("Ky", ("Y", "X"), "wavenumbers")[:] = kyy

        zv = ds.createVariable("Z", "f4", ("count", "Y", "X"))
        zv.units = "millimeter"
        zv[:] = (z_m * 1000.0).astype(np.float32)

        # 真值网格上所有点都是有效采样
        mz = ds.createVariable("maskZ", "f4", ("Y", "X"))
        mz.units = ""
        mz[:] = np.ones((ny, nx), dtype=np.float32)

        ip = ds.createVariable("inputpoints", "f4", ("count", "Y", "X"))
        ip.units = "meter"
        ip[:] = z_m.astype(np.float32)

        vlen = ds.createVLType(np.uint8, "vlenu8")
        ds.createVariable("cam0images", vlen, ("count",))
        ds.createVariable("cam0masks", vlen, ("count",))

        # ---- meta 组 ----
        meta.createDimension("V3", 3)
        meta.createDimension("V4", 4)
        meta.createDimension("DistV", 5)

        k = np.array([[manifest["fx"], 0.0, manifest["cx"]],
                      [0.0, manifest["fy"], manifest["cy"]],
                      [0.0, 0.0, 1.0]], dtype=np.float64)
        meta.createVariable("intr0", "f8", ("V3", "V3"))[:] = k
        meta.createVariable("intr1", "f8", ("V3", "V3"))[:] = k
        meta.createVariable("dist0", "f8", ("DistV",))[:] = np.zeros(5)
        meta.createVariable("dist1", "f8", ("DistV",))[:] = np.zeros(5)

        # 真值网格定义在船体水平坐标系里，这里记录该坐标系的原点与朝向约定
        meta.setncattr("grid_frame", "boat-relative horizontal: X = bow, Y = starboard")
        meta.setncattr("grid_origin_offset_forward_m", grid["center_forward_m"])
        meta.setncattr("grid_origin_offset_lateral_m", grid["center_lateral_m"])
        meta.setncattr("baseline", float(manifest["baseline_m"]))
        meta.setncattr("fps", float(manifest["fps"]))
        meta.setncattr("source", "sim2wass/Unity+Crest")
        meta.setncattr("note", "truth sampled by Crest height queries; "
                              "queries are one frame behind the rendered image, "
                              "pairing has already been corrected during export")
    finally:
        ds.close()

    return out_path
