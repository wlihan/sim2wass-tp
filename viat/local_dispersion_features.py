"""Local phase-tracking dispersion features for moving monocular video.

Candidate spatial wavenumbers are obtained from the average 2-D spectrum. For
each candidate, the complex Fourier coefficient is tracked over time, its
phase slope gives the encounter frequency, and the candidate is scored against
the deep-water dispersion relation after camera-velocity correction.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np

from .dispersion_features import _camera_velocity, _warp_cube


LOCAL_DISPERSION_FEATURE_DIM = 11


def _spatial_candidates(spatial_power: np.ndarray, kx: np.ndarray, ky: np.ndarray,
                        count: int = 32) -> list[tuple[int, int]]:
    k = np.hypot(kx[None, :], ky[:, None])
    valid = (k >= 1.0 / 300.0) & (k <= 1.0 / 10.0)
    order = np.argsort(np.where(valid, spatial_power, -np.inf).ravel())[::-1]
    chosen = []
    used = np.zeros(spatial_power.shape, dtype=bool)
    for flat in order:
        iy, ix = np.unravel_index(int(flat), spatial_power.shape)
        if not valid[iy, ix] or used[max(0, iy - 2):iy + 3,
                                     max(0, ix - 2):ix + 3].any():
            continue
        chosen.append((iy, ix))
        used[max(0, iy - 2):iy + 3, max(0, ix - 2):ix + 3] = True
        if len(chosen) >= count:
            break
    return chosen


def extract_window_local_dispersion(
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
    space_window = np.outer(
        np.hanning(cube.shape[1]), np.hanning(cube.shape[2])
    ).astype(np.float32)
    cube *= space_window[None, :, :]
    spectrum = np.fft.fftshift(
        np.fft.fft2(cube, axes=(1, 2)), axes=(1, 2))
    spatial_power = np.mean(np.abs(spectrum) ** 2, axis=0)
    kx = np.fft.fftshift(np.fft.fftfreq(cube.shape[2], d=dx))
    ky = np.fft.fftshift(np.fft.fftfreq(cube.shape[1], d=dy))
    candidates = _spatial_candidates(spatial_power, kx, ky)
    if not candidates:
        return np.zeros(LOCAL_DISPERSION_FEATURE_DIM, dtype=np.float32)

    times = (np.arange(len(cube)) - 0.5 * (len(cube) - 1)) * dt
    u_right, u_forward = _camera_velocity(poses, dt)
    best = None
    for iy, ix in candidates:
        coefficient = spectrum[:, iy, ix]
        phase = np.unwrap(np.angle(coefficient))
        slope = float(np.sum(times * (phase - phase.mean()))
                      / max(float(np.sum(times ** 2)), 1e-12))
        encounter_hz = slope / (2.0 * np.pi)
        demod = coefficient * np.exp(-2j * np.pi * encounter_hz * times)
        coherence = float(abs(demod.mean())
                          / (np.mean(np.abs(coefficient)) + 1e-12))
        kx_value = float(kx[ix])
        k_forward = float(-ky[iy])
        k_value = float(np.hypot(kx_value, k_forward))
        dispersion_hz = float(np.sqrt(9.81 * k_value / (2.0 * np.pi)))
        doppler_hz = (
            kx_value * u_right + k_forward * u_forward
        ) / (2.0 * np.pi)
        predicted_encounter = abs(dispersion_hz + doppler_hz)
        consistency = abs(abs(encounter_hz) - predicted_encounter)
        amplitude = float(np.mean(np.abs(coefficient)))
        normalized_amplitude = amplitude / (
            np.sqrt(float(spatial_power.mean())) + 1e-12)
        score = (
            np.log(normalized_amplitude * max(coherence, 1e-6) + 1e-12)
            - 0.5 * (consistency / 0.035) ** 2
        )
        current = (
            float(score), kx_value, k_forward, k_value, dispersion_hz,
            encounter_hz, doppler_hz, consistency, coherence,
            normalized_amplitude,
        )
        if best is None or current[0] > best[0]:
            best = current

    _, kx_value, k_forward, k_value, dispersion_hz, encounter_hz, doppler_hz, \
        consistency, coherence, normalized_amplitude = best
    wavelength = 1.0 / max(k_value, 1e-12)
    phase_doppler_period = (
        1.0 / max(abs(encounter_hz - doppler_hz), 1e-6))
    norm = max(np.hypot(kx_value, k_forward), 1e-12)
    return np.asarray([
        np.log(max(1.0 / dispersion_hz, 1e-6)),
        np.log(max(wavelength, 1e-6)),
        1.0 / dispersion_hz,
        dispersion_hz,
        encounter_hz,
        phase_doppler_period,
        kx_value / norm,
        k_forward / norm,
        coherence,
        consistency,
        normalized_amplitude,
    ], dtype=np.float32)


def extract_run_local_dispersion_features(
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
        rows.append(extract_window_local_dispersion(
            run.frames[start:start + sequence_length],
            poses[start:start + sequence_length],
            manifest,
            image_size,
            fit,
            run.dt,
        ))
    return np.asarray(rows, dtype=np.float32)


def load_or_build_local_dispersion(
    run,
    image_size: int,
    sequence_length: int,
    stride: int,
    fit: str,
    cache_dir: str = "cache",
) -> np.ndarray:
    base = (
        Path(run.path) / cache_dir
        / f"local_dispersion_v2_s{image_size}_T{sequence_length}_S{stride}_{fit}"
    )
    feature_path = base.with_suffix(".npy")
    meta_path = base.with_name(base.name + "_meta.json")
    if feature_path.exists() and meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if (
            meta.get("frame_count") == run.n_frames
            and meta.get("sequence_length") == sequence_length
            and meta.get("stride") == stride
            and meta.get("feature_dim") == LOCAL_DISPERSION_FEATURE_DIM
        ):
            return np.load(feature_path)
    features = extract_run_local_dispersion_features(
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
