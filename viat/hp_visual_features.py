"""High-pass normalized visual features for real fixed-platform imagery.

The frozen 90 s raw model is sensitive to slow illumination drift and sky
regions.  This branch:

1. estimates the horizon and keeps an ocean-only square ROI (WASS);
2. normalizes each frame to zero mean/unit contrast;
3. high-passes each 6x6 grid cell with a 10.5 s moving average;
4. extracts the same 7 spectral descriptors per channel.

The training distribution remains sim; WASS is only a smoke test.
"""

from __future__ import annotations

import cv2
import numpy as np

from .temporal_features import spectral_features


GRID = 6
FEATURE_DIM = (3 + GRID * GRID) * 7


def estimate_horizon(gray: np.ndarray) -> int:
    """Find the strongest sky-to-sea brightness drop in the top half."""
    row = np.asarray(gray, dtype=np.float32).mean(axis=1)
    kernel = np.ones(15, dtype=np.float32) / 15.0
    smooth = np.convolve(row, kernel, mode="same")
    gradient = np.diff(smooth)
    limit = max(16, len(row) // 2)
    return int(np.argmin(gradient[:limit])) + 1


def ocean_square(gray: np.ndarray, horizon: int | None = None) -> np.ndarray:
    if gray.ndim == 3:
        gray = cv2.cvtColor(gray, cv2.COLOR_BGR2GRAY)
    height, width = gray.shape[:2]
    if horizon is None:
        horizon = estimate_horizon(gray)
    top = min(height - 64, horizon + 20)
    size = min(width, height - top)
    x0 = (width - size) // 2
    return gray[top:top + size, x0:x0 + size]


def preprocess_wass_frame(
    gray: np.ndarray, horizon: int | None = None,
) -> np.ndarray:
    square = ocean_square(gray, horizon)
    resized = cv2.resize(
        square, (192, 192), interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(resized, cv2.COLOR_GRAY2RGB)


def hp_window_features(
    frames: np.ndarray,
    dt: float = 0.5,
    highpass_s: float = 10.5,
) -> tuple[np.ndarray, float]:
    """frames [T,3,S,S] uint8 -> (273 features, direct mean-spectrum Tp)."""
    gray = np.asarray(frames, dtype=np.float32).mean(axis=1) / 255.0
    mean = gray.mean(axis=(1, 2), keepdims=True)
    std = gray.std(axis=(1, 2), keepdims=True)
    gray = (gray - mean) / np.maximum(std, 1e-6)
    grid = np.stack([
        cv2.resize(item, (GRID, GRID), interpolation=cv2.INTER_AREA)
        for item in gray
    ])
    global_stats = np.column_stack([
        gray.mean(axis=(1, 2)),
        gray.std(axis=(1, 2)),
        0.5 * (
            np.abs(np.diff(gray, axis=2)).mean(axis=(1, 2))
            + np.abs(np.diff(gray, axis=1)).mean(axis=(1, 2))
        ),
    ])
    signal = np.concatenate(
        [global_stats, grid.reshape(len(gray), -1)], axis=1)
    window = max(3, int(round(highpass_s / dt)))
    if window % 2 == 0:
        window += 1
    pad = window // 2
    moving = np.empty_like(signal)
    kernel = np.ones(window, dtype=np.float32) / window
    for column in range(signal.shape[1]):
        moving[:, column] = np.convolve(
            np.pad(signal[:, column], (pad, pad), mode="edge"),
            kernel, mode="valid")
    highpass = signal - moving
    return spectral_features(
        highpass, 1.0 / dt, nperseg_cap=None)
