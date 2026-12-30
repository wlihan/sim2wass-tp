"""Freeze the V2b visual+IMU dual-model candidate for Gate 4.

Training pool: 114 development groups + 12 targeted Tp=10/11 groups
(seeds 38001-38012).  Prediction: 0.5 * visual ridge + 0.5 * IMU ridge.
Gate 3 is diagnostic only; it is not used to select the mixture.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

import numpy as np

from .group_learning_curve import _ridge_fit, _ridge_predict
from .tp_imu90_fusion import EXTERNAL_PREFIXES, build_fusion_run, collect
from .tp_v2 import Rule, _features, _metrics_for_groups
from .tp_v2b import _group_rows


MODEL_NAME = "tp_v2b_visual_imu_20261212"
LAMBDA = 30.0
WEIGHT = 0.5


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _commit() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True,
            cwd=Path(__file__).resolve().parents[1]).strip()
    except Exception:
        return "unknown"


def _train(models_runs, which):
    X = np.concatenate([_features(run, which) for run in models_runs])
    y = np.asarray([run.tp_cmd for run in models_runs])
    return _ridge_fit(X, y, LAMBDA)


def _predict(models_runs, model, which):
    X = np.concatenate([_features(run, which) for run in models_runs])
    return _ridge_predict(X, model)


def _metrics(test_runs, visual_model, imu_model):
    pv = _predict(test_runs, visual_model, "visual")
    pi = _predict(test_runs, imu_model, "imu")
    pred = WEIGHT * pv + (1.0 - WEIGHT) * pi
    truth = np.asarray([run.tp_cmd for run in test_runs])
    group_rows = _group_rows(test_runs)
    return _metrics_for_groups(list(group_rows), group_rows, truth, pred)


def freeze(main_root: Path, target_root: Path, reports: Path):
    runs, splits = collect(main_root, reports)
    dev_groups = {run.group for run in runs if not any(
        run.name.startswith(prefix) for prefix in EXTERNAL_PREFIXES.values())}
    dev_runs = [run for run in runs if run.group in dev_groups]
    external_runs = [run for run in runs if run.group not in dev_groups]
    targeted = []
    for params in sorted(target_root.glob("tptarget_20261212_*/params.json")):
        item = build_fusion_run(params.parent)
        if item is not None:
            targeted.append(item)
    train_runs = dev_runs + targeted
    visual_model = _train(train_runs, "visual")
    imu_model = _train(train_runs, "imu")

    external = {}
    for stage, prefix in EXTERNAL_PREFIXES.items():
        test = [run for run in external_runs if run.name.startswith(prefix)]
        if test:
            external[stage] = _metrics(test, visual_model, imu_model)
    gate3_runs = []
    for params in sorted(main_root.glob("tpgate3_20261208_*/params.json")):
        item = build_fusion_run(params.parent)
        if item is not None:
            gate3_runs.append(item)
    gate3 = _metrics(gate3_runs, visual_model, imu_model) if gate3_runs else {}

    artifact_path = (
        Path(__file__).resolve().parents[1] / "models" / f"{MODEL_NAME}.npz")
    np.savez_compressed(
        artifact_path,
        visual_mean=visual_model[0],
        visual_scale=visual_model[1],
        visual_target_mean=np.asarray([visual_model[2]]),
        visual_coef=visual_model[3],
        imu_mean=imu_model[0],
        imu_scale=imu_model[1],
        imu_target_mean=np.asarray([imu_model[2]]),
        imu_coef=imu_model[3],
        weight=np.asarray([WEIGHT]),
        visual_dim=np.asarray([546]),
        imu_dim=np.asarray([68]),
        version=np.asarray([1]),
    )
    manifest = {
        "model": MODEL_NAME,
        "date": "2026-12-12",
        "git_commit": _commit(),
        "artifact": str(artifact_path),
        "artifact_sha256": _sha256(artifact_path),
        "lambda": LAMBDA,
        "fusion": {"kind": "weighted", "visual_weight": WEIGHT,
                   "imu_weight": 1.0 - WEIGHT},
        "features": {"visual": 546, "imu": 68},
        "training": {
            "dev_groups": len(dev_groups),
            "targeted_groups": len({run.group for run in targeted}),
            "targeted_group_ids": sorted({run.group for run in targeted}),
            "targeted_seeds": sorted({
                run.name.split("_s")[-1].split("_")[0]
                for run in targeted
            }),
        },
        "external": external,
        "gate3_diagnostic": gate3,
        "note": "Gate 4 candidate; Gate 3 was diagnostic only.",
    }
    manifest_path = reports / f"{MODEL_NAME}.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    report_path = reports / f"{MODEL_NAME}.md"
    report_path.write_text(_report(manifest), encoding="utf-8")
    return manifest


def predict_artifact(artifact_path: Path, visual: np.ndarray, imu: np.ndarray):
    artifact = np.load(artifact_path, allow_pickle=False)
    visual_model = (
        artifact["visual_mean"], artifact["visual_scale"],
        float(np.asarray(artifact["visual_target_mean"]).reshape(-1)[0]),
        artifact["visual_coef"],
    )
    imu_model = (
        artifact["imu_mean"], artifact["imu_scale"],
        float(np.asarray(artifact["imu_target_mean"]).reshape(-1)[0]),
        artifact["imu_coef"],
    )
    pv = _ridge_predict(visual, visual_model)
    pi = _ridge_predict(imu, imu_model)
    weight = float(np.asarray(artifact["weight"]).reshape(-1)[0])
    return weight * pv + (1.0 - weight) * pi


def _report(manifest):
    lines = [
        "# V2b 冻结：Gate 4 候选",
        "",
        "- 视觉 546 维 + IMU 68 维；两个独立 ridge，λ=30。",
        "- 融合：0.5 × 视觉 + 0.5 × IMU。",
        "- 训练：114 开发组 + 12 个 Tp=10/11 定向组（seed 38001–38012）。",
        f"- 工件：`{manifest['artifact']}`",
        f"- SHA256：`{manifest['artifact_sha256']}`",
        "- Gate 3 只做诊断，未参与融合权重选择。",
        "",
        "## 外部指标",
        "",
        "| 外部批 | 子集 | MAE | Bias | R² |",
        "|---|---|---:|---:|---:|",
    ]
    for stage, rows in manifest["external"].items():
        for row in rows:
            if row["subset"] in ("all", "core", "core_long"):
                lines.append(
                    f"| {stage} | {row['subset']} | {row['mae']:.3f} | "
                    f"{row['bias']:+.3f} | {row['r2']:.3f} |")
    lines += ["", "## Gate 3 诊断", ""]
    for row in manifest.get("gate3_diagnostic", []):
        if row["subset"] in ("all", "core", "core_long"):
            lines.append(
                f"- {row['subset']}: MAE {row['mae']:.3f}, "
                f"Bias {row['bias']:+.3f}, R² {row['r2']:.3f}")
    lines += [
        "",
        "## 规则",
        "",
        "- Gate 4 只加载该工件评估，不再调权重、λ 或特征。",
    ]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", type=Path,
        default=Path("/media/lyh/新加卷/sim2wass_datasets"))
    parser.add_argument(
        "--target-root", type=Path,
        default=Path("/home/lyh/sim2wass_targeted_20261212"))
    parser.add_argument("--reports", type=Path, default=Path("reports"))
    args = parser.parse_args(argv)
    manifest = freeze(args.root, args.target_root, args.reports)
    print(manifest["artifact"])
    print(manifest["artifact_sha256"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
