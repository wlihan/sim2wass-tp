"""Geometry-only feasibility of multi-frame world-plane aperture expansion."""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

from .phase_velocity_features import _common_corners, _world_quad
from .tp_context_audit import is_main_run
from .tp_error_anatomy import _read_csv, _write_csv, load_predictions
from .tp_scale_ablation import SPLITS


WINDOW_FRAMES = 60
BURST_FRAMES = (1, 3, 5, 9, 15, 29)
DT = 0.5
SAMPLE_GRID = 65
SAMPLES_PER_WAVELENGTH = 8.0
MAX_USABLE_RANGE_M = 30.0


def world_aperture(
    points: np.ndarray,
) -> tuple[float, float, float, float, float]:
    """Return lateral span, forward span, bbox span, area, effective aperture."""
    if points.ndim != 2 or points.shape[0] < 3:
        raise ValueError("at least three sampled points are required")
    lateral = points[:, 0]
    forward = points[:, 1]
    lateral_span = float(np.ptp(lateral))
    forward_span = float(np.ptp(forward))
    bbox_span = float(np.hypot(lateral_span, forward_span))
    hull = cv2.convexHull(points.astype(np.float32))
    area = float(cv2.contourArea(hull))
    effective = float(np.sqrt(max(area, 0.0)))
    return lateral_span, forward_span, bbox_span, area, effective


def anchor_coordinates(
    points: list[np.ndarray],
    anchor_index: int,
    anchor_camera_world: np.ndarray,
) -> list[np.ndarray]:
    rotation = np.asarray(anchor_camera_world, dtype=np.float64)[:3, :3]
    center = np.asarray(anchor_camera_world, dtype=np.float64)[:3, 3]
    forward = rotation[:, 2].copy()
    forward[1] = 0.0
    forward /= np.linalg.norm(forward) + 1e-12
    right = np.asarray([forward[2], 0.0, -forward[0]])
    right_2d = right[[0, 2]]
    forward_2d = forward[[0, 2]]
    output = []
    for point_set in points:
        delta = point_set - center[[0, 2]][None, :]
        output.append(np.column_stack([
            delta @ right_2d,
            delta @ forward_2d,
        ]))
    return output


def sampled_ground_points(
    camera_world: np.ndarray,
    manifest: dict,
    image_size: int,
    fit: str,
    corners: np.ndarray,
    wavelength_m: float,
    max_range_m: float = MAX_USABLE_RANGE_M,
) -> np.ndarray:
    """Map image samples to ground and keep locally adequate λ/8 sampling."""
    quad = _world_quad(
        camera_world, manifest, image_size, fit, corners)
    source = (
        corners * np.asarray([image_size, image_size], dtype=np.float64)
    ).astype(np.float32)
    homography = cv2.getPerspectiveTransform(source, quad.astype(np.float32))
    axis = np.linspace(0.0, image_size - 1.0, SAMPLE_GRID)
    u, v = np.meshgrid(axis, axis)
    source_grid = np.column_stack([u.ravel(), v.ravel()]).astype(np.float32)
    ground_grid = cv2.perspectiveTransform(
        source_grid[None, :, :], homography)[0].astype(np.float64)
    ground_grid = ground_grid.reshape(SAMPLE_GRID, SAMPLE_GRID, 2)
    right_step = np.linalg.norm(
        np.diff(ground_grid, axis=1), axis=2)
    forward_step = np.linalg.norm(
        np.diff(ground_grid, axis=0), axis=2)
    spacing = np.full((SAMPLE_GRID, SAMPLE_GRID), np.inf)
    spacing[:, :-1] = np.minimum(spacing[:, :-1], right_step)
    spacing[:, 1:] = np.minimum(spacing[:, 1:], right_step)
    spacing[:-1, :] = np.minimum(spacing[:-1, :], forward_step)
    spacing[1:, :] = np.minimum(spacing[1:, :], forward_step)
    valid = np.isfinite(spacing) & (
        spacing <= wavelength_m / SAMPLES_PER_WAVELENGTH)
    points = ground_grid[valid]
    center = np.asarray(camera_world, dtype=np.float64)[[0, 2], 3]
    distance = np.linalg.norm(points - center[None, :], axis=1)
    points = points[distance <= max_range_m]
    if len(points) < 3:
        raise ValueError("insufficient adequately sampled ground points")
    return points


def run_window_geometry(
    run_path: Path,
    run_name: str,
    group: str,
    n_frames: int,
    wavelength_m: float,
    max_range_m: float = MAX_USABLE_RANGE_M,
) -> list[dict[str, object]]:
    manifest = json.loads(
        (run_path / "manifest.json").read_text(encoding="utf-8"))
    poses = json.loads(
        (run_path / "metadata" / "poses.json").read_text(encoding="utf-8"))
    if len(poses) < n_frames:
        raise ValueError(
            f"{run_name}: poses={len(poses)} < frames={n_frames}")
    poses = poses[:n_frames]
    rows = []
    for start in range(0, n_frames - WINDOW_FRAMES + 1, 32):
        center = start + WINDOW_FRAMES // 2
        for count in BURST_FRAMES:
            first = center - count // 2
            last = first + count
            if first < start or last > start + WINDOW_FRAMES:
                continue
            burst = poses[first:last]
            corners = _common_corners(burst, manifest, 192, "crop")
            sampled = [
                sampled_ground_points(
                    item["cam0_world"],
                    manifest,
                    192,
                    "crop",
                    corners,
                    wavelength_m,
                    max_range_m,
                )
                for item in burst
            ]
            anchor_index = count // 2
            local_points = anchor_coordinates(
                sampled, anchor_index, burst[anchor_index]["cam0_world"])
            union_points = np.concatenate(local_points, axis=0)
            lateral, forward, span, area, aperture = world_aperture(
                union_points)
            (
                single_lateral,
                single_forward,
                single_span,
                single_area,
                single,
            ) = (
                world_aperture(local_points[anchor_index]))
            displacement = math.dist(
                np.asarray(
                    burst[0]["cam0_world"], dtype=float)[[0, 2], 3],
                np.asarray(
                    burst[-1]["cam0_world"], dtype=float)[[0, 2], 3],
            )
            rows.append({
                "run": run_name,
                "group": group,
                "window_start": start,
                "burst_frames": count,
                "duration_s": (count - 1) * DT,
                "lateral_span_m": lateral,
                "forward_span_m": forward,
                "aperture_span_m": span,
                "aperture_m": aperture,
                "single_aperture_m": single,
                "single_aperture_span_m": single_span,
                "aperture_gain": aperture / max(single, 1e-12),
                "aperture_area_m2": area,
                "single_aperture_area_m2": single_area,
                "translation_m": displacement,
                "wavelength_m": wavelength_m,
            })
    return rows


def _group_tp_hs(
    test_groups: set[str],
    run_rows: list[dict[str, str]],
    group_metadata: dict[str, dict[str, str]],
) -> dict[str, tuple[float, float]]:
    by_group: dict[str, list[float]] = defaultdict(list)
    by_group_hs: dict[str, list[float]] = defaultdict(list)
    for row in run_rows:
        if row["group_id"] in test_groups:
            by_group[row["group_id"]].append(float(row["tp_s"]))
            by_group_hs[row["group_id"]].append(float(row["hs_m"]))
    output = {}
    for group in test_groups:
        if group in by_group:
            output[group] = (
                float(np.mean(by_group[group])),
                float(np.mean(by_group_hs[group])),
            )
        elif group in group_metadata:
            output[group] = (
                float(group_metadata[group]["tp_s"]),
                float(group_metadata[group]["hs_m"]),
            )
        else:
            raise ValueError(f"missing metadata for {group}")
    return output


def build_group_rows(
    windows: list[dict[str, object]],
    group_info: dict[str, tuple[float, float]],
    metadata: dict[str, dict[str, str]],
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    grouped: dict[tuple[str, int], list[dict[str, object]]] = defaultdict(list)
    for row in windows:
        grouped[(str(row["group"]), int(row["burst_frames"]))].append(row)
    rows = []
    long_rows = []
    for (group, count), members in sorted(grouped.items()):
        tp, hs = group_info[group]
        wavelength = 9.81 * tp * tp / (2.0 * math.pi)
        duration = (count - 1) * DT
        aperture = float(np.median([
            float(row["aperture_m"]) for row in members
        ]))
        aperture_span = float(np.median([
            float(row["aperture_span_m"]) for row in members
        ]))
        aperture_area = float(np.median([
            float(row["aperture_area_m2"]) for row in members
        ]))
        single = float(np.median([
            float(row["single_aperture_m"]) for row in members
        ]))
        translation = float(np.median([
            float(row["translation_m"]) for row in members
        ]))
        row = {
            "group": group,
            "tp_s": tp,
            "hs_m": hs,
            "speeds": metadata[group]["speeds"],
            "directions": metadata[group]["directions"],
            "burst_frames": count,
            "duration_s": duration,
            "single_aperture_m": single,
            "aperture_m": aperture,
            "aperture_span_m": aperture_span,
            "aperture_area_m2": aperture_area,
            "aperture_gain": aperture / max(single, 1e-12),
            "translation_m": translation,
            "wavelength_m": wavelength,
            "span_over_wavelength": aperture / max(wavelength, 1e-12),
            "half_wavelength_reached": aperture >= 0.5 * wavelength,
            "duration_over_tp": duration / max(tp, 1e-12),
            "translation_over_wavelength": translation / max(wavelength, 1e-12),
            "short_burst_half_wavelength": (
                duration <= 0.25 * tp and aperture >= 0.5 * wavelength
            ),
        }
        rows.append(row)
        if tp >= 7.0:
            long_rows.append(row)
    return rows, long_rows


def _summary(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    output = []
    for count in BURST_FRAMES:
        members = [
            row for row in rows if int(row["burst_frames"]) == count
        ]
        if not members:
            continue
        output.append({
            "burst_frames": count,
            "duration_s": (count - 1) * DT,
            "n_groups": len(members),
            "median_aperture_m": float(np.median([
                float(row["aperture_m"]) for row in members
            ])),
            "median_gain": float(np.median([
                float(row["aperture_gain"]) for row in members
            ])),
            "half_wavelength_fraction": float(np.mean([
                bool(row["half_wavelength_reached"]) for row in members
            ])),
            "short_burst_fraction": float(np.mean([
                bool(row["short_burst_half_wavelength"]) for row in members
            ])),
            "median_duration_over_tp": float(np.median([
                float(row["duration_over_tp"]) for row in members
            ])),
        })
    return output


def _report(
    summary_all: list[dict[str, object]],
    summary_long: list[dict[str, object]],
    group_count: int,
    long_count: int,
) -> str:
    long_by_burst = {
        int(row["burst_frames"]): row for row in summary_long
    }
    best_short = max(
        summary_long,
        key=lambda row: float(row["short_burst_fraction"]),
        default=None,
    )
    lines = [
        "# T003: 多帧世界系空间孔径可行性",
        "",
        "日期：2026-11-18",
        "",
        "## 口径",
        "",
        f"- 唯一测试组：{group_count}；其中 `Tp>=7 s`：{long_count}。",
        "- 使用真实 manifest/pose 将可见地面四边形投影到 anchor 世界平面。",
        "- 仅保留距离相机不超过 30 m、且局部地面采样优于 λ/8 的可见点。",
        "- `aperture` 使用 union 有效面积开方，作为保守的线性孔径；包围盒跨度另存 CSV。",
        "- 未读取图像，因此不评价波面纹理是否可拼接，只先判断几何孔径是否足够。",
        "",
        "## 所有测试组",
        "",
        "| burst | 时长 | 中位孔径 | 相对单帧增益 | 达到 λ/2 |",
        "|---:|---:|---:|---:|---:|",
    ]
    for row in summary_all:
        lines.append(
            f"| {row['burst_frames']} 帧 | {float(row['duration_s']):.1f} s | "
            f"{float(row['median_aperture_m']):.1f} m | "
            f"{float(row['median_gain']):.2f}x | "
            f"{100 * float(row['half_wavelength_fraction']):.1f}% |"
        )
    lines += [
        "",
        "## 长周期组",
        "",
        "| burst | 时长 | 中位孔径 | 达到 λ/2 | 时长/Tp 中位数 | "
        "短 burst 同时达标 |",
        "|---:|---:|---:|---:|---:|---:|",
    ]
    for row in summary_long:
        lines.append(
            f"| {row['burst_frames']} 帧 | {float(row['duration_s']):.1f} s | "
            f"{float(row['median_aperture_m']):.1f} m | "
            f"{100 * float(row['half_wavelength_fraction']):.1f}% | "
            f"{float(row['median_duration_over_tp']):.2f} | "
            f"{100 * float(row['short_burst_fraction']):.1f}% |"
        )
    lines += [
        "",
        "## 决策",
        "",
    ]
    short_fraction = (
        float(best_short["short_burst_fraction"])
        if best_short is not None else 0.0
    )
    if short_fraction < 0.5:
        lines.append(
            f"在 `duration<=0.25*Tp` 的短 burst 中，最好的 λ/2 覆盖率只有 "
            f"`{100 * short_fraction:.1f}%`。普通强度图拼接在多数长周期组仍不够"
            "扩大空间孔径，停止直接实现 mosaic 特征。")
        lines.append(
            "下一步应转向不依赖完整波长的方案，例如保留时间维的世界系时空谱、"
            "长波调制/波群特征，或针对少量长周期组做专门相机高度/多视角仿真。")
    else:
        lines.append(
            f"短 burst 的 λ/2 覆盖率达到 `{100 * short_fraction:.1f}%`，"
            "可以进入小规模图像 mosaic 特征实验。")
    lines += [
        "",
        "证据：",
        "",
        "- `reports/tp_aperture_feasibility_20261118_groups.csv`",
        "- `reports/tp_aperture_feasibility_20261118_windows.csv`",
        "",
    ]
    return "\n".join(lines)


def run(
    reports: Path,
    audit_runs: Path,
    group_metadata_path: Path,
    groups_output: Path,
    windows_output: Path,
    report_output: Path,
) -> dict[str, object]:
    saved = []
    for spec in SPLITS:
        saved.extend(load_predictions(reports / spec.scale_predictions.name))
    test_groups = {row.group for row in saved}

    audit_rows = [
        row for row in _read_csv(audit_runs)
        if row["status"] == "usable"
        and row["group_id"] in test_groups
        and is_main_run(row["name"])
    ]
    metadata = {
        row["group_id"]: row
        for row in _read_csv(group_metadata_path)
        if row["group_id"]
    }
    group_info = _group_tp_hs(test_groups, audit_rows, metadata)
    windows = []
    for run_row in audit_rows:
        tp, _ = group_info[run_row["group_id"]]
        wavelength = 9.81 * tp * tp / (2.0 * math.pi)
        windows.extend(run_window_geometry(
            Path(run_row["path"]),
            run_row["name"],
            run_row["group_id"],
            int(run_row["frames_cam0"]),
            wavelength,
        ))
    group_rows, long_rows = build_group_rows(
        windows, group_info, metadata)
    summary_all = _summary(group_rows)
    summary_long = _summary(long_rows)
    _write_csv(groups_output, group_rows)
    _write_csv(windows_output, windows)
    report_output.parent.mkdir(parents=True, exist_ok=True)
    report_output.write_text(
        _report(summary_all, summary_long, len(test_groups), len({
            row["group"] for row in long_rows
        })),
        encoding="utf-8",
    )
    return {
        "group_count": len(test_groups),
        "long_group_count": len({row["group"] for row in long_rows}),
        "summary_all": summary_all,
        "summary_long": summary_long,
        "groups_output": groups_output,
        "windows_output": windows_output,
        "report_output": report_output,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, default=Path("reports"))
    parser.add_argument(
        "--audit-runs", type=Path, default=Path("reports/data_audit_runs.csv"))
    parser.add_argument(
        "--group-metadata",
        type=Path,
        default=Path("reports/data_audit_groups.csv"),
    )
    parser.add_argument(
        "--groups-output",
        type=Path,
        default=Path("reports/tp_aperture_feasibility_20261118_groups.csv"),
    )
    parser.add_argument(
        "--windows-output",
        type=Path,
        default=Path("reports/tp_aperture_feasibility_20261118_windows.csv"),
    )
    parser.add_argument(
        "--report-output",
        type=Path,
        default=Path("reports/tp_aperture_feasibility_20261118.md"),
    )
    args = parser.parse_args(argv)
    result = run(
        reports=args.reports,
        audit_runs=args.audit_runs,
        group_metadata_path=args.group_metadata,
        groups_output=args.groups_output,
        windows_output=args.windows_output,
        report_output=args.report_output,
    )
    print(
        f"groups={result['group_count']} "
        f"long_groups={result['long_group_count']}"
    )
    print("ALL")
    for row in result["summary_all"]:
        print(row)
    print("LONG")
    for row in result["summary_long"]:
        print(row)
    print(f"report -> {result['report_output']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
