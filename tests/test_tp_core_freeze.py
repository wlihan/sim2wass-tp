from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np

from viat.tp_core_freeze import _sha256, build_training
from viat.tp_gate3_eval import _bootstrap_mae, _metrics
from viat.tp_imu90_fusion import FusionRun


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


def test_sha256(tmp_path: Path):
    path = tmp_path / "x.bin"
    path.write_bytes(b"abc")
    assert _sha256(path) == hashlib.sha256(b"abc").hexdigest()


def test_build_training_runs_and_shapes():
    runs = [_run(f"g{i}", float(i + 3)) for i in range(6)]
    dev = {f"g{i}" for i in range(6)}
    model, X, truth, group_rows, group_tp, train = build_training(runs, dev)
    assert X.shape == (6, 614)
    assert len(train) == 6
    assert set(group_rows) == dev
    assert truth.tolist() == [3.0, 4.0, 5.0, 6.0, 7.0, 8.0]
    assert group_tp["g5"] == 8.0
    assert np.isfinite(model[3]).all()


def test_gate3_metrics_and_bootstrap():
    target = np.asarray([4.0, 6.0, 8.0, 10.0])
    output = np.asarray([4.2, 5.8, 8.5, 9.5])
    metric = _metrics(target, output)
    assert metric["n"] == 4
    assert metric["mae"] > 0
    assert np.isfinite(metric["r2"])
    boot = _bootstrap_mae(target, output, n_boot=200, seed=1)
    assert boot["ci_low"] <= boot["mae"] <= boot["ci_high"]
