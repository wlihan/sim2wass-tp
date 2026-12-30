"""Freeze the 90 s raw-visual Tp model for WASS smoke tests.

WASS has no IMU/poses, so the 614-d visual+IMU model cannot be applied.
This artifact uses only the 273-d raw temporal descriptor from T031,
trained on all 114 development groups with the frozen ridge lambda=30.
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

from .group_learning_curve import _group_metric, _ridge_fit, _ridge_predict
from .tp_window90 import collect


MODEL_NAME = "tp_vision_raw_20261211"
LAMBDA = 30.0
FEATURE_DIM = 273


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


def _matrix(runs, groups: Sequence[str]):
    rows = []
    truth = []
    group = []
    for run in runs:
        if run.group not in groups:
            continue
        rows.append(np.asarray(run.temporal90_raw, dtype=np.float32))
        truth.extend([run.tp_cmd] * len(run.temporal90_raw))
        group.extend([run.group] * len(run.temporal90_raw))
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


def _metrics(target, output, mode: str = "all"):
    groups = [f"g{i}" for i in range(len(target))]
    return _group_metric(
        groups, {f"g{i}": np.asarray([i]) for i in range(len(target))},
        np.asarray(target), np.asarray(output))


def _subset(target, output, lo=-np.inf, hi=np.inf):
    mask = (target >= lo) & (target <= hi)
    return _metrics(target[mask], output[mask])


def freeze(root: Path, reports: Path) -> dict:
    runs, dev_groups, _ = collect(root, reports)
    dev_groups = set(dev_groups)
    X, truth, group_rows, group_tp = _matrix(runs, dev_groups)
    train_groups = sorted(group_tp)
    train_rows = np.concatenate([group_rows[group] for group in train_groups])
    model = _ridge_fit(X[train_rows], truth[train_rows], LAMBDA)

    external = {}
    for stage, prefix in (("native_blind", "tpnative_blind_"),
                          ("tpval20", "tpval20_")):
        groups = sorted({
            run.group for run in runs
            if run.name.startswith(prefix) and run.group not in dev_groups
        })
        if not groups:
            continue
        Xe, te, gr, gt = _matrix(runs, groups)
        pred = _ridge_predict(Xe, model)
        external[stage] = {
            "all": _metrics(te, pred),
            "core": _subset(te, pred, -np.inf, 10.0),
            "core_long": _subset(te, pred, 8.0, 10.0),
        }
    artifact_path = (
        Path(__file__).resolve().parents[1] / "models" / f"{MODEL_NAME}.npz")
    artifact_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        artifact_path,
        mean=model[0], scale=model[1],
        target_mean=np.asarray([model[2]]), coef=model[3],
        version=np.asarray([1]),
        feature_dim=np.asarray([X.shape[1]]),
    )
    manifest = {
        "model": MODEL_NAME,
        "date": "2026-12-11",
        "git_commit": _git_commit(),
        "artifact": str(artifact_path),
        "artifact_sha256": _sha256(artifact_path),
        "lambda": LAMBDA,
        "features": {"temporal90_raw": FEATURE_DIM},
        "training": {"groups": len(train_groups), "group_ids": train_groups},
        "metrics_external": external,
        "note": "WASS has no IMU; this is the vision-only smoke-test model.",
    }
    manifest_path = reports / f"{MODEL_NAME}.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return {"manifest": manifest, "artifact": str(artifact_path)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", type=Path,
        default=Path("/media/lyh/新加卷/sim2wass_datasets"))
    parser.add_argument("--reports", type=Path, default=Path("reports"))
    args = parser.parse_args(argv)
    result = freeze(args.root, args.reports)
    print(json.dumps(result["manifest"]["metrics_external"], indent=2))
    print(result["artifact"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
