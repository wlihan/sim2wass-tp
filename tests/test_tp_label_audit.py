from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from viat.tp_label_audit import (
    LabelRow,
    argmax_tp,
    audit_run,
    batch_of,
    label_floor,
    quadratic_tp,
    rebase_predictions,
    summarize,
    window_resolution_check,
)


def test_batch_of_known_prefixes():
    assert batch_of("tpnative_blind_ctrl04a_tp4_x") == "native_blind"
    assert batch_of("tplongwave_blind_long10b_tp10_x") == "longwave_blind"
    assert batch_of("tpval20_ctrl04a_tp4_x") == "tpval20"
    assert batch_of("calib_tp5_x") == "other"


def test_quadratic_tp_recovers_smooth_peak():
    freq = np.linspace(0.02, 0.5, 400)
    center = np.log(1.0 / 9.3)
    psd = np.exp(-0.5 * ((np.log(freq) - center) / 0.06) ** 2)
    assert quadratic_tp(freq, psd) == pytest.approx(9.3, abs=0.05)


def test_argmax_tp_recovers_dominant_sinusoid():
    dt = 0.5
    time = np.arange(180) * dt
    rng = np.random.default_rng(0)
    series = np.sin(2 * np.pi * time / 6.0) + 0.1 * rng.standard_normal(180)
    assert argmax_tp(series, dt, nperseg=180) == pytest.approx(6.0, abs=0.6)


def _write_run(root: Path, name: str, group: str, tp_cmd: float) -> Path:
    run = root / name
    (run / "truth").mkdir(parents=True)
    (run / "params.json").write_text(json.dumps({
        "SIM2WASS_TP": tp_cmd,
        "SIM2WASS_GROUP_ID": group,
    }), encoding="utf-8")
    dt = 0.5
    time = np.arange(180) * dt
    rng = np.random.default_rng(1)
    heave = np.stack([
        0.4 * np.sin(2 * np.pi * time / tp_cmd + phase)
        + 0.05 * rng.standard_normal(len(time))
        for phase in np.linspace(0, 2 * np.pi, 9, endpoint=False)
    ], axis=1)
    world = np.column_stack([
        np.tile(np.arange(3) * 12.0, 3),
        np.repeat(np.arange(3) * 12.0, 3),
    ])
    (run / "truth" / "buoy.json").write_text(json.dumps({
        "count": len(time),
        "dt_s": dt,
        "n_buoys": heave.shape[1],
        "world_xz": world.tolist(),
        "heave_m": heave.tolist(),
    }), encoding="utf-8")
    return run


def test_audit_run_and_summary(tmp_path: Path):
    run = _write_run(tmp_path, "tpval20_synthetic_tp6", "g1", 6.0)
    row = audit_run(run)
    assert row is not None
    assert row.tp_cmd == 6.0
    assert row.tp_buoy == pytest.approx(6.0, abs=0.8)
    assert row.tp_buoy90 == pytest.approx(6.0, abs=0.8)
    assert row.tp_single == pytest.approx(6.0, abs=0.8)

    table = summarize([row])
    assert {item["estimator"] for item in table} == {
        "tp_buoy", "tp_buoy90", "tp_single", "tp_quad90"}
    assert all(item["mae"] < 1.0 for item in table)


def test_label_floor_uses_group_means():
    def row(group, cmd, label):
        return LabelRow(
            run=group, group=group, batch="b", tp_cmd=cmd, hs_m=1.0,
            tp_buoy=label, tp_buoy90=label, tp_single=label,
            tp_quad90=label, n_frames=180, n_buoys=49)

    rows = [
        row("g1", 4.0, 4.5),
        row("g2", 10.0, 9.0),
    ]
    floor = {(item["estimator"], item["subset"]): item
             for item in label_floor(rows, "b")}
    assert floor[("tp_buoy", "all")]["mae"] == pytest.approx(0.75)
    assert floor[("tp_buoy", "long")]["mae"] == pytest.approx(1.0)


def test_rebase_predictions_uses_commanded_truth(tmp_path: Path):
    csv_path = tmp_path / "pred.csv"
    csv_path.write_text(
        "model,group,tp_truth,tp_pred\n"
        "ridge,g1,4.5,4.0\n"
        "ridge,g2,9.0,8.0\n",
        encoding="utf-8",
    )
    table = rebase_predictions(
        csv_path, {"g1": 4.0, "g2": 10.0})
    overall = [item for item in table if item["subset"] == "all"][0]
    assert overall["n"] == 2
    assert overall["mae"] == pytest.approx(1.0)
    assert overall["bias"] == pytest.approx(-1.0)


def test_window_resolution_check_on_synthetic_run(tmp_path: Path):
    run = _write_run(tmp_path, "tpval20_synthetic_tp6", "g1", 6.0)
    result = window_resolution_check(run)
    assert result is not None
    assert result["n_windows"] == 5
    assert result["first_abs_err"] < 1.0
    assert result["mean_abs_err"] < 1.0
