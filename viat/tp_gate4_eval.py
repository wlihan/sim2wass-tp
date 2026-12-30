"""Gate 4 evaluation for the frozen V2b dual-model candidate."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path

import numpy as np

from .group_learning_curve import _ridge_predict
from .tp_gate3_eval import _bootstrap_mae, _metrics
from .tp_imu90_fusion import build_fusion_run


TAG = "tpgate4_20261212_"
MIN_GROUPS = 40
MIN_CORE_LONG = 15


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_csv(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def evaluate(root: Path, artifact_path: Path, manifest_path: Path):
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    actual_hash = _sha256(artifact_path)
    if actual_hash != manifest.get("artifact_sha256"):
        raise ValueError("V2b artifact hash mismatch")
    artifact = np.load(artifact_path, allow_pickle=False)
    visual_model = (
        artifact["visual_mean"], artifact["visual_scale"],
        float(np.asarray(artifact["visual_target_mean"]).reshape(-1)[0]),
        artifact["visual_coef"])
    imu_model = (
        artifact["imu_mean"], artifact["imu_scale"],
        float(np.asarray(artifact["imu_target_mean"]).reshape(-1)[0]),
        artifact["imu_coef"])
    weight = float(np.asarray(artifact["weight"]).reshape(-1)[0])
    runs = []
    for params in sorted(root.glob(f"{TAG}*/params.json")):
        item = build_fusion_run(params.parent)
        if item is not None:
            runs.append(item)
    if not runs:
        raise ValueError(f"no Gate 4 runs under {root}")
    visual = np.concatenate([run.visual for run in runs])
    imu = np.concatenate(
        [np.concatenate([run.imu_heave[None], run.imu_acc[None]], axis=1)
         for run in runs])
    pred = weight * _ridge_predict(visual, visual_model) + (
        1.0 - weight) * _ridge_predict(imu, imu_model)
    truth = np.asarray([run.tp_cmd for run in runs])
    group = np.asarray([run.group for run in runs])
    group_rows = {
        str(name): np.flatnonzero(group == name)
        for name in np.unique(group)
    }
    groups = list(group_rows)
    target = truth
    core = target <= 10.0
    core_long = (target >= 8.0) & (target <= 10.0)
    ext = target > 10.0
    result = {
        "artifact": str(artifact_path),
        "artifact_sha256": actual_hash,
        "groups": len(groups),
        "core_groups": int(core.sum()),
        "core_long_groups": int(core_long.sum()),
        "ext_groups": int(ext.sum()),
        "all": _metrics(target, pred),
        "core": _metrics(target[core], pred[core]),
        "core_long": _metrics(target[core_long], pred[core_long]),
    }
    if int(ext.sum()) >= 2:
        result["ext"] = _metrics(target[ext], pred[ext])
    result["core_bootstrap"] = _bootstrap_mae(
        target[core], pred[core], seed=20261212)
    result["core_long_bootstrap"] = _bootstrap_mae(
        target[core_long], pred[core_long], seed=20261212)
    coverage = (
        result["groups"] >= MIN_GROUPS
        and result["core_long_groups"] >= MIN_CORE_LONG)
    core_pass = (
        result["core"]["mae"] <= 0.70
        and result["core_long"]["mae"] <= 1.00
        and result["core"]["r2"] >= 0.65)
    result["coverage_ok"] = coverage
    result["gate4_ok"] = coverage and core_pass
    rows = []
    for name in groups:
        idx = group_rows[name]
        rows.append({
            "group": name,
            "tp_cmd": float(np.mean(truth[idx])),
            "tp_pred": float(np.mean(pred[idx])),
            "error": float(np.mean(pred[idx]) - np.mean(truth[idx])),
        })
    return result, rows


def report(result):
    lines = [
        "# Gate 4：V2b 冻结候选验收",
        "",
        "日期：2026-12-12",
        "",
        f"- 工件：`{result['artifact']}`",
        f"- 组数：{result['groups']}；核心 {result['core_groups']}；"
        f"核心 8–10 s {result['core_long_groups']}；扩展 11 s {result['ext_groups']}",
        "",
        "| 子集 | n | MAE | 95% CI | Bias | R² | ≤0.5 s | ≤10% |",
        "|---|---:|---:|---|---:|---:|---:|---:|",
    ]
    for name, metric, boot in (
        ("核心 3–10", result["core"], result["core_bootstrap"]),
        ("核心 8–10", result["core_long"], result["core_long_bootstrap"]),
    ):
        lines.append(
            f"| {name} | {metric['n']} | {metric['mae']:.3f} | "
            f"[{boot['ci_low']:.3f}, {boot['ci_high']:.3f}] | "
            f"{metric['bias']:+.3f} | {metric['r2']:.3f} | "
            f"{100*metric['within_0p5s']:.1f}% | "
            f"{100*metric['within_10pct']:.1f}% |")
    lines += [
        "",
        "## Gate 4 判定",
        "",
        f"- 覆盖 ≥40 组且 ≥15 核心长周期："
        f"`{'PASS' if result['coverage_ok'] else 'FAIL'}`。",
        f"- 核心 MAE ≤0.70、8–10 s ≤1.00、核心 R² ≥0.65："
        f"`{'PASS' if result['gate4_ok'] else 'FAIL'}`。",
        "",
        "## 口径",
        "",
        "- 只加载 V2b 冻结工件；不训练、不调权重、不调 λ。",
        "- Gate 4 数据 seed 39001–39050，未参与训练或规则选择。",
    ]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", type=Path,
        default=Path("/home/lyh/sim2wass_gate4_20261212"))
    parser.add_argument(
        "--artifact", type=Path,
        default=Path("models/tp_v2b_visual_imu_20261212.npz"))
    parser.add_argument(
        "--manifest", type=Path,
        default=Path("reports/tp_v2b_visual_imu_20261212.json"))
    parser.add_argument(
        "--json-output", type=Path,
        default=Path("reports/tp_gate4_20261212.json"))
    parser.add_argument(
        "--groups-output", type=Path,
        default=Path("reports/tp_gate4_20261212_groups.csv"))
    parser.add_argument(
        "--report-output", type=Path,
        default=Path("reports/tp_gate4_20261212.md"))
    args = parser.parse_args(argv)
    result, rows = evaluate(args.root, args.artifact, args.manifest)
    args.json_output.parent.mkdir(parents=True, exist_ok=True)
    args.json_output.write_text(
        json.dumps({"metrics": result, "groups": rows}, indent=2,
                   ensure_ascii=False), encoding="utf-8")
    _write_csv(args.groups_output, rows)
    args.report_output.write_text(report(result), encoding="utf-8")
    print(
        f"groups={result['groups']} core_long={result['core_long_groups']} "
        f"core_mae={result['core']['mae']:.3f} "
        f"gate4={'PASS' if result['gate4_ok'] else 'FAIL'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
