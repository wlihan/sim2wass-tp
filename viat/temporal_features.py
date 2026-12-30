"""从图像序列提取并缓存 Tp 相关的粗网格时序谱特征。"""

from __future__ import annotations

import json
import os
from pathlib import Path

import cv2
import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.signal import welch


TEMPORAL_FEATURE_DIM = (3 + 36) * 7


def spectral_features(
    x: np.ndarray, fs: float, nperseg_cap: int | None = 64,
) -> tuple[np.ndarray, float]:
    """x: [T,N]。返回每列谱形状特征，以及列平均谱的峰周期。

    ``nperseg_cap`` 默认 64，保持 30 s 训练缓存的行为不变；传 ``None``
    则用整段窗口，90 s 上下文不会在 32 s 处被截断。
    """
    t, n = x.shape
    nperseg = t if nperseg_cap is None else min(t, nperseg_cap)
    f, p = welch(
        x, fs=fs, axis=0, nperseg=nperseg,
        noverlap=nperseg // 2, detrend="linear", scaling="density",
    )
    p = np.maximum(p, 1e-12)
    pn = p / p.sum(axis=0, keepdims=True)
    fp = f[1:].copy()
    pp = p[1:]

    peak_periods, centroid_periods, entropies = [], [], []
    band_power = np.zeros((n, 4), dtype=np.float64)
    periods = 1.0 / np.maximum(fp, 1e-6)
    for j in range(n):
        pj = gaussian_filter1d(pp[:, j], 1.0)
        if pj.sum() <= 0:
            peak_periods.append(10.0)
            centroid_periods.append(10.0)
            entropies.append(0.0)
            continue
        peak_periods.append(float(1.0 / max(fp[int(np.argmax(pj))], 1e-6)))
        q = pn[1:, j]
        centroid_periods.append(float(np.sum(q / np.maximum(fp, 1e-6))))
        entropies.append(float(-np.sum(q * np.log(q + 1e-12)) / np.log(len(q))))
        for b, (lo, hi) in enumerate(((0, 4), (4, 6), (6, 9), (9, 1e9))):
            band_power[j, b] = q[(periods >= lo) & (periods < hi)].sum()

    pbar = gaussian_filter1d(pn[1:].mean(axis=1), 1.0)
    direct_tp = float(1.0 / max(fp[int(np.argmax(pbar))], 1e-6))
    feats = np.concatenate([
        np.asarray(peak_periods), np.asarray(centroid_periods),
        np.asarray(entropies), band_power.reshape(-1),
    ]).astype(np.float32)
    return feats, direct_tp


def extract_window_features(
    frames: np.ndarray,
    dt: float,
    nperseg_cap: int | None = 64,
) -> tuple[np.ndarray, float]:
    """frames: [T,3,S,S] uint8。"""
    t = frames.shape[0]
    gray = np.asarray(frames, dtype=np.float32).mean(axis=1) / 255.0
    grid = np.stack([
        cv2.resize(g, (6, 6), interpolation=cv2.INTER_AREA)
        for g in gray
    ])
    global_stats = np.column_stack([
        gray.mean(axis=(1, 2)),
        gray.std(axis=(1, 2)),
        0.5 * (
            np.abs(np.diff(gray, axis=2)).mean(axis=(1, 2))
            + np.abs(np.diff(gray, axis=1)).mean(axis=(1, 2))
        ),
    ])
    temporal = np.concatenate([global_stats, grid.reshape(t, -1)], axis=1)
    return spectral_features(temporal, 1.0 / dt, nperseg_cap=nperseg_cap)


def extract_run_features(frames: np.ndarray, dt: float, sequence_length: int,
                         stride: int,
                         nperseg_cap: int | None = 64) -> tuple[np.ndarray, np.ndarray]:
    rows, direct = [], []
    for start in range(0, len(frames) - sequence_length + 1, max(1, stride)):
        f, tp = extract_window_features(
            frames[start:start + sequence_length], dt, nperseg_cap=nperseg_cap)
        rows.append(f)
        direct.append(tp)
    return np.asarray(rows, np.float32), np.asarray(direct, np.float32)


def cache_paths(run_dir: str | Path, image_size: int, sequence_length: int,
                stride: int, crop_bottom: float, cam: str,
                cache_dir: str = "cache") -> tuple[Path, Path]:
    crop = int(round(max(0.0, crop_bottom) * 10000))
    name = f"temporal_{cam}_s{image_size}_T{sequence_length}_S{stride}_c{crop:05d}"
    base = Path(run_dir) / cache_dir / name
    return base.with_suffix(".npy"), base.with_name(base.name + "_meta.json")


def load_or_build(run_dir: str | Path, frames: np.ndarray, dt: float,
                  image_size: int, sequence_length: int, stride: int,
                  crop_bottom: float, cam: str,
                  cache_dir: str = "cache") -> np.ndarray:
    feature_path, meta_path = cache_paths(
        run_dir, image_size, sequence_length, stride, crop_bottom, cam, cache_dir)
    if feature_path.exists() and meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if (meta.get("frame_count") == len(frames)
                and meta.get("sequence_length") == sequence_length
                and meta.get("stride") == stride):
            return np.load(feature_path)

    features, _ = extract_run_features(frames, dt, sequence_length, stride)
    feature_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_feature = feature_path.with_name(feature_path.name + ".tmp")
    tmp_meta = meta_path.with_name(meta_path.name + ".tmp")
    with tmp_feature.open("wb") as fh:
        np.save(fh, features)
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
