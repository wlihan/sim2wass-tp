"""World-stabilized optical phase-velocity features.

Adjacent frames are projected onto a common absolute sea-plane grid. Camera
translation and rotation are therefore removed geometrically; the remaining
texture translation is an estimate of the wave phase velocity. For deep-water
gravity waves Tp = 2*pi*c/g.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import cv2
import numpy as np

from .scale_features import (
    _CORNER_XY,
    _ground_intersections,
    _resized_to_original,
)


PHASE_VELOCITY_FEATURE_DIM = 8


def _world_quad(
    camera_world: np.ndarray,
    manifest: dict,
    image_size: int,
    fit: str,
    corners: np.ndarray,
) -> np.ndarray:
    source = _resized_to_original(
        corners * np.asarray([image_size, image_size], dtype=np.float64),
        image_size,
        fit,
        int(manifest["image_width"]),
        int(manifest["image_height"]),
    )
    ground, _, valid = _ground_intersections(
        source,
        np.asarray(camera_world, dtype=np.float64),
        float(manifest["fx"]),
        float(manifest["fy"]),
        float(manifest["cx"]),
        float(manifest["cy"]),
    )
    if not valid.all():
        raise ValueError("image quadrilateral crosses above the horizon")
    return ground[:, [0, 2]]


def _common_corners(
    poses: list[dict], manifest: dict, image_size: int, fit: str
) -> np.ndarray:
    top = float(_CORNER_XY[0, 1])
    while True:
        corners = _CORNER_XY.copy()
        corners[:2, 1] = top
        try:
            for pose in poses:
                _world_quad(
                    pose["cam0_world"], manifest, image_size, fit, corners)
            return corners
        except ValueError:
            if top >= 0.58:
                raise
            top = min(0.58, top + 0.04)


def _warp_world_pair(
    frame0: np.ndarray,
    frame1: np.ndarray,
    pose0: dict,
    pose1: dict,
    manifest: dict,
    image_size: int,
    fit: str,
    corners: np.ndarray,
) -> tuple[np.ndarray, np.ndarray] | None:
    quad0 = _world_quad(pose0["cam0_world"], manifest, image_size, fit, corners)
    quad1 = _world_quad(pose1["cam0_world"], manifest, image_size, fit, corners)
    all_points = np.concatenate([quad0, quad1], axis=0)
    low = all_points.min(axis=0)
    high = all_points.max(axis=0)
    span = high - low
    resolution = max(0.3, float(span.max()) / 384.0)
    width = max(8, int(np.ceil(span[0] / resolution)))
    height = max(8, int(np.ceil(span[1] / resolution)))

    source = (
        corners * np.asarray([image_size, image_size], dtype=np.float64)
    ).astype(np.float32)
    warped, masks = [], []
    for frame, pose in ((frame0, pose0), (frame1, pose1)):
        quad = _world_quad(
            pose["cam0_world"], manifest, image_size, fit, corners)
        destination = (quad - low[None, :]) / resolution
        homography = cv2.getPerspectiveTransform(source, destination.astype(np.float32))
        gray = np.asarray(frame, dtype=np.float32).mean(axis=0)
        warped_frame = cv2.warpPerspective(
            gray, homography, (width, height),
            flags=cv2.INTER_AREA, borderValue=0,
        )
        mask = cv2.warpPerspective(
            np.ones_like(gray, dtype=np.uint8), homography, (width, height),
            flags=cv2.INTER_NEAREST, borderValue=0,
        )
        warped.append(warped_frame)
        masks.append(mask)
    common = cv2.erode(masks[0] & masks[1], np.ones((5, 5), np.uint8))
    ys, xs = np.where(common > 0)
    if len(xs) < 400:
        return None
    x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    if x1 - x0 < 16 or y1 - y0 < 16:
        return None
    return (
        warped[0][y0:y1, x0:x1],
        warped[1][y0:y1, x0:x1],
    )


def extract_window_phase_velocity(
    frames: np.ndarray,
    poses: list[dict],
    manifest: dict,
    image_size: int,
    fit: str,
    dt: float,
) -> np.ndarray:
    corners = _common_corners(poses, manifest, image_size, fit)
    speeds, responses, directions = [], [], []
    for i in range(len(frames) - 1):
        pair = _warp_world_pair(
            frames[i], frames[i + 1], poses[i], poses[i + 1],
            manifest, image_size, fit, corners,
        )
        if pair is None:
            continue
        first = cv2.GaussianBlur(pair[0], (0, 0), 1.5)
        second = cv2.GaussianBlur(pair[1], (0, 0), 1.5)
        first -= first.mean()
        second -= second.mean()
        window = cv2.createHanningWindow(first.shape[::-1], cv2.CV_32F)
        (dx, dy), response = cv2.phaseCorrelate(first, second, window)
        displacement = float(np.hypot(dx, dy))
        # phaseCorrelate returns displacement in destination pixels.
        speeds.append(displacement / dt)
        responses.append(float(response))
        if displacement > 1e-6:
            directions.append((dx / displacement, dy / displacement))
        else:
            directions.append((0.0, 0.0))
    if not speeds:
        return np.zeros(PHASE_VELOCITY_FEATURE_DIM, dtype=np.float32)
    speed = np.asarray(speeds, dtype=np.float64)
    response = np.asarray(responses, dtype=np.float64)
    valid = response >= np.quantile(response, 0.5)
    selected_speed = speed[valid] if valid.any() else speed
    selected_direction = [
        direction for direction, keep in zip(directions, valid[:len(directions)])
        if keep
    ]
    phase_speed = float(np.median(selected_speed))
    direction = (
        np.mean(selected_direction, axis=0)
        if selected_direction else np.asarray([1.0, 0.0])
    )
    direction /= np.linalg.norm(direction) + 1e-12
    tp = float(2.0 * np.pi * phase_speed / 9.81)
    return np.asarray([
        np.log(max(tp, 1e-6)),
        phase_speed,
        float(np.std(selected_speed)),
        float(np.median(response)),
        direction[0],
        direction[1],
        float(len(selected_speed)),
        float(np.mean(response >= 0.05)),
    ], dtype=np.float32)


def extract_run_phase_velocity_features(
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
        rows.append(extract_window_phase_velocity(
            run.frames[start:start + sequence_length],
            poses[start:start + sequence_length],
            manifest,
            image_size,
            fit,
            run.dt,
        ))
    return np.asarray(rows, dtype=np.float32)


def load_or_build_phase_velocity(
    run,
    image_size: int,
    sequence_length: int,
    stride: int,
    fit: str,
    cache_dir: str = "cache",
) -> np.ndarray:
    base = (
        Path(run.path) / cache_dir
        / f"phase_velocity_v2_s{image_size}_T{sequence_length}_S{stride}_{fit}"
    )
    feature_path = base.with_suffix(".npy")
    meta_path = base.with_name(base.name + "_meta.json")
    if feature_path.exists() and meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if (
            meta.get("frame_count") == run.n_frames
            and meta.get("sequence_length") == sequence_length
            and meta.get("stride") == stride
            and meta.get("feature_dim") == PHASE_VELOCITY_FEATURE_DIM
        ):
            return np.load(feature_path)
    features = extract_run_phase_velocity_features(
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
