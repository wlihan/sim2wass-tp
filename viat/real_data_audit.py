"""Real-data intake audit and frozen-model baseline.

Canonical layout (see docs/real_data_migration.md):

    run/
      manifest.json          # frames, dt, intrinsics, optional camera-IMU offset
      input/cam0/*.png       # or input/cam0.mp4
      metadata/imu.json      # native IMU samples
      metadata/poses.json    # cam0_world + boat_pose per frame
      truth/wave_truth.csv   # t_s,elevation_m (long record preferred)

The audit never trains or changes the frozen model.  It converts the real
layout into the sim-like in-memory cache expected by the frozen feature
extractors, runs one 90 s prediction, and reports format/calibration/sync
checks plus feature-distribution shift.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import cv2
import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.signal import detrend, welch

from .tp_imu90_fusion import build_fusion_run


WINDOW_FRAMES = 180
IMAGE_SIZE = 192
DEFAULT_EXPECTED = (1920, 1080)
DEFAULT_MIN_TRUTH_S = 600.0
MAX_TIME_OFFSET_S = 0.10
MIN_IMU_RATE_HZ = 20.0


@dataclass
class RealRun:
    path: Path
    manifest: dict
    frames: np.ndarray
    imu: dict
    poses: list[dict]
    wave_truth: dict | None


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _fail(errors: list[str], message: str) -> None:
    errors.append(message)


def validate_manifest(
    manifest: dict, expected_size: tuple[int, int] | None,
) -> list[str]:
    errors = []
    required = ("frame_count", "dt_s", "image_width", "image_height",
                "fx", "fy", "cx", "cy")
    for key in required:
        if key not in manifest:
            _fail(errors, f"manifest 缺少 {key}")
    if errors:
        return errors
    if int(manifest["frame_count"]) < WINDOW_FRAMES:
        _fail(errors, f"帧数 {manifest['frame_count']} < {WINDOW_FRAMES}")
    if float(manifest["dt_s"]) <= 0:
        _fail(errors, "dt_s 必须为正")
    for key in ("fx", "fy", "cx", "cy"):
        if not math.isfinite(float(manifest[key])):
            _fail(errors, f"{key} 不是有限数")
    if expected_size is not None:
        actual = (int(manifest["image_width"]), int(manifest["image_height"]))
        if actual != expected_size:
            _fail(errors, f"分辨率 {actual} != 期望 {expected_size}")
    offset = float(manifest.get("camera_imu_time_offset_s", 0.0))
    if abs(offset) > MAX_TIME_OFFSET_S:
        _fail(errors, f"camera-IMU 时间偏移 {offset:+.3f}s 超过 ±{MAX_TIME_OFFSET_S}s")
    return errors


def validate_imu(
    imu: dict,
    frame_times: np.ndarray,
    min_rate_hz: float = MIN_IMU_RATE_HZ,
) -> list[str]:
    errors = []
    samples = imu.get("samples")
    if not isinstance(samples, list) or not samples:
        return ["IMU 缺少 samples"]
    required = ("t", "ax", "ay", "az", "gx", "gy", "gz")
    if not all(all(key in row for key in required) for row in samples):
        return ["IMU sample 缺少字段（t/ax/ay/az/gx/gy/gz）"]
    time = np.asarray([float(row["t"]) for row in samples])
    accel = np.asarray([
        [float(row["ax"]), float(row["ay"]), float(row["az"])]
        for row in samples
    ])
    if len(time) < 2 or np.any(np.diff(time) <= 0):
        _fail(errors, "IMU 时间戳不是严格递增")
    rate = 1.0 / float(np.median(np.diff(time))) if len(time) > 1 else 0.0
    if rate < min_rate_hz:
        _fail(errors, f"IMU 采样率 {rate:.1f} Hz < {min_rate_hz} Hz")
    gravity = float(np.median(np.linalg.norm(accel, axis=1)))
    if not (8.8 <= gravity <= 10.8):
        _fail(errors, f"IMU 重力范数中位数 {gravity:.2f} m/s² 不在 8.8–10.8")
    if len(frame_times):
        if time[0] > frame_times[0] + 1.0 / max(rate, 1e-6):
            _fail(errors, "IMU 起点晚于第一帧")
        if time[-1] < frame_times[-1] - 1.0 / max(rate, 1e-6):
            _fail(errors, "IMU 终点早于最后一帧")
    return errors


def validate_poses(
    poses: Sequence[dict], frame_times: np.ndarray,
) -> list[str]:
    errors = []
    if len(poses) < WINDOW_FRAMES:
        return [f"poses {len(poses)} < {WINDOW_FRAMES}"]
    if len(poses) != len(frame_times):
        _fail(errors, f"poses {len(poses)} != 帧数 {len(frame_times)}")
    previous = -math.inf
    for index, pose in enumerate(poses[:len(frame_times)]):
        if "cam0_world" not in pose or "boat_pose" not in pose:
            _fail(errors, f"poses[{index}] 缺少 cam0_world/boat_pose")
            break
        time = float(pose.get("t_s", frame_times[index]))
        if not math.isfinite(time) or time <= previous:
            _fail(errors, f"poses[{index}] 时间戳不是严格递增")
            break
        previous = time
        matrix = np.asarray(pose["cam0_world"], dtype=float)
        if matrix.shape != (4, 4) or not np.isfinite(matrix).all():
            _fail(errors, f"poses[{index}].cam0_world 不是有限 4x4")
            break
        for key in ("roll_rad", "pitch_rad", "yaw_rad", "heave_m"):
            if key not in pose["boat_pose"]:
                _fail(errors, f"poses[{index}].boat_pose 缺少 {key}")
                break
        if errors:
            break
    return errors


def _load_png_frames(directory: Path) -> np.ndarray:
    files = sorted(directory.glob("*.png"))
    if not files:
        raise FileNotFoundError(f"没有 PNG：{directory}")
    frames = []
    for path in files:
        image = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if image is None:
            raise IOError(f"读不了图像：{path}")
        frames.append(image)
    return np.stack(frames)


def _load_video_frames(path: Path) -> np.ndarray:
    capture = cv2.VideoCapture(str(path))
    frames = []
    while True:
        ok, image = capture.read()
        if not ok:
            break
        frames.append(image)
    capture.release()
    if not frames:
        raise IOError(f"读不了视频：{path}")
    return np.stack(frames)


def load_real_run(run: Path, expected_size=DEFAULT_EXPECTED) -> RealRun:
    manifest = _read_json(run / "manifest.json")
    frames = None
    for candidate in (
        run / "input" / "cam0",
        run / "video" / "cam0",
    ):
        if candidate.is_dir():
            frames = _load_png_frames(candidate)
            break
    if frames is None:
        for candidate in (
            run / "input" / "cam0.mp4",
            run / "video" / "cam0.mp4",
        ):
            if candidate.exists():
                frames = _load_video_frames(candidate)
                break
    if frames is None:
        raise FileNotFoundError("找不到 input/cam0 PNG 或 cam0.mp4")
    imu = _read_json(run / "metadata" / "imu.json")
    poses = _read_json(run / "metadata" / "poses.json")
    wave_path = run / "truth" / "wave_truth.csv"
    wave_truth = None
    if wave_path.exists():
        wave_truth = load_wave_truth(wave_path)
    return RealRun(
        path=run, manifest=manifest, frames=frames, imu=imu,
        poses=poses, wave_truth=wave_truth)


def load_wave_truth(path: Path) -> dict:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError(f"{path}: 空 CSV")
        if "t_s" not in reader.fieldnames or "elevation_m" not in reader.fieldnames:
            raise ValueError(f"{path}: 需要 t_s,elevation_m 两列")
        rows = list(reader)
    if len(rows) < 8:
        raise ValueError(f"{path}: 记录太短")
    time = np.asarray([float(row["t_s"]) for row in rows])
    elevation = np.asarray([float(row["elevation_m"]) for row in rows])
    if np.any(np.diff(time) <= 0):
        raise ValueError(f"{path}: 时间戳不是严格递增")
    return {"t_s": time, "elevation_m": elevation}


def estimate_wave_truth(wave: dict) -> dict[str, float]:
    time = np.asarray(wave["t_s"], dtype=float)
    values = detrend(np.asarray(wave["elevation_m"], dtype=float), type="linear")
    if len(time) < 8:
        raise ValueError("wave truth 太短")
    dt = float(np.median(np.diff(time)))
    nperseg = min(len(values), 4096)
    frequency, power = welch(
        values, fs=1.0 / dt, window="hann", nperseg=nperseg,
        noverlap=nperseg // 2, nfft=nperseg, detrend=False,
        scaling="density")
    band = (frequency >= 0.01) & (frequency <= 1.0)
    band_frequency = frequency[band]
    band_power = np.maximum(power[band], 1e-20)
    smoothed = gaussian_filter1d(band_power, 2.0)
    peak = int(np.argmax(smoothed))
    tp = float(1.0 / max(band_frequency[peak], 1e-8))
    m0 = float(np.sum(power[band]) * (frequency[1] - frequency[0]))
    return {
        "duration_s": float(time[-1] - time[0]),
        "dt_s": dt,
        "tp_s": tp,
        "hs_m": float(4.0 * math.sqrt(max(m0, 0.0))),
    }


def preprocess_frames(frames: np.ndarray) -> np.ndarray:
    """Center-crop square and resize to 192 px, matching sim preprocessing."""
    output = []
    for frame in frames:
        height, width = frame.shape[:2]
        size = min(height, width)
        x0 = (width - size) // 2
        y0 = (height - size) // 2
        square = frame[y0:y0 + size, x0:x0 + size]
        resized = cv2.resize(
            square, (IMAGE_SIZE, IMAGE_SIZE), interpolation=cv2.INTER_AREA)
        output.append(cv2.cvtColor(resized, cv2.COLOR_BGR2RGB))
    return np.stack(output).astype(np.uint8)


def feature_shift(features: np.ndarray, artifact: np.lib.npyio.NpzFile) -> dict:
    mean = np.asarray(artifact["mean"], dtype=float)
    scale = np.asarray(artifact["scale"], dtype=float)
    z = ((np.asarray(features, dtype=float) - mean)
         / np.maximum(scale, 1e-12)).reshape(-1)
    blocks = {
        "visual": z[:546],
        "imu_heave": z[546:580],
        "imu_acc": z[580:614],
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


def _write_sim_like(
    run: RealRun, temp: Path, truth_tp: float, truth_hs: float,
) -> None:
    (temp / "cache").mkdir(parents=True)
    (temp / "metadata").mkdir()
    (temp / "truth").mkdir()
    frames = preprocess_frames(run.frames[:WINDOW_FRAMES])
    np.save(temp / "cache" / "cam0_s192_crop_c00000.npy", frames)
    params = {
        "SIM2WASS_TP": truth_tp,
        "SIM2WASS_GROUP_ID": "real_audit",
        "SIM2WASS_SEED": 0,
        "SIM2WASS_SPEED": float(run.manifest.get("speed_mps", 0.0)),
    }
    (temp / "params.json").write_text(
        json.dumps(params, ensure_ascii=False), encoding="utf-8")
    manifest = dict(run.manifest)
    manifest["frame_count"] = WINDOW_FRAMES
    (temp / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    (temp / "metadata" / "poses.json").write_text(
        json.dumps(run.poses[:WINDOW_FRAMES], ensure_ascii=False),
        encoding="utf-8")
    (temp / "metadata" / "imu.json").write_text(
        json.dumps(run.imu, ensure_ascii=False), encoding="utf-8")
    if run.wave_truth is not None:
        elevation = np.asarray(run.wave_truth["elevation_m"][:WINDOW_FRAMES])
    else:
        elevation = np.zeros(WINDOW_FRAMES)
    buoy = {
        "count": len(elevation),
        "dt_s": float(run.manifest["dt_s"]),
        "n_buoys": 1,
        "world_xz": [[0.0, 0.0]],
        "heave_m": elevation.reshape(-1, 1).tolist(),
    }
    (temp / "truth" / "buoy.json").write_text(
        json.dumps(buoy), encoding="utf-8")
    (temp / "truth" / "labels.json").write_text(
        json.dumps({"tp_s": truth_tp, "hs_m": truth_hs}),
        encoding="utf-8")


def _write_csv(path: Path, rows: Sequence[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def audit(
    run_dir: Path,
    artifact_path: Path,
    manifest_path: Path,
    expected_size=DEFAULT_EXPECTED,
    min_truth_s: float = DEFAULT_MIN_TRUTH_S,
) -> dict:
    frozen = _read_json(manifest_path)
    if _sha256(artifact_path) != frozen.get("artifact_sha256"):
        raise ValueError("冻结模型工件哈希与 manifest 不一致")
    artifact = np.load(artifact_path, allow_pickle=False)
    if artifact["feature_dim"].reshape(-1)[0] != 614:
        raise ValueError("冻结模型不是 614 维")
    run = load_real_run(run_dir, expected_size=expected_size)
    frame_times = (
        float(run.manifest.get("frame_start_s", 0.0))
        + np.arange(len(run.frames)) * float(run.manifest["dt_s"])
    )
    errors = validate_manifest(run.manifest, expected_size)
    if len(run.frames) != int(run.manifest.get("frame_count", 0)):
        errors.append(
            f"实际帧数 {len(run.frames)} != manifest {run.manifest.get('frame_count')}")
    imu_errors = validate_imu(run.imu, frame_times)
    pose_errors = validate_poses(run.poses, frame_times)
    checks = {
        "format": not errors,
        "imu": not imu_errors,
        "poses": not pose_errors,
        "sync": not errors and not imu_errors and not pose_errors,
    }
    truth = None
    truth_errors = []
    if run.wave_truth is None:
        truth_errors.append("缺少 truth/wave_truth.csv")
    else:
        truth = estimate_wave_truth(run.wave_truth)
        if truth["duration_s"] < min_truth_s:
            truth_errors.append(
                f"wave truth {truth['duration_s']:.1f}s < {min_truth_s:.0f}s")
    checks["wave_truth"] = not truth_errors
    result = {
        "run": str(run_dir),
        "checks": checks,
        "errors": {
            "format": errors, "imu": imu_errors, "poses": pose_errors,
            "wave_truth": truth_errors,
        },
        "truth": truth,
        "prediction": None,
        "feature_shift": None,
        "readiness": all(checks[key] for key in ("format", "imu", "poses", "sync")),
        "accuracy_assessable": truth is not None and not truth_errors,
    }
    if result["readiness"]:
        truth_tp = float(truth["tp_s"]) if truth else 0.0
        truth_hs = float(truth["hs_m"]) if truth else float("nan")
        with tempfile.TemporaryDirectory(prefix="real_audit_") as temp_name:
            temp = Path(temp_name)
            _write_sim_like(run, temp, truth_tp, truth_hs)
            try:
                fusion = build_fusion_run(temp)
            except Exception as exc:
                fusion = None
                result["errors"]["inference"] = [f"{type(exc).__name__}: {exc}"]
            if fusion is None:
                result["errors"].setdefault(
                    "inference", ["冻结特征构建失败"])
                result["readiness"] = False
            else:
                features = np.concatenate([
                    fusion.visual, fusion.imu_heave[None],
                    fusion.imu_acc[None],
                ], axis=1)
                model = (
                    artifact["mean"], artifact["scale"],
                    float(np.asarray(artifact["target_mean"]).reshape(-1)[0]),
                    artifact["coef"],
                )
                from .group_learning_curve import _ridge_predict
                result["prediction"] = float(_ridge_predict(features, model)[0])
                result["feature_shift"] = feature_shift(features, artifact)
                result["imu_source"] = fusion.imu_source
                result["att_ok"] = fusion.att_ok
    if truth is not None and result["prediction"] is not None:
        result["error_s"] = result["prediction"] - float(truth["tp_s"])
    result["frozen_model"] = {
        "artifact": str(artifact_path),
        "manifest": str(manifest_path),
        "artifact_sha256_expected": frozen.get("artifact_sha256"),
    }
    return result


def report(result: dict) -> str:
    lines = [
        "# 真实数据接入审计",
        "",
        f"- 目录：`{result['run']}`",
        f"- 可运行性：`{'GO' if result['readiness'] else 'NO-GO'}`",
        "",
        "## 检查",
        "",
        "| 项目 | 结果 |",
        "|---|---|",
    ]
    for key, value in result["checks"].items():
        lines.append(f"| {key} | {'PASS' if value else 'FAIL'} |")
    lines += ["", "## 冻结模型基线", ""]
    if result["prediction"] is None:
        lines.append("当前输入无法构建冻结模型特征，未产生预测。")
    else:
        lines.append(f"- 预测 Tp：`{result['prediction']:.3f} s`")
        if result.get("truth"):
            truth = result["truth"]
            lines.append(
                f"- 长记录参考 Tp：`{truth['tp_s']:.3f} s`（"
                f"{truth['duration_s']:.1f} s 记录）")
            if result.get("error_s") is not None:
                lines.append(f"- 预测误差：`{result['error_s']:+.3f} s`")
        lines.append(f"- IMU 来源：`{result.get('imu_source', 'unknown')}`")
        lines.append(
            f"- 姿态稳定：`{'成功' if result.get('att_ok') else '回退 raw'}`")
    if result["feature_shift"]:
        lines += ["", "## 特征分布偏移（相对训练均值）", "",
                  "| 区块 | 平均 |z| | 最大 |z| | |z|>3 比例 |",
                  "|---|---:|---:|---:|"]
        for name, values in result["feature_shift"].items():
            lines.append(
                f"| {name} | {values['mean_abs_z']:.2f} | "
                f"{values['max_abs_z']:.2f} | "
                f"{100*values['fraction_abs_z_gt3']:.1f}% |")
    errors = [
        item for items in result["errors"].values() for item in items
    ]
    if errors:
        lines += ["", "## 阻塞项", ""] + [f"- {item}" for item in errors]
    lines += [
        "",
        "## 口径",
        "",
        "- 本报告只做冻结模型基线推理，不训练、不调参。",
        "- 真实 Tp 参考来自长记录波浪 CSV；90 s 峰值不作为最终标签。",
        "- 特征偏移只作预警，不单独作为精度结论。",
    ]
    return "\n".join(lines)


def _parse_size(text: str) -> tuple[int, int]:
    width, height = text.lower().split("x")
    return int(width), int(height)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument(
        "--artifact", type=Path,
        default=Path("models/tp_core_visual_imu_20261208.npz"))
    parser.add_argument(
        "--manifest", type=Path,
        default=Path("reports/tp_core_freeze_20261208.json"))
    parser.add_argument(
        "--expected-size", type=_parse_size, default=DEFAULT_EXPECTED,
        help="WIDTHxHEIGHT，默认 1920x1080")
    parser.add_argument("--min-truth-seconds", type=float, default=600.0)
    parser.add_argument(
        "--output-json", type=Path,
        default=Path("reports/real_data_audit.json"))
    parser.add_argument(
        "--output-report", type=Path,
        default=Path("reports/real_data_audit.md"))
    args = parser.parse_args(argv)
    result = audit(
        args.run, args.artifact, args.manifest,
        expected_size=args.expected_size,
        min_truth_s=args.min_truth_seconds)
    args.output_json.parent.mkdir(parents=True, exist_ok=True)
    args.output_json.write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    args.output_report.write_text(report(result), encoding="utf-8")
    print(
        f"readiness={'GO' if result['readiness'] else 'NO-GO'} "
        f"prediction={result['prediction']} "
        f"truth={result['truth']['tp_s'] if result['truth'] else None}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
