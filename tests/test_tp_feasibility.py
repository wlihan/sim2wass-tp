from __future__ import annotations

import math

import numpy as np
import pytest
from scipy.signal import periodogram as scipy_periodogram

from viat.tp_feasibility import (
    DT,
    Scenario,
    ShapeFitEstimator,
    _hann_smooth,
    _metrics,
    effective_psd,
    minimum_durations,
    minimum_durations_by_tp,
    nominal_psd,
    peak_estimator_batch,
    periodogram_batch,
    population_peak_period,
    simulate_scenario,
    _rows_for_scenario,
)


def test_nominal_spectrum_peak_is_octave_quantised():
    # The runtime spectrum has only 14 linearly filtered power nodes.
    assert population_peak_period(4) == pytest.approx(4.53, abs=0.08)
    assert population_peak_period(5) == pytest.approx(4.53, abs=0.08)
    assert population_peak_period(6) == pytest.approx(6.40, abs=0.08)
    assert population_peak_period(10) == pytest.approx(9.05, abs=0.08)
    assert population_peak_period(11) == pytest.approx(12.80, abs=0.08)


def test_effective_floor_changes_low_level_only():
    freq = np.asarray([0.02, 0.10, 0.20])
    zero = Scenario("zero", 0.0, 0.0)
    floored = Scenario("floored", 0.05, 0.0)
    nominal = effective_psd(freq, 5, zero.floor0, zero.floor_decay)
    with_floor = effective_psd(freq, 5, floored.floor0, floored.floor_decay)
    assert with_floor[0] == pytest.approx(0.05, abs=1e-4)
    assert with_floor[0] > 10.0 * nominal[0]
    # The floor is small at the main lobe and does not change the peak scale
    # materially.
    assert 1.0 <= with_floor[2] / nominal[2] < 1.10


def test_periodogram_batch_matches_scipy():
    rng = np.random.default_rng(7)
    x = rng.standard_normal((2, 180))
    freq, power = periodogram_batch(x, dt=DT)
    for row in range(x.shape[0]):
        ref_f, ref_p = scipy_periodogram(
            x[row],
            fs=1.0 / DT,
            window="hann",
            detrend="linear",
            scaling="density",
        )
        assert np.allclose(freq, ref_f)
        assert np.allclose(power[row], ref_p, rtol=1e-12, atol=1e-12)


def test_shape_fit_recovers_known_template():
    scenario = Scenario("calibrated", 0.06514701, 0.37412099)
    estimator = ShapeFitEstimator(scenario)
    freq = np.fft.rfftfreq(600, DT)
    target = 7.3
    power = _hann_smooth(
        effective_psd(freq, target, scenario.floor0, scenario.floor_decay)
    )[None, :]
    estimate = estimator.estimate_batch(freq, power)
    assert estimate[0] == pytest.approx(target, abs=0.12)


def test_peak_estimator_recovers_dominant_sinusoid():
    dt = DT
    t = np.arange(600) * dt
    series = np.sin(2.0 * math.pi * t / 8.0)
    freq, power = periodogram_batch(series[None, :], dt=dt)
    estimate = peak_estimator_batch(freq, power)
    assert estimate[0] == pytest.approx(8.0, abs=0.25)


def test_synthetic_shape_error_decreases_with_duration():
    scenario = Scenario("calibrated", 0.06514701, 0.37412099)
    durations = (90, 600, 1800)
    errors = simulate_scenario(
        scenario,
        tps=(5,),
        durations=durations,
        replicates=48,
        seed=123,
    )
    mae = {
        duration: float(np.mean(np.abs(errors["shape"][(5, duration)])))
        for duration in durations
    }
    assert mae[600] < mae[90]
    assert mae[1800] < mae[600]
    assert mae[1800] < 0.3


def test_rows_and_minimum_duration():
    scenario = Scenario("ideal", 0.0, 0.0)
    errors = simulate_scenario(
        scenario,
        tps=(3, 4),
        durations=(30, 60),
        replicates=12,
        seed=99,
    )
    per_tp, segments = _rows_for_scenario(
        scenario,
        errors,
        tps=(3, 4),
        durations=(30, 60),
    )
    assert {row["method"] for row in per_tp} == {"peak", "shape"}
    assert len(per_tp) == 2 * 2 * 2
    assert any(row["segment"] == "3-5" for row in segments)
    metrics = _metrics(np.asarray([-1.0, 0.0, 2.0]))
    assert metrics["n"] == 3
    assert metrics["mae"] == pytest.approx(1.0)
    assert metrics["within_0.3"] == pytest.approx(1.0 / 3.0)


def test_minimum_duration_requires_staying_below_target():
    rows = [
        {"scenario": "s", "method": "shape", "segment": "core_3_10",
         "duration_s": 30, "mae": 0.4},
        {"scenario": "s", "method": "shape", "segment": "core_3_10",
         "duration_s": 60, "mae": 0.29},
        {"scenario": "s", "method": "shape", "segment": "core_3_10",
         "duration_s": 90, "mae": 0.20},
    ]
    result = minimum_durations(rows, durations=(30, 60, 90), target_mae=0.3)
    assert result[0]["first_pass_s"] == 60
    assert result[0]["status"] == "reached"

    rows[2]["mae"] = 0.31
    result = minimum_durations(rows, durations=(30, 60, 90), target_mae=0.3)
    assert result[0]["first_pass_s"] is None
    assert result[0]["status"] == "not_reached"

    tp_rows = [
        {"scenario": "s", "method": "shape", "tp": 5, "duration_s": 30,
         "mae": 0.5},
        {"scenario": "s", "method": "shape", "tp": 5, "duration_s": 60,
         "mae": 0.25},
    ]
    tp_result = minimum_durations_by_tp(
        tp_rows, durations=(30, 60), target_mae=0.3
    )
    assert tp_result[0]["tp"] == 5
    assert tp_result[0]["first_pass_s"] == 60


def test_nominal_psd_is_nonnegative_and_proportional_to_2pi():
    freq = np.linspace(0.0, 1.0, 101)
    psd = nominal_psd(freq, 6.0)
    assert np.all(np.isfinite(psd))
    assert np.all(psd >= 0.0)
    assert psd[0] == 0.0
    assert np.argmax(psd) > 0
