"""Geometry-only feasibility audit for the T025 blind batch."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np

from .tp_aperture_feasibility import run_window_geometry
from .tp_error_anatomy import _read_csv, _write_csv


WINDOW_FRAMES = 60


def _run_geometry(row: dict[str, str]) -> dict[str, object]:
    frames = min(int(row["frames_cam0"]), 180)
    tp = float(row["tp_s"])
    wavelength = 9.81 * tp * tp / (2.0 * math.pi)
    windows = run_window_geometry(
        Path(row["path"]),
        row["name"],
        row["group_id"],
        min(frames, WINDOW_FRAMES),
        wavelength,
    )
    singles = [
        item for item in windows if int(item["burst_frames"]) == 1
    ]
    if not singles:
        raise ValueError(f"{row['name']}: no single-frame geometry")
    aperture = float(np.median([
        float(item["aperture_m"]) for item in singles
    ]))
    lateral_span = float(np.median([
        float(item["lateral_span_m"]) for item in singles
    ]))
    forward_span = float(np.median([
        float(item["forward_span_m"]) for item in singles
    ]))
    return {
        "run": row["name"],
        "group": row["group_id"],
        "tp_s": tp,
        "hs_m": float(row["hs_m"]),
        "wave_dir_deg": float(row["wave_dir_deg"]),
        "wavelength_m": wavelength,
        "single_aperture_m": aperture,
        "single_aperture_over_wavelength": aperture / wavelength,
        "single_aperture_over_half_wavelength": aperture / (0.5 * wavelength),
        "half_wavelength_reached": aperture >= 0.5 * wavelength,
        "median_lateral_span_m": lateral_span,
        "median_forward_span_m": forward_span,
        "cycles_in_30s": 30.0 / tp,
    }


def run(audit_runs: Path) -> list[dict[str, object]]:
    rows = [
        row for row in _read_csv(audit_runs)
        if row["status"] == "usable"
    ]
    return [_run_geometry(row) for row in rows]


def _decision(rows: list[dict[str, object]]) -> str:
    core = [
        row for row in rows
        if 3.0 <= float(row["tp_s"]) <= 10.0
    ]
    long = [row for row in core if float(row["tp_s"]) >= 7.5]
    if not long:
        return "GEOMETRY_INSUFFICIENT_DATA"
    covered = sum(bool(row["half_wavelength_reached"]) for row in long)
    min_cycles = float(np.min([float(row["cycles_in_30s"]) for row in long]))
    if covered / len(long) >= 0.5 and min_cycles >= 3.0:
        return "GEOMETRY_POTENTIALLY_SUFFICIENT"
    return "GEOMETRY_LIMITED"


def _report(
    rows: list[dict[str, object]],
    summary: dict[str, object],
) -> str:
    lines = [
        "# T027: 观测几何与数据定义可行性",
        "",
        "日期：2026-11-30",
        "",
        "## 结论",
        "",
        f"- Verdict：`{summary['verdict']}`。",
        f"- 核心组：{summary['core_groups']}；长周期组："
        f"{summary['long_groups']}。",
        f"- 长周期组达到 λ/2 的组数："
        f"{summary['long_half_wavelength_reached']}/"
        f"{summary['long_groups']}。",
        f"- 长周期单帧孔径/半波长中位数："
        f"`{float(summary['median_aperture_over_half_wavelength']):.3f}`；"
        f"30 秒周期数最小值 `{float(summary['min_cycles_in_30s']):.2f}`。",
        "",
        "## 长周期组",
        "",
        "| Tp | λ | aperture | aperture/(λ/2) | forward span | cycles |",
        "|---:|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        if float(row["tp_s"]) < 7.5:
            continue
        lines.append(
            f"| {float(row['tp_s']):.2f} | "
            f"{float(row['wavelength_m']):.1f} | "
            f"{float(row['single_aperture_m']):.1f} | "
            f"{float(row['single_aperture_over_half_wavelength']):.3f} | "
            f"{float(row['median_forward_span_m']):.1f} | "
            f"{float(row['cycles_in_30s']):.2f} |")
    lines += [
        "",
        "## 解释",
        "",
        "当前 7.5 m、20° 俯角的稳定可见范围远小于 8–10 s 深水波半波长。"
        "即使时间窗口有 3 个以上周期，单帧空间孔径仍无法解析完整长波；"
        "T024/T025 的模型增益不稳定与此几何限制一致。",
        "",
        "## 建议下一项",
        "",
        "不继续训练模型。先做预注册的几何数据扫掠：固定平台或同一海况下，"
        "分别导出 10/12/15 m 机位、10/15/20° 俯角，只比较有效孔径和"
        "单帧尺度特征；不读取 blind。",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--audit-runs",
        type=Path,
        default=Path("reports/tplongwave_blind_audit_20261130_runs.csv"),
    )
    parser.add_argument(
        "--rows-output",
        type=Path,
        default=Path("reports/tp_observation_geometry_20261130_runs.csv"),
    )
    parser.add_argument(
        "--summary-output",
        type=Path,
        default=Path("reports/tp_observation_geometry_20261130.json"),
    )
    parser.add_argument(
        "--report-output",
        type=Path,
        default=Path("reports/tp_observation_geometry_20261130.md"),
    )
    args = parser.parse_args(argv)
    rows = run(args.audit_runs)
    core = [row for row in rows if 3.0 <= float(row["tp_s"]) <= 10.0]
    long = [row for row in core if float(row["tp_s"]) >= 7.5]
    summary = {
        "core_groups": len(core),
        "long_groups": len(long),
        "long_half_wavelength_reached": sum(
            bool(row["half_wavelength_reached"]) for row in long),
        "median_aperture_over_half_wavelength": float(np.median([
            float(row["single_aperture_over_half_wavelength"])
            for row in long
        ])),
        "min_cycles_in_30s": float(min(
            float(row["cycles_in_30s"]) for row in long)),
    }
    summary["verdict"] = _decision(rows)
    _write_csv(args.rows_output, rows)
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
