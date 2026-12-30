"""WASS 2017 smoke test with the normalized/high-pass visual model."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import cv2
import numpy as np

from .group_learning_curve import _ridge_predict
from .hp_visual_features import estimate_horizon, hp_window_features, preprocess_wass_frame
from .wass_real_test import (
    WASS_RATE_HZ,
    STRIDE_10HZ,
    WINDOW_FRAMES_2HZ,
    WINDOW_SECONDS,
    _block_shift,
    estimate_period,
    surface_timeseries,
)


DEFAULT_WASS_ROOT = Path("/home/lyh/桌面/wyh/sample2017/2017")


def _load_window(paths, start, horizon):
    frames = []
    for index in range(
        start, start + WINDOW_SECONDS * int(WASS_RATE_HZ), STRIDE_10HZ
    ):
        image = cv2.imread(str(paths[index]), cv2.IMREAD_UNCHANGED)
        if image is None:
            raise IOError(f"读不了 WASS 图像：{paths[index]}")
        frames.append(preprocess_wass_frame(image, horizon))
    if len(frames) != WINDOW_FRAMES_2HZ:
        raise ValueError(f"窗口帧数 {len(frames)} != {WINDOW_FRAMES_2HZ}")
    return np.stack(frames)


def run(root: Path, artifact_path: Path) -> dict:
    paths = sorted((root / "input" / "cam1").glob("*.tif"))[:4500]
    if len(paths) < 4500:
        raise ValueError("WASS cam1 帧数不足")
    first = cv2.imread(str(paths[0]), cv2.IMREAD_UNCHANGED)
    horizon = estimate_horizon(first)
    nc_path = next((root / "nc").glob("Surfaces_*.nc"))
    time, surface = surface_timeseries(nc_path)
    artifact = np.load(artifact_path, allow_pickle=False)
    model = (
        artifact["mean"], artifact["scale"],
        float(np.asarray(artifact["target_mean"]).reshape(-1)[0]),
        artifact["coef"],
    )
    windows = []
    for index in range(5):
        start = index * 900
        frames = _load_window(paths, start, horizon)
        features, direct_tp = hp_window_features(frames, dt=0.5)
        prediction = float(_ridge_predict(features[None], model)[0])
        reference = estimate_period(
            time[start:start + 900], surface[start:start + 900], 900)
        windows.append({
            "window": index,
            "start_s": start / WASS_RATE_HZ,
            "tp_visual": prediction,
            "tp_direct": float(direct_tp),
            "tp_wass_90s": reference,
            "error_vs_wass_90s": prediction - reference,
            "feature_shift": _block_shift(features, artifact),
        })
    full_ref = estimate_period(time, surface, 4500)
    preds = np.asarray([row["tp_visual"] for row in windows])
    return {
        "root": str(root),
        "horizon_row": horizon,
        "windows": windows,
        "full_prediction_mean": float(preds.mean()),
        "full_prediction_median": float(np.median(preds)),
        "tp_wass_full_450s": full_ref,
        "full_error_mean": float(preds.mean() - full_ref),
        "full_error_median": float(np.median(preds) - full_ref),
        "artifact": str(artifact_path),
        "note": "WASS Z is a reconstruction reference, not independent truth.",
    }


def report(result: dict) -> str:
    lines = [
        "# WASS 2017：归一化 + 高通视觉模型 smoke test",
        "",
        "日期：2026-12-11",
        "",
        "## 口径",
        "",
        "- cam1 2456×2058、10 Hz；每 5 帧取 1 帧到 2 Hz。",
        "- 去掉天空、保留海洋方形 ROI；逐帧亮度归一化；10.5 秒滑动平均高通。",
        "- 模型在仿真开发集训练，WASS 只做测试，不在 WASS 上调参。",
        "- WASS `Z` 是重建参考，不是独立真值。",
        "",
        "## 结果",
        "",
        "| 窗口 | 视觉 Tp | 直接视觉峰 | WASS 90 s 参考 | 差值 |",
        "|---:|---:|---:|---:|---:|",
    ]
    for row in result["windows"]:
        lines.append(
            f"| {row['window']} | {row['tp_visual']:.2f} s | "
            f"{row['tp_direct']:.2f} s | {row['tp_wass_90s']:.2f} s | "
            f"{row['error_vs_wass_90s']:+.2f} s |")
    lines += [
        "",
        f"- 5 窗平均 Tp：`{result['full_prediction_mean']:.2f} s`；"
        f"中位数：`{result['full_prediction_median']:.2f} s`。",
        f"- WASS 450 秒参考 Tp：`{result['tp_wass_full_450s']:.2f} s`。",
        f"- 全段平均差：`{result['full_error_mean']:+.2f} s`；"
        f"中位差：`{result['full_error_median']:+.2f} s`。",
        "",
        "## 直接峰 vs 学习模型",
        "",
        f"- 直接视觉峰与 WASS 90 秒参考的平均绝对差："
        f"`{np.mean([abs(row['tp_direct'] - row['tp_wass_90s']) for row in result['windows']]):.2f} s`。",
        f"- 学习模型与 WASS 90 秒参考的平均绝对差："
        f"`{np.mean([abs(row['tp_visual'] - row['tp_wass_90s']) for row in result['windows']]):.2f} s`。",
        "- 直接峰说明真实图像里有可用波浪信号；学习模型仍存在明显域偏移，"
        "不能把这次 ridge 预测当作真实数据精度。",
        "",
        "## 特征偏移",
        "",
        "| 区块 | 平均 |z| | 最大 |z| | |z|>3 比例 |",
        "|---|---:|---:|---:|",
    ]
    for name in ("peak", "centroid", "entropy", "band_power", "overall"):
        values = result["windows"][0]["feature_shift"][name]
        lines.append(
            f"| {name} | {values['mean_abs_z']:.2f} | "
            f"{values['max_abs_z']:.2f} | "
            f"{100*values['fraction_abs_z_gt3']:.1f}% |")
    lines += [
        "",
        "## 限制",
        "",
        "- WASS 是固定平台双目数据，不是小型无人船；没有 IMU。",
        "- WASS `Z` 是重建结果，不能当独立波浪真值。",
        "- 此结果只说明真实域偏移是否可处理，不是最终精度验收。",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_WASS_ROOT)
    parser.add_argument(
        "--artifact", type=Path,
        default=Path("models/tp_visual_hp_20261211.npz"))
    parser.add_argument(
        "--json-output", type=Path,
        default=Path("reports/wass_hp_20261211.json"))
    parser.add_argument(
        "--report-output", type=Path,
        default=Path("reports/wass_hp_20261211.md"))
    parser.add_argument(
        "--windows-csv", type=Path,
        default=Path("reports/wass_hp_20261211_windows.csv"))
    args = parser.parse_args(argv)
    result = run(args.root, args.artifact)
    args.json_output.parent.mkdir(parents=True, exist_ok=True)
    args.json_output.write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    args.report_output.write_text(report(result), encoding="utf-8")
    with args.windows_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow([
            "window", "start_s", "tp_visual", "tp_direct",
            "tp_wass_90s", "error_vs_wass_90s"])
        for row in result["windows"]:
            writer.writerow([
                row["window"], row["start_s"], row["tp_visual"],
                row["tp_direct"], row["tp_wass_90s"],
                row["error_vs_wass_90s"]])
    print(
        f"mean={result['full_prediction_mean']:.3f} "
        f"ref={result['tp_wass_full_450s']:.3f} "
        f"error={result['full_error_mean']:+.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
