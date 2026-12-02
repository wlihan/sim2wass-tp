#!/usr/bin/env python3
"""把 Unity/Crest 导出的原始数据整理成 WASS 可直接消费的数据集。

用法：
    python tools/build_dataset.py datasets/paperb_run_000

输入（由 Unity 的 StereoRecorder 写出）：
    manifest.json            运行级元数据（内参、基线、帧率等）
    input/cam0|cam1/*.png    双目图像
    metadata/poses.json      每帧相机位姿、船体姿态与同步机体系 IMU
    metadata/imu.json        约 50 Hz 物理步机体系比力和角速度（可选）
    truth/Z_meters.bin       真值波面立方体 (count, Ny, Nx) float32 米
    truth/grid.json          真值网格定义

输出：
    config/*.xml             WASS 标定目录
    truth/gridded.nc         对齐 wassgridsurface 格式的真值波面
    truth/stats.json         波浪统计量（Hs / Tp / Tz / 一维谱 / 带限 Hs）
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from sim2wass_tools import calib, stats, truth  # noqa: E402


def build(run_dir: Path) -> None:
    run_dir = Path(run_dir).resolve()
    if not run_dir.is_dir():
        raise SystemExit(f"目录不存在：{run_dir}")

    manifest = calib.load_manifest(run_dir)
    print(f"数据集: {run_dir}")
    print(f"  {manifest['image_width']}x{manifest['image_height']}  "
          f"{manifest['frame_count']} 帧 @ {manifest['fps']} Hz  "
          f"基线 {manifest['baseline_m']} m  立体={manifest['stereo']}")

    info = calib.write_calibration(run_dir, manifest)
    print(f"[1/3] 标定 → {info['calibdir']}")
    for name in ("intrinsics_00.xml", "intrinsics_01.xml", "distortion_00.xml",
                 "distortion_01.xml", "ext_R.xml", "ext_T.xml"):
        print(f"        {name}")
    calib.write_stereo_config(run_dir)
    print(f"        stereo_config.txt（WASS 立体匹配参数）")

    nc_path = truth.write_truth_netcdf(run_dir, manifest)
    print(f"[2/3] 真值网格 → {nc_path}")

    s = stats.compute_stats(run_dir, manifest)
    stats.write_stats(run_dir)
    print(f"[3/3] 统计量 → {run_dir / 'truth' / 'stats.json'}")
    print(f"        Hs(全谱)   = {s['hs_full_m']:.3f} m")
    print(f"        Hs(带限)   = {s['hs_band_limited_m']:.3f} m "
          f"(波长 {s['band_limited']['min_wavelength_m']:.2f}"
          f"~{s['band_limited']['max_wavelength_m']:.1f} m)")
    print(f"        Tp = {s['tp_s']:.2f} s   Tz = {s['tz_s']:.2f} s")
    print("完成。")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run_dir", help="数据集目录，例如 datasets/paperb_run_000")
    args = ap.parse_args()
    build(Path(args.run_dir))


if __name__ == "__main__":
    main()
