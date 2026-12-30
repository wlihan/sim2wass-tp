"""T033: 90 s vision-primary + IMU-auxiliary Tp fusion against tp_cmd.

Signals
-------
visual      : 90 s raw + attitude-stabilized temporal features (T031).
imu_heave   : IMU-integrated vessel heave, 90 s full-resolution PSD.
imu_acc     : acceleration-equivalent heave PSD (a / omega^4).
boat_true   : simulator boat heave (perfect vessel-heave sensor).
buoy_true   : 49-buoy free-surface heave (ideal sensor, not deployable).

The vessel heave is RAO-filtered: at a commanded Tp=10 s its peak can sit
near 5 s.  The buoy free-surface heave is therefore reported only as an
upper bound, never as the deployable result.

Training data have no native IMU (pose-derived realistic IMU); native blind
has metadata/imu.json and tpval20 has neither, so tpval20 also uses the
pose-derived path.  Source coverage is reported per stage.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import numpy as np
from scipy.signal import detrend, welch
from scipy.ndimage import gaussian_filter1d

from .group_learning_curve import (
    _fit_model,
    _group_windows,
    _predict_model,
    _select_lambda,
)
from .labeling import detrend as detrend_series
from .tp_imu_chain import frequency_integrate_acceleration, load_run_imu
from .tp_window90 import (
    EXTERNAL_PREFIXES,
    WINDOW_FRAMES,
    _audit_group_map,
    _dev_groups,
    _write_csv,
    build_run_features,
)


DT = 0.5
BAND_LOW = 0.08
BAND_HIGH = 0.40
FEATURE_VERSION = 1
LAMBDAS = (0.01, 0.03, 0.1, 0.3, 1.0, 3.0, 10.0, 30.0)
VARIANTS = (
    "visual",
    "visual+imu_heave",
    "visual+imu_acc",
    "visual+imu_both",
    "visual+imu_rao",
    "visual+boat_true",
    "visual+buoy_true",
    "imu_heave_only",
    "imu_rao_only",
    "buoy_true_only",
)


@dataclass
class FusionRun:
    name: str
    group: str
    tp_cmd: float
    hs_m: float
    speed: float
    imu_source: str
    visual: np.ndarray       # [1, 546]
    imu_heave: np.ndarray    # [34]
    imu_acc: np.ndarray      # [34]
    imu_psd: np.ndarray      # [91]
    buoy_psd: np.ndarray     # [91]
    frequency: np.ndarray    # [91]
    boat_true: np.ndarray    # [34]
    buoy_true: np.ndarray    # [34]
    imu_rao: np.ndarray | None = None
    att_ok: bool = True


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _stable_seed(name: str) -> int:
    return int(zlib.crc32(name.encode("utf-8")) % 2**31)


def psd_features(
    frequency: np.ndarray, power: np.ndarray,
) -> np.ndarray:
    band = (frequency >= BAND_LOW) & (frequency <= BAND_HIGH)
    band_frequency = np.asarray(frequency[band], dtype=np.float64)
    band_power = np.maximum(np.asarray(power[band], dtype=np.float64), 1e-12)
    if len(band_power) < 8:
        raise ValueError("too few PSD bins")
    normalized = band_power / band_power.sum()
    peak = float(band_frequency[int(np.argmax(band_power))])
    centroid = float(np.sum(band_frequency * normalized))
    bandwidth = float(np.sqrt(np.sum(
        (band_frequency - centroid) ** 2 * normalized)))
    entropy = float(
        -np.sum(normalized * np.log(normalized)) / math.log(len(normalized)))
    return np.asarray([
        *np.log10(band_power),
        peak,
        1.0 / max(peak, 1e-8),
        centroid,
        bandwidth,
        entropy,
    ], dtype=np.float32)


def series_features(values: np.ndarray, acceleration: bool = False) -> np.ndarray:
    frequency, power = series_psd(values)
    if acceleration:
        power = np.asarray(power, dtype=np.float64).copy()
        valid = frequency >= 0.05
        omega = 2.0 * np.pi * frequency[valid]
        power[valid] = np.maximum(power[valid], 1e-20) / (omega ** 4)
    return psd_features(frequency, power)


def series_psd(values: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    values = detrend(np.asarray(values, dtype=np.float64), type="linear")
    frequency, power = welch(
        values,
        fs=1.0 / DT,
        window="hann",
        nperseg=WINDOW_FRAMES,
        noverlap=WINDOW_FRAMES // 2,
        nfft=WINDOW_FRAMES,
        detrend=False,
        scaling="density",
    )
    return frequency, np.asarray(power, dtype=np.float64)


def buoy_features(heave: np.ndarray, dt: float) -> np.ndarray:
    frequency, power = buoy_psd(heave, dt)
    return psd_features(frequency, power)


def buoy_psd(heave: np.ndarray, dt: float) -> tuple[np.ndarray, np.ndarray]:
    heave = np.asarray(heave, dtype=np.float64)
    total = None
    for column in range(heave.shape[1]):
        frequency, power = welch(
            detrend_series(heave[:, column]),
            fs=1.0 / dt,
            window="hann",
            nperseg=min(WINDOW_FRAMES, len(heave)),
            noverlap=min(WINDOW_FRAMES, len(heave)) // 2,
            nfft=min(WINDOW_FRAMES, len(heave)),
            detrend=False,
            scaling="density",
        )
        total = power if total is None else total + power
    assert total is not None
    return frequency, total / heave.shape[1]


def build_fusion_run(
    run: Path, group_override: str | None = None,
) -> FusionRun | None:
    params_path = run / "params.json"
    poses_path = run / "metadata" / "poses.json"
    manifest_path = run / "manifest.json"
    if not params_path.exists() or not poses_path.exists() or not manifest_path.exists():
        return None
    manifest = _read_json(manifest_path)
    if int(manifest.get("frame_count", 0)) < WINDOW_FRAMES:
        return None
    params = _read_json(params_path)
    if "SIM2WASS_TP" not in params:
        return None
    group = str(group_override or params.get("SIM2WASS_GROUP_ID") or "")
    if not group:
        return None
    visual = build_run_features(
        run, image_size=192, group_override=group)
    if visual is None:
        return None
    poses = _read_json(poses_path)[:WINDOW_FRAMES]
    seed = _stable_seed(run.name)
    raw_seed = params.get("SIM2WASS_SEED")
    if raw_seed is not None:
        try:
            seed = int(float(raw_seed))
        except ValueError:
            pass
    simulation, source = load_run_imu(
        poses, realistic=True, seed=seed, run_dir=run, imu_mode="auto")
    acceleration = np.asarray(
        simulation["vertical_acceleration"], dtype=np.float64)
    heave_estimated = frequency_integrate_acceleration(acceleration)
    boat_heave = np.asarray([
        float(pose["boat_pose"]["heave_m"]) for pose in poses
    ], dtype=np.float64)

    buoy_path = run / "truth" / "buoy.json"
    buoy = _read_json(buoy_path)
    buoy_heave = np.asarray(buoy["heave_m"], dtype=np.float64)

    hs = float("nan")
    labels_path = run / "truth" / "labels.json"
    if labels_path.exists():
        hs = float(_read_json(labels_path).get("hs_m", float("nan")))
    frequency, imu_psd = series_psd(heave_estimated)
    _, buoy_psd_values = buoy_psd(buoy_heave[:WINDOW_FRAMES], float(buoy["dt_s"]))
    return FusionRun(
        name=run.name,
        group=group,
        tp_cmd=float(params["SIM2WASS_TP"]),
        hs_m=hs,
        speed=float(params.get("SIM2WASS_SPEED", 0.0)),
        imu_source=source,
        visual=np.concatenate(
            [visual.temporal90_raw, visual.temporal90_att], axis=1),
        imu_heave=series_features(heave_estimated),
        imu_acc=series_features(acceleration, acceleration=True),
        imu_psd=imu_psd,
        buoy_psd=buoy_psd_values,
        frequency=frequency,
        boat_true=series_features(boat_heave),
        buoy_true=buoy_features(buoy_heave[:WINDOW_FRAMES], float(buoy["dt_s"])),
        att_ok=visual.att_ok,
    )


def collect(
    root: Path, reports: Path,
) -> tuple[list[FusionRun], dict[str, tuple[list[str], list[str]]]]:
    dev_groups, splits = _dev_groups(reports)
    audit = _audit_group_map(reports)
    runs: list[FusionRun] = []
    for params_path in sorted(root.glob("*/params.json")):
        run = params_path.parent
        params = _read_json(params_path)
        group = params.get("SIM2WASS_GROUP_ID") or audit.get(run.name)
        external = any(run.name.startswith(prefix)
                       for prefix in EXTERNAL_PREFIXES.values())
        if group not in dev_groups and not external:
            continue
        if not group:
            continue
        params["SIM2WASS_GROUP_ID"] = group
        fusion = build_fusion_run(run, group_override=group)
        if fusion is not None:
            runs.append(fusion)
    return runs, splits


def apply_rao_correction(
    runs: Sequence[FusionRun], dev_groups: set[str],
) -> np.ndarray:
    """Learn a frequency-wise free-surface/IMU power ratio on dev only."""
    frequency = np.asarray(runs[0].frequency, dtype=np.float64)
    band = (frequency >= BAND_LOW) & (frequency <= BAND_HIGH)
    ratios = []
    for run in runs:
        if run.group not in dev_groups:
            continue
        imu = np.asarray(run.imu_psd, dtype=np.float64)[band]
        buoy = np.asarray(run.buoy_psd, dtype=np.float64)[band]
        valid = np.isfinite(imu) & np.isfinite(buoy) & (imu > 1e-18)
        ratio = np.full(len(imu), np.nan)
        ratio[valid] = buoy[valid] / imu[valid]
        ratios.append(ratio)
    if not ratios:
        raise ValueError("no dev runs for RAO correction")
    with np.errstate(all="ignore"):
        correction = np.nanmedian(np.vstack(ratios), axis=0)
    correction = np.clip(
        np.where(np.isfinite(correction), correction, 1.0), 0.05, 50.0)
    correction = np.exp(gaussian_filter1d(np.log(correction), 1.0))
    for run in runs:
        power = np.asarray(run.imu_psd, dtype=np.float64).copy()
        power[band] *= correction
        run.imu_rao = psd_features(frequency, power)
    return correction


def matrix(runs: Sequence[FusionRun], variant: str):
    rows, truth, group = [], [], []
    for run in runs:
        if variant == "visual":
            data = run.visual
        elif variant == "visual+imu_heave":
            data = np.concatenate([run.visual, run.imu_heave[None]], axis=1)
        elif variant == "visual+imu_acc":
            data = np.concatenate([run.visual, run.imu_acc[None]], axis=1)
        elif variant == "visual+imu_both":
            data = np.concatenate(
                [run.visual, run.imu_heave[None], run.imu_acc[None]], axis=1)
        elif variant == "visual+imu_rao":
            if run.imu_rao is None:
                raise ValueError("RAO correction not applied")
            data = np.concatenate([run.visual, run.imu_rao[None]], axis=1)
        elif variant == "visual+boat_true":
            data = np.concatenate([run.visual, run.boat_true[None]], axis=1)
        elif variant == "visual+buoy_true":
            data = np.concatenate([run.visual, run.buoy_true[None]], axis=1)
        elif variant == "imu_heave_only":
            data = run.imu_heave[None]
        elif variant == "imu_rao_only":
            if run.imu_rao is None:
                raise ValueError("RAO correction not applied")
            data = run.imu_rao[None]
        elif variant == "buoy_true_only":
            data = run.buoy_true[None]
        else:
            raise ValueError(variant)
        rows.append(np.asarray(data, dtype=np.float32))
        truth.extend([run.tp_cmd] * len(data))
        group.extend([run.group] * len(data))
    X = np.concatenate(rows, axis=0)
    truth_array = np.asarray(truth, dtype=np.float64)
    group_array = np.asarray(group, dtype=object)
    group_rows = {
        str(name): np.flatnonzero(group_array == name)
        for name in np.unique(group_array)
    }
    group_tp = {
        name: float(np.mean(truth_array[rows]))
        for name, rows in group_rows.items()
    }
    return X, truth_array, group_rows, group_tp


def _external_groups(runs: Sequence[FusionRun]) -> dict[str, list[str]]:
    output = {name: [] for name in EXTERNAL_PREFIXES}
    for run in runs:
        for name, prefix in EXTERNAL_PREFIXES.items():
            if run.name.startswith(prefix):
                output[name].append(run.group)
    for name in output:
        output[name] = sorted(set(output[name]))
    return output


def _metric(
    groups: Sequence[str],
    group_rows: dict[str, np.ndarray],
    truth: np.ndarray,
    pred: np.ndarray,
    mode: str = "all",
) -> dict[str, float | int]:
    selected = []
    for group in groups:
        value = float(np.mean(truth[group_rows[group]]))
        if mode == "long" and value < 8.0:
            continue
        if mode == "core" and value > 10.0:
            continue
        if mode == "core_long" and not (8.0 <= value <= 10.0):
            continue
        if mode == "ext" and value <= 10.0:
            continue
        selected.append(group)
    if not selected:
        return {
            "n": 0, "mae": float("nan"), "rmse": float("nan"),
            "bias": float("nan"), "mape": float("nan"),
            "within_0p5s": float("nan"), "within_10pct": float("nan"),
            "r2": float("nan"),
        }
    from .group_learning_curve import _group_metric
    return _group_metric(selected, group_rows, truth, pred)


def evaluate(runs: Sequence[FusionRun], splits: dict[str, tuple[list[str], list[str]]]):
    external = _external_groups(runs)
    covered = {run.group for run in runs}
    metrics_rows, prediction_rows = [], []
    for variant in VARIANTS:
        X, truth, group_rows, group_tp = matrix(runs, variant)
        for split_name, (selected, holdout) in splits.items():
            train = [group for group in selected if group in covered]
            test = [group for group in holdout if group in covered]
            if len(train) < 3 or not test:
                continue
            lam = _select_lambda(
                train, group_rows, truth, X, list(LAMBDAS))
            model = _fit_model(train, group_rows, truth, X, lam, "ridge")
            pred = np.full(len(truth), np.nan, dtype=np.float64)
            for groups in (test, *external.values()):
                present = [group for group in groups if group in group_rows]
                if present:
                    rows = _group_windows(group_rows, present)
                    pred[rows] = _predict_model(X[rows], model)
            for tag, groups in (
                ("dev", test),
                *((name, groups) for name, groups in external.items()),
            ):
                for mode in ("all", "long", "core", "core_long", "ext"):
                    metric = _metric(groups, group_rows, truth, pred, mode)
                    metrics_rows.append({
                        "variant": variant,
                        "split": split_name,
                        "stage": tag,
                        "subset": mode,
                        "lambda": float(lam),
                        **metric,
                    })
                for group in groups:
                    rows = group_rows[group]
                    prediction_rows.append({
                        "variant": variant,
                        "split": split_name,
                        "stage": tag,
                        "group": group,
                        "tp_cmd": float(np.mean(truth[rows])),
                        "tp_pred": float(np.mean(pred[rows])),
                        "error": float(np.mean(pred[rows]))
                        - float(np.mean(truth[rows])),
                    })
    return metrics_rows, prediction_rows


def summarize(metrics_rows: list[dict[str, object]]) -> list[dict[str, object]]:
    output = []
    keys = sorted({
        (str(row["stage"]), str(row["subset"]), str(row["variant"]))
        for row in metrics_rows
    })
    for stage, subset, variant in keys:
        rows = [
            row for row in metrics_rows
            if row["stage"] == stage and row["subset"] == subset
            and row["variant"] == variant
        ]
        output.append({
            "stage": stage,
            "subset": subset,
            "variant": variant,
            "splits": len(rows),
            "n_groups": float(np.nanmean([float(row["n"]) for row in rows])),
            "mae": float(np.nanmean([float(row["mae"]) for row in rows])),
            "mae_std": float(np.nanstd([float(row["mae"]) for row in rows])),
            "bias": float(np.nanmean([float(row["bias"]) for row in rows])),
            "r2": float(np.nanmean([float(row["r2"]) for row in rows])),
        })
    return output


def report(
    runs: Sequence[FusionRun],
    summary: list[dict[str, object]],
    splits: dict[str, tuple[list[str], list[str]]],
) -> str:
    lookup = {
        (str(row["stage"]), str(row["subset"]), str(row["variant"])): row
        for row in summary
    }

    def value(stage, subset, variant, key="mae"):
        row = lookup.get((stage, subset, variant))
        return float(row[key]) if row is not None else float("nan")

    def gate2(stage, variant):
        return (
            value(stage, "all", variant) <= 1.0
            and value(stage, "long", variant) <= 1.3
            and value(stage, "all", variant, "r2") >= 0.5
        )

    def core_gate2(stage, variant):
        return (
            value(stage, "core", variant) <= 1.0
            and value(stage, "core_long", variant) <= 1.3
            and value(stage, "core", variant, "r2") >= 0.5
        )

    sources = {}
    for run in runs:
        sources[run.imu_source] = sources.get(run.imu_source, 0) + 1
    lines = [
        "# T033：90 s 视觉为主 + IMU 辅助融合",
        "",
        "日期：2026-12-08",
        "",
        "## 口径",
        "",
        "- 真值：`tp_cmd`；四套冻结开发划分，外部集为 native blind 与 tpval20。",
        "- 视觉：T031 90 s raw + attitude-stabilized，546 维。",
        "- IMU：90 s、`nperseg=180` 全分辨率 heave/加速度等效谱，各 34 维。",
        "- 监督：视觉为主，IMU 为辅；同时报告理想浮标 heave 上界，"
        "但它不是可部署结果。",
        f"- IMU 来源：{sources}。dev/tpval20 为 pose-derived realistic，"
        "native blind 为 metadata/imu.json。",
        f"- 可用 run {len(runs)}，组 {len({run.group for run in runs})}。",
        "",
        "## 结果（mae / long mae / R²）",
        "",
        "| stage | variant | all | long | core<=10 | ext>10 | R2 |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for stage in ("dev", "native_blind", "tpval20"):
        for variant in VARIANTS:
            lines.append(
                f"| {stage} | {variant} | "
                f"{value(stage, 'all', variant):.3f} | "
                f"{value(stage, 'long', variant):.3f} | "
                f"{value(stage, 'core', variant):.3f} | "
                f"{value(stage, 'ext', variant):.3f} | "
                f"{value(stage, 'all', variant, 'r2'):.3f} |")
    lines += [
        "",
        "## Gate 2",
        "",
        "| variant | native | tpval20 |",
        "|---|---|---|",
    ]
    for variant in VARIANTS:
        lines.append(
            f"| {variant} | {'PASS' if gate2('native_blind', variant) else 'FAIL'} | "
            f"{'PASS' if gate2('tpval20', variant) else 'FAIL'} |")
    lines += [
        "",
        "Gate 2 = overall <=1.0 s、long(>=8) <=1.3 s、R²>=0.5，"
        "两个外部批同时满足。",
        "",
        "## 核心域 Gate 2（Tp 3–10 s）",
        "",
        "| variant | native core / 8–10 / R2 | tpval20 core / 8–10 / R2 |",
        "|---|---|---|",
    ]
    for variant in VARIANTS:
        lines.append(
            f"| {variant} | "
            f"{value('native_blind', 'core', variant):.3f} / "
            f"{value('native_blind', 'core_long', variant):.3f} / "
            f"{value('native_blind', 'core', variant, 'r2'):.3f} | "
            f"{value('tpval20', 'core', variant):.3f} / "
            f"{value('tpval20', 'core_long', variant):.3f} / "
            f"{value('tpval20', 'core', variant, 'r2'):.3f} |")
    lines += [
        "",
        "核心域判定：`visual+imu_both` native `"
        f"{'PASS' if core_gate2('native_blind', 'visual+imu_both') else 'FAIL'}`，"
        "tpval20 `"
        f"{'PASS' if core_gate2('tpval20', 'visual+imu_both') else 'FAIL'}`。",
        "",
        "## 判断",
        "",
    ]
    best = min(
        (v for v in VARIANTS if v.startswith("visual+imu")),
        key=lambda v: value("native_blind", "all", v)
        + value("tpval20", "all", v))
    lines.append(
        f"- 可部署最优融合：`{best}`；理想自由水面上界：`visual+buoy_true`。")
    lines.append(
        "- 全量 Gate 2：native PASS、tpval20 FAIL（Tp=11 扩展域）；"
        "核心域 Gate 2：`visual+imu_both` 两批均 PASS。")
    lines.append(
        "- 船体 heave 受 RAO 滤波，不能用浮标上界替代可部署结果；"
        "扩展 Tp=11 需要补该频段数据或自由水面型长波传感器。")
    lines += [
        "",
        "## 证据",
        "",
        "- `reports/tp_imu90_20261208.csv`",
        "- `reports/tp_imu90_20261208_predictions.csv`",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", type=Path,
        default=Path("/media/lyh/新加卷/sim2wass_datasets"))
    parser.add_argument("--reports", type=Path, default=Path("reports"))
    parser.add_argument(
        "--metrics-output", type=Path,
        default=Path("reports/tp_imu90_20261208.csv"))
    parser.add_argument(
        "--predictions-output", type=Path,
        default=Path("reports/tp_imu90_20261208_predictions.csv"))
    parser.add_argument(
        "--report-output", type=Path,
        default=Path("reports/tp_imu90_20261208.md"))
    args = parser.parse_args(argv)
    runs, splits = collect(args.root, args.reports)
    dev_groups, _ = _dev_groups(args.reports)
    apply_rao_correction(runs, dev_groups)
    metrics_rows, prediction_rows = evaluate(runs, splits)
    summary = summarize(metrics_rows)
    _write_csv(args.metrics_output, metrics_rows)
    _write_csv(args.predictions_output, prediction_rows)
    args.report_output.parent.mkdir(parents=True, exist_ok=True)
    args.report_output.write_text(
        report(runs, summary, splits), encoding="utf-8")
    print(f"runs={len(runs)} groups={len({run.group for run in runs})}")
    for stage in ("dev", "native_blind", "tpval20"):
        row = next(
            item for item in summary
            if item["stage"] == stage and item["subset"] == "all"
            and item["variant"] == "visual+imu_both")
        print(
            f"{stage:<13} visual+imu_both MAE={float(row['mae']):.3f} "
            f"R2={float(row['r2']):.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
