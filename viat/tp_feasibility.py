"""T034: observation-duration feasibility audit for a 0.3 s Tp target.

This module asks a deliberately narrow, oracle-style question:

    Given a noiseless 2 Hz time series from a fixed free-surface point and the
    known simulator spectrum family, how long must the record be before the
    expected group-level MAE against ``tp_cmd`` is at most 0.3 s?

It is not a camera-model experiment.  No images, IMU noise or learned model
are introduced.  Two estimators are compared:

``peak``
    The existing full-record Hann-Welch peak estimator (Gaussian smoothing
    ``sigma=2`` + parabolic interpolation), analogous to ``tp_buoy90``.

``shape``
    A known-shape log-spectrum template fit in the main-lobe band
    0.04--0.40 Hz.  The template family is the simulator's 14-octave shifted
    spectrum, with an optional calibrated white floor.

Two scenarios are evaluated:

``ideal_nominal``
    The nominal linear spectrum only.  This is a theoretical lower bound.

``calibrated_effective``
    The nominal spectrum plus a small white floor fitted to the 49-buoy mean
    PSD of the existing Gate 4 runs.  The floor absorbs the extra broadband
    energy from the current fixed-buoy query (LOD selection and iterative
    displacement inversion) and other non-linear/effective effects.  It is
    an effective-spectrum calibration, not a change to the simulator code.

The runtime spectrum has an important structural property: Crest stores the
14 octave powers as a 14-texel texture and samples finite linear power, so
the population argmax is quantised to octave-centre periods while
``tp_cmd`` remains continuous.  The fractional shift is carried by the
relative powers of neighbouring octaves.  This is why a peak-only estimator
has an irreducible lower bound but a known-shape fit can improve with longer
records.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Sequence

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.optimize import differential_evolution
from scipy.signal.windows import hann


GRAVITY = 9.81
DT = 0.5
FS = 1.0 / DT

NUM_OCTAVES = 14
SMALLEST_WL_POW_2 = -4.0
BASE_PEAK_OCTAVE = 9.0
WIND_SPEED = 150.0
WIND_B = 1.291
WIND_WM_FACTOR = 0.87

# PaperB.ApplySpectrum / BuildPaperBScene.ConfigureSpectrum:
# log10 of the 14 spectral powers at wavelength octave centres.
BASE_POWER_LOG = np.asarray(
    [
        -7.39794,
        -7.39794,
        -6.598513,
        -6.1406407,
        -4.8268056,
        -4.3421416,
        -3.232016,
        -2.909008,
        -2.7731915,
        -2.4056463,
        -2.5869184,
        -4.421911,
        -7.39794,
        -7.39794,
    ],
    dtype=np.float64,
)

# Fitted once on the 40 Gate 4 groups (49-buoy mean PSD, 0.04--0.35 Hz):
# model = normalised_nominal_psd + floor0 * exp(-floor_decay * (Tp - 3)).
# Use ``--calibration-root`` to refit; the defaults make the report usable
# without the (large) Gate 4 data root mounted.
DEFAULT_FLOOR0 = 0.06514701
DEFAULT_FLOOR_DECAY = 0.37412099

DEFAULT_DURATIONS = (30, 60, 90, 120, 180, 240, 300, 450, 600, 900, 1200, 1800)
DEFAULT_TPS = tuple(range(3, 13))
DEFAULT_TARGET_MAE = 0.3

SHAPE_BAND_HZ = (0.04, 0.40)
PEAK_SMOOTH_SIGMA = 2.0

# Candidate grid for the known-shape estimator.  The candidate step (0.05 s)
# is far below the target error (0.3 s).
SHAPE_CANDIDATES = np.round(np.arange(2.5, 12.5001, 0.05), 6)

# Disjoint period bands in whole seconds.  ``3-5`` means Tp in {3, 4}, etc.
SEGMENTS: dict[str, tuple[int, ...]] = {
    "core_3_10": tuple(range(3, 11)),
    "core_8_10": (8, 9, 10),
    "ext_10_12": (11, 12),
    "3-5": (3, 4),
    "5-7": (5, 6),
    "7-9": (7, 8),
    "9-10": (9, 10),
    "11-12": (11, 12),
}


@dataclass(frozen=True)
class Scenario:
    name: str
    floor0: float
    floor_decay: float


def _settings(tp: float) -> tuple[float, np.ndarray]:
    """Return (centre_octave, linear power at the 14 octave centres)."""
    tp = float(tp)
    lambda_p = GRAVITY * tp * tp / (2.0 * math.pi)
    centre = math.log2(lambda_p) + 4.0
    shift = centre - BASE_PEAK_OCTAVE
    source = np.arange(NUM_OCTAVES, dtype=np.float64) - shift
    lower = np.floor(source).astype(int)
    fraction = source - lower
    p0 = BASE_POWER_LOG[np.clip(lower, 0, NUM_OCTAVES - 1)]
    p1 = BASE_POWER_LOG[np.clip(lower + 1, 0, NUM_OCTAVES - 1)]
    power_log = p0 * (1.0 - fraction) + p1 * fraction
    return centre, 10.0**power_log


def nominal_psd(
    freq_hz: np.ndarray | float,
    tp: float,
    wind_speed: float = WIND_SPEED,
) -> np.ndarray:
    """One-sided temporal PSD of the nominal Crest 14-octave spectrum.

    The returned scale contains the ``2*pi`` conversion from angular-frequency
    density to Hz-density.  Only its shape matters for the estimators; the
    absolute scale is cancelled by the generated time series and by the
    profile-scale fit.
    """
    freq = np.asarray(freq_hz, dtype=np.float64)
    _, nodes = _settings(tp)

    omega = 2.0 * math.pi * freq
    wavelength = np.divide(
        2.0 * math.pi * GRAVITY,
        omega * omega,
        out=np.full_like(omega, np.inf, dtype=np.float64),
        where=omega > 0.0,
    )
    # octave centre i has wavelength 2**(i - 4), i.e. log2(wavelength) + 4.
    x = np.clip(np.log2(np.maximum(wavelength, 1e-20)) + 4.0, 0.0, 13.0)
    j0 = np.floor(x).astype(int)
    j1 = np.minimum(j0 + 1, NUM_OCTAVES - 1)
    alpha = x - j0
    # FFTCompute.InitialiseSpectrumHandControls stores linear power and the
    # compute shader samples that texture with linear filtering.
    spectrum = nodes[j0] * (1.0 - alpha) + nodes[j1] * alpha

    wm = WIND_WM_FACTOR * GRAVITY / wind_speed
    omega_safe = np.maximum(omega, 1e-12)
    wind_term = np.exp(-WIND_B * (wm / omega_safe) ** 4)
    psd = 2.0 * math.pi * spectrum * wind_term
    return np.where(freq > 0.0, psd, 0.0)


@lru_cache(maxsize=1024)
def _nominal_peak_scale(tp: float, wind_speed: float = WIND_SPEED) -> float:
    f = np.linspace(0.02, 1.0, 20000)
    return float(np.max(nominal_psd(f, tp, wind_speed=wind_speed)))


def effective_psd(
    freq_hz: np.ndarray | float,
    tp: float,
    floor0: float = DEFAULT_FLOOR0,
    floor_decay: float = DEFAULT_FLOOR_DECAY,
    wind_speed: float = WIND_SPEED,
) -> np.ndarray:
    """Nominal PSD normalised to peak 1 plus a calibrated white floor."""
    raw = nominal_psd(freq_hz, tp, wind_speed=wind_speed)
    scale = _nominal_peak_scale(float(tp), float(wind_speed))
    floor = (
        floor0 * math.exp(-floor_decay * (float(tp) - 3.0))
        if floor0 > 0.0
        else 0.0
    )
    return raw / scale + floor


def population_peak_period(tp: float) -> float:
    """Finite-population peak period of the nominal runtime 14-node spectrum."""
    f = np.linspace(0.02, 1.0, 200000)
    psd = nominal_psd(f, tp)
    return float(1.0 / f[int(np.argmax(psd))])


def _hann_smooth(values: np.ndarray) -> np.ndarray:
    """Expected Hann-window smoothing in periodogram-bin space.

    For a periodic Hann window, its spectral window has weights
    ``[1/6, 2/3, 1/6]`` at lags -1, 0, +1 relative to each DFT bin.
    """
    v = np.asarray(values, dtype=np.float64)
    padded = np.pad(v, (1, 1), mode="edge")
    return (padded[:-2] + 4.0 * padded[1:-1] + padded[2:]) / 6.0


def simulate_series_batch(
    n_replicates: int,
    duration_s: float,
    tp: float,
    scenario: Scenario,
    rng: np.random.Generator,
    *,
    dt: float = DT,
) -> np.ndarray:
    """Generate independent stationary Gaussian free-surface time series."""
    n = int(round(duration_s / dt))
    if n < 8:
        raise ValueError("duration is too short for a periodogram")
    f = np.fft.rfftfreq(n, dt)
    psd = effective_psd(f, tp, scenario.floor0, scenario.floor_decay)
    psd[0] = 0.0

    df = 1.0 / (n * dt)
    n_pos = n // 2 - 1
    z = (
        rng.standard_normal((n_replicates, n_pos))
        + 1j * rng.standard_normal((n_replicates, n_pos))
    ) / math.sqrt(2.0)
    coeff = np.zeros((n_replicates, n // 2 + 1), dtype=np.complex128)
    coeff[:, 1 : n_pos + 1] = (
        n * np.sqrt(psd[1 : n_pos + 1] * df / 2.0)[None, :] * z
    )
    return np.fft.irfft(coeff, n=n, axis=1)


def periodogram_batch(
    series: np.ndarray,
    *,
    dt: float = DT,
) -> tuple[np.ndarray, np.ndarray]:
    """Full-record one-sided Hann periodogram for a batch of time series."""
    x = np.asarray(series, dtype=np.float64)
    if x.ndim == 1:
        x = x[None, :]
    if x.ndim != 2:
        raise ValueError("series must be [replicates, samples]")
    r, n = x.shape
    t = np.arange(n, dtype=np.float64)
    tc = t - t.mean()
    tc2 = float(np.sum(tc * tc))
    slope = np.sum(x * tc, axis=1, keepdims=True) / tc2
    detrended = x - x.mean(axis=1, keepdims=True) - slope * tc

    window = hann(n, sym=False)
    spectrum = np.fft.rfft(detrended * window, axis=1)
    scale = 2.0 * dt / float(np.sum(window * window))
    power = (np.abs(spectrum) ** 2) * scale
    power[:, 0] *= 0.5
    if n % 2 == 0:
        power[:, -1] *= 0.5
    return np.fft.rfftfreq(n, dt), power


def peak_estimator_batch(freq: np.ndarray, power: np.ndarray) -> np.ndarray:
    """Existing full-record Hann-Welch peak estimator for a batch."""
    smoothed = gaussian_filter1d(
        power, sigma=PEAK_SMOOTH_SIGMA, axis=1, mode="nearest"
    )
    smoothed[:, :2] = 0.0
    idx = np.argmax(smoothed, axis=1)
    rows = np.arange(len(power))
    fp = freq[idx].astype(np.float64).copy()
    valid = (idx > 0) & (idx < len(freq) - 1)
    if np.any(valid):
        i = idx[valid]
        a = smoothed[rows[valid], i - 1]
        b = smoothed[rows[valid], i]
        c = smoothed[rows[valid], i + 1]
        denominator = a - 2.0 * b + c
        numerator = 0.5 * (a - c)
        delta = np.divide(
            numerator,
            denominator,
            out=np.zeros_like(numerator),
            where=np.abs(denominator) > 1e-30,
        )
        delta = np.clip(delta, -0.5, 0.5)
        fp[valid] += delta * (freq[1] - freq[0])
    return 1.0 / np.maximum(fp, 1e-12)


class ShapeFitEstimator:
    """Known-shape log-PSD template fit with a profile scale."""

    def __init__(
        self,
        scenario: Scenario,
        *,
        candidates: np.ndarray = SHAPE_CANDIDATES,
        band_hz: tuple[float, float] = SHAPE_BAND_HZ,
        dt: float = DT,
    ) -> None:
        self.scenario = scenario
        self.candidates = np.asarray(candidates, dtype=np.float64)
        self.band_hz = band_hz
        self.dt = dt
        self._cache: dict[int, tuple[np.ndarray, np.ndarray, np.ndarray]] = {}

    def _templates(self, n: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        if n in self._cache:
            return self._cache[n]
        freq = np.fft.rfftfreq(n, self.dt)
        mask = (freq >= self.band_hz[0]) & (freq <= self.band_hz[1])
        rows = []
        for tp in self.candidates:
            psd = effective_psd(
                freq,
                float(tp),
                self.scenario.floor0,
                self.scenario.floor_decay,
            )
            rows.append(_hann_smooth(psd)[mask])
        matrix = np.log(np.maximum(np.asarray(rows), 1e-30))
        matrix -= matrix.mean(axis=1, keepdims=True)
        variance = np.mean(matrix * matrix, axis=1)
        self._cache[n] = (mask, matrix, variance)
        return self._cache[n]

    def estimate_batch(self, freq: np.ndarray, power: np.ndarray) -> np.ndarray:
        if len(freq) < 2 or freq[1] <= 0.0:
            raise ValueError("invalid frequency grid")
        n = int(round(1.0 / (freq[1] * self.dt)))
        mask, templates, template_variance = self._templates(n)
        observed = np.log(np.maximum(power[:, mask], 1e-30))
        observed -= observed.mean(axis=1, keepdims=True)
        bins = observed.shape[1]
        # Expand ||Y - X||^2 = const + ||X||^2 - 2 <Y, X>; the
        # const term depends only on the observation, not the candidate.
        distance = template_variance[None, :] - (
            2.0 * (observed @ templates.T) / bins
        )
        idx = np.argmin(distance, axis=1)
        estimate = self.candidates[idx].astype(np.float64).copy()
        step = float(self.candidates[1] - self.candidates[0])
        for row, i in enumerate(idx):
            if 0 < i < len(self.candidates) - 1:
                y0, y1, y2 = distance[row, i - 1], distance[row, i], distance[row, i + 1]
                denominator = y0 - 2.0 * y1 + y2
                if denominator > 0.0:
                    delta = float(np.clip(0.5 * (y0 - y2) / denominator, -0.5, 0.5))
                    estimate[row] = self.candidates[i] + delta * step
        return estimate


def _metrics(errors: np.ndarray) -> dict[str, float | int]:
    e = np.asarray(errors, dtype=np.float64)
    if e.size == 0:
        return {
            "n": 0,
            "mae": float("nan"),
            "rmse": float("nan"),
            "bias": float("nan"),
            "median_abs": float("nan"),
            "p95_abs": float("nan"),
            "within_0.3": float("nan"),
            "within_0.5": float("nan"),
            "mae_se": float("nan"),
            "mae_ci95_low": float("nan"),
            "mae_ci95_high": float("nan"),
        }
    ae = np.abs(e)
    mae = float(np.mean(ae))
    se = float(np.std(ae, ddof=1) / math.sqrt(len(ae))) if len(ae) > 1 else float("nan")
    return {
        "n": int(len(e)),
        "mae": mae,
        "rmse": float(np.sqrt(np.mean(e * e))),
        "bias": float(np.mean(e)),
        "median_abs": float(np.median(ae)),
        "p95_abs": float(np.quantile(ae, 0.95)),
        "within_0.3": float(np.mean(ae <= 0.3)),
        "within_0.5": float(np.mean(ae <= 0.5)),
        "mae_se": se,
        "mae_ci95_low": max(0.0, mae - 1.96 * se) if math.isfinite(se) else float("nan"),
        "mae_ci95_high": mae + 1.96 * se if math.isfinite(se) else float("nan"),
    }


def simulate_scenario(
    scenario: Scenario,
    tps: Sequence[int],
    durations: Sequence[int],
    replicates: int,
    seed: int,
    *,
    dt: float = DT,
) -> dict[str, dict[tuple[int, int], np.ndarray]]:
    """Run Monte Carlo time-domain simulations and return signed errors."""
    tps = tuple(sorted(int(tp) for tp in tps))
    durations = tuple(sorted(int(d) for d in durations))
    if not tps or not durations or replicates < 1:
        raise ValueError("tps, durations and replicates must be non-empty")
    n_max = int(round(durations[-1] / dt))
    shape_estimator = ShapeFitEstimator(scenario, dt=dt)
    grouped: dict[str, dict[tuple[int, int], np.ndarray]] = {
        "peak": {},
        "shape": {},
    }

    for tp in tps:
        rng = np.random.default_rng(np.random.SeedSequence([int(seed), int(tp)]))
        prefix = simulate_series_batch(
            replicates, durations[-1], float(tp), scenario, rng, dt=dt
        )
        if prefix.shape[1] != n_max:
            raise AssertionError("unexpected synthetic prefix length")
        for duration in durations:
            n = int(round(duration / dt))
            freq, power = periodogram_batch(prefix[:, :n], dt=dt)
            peak = peak_estimator_batch(freq, power)
            shape = shape_estimator.estimate_batch(freq, power)
            grouped["peak"][(tp, duration)] = peak - float(tp)
            grouped["shape"][(tp, duration)] = shape - float(tp)
    return grouped


def _rows_for_scenario(
    scenario: Scenario,
    errors: dict[str, dict[tuple[int, int], np.ndarray]],
    tps: Sequence[int],
    durations: Sequence[int],
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    per_tp: list[dict[str, object]] = []
    segments: list[dict[str, object]] = []
    for method, by_cell in errors.items():
        for tp in tps:
            for duration in durations:
                row: dict[str, object] = {
                    "scenario": scenario.name,
                    "method": method,
                    "tp": int(tp),
                    "duration_s": int(duration),
                }
                row.update(_metrics(by_cell[(tp, duration)]))
                per_tp.append(row)

        for segment, segment_tps in SEGMENTS.items():
            missing = [tp for tp in segment_tps if tp not in tps]
            if missing:
                continue
            for duration in durations:
                values = np.concatenate(
                    [by_cell[(tp, duration)] for tp in segment_tps]
                )
                row = {
                    "scenario": scenario.name,
                    "method": method,
                    "segment": segment,
                    "duration_s": int(duration),
                }
                row.update(_metrics(values))
                segments.append(row)
    return per_tp, segments


def minimum_durations(
    segment_rows: Sequence[dict[str, object]],
    durations: Sequence[int],
    target_mae: float,
) -> list[dict[str, object]]:
    """Find the first tested duration whose MAE stays <= target thereafter."""
    durations = tuple(sorted(int(d) for d in durations))
    grouped: dict[tuple[str, str, str], dict[int, float]] = {}
    for row in segment_rows:
        key = (str(row["scenario"]), str(row["method"]), str(row["segment"]))
        grouped.setdefault(key, {})[int(row["duration_s"])] = float(row["mae"])

    output: list[dict[str, object]] = []
    for (scenario, method, segment), by_duration in sorted(grouped.items()):
        first_pass: int | None = None
        for i, duration in enumerate(durations):
            if all(by_duration[d] <= target_mae for d in durations[i:]):
                first_pass = duration
                break
        if first_pass is None:
            status = "not_reached"
            previous = durations[-1]
        else:
            status = "reached"
            idx = durations.index(first_pass)
            previous = durations[idx - 1] if idx > 0 else None
        output.append(
            {
                "scenario": scenario,
                "method": method,
                "segment": segment,
                "target_mae": float(target_mae),
                "first_pass_s": first_pass,
                "previous_tested_s": previous,
                "last_tested_s": durations[-1],
                "status": status,
            }
        )
    return output


def minimum_durations_by_tp(
    per_tp_rows: Sequence[dict[str, object]],
    durations: Sequence[int],
    target_mae: float,
) -> list[dict[str, object]]:
    """Same stability rule as ``minimum_durations``, but for each Tp value."""
    durations = tuple(sorted(int(d) for d in durations))
    grouped: dict[tuple[str, str, int], dict[int, float]] = {}
    for row in per_tp_rows:
        key = (
            str(row["scenario"]),
            str(row["method"]),
            int(row["tp"]),
        )
        grouped.setdefault(key, {})[int(row["duration_s"])] = float(row["mae"])

    output: list[dict[str, object]] = []
    for (scenario, method, tp), by_duration in sorted(grouped.items()):
        first_pass: int | None = None
        for i, duration in enumerate(durations):
            if all(by_duration[d] <= target_mae for d in durations[i:]):
                first_pass = duration
                break
        if first_pass is None:
            previous = durations[-1]
            status = "not_reached"
        else:
            idx = durations.index(first_pass)
            previous = durations[idx - 1] if idx > 0 else None
            status = "reached"
        output.append(
            {
                "scenario": scenario,
                "method": method,
                "tp": int(tp),
                "target_mae": float(target_mae),
                "first_pass_s": first_pass,
                "previous_tested_s": previous,
                "last_tested_s": durations[-1],
                "status": status,
            }
        )
    return output


def _read_run_psds(
    root: Path,
    *,
    dt: float = DT,
    frame_count: int = 180,
) -> list[tuple[float, np.ndarray, str]]:
    """Read one run per params.json and return (tp, mean buoy PSD, run name)."""
    output: list[tuple[float, np.ndarray, str]] = []
    for params_path in sorted(Path(root).glob("*/params.json")):
        run = params_path.parent
        buoy_path = run / "truth" / "buoy.json"
        if not buoy_path.exists():
            continue
        params = json.loads(params_path.read_text(encoding="utf-8"))
        if "SIM2WASS_TP" not in params:
            continue
        if float(params.get("SIM2WASS_FRAMES", frame_count)) < frame_count:
            continue
        buoy = json.loads(buoy_path.read_text(encoding="utf-8"))
        heave = np.asarray(buoy.get("heave_m", []), dtype=np.float64)
        if heave.ndim != 2 or heave.shape[0] < frame_count or heave.shape[1] < 1:
            continue
        _, power = periodogram_batch(heave[:frame_count].T, dt=dt)
        output.append((float(params["SIM2WASS_TP"]), power.mean(axis=0), run.name))
    return output


def calibrate_floor_from_runs(
    root: Path,
    *,
    dt: float = DT,
    frame_count: int = 180,
    band_hz: tuple[float, float] = (0.04, 0.35),
) -> dict[str, object]:
    """Fit the effective white floor on Gate 4 49-buoy mean spectra."""
    runs = _read_run_psds(root, dt=dt, frame_count=frame_count)
    if not runs:
        raise ValueError(f"no usable Tp runs found under {root}")
    freq = np.fft.rfftfreq(frame_count, dt)
    mask = (freq >= band_hz[0]) & (freq <= band_hz[1])

    grouped: dict[float, list[np.ndarray]] = {}
    for tp, mean_psd, _ in runs:
        grouped.setdefault(float(tp), []).append(mean_psd)
    tps = sorted(grouped)
    observed = {
        tp: np.mean(np.asarray(grouped[tp]), axis=0)[mask]
        for tp in tps
    }
    nominal = {}
    for tp in tps:
        psd = effective_psd(freq, tp, 0.0, 0.0, WIND_SPEED)
        smoothed = _hann_smooth(psd)[mask]
        nominal[tp] = smoothed / np.max(smoothed)

    def objective(params: np.ndarray) -> float:
        floor0, floor_decay = float(params[0]), float(params[1])
        total = 0.0
        for tp in tps:
            floor = floor0 * math.exp(-floor_decay * (tp - 3.0))
            model = nominal[tp] + floor
            y = np.log10(
                np.maximum(observed[tp] / np.max(observed[tp]), 1e-30)
            )
            lm = np.log10(np.maximum(model, 1e-30))
            intercept = float(np.mean(y - lm))
            total += float(np.sum((y - (intercept + lm)) ** 2))
        return total / (len(tps) * int(mask.sum()))

    result = differential_evolution(
        objective,
        bounds=[(0.0, 0.2), (0.0, 2.0)],
        seed=20261216,
        tol=1e-11,
        polish=True,
    )
    floor0, floor_decay = float(result.x[0]), float(result.x[1])
    per_tp = []
    for tp in tps:
        floor_ratio = floor0 * math.exp(-floor_decay * (tp - 3.0))
        per_tp.append(
            {
                "tp": tp,
                "n_runs": len(grouped[tp]),
                "floor_ratio": floor_ratio,
            }
        )
    return {
        "floor0": floor0,
        "floor_decay": floor_decay,
        "log10_shape_rmse": math.sqrt(float(result.fun)),
        "n_runs": len(runs),
        "n_tps": len(tps),
        "frame_count": frame_count,
        "dt_s": dt,
        "band_hz": list(band_hz),
        "per_tp": per_tp,
    }


def validate_against_runs(
    root: Path,
    scenario: Scenario,
    *,
    dt: float = DT,
    frame_count: int = 180,
) -> dict[str, object]:
    """Compare 90 s synthetic/model errors with Gate 4 single-buoy records."""
    runs = _read_run_psds(root, dt=dt, frame_count=frame_count)
    if not runs:
        raise ValueError(f"no usable Tp runs found under {root}")
    shape_estimator = ShapeFitEstimator(scenario, dt=dt)
    grouped: dict[float, list[tuple[float, float]]] = {}
    for tp, _, run_name in runs:
        run = Path(root) / run_name
        buoy = json.loads((run / "truth" / "buoy.json").read_text(encoding="utf-8"))
        heave = np.asarray(buoy["heave_m"], dtype=np.float64)[:frame_count]
        freq, power = periodogram_batch(heave.T, dt=dt)
        peak = peak_estimator_batch(freq, power)
        shape = shape_estimator.estimate_batch(freq, power)
        grouped.setdefault(tp, []).append(
            (
                float(np.mean(np.abs(peak - tp))),
                float(np.mean(np.abs(shape - tp))),
            )
        )
    per_tp = []
    for tp in sorted(grouped):
        rows = np.asarray(grouped[tp], dtype=np.float64)
        per_tp.append(
            {
                "tp": tp,
                "n_runs": len(rows),
                "gate4_peak_mae": float(rows[:, 0].mean()),
                "gate4_shape_mae": float(rows[:, 1].mean()),
            }
        )
    return {
        "root": str(root),
        "frame_count": frame_count,
        "dt_s": dt,
        "per_tp": per_tp,
    }


def _write_csv(path: Path, rows: Sequence[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fields = list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    key: f"{value:.6f}" if isinstance(value, float) else value
                    for key, value in row.items()
                }
            )


def _fmt_duration(seconds: int | None) -> str:
    if seconds is None:
        return "—"
    if seconds % 60 == 0:
        return f"{seconds // 60} min"
    return f"{seconds} s"


def _get_row(
    rows: Iterable[dict[str, object]],
    **criteria: object,
) -> dict[str, object] | None:
    for row in rows:
        if all(row.get(key) == value for key, value in criteria.items()):
            return row
    return None


def report_markdown(
    *,
    per_tp: Sequence[dict[str, object]],
    segments: Sequence[dict[str, object]],
    minima: Sequence[dict[str, object]],
    tp_minima: Sequence[dict[str, object]],
    calibration: dict[str, object] | None,
    validation: dict[str, object] | None,
    scenarios: Sequence[Scenario],
    tps: Sequence[int],
    durations: Sequence[int],
    replicates: int,
    seed: int,
    target_mae: float,
) -> str:
    tps = tuple(sorted(int(tp) for tp in tps))
    durations = tuple(sorted(int(d) for d in durations))
    first_duration = durations[0]
    last_duration = durations[-1]
    calibrated = next(
        (s for s in scenarios if s.name == "calibrated_effective"), scenarios[-1]
    )
    ideal = next((s for s in scenarios if s.name == "ideal_nominal"), scenarios[0])

    def seg_lookup(
        scenario: str,
        method: str,
        segment: str,
        duration: int,
    ) -> dict[str, object] | None:
        return _get_row(
            segments,
            scenario=scenario,
            method=method,
            segment=segment,
            duration_s=duration,
        )

    def min_lookup(scenario: str, method: str, segment: str) -> dict[str, object]:
        row = _get_row(
            minima,
            scenario=scenario,
            method=method,
            segment=segment,
        )
        return row if row is not None else {}

    core_cal = seg_lookup(calibrated.name, "shape", "core_3_10", last_duration)
    ideal_check_duration = 90 if 90 in durations else first_duration
    core_ideal = seg_lookup(
        ideal.name, "shape", "core_3_10", ideal_check_duration
    )
    peak_cal = seg_lookup(calibrated.name, "peak", "core_3_10", last_duration)
    calibrated_tp_last = [
        row
        for row in per_tp
        if row.get("scenario") == calibrated.name
        and row.get("method") == "shape"
        and int(row.get("duration_s", -1)) == last_duration
    ]
    all_tp_pass_last = bool(calibrated_tp_last) and all(
        float(row["mae"]) <= target_mae for row in calibrated_tp_last
    )
    all_tp_sentence = (
        f"最后一个已测时长 {_fmt_duration(last_duration)} 下，所有单独 Tp 的 "
        f"shape MAE 也都不高于 `{target_mae:.1f} s`。"
        if all_tp_pass_last
        else f"最后一个已测时长 {_fmt_duration(last_duration)} 下仍有 Tp 的 shape "
        f"MAE 高于 `{target_mae:.1f} s`。"
    )
    calibrated_tp_minima = [
        row
        for row in tp_minima
        if row.get("scenario") == calibrated.name
        and row.get("method") == "shape"
        and int(row.get("tp", -1)) in tps
    ]
    if calibrated_tp_minima and all(
        row.get("status") == "reached" for row in calibrated_tp_minima
    ):
        worst_tp_row = max(
            calibrated_tp_minima,
            key=lambda row: int(row["first_pass_s"]),
        )
        worst_tp_sentence = (
            f"全部单个 Tp 3–12 均达到 `{target_mae:.1f} s` 的首个已测时长为 "
            f"`{_fmt_duration(int(worst_tp_row['first_pass_s']))}`"
            f"（由 Tp={int(worst_tp_row['tp'])} 决定）。"
        )
    else:
        worst_tp_sentence = (
            f"在最后一个已测时长 {_fmt_duration(last_duration)} 下，"
            "并非所有单个 Tp 都达到目标。"
        )
    calibrated_at_90 = seg_lookup(calibrated.name, "shape", "core_3_10", 90)
    calibrated_90_sentence = (
        f"90 s 下即使已知谱形，当前有效谱的 oracle 核心 MAE 仍约 "
        f"`{calibrated_at_90['mae']:.2f} s`。"
        if calibrated_at_90 is not None
        else ""
    )

    lines = [
        "# T034：0.3 s Tp 观测时长可行性审计",
        "",
        "日期：2026-12-16",
        "",
        "## 结论",
        "",
        "- 这是一份**理想观测可行性审计**，不是相机模型成绩。它假设已知仿真谱形、"
        "固定水面点无噪 2 Hz 观测，不含图像、IMU 或模型误差。",
        f"- 在 Gate 4 校准后的当前仿真器有效谱下，已知谱形拟合的核心 3–10 s "
        f"{_fmt_duration(last_duration)} MAE 为 `{core_cal['mae']:.3f} s`。"
        f"{all_tp_sentence}",
        f"- 只看峰值（`tp_buoy90` 同口径）在 {_fmt_duration(last_duration)} 后"
        f"核心 MAE 仍为 `{peak_cal['mae']:.3f} s`，**不是只靠加长观测就能达到 "
        f"{target_mae:.1f} s**。",
        f"- {worst_tp_sentence}",
        f"- 理想线性谱下界更乐观：{_fmt_duration(ideal_check_duration)} 核心 MAE "
        f"为 `{core_ideal['mae']:.3f} s`；但实际固定浮标谱存在额外的宽带能量，"
        "因此这个下界不能直接当成当前仿真器的真实可行值。",
        "",
        "## 口径",
        "",
        f"- 真值：`tp_cmd = SIM2WASS_TP`。目标：组级 MAE ≤ `{target_mae:.1f} s`；"
        "同时报告 `P(|err|≤0.3 s)`、`P95(|err|)` 和 `|err|≤0.5 s`。",
        "- 观测模型：单个固定水面点，`dt = 0.5 s`（2 Hz），时长 "
        f"{_fmt_duration(first_duration)}–{_fmt_duration(last_duration)}；"
        "同一随机实现的前缀用于所有较短时长，减少时长间比较噪声。",
        f"- Monte Carlo：每个 Tp 使用 {replicates} 个独立种子，seed 基值 `{seed}`。",
        "- `peak`：现有全长 Hann-Welch 峰估计（`sigma=2` bins + 抛物线细化），"
        "对应当前 `tp_buoy90` 的估计器。",
        "- `shape`：在 0.04–0.40 Hz 主瓣带对已知谱形模板做对数谱拟合，"
        "每个候选 Tp 只拟合一个整体尺度；这不是学习模型。",
        "",
        "## 谱模型与校准",
        "",
        "名义谱来自 `BuildPaperBScene.ConfigureSpectrum` 的 14 个八度功率平移，"
        "经 Crest FFT 的 `S(omega)` 采样、线性频率插值和深水色散转成时间频率。"
        "由于运行时只有 14 个功率节点并做线性插值，总体谱的峰会被量化到八度节点：",
        "",
        "| tp_cmd | 名义实现谱峰周期 |",
        "|---:|---:|",
    ]
    for tp in tps:
        lines.append(f"| {tp} s | {population_peak_period(tp):.2f} s |")

    lines += [
        "",
        "`calibrated_effective` 在名义谱上只加一个白噪声底 "
        "`b(Tp)=b0*exp(-alpha*(Tp-3))`。该底不是修改模拟器，而是把当前固定浮标"
        "查询（LOD 选择、水平位移反解、非线性展宽）与理想线性谱之间的差异"
        "吸收到有效谱中。",
        "",
    ]
    if calibration is not None:
        lines += [
            f"- 校准数据：Gate 4 的 {calibration['n_runs']} 个 run、"
            f"{calibration['n_tps']} 个 Tp，使用 49-buoy 平均 PSD，"
            f"频带 {calibration['band_hz'][0]:.2f}–{calibration['band_hz'][1]:.2f} Hz。",
            f"- 拟合结果：`b0 = {calibration['floor0']:.5f}`，"
            f"`alpha = {calibration['floor_decay']:.5f}`，"
            f"log10 谱形 RMSE = `{calibration['log10_shape_rmse']:.3f}`。",
        ]
    else:
        lines += [
            f"- 当前使用模块内置的 Gate 4 拟合默认值：`b0={calibrated.floor0:.5f}`，"
            f"`alpha={calibrated.floor_decay:.5f}`。",
        ]

    lines += [
        "",
        "## 各时长结果（核心 3–10 s，组级 MAE）",
        "",
        "| 时长 | 理想谱 shape | 有效谱 shape | 有效谱 peak |",
        "|---:|---:|---:|---:|",
    ]
    for duration in durations:
        a = seg_lookup(ideal.name, "shape", "core_3_10", duration)
        b = seg_lookup(calibrated.name, "shape", "core_3_10", duration)
        c = seg_lookup(calibrated.name, "peak", "core_3_10", duration)
        if a is None or b is None or c is None:
            continue
        lines.append(
            f"| {_fmt_duration(duration)} | {a['mae']:.3f} | "
            f"{b['mae']:.3f} | {c['mae']:.3f} |"
        )

    lines += [
        "",
        "## 首次达到 MAE ≤ 0.3 s 的已测时长",
        "",
        "下表只报告离散测试时长中的首次连续达标值；若没有达标，写为“未达到”。",
        "",
        "| 场景 / 方法 / 分段 | 首次达标 | 判定 |",
        "|---|---:|---|",
    ]
    wanted_minima = [
        ("ideal_nominal", "shape", "core_3_10"),
        ("calibrated_effective", "shape", "core_3_10"),
        ("calibrated_effective", "shape", "3-5"),
        ("calibrated_effective", "shape", "5-7"),
        ("calibrated_effective", "shape", "7-9"),
        ("calibrated_effective", "shape", "9-10"),
        ("calibrated_effective", "shape", "11-12"),
        ("calibrated_effective", "peak", "core_3_10"),
    ]
    for scenario, method, segment in wanted_minima:
        row = min_lookup(scenario, method, segment)
        first = row.get("first_pass_s")
        status = "达到" if row.get("status") == "reached" else "未达到"
        lines.append(
            f"| {scenario} / {method} / {segment} | "
            f"{_fmt_duration(first) if first is not None else '未达到'} | {status} |"
        )
    if calibrated_tp_minima:
        worst_tp_row = (
            max(calibrated_tp_minima, key=lambda row: int(row["first_pass_s"]))
            if all(row.get("status") == "reached" for row in calibrated_tp_minima)
            else None
        )
        if worst_tp_row is not None:
            lines.append(
                f"| {calibrated.name} / shape / 全部单 Tp 最慢项（Tp={int(worst_tp_row['tp'])}） | "
                f"{_fmt_duration(int(worst_tp_row['first_pass_s']))} | 达到 |"
            )

    if validation is not None:
        lines += [
            "",
            "## 90 s 一致性校验（Gate 4 单浮标）",
            "",
            "每个 Gate 4 run 有 49 个浮标；下表先对同一 run 的 49 个浮标取平均"
            "绝对误差，再按 Tp 对 run 取均值。该表用于检查合成器和估计器的量级，"
            "不是独立测试集（白噪声底也在同一批 Gate 4 上校准）。",
            "",
            "| Tp | Gate4 runs | 实际 peak MAE | 合成 peak MAE | 实际 shape MAE | 合成 shape MAE |",
            "|---:|---:|---:|---:|---:|---:|",
        ]
        validation_by_tp = {
            int(row["tp"]): row for row in validation.get("per_tp", [])
        }
        for tp in tps:
            actual = validation_by_tp.get(int(tp))
            synth_shape = _get_row(
                per_tp,
                scenario=calibrated.name,
                method="shape",
                tp=int(tp),
                duration_s=90,
            )
            synth_peak = _get_row(
                per_tp,
                scenario=calibrated.name,
                method="peak",
                tp=int(tp),
                duration_s=90,
            )
            if actual is None or synth_shape is None or synth_peak is None:
                continue
            lines.append(
                f"| {tp} | {int(actual['n_runs'])} | "
                f"{actual['gate4_peak_mae']:.3f} | "
                f"{synth_peak['mae']:.3f} | "
                f"{actual['gate4_shape_mae']:.3f} | "
                f"{synth_shape['mae']:.3f} |"
            )

    lines += [
        "",
        "## 解释",
        "",
        "1. **峰值法为何卡住**：14 个八度节点的峰只能落在离散周期上，"
        "例如 `tp_cmd=5` 的线性谱总体峰靠近 4.5 s，`tp_cmd=10` 靠近 9.1 s。"
        "连续的目标值主要编码在相邻八度的相对功率里，而不是最高柱的位置。",
        "2. **shape 为什么会继续改善**：它利用了主瓣两侧的相对幅度，"
        "因此能区分落在同一峰节点上的不同 `tp_cmd`；90 s 到 30 min 的误差"
        "近似按记录长度下降，但长周期所需时长仍明显更长。",
        "3. **这是 oracle 上界**：本审计没有加入图像/IMU 的域噪声、模型误差、"
        "船体 RAO、船舶运动或真实海面的非高斯性；shape 估计器还知道完整谱形。"
        "它回答的是“信息量够不够”，不是“现有视觉模型能做到”。",
        "4. **白噪声底是校准量，不是随机实现方差**：它由 90 s Gate 4 观测估计并"
        "假设在更长记录上仍然平稳。若其中一部分其实是有限记录效应，则 calibrated "
        "时长偏保守；若实际长记录还存在更强的非线性或 LOD 失真，则仍会偏乐观。"
        "真实可行时长应视为介于 ideal_nominal 与 calibrated_effective 所给值之间，"
        "需要新增长记录仿真才能最终定标。",
        "",
        "## 建议",
        "",
        "- 若 0.3 s 是硬目标：先把观测上下文从 90 s 提升到分钟级，再讨论模型；"
        f"{calibrated_90_sentence}",
        "- 不要继续把“浮标谱峰”当作长周期精度的唯一信号；应把谱形/多尺度"
        "特征纳入模型或标签定义，并先做更长记录的仿真验证。",
        "- 若长期真值仍用 `tp_cmd`，建议先修复或明确记录 14 节点谱纹理造成的"
        "峰量化；否则必须在报告中同时区分 `tp_cmd` 与实现谱峰。",
        "",
        "## 复现",
        "",
        "```bash",
        "/home/lyh/miniconda3/envs/sim2wass/bin/python -m viat.tp_feasibility \\",
        "  --output-prefix reports/tp_feasibility_20261216 \\",
        f"  --replicates {replicates} --seed {seed} \\",
        f"  --durations {','.join(str(d) for d in durations)} \\",
        f"  --tps {','.join(str(tp) for tp in tps)} \\",
        "  --calibration-root /home/lyh/sim2wass_gate4_20261212",
        "```",
        "",
        "原始 CSV 与本 JSON 同名前缀输出。",
    ]
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-prefix",
        type=Path,
        default=Path("reports/tp_feasibility_20261216"),
    )
    parser.add_argument("--replicates", type=int, default=500)
    parser.add_argument("--seed", type=int, default=20261216)
    parser.add_argument(
        "--durations",
        default=",".join(str(x) for x in DEFAULT_DURATIONS),
    )
    parser.add_argument(
        "--tps",
        default=",".join(str(x) for x in DEFAULT_TPS),
    )
    parser.add_argument(
        "--target-mae",
        type=float,
        default=DEFAULT_TARGET_MAE,
    )
    parser.add_argument(
        "--calibration-root",
        type=Path,
        default=None,
        help="Gate 4 root; refits the effective floor and runs 90 s validation.",
    )
    parser.add_argument("--floor0", type=float, default=None)
    parser.add_argument("--floor-decay", type=float, default=None)
    args = parser.parse_args(argv)

    durations = tuple(sorted(int(x) for x in args.durations.split(",") if x))
    tps = tuple(sorted(int(x) for x in args.tps.split(",") if x))
    if args.replicates < 1:
        parser.error("--replicates must be positive")

    calibration: dict[str, object] | None = None
    if args.calibration_root is not None:
        calibration = calibrate_floor_from_runs(
            args.calibration_root,
            dt=DT,
            frame_count=180,
        )
        fitted_floor0 = float(calibration["floor0"])
        fitted_decay = float(calibration["floor_decay"])
    else:
        fitted_floor0 = DEFAULT_FLOOR0
        fitted_decay = DEFAULT_FLOOR_DECAY
    floor0 = args.floor0 if args.floor0 is not None else fitted_floor0
    floor_decay = (
        args.floor_decay if args.floor_decay is not None else fitted_decay
    )

    ideal = Scenario("ideal_nominal", 0.0, 0.0)
    calibrated = Scenario("calibrated_effective", floor0, floor_decay)
    scenarios = (ideal, calibrated)

    all_per_tp: list[dict[str, object]] = []
    all_segments: list[dict[str, object]] = []
    scenario_errors: dict[str, dict[str, dict[tuple[int, int], np.ndarray]]] = {}
    for scenario in scenarios:
        errors = simulate_scenario(
            scenario,
            tps=tps,
            durations=durations,
            replicates=args.replicates,
            seed=args.seed,
        )
        scenario_errors[scenario.name] = errors
        rows, seg_rows = _rows_for_scenario(
            scenario, errors, tps=tps, durations=durations
        )
        all_per_tp.extend(rows)
        all_segments.extend(seg_rows)

    minima = minimum_durations(
        all_segments,
        durations=durations,
        target_mae=args.target_mae,
    )
    tp_minima = minimum_durations_by_tp(
        all_per_tp,
        durations=durations,
        target_mae=args.target_mae,
    )
    validation: dict[str, object] | None = None
    if args.calibration_root is not None:
        validation = validate_against_runs(
            args.calibration_root,
            calibrated,
            dt=DT,
            frame_count=180,
        )

    prefix = Path(args.output_prefix)
    prefix.parent.mkdir(parents=True, exist_ok=True)
    _write_csv(prefix.with_name(prefix.name + "_per_tp.csv"), all_per_tp)
    _write_csv(prefix.with_name(prefix.name + "_segments.csv"), all_segments)
    _write_csv(prefix.with_name(prefix.name + "_minimum_duration.csv"), minima)
    _write_csv(
        prefix.with_name(prefix.name + "_minimum_duration_by_tp.csv"),
        tp_minima,
    )
    report = report_markdown(
        per_tp=all_per_tp,
        segments=all_segments,
        minima=minima,
        tp_minima=tp_minima,
        calibration=calibration,
        validation=validation,
        scenarios=scenarios,
        tps=tps,
        durations=durations,
        replicates=args.replicates,
        seed=args.seed,
        target_mae=args.target_mae,
    )
    prefix.with_suffix(".md").write_text(report, encoding="utf-8")
    payload = {
        "task": "T034",
        "date": "2026-12-16",
        "seed": args.seed,
        "replicates": args.replicates,
        "target_mae_s": args.target_mae,
        "dt_s": DT,
        "durations_s": list(durations),
        "tps": list(tps),
        "shape_band_hz": list(SHAPE_BAND_HZ),
        "scenarios": [asdict(s) for s in scenarios],
        "calibration": calibration,
        "validation": validation,
        "per_tp": all_per_tp,
        "segments": all_segments,
        "minimum_duration": minima,
        "minimum_duration_by_tp": tp_minima,
    }
    prefix.with_suffix(".json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # Brief console summary.
    for scenario in scenarios:
        core_min = _get_row(
            minima,
            scenario=scenario.name,
            method="shape",
            segment="core_3_10",
        )
        if core_min is not None:
            print(
                f"{scenario.name}/shape/core_3_10: "
                f"{core_min['status']} first_pass={core_min['first_pass_s']} s"
            )
    print(f"wrote {prefix}.md, {prefix}.json, and CSV tables")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
