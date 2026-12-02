"""Measure oracle low-frequency image and heave signals in long-wave groups."""

from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np
from scipy.signal import welch

from .dataset import _preprocess_frame
from .tp_error_anatomy import _read_csv, _write_csv


FREQUENCY_LOW_HZ = 0.08
FREQUENCY_HIGH_HZ = 0.40
LOCAL_HALF_WIDTH_HZ = 0.05
LOCAL_EXCLUSION_HZ = 0.02
MIN_FRAMES = 120
IMAGE_SIZE = 192
ROI_ROW_STARTS = (96, 128, 160)
ROI_COL_STARTS = (0, 64, 128)
ROI_SPAN = 32


def roi_slices() -> list[tuple[slice, slice]]:
    return [
        (slice(row, row + ROI_SPAN), slice(col, col + ROI_SPAN))
        for row in ROI_ROW_STARTS
        for col in ROI_COL_STARTS
    ]


def _finite(value) -> float:
    try:
        output = float(value)
    except (TypeError, ValueError):
        return float("nan")
    return output if math.isfinite(output) else float("nan")


def psd_oracle_metrics(
    signal: np.ndarray,
    dt_s: float,
    true_frequency_hz: float,
) -> dict[str, float]:
    values = np.asarray(signal, dtype=np.float64)
    if values.ndim != 1 or len(values) < MIN_FRAMES:
        raise ValueError(f"signal needs at least {MIN_FRAMES} samples")
    if not math.isfinite(dt_s) or dt_s <= 0.0:
        raise ValueError("dt_s must be positive")
    nperseg = min(128, len(values))
    frequency, power = welch(
        values,
        fs=1.0 / dt_s,
        window="hann",
        nperseg=nperseg,
        noverlap=nperseg // 2,
        detrend="linear",
        scaling="density",
    )
    band = (
        (frequency >= FREQUENCY_LOW_HZ)
        & (frequency <= FREQUENCY_HIGH_HZ)
    )
    if not band.any():
        raise ValueError("no PSD bins in analysis band")
    band_power = power[band]
    band_frequency = frequency[band]
    if not (
        FREQUENCY_LOW_HZ
        <= true_frequency_hz
        <= FREQUENCY_HIGH_HZ
    ):
        raise ValueError("true frequency outside analysis band")
    index = int(np.argmin(np.abs(band_frequency - true_frequency_hz)))
    true_power = float(band_power[index])
    percentile = float(np.mean(band_power <= true_power))
    delta = np.abs(frequency - true_frequency_hz)
    local = (
        (delta <= LOCAL_HALF_WIDTH_HZ)
        & (delta > LOCAL_EXCLUSION_HZ)
    )
    local_power = float(np.median(power[local])) if local.any() else float("nan")
    contrast = float(
        math.log((true_power + 1e-15) / (local_power + 1e-15)))
    return {
        "true_frequency_hz": float(true_frequency_hz),
        "nearest_frequency_hz": float(band_frequency[index]),
        "frequency_error_hz": float(
            band_frequency[index] - true_frequency_hz),
        "true_frequency_percentile": percentile,
        "local_log_contrast": contrast,
        "true_power": true_power,
        "local_median_power": local_power,
        "nperseg": nperseg,
        "band_bins": int(band.sum()),
    }


def image_roi_signals(
    run: Path,
    n_frames: int,
) -> list[np.ndarray]:
    files = sorted((run / "input" / "cam0").glob("*.png"))[:n_frames]
    if len(files) < n_frames:
        raise ValueError(f"{run.name}: missing image frames")
    slices = roi_slices()
    signals = [np.empty(n_frames, dtype=np.float64) for _ in slices]
    for index, path in enumerate(files):
        rgb = _preprocess_frame(path, IMAGE_SIZE, "crop")
        gray = rgb.astype(np.float32).mean(axis=0)
        for signal, (rows, cols) in zip(signals, slices):
            signal[index] = float(gray[rows, cols].mean())
    return signals


def _run_source(
    audit_runs: Path,
    targets: dict[str, dict[str, str]],
) -> dict[str, list[dict[str, str]]]:
    output = defaultdict(list)
    for row in _read_csv(audit_runs):
        if row["status"] != "usable" or row["group_id"] not in targets:
            continue
        output[row["group_id"]].append(row)
    return output


def _bootstrap_median(
    values: list[float] | np.ndarray,
    seed: int,
    repeats: int = 4000,
) -> tuple[float, float]:
    data = np.asarray([
        value for value in values if math.isfinite(float(value))
    ], dtype=np.float64)
    if len(data) < 3:
        return float("nan"), float("nan")
    rng = np.random.default_rng(seed)
    samples = np.empty(repeats, dtype=np.float64)
    for index in range(repeats):
        samples[index] = np.median(
            data[rng.integers(0, len(data), len(data))])
    return (
        float(np.percentile(samples, 2.5)),
        float(np.percentile(samples, 97.5)),
    )


def _decision(
    rows: list[dict[str, object]],
    summary: dict[str, object],
) -> str:
    image_present = (
        float(summary["image_percentile_median"]) >= 0.75
        and float(summary["image_contrast_median"]) > 0.0
        and float(summary["image_percentile_ci_low"]) > 0.50
    )
    heave_present = (
        float(summary["heave_percentile_median"]) >= 0.75
        and float(summary["heave_contrast_median"]) > 0.0
        and float(summary["heave_percentile_ci_low"]) > 0.50
    )
    summary["image_rule_supported"] = float(image_present)
    summary["heave_rule_supported"] = float(heave_present)
    if image_present and heave_present:
        return "IMAGE_AND_PLATFORM_SIGNAL_PRESENT"
    if image_present:
        return "IMAGE_LONGWAVE_SIGNAL_PRESENT"
    if heave_present:
        return "PLATFORM_SIGNAL_ONLY"
    if len(rows) >= 10:
        return "LOCAL_SIGNAL_ABSENT"
    return "INCONCLUSIVE"


def _group_runs(
    targets: dict[str, dict[str, str]],
    development_audit_runs: Path,
    external_audit_runs: Path,
) -> dict[str, list[dict[str, str]]]:
    dev_targets = {
        group: target for group, target in targets.items()
        if target["source"] == "development"
    }
    ext_targets = {
        group: target for group, target in targets.items()
        if target["source"] == "external_tpval20"
    }
    runs = defaultdict(list)
    for group, members in _run_source(development_audit_runs, dev_targets).items():
        for member in members:
            member["source"] = "development"
        runs[group].extend(members)
    for group, members in _run_source(external_audit_runs, ext_targets).items():
        for member in members:
            member["source"] = "external_tpval20"
        runs[group].extend(members)
    return runs


def run(
    longwave_groups: Path,
    development_audit_runs: Path,
    external_audit_runs: Path,
    seed: int = 20261118,
) -> tuple[list[dict[str, object]], dict[str, object]]:
    targets = {
        row["group"]: row for row in _read_csv(longwave_groups)
    }
    runs = _group_runs(
        targets, development_audit_runs, external_audit_runs)
    rows = []
    for group, target in sorted(targets.items()):
        tp = float(target["tp_truth"])
        true_frequency = 1.0 / tp
        image_metrics = []
        heave_metrics = []
        frame_counts = []
        for run_row in runs.get(group, []):
            run_path = Path(run_row["path"])
            poses = json.loads(
                (run_path / "metadata" / "poses.json").read_text(
                    encoding="utf-8"))
            frame_files = sorted(
                (run_path / "input" / "cam0").glob("*.png"))
            n_frames = min(len(poses), len(frame_files))
            if n_frames < MIN_FRAMES:
                raise ValueError(
                    f"{run_row['name']}: only {n_frames} synchronized frames")
            frame_counts.append(n_frames)
            dt_s = _finite(run_row.get("dt_s"))
            if not math.isfinite(dt_s):
                manifest = json.loads(
                    (run_path / "manifest.json").read_text(encoding="utf-8"))
                dt_s = float(manifest["dt_s"])
            for signal in image_roi_signals(run_path, n_frames):
                image_metrics.append(
                    psd_oracle_metrics(signal, dt_s, true_frequency))
            heave = np.asarray([
                float(pose["boat_pose"]["heave_m"])
                for pose in poses[:n_frames]
            ], dtype=np.float64)
            heave_metrics.append(
                psd_oracle_metrics(heave, dt_s, true_frequency))
        if not image_metrics or not heave_metrics:
            raise ValueError(f"{group}: no synchronized runs")
        rows.append({
            "source": target["source"],
            "group": group,
            "tp_truth": tp,
            "true_frequency_hz": true_frequency,
            "n_runs": len(heave_metrics),
            "n_frames_min": min(frame_counts),
            "image_frequency_percentile": float(np.median([
                item["true_frequency_percentile"]
                for item in image_metrics
            ])),
            "image_local_log_contrast": float(np.median([
                item["local_log_contrast"] for item in image_metrics
            ])),
            "heave_frequency_percentile": float(np.median([
                item["true_frequency_percentile"]
                for item in heave_metrics
            ])),
            "heave_local_log_contrast": float(np.median([
                item["local_log_contrast"] for item in heave_metrics
            ])),
            "image_roi_count": len(image_metrics),
            "frequency_error_hz": float(np.median([
                abs(item["frequency_error_hz"]) for item in image_metrics
            ])),
        })

    image_percentiles = [float(row["image_frequency_percentile"]) for row in rows]
    image_contrasts = [float(row["image_local_log_contrast"]) for row in rows]
    heave_percentiles = [float(row["heave_frequency_percentile"]) for row in rows]
    heave_contrasts = [float(row["heave_local_log_contrast"]) for row in rows]
    image_ci = _bootstrap_median(image_percentiles, seed)
    heave_ci = _bootstrap_median(heave_percentiles, seed + 1)
    summary = {
        "group_count": len(rows),
        "frequency_band_hz": [
            FREQUENCY_LOW_HZ, FREQUENCY_HIGH_HZ,
        ],
        "image_percentile_median": float(np.median(image_percentiles)),
        "image_contrast_median": float(np.median(image_contrasts)),
        "image_percentile_ci_low": image_ci[0],
        "image_percentile_ci_high": image_ci[1],
        "heave_percentile_median": float(np.median(heave_percentiles)),
        "heave_contrast_median": float(np.median(heave_contrasts)),
        "heave_percentile_ci_low": heave_ci[0],
        "heave_percentile_ci_high": heave_ci[1],
    }
    summary["verdict"] = _decision(rows, summary)
    return rows, summary


def _report(
    rows: list[dict[str, object]],
    summary: dict[str, object],
) -> str:
    lines = [
        "# T011: 长周期低频 oracle 信号",
        "",
        "日期：2026-11-18",
        "",
        "## 结论",
        "",
        f"- Verdict：`{summary['verdict']}`。",
        "- Image true-frequency percentile 中位数："
        f"`{float(summary['image_percentile_median']):.3f}`，CI "
        f"`[{float(summary['image_percentile_ci_low']):.3f}, "
        f"{float(summary['image_percentile_ci_high']):.3f}]`；"
        "local contrast 中位数："
        f"`{float(summary['image_contrast_median']):+.3f}`。",
        "- Heave percentile 中位数："
        f"`{float(summary['heave_percentile_median']):.3f}`，CI "
        f"`[{float(summary['heave_percentile_ci_low']):.3f}, "
        f"{float(summary['heave_percentile_ci_high']):.3f}]`；"
        "local contrast 中位数："
        f"`{float(summary['heave_contrast_median']):+.3f}`。",
        f"- Image rule：`{bool(summary['image_rule_supported'])}`；"
        f"Heave rule：`{bool(summary['heave_rule_supported'])}`。",
        "",
        "## 口径",
        "",
        "- 固定底部 3×3 ROI；每帧与训练相同的 192×192 center crop。",
        f"- 频带 `{FREQUENCY_LOW_HZ:.2f}–{FREQUENCY_HIGH_HZ:.2f} Hz`，"
        "真实频率只用于评价。",
        "- Welch：Hann、nperseg=min(128,n)、50% overlap、线性去趋势。",
        "- 组内对 ROI/run 取中位数；CI 为组级 bootstrap。",
        "",
        "## 逐组结果",
        "",
        "| source | group | Tp | image pct | image contrast | "
        "heave pct | heave contrast |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        lines.append(
            f"| {row['source']} | {row['group']} | "
            f"{float(row['tp_truth']):.3f} | "
            f"{float(row['image_frequency_percentile']):.3f} | "
            f"{float(row['image_local_log_contrast']):+.3f} | "
            f"{float(row['heave_frequency_percentile']):.3f} | "
            f"{float(row['heave_local_log_contrast']):+.3f} |")
    lines += [
        "",
        "## 判定",
        "",
        "- Image 信号成立：percentile median `>=0.75`，contrast median `>0`，"
        "percentile CI lower `>0.50`。",
        "- Heave 使用相同规则。",
        "- 若 image 不成立而 heave 成立，优先考虑平台运动辅助或视觉-惯导融合；"
        "若两者均不成立，当前局部成像缺少稳定长周期信号。",
        "",
        "## 限制",
        "",
        "- 这是 oracle 诊断，不生成可部署 Tp 标签。",
        "- 固定 ROI 的亮度时序可能受纹理平移、曝光和相机姿态影响。",
        "- 只有 19 个长周期组，CI 仍较宽。",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--longwave-groups",
        type=Path,
        default=Path("reports/tp_longwave_sufficiency_20261118_groups.csv"),
    )
    parser.add_argument(
        "--development-audit-runs",
        type=Path,
        default=Path("reports/data_audit_runs.csv"),
    )
    parser.add_argument(
        "--external-audit-runs",
        type=Path,
        default=Path("reports/tpval20_audit_20261118_runs.csv"),
    )
    parser.add_argument(
        "--groups-output",
        type=Path,
        default=Path("reports/tp_longwave_oracle_20261118_groups.csv"),
    )
    parser.add_argument(
        "--summary-output",
        type=Path,
        default=Path("reports/tp_longwave_oracle_20261118.json"),
    )
    parser.add_argument(
        "--report-output",
        type=Path,
        default=Path("reports/tp_longwave_oracle_20261118.md"),
    )
    parser.add_argument("--seed", type=int, default=20261118)
    args = parser.parse_args(argv)

    rows, summary = run(
        args.longwave_groups,
        args.development_audit_runs,
        args.external_audit_runs,
        args.seed,
    )
    _write_csv(args.groups_output, rows)
    args.summary_output.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    args.report_output.write_text(
        _report(rows, summary), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"report -> {args.report_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
