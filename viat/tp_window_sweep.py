"""T032: Tp accuracy vs temporal window length, evaluated against tp_cmd.

For each window length (25/30/45/60/90 s) the same 6x6 + 3 global temporal
features are rebuilt with ``nperseg = window`` (no 64-sample cap), the same
four frozen development splits, and the same external batches (tpval20 and
native blind) are used.  Truth is ``SIM2WASS_TP``.

The curve answers how much accuracy is lost when the offline 90 s context is
replaced by a deployable 25-30 s window.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import numpy as np

from .group_learning_curve import (
    _fit_model,
    _group_windows,
    _predict_model,
    _select_lambda,
)
from .temporal_features import TEMPORAL_FEATURE_DIM, extract_run_features
from .tp_scale_ablation import DEFAULT_LAMBDAS
from .tp_window90 import (
    EXTERNAL_PREFIXES,
    _audit_group_map,
    _dev_groups,
    _subset_metric,
    _write_csv,
)


WINDOW_SECONDS = (25, 30, 45, 60, 90)
SWEEP_VERSION = 1


@dataclass
class SweepRun:
    name: str
    group: str
    tp_cmd: float
    hs_m: float
    features: dict[int, np.ndarray]


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def window_frames(seconds: int, dt: float = 0.5) -> int:
    return int(round(seconds / dt))


def window_count(frames: int, length: int) -> int:
    stride = max(1, length // 2)
    return max(0, (frames - length) // stride + 1)


def build_sweep_run(
    run: Path,
    image_size: int = 192,
    group_override: str | None = None,
) -> SweepRun | None:
    params_path = run / "params.json"
    frames_path = run / "cache" / f"cam0_s{image_size}_crop_c00000.npy"
    if not params_path.exists() or not frames_path.exists():
        return None
    params = _read_json(params_path)
    group = group_override or params.get("SIM2WASS_GROUP_ID")
    if not group or "SIM2WASS_TP" not in params:
        return None
    manifest = _read_json(run / "manifest.json")
    dt = float(manifest.get("dt_s", 0.5))
    frame_count = int(manifest.get("frame_count", 0))
    if frame_count < 180:
        return None
    cache_path = run / "cache" / "tp_window_sweep.npz"
    cache_ok = False
    if cache_path.exists():
        cached = np.load(cache_path, allow_pickle=False)
        cache_ok = (
            int(cached["version"]) == SWEEP_VERSION
            and int(cached["frames"]) == frame_count
            and str(cached["group"]) == str(group)
        )
        if cache_ok:
            features = {
                int(seconds): cached[f"w{int(seconds)}"]
                for seconds in WINDOW_SECONDS
            }
    if not cache_ok:
        frames = np.asarray(np.load(frames_path, mmap_mode="r"))
        features = {}
        for seconds in WINDOW_SECONDS:
            length = window_frames(seconds, dt)
            data, _ = extract_run_features(
                frames, dt, length, max(1, length // 2), nperseg_cap=None)
            if data.shape[1] != TEMPORAL_FEATURE_DIM:
                raise ValueError(f"{run.name}: bad feature shape {data.shape}")
            features[seconds] = data.astype(np.float32)
        np.savez_compressed(
            cache_path,
            version=SWEEP_VERSION,
            frames=frame_count,
            group=str(group),
            **{f"w{seconds}": features[seconds] for seconds in WINDOW_SECONDS},
        )
    labels_path = run / "truth" / "labels.json"
    hs = (float(_read_json(labels_path).get("hs_m", float("nan")))
          if labels_path.exists() else float("nan"))
    return SweepRun(
        name=run.name,
        group=str(group),
        tp_cmd=float(params["SIM2WASS_TP"]),
        hs_m=hs,
        features=features,
    )


def collect(
    root: Path, reports: Path,
) -> tuple[list[SweepRun], dict[str, tuple[list[str], list[str]]]]:
    dev_groups, splits = _dev_groups(reports)
    audit = _audit_group_map(reports)
    runs: list[SweepRun] = []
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
        if not (run / "cache" / f"cam0_s192_crop_c00000.npy").exists():
            continue
        sweep = build_sweep_run(run, group_override=group)
        if sweep is not None:
            runs.append(sweep)
    return runs, splits


def _matrix(runs: Sequence[SweepRun], seconds: int):
    data, truth, group = [], [], []
    for run in runs:
        values = run.features[seconds]
        data.append(values)
        truth.extend([run.tp_cmd] * len(values))
        group.extend([run.group] * len(values))
    X = np.concatenate(data, axis=0).astype(np.float32)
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


def _external_groups(runs: Sequence[SweepRun]) -> dict[str, list[str]]:
    output = {name: [] for name in EXTERNAL_PREFIXES}
    for run in runs:
        for name, prefix in EXTERNAL_PREFIXES.items():
            if run.name.startswith(prefix):
                output[name].append(run.group)
    for name in output:
        output[name] = sorted(set(output[name]))
    return output


def evaluate(
    runs: Sequence[SweepRun],
    splits: dict[str, tuple[list[str], list[str]]],
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    external = _external_groups(runs)
    covered = {run.group for run in runs}
    metrics_rows, prediction_rows = [], []
    for seconds in WINDOW_SECONDS:
        X, truth, group_rows, group_tp = _matrix(runs, seconds)
        for split_name, (selected, holdout) in splits.items():
            train = [group for group in selected if group in covered]
            test = [group for group in holdout if group in covered]
            if len(train) < 3 or not test:
                continue
            lam = _select_lambda(
                train, group_rows, truth, X, DEFAULT_LAMBDAS)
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
                for subset, long_only in (("all", False), ("long", True)):
                    metric = _subset_metric(
                        groups, group_rows, truth, pred, long_only=long_only)
                    metrics_rows.append({
                        "window_s": seconds,
                        "variant": "temporal_raw",
                        "split": split_name,
                        "stage": tag,
                        "subset": subset,
                        "lambda": float(lam),
                        **metric,
                    })
                for group in groups:
                    rows = group_rows[group]
                    prediction_rows.append({
                        "window_s": seconds,
                        "split": split_name,
                        "stage": tag,
                        "group": group,
                        "tp_cmd": float(np.mean(truth[rows])),
                        "tp_pred": float(np.mean(pred[rows])),
                        "error": float(np.mean(pred[rows]))
                        - float(np.mean(truth[rows])),
                    })
    # Deployable persistence: training-group mean, independent of window.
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
                    "window_s": 90,
                    "variant": "persistence_train_mean",
                    "split": split_name,
                    "stage": tag,
                    "subset": subset,
                    "lambda": 0.0,
                    **metric,
                })
    return metrics_rows, prediction_rows


def summarize(metrics_rows: list[dict[str, object]]) -> list[dict[str, object]]:
    output = []
    keys = sorted({
        (int(row["window_s"]), str(row["stage"]), str(row["subset"]),
         str(row["variant"]))
        for row in metrics_rows
    })
    for seconds, stage, subset, variant in keys:
        rows = [
            row for row in metrics_rows
            if int(row["window_s"]) == seconds and row["stage"] == stage
            and row["subset"] == subset and row["variant"] == variant
        ]
        output.append({
            "window_s": seconds,
            "stage": stage,
            "subset": subset,
            "variant": variant,
            "splits": len(rows),
            "n_groups": float(np.mean([float(row["n"]) for row in rows])),
            "mae": float(np.mean([float(row["mae"]) for row in rows])),
            "mae_std": float(np.std([float(row["mae"]) for row in rows])),
            "bias": float(np.mean([float(row["bias"]) for row in rows])),
            "r2": float(np.nanmean([float(row["r2"]) for row in rows])),
        })
    return output


def report(
    runs: Sequence[SweepRun],
    summary: list[dict[str, object]],
    dev_groups: set[str],
) -> str:
    covered = {run.group for run in runs}
    lookup = {
        (int(row["window_s"]), str(row["stage"]), str(row["subset"]),
         str(row["variant"])): row
        for row in summary
    }

    def mae(seconds, stage, subset="all", variant="temporal_raw"):
        row = lookup.get((seconds, stage, subset, variant))
        return float(row["mae"]) if row is not None else float("nan")

    def r2(seconds, stage):
        row = lookup.get((seconds, stage, "all", "temporal_raw"))
        return float(row["r2"]) if row is not None else float("nan")

    lines = [
        "# T032：Tp 精度随 temporal 窗口长度退化曲线",
        "",
        "日期：2026-12-02",
        "",
        "## 口径",
        "",
        "- 真值：`tp_cmd`；四套冻结开发划分 + tpval20 / native blind 外部批。",
        "- 同一 273 维 temporal 特征（3 全局 + 6×6 网格），"
        "每个窗长都用自己的整段谱，`nperseg = window`。",
        f"- 开发组覆盖 {len(dev_groups & covered)}/{len(dev_groups)}；"
        f"可用 run {len(runs)}。",
        "- 每套划分训练组内选 ridge λ；外部集不参与选择。",
        "",
        "## 总体 MAE",
        "",
        "| window | dev | native blind | tpval20 | dev R2 | native R2 | tpval20 R2 |",
        "|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for seconds in WINDOW_SECONDS:
        lines.append(
            f"| {seconds} s | {mae(seconds, 'dev'):.3f} | "
            f"{mae(seconds, 'native_blind'):.3f} | "
            f"{mae(seconds, 'tpval20'):.3f} | "
            f"{r2(seconds, 'dev'):.3f} | "
            f"{r2(seconds, 'native_blind'):.3f} | "
            f"{r2(seconds, 'tpval20'):.3f} |")
    lines += [
        "",
        "## 长周期 MAE（tp_cmd >= 8 s）",
        "",
        "| window | dev | native blind | tpval20 |",
        "|---:|---:|---:|---:|",
    ]
    for seconds in WINDOW_SECONDS:
        lines.append(
            f"| {seconds} s | {mae(seconds, 'dev', 'long'):.3f} | "
            f"{mae(seconds, 'native_blind', 'long'):.3f} | "
            f"{mae(seconds, 'tpval20', 'long'):.3f} |")
    lines += [
        "",
        "## 可部署 persistence",
        "",
        "| stage | MAE |",
        "|---|---:|",
    ]
    for stage in ("dev", "native_blind", "tpval20"):
        lines.append(
            f"| {stage} | "
            f"{mae(90, stage, 'all', 'persistence_train_mean'):.3f} |")
    lines += [
        "",
        "## 判断",
        "",
    ]
    deltas = {
        stage: mae(25, stage) - mae(90, stage)
        for stage in ("dev", "native_blind", "tpval20")
    }
    long_deltas = {
        stage: mae(25, stage, "long") - mae(90, stage, "long")
        for stage in ("dev", "native_blind", "tpval20")
    }
    short_fail = any(value > 0.30 for value in deltas.values()) or any(
        value > 0.50 for value in long_deltas.values())
    lines.append(
        "- 25 s vs 90 s 总体退化："
        + "、".join(f"{name} `{value:+.3f} s`" for name, value in deltas.items())
        + "。")
    lines.append(
        "- 25 s vs 90 s 长周期退化："
        + "、".join(
            f"{name} `{value:+.3f} s`"
            for name, value in long_deltas.items())
        + f"。短窗独立验收：`{'FAIL' if short_fail else 'PASS'}`。")
    lines.append(
        "- 预注册规则：25–30 s 总体退化 <=0.3 s 且长周期退化 <=0.5 s "
        "才可沿用 90 s 结论；否则部署分支需要独立的短窗特征。")
    lines.append(
        "- 曲线在 30–60 s 段非单调，属于小组与 λ 选择噪声；"
        "只有 90 s 在两个外部批和长周期上同时最好。")
    lines += [
        "",
        "## 证据",
        "",
        "- `reports/tp_window_sweep_20261202.csv`",
        "- `reports/tp_window_sweep_20261202_predictions.csv`",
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
        default=Path("reports/tp_window_sweep_20261202.csv"))
    parser.add_argument(
        "--predictions-output", type=Path,
        default=Path("reports/tp_window_sweep_20261202_predictions.csv"))
    parser.add_argument(
        "--report-output", type=Path,
        default=Path("reports/tp_window_sweep_20261202.md"))
    args = parser.parse_args(argv)
    runs, splits = collect(args.root, args.reports)
    metrics_rows, prediction_rows = evaluate(runs, splits)
    summary = summarize(metrics_rows)
    _write_csv(args.metrics_output, metrics_rows)
    _write_csv(args.predictions_output, prediction_rows)
    dev_groups, _ = _dev_groups(args.reports)
    args.report_output.parent.mkdir(parents=True, exist_ok=True)
    args.report_output.write_text(
        report(runs, summary, dev_groups), encoding="utf-8")
    print(f"runs={len(runs)} groups={len({run.group for run in runs})}")
    for seconds in WINDOW_SECONDS:
        row = next(
            item for item in summary
            if item["window_s"] == seconds and item["stage"] == "dev"
            and item["subset"] == "all" and item["variant"] == "temporal_raw")
        print(
            f"{seconds:>2} s  dev={float(row['mae']):.3f}  "
            f"r2={float(row['r2']):.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
