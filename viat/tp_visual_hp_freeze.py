"""Freeze the normalized/high-pass visual model for WASS smoke tests."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from typing import Sequence

import numpy as np

from .group_learning_curve import _group_metric, _ridge_fit, _ridge_predict
from .hp_visual_features import FEATURE_DIM, hp_window_features
from .tp_window90 import EXTERNAL_PREFIXES, _audit_group_map, _dev_groups


MODEL_NAME = "tp_visual_hp_20261211"
LAMBDA = 30.0


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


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


def collect(root: Path, reports: Path):
    dev_groups, _ = _dev_groups(reports)
    audit = _audit_group_map(reports)
    rows = []
    for params_path in sorted(root.glob("*/params.json")):
        run = params_path.parent
        params = _read_json(params_path)
        group = params.get("SIM2WASS_GROUP_ID") or audit.get(run.name)
        external = any(run.name.startswith(prefix)
                       for prefix in EXTERNAL_PREFIXES.values())
        if group not in dev_groups and not external:
            continue
        manifest_path = run / "manifest.json"
        frames_path = run / "cache" / "cam0_s192_crop_c00000.npy"
        if not group or not manifest_path.exists() or not frames_path.exists():
            continue
        manifest = _read_json(manifest_path)
        if int(manifest.get("frame_count", 0)) < 180:
            continue
        frames = np.asarray(np.load(frames_path, mmap_mode="r")[:180])
        features, _ = hp_window_features(frames, dt=0.5)
        if features.shape != (FEATURE_DIM,):
            raise ValueError(f"{run.name}: bad feature shape {features.shape}")
        rows.append({
            "run": run.name,
            "group": str(group),
            "tp_cmd": float(params["SIM2WASS_TP"]),
            "features": features.astype(np.float32),
        })
    return rows, dev_groups


def _matrix(rows, groups):
    selected = [row for row in rows if row["group"] in groups]
    X = np.stack([row["features"] for row in selected])
    truth = np.asarray([row["tp_cmd"] for row in selected])
    group_array = np.asarray([row["group"] for row in selected], dtype=object)
    group_rows = {
        str(name): np.flatnonzero(group_array == name)
        for name in np.unique(group_array)
    }
    return X, truth, group_rows


def _metrics(target, pred):
    names = [f"g{i}" for i in range(len(target))]
    rows = {f"g{i}": np.asarray([i]) for i in range(len(target))}
    return _group_metric(names, rows, np.asarray(target), np.asarray(pred))


def freeze(root: Path, reports: Path) -> dict:
    rows, dev_groups = collect(root, reports)
    X, truth, group_rows = _matrix(rows, set(dev_groups))
    train_rows = np.concatenate([
        group_rows[group] for group in sorted(group_rows)
    ])
    model = _ridge_fit(X[train_rows], truth[train_rows], LAMBDA)
    external = {}
    for stage, prefix in EXTERNAL_PREFIXES.items():
        groups = {
            row["group"] for row in rows
            if row["run"].startswith(prefix)
        }
        Xe, te, gre = _matrix(rows, groups)
        pred = _ridge_predict(Xe, model)
        external[stage] = _metrics(te, pred)
    artifact = (
        Path(__file__).resolve().parents[1] / "models" / f"{MODEL_NAME}.npz")
    np.savez_compressed(
        artifact,
        mean=model[0], scale=model[1],
        target_mean=np.asarray([model[2]]), coef=model[3],
        version=np.asarray([1]),
        feature_dim=np.asarray([FEATURE_DIM]),
    )
    manifest = {
        "model": MODEL_NAME,
        "date": "2026-12-11",
        "git_commit": _git_commit(),
        "artifact": str(artifact),
        "artifact_sha256": _sha256(artifact),
        "lambda": LAMBDA,
        "features": {
            "type": "90 s raw visual, per-frame normalized, 10.5 s high-pass",
            "dim": FEATURE_DIM,
        },
        "training": {
            "groups": len(group_rows),
            "group_ids": sorted(group_rows),
        },
        "metrics_external": external,
        "note": "Trained on sim dev only; WASS is a smoke test, not training data.",
    }
    path = reports / f"{MODEL_NAME}.json"
    path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return {"manifest": manifest, "artifact": str(artifact)}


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
