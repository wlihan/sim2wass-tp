"""Freeze the T033 visual+IMU core model (Tp 3-10 s) for Gate 3.

The frozen model is a single ridge trained on all 114 development groups
(not the four split models).  Features are the 546-d T031 visual descriptor
plus 34-d 90 s IMU heave PSD and 34-d acceleration-equivalent PSD.

The artifact stores standardization statistics and coefficients only; no
data or labels are embedded.  The manifest records code hashes, feature
versions, training groups and external metrics.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import subprocess
from pathlib import Path
from typing import Sequence

import numpy as np

from .group_learning_curve import _ridge_fit, _ridge_predict
from .tp_imu90_fusion import (
    FusionRun,
    _dev_groups,
    _external_groups,
    _metric,
    collect,
    matrix,
)


MODEL_NAME = "tp_core_visual_imu_20261208"
LAMBDA = 30.0
DOMAIN_MIN = 3.0
DOMAIN_MAX = 10.0
CORE_LONG = (8.0, 10.0)
VARIANTS = ("core", "core_long", "all", "ext")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _git_commit() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True,
            cwd=Path(__file__).resolve().parents[1]).strip()
    except Exception:
        return "unknown"


def build_training(runs: Sequence[FusionRun], dev_groups: set[str]):
    X, truth, group_rows, group_tp = matrix(runs, "visual+imu_both")
    train = [group for group in sorted(dev_groups) if group in group_rows]
    train_rows = np.concatenate([group_rows[group] for group in train])
    model = _ridge_fit(X[train_rows], truth[train_rows], LAMBDA)
    return model, X, truth, group_rows, group_tp, train


def evaluate_external(
    model, X, truth, group_rows, runs: Sequence[FusionRun],
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    external = _external_groups(runs)
    metrics_rows, prediction_rows = [], []
    for stage, groups in external.items():
        present = [group for group in groups if group in group_rows]
        if not present:
            continue
        rows = np.concatenate([group_rows[group] for group in present])
        pred = np.full(len(truth), np.nan, dtype=np.float64)
        pred[rows] = _ridge_predict(X[rows], model)
        for mode in VARIANTS:
            metric = _metric(present, group_rows, truth, pred, mode)
            metrics_rows.append({
                "stage": stage,
                "subset": mode,
                **metric,
            })
        for group in present:
            rows_g = group_rows[group]
            prediction_rows.append({
                "stage": stage,
                "group": group,
                "tp_cmd": float(np.mean(truth[rows_g])),
                "tp_pred": float(np.mean(pred[rows_g])),
                "error": float(np.mean(pred[rows_g]))
                - float(np.mean(truth[rows_g])),
            })
    return metrics_rows, prediction_rows


def _metric_lookup(rows):
    return {
        (str(row["stage"]), str(row["subset"])): row
        for row in rows
    }


def _report(
    manifest: dict[str, object],
    metrics_rows: list[dict[str, object]],
) -> str:
    lookup = _metric_lookup(metrics_rows)

    def value(stage, subset, key):
        row = lookup.get((stage, subset))
        return float(row[key]) if row is not None else float("nan")

    lines = [
        "# Tp 核心模型冻结（Gate 3 起点）",
        "",
        "日期：2026-12-08",
        "",
        "## 冻结内容",
        "",
        f"- 模型：`{MODEL_NAME}`。",
        "- 特征：90 s 视觉 raw+att（546 维）+ 90 s IMU heave PSD（34 维）"
        "+ 加速度等效 PSD（34 维），共 614 维。",
        "- Ridge：固定 λ=30；在全部 114 个开发组上重训一个部署模型。",
        "- 域：Tp 3–10 s；核心长周期 8–10 s。",
        f"- 模型工件 SHA256：`{manifest['artifact_sha256']}`。",
        f"- 代码提交：`{manifest['git_commit']}`。",
        "",
        "## 外部指标（tp_cmd）",
        "",
        "| stage | 核心 3–10 | 核心 8–10 | overall | 扩展 >10 | R² 核心 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for stage in ("native_blind", "tpval20"):
        lines.append(
            f"| {stage} | {value(stage, 'core', 'mae'):.3f} | "
            f"{value(stage, 'core_long', 'mae'):.3f} | "
            f"{value(stage, 'all', 'mae'):.3f} | "
            f"{value(stage, 'ext', 'mae'):.3f} | "
            f"{value(stage, 'core', 'r2'):.3f} |")
    lines += [
        "",
        "## Gate 2 核对",
        "",
    ]
    for stage in ("native_blind", "tpval20"):
        passed = (
            value(stage, "core", "mae") <= 1.0
            and value(stage, "core_long", "mae") <= 1.3
            and value(stage, "core", "r2") >= 0.5
        )
        lines.append(
            f"- {stage} 核心域 Gate 2：`{'PASS' if passed else 'FAIL'}`。")
    lines += [
        "",
        "## 冻结规则",
        "",
        "- 不再修改特征、λ、窗口、IMU 链或阈值；所有 Gate 3 数据只做测试。",
        "- 新 seed 数据必须来自干净仿真构建；当前 `sim/` 工作树的他项目改动"
        "不得进入 Gate 3。",
        "- 真实数据迁移先走格式/标定/对齐审计，不直接重训。",
        "",
        "## 证据",
        "",
        "- `models/tp_core_visual_imu_20261208.npz`",
        "- `reports/tp_core_freeze_20261208.json`",
        "- `reports/tp_core_freeze_20261208_metrics.csv`",
        "- `reports/tp_core_freeze_20261208_predictions.csv`",
    ]
    return "\n".join(lines)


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


def freeze(
    root: Path,
    reports: Path,
    artifact_path: Path,
    manifest_path: Path,
    metrics_path: Path,
    predictions_path: Path,
    report_path: Path,
) -> dict[str, object]:
    runs, splits = collect(root, reports)
    dev_groups, _ = _dev_groups(reports)
    model, X, truth, group_rows, group_tp, train = build_training(runs, dev_groups)
    metrics_rows, prediction_rows = evaluate_external(
        model, X, truth, group_rows, runs)
    artifact_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        artifact_path,
        mean=model[0],
        scale=model[1],
        target_mean=model[2],
        coef=model[3],
        version=np.asarray([1]),
        lambda_value=np.asarray([LAMBDA]),
        feature_dim=np.asarray([X.shape[1]]),
    )
    source_files = [
        Path(__file__).resolve(),
        Path(__file__).resolve().parents[1] / "viat" / "tp_imu90_fusion.py",
        Path(__file__).resolve().parents[1] / "viat" / "tp_window90.py",
        Path(__file__).resolve().parents[1] / "viat" / "temporal_features.py",
    ]
    manifest = {
        "model": MODEL_NAME,
        "date": "2026-12-08",
        "git_commit": _git_commit(),
        "artifact": str(artifact_path),
        "artifact_sha256": _sha256(artifact_path),
        "lambda": LAMBDA,
        "domain": {
            "min_tp_s": DOMAIN_MIN,
            "max_tp_s": DOMAIN_MAX,
            "core_long_s": list(CORE_LONG),
        },
        "features": {
            "visual": 546,
            "imu_heave": 34,
            "imu_acc": 34,
            "total": int(X.shape[1]),
            "visual_window_s": 90,
            "imu_nperseg": 180,
        },
        "training": {
            "groups": len(train),
            "rows": int(sum(len(group_rows[group]) for group in train)),
            "group_ids": train,
            "imu_sources": _source_counts(runs),
        },
        "code_sha256": {path.name: _sha256(path) for path in source_files},
        "metrics_external": metrics_rows,
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    _write_csv(metrics_path, metrics_rows)
    _write_csv(predictions_path, prediction_rows)
    report_path.write_text(
        _report(manifest, metrics_rows), encoding="utf-8")
    return manifest


def _source_counts(runs: Sequence[FusionRun]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for run in runs:
        counts[run.imu_source] = counts.get(run.imu_source, 0) + 1
    return counts


def predict_artifact(artifact_path: Path, run_path: Path) -> float:
    """Deterministic single-run inference for format/roundtrip checks."""
    from .tp_imu90_fusion import build_fusion_run

    artifact = np.load(artifact_path, allow_pickle=False)
    run = build_fusion_run(run_path)
    if run is None:
        raise ValueError(f"cannot build frozen features for {run_path}")
    X = np.concatenate(
        [run.visual, run.imu_heave[None], run.imu_acc[None]], axis=1)
    model = (
        artifact["mean"], artifact["scale"],
        float(np.asarray(artifact["target_mean"]).reshape(-1)[0]),
        artifact["coef"],
    )
    return float(_ridge_predict(X, model)[0])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", type=Path,
        default=Path("/media/lyh/新加卷/sim2wass_datasets"))
    parser.add_argument("--reports", type=Path, default=Path("reports"))
    parser.add_argument(
        "--artifact", type=Path,
        default=Path("models/tp_core_visual_imu_20261208.npz"))
    parser.add_argument(
        "--manifest", type=Path,
        default=Path("reports/tp_core_freeze_20261208.json"))
    parser.add_argument(
        "--metrics", type=Path,
        default=Path("reports/tp_core_freeze_20261208_metrics.csv"))
    parser.add_argument(
        "--predictions", type=Path,
        default=Path("reports/tp_core_freeze_20261208_predictions.csv"))
    parser.add_argument(
        "--report", type=Path,
        default=Path("reports/tp_core_freeze_20261208.md"))
    args = parser.parse_args(argv)
    manifest = freeze(
        args.root, args.reports, args.artifact, args.manifest,
        args.metrics, args.predictions, args.report)
    print(
        f"frozen={manifest['model']} sha256={manifest['artifact_sha256'][:16]} "
        f"groups={manifest['training']['groups']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
