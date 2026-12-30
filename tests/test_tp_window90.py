from __future__ import annotations

import numpy as np
import pytest

from viat.tp_window90 import (
    GRID,
    RunFeatures,
    _intersect_quads,
    _masked_signal,
    _stack_signal,
    _variant_matrix,
)


def test_masked_signal_shape_and_ignores_outside():
    gray = np.full((80, 80), 128.0, dtype=np.float32)
    gray[:, 60:] = 255.0
    mask = np.zeros((80, 80), dtype=np.uint8)
    mask[:, :60] = 255
    signal = _masked_signal(gray, mask)
    assert signal.shape == (3 + GRID * GRID,)
    # The right-hand 255 region is outside the mask; the masked mean is 128/255.
    assert signal[0] == pytest.approx(128.0 / 255.0, abs=1e-4)


def test_intersect_quads_area():
    square = np.asarray([[0, 0], [10, 0], [10, 10], [0, 10]], float)
    shifted = square + np.asarray([5.0, 0.0])
    common = _intersect_quads([square, shifted])
    assert abs(float(_polygon_area(common)) - 50.0) < 1e-3


def _polygon_area(points: np.ndarray) -> float:
    x = points[:, 0]
    y = points[:, 1]
    return 0.5 * abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


def test_stack_signal_layout():
    frames = np.zeros((10, 3, 32, 32), dtype=np.uint8)
    signal = _stack_signal(frames)
    assert signal.shape == (10, 3 + GRID * GRID)


def test_variant_matrix_shapes():
    run = RunFeatures(
        name="r", group="g", speed=0.5, tp_cmd=6.0, hs_m=1.0,
        temporal30=np.zeros((4, 273), dtype=np.float32),
        temporal90_raw=np.zeros((1, 273), dtype=np.float32),
        temporal90_att=np.ones((1, 273), dtype=np.float32),
        att_ok=True, att_area_fraction=0.5,
        world_area={30: 0.5, 60: 0.2, 90: 0.0},
    )
    for variant, width in (
        ("temporal30", 273),
        ("temporal90_raw", 273),
        ("temporal90_att", 273),
        ("temporal90_both", 546),
    ):
        X, truth, group_rows, group_tp = _variant_matrix([run], variant)
        assert X.shape[1] == width
        assert set(group_rows) == {"g"}
        assert group_tp["g"] == 6.0
        assert np.all(truth == 6.0)
