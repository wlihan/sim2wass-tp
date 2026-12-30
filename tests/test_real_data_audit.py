from __future__ import annotations

import csv
from pathlib import Path

import numpy as np

from viat.real_data_audit import (
    estimate_wave_truth,
    feature_shift,
    load_wave_truth,
    preprocess_frames,
    validate_imu,
    validate_manifest,
    validate_poses,
)


def _valid_manifest():
    return {
        "frame_count": 180,
        "dt_s": 0.5,
        "image_width": 1920,
        "image_height": 1080,
        "fx": 1000.0, "fy": 1000.0, "cx": 960.0, "cy": 540.0,
        "camera_imu_time_offset_s": 0.01,
    }


def test_validate_manifest():
    assert validate_manifest(_valid_manifest(), (1920, 1080)) == []
    bad = _valid_manifest()
    bad["frame_count"] = 60
    assert validate_manifest(bad, (1920, 1080))
    bad = _valid_manifest()
    bad["image_width"] = 1280
    assert validate_manifest(bad, (1920, 1080))


def test_valid_imu_and_coverage():
    frame_times = np.arange(180) * 0.5
    time = np.arange(0.0, 90.5, 0.05)
    samples = [{
        "t": float(t), "ax": 0.0, "ay": 9.81, "az": 0.0,
        "gx": 0.0, "gy": 0.0, "gz": 0.0,
    } for t in time]
    assert validate_imu({"samples": samples}, frame_times) == []
    assert validate_imu({"samples": samples[:10]}, frame_times)


def test_validate_poses_count():
    frame_times = np.arange(180) * 0.5
    poses = [{
        "t_s": float(t),
        "cam0_world": np.eye(4).tolist(),
        "boat_pose": {
            "roll_rad": 0.0, "pitch_rad": 0.0,
            "yaw_rad": 0.0, "heave_m": 0.0,
        },
    } for t in frame_times]
    assert validate_poses(poses, frame_times) == []
    assert validate_poses(poses[:10], frame_times)


def test_estimate_wave_truth_peak():
    time = np.arange(0.0, 600.0, 0.5)
    elevation = np.sin(2 * np.pi * time / 8.0)
    result = estimate_wave_truth({"t_s": time, "elevation_m": elevation})
    assert abs(result["tp_s"] - 8.0) < 0.6
    assert result["duration_s"] > 599
    assert result["hs_m"] > 0


def test_load_wave_truth_csv(tmp_path: Path):
    path = tmp_path / "wave.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["t_s", "elevation_m"])
        for index in range(20):
            writer.writerow([index * 0.5, np.sin(index / 3.0)])
    wave = load_wave_truth(path)
    assert len(wave["t_s"]) == 20
    assert len(wave["elevation_m"]) == 20


def test_preprocess_frames_shape():
    frames = np.zeros((2, 120, 200, 3), dtype=np.uint8)
    output = preprocess_frames(frames)
    assert output.shape == (2, 192, 192, 3)
    assert output.dtype == np.uint8


def test_feature_shift_slices_614_dimensions():
    artifact = {
        "mean": np.zeros(614, dtype=float),
        "scale": np.ones(614, dtype=float),
    }
    shift = feature_shift(np.zeros((1, 614), dtype=float), artifact)
    assert shift["overall"]["max_abs_z"] == 0.0
    assert shift["visual"]["max_abs_z"] == 0.0
    assert shift["imu_heave"]["max_abs_z"] == 0.0
