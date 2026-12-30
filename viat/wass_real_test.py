"""WASS 2017 fixed-platform monocular smoke test for the raw visual model.

WASS has stereo TIFFs, calibration and a reconstructed space-time surface,
but no IMU or boat pose.  This test therefore uses cam1 only and the frozen
273-d raw temporal model.  The WASS ``Z`` surface is a reconstruction, not
an independent wave truth, so results are reported as consistency/domain
shift, not as accuracy acceptance.
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import cv2
import numpy as np
import xarray as xr
from scipy.ndimage import gaussian_filter1d
from scipy.signal import detrend, welch

from .group_learning_curve import _ridge_predict
from .temporal_features import extract_window_features


WASS_ROOT = Path("/home/lyh/桌面/wyh/sample2017/2017")
WASS_RATE_HZ = 10.0
MODEL_RATE_HZ = 2.0
STRIDE_10HZ = 5
WINDOW_SECONDS = 90
WINDOW_FRAMES_2HZ = 180
IMAGE_SIZE = 192


def preprocess_wass_frame(gray: np.ndarray) -> np.ndarray:
    """Center-crop the WASS frame to square and resize to 192 RGB."""
    if gray.ndim == 3:
        gray = cv2.cvtColor(gray, cv2.COLOR_BGR2GRAY)
    height, width = gray.shape[:2]
    size = min(height, width)
    x0 = (width - size) // 2
    y0 = (height - size) // 2
    square = gray[y0:y0 + size, x0:x0 + size]
    resized = cv2.resize(
        square, (IMAGE_SIZE, IMAGE_SIZE), interpolation=cv2.INTER_AREA)
    rgb = cv2.cvtColor(resized, cv2.COLOR_GRAY2RGB)
    return rgb


def estimate_period(time: np.ndarray, values: np.ndarray, nperseg: int) -> float:
    dt = float(np.median(np.diff(time)))
    frequency, power = welch(
        detrend(np.asarray(values, dtype=float), type="linear"),
        fs=1.0 / dt,
        window="hann",
        nperseg=min(nperseg, len(values)),
        noverlap=min(nperseg, len(values)) // 2,
        nfft=min(nperseg, len(values)),
        detrend=False,
        scaling="density",
    )
    band = (frequency >= 0.05) & (frequency <= 0.5)
    band_f = frequency[band]
    band_p = np.maximum(power[band], 1e-20)
    smoothed = gaussian_filter1d(band_p, 2.0)
    peak = int(np.argmax(smoothed))
    return float(1.0 / max(band_f[peak], 1e-8))


def surface_timeseries(nc_path: Path) -> tuple[np.ndarray, float]:
    dataset = xr.open_dataset(nc_path, chunks={"time": 200})
    z = dataset["Z"]
    y0 = max(0, z.shape[1] // 2 - 40)
    x0 = max(0, z.shape[2] // 2 - 40)
    roi = z.isel(
        Y=slice(y0, min(z.shape[1], y0 + 81)),
        X=slice(x0, min(z.shape[2], x0 + 81)),
    ).mean(dim=("Y", "X"), skipna=True).compute().values
    time = dataset["time"].values.astype("datetime64[ns]")
    seconds = (time - time[0]).astype("timedelta64[ms]").astype(float) / 1000.0
    return np.asarray(seconds, dtype=float), np.asarray(roi, dtype=float)


def _block_shift(features: np.ndarray, artifact) -> dict:
    mean = np.asarray(artifact["mean"], dtype=float)
    scale = np.asarray(artifact["scale"], dtype=float)
    z = ((features - mean) / np.maximum(scale, 1e-12)).reshape(-1)
    blocks = {
        "peak": z[0:39],
        "centroid": z[39:78],
        "entropy": z[78:117],
        "band_power": z[117:273],
    }
    output = {}
    for name, values in blocks.items():
        output[name] = {
            "mean_abs_z": float(np.mean(np.abs(values))),
            "max_abs_z": float(np.max(np.abs(values))),
            "fraction_abs_z_gt3": float(np.mean(np.abs(values) > 3.0)),
        }
    output["overall"] = {
        "mean_abs_z": float(np.mean(np.abs(z))),
        "max_abs_z": float(np.max(np.abs(z))),
        "fraction_abs_z_gt3": float(np.mean(np.abs(z) > 3.0)),
    }
    return output


def _load_window(
    paths: list[Path], start_10hz: int,
) -> np.ndarray:
    frames = []
    for index in range(
        start_10hz,
        start_10hz + WINDOW_SECONDS * int(WASS_RATE_HZ),
        STRIDE_10HZ,
    ):
        image = cv2.imread(str(paths[index]), cv2.IMREAD_UNCHANGED)
        if image is None:
            raise IOError(f"读不了 WASS 图像：{paths[index]}")
        frames.append(preprocess_wass_frame(image))
    if len(frames) != WINDOW_FRAMES_2HZ:
        raise ValueError(f"窗口帧数 {len(frames)} != {WINDOW_FRAMES_2HZ}")
    return np.stack(frames)


def run(
    root: Path,
    artifact_path: Path,
    manifest_path: Path,
) -> dict:
    frames_dir = root / "input" / "cam1"
    paths = sorted(frames_dir.glob("*.tif"))
    if len(paths) < 4500:
        raise ValueError(f"WASS cam1 帧数 {len(paths)} < 4500")
    paths = paths[:4500]
    nc_path = next((root / "nc").glob("Surfaces_*.nc"))
    surface_time, surface = surface_timeseries(nc_path)
    artifact = np.load(artifact_path, allow_pickle=False)
    model = (
        artifact["mean"], artifact["scale"],
        float(np.asarray(artifact["target_mean"]).reshape(-1)[0]),
        artifact["coef"],
    )
    windows = []
    for window_index in range(5):
        start = window_index * 900
        frames = _load_window(paths, start)
        features, direct_tp = extract_window_features(
            frames, dt=0.5, nperseg_cap=None)
        prediction = float(_ridge_predict(features[None], model)[0])
        ref_window = estimate_period(
            surface_time[start:start + 900],
            surface[start:start + 900],
            nperseg=900,
        )
        windows.append({
            "window": window_index,
            "start_s": start / WASS_RATE_HZ,
            "tp_visual": prediction,
            "tp_direct": float(direct_tp),
            "tp_wass_90s": ref_window,
            "error_vs_wass_90s": prediction - ref_window,
            "feature_shift": _block_shift(features, artifact),
        })
    full_ref = estimate_period(surface_time, surface, nperseg=4500)
    predictions = np.asarray([row["tp_visual"] for row in windows])
    result = {
        "wass_root": str(root),
        "cam1_frames_used": 4500,
        "model_rate_hz": MODEL_RATE_HZ,
        "windows": windows,
        "full_prediction_mean": float(predictions.mean()),
        "full_prediction_median": float(np.median(predictions)),
        "tp_wass_full_450s": full_ref,
        "full_error_mean": float(predictions.mean() - full_ref),
        "full_error_median": float(np.median(predictions) - full_ref),
        "artifact": str(artifact_path),
        "manifest": str(manifest_path),
        "note": "WASS Z is a reconstruction reference, not independent truth.",
    }
    return result


def report(result: dict) -> str:
    lines = [
        "# WASS 2017 真实数据 smoke test",
        "",
        "日期：2026-12-11",
        "",
        "## 口径",
        "",
        "- 数据：WASS 2017 固定平台 `cam1`，2456×2058、10 Hz；每 5 帧取 1 帧降到 2 Hz，匹配仿真采样。",
        "- 模型：纯视觉 90 秒 raw 特征（273 维），不使用 IMU。",
        "- 参考 Tp：来自 WASS `Z` 中央 ROI 的空间平均谱；这是 WASS 重建结果，不是独立真值。",
        "- 结论只用于域偏移/一致性 smoke test，不作精度验收。",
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
        "## 特征偏移",
        "",
        "| 区块 | 平均 |z| | 最大 |z| | |z|>3 比例 |",
        "|---|---:|---:|---:|",
    ]
    overall = result["windows"][0]["feature_shift"]["overall"]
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
        "- WASS 是固定平台双目数据，不是小型无人船；没有 IMU/姿态。",
        "- WASS `Z` 是重建表面，参考 Tp 本身也有误差。",
        "- 首次结果用于判断视觉域偏移，不能替代真实浮标真值验收。",
    ]
    return "\n".join(lines)


def _write_csv(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=WASS_ROOT)
    parser.add_argument(
        "--artifact", type=Path,
        default=Path("models/tp_vision_raw_20261211.npz"))
    parser.add_argument(
        "--manifest", type=Path,
        default=Path("reports/tp_vision_raw_20261211.json"))
    parser.add_argument(
        "--json-output", type=Path,
        default=Path("reports/wass_real_20261211.json"))
    parser.add_argument(
        "--report-output", type=Path,
        default=Path("reports/wass_real_20261211.md"))
    parser.add_argument(
        "--windows-csv", type=Path,
        default=Path("reports/wass_real_20261211_windows.csv"))
    args = parser.parse_args(argv)
    result = run(args.root, args.artifact, args.manifest)
    args.json_output.parent.mkdir(parents=True, exist_ok=True)
    args.json_output.write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    args.report_output.write_text(report(result), encoding="utf-8")
    _write_csv(args.windows_csv, [
        {
            "window": row["window"],
            "start_s": row["start_s"],
            "tp_visual": row["tp_visual"],
            "tp_direct": row["tp_direct"],
            "tp_wass_90s": row["tp_wass_90s"],
            "error_vs_wass_90s": row["error_vs_wass_90s"],
        }
        for row in result["windows"]
    ])
    print(
        f"full_mean={result['full_prediction_mean']:.3f} "
        f"full_ref={result['tp_wass_full_450s']:.3f} "
        f"error={result['full_error_mean']:+.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
