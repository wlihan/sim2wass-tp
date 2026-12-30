from __future__ import annotations

import numpy as np

from viat.temporal_features import (
    TEMPORAL_FEATURE_DIM,
    extract_run_features,
    extract_window_features,
)


def _long_wave_frames(period_s: float = 90.0, dt: float = 0.5) -> np.ndarray:
    frames = np.zeros((180, 3, 192, 192), dtype=np.uint8)
    time = np.arange(180) * dt
    signal = (128 + 40 * np.sin(2 * np.pi * time / period_s))[:, None, None]
    frames[:, 0] = signal.round()
    frames[:, 1:] = frames[:, :1]
    return frames


def test_default_cap_keeps_frozen_64_sample_behaviour():
    frames = _long_wave_frames()
    features, direct = extract_window_features(frames, dt=0.5)
    assert features.shape == (TEMPORAL_FEATURE_DIM,)
    # A 90 s component is below the first resolvable bin of a 32 s segment.
    assert 25.0 < direct < 45.0


def test_full_window_resolves_90s_component():
    frames = _long_wave_frames()
    _, direct = extract_window_features(frames, dt=0.5, nperseg_cap=None)
    assert direct > 60.0


def test_extract_run_features_one_window_for_180_frames():
    frames = _long_wave_frames()
    features, direct = extract_run_features(
        frames, dt=0.5, sequence_length=180, stride=180, nperseg_cap=None)
    assert features.shape == (1, TEMPORAL_FEATURE_DIM)
    assert direct.shape == (1,)
