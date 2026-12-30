from __future__ import annotations

import numpy as np

from viat.tp_window_sweep import (
    SweepRun,
    WINDOW_SECONDS,
    _matrix,
    window_count,
    window_frames,
)


def test_window_frame_and_count_math():
    assert window_frames(25, dt=0.5) == 50
    assert window_frames(90, dt=0.5) == 180
    assert window_count(180, 60) == 5
    assert window_count(180, 180) == 1
    assert window_count(120, 180) == 0


def test_matrix_shapes_per_window():
    run = SweepRun(
        name="r",
        group="g",
        tp_cmd=6.0,
        hs_m=1.0,
        features={
            seconds: np.zeros((window_count(180, window_frames(seconds)), 273),
                              dtype=np.float32)
            for seconds in WINDOW_SECONDS
        },
    )
    for seconds in WINDOW_SECONDS:
        X, truth, group_rows, group_tp = _matrix([run], seconds)
        expected = window_count(180, window_frames(seconds))
        assert X.shape == (expected, 273)
        assert len(truth) == expected
        assert set(group_rows) == {"g"}
        assert group_tp["g"] == 6.0
