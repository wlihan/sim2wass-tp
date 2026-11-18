"""验证 Hs 的两种定义在遭遇频率下的行为。

对比四个量：
  · 世界系浮标（固定点）—— 固有频率 → 物理真值
  · 船体系真值网格 —— 随船移动的探针 → 遭遇频率
每个都分别用：
  · 谱矩法  Hs = 4*sqrt(m0)
  · 过零法  Hs = 最高 1/3 波高平均

文献（Tokunaga 2001）结论：谱矩 Hs 不受船速影响，过零 Hs 会随遭遇频率偏。
本脚本用我们自己的数据检验这条结论是否成立。

用法：
  python -m viat.hs_check "datasets/enc_dir90_speed*" 
"""

from __future__ import annotations

import argparse
import glob
import json
from pathlib import Path

import numpy as np

from . import labeling


def _world_buoy_metrics(heave: np.ndarray, dt: float, max_pts: int = 49):
    """heave [n_t, n_buoys]；返回 (谱矩Hs中位, 过零Hs中位)。"""
    n_b = heave.shape[1]
    idx = np.linspace(0, n_b - 1, min(n_b, max_pts)).astype(int)
    spec, zc = [], []
    for k in idx:
        spec.append(labeling.spectral_hs(heave[:, k], 1.0 / dt)["hs"])
        zc.append(labeling.zero_crossing_hs(heave[:, k], 1.0 / dt)["hs"])
    spec = [v for v in spec if v > 0]
    zc = [v for v in zc if v > 0]
    return (float(np.median(spec)) if spec else np.nan,
            float(np.median(zc)) if zc else np.nan)


def _grid_metrics(z: np.ndarray, dt: float, step: int = 4):
    """z [n_t, Ny, Nx]（船体系）；返回 (谱矩Hs中位, 过零Hs中位, 空间4√var)。"""
    n_t, ny, nx = z.shape
    spec, zc = [], []
    for j in range(0, ny, step):
        for i in range(0, nx, step):
            col = z[:, j, i]
            spec.append(labeling.spectral_hs(col, 1.0 / dt)["hs"])
            zc.append(labeling.zero_crossing_hs(col, 1.0 / dt)["hs"])
    spec = [v for v in spec if v > 0]
    zc = [v for v in zc if v > 0]
    return (float(np.median(spec)) if spec else np.nan,
            float(np.median(zc)) if zc else np.nan,
            float(labeling.grid_hs(z)))


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Hs 定义检验（谱矩 vs 过零）")
    p.add_argument("runs", nargs="+", help="run 目录 glob（可多个）")
    args = p.parse_args(argv)

    dirs = sorted({d for pat in args.runs for d in glob.glob(pat)})
    print(f"{'run':>26} {'船速':>6} | {'浮标谱矩':>9} {'浮标过零':>9} | "
          f"{'网格谱矩':>9} {'网格过零':>9} {'网格4√var':>10}")
    print("-" * 100)
    for r in dirs:
        d = Path(r)
        par = json.loads((d / "params.json").read_text()) if (d / "params.json").exists() else {}
        man = json.loads((d / "manifest.json").read_text())
        dt = float(man["dt_s"])
        speed = par.get("SIM2WASS_SPEED", "?")

        b = json.loads((d / "truth" / "buoy.json").read_text())
        heave = np.asarray(b["heave_m"], dtype=np.float64)
        w_spec, w_zc = _world_buoy_metrics(heave, dt)

        g = json.loads((d / "truth" / "grid.json").read_text())
        z = np.fromfile(d / "truth" / "Z_meters.bin", dtype="<f4").reshape(
            g["count"], g["ny"], g["nx"]).astype(np.float64)
        g_spec, g_zc, g_var = _grid_metrics(z, dt)

        print(f"{d.name:>26} {str(speed):>6} | {w_spec:>9.3f} {w_zc:>9.3f} | "
              f"{g_spec:>9.3f} {g_zc:>9.3f} {g_var:>10.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
