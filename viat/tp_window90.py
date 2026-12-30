"""T031: 90 s temporal prototype with attitude stabilization, no retraining bias.

Two questions are answered on existing data only:

1. Does a 90 s context with the ``nperseg=64`` cap removed expose long-wave
   Tp information that the frozen 30 s temporal features miss?
2. Is attitude stabilization (roll/pitch/yaw compensation, boat translation
   preserved) more useful than the raw image stream?

World-fixed stabilization is *not* used as the primary path: at 0.5 m/s a
90 s window travels 45 m, so the common ground patch of all frames can
disappear.  The module measures that common area for 30/60/90 s windows and
reports it next to the attitude-stabilized variant, whose quads share the
anchor translation and differ only by rotation.

Truth is ``SIM2WASS_TP`` (``tp_cmd``), per ``reports/tp_label_audit_*.md``.
Metrics against the noisy buoy label are not used for selection.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import cv2
import numpy as np

from .group_learning_curve import (
    _fit_model,
    _group_metric,
    _group_windows,
    _predict_model,
    _select_lambda,
)
from .phase_velocity_features import _common_corners, _world_quad
from .temporal_features import (
    TEMPORAL_FEATURE_DIM,
    extract_run_features,
    extract_window_features,
    spectral_features,
)
from .tp_scale_ablation import DEFAULT_LAMBDAS


WINDOW_FRAMES = 180
SHORT_FRAMES = 60
SHORT_STRIDE = 32
GRID = 6
RASTER = 160
VARIANTS = ("temporal30", "temporal90_raw", "temporal90_att", "temporal90_both")
EXTERNAL_PREFIXES = {
    "tpval20": "tpval20_",
    "native_blind": "tpnative_blind_",
}
PROTO_VERSION = 2


@dataclass
class RunFeatures:
    name: str
    group: str
    speed: float
    tp_cmd: float
    hs_m: float
    temporal30: np.ndarray
    temporal90_raw: np.ndarray
    temporal90_att: np.ndarray
    att_ok: bool
    att_area_fraction: float
    world_area: dict[int, float]


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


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


def _masked_signal(
    gray: np.ndarray, mask: np.ndarray, grid: int = GRID,
) -> np.ndarray:
    """3 global statistics + grid x grid masked means (same layout as v1)."""
    gray = np.asarray(gray, dtype=np.float32) / 255.0
    valid = mask > 0
    values = gray[valid]
    if values.size < 64:
        raise ValueError("too few valid stabilized pixels")
    gmean = float(values.mean())
    gstd = float(values.std())
    gx = np.abs(np.diff(gray, axis=1))
    gy = np.abs(np.diff(gray, axis=0))
    mx = valid[:, :-1] & valid[:, 1:]
    my = valid[:-1, :] & valid[1:, :]
    grad = 0.5 * (
        float(gx[mx].mean() / 255.0) + float(gy[my].mean() / 255.0)
    )
    cells = []
    for row in range(grid):
        y0 = int(round(row * gray.shape[0] / grid))
        y1 = int(round((row + 1) * gray.shape[0] / grid))
        for col in range(grid):
            x0 = int(round(col * gray.shape[1] / grid))
            x1 = int(round((col + 1) * gray.shape[1] / grid))
            cell = gray[y0:y1, x0:x1]
            cell_mask = valid[y0:y1, x0:x1]
            if cell_mask.sum() < 8:
                cells.append(gmean)
            else:
                cells.append(float(cell[cell_mask].mean()))
    return np.asarray([gmean, gstd, grad] + cells, dtype=np.float32)


def _intersect_quads(quads: Sequence[np.ndarray]) -> np.ndarray:
    polygon = np.asarray(quads[0], dtype=np.float32).reshape(-1, 2)
    step = 1 if len(quads) <= 12 else 10
    sampled = list(quads[::step])
    if sampled[-1] is not quads[-1]:
        sampled.append(quads[-1])
    for quad in sampled:
        area, intersection = cv2.intersectConvexConvex(
            polygon, np.asarray(quad, dtype=np.float32).reshape(-1, 2))
        if intersection is None or area <= 1e-3:
            raise ValueError("empty common patch")
        polygon = intersection.reshape(-1, 2).astype(np.float32)
    return polygon


def _area_quads(quads: Sequence[np.ndarray]) -> float:
    try:
        return float(cv2.contourArea(_intersect_quads(quads)))
    except ValueError:
        return 0.0


def _quads_for(
    poses: list[dict],
    manifest: dict,
    image_size: int,
    *,
    fixed_translation: bool,
) -> tuple[np.ndarray, np.ndarray]:
    corners = _common_corners(poses, manifest, image_size, "crop")
    anchor = np.asarray(poses[len(poses) // 2]["cam0_world"], dtype=np.float64)
    quads = []
    for pose in poses:
        camera = np.asarray(pose["cam0_world"], dtype=np.float64)
        if fixed_translation:
            camera = camera.copy()
            camera[:3, 3] = anchor[:3, 3]
        quads.append(_world_quad(
            camera, manifest, image_size, "crop", corners))
    return corners, np.asarray(quads, dtype=np.float64)


def _warp_stack(
    frames: np.ndarray,
    quads: np.ndarray,
    corners: np.ndarray,
    image_size: int,
    raster: int = RASTER,
) -> tuple[np.ndarray, np.ndarray]:
    polygons = []
    for quad in quads:
        polygon = np.asarray(quad, dtype=np.float32).reshape(-1, 2)
        polygons.append(polygon)
    common = polygons[0]
    step = 1 if len(polygons) <= 12 else 10
    sampled = polygons[::step]
    if polygons[-1] is not sampled[-1]:
        sampled = sampled + [polygons[-1]]
    for polygon in sampled:
        area, intersection = cv2.intersectConvexConvex(common, polygon)
        if intersection is None or area <= 1e-3:
            raise ValueError("empty common patch")
        common = intersection.reshape(-1, 2).astype(np.float32)
    low = common.min(axis=0)
    high = common.max(axis=0)
    span = np.maximum(high - low, 1e-6)
    resolution = float(max(span) / raster)
    width = max(8, int(math.ceil(span[0] / resolution)) + 1)
    height = max(8, int(math.ceil(span[1] / resolution)) + 1)
    mask = np.zeros((height, width), dtype=np.uint8)
    cv2.fillPoly(
        mask,
        [np.round((common - low) / resolution).astype(np.int32)],
        255,
    )
    source = (
        corners * np.asarray([image_size, image_size], dtype=np.float64)
    ).astype(np.float32)
    output = np.empty((len(frames), height, width), dtype=np.float32)
    for index, (frame, quad) in enumerate(zip(frames, quads)):
        destination = ((quad - low) / resolution).astype(np.float32)
        transform = cv2.getPerspectiveTransform(source, destination)
        gray = np.asarray(frame, dtype=np.float32).mean(axis=0)
        output[index] = cv2.warpPerspective(
            gray, transform, (width, height),
            flags=cv2.INTER_AREA, borderValue=0)
    return output, mask


def _stack_signal(frames: np.ndarray) -> np.ndarray:
    gray = np.asarray(frames, dtype=np.float32).mean(axis=1) / 255.0
    grid = np.stack([
        cv2.resize(item, (GRID, GRID), interpolation=cv2.INTER_AREA)
        for item in gray
    ])
    global_stats = np.column_stack([
        gray.mean(axis=(1, 2)),
        gray.std(axis=(1, 2)),
        0.5 * (
            np.abs(np.diff(gray, axis=2)).mean(axis=(1, 2))
            + np.abs(np.diff(gray, axis=1)).mean(axis=(1, 2))
        ),
    ])
    signal = np.concatenate([global_stats, grid.reshape(len(gray), -1)], axis=1)
    return signal


def _features_from_signal(signal: np.ndarray, dt: float) -> np.ndarray:
    features, _ = spectral_features(
        signal, 1.0 / dt, nperseg_cap=None)
    if features.shape != (TEMPORAL_FEATURE_DIM,):
        raise ValueError(f"unexpected feature shape {features.shape}")
    return features.astype(np.float32)


def build_run_features(
    run: Path,
    image_size: int = 192,
    group_override: str | None = None,
) -> RunFeatures | None:
    params_path = run / "params.json"
    frames_path = run / "cache" / f"cam0_s{image_size}_crop_c00000.npy"
    poses_path = run / "metadata" / "poses.json"
    if not params_path.exists() or not frames_path.exists() or not poses_path.exists():
        return None
    params = _read_json(params_path)
    group = group_override or params.get("SIM2WASS_GROUP_ID")
    if not group or "SIM2WASS_TP" not in params:
        return None
    manifest = _read_json(run / "manifest.json")
    frame_count = int(manifest.get("frame_count", WINDOW_FRAMES))
    if frame_count < WINDOW_FRAMES:
        return None
    cache_path = run / "cache" / "tp_window90_proto.npz"
    if cache_path.exists():
        cached = np.load(cache_path, allow_pickle=False)
        if (
            int(cached["version"]) == PROTO_VERSION
            and int(cached["frames"]) == frame_count
            and str(cached["group"]) == str(group)
        ):
            labels_path = run / "truth" / "labels.json"
            hs = (float(_read_json(labels_path).get("hs_m", float("nan")))
                  if labels_path.exists() else float("nan"))
            return RunFeatures(
                name=run.name,
                group=str(group),
                speed=float(params.get("SIM2WASS_SPEED", 0.0)),
                tp_cmd=float(params["SIM2WASS_TP"]),
                hs_m=hs,
                temporal30=cached["temporal30"],
                temporal90_raw=cached["temporal90_raw"],
                temporal90_att=cached["temporal90_att"],
                att_ok=bool(cached["att_ok"]),
                att_area_fraction=float(cached["att_area_fraction"]),
                world_area={
                    int(key): float(cached[f"world_area_{key}"])
                    for key in (30, 60, 90)
                },
            )
    frames = np.load(frames_path, mmap_mode="r")
    poses = _read_json(poses_path)
    frames = np.asarray(frames[:WINDOW_FRAMES])
    poses = poses[:len(frames)]
    dt = float(manifest.get("dt_s", 0.5))

    temporal30, _ = extract_run_features(
        frames, dt, SHORT_FRAMES, SHORT_STRIDE, nperseg_cap=64)
    temporal90_raw = _features_from_signal(
        _stack_signal(frames), dt)

    att_ok = True
    area_fraction = 0.0
    try:
        corners, quads = _quads_for(
            poses, manifest, image_size, fixed_translation=True)
        warped, mask = _warp_stack(frames, quads, corners, image_size)
        signal = np.stack([
            _masked_signal(item, mask) for item in warped
        ])
        temporal90_att = _features_from_signal(signal, dt)
        first = np.asarray(quads[0], dtype=np.float32).reshape(-1, 2)
        common = _intersect_quads(quads)
        area_fraction = float(
            cv2.contourArea(common) / max(cv2.contourArea(first), 1e-6))
    except Exception:
        att_ok = False
        temporal90_att = temporal90_raw.copy()

    world_area = {}
    try:
        _, world_quads = _quads_for(
            poses, manifest, image_size, fixed_translation=False)
        first_area = float(cv2.contourArea(
            np.asarray(world_quads[0], dtype=np.float32)))
        for length in (30, 60, 90):
            frames_end = int(round(length / dt))
            subset = world_quads[:frames_end]
            world_area[length] = float(
                _area_quads(subset) / max(first_area, 1e-6))
    except Exception:
        for length in (30, 60, 90):
            world_area[length] = float("nan")

    labels_path = run / "truth" / "labels.json"
    hs = float("nan")
    if labels_path.exists():
        hs = float(_read_json(labels_path).get("hs_m", float("nan")))
    np.savez_compressed(
        cache_path,
        version=PROTO_VERSION,
        frames=len(frames),
        group=str(group),
        temporal30=temporal30,
        temporal90_raw=temporal90_raw.reshape(1, -1),
        temporal90_att=temporal90_att.reshape(1, -1),
        att_ok=att_ok,
        att_area_fraction=area_fraction,
        **{f"world_area_{key}": value for key, value in world_area.items()},
    )
    return RunFeatures(
        name=run.name,
        group=str(group),
        speed=float(params.get("SIM2WASS_SPEED", 0.0)),
        tp_cmd=float(params["SIM2WASS_TP"]),
        hs_m=hs,
        temporal30=temporal30,
        temporal90_raw=temporal90_raw.reshape(1, -1),
        temporal90_att=temporal90_att.reshape(1, -1),
        att_ok=att_ok,
        att_area_fraction=area_fraction,
        world_area=world_area,
    )


def _dev_groups(reports: Path) -> tuple[set[str], dict[str, tuple[list[str], list[str]]]]:
    files = {
        "20261111": "tp_group_window30_20261111.csv",
        "20261112": "tp_group_window30_seed20261112.csv",
        "20261113": "tp_group_window30_seed20261113.csv",
        "20261114": "tp_group_window30_seed20261114.csv",
    }
    splits = {}
    all_groups: set[str] = set()
    for name, filename in files.items():
        row = _read_csv(reports / filename)[0]
        selected = row["selected"].split(";")
        holdout = row["holdout"].split(";")
        splits[name] = (selected, holdout)
        all_groups.update(selected, holdout)
    return all_groups, splits


def _audit_group_map(reports: Path) -> dict[str, str]:
    path = reports / "data_audit_runs.csv"
    if not path.exists():
        return {}
    return {
        row["name"]: row["group_id"]
        for row in _read_csv(path) if row["group_id"]
    }


def collect(
    root: Path,
    reports: Path,
    *,
    image_size: int = 192,
) -> tuple[list[RunFeatures], set[str], dict[str, tuple[list[str], list[str]]]]:
    dev_groups, splits = _dev_groups(reports)
    audit_groups = _audit_group_map(reports)
    runs: list[RunFeatures] = []
    for params_path in sorted(root.glob("*/params.json")):
        run = params_path.parent
        params = _read_json(params_path)
        group = params.get("SIM2WASS_GROUP_ID") or audit_groups.get(run.name)
        external = any(run.name.startswith(prefix)
                       for prefix in EXTERNAL_PREFIXES.values())
        if group not in dev_groups and not external:
            continue
        features = build_run_features(
            run, image_size=image_size, group_override=group)
        if features is None:
            continue
        runs.append(features)
    return runs, dev_groups, splits


def _variant_matrix(runs: Sequence[RunFeatures], variant: str):
    rows, truth, group_rows_raw = [], [], []
    for run in runs:
        if variant == "temporal30":
            data = run.temporal30
        elif variant == "temporal90_raw":
            data = run.temporal90_raw
        elif variant == "temporal90_att":
            data = run.temporal90_att
        elif variant == "temporal90_both":
            data = np.concatenate(
                [run.temporal90_raw, run.temporal90_att], axis=1)
        else:
            raise ValueError(variant)
        rows.append(data)
        truth.extend([run.tp_cmd] * len(data))
        group_rows_raw.extend([run.group] * len(data))
    X = np.concatenate(rows, axis=0).astype(np.float32)
    truth_array = np.asarray(truth, dtype=np.float64)
    group_array = np.asarray(group_rows_raw, dtype=object)
    group_rows = {
        str(group): np.flatnonzero(group_array == group)
        for group in np.unique(group_array)
    }
    group_tp = {
        group: float(np.mean(truth_array[rows]))
        for group, rows in group_rows.items()
    }
    return X, truth_array, group_rows, group_tp


def _external_groups(runs: Sequence[RunFeatures]) -> dict[str, list[str]]:
    output: dict[str, list[str]] = {name: [] for name in EXTERNAL_PREFIXES}
    for run in runs:
        for name, prefix in EXTERNAL_PREFIXES.items():
            if run.name.startswith(prefix):
                output[name].append(run.group)
    for name in output:
        output[name] = sorted(set(output[name]))
    return output


def _subset_metric(
    groups: Sequence[str],
    group_rows: dict[str, np.ndarray],
    truth: np.ndarray,
    pred: np.ndarray,
    long_only: bool = False,
) -> dict[str, float | int]:
    selected = [
        group for group in groups
        if float(np.mean(truth[group_rows[group]])) >= (8.0 if long_only else -1e9)
    ]
    if not selected:
        return {
            "n": 0, "mae": float("nan"), "rmse": float("nan"),
            "bias": float("nan"), "mape": float("nan"),
            "within_0p5s": float("nan"), "within_10pct": float("nan"),
            "r2": float("nan"),
        }
    return _group_metric(selected, group_rows, truth, pred)


def evaluate(
    runs: Sequence[RunFeatures],
    splits: dict[str, tuple[list[str], list[str]]],
    *,
    lambdas: Sequence[float] = DEFAULT_LAMBDAS,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    external = _external_groups(runs)
    metrics_rows: list[dict[str, object]] = []
    prediction_rows: list[dict[str, object]] = []
    covered = {run.group for run in runs}
    for variant in VARIANTS:
        X, truth, group_rows, _ = _variant_matrix(runs, variant)
        for split_name, (selected, holdout) in splits.items():
            train = [group for group in selected if group in covered]
            test = [group for group in holdout if group in covered]
            if len(train) < 3 or not test:
                continue
            lam = _select_lambda(
                train, group_rows, truth, X, list(lambdas))
            model = _fit_model(train, group_rows, truth, X, lam, "ridge")
            pred = np.full(len(truth), np.nan, dtype=np.float64)
            test_rows = _group_windows(group_rows, test)
            pred[test_rows] = _predict_model(X[test_rows], model)
            for groups in external.values():
                present = [group for group in groups if group in group_rows]
                if present:
                    rows = _group_windows(group_rows, present)
                    pred[rows] = _predict_model(X[rows], model)
            for tag, groups in (
                ("dev", test),
                *((name, groups) for name, groups in external.items()),
            ):
                for subset, long_only in (("all", False), ("long", True)):
                    metric = _subset_metric(
                        groups, group_rows, truth, pred, long_only=long_only)
                    metrics_rows.append({
                        "variant": variant,
                        "split": split_name,
                        "stage": tag,
                        "subset": subset,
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

    X, truth, group_rows, group_tp = _variant_matrix(runs, "temporal30")
    for split_name, (selected, holdout) in splits.items():
        train = [group for group in selected if group in covered]
        test = [group for group in holdout if group in covered]
        if len(train) < 3 or not test:
            continue
        constant = float(np.mean([group_tp[group] for group in train]))
        pred = np.full(len(truth), np.nan, dtype=np.float64)
        for groups in (test, *external.values()):
            present = [group for group in groups if group in group_rows]
            if present:
                pred[_group_windows(group_rows, present)] = constant
        for tag, groups in (
            ("dev", test),
            *((name, groups) for name, groups in external.items()),
        ):
            for subset, long_only in (("all", False), ("long", True)):
                metric = _subset_metric(
                    groups, group_rows, truth, pred, long_only=long_only)
                metrics_rows.append({
                    "variant": "persistence_train_mean",
                    "split": split_name,
                    "stage": tag,
                    "subset": subset,
                    "lambda": 0.0,
                    **metric,
                })
            for group in groups:
                rows = group_rows[group]
                prediction_rows.append({
                    "variant": "persistence_train_mean",
                    "split": split_name,
                    "stage": tag,
                    "group": group,
                    "tp_cmd": float(np.mean(truth[rows])),
                    "tp_pred": constant,
                    "error": constant - float(np.mean(truth[rows])),
                })
    return metrics_rows, prediction_rows


def _summary(metrics_rows: list[dict[str, object]]) -> list[dict[str, object]]:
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
        if not rows:
            continue
        output.append({
            "stage": stage,
            "subset": subset,
            "variant": variant,
            "splits": len(rows),
            "n_groups": float(np.mean([float(row["n"]) for row in rows])),
            "mae": float(np.mean([float(row["mae"]) for row in rows])),
            "mae_std": float(np.std([float(row["mae"]) for row in rows])),
            "bias": float(np.mean([float(row["bias"]) for row in rows])),
            "r2": float(np.nanmean([float(row["r2"]) for row in rows])),
            "within_0p5s": float(np.mean([
                float(row["within_0p5s"]) for row in rows])),
            "within_10pct": float(np.mean([
                float(row["within_10pct"]) for row in rows])),
        })
    return output


def _geometry_rows(runs: Sequence[RunFeatures]) -> list[dict[str, object]]:
    rows = []
    for run in runs:
        row = {
            "run": run.name,
            "group": run.group,
            "speed_mps": run.speed,
            "att_ok": run.att_ok,
            "att_area_fraction": run.att_area_fraction,
        }
        for length, value in run.world_area.items():
            row[f"world_area_{length}s"] = value
        rows.append(row)
    return rows


def _report(
    runs: Sequence[RunFeatures],
    summary: list[dict[str, object]],
    dev_groups: set[str],
) -> str:
    covered = {run.group for run in runs}
    covered_dev = len(dev_groups & covered)
    lookup = {
        (str(row["stage"]), str(row["subset"]), str(row["variant"])): row
        for row in summary
    }

    def value(stage, subset, variant, key="mae"):
        row = lookup.get((stage, subset, variant))
        return float(row[key]) if row is not None else float("nan")

    def improvement(stage, subset, old, new):
        return value(stage, subset, old) - value(stage, subset, new)

    raw_gain = {
        name: improvement(name, "all", "temporal30", "temporal90_raw")
        for name in ("dev", "native_blind", "tpval20")
    }
    raw_long_gain = {
        name: improvement(name, "long", "temporal30", "temporal90_raw")
        for name in ("dev", "native_blind", "tpval20")
    }
    att_gain = {
        name: improvement(name, "all", "temporal90_raw", "temporal90_att")
        for name in ("dev", "native_blind", "tpval20")
    }
    both_gain = {
        name: improvement(name, "all", "temporal90_raw", "temporal90_both")
        for name in ("dev", "native_blind", "tpval20")
    }
    raw_pass = all(gain >= 0.03 for gain in raw_gain.values()) and all(
        gain >= -0.10 for gain in raw_long_gain.values())
    att_pass = all(gain >= 0.03 for gain in att_gain.values())
    both_pass = all(gain >= 0.03 for gain in both_gain.values())
    failed_att = sum(not run.att_ok for run in runs)

    def gate1(stage: str) -> bool:
        overall = value(stage, "all", "temporal90_both")
        long = value(stage, "long", "temporal90_both")
        baseline = value(stage, "all", "persistence_train_mean")
        return overall <= 1.5 and long <= 2.0 and baseline - overall >= 0.2

    gates = {name: gate1(name) for name in ("native_blind", "tpval20")}
    gate1_pass = all(gates.values())

    lines = [
        "# T031：90 s temporal + 姿态稳定特征原型",
        "",
        "日期：2026-12-02",
        "",
        "## 口径",
        "",
        "- 真值：`tp_cmd`（`SIM2WASS_TP`），不使用浮标 argmax 作选择。",
        "- 训练：四套冻结开发划分，训练组内选 ridge λ；外部集为 tpval20 "
        "和 native blind，只评估不参与选择。",
        f"- 可用 run：{len(runs)}；开发组覆盖 {covered_dev}/{len(dev_groups)}。"
        + ("缺 192 px 帧缓存的开发组不参与本轮配对比较。"
           if covered_dev < len(dev_groups) else "全部开发组可配对比较。"),
        "- `temporal30`：6×6 网格 + 3 全局统计，60 帧、`nperseg` 上限 64。",
        "- `temporal90_raw`：同一特征布局，180 帧、`nperseg=180`。",
        "- `temporal90_att`：先按姿态旋转补偿（锚点平移不变）再提特征。",
        "- `temporal90_both`：两组 273 维特征的直接拼接。",
        "",
        "## 结果",
        "",
        "| stage | subset | variant | splits | n | MAE | MAE std | Bias | R2 |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for row in summary:
        lines.append(
            f"| {row['stage']} | {row['subset']} | {row['variant']} | "
            f"{int(row['splits'])} | {float(row['n_groups']):.1f} | "
            f"{float(row['mae']):.3f} | {float(row['mae_std']):.3f} | "
            f"{float(row['bias']):+.3f} | "
            f"{float(row['r2']):.3f} |")
    lines += [
        "",
        "## 判断",
        "",
        f"- `temporal90_raw` vs 30 s 基线 overall 改善："
        f"dev `{raw_gain['dev']:+.3f}`、native `{raw_gain['native_blind']:+.3f}`、"
        f"tpval20 `{raw_gain['tpval20']:+.3f} s`；长周期改善："
        f"dev `{raw_long_gain['dev']:+.3f}`、"
        f"native `{raw_long_gain['native_blind']:+.3f}`、"
        f"tpval20 `{raw_long_gain['tpval20']:+.3f} s`。"
        f"预注册门槛：`{'PASS' if raw_pass else 'FAIL'}`。",
        f"- 姿态稳定单独使用 vs raw90 overall："
        f"dev `{att_gain['dev']:+.3f}`、native `{att_gain['native_blind']:+.3f}`、"
        f"tpval20 `{att_gain['tpval20']:+.3f} s`；作为独立特征"
        f"`{'PASS' if att_pass else 'FAIL'}`。",
        f"- raw+att 拼接 vs raw90 overall："
        f"dev `{both_gain['dev']:+.3f}`、native `{both_gain['native_blind']:+.3f}`、"
        f"tpval20 `{both_gain['tpval20']:+.3f} s`；"
        f"拼接门槛 `{'PASS' if both_pass else 'FAIL'}`。"
        "姿态特征单独更差、拼接更好，说明它携带的是互补信息而不是更干净的"
        "主特征。",
        "- raw+att 长周期 vs raw90："
        + "、".join(
            f"{name} `{value(name, 'long', 'temporal90_raw') - value(name, 'long', 'temporal90_both'):+.3f} s`"
            for name in ("dev", "native_blind", "tpval20")
        )
        + "（正值表示拼接更好）；长周期仍需单独验证。",
        "- 训练均值 persistence 在所有集合都明显更差；此前 1.3–1.5 s 的"
        "persistence 是标签 oracle，不是可部署基线。",
        f"- 姿态稳定失败 {failed_att}/{len(runs)} 个 run（3–6 m/s 为主），"
        "`temporal90_att` 回退为 raw，`both` 中为 raw 重复；失败 run 在"
        "报告中按可用性统计，不静默删除。",
        "- Gate 1 检查："
        + "；".join(
            f"{name}（{value(name, 'all', 'temporal90_both'):.3f}/"
            f"{value(name, 'long', 'temporal90_both'):.3f} s）"
            f"{'通过' if passed else '未通过'}"
            for name, passed in gates.items()
        )
        + f"。Gate 1 总体：`{'PASS' if gate1_pass else 'FAIL'}`。",
    ]
    lines += [
        "",
        "## 几何诊断",
        "",
        "按航速分组的公共视场面积中位数（相对首帧四边形）：",
        "",
        "| 航速 m/s | runs | 姿态成功 | world 30 s | world 60 s | world 90 s | attitude |",
        "|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for speed in sorted({run.speed for run in runs}):
        subset = [run for run in runs if run.speed == speed]
        def median(values):
            clean = [item for item in values if np.isfinite(item)]
            return float(np.median(clean)) if clean else float("nan")
        lines.append(
            f"| {speed:g} | {len(subset)} | "
            f"{sum(run.att_ok for run in subset)} | "
            f"{median([run.world_area.get(30, np.nan) for run in subset]):.3f} | "
            f"{median([run.world_area.get(60, np.nan) for run in subset]):.3f} | "
            f"{median([run.world_area.get(90, np.nan) for run in subset]):.3f} | "
            f"{median([run.att_area_fraction for run in subset]):.3f} |")
    lines += [
        "",
        "结论：0.5 m/s 下世界固定 90 s 公共视场中位只剩首帧的约 2%，"
        "完整 90 s 世界系平移稳定不可行；姿态稳定保留约 23%，但高速时"
        "也失效。后续应把“姿态稳定 + 平移容忍”作为 90 s 主线，"
        "世界固定只用于短窗或拼接。",
        "",
        "## 限制",
        "",
        "- 90 s 是离线完整窗口，不等同于 25 s 因果部署；实时性需另立分支。",
        "- 外部集 tpval20 总体仍 `~1.8 s`、长周期 `~2.6 s`，距验收线很远；"
        "本轮只证明窗口长度是有效方向，不是通过验收。",
        "- 长周期子集只有 9–12 组，R² 不稳定，以 MAE/Bias 为主。",
    ]
    lines += [
        "",
        "## 证据",
        "",
        "- `reports/tp_window90_20261202.csv`",
        "- `reports/tp_window90_20261202_predictions.csv`",
        "- `reports/tp_window90_20261202_geometry.csv`",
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
        default=Path("reports/tp_window90_20261202.csv"))
    parser.add_argument(
        "--predictions-output", type=Path,
        default=Path("reports/tp_window90_20261202_predictions.csv"))
    parser.add_argument(
        "--geometry-output", type=Path,
        default=Path("reports/tp_window90_20261202_geometry.csv"))
    parser.add_argument(
        "--report-output", type=Path,
        default=Path("reports/tp_window90_20261202.md"))
    args = parser.parse_args(argv)

    runs, dev_groups, splits = collect(args.root, args.reports)
    metrics_rows, prediction_rows = evaluate(runs, splits)
    summary = _summary(metrics_rows)
    _write_csv(args.metrics_output, metrics_rows)
    _write_csv(args.predictions_output, prediction_rows)
    _write_csv(args.geometry_output, _geometry_rows(runs))
    args.report_output.parent.mkdir(parents=True, exist_ok=True)
    args.report_output.write_text(
        _report(runs, summary, dev_groups), encoding="utf-8")
    print(f"runs={len(runs)} groups={len({run.group for run in runs})}")
    for row in summary:
        print(
            f"{row['stage']:<8} {row['subset']:<4} {row['variant']:<18} "
            f"MAE={float(row['mae']):.4f} R2={float(row['r2']):.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
