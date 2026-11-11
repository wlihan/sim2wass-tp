"""Motion-compensated spatio-temporal dispersion inversion.

This is a compact classical prototype. Rectified image patches form an
intensity cube I(right, forward, time). A 3-D spatial-temporal FFT is searched
along the deep-water dispersion surface after applying the measured camera
velocity:

    f_encounter = f_intrinsic + k dot U / (2 pi)
    f_intrinsic = sqrt(g |k| / (2 pi))
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import cv2
import numpy as np

from .scale_features import (
    _CORNER_XY,
    _metric_quad,
    _resized_to_original,
)


DISPERSION_FEATURE_DIM = 10


def _common_corners(
    poses: list[dict],
    manifest: dict,
    image_size: int,
    fit: str,
) -> np.ndarray:
    """Choose the farthest crop that stays below the horizon for every frame."""
    top = float(_CORNER_XY[0, 1])
    while True:
        corners = _CORNER_XY.copy()
        corners[:2, 1] = top
        try:
            for pose in poses:
                _metric_quad(
                    np.asarray(pose["cam0_world"], dtype=np.float64),
                    manifest,
                    image_size,
                    fit,
                    corners,
                )
            return corners
        except ValueError:
            if top >= 0.58:
                raise
            top = min(0.58, top + 0.04)


def _warp_cube(
    frames: np.ndarray,
    poses: list[dict],
    manifest: dict,
    image_size: int,
    fit: str,
    patch_size: int = 64,
) -> tuple[np.ndarray, float, float]:
    corners = _common_corners(poses, manifest, image_size, fit)
    source = _resized_to_original(
        corners * np.asarray([image_size, image_size], dtype=np.float64),
        image_size,
        fit,
        int(manifest["image_width"]),
        int(manifest["image_height"]),
    ).astype(np.float32)
    destination = np.asarray([
        [0, 0], [patch_size - 1, 0],
        [patch_size - 1, patch_size - 1], [0, patch_size - 1],
    ], dtype=np.float32)
    homogen = cv2.getPerspectiveTransform(source, destination)
    cube = np.empty((len(frames), patch_size, patch_size), dtype=np.float32)
    widths, heights = [], []
    for i, (frame, pose) in enumerate(zip(frames, poses)):
        width_m, height_m = _metric_quad(
            np.asarray(pose["cam0_world"], dtype=np.float64),
            manifest,
            image_size,
            fit,
            corners,
        )
        gray = np.asarray(frame, dtype=np.float32).mean(axis=0)
        cube[i] = cv2.warpPerspective(
            gray, homogen, (patch_size, patch_size),
            flags=cv2.INTER_AREA, borderMode=cv2.BORDER_REFLECT,
        )
        widths.append(width_m)
        heights.append(height_m)
    return cube, float(np.mean(widths) / patch_size), float(
        np.mean(heights) / patch_size)


def _camera_velocity(poses: list[dict], dt: float) -> tuple[float, float]:
    surge = np.asarray([p["boat_pose"]["surge_m"] for p in poses], dtype=float)
    sway = np.asarray([p["boat_pose"]["sway_m"] for p in poses], dtype=float)
    if len(poses) < 2:
        return 0.0, 0.0
    velocity = np.column_stack([np.diff(surge), np.diff(sway)]) / dt
    mean_velocity = np.median(velocity, axis=0)
    rotation = np.mean(
        [np.asarray(p["cam0_world"], dtype=float)[:3, :3] for p in poses],
        axis=0,
    )
    right = rotation[:, 0].copy()
    forward = rotation[:, 2].copy()
    right[1] = forward[1] = 0.0
    right /= np.linalg.norm(right) + 1e-12
    forward /= np.linalg.norm(forward) + 1e-12
    return (
        float(mean_velocity @ right[[0, 2]]),
        float(mean_velocity @ forward[[0, 2]]),
    )


def extract_window_dispersion(
    frames: np.ndarray,
    poses: list[dict],
    manifest: dict,
    image_size: int,
    fit: str,
    dt: float,
) -> np.ndarray:
    cube, dx, dy = _warp_cube(
        frames, poses, manifest, image_size, fit, patch_size=64)
    cube -= cube.mean(axis=(1, 2), keepdims=True)
    time_window = np.hanning(len(cube)).astype(np.float32)
    space_window = np.outer(
        np.hanning(cube.shape[1]), np.hanning(cube.shape[2])
    ).astype(np.float32)
    cube *= time_window[:, None, None] * space_window[None, :, :]
    power = np.abs(np.fft.fftn(cube)) ** 2
    power = np.fft.fftshift(power, axes=(0, 1, 2))

    frequency = np.fft.fftshift(np.fft.fftfreq(len(cube), d=dt))
    kx = np.fft.fftshift(np.fft.fftfreq(cube.shape[2], d=dx))
    ky = np.fft.fftshift(np.fft.fftfreq(cube.shape[1], d=dy))
    kx_grid, ky_grid = np.meshgrid(kx, ky)
    k = np.hypot(kx_grid, ky_grid)

    # Patch y decreases toward the image top and therefore points forward.
    k_forward = -ky_grid
    intrinsic = np.sqrt(9.81 * k / (2.0 * np.pi))
    u_right, u_forward = _camera_velocity(poses, dt)
    encounter = intrinsic + (
        kx_grid * u_right + k_forward * u_forward
    ) / (2.0 * np.pi)

    valid = (
        (k > 1.0 / 300.0)
        & (k < 1.0 / 3.0)
        & (encounter >= frequency[0])
        & (encounter <= frequency[-1])
    )
    df = float(frequency[1] - frequency[0])
    index = np.rint((encounter - frequency[0]) / df).astype(int)
    valid &= (index >= 0) & (index < len(frequency))
    iy, ix = np.indices(k.shape)
    index = np.clip(index, 0, len(frequency) - 1)
    sampled = power[index, iy, ix]
    noise = float(np.median(power)) + 1e-20
    score = np.where(valid, sampled / noise, -np.inf)
    flat = int(np.argmax(score))
    iy_best, ix_best = np.unravel_index(flat, score.shape)

    wavelength = float(1.0 / max(float(k[iy_best, ix_best]), 1e-9))
    intrinsic_hz = float(np.sqrt(9.81 / (2.0 * np.pi * wavelength)))
    encounter_hz = float(encounter[iy_best, ix_best])
    kx_best = float(kx_grid[iy_best, ix_best])
    kf_best = float(k_forward[iy_best, ix_best])
    norm = np.hypot(kx_best, kf_best) + 1e-12
    speed = float(np.hypot(u_right, u_forward))
    return np.asarray([
        np.log(max(1.0 / intrinsic_hz, 1e-6)),
        np.log(max(wavelength, 1e-6)),
        intrinsic_hz,
        encounter_hz,
        kx_best / norm,
        kf_best / norm,
        np.log(float(score[iy_best, ix_best]) + 1.0),
        u_right,
        u_forward,
        speed,
    ], dtype=np.float32)


def extract_run_dispersion_features(
    run,
    image_size: int,
    sequence_length: int,
    stride: int,
    fit: str,
) -> np.ndarray:
    run_dir = Path(run.path)
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    poses = json.loads(
        (run_dir / "metadata" / "poses.json").read_text(encoding="utf-8"))
    rows = []
    for start in range(0, run.n_frames - sequence_length + 1, max(1, stride)):
        rows.append(extract_window_dispersion(
            run.frames[start:start + sequence_length],
            poses[start:start + sequence_length],
            manifest,
            image_size,
            fit,
            run.dt,
        ))
    return np.asarray(rows, dtype=np.float32)


def load_or_build_dispersion(
    run,
    image_size: int,
    sequence_length: int,
    stride: int,
    fit: str,
    cache_dir: str = "cache",
) -> np.ndarray:
    base = (
        Path(run.path) / cache_dir
        / f"dispersion_s{image_size}_T{sequence_length}_S{stride}_{fit}"
    )
    feature_path = base.with_suffix(".npy")
    meta_path = base.with_name(base.name + "_meta.json")
    if feature_path.exists() and meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if (
            meta.get("frame_count") == run.n_frames
            and meta.get("sequence_length") == sequence_length
            and meta.get("stride") == stride
            and meta.get("feature_dim") == DISPERSION_FEATURE_DIM
        ):
            return np.load(feature_path)

    features = extract_run_dispersion_features(
        run, image_size, sequence_length, stride, fit)
    feature_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_feature = feature_path.with_name(feature_path.name + ".tmp")
    tmp_meta = meta_path.with_name(meta_path.name + ".tmp")
    with tmp_feature.open("wb") as handle:
        np.save(handle, features)
    tmp_meta.write_text(json.dumps({
        "frame_count": run.n_frames,
        "image_size": image_size,
        "sequence_length": sequence_length,
        "stride": stride,
        "fit": fit,
        "feature_dim": int(features.shape[1]),
    }, indent=2), encoding="utf-8")
    os.replace(tmp_feature, feature_path)
    os.replace(tmp_meta, meta_path)
    return features
