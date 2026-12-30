from __future__ import annotations

import numpy as np

from viat.wass_real_test import (
    _block_shift,
    estimate_period,
    preprocess_wass_frame,
)


def test_preprocess_wass_frame_shape():
    frame = np.zeros((2058, 2456), dtype=np.uint8)
    output = preprocess_wass_frame(frame)
    assert output.shape == (192, 192, 3)
    assert output.dtype == np.uint8


def test_estimate_period_on_synthetic_sine():
    time = np.arange(0.0, 90.0, 0.1)
    values = np.sin(2 * np.pi * time / 8.0)
    assert abs(estimate_period(time, values, nperseg=900) - 8.0) < 0.5


def test_block_shift_zero_features():
    artifact = {
        "mean": np.zeros(273, dtype=float),
        "scale": np.ones(273, dtype=float),
    }
    shift = _block_shift(np.zeros(273), artifact)
    assert shift["overall"]["max_abs_z"] == 0.0
    assert shift["band_power"]["max_abs_z"] == 0.0
