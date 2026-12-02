"""Analyze the T028 camera height/pitch geometry sweep."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np

from .tp_aperture_feasibility import run_window_geometry
from .tp_error_anatomy import _write_csv


MAX_GEOMETRY_RANGE_M = 150.0
WINDOW_FRAMES = 60


def _analyze_run(run_dir: Path) -> dict[str, object]:
    params = json.loads(
        (run_dir / "params.json").read_text(encoding="utf-8"))
    tp = float(params["SIM2WASS_TP"])
    cam_y = float(params["SIM2WASS_CAMY"])
    pitch = float(params["SIM2WASS_PITCH"])
    wavelength = 9.81 * tp * tp / (2.0 * math.pi)
    windows = run_window_geometry(
        run_dir,
        run_dir.name,
        run_dir.name,
        WINDOW_FRAMES,
        wavelength,
        MAX_GEOMETRY_RANGE_M,
    )
    singles = [
        row for row in windows if int(row["burst_frames"]) == 1
    ]
    if not singles:
        raise ValueError(f"{run_dir.name}: no single-frame geometry rows")
    aperture = float(np.median([
        float(row["aperture_m"]) for row in singles
    ]))
    forward_span = float(np.median([
        float(row["forward_span_m"]) for row in singles
    ]))
    lateral_span = float(np.median([
        float(row["lateral_span_m"]) for row in singles
    ]))
    return {
        "run": run_dir.name,
        "cam_y_m": cam_y,
        "pitch_deg": pitch,
        "tp_s": tp,
        "wavelength_m": wavelength,
        "aperture_m": aperture,
        "aperture_over_half_wavelength": aperture / (0.5 * wavelength),
        "half_wavelength_reached": aperture >= 0.5 * wavelength,
        "forward_span_m": forward_span,
        "lateral_span_m": lateral_span,
    }


def run(run_dirs: list[Path]) -> list[dict[str, object]]:
    return [_analyze_run(path) for path in run_dirs]


def _decision(rows: list[dict[str, object]]) -> str:
    if not rows:
        return "NO_GEOMETRY_DATA"
    if any(bool(row["half_wavelength_reached"]) for row in rows):
        return "CANDIDATE_REACHES_HALF_WAVELENGTH"
    return "NO_CANDIDATE_REACHES_HALF_WAVELENGTH"


def _report(
    rows: list[dict[str, object]],
    summary: dict[str, object],
) -> str:
    lines = [
        "# T028: 相机机位/俯角几何扫掠",
        "",
        "日期：2026-12-02",
        "",
        "## 结论",
        "",
        f"- Verdict：`{summary['verdict']}`。",
        f"- 最大 aperture/(λ/2)："
        f"`{float(summary['max_aperture_over_half_wavelength']):.3f}`。",
        f"- 达到 λ/2 的组合数："
        f"{summary['half_wavelength_reached']}/{summary['run_count']}。",
        "",
        "## 组合",
        "",
        "| camY | pitch | aperture | aperture/(λ/2) | forward span | lateral span |",
        "|---:|---:|---:|---:|---:|---:|",
    ]
    for row in sorted(
        rows,
        key=lambda item: float(item["aperture_over_half_wavelength"]),
        reverse=True,
    ):
        lines.append(
            f"| {float(row['cam_y_m']):.1f} | "
            f"{float(row['pitch_deg']):.1f} | "
            f"{float(row['aperture_m']):.2f} | "
            f"{float(row['aperture_over_half_wavelength']):.3f} | "
            f"{float(row['forward_span_m']):.2f} | "
            f"{float(row['lateral_span_m']):.2f} |")
    lines += [
        "",
        "## 口径",
        "",
        f"- 最大采样距离设置为 `{MAX_GEOMETRY_RANGE_M:g} m`；"
        "仍要求局部地面采样优于 λ/8。",
        "- 只比较几何孔径，不评价纹理、遮挡或运动模糊。",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", nargs="+", type=Path, required=True)
    parser.add_argument(
        "--rows-output",
        type=Path,
        default=Path("reports/tp_geometry_sweep_20261202_runs.csv"),
    )
    parser.add_argument(
        "--summary-output",
        type=Path,
        default=Path("reports/tp_geometry_sweep_20261202.json"),
    )
    parser.add_argument(
        "--report-output",
        type=Path,
        default=Path("reports/tp_geometry_sweep_20261202.md"),
    )
    args = parser.parse_args(argv)
    rows = run(args.runs)
    summary = {
        "run_count": len(rows),
        "max_aperture_over_half_wavelength": float(max(
            float(row["aperture_over_half_wavelength"]) for row in rows)),
        "half_wavelength_reached": sum(
            bool(row["half_wavelength_reached"]) for row in rows),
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
