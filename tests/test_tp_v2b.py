from __future__ import annotations

import numpy as np

from viat.tp_imu90_fusion import FusionRun
from viat.tp_v2b import _group_rows, _predict_groups


def _run(group: str, tp: float) -> FusionRun:
    frequency = np.linspace(0.0, 1.0, 91)
    visual = np.zeros((1, 546), dtype=np.float32)
    visual[0, 0] = tp
    return FusionRun(
        name=f"r_{group}", group=group, tp_cmd=tp, hs_m=1.0, speed=0.5,
        imu_source="pose-derived", visual=visual,
        imu_heave=np.full(34, tp, dtype=np.float32),
        imu_acc=np.full(34, tp, dtype=np.float32),
        imu_psd=np.ones(91), buoy_psd=np.ones(91), frequency=frequency,
        boat_true=np.ones(34, dtype=np.float32),
        buoy_true=np.ones(34, dtype=np.float32),
    )


def test_group_rows_and_predict():
    runs = [_run("a", 6.0), _run("b", 8.0), _run("c", 10.0)]
    rows = _group_rows(runs)
    assert set(rows) == {"a", "b", "c"}
    pred = _predict_groups(runs, runs, "visual")
    assert pred.shape == (3,)
    assert np.isfinite(pred).all()
