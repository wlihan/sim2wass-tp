"""Higher-resolution temporal spectral features for Tp."""

from __future__ import annotations

import json
import os
from pathlib import Path

import cv2
import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.signal import welch


TEMPORAL_V2_FEATURE_DIM = 291
TEMPORAL_INTERP_FEATURE_DIM = 273


def _subbin_peak(frequency: np.ndarray, power: np.ndarray) -> float:
    index = int(np.argmax(power))
    if 0 < index < len(power) - 1:
        left, center, right = power[index - 1:index + 2]
        denominator = left - 2.0 * center + right
        if abs(denominator) > 1e-20:
            offset = float(np.clip(
                0.5 * (left - right) / denominator, -0.5, 0.5))
            return float(frequency[index] + offset * (
                frequency[1] - frequency[0]))
    return float(frequency[index])


def spectral_features_v2(
    values: np.ndarray, fs: float
) -> tuple[np.ndarray, float]:
    """values: [T,N] -> 7 per-series shapes plus 17 consensus features."""
    frame_count, n_series = values.shape
    nperseg = min(frame_count, 64)
    frequency, psd = welch(
        values,
        fs=fs,
        axis=0,
        nperseg=nperseg,
        noverlap=nperseg // 2,
        nfft=256,
        detrend="linear",
        scaling="density",
    )
    psd = np.maximum(psd, 1e-12)
    normalized = psd / psd.sum(axis=0, keepdims=True)
    frequency = frequency[1:]
    psd = psd[1:]
    normalized = normalized[1:]
    periods = 1.0 / np.maximum(frequency, 1e-6)

    peaks, centroids, entropies, band_power = [], [], [], []
    for column in range(n_series):
        smooth = gaussian_filter1d(psd[:, column], 1.0)
        peak_hz = _subbin_peak(frequency, smooth)
        peaks.append(1.0 / max(peak_hz, 1e-6))
        centroids.append(float(np.sum(normalized[:, column] * periods)))
        q = normalized[:, column]
        entropies.append(float(
            -np.sum(q * np.log(q + 1e-12)) / np.log(len(q))))
        band_power.append([
            float(q[(periods >= lo) & (periods < hi)].sum())
            for lo, hi in ((0, 4), (4, 6), (6, 9), (9, 1e9))
        ])
    peaks = np.asarray(peaks)
    centroids = np.asarray(centroids)
    entropies = np.asarray(entropies)
    band_power = np.asarray(band_power)

    mean_psd = gaussian_filter1d(normalized.mean(axis=1), 1.0)
    direct_hz = _subbin_peak(frequency, mean_psd)
    direct_tp = 1.0 / max(direct_hz, 1e-6)
    direct_centroid = float(np.sum(mean_psd * periods))
    direct_entropy = float(
        -np.sum(mean_psd * np.log(mean_psd + 1e-12)) / np.log(len(mean_psd)))
    log_peak = np.log(np.maximum(peaks, 1e-6))
    mean_log_frequency = float(np.sum(mean_psd * np.log(
        np.maximum(frequency, 1e-6))))
    second_log_frequency = float(np.sum(mean_psd * np.log(
        np.maximum(frequency, 1e-6)) ** 2))
    log_bandwidth = float(np.sqrt(max(
        second_log_frequency - mean_log_frequency ** 2, 0.0)))
    fractions = [
        float(np.mean((peaks >= lo) & (peaks < hi)))
        for lo, hi in ((0, 4), (4, 6), (6, 9), (9, 1e9))
    ]
    mean_bands = [
        float(mean_psd[(periods >= lo) & (periods < hi)].sum())
        for lo, hi in ((0, 4), (4, 6), (6, 9), (9, 1e9))
    ]
    consensus = np.asarray([
        np.log(max(direct_tp, 1e-6)),
        np.log(max(direct_centroid, 1e-6)),
        direct_entropy,
        log_bandwidth,
        mean_log_frequency,
        float(np.mean(log_peak)),
        float(np.std(log_peak)),
        float(np.median(log_peak)),
        float(np.quantile(log_peak, 0.1)),
        float(np.quantile(log_peak, 0.9)),
        *fractions,
        *mean_bands,
    ])
    per_series = np.concatenate([
        peaks, centroids, entropies, band_power.reshape(-1),
    ])
    return np.concatenate([per_series, consensus]).astype(np.float32), direct_tp


def extract_window_features_v2(
    frames: np.ndarray, dt: float
) -> tuple[np.ndarray, float]:
    frame_count = frames.shape[0]
    gray = np.asarray(frames, dtype=np.float32).mean(axis=1) / 255.0
    grid = np.stack([
        cv2.resize(image, (6, 6), interpolation=cv2.INTER_AREA)
        for image in gray
    ])
    global_stats = np.column_stack([
        gray.mean(axis=(1, 2)),
        gray.std(axis=(1, 2)),
        0.5 * (
            np.abs(np.diff(gray, axis=2)).mean(axis=(1, 2))
            + np.abs(np.diff(gray, axis=1)).mean(axis=(1, 2))
        ),
    ])
    temporal = np.concatenate(
        [global_stats, grid.reshape(frame_count, -1)], axis=1)
    return spectral_features_v2(temporal, 1.0 / dt)


def extract_run_features_v2(
    frames: np.ndarray,
    dt: float,
    sequence_length: int,
    stride: int,
) -> tuple[np.ndarray, np.ndarray]:
    rows, direct = [], []
    for start in range(0, len(frames) - sequence_length + 1, max(1, stride)):
        features, tp = extract_window_features_v2(
            frames[start:start + sequence_length], dt)
        rows.append(features)
        direct.append(tp)
    return np.asarray(rows, dtype=np.float32), np.asarray(direct, dtype=np.float32)


def spectral_features_interp(
    values: np.ndarray, fs: float
) -> tuple[np.ndarray, float]:
    """Original 273-dimensional layout with sub-bin peak interpolation."""
    frame_count, n_series = values.shape
    nperseg = min(frame_count, 64)
    frequency, psd = welch(
        values,
        fs=fs,
        axis=0,
        nperseg=nperseg,
        noverlap=nperseg // 2,
        nfft=256,
        detrend="linear",
        scaling="density",
    )
    psd = np.maximum(psd, 1e-12)
    normalized = psd / psd.sum(axis=0, keepdims=True)
    frequency = frequency[1:]
    psd = psd[1:]
    normalized = normalized[1:]
    periods = 1.0 / np.maximum(frequency, 1e-6)
    peaks, centroids, entropies, band_power = [], [], [], []
    for column in range(n_series):
        smooth = gaussian_filter1d(psd[:, column], 1.0)
        peaks.append(1.0 / max(_subbin_peak(frequency, smooth), 1e-6))
        q = normalized[:, column]
        centroids.append(float(np.sum(q * periods)))
        entropies.append(float(
            -np.sum(q * np.log(q + 1e-12)) / np.log(len(q))))
        band_power.append([
            float(q[(periods >= lo) & (periods < hi)].sum())
            for lo, hi in ((0, 4), (4, 6), (6, 9), (9, 1e9))
        ])
    mean_psd = gaussian_filter1d(normalized.mean(axis=1), 1.0)
    direct_tp = 1.0 / max(_subbin_peak(frequency, mean_psd), 1e-6)
    features = np.concatenate([
        np.asarray(peaks), np.asarray(centroids), np.asarray(entropies),
        np.asarray(band_power).reshape(-1),
    ]).astype(np.float32)
    return features, float(direct_tp)


def extract_window_features_interp(
    frames: np.ndarray, dt: float
) -> tuple[np.ndarray, float]:
    frame_count = frames.shape[0]
    gray = np.asarray(frames, dtype=np.float32).mean(axis=1) / 255.0
    grid = np.stack([
        cv2.resize(image, (6, 6), interpolation=cv2.INTER_AREA)
        for image in gray
    ])
    global_stats = np.column_stack([
        gray.mean(axis=(1, 2)),
        gray.std(axis=(1, 2)),
        0.5 * (
            np.abs(np.diff(gray, axis=2)).mean(axis=(1, 2))
            + np.abs(np.diff(gray, axis=1)).mean(axis=(1, 2))
        ),
    ])
    temporal = np.concatenate(
        [global_stats, grid.reshape(frame_count, -1)], axis=1)
    return spectral_features_interp(temporal, 1.0 / dt)


def extract_run_features_interp(
    frames: np.ndarray,
    dt: float,
    sequence_length: int,
    stride: int,
) -> tuple[np.ndarray, np.ndarray]:
    rows, direct = [], []
    for start in range(0, len(frames) - sequence_length + 1, max(1, stride)):
        features, tp = extract_window_features_interp(
            frames[start:start + sequence_length], dt)
        rows.append(features)
        direct.append(tp)
    return np.asarray(rows, dtype=np.float32), np.asarray(direct, dtype=np.float32)


def load_or_build_interp(
    run_dir: str | Path,
    frames: np.ndarray,
    dt: float,
    image_size: int,
    sequence_length: int,
    stride: int,
    crop_bottom: float,
    cam: str,
    cache_dir: str = "cache",
) -> np.ndarray:
    crop = int(round(max(0.0, crop_bottom) * 10000))
    base = (
        Path(run_dir) / cache_dir
        / (
            f"temporal_interp_{cam}_s{image_size}_T{sequence_length}"
            f"_S{stride}_c{crop:05d}"
        )
    )
    feature_path = base.with_suffix(".npy")
    meta_path = base.with_name(base.name + "_meta.json")
    if feature_path.exists() and meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if (
            meta.get("frame_count") == len(frames)
            and meta.get("sequence_length") == sequence_length
            and meta.get("stride") == stride
            and meta.get("feature_dim") == TEMPORAL_INTERP_FEATURE_DIM
        ):
            return np.load(feature_path)
    features, _ = extract_run_features_interp(
        frames, dt, sequence_length, stride)
    feature_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_feature = feature_path.with_name(feature_path.name + ".tmp")
    tmp_meta = meta_path.with_name(meta_path.name + ".tmp")
    with tmp_feature.open("wb") as handle:
        np.save(handle, features)
    tmp_meta.write_text(json.dumps({
        "frame_count": len(frames),
        "image_size": image_size,
        "sequence_length": sequence_length,
        "stride": stride,
        "feature_dim": int(features.shape[1]),
    }, indent=2), encoding="utf-8")
    os.replace(tmp_feature, feature_path)
    os.replace(tmp_meta, meta_path)
    return features


def load_or_build_v2(
    run_dir: str | Path,
    frames: np.ndarray,
    dt: float,
    image_size: int,
    sequence_length: int,
    stride: int,
    crop_bottom: float,
    cam: str,
    cache_dir: str = "cache",
) -> np.ndarray:
    crop = int(round(max(0.0, crop_bottom) * 10000))
    base = (
        Path(run_dir) / cache_dir
        / f"temporal_v2_{cam}_s{image_size}_T{sequence_length}_S{stride}_c{crop:05d}"
    )
    feature_path = base.with_suffix(".npy")
    meta_path = base.with_name(base.name + "_meta.json")
    if feature_path.exists() and meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if (
            meta.get("frame_count") == len(frames)
            and meta.get("sequence_length") == sequence_length
            and meta.get("stride") == stride
            and meta.get("feature_dim") == TEMPORAL_V2_FEATURE_DIM
        ):
            return np.load(feature_path)
    features, _ = extract_run_features_v2(
        frames, dt, sequence_length, stride)
    feature_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_feature = feature_path.with_name(feature_path.name + ".tmp")
    tmp_meta = meta_path.with_name(meta_path.name + ".tmp")
    with tmp_feature.open("wb") as handle:
        np.save(handle, features)
    tmp_meta.write_text(json.dumps({
        "frame_count": len(frames),
        "image_size": image_size,
        "sequence_length": sequence_length,
        "stride": stride,
        "feature_dim": int(features.shape[1]),
    }, indent=2), encoding="utf-8")
    os.replace(tmp_feature, feature_path)
    os.replace(tmp_meta, meta_path)
    return features
