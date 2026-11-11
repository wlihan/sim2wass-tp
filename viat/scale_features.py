"""Metric sea-surface scale features from calibrated monocular frames.

The camera is projected onto the mean sea plane using the recorded intrinsics
and camera-to-world pose. A lower-image quadrilateral is warped to a bird's-eye
patch with known meter spacing. Its radial wavenumber spectrum is converted to
spatial wavelength and a deep-water dispersion period candidate.

This is an instantaneous spatial measurement: platform translation changes the
observed patch location but does not Doppler-shift the spatial wavenumber.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import cv2
import numpy as np
from scipy.ndimage import gaussian_filter1d


SCALE_FEATURE_DIM = 37
_CORNER_XY = np.asarray([
    [0.12, 0.10],
    [0.88, 0.10],
    [0.88, 0.98],
    [0.12, 0.98],
], dtype=np.float64)


def _resized_to_original(
    points: np.ndarray,
    image_size: int,
    fit: str,
    width: int,
    height: int,
) -> np.ndarray:
    if fit == "crop":
        side = min(width, height)
        x0 = (width - side) * 0.5
        y0 = (height - side) * 0.5
        scale = side / image_size
        return np.column_stack([
            x0 + points[:, 0] * scale,
            y0 + points[:, 1] * scale,
        ])
    return np.column_stack([
        points[:, 0] * width / image_size,
        points[:, 1] * height / image_size,
    ])


def _ground_intersections(
    pixels: np.ndarray,
    camera_world: np.ndarray,
    fx: float,
    fy: float,
    cx: float,
    cy: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Intersect OpenCV pixel rays with Unity world plane Y=0."""
    rotation = camera_world[:3, :3]
    center = camera_world[:3, 3]
    local = np.column_stack([
        (pixels[:, 0] - cx) / fx,
        -(pixels[:, 1] - cy) / fy,
        np.ones(len(pixels)),
    ])
    rays = local @ rotation.T
    scale = -center[1] / rays[:, 1]
    valid = np.isfinite(scale) & (scale > 0)
    points = center[None, :] + scale[:, None] * rays
    return points, rays, valid


def _metric_quad(
    camera_world: np.ndarray,
    manifest: dict,
    image_size: int,
    fit: str,
    corner_xy: np.ndarray,
) -> tuple[float, float]:
    width = int(manifest["image_width"])
    height = int(manifest["image_height"])
    pixels = _resized_to_original(
        corner_xy * np.asarray([image_size, image_size], dtype=np.float64),
        image_size,
        fit,
        width,
        height,
    )
    points, rays, valid = _ground_intersections(
        pixels,
        camera_world,
        float(manifest["fx"]),
        float(manifest["fy"]),
        float(manifest["cx"]),
        float(manifest["cy"]),
    )
    if not valid.all():
        raise ValueError("image quadrilateral crosses above the horizon")

    rotation = camera_world[:3, :3]
    center = camera_world[:3, 3]
    forward = rotation[:, 2].copy()
    forward[1] = 0.0
    forward /= np.linalg.norm(forward) + 1e-12
    right = np.asarray([forward[2], 0.0, -forward[0]])
    delta = points - center[None, :]
    lateral = delta @ right
    distance = delta @ forward
    width_m = 0.5 * (
        abs(lateral[1] - lateral[0]) + abs(lateral[2] - lateral[3]))
    height_m = 0.5 * (
        abs(distance[3] - distance[0]) + abs(distance[2] - distance[1]))
    return float(width_m), float(height_m)


def _radial_shape(patch: np.ndarray, dx: float, dy: float) -> np.ndarray:
    image = patch.astype(np.float32)
    image -= image.mean()
    image *= np.outer(
        np.hanning(image.shape[0]), np.hanning(image.shape[1]))
    power = np.abs(np.fft.fftshift(np.fft.fft2(image))) ** 2
    fy = np.fft.fftshift(np.fft.fftfreq(image.shape[0], d=dy))
    fx = np.fft.fftshift(np.fft.fftfreq(image.shape[1], d=dx))
    kx, ky = np.meshgrid(fx, fy)
    k = np.hypot(kx, ky)

    # Spatial wavelengths from 2 m to 40 m. The lower bound rejects pixel-scale
    # foam/ripples; the upper bound is below the visible metric patch size.
    wavelength_edges = np.geomspace(2.0, 40.0, 33)
    profile = np.empty(32, dtype=np.float64)
    wavelength_centers = np.sqrt(
        wavelength_edges[:-1] * wavelength_edges[1:])
    for i, (lo, hi) in enumerate(zip(
        wavelength_edges[:-1], wavelength_edges[1:]
    )):
        # wavelength low -> wavenumber high
        k_lo, k_hi = 1.0 / hi, 1.0 / lo
        mask = (k >= k_lo) & (k < k_hi)
        profile[i] = float(power[mask].mean()) if mask.any() else 0.0
    profile = np.maximum(profile, 1e-20)
    profile /= profile.sum()

    smoothed = gaussian_filter1d(profile, 1.0)
    peak_lambda = float(wavelength_centers[int(np.argmax(smoothed))])
    dispersion_tp = float(np.sqrt(2.0 * np.pi * peak_lambda / 9.81))
    entropy = float(-np.sum(
        profile * np.log(profile + 1e-12)) / np.log(len(profile)))

    waveband = (k >= 1.0 / 40.0) & (k <= 0.5)
    weights = power[waveband]
    weight_sum = float(weights.sum()) + 1e-20
    kx_mean = float(np.sum(kx[waveband] * weights) / weight_sum)
    ky_mean = float(np.sum(ky[waveband] * weights) / weight_sum)
    direction = np.asarray([kx_mean, ky_mean])
    direction /= np.linalg.norm(direction) + 1e-12

    mean_profile = np.concatenate([
        profile,
        [
            np.log(peak_lambda),
            np.log(dispersion_tp),
            entropy,
            direction[0],
            direction[1],
        ],
    ])
    return mean_profile.astype(np.float32)


def extract_window_scale(
    frames: np.ndarray,
    poses: list[dict],
    manifest: dict,
    image_size: int,
    fit: str,
) -> np.ndarray:
    picks = np.linspace(0, len(frames) - 1, min(5, len(frames))).astype(int)
    rows = []
    for idx in picks:
        top = float(_CORNER_XY[0, 1])
        while True:
            corner_xy = _CORNER_XY.copy()
            corner_xy[:2, 1] = top
            try:
                width_m, height_m = _metric_quad(
                    np.asarray(poses[idx]["cam0_world"], dtype=np.float64),
                    manifest,
                    image_size,
                    fit,
                    corner_xy,
                )
                break
            except ValueError:
                if top >= 0.58:
                    raise
                top = min(0.58, top + 0.04)
        source = _resized_to_original(
            corner_xy * np.asarray([image_size, image_size], dtype=np.float64),
            image_size,
            fit,
            int(manifest["image_width"]),
            int(manifest["image_height"]),
        )
        destination = np.asarray([
            [0, 0], [127, 0], [127, 127], [0, 127],
        ], dtype=np.float32)
        homography = cv2.getPerspectiveTransform(
            source.astype(np.float32), destination)
        gray = np.asarray(frames[idx], dtype=np.float32).mean(axis=0)
        patch = cv2.warpPerspective(
            gray, homography, (128, 128),
            flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT,
        )
        rows.append(_radial_shape(patch, width_m / 128.0, height_m / 128.0))
    return np.mean(rows, axis=0).astype(np.float32)


def extract_run_scale_features(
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
        rows.append(extract_window_scale(
            run.frames[start:start + sequence_length],
            poses[start:start + sequence_length],
            manifest,
            image_size,
            fit,
        ))
    return np.asarray(rows, dtype=np.float32)


def load_or_build_scale(
    run,
    image_size: int,
    sequence_length: int,
    stride: int,
    fit: str,
    cache_dir: str = "cache",
) -> np.ndarray:
    base = (
        Path(run.path) / cache_dir
        / (
            f"scale_s{image_size}_T{sequence_length}_S{stride}_{fit}"
            f"_top{_CORNER_XY[0, 1]:.2f}"
        )
    )
    feature_path = base.with_suffix(".npy")
    meta_path = base.with_name(base.name + "_meta.json")
    if feature_path.exists() and meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if (
            meta.get("frame_count") == run.n_frames
            and meta.get("sequence_length") == sequence_length
            and meta.get("stride") == stride
            and meta.get("feature_dim") == SCALE_FEATURE_DIM
        ):
            return np.load(feature_path)

    features = extract_run_scale_features(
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
