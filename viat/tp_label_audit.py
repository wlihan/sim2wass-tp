"""T030: audit the reliability of simulated Tp labels without retraining.

The status-quo buoy label (``viat.array_truth``) is a Welch-argmax estimate on
the 49-buoy mean PSD: 64 s segments, gaussian smoothing ``sigma=2`` bins, and
a parabolic peak.  This module compares it against:

``tp_cmd``
    ``SIM2WASS_TP``.  ``BuildPaperBScene.ConfigureSpectrum`` shifts the base
    spectrum so that its peak sits at ``lambda_p = g Tp^2 / (2 pi)``.
    ``OceanWaveSpectrum.GetAmplitude`` uses ``a^2 = 2 * power * domega``, so
    ``10^_powerLog`` is a density over angular frequency and the commanded Tp
    is also the population peak of ``S(omega)``.
``tp_buoy``
    Status-quo label from ``estimate_from_array`` (nperseg 128).
``tp_buoy90``
    Same Welch-argmax estimator on one full 90 s segment (nperseg = n).
``tp_single``
    Median over buoys of the per-buoy status-quo label.  If this tracks the
    array-average label, spatial averaging is not the dominant noise source.
``tp_quad90``
    Local quadratic fit of ``log10 PSD`` against ``log f`` around the 90 s
    peak.  A parametric sanity check: it can remove bin quantization but not
    the finite-record realization variance.

Nothing here trains or changes a model.  Existing prediction CSVs can be
rebased onto ``tp_cmd`` to expose the honest model accuracy against the
population truth.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.signal import welch

from .array_truth import estimate_from_array
from .labeling import detrend


DT = 0.5
GRAVITY = 9.81

ESTIMATORS = ("tp_buoy", "tp_buoy90", "tp_single", "tp_quad90")


@dataclass(frozen=True)
class LabelRow:
    run: str
    group: str
    batch: str
    tp_cmd: float
    hs_m: float
    tp_buoy: float
    tp_buoy90: float
    tp_single: float
    tp_quad90: float
    n_frames: int
    n_buoys: int

    def as_dict(self) -> dict[str, object]:
        return {
            "run": self.run,
            "group": self.group,
            "batch": self.batch,
            "tp_cmd": self.tp_cmd,
            "hs_m": self.hs_m,
            "n_frames": self.n_frames,
            "n_buoys": self.n_buoys,
            **{name: getattr(self, name) for name in ESTIMATORS},
        }


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def batch_of(run_name: str) -> str:
    for prefix, batch in (
        ("tpnative_blind_", "native_blind"),
        ("tplongwave_blind_", "longwave_blind"),
        ("tpval20_", "tpval20"),
        ("tp_native_diag_", "native_diag"),
    ):
        if run_name.startswith(prefix):
            return batch
    return "other"


def mean_psd(
    heave: np.ndarray, dt: float, nperseg: int | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """49-buoy mean Welch PSD using the same conventions as array_truth."""
    heave = np.asarray(heave, dtype=np.float64)
    if heave.ndim != 2:
        raise ValueError("heave must be [n_frames, n_buoys]")
    if nperseg is None:
        nperseg = int(2 ** np.floor(np.log2(min(heave.shape[0], 256))))
    nperseg = int(max(16, min(nperseg, heave.shape[0])))
    total = None
    freq = None
    for column in range(heave.shape[1]):
        freq, psd = welch(
            detrend(heave[:, column]),
            fs=1.0 / dt,
            window="hann",
            nperseg=nperseg,
            noverlap=nperseg // 2,
            detrend=False,
            scaling="density",
        )
        total = psd if total is None else total + psd
    assert total is not None and freq is not None
    return freq, total / heave.shape[1]


def quadratic_tp(
    freq: np.ndarray,
    psd: np.ndarray,
    sigma: float = 1.0,
    half: int = 4,
) -> float:
    """Locate the peak by fitting a quadratic in log f around the coarse peak."""
    smoothed = gaussian_filter1d(np.asarray(psd, dtype=np.float64), sigma)
    smoothed[:2] = 0.0
    peak = int(np.argmax(smoothed))
    low = max(1, peak - half)
    high = min(len(freq) - 1, peak + half + 1)
    if high - low < 5:
        return float(1.0 / freq[peak]) if freq[peak] > 0 else float("nan")
    x = np.log(np.asarray(freq[low:high], dtype=np.float64))
    y = np.log10(np.maximum(
        np.asarray(smoothed[low:high], dtype=np.float64), 1e-30))
    coef, *_ = np.linalg.lstsq(
        np.vstack([x * x, x, np.ones_like(x)]).T, y, rcond=None)
    if coef[0] >= 0:
        return float(1.0 / freq[peak])
    vertex = float(-coef[1] / (2.0 * coef[0]))
    if not (x[0] <= vertex <= x[-1]):
        return float(1.0 / freq[peak])
    return float(1.0 / math.exp(vertex))


def argmax_tp(
    series: np.ndarray, dt: float, nperseg: int = 128
) -> float:
    """Welch-argmax Tp for one buoy (same parameters as array_truth)."""
    nperseg = int(max(16, min(nperseg, len(series))))
    freq, psd = welch(
        detrend(np.asarray(series, dtype=np.float64)),
        fs=1.0 / dt,
        window="hann",
        nperseg=nperseg,
        noverlap=nperseg // 2,
        detrend=False,
        scaling="density",
    )
    smoothed = gaussian_filter1d(psd, 2.0)
    smoothed[:2] = 0.0
    peak = int(np.argmax(smoothed))
    return float(1.0 / freq[peak]) if freq[peak] > 0 else float("nan")


def single_buoy_median(heave: np.ndarray, dt: float, nperseg: int = 128) -> float:
    """Median of the status-quo argmax label computed per buoy."""
    values = [
        argmax_tp(heave[:, column], dt, nperseg=nperseg)
        for column in range(heave.shape[1])
    ]
    return float(np.median(values))


def audit_run(run: Path, group: str | None = None) -> LabelRow | None:
    params_path = run / "params.json"
    buoy_path = run / "truth" / "buoy.json"
    if not params_path.exists() or not buoy_path.exists():
        return None
    params = _read_json(params_path)
    if "SIM2WASS_TP" not in params:
        return None
    buoy = _read_json(buoy_path)
    heave = np.asarray(buoy["heave_m"], dtype=np.float64)
    world = np.asarray(buoy["world_xz"], dtype=np.float64)
    dt = float(buoy["dt_s"])

    status_quo = estimate_from_array(heave, world, dt)
    full = estimate_from_array(heave, world, dt, nperseg=heave.shape[0])
    freq90, psd90 = mean_psd(heave, dt, nperseg=heave.shape[0])
    return LabelRow(
        run=run.name,
        group=str(group or params.get("SIM2WASS_GROUP_ID") or run.name),
        batch=batch_of(run.name),
        tp_cmd=float(params["SIM2WASS_TP"]),
        hs_m=float(status_quo["hs_m"]),
        tp_buoy=float(status_quo["tp_s"]),
        tp_buoy90=float(full["tp_s"]),
        tp_single=single_buoy_median(heave, dt),
        tp_quad90=quadratic_tp(freq90, psd90),
        n_frames=int(heave.shape[0]),
        n_buoys=int(heave.shape[1]),
    )


def discover_runs(
    root: Path, include: Sequence[str] | None = None
) -> list[Path]:
    runs = []
    for params_path in sorted(root.glob("*/params.json")):
        run = params_path.parent
        if include and not run.name.startswith(tuple(include)):
            continue
        if (run / "truth" / "buoy.json").exists():
            runs.append(run)
    return runs


def group_command_map(root: Path) -> dict[str, float]:
    """Map every dataset group id to its commanded Tp."""
    mapping: dict[str, float] = {}
    for params_path in sorted(root.glob("*/params.json")):
        params = _read_json(params_path)
        if "SIM2WASS_TP" not in params:
            continue
        group = params.get("SIM2WASS_GROUP_ID") or params_path.parent.name
        mapping.setdefault(str(group), float(params["SIM2WASS_TP"]))
    return mapping


def summarize(rows: Sequence[LabelRow]) -> list[dict[str, object]]:
    """Within-command dispersion of each label estimator."""
    output = []
    commands = sorted({row.tp_cmd for row in rows})
    for command in commands:
        subset = [row for row in rows if row.tp_cmd == command]
        for estimator in ESTIMATORS:
            values = np.asarray([getattr(row, estimator) for row in subset])
            error = values - command
            output.append({
                "tp_cmd": command,
                "estimator": estimator,
                "n": len(values),
                "mean": float(values.mean()),
                "sd": float(values.std()),
                "min": float(values.min()),
                "max": float(values.max()),
                "bias": float(error.mean()),
                "mae": float(np.abs(error).mean()),
            })
    return output


def label_floor(
    rows: Sequence[LabelRow], batch: str | None = None
) -> list[dict[str, object]]:
    """Group-level |command - label| floor for a batch.

    Model predictions live at group level, so this is the lowest MAE that any
    model could reach against each label even if it predicted ``tp_cmd``
    exactly.
    """
    selected = [row for row in rows if batch is None or row.batch == batch]
    by_group: dict[str, list[LabelRow]] = {}
    for row in selected:
        by_group.setdefault(row.group, []).append(row)
    output = []
    for estimator in ESTIMATORS:
        for tag, keep in (("all", lambda r: True),
                          ("long", lambda r: r.tp_cmd >= 8.0)):
            errors = []
            for group_rows in by_group.values():
                command = group_rows[0].tp_cmd
                if not keep(group_rows[0]):
                    continue
                label = float(np.mean(
                    [getattr(row, estimator) for row in group_rows]))
                errors.append(label - command)
            error = np.asarray(errors)
            output.append({
                "batch": batch or "all",
                "estimator": estimator,
                "subset": tag,
                "n_groups": len(errors),
                "mae": float(np.abs(error).mean()) if len(errors) else float("nan"),
                "bias": float(error.mean()) if len(errors) else float("nan"),
                "sd": float(error.std()) if len(errors) else float("nan"),
            })
    return output


def _metrics(truth: np.ndarray, pred: np.ndarray) -> dict[str, float]:
    truth = np.asarray(truth, dtype=np.float64)
    pred = np.asarray(pred, dtype=np.float64)
    error = pred - truth
    ss_tot = float(np.sum((truth - truth.mean()) ** 2))
    return {
        "n": int(len(truth)),
        "mae": float(np.abs(error).mean()),
        "rmse": float(np.sqrt(np.mean(error ** 2))),
        "bias": float(error.mean()),
        "mape": float(np.mean(np.abs(error) / truth)),
        "within_0p5s": float(np.mean(np.abs(error) <= 0.5)),
        "within_10pct": float(np.mean(np.abs(error) / truth <= 0.1)),
        "r2": float(1.0 - np.sum(error ** 2) / ss_tot)
        if ss_tot > 1e-12 else float("nan"),
    }


def rebase_predictions(
    path: Path, group_command: dict[str, float]
) -> list[dict[str, object]]:
    """Rebase one group-level prediction CSV onto the commanded Tp."""
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        return []
    model_column = "model" if "model" in rows[0] else "method"
    required = {"group", model_column, "tp_pred"}
    if not required.issubset(rows[0]):
        raise ValueError(f"{path}: missing columns {sorted(required)}")

    missing = sorted({
        row["group"] for row in rows if row["group"] not in group_command
    })
    output: list[dict[str, object]] = []
    models = sorted({row[model_column] for row in rows})
    available = [row for row in rows if row["group"] in group_command]
    if not available:
        return output
    for model in models:
        model_rows = [row for row in available if row[model_column] == model]
        if not model_rows:
            continue
        truth = np.asarray([
            group_command[row["group"]] for row in model_rows
        ])
        pred = np.asarray([float(row["tp_pred"]) for row in model_rows])
        for tag, mask in (
            ("all", np.ones(len(truth), dtype=bool)),
            ("long", truth >= 8.0),
        ):
            if mask.sum() < 2:
                continue
            output.append({
                "source": path.name,
                "model": model,
                "subset": tag,
                **_metrics(truth[mask], pred[mask]),
                "missing_groups": len(missing),
            })
    return output


def window_resolution_check(
    run: Path,
    window_frames: int = 60,
    stride: int = 30,
) -> dict[str, object] | None:
    """Buoy-only check: can a short window reproduce this run's 90 s label?

    No camera or model involved.  Each window uses its own mean PSD with
    ``nperseg = window_frames`` (the same cap as ``temporal_features``).
    """
    buoy_path = run / "truth" / "buoy.json"
    params_path = run / "params.json"
    if not buoy_path.exists() or not params_path.exists():
        return None
    params = _read_json(params_path)
    if "SIM2WASS_TP" not in params:
        return None
    buoy = _read_json(buoy_path)
    heave = np.asarray(buoy["heave_m"], dtype=np.float64)
    dt = float(buoy["dt_s"])
    if heave.shape[0] < window_frames:
        return None
    reference = float(estimate_from_array(
        heave, np.asarray(buoy["world_xz"]), dt, nperseg=heave.shape[0])["tp_s"])
    values = []
    for start in range(0, heave.shape[0] - window_frames + 1, stride):
        freq, psd = mean_psd(
            heave[start:start + window_frames], dt, nperseg=window_frames)
        smoothed = gaussian_filter1d(psd, 2.0)
        smoothed[:2] = 0.0
        peak = int(np.argmax(smoothed))
        values.append(float(1.0 / freq[peak]))
    if not values:
        return None
    return {
        "run": run.name,
        "tp_cmd": float(params["SIM2WASS_TP"]),
        "tp_ref90": reference,
        "n_windows": len(values),
        "first_window": values[0],
        "window_mean": float(np.mean(values)),
        "first_abs_err": abs(values[0] - reference),
        "mean_abs_err": abs(float(np.mean(values)) - reference),
    }


def _write_csv(path: Path, rows: Sequence[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            writer.writerow({
                key: (f"{value:.6f}" if isinstance(value, float) else value)
                for key, value in row.items()
            })


def _parse_args(argv: Iterable[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument(
        "--include", nargs="*", default=None,
        help="run-name prefixes to audit (default: every run with buoy truth)")
    parser.add_argument(
        "--frames", type=int, default=180,
        help="only audit runs with this frame count (0: keep all)")
    parser.add_argument("--prediction", type=Path, action="append", default=[])
    parser.add_argument("--output-json", type=Path, required=True)
    parser.add_argument("--output-runs", type=Path, required=True)
    parser.add_argument("--output-summary", type=Path, required=True)
    parser.add_argument("--output-floor", type=Path, required=True)
    parser.add_argument("--output-predictions", type=Path, default=None)
    parser.add_argument("--output-windows", type=Path, default=None)
    parser.add_argument("--window-frames", type=int, default=60)
    parser.add_argument("--stride", type=int, default=30)
    return parser.parse_args(argv)


def main(argv: Iterable[str] | None = None) -> int:
    args = _parse_args(argv)
    runs = discover_runs(args.root, args.include)
    rows: list[LabelRow] = []
    for run in runs:
        row = audit_run(run)
        if row is None:
            continue
        if args.frames and row.n_frames != args.frames:
            continue
        rows.append(row)
    if not rows:
        raise SystemExit("no runs matched")

    summary = summarize(rows)
    floors = []
    for batch in sorted({row.batch for row in rows}):
        floors.extend(label_floor(rows, batch))

    _write_csv(args.output_runs, [row.as_dict() for row in rows])
    _write_csv(args.output_summary, summary)
    _write_csv(args.output_floor, floors)

    rebased = []
    if args.prediction:
        mapping = group_command_map(args.root)
        for path in args.prediction:
            rebased.extend(rebase_predictions(path, mapping))
        if args.output_predictions is None:
            raise SystemExit("--output-predictions is required with --prediction")
        _write_csv(args.output_predictions, rebased)

    windows = []
    if args.output_windows is not None:
        for run in runs:
            row = window_resolution_check(
                run, window_frames=args.window_frames, stride=args.stride)
            if row is not None:
                windows.append(row)
        _write_csv(args.output_windows, windows)

    payload = {
        "root": str(args.root),
        "n_runs": len(rows),
        "n_groups": len({row.group for row in rows}),
        "batches": sorted({row.batch for row in rows}),
        "summary": summary,
        "floor": floors,
        "rebased_predictions": rebased,
        "window_check": windows,
    }
    args.output_json.parent.mkdir(parents=True, exist_ok=True)
    args.output_json.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
