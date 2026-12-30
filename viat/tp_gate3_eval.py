"""Gate 3 evaluation of the frozen visual+IMU core model (no retraining)."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path
from typing import Sequence

import numpy as np

from .group_learning_curve import _ridge_predict
from .tp_imu90_fusion import build_fusion_run


TAG = "tpgate3_20261208_"
MIN_GROUPS = 40
MIN_CORE_LONG = 15
CORE_MAE = 0.70
CORE_LONG_MAE = 1.00
CORE_R2 = 0.65


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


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


def _metrics(target: np.ndarray, output: np.ndarray) -> dict[str, float | int]:
    error = output - target
    ss_tot = float(np.sum((target - target.mean()) ** 2))
    relative = np.abs(error) / np.maximum(np.abs(target), 1e-8)
    return {
        "n": int(len(target)),
        "mae": float(np.abs(error).mean()),
        "rmse": float(np.sqrt(np.mean(error ** 2))),
        "bias": float(error.mean()),
        "mape": float(relative.mean()),
        "within_0p5s": float(np.mean(np.abs(error) <= 0.5)),
        "within_10pct": float(np.mean(relative <= 0.10)),
        "r2": float(1.0 - np.sum(error ** 2) / ss_tot)
        if ss_tot > 1e-12 else float("nan"),
    }


def _bootstrap_mae(
    target: np.ndarray, output: np.ndarray, n_boot: int = 2000, seed: int = 0,
) -> dict[str, float]:
    if len(target) == 0:
        return {"mae": float("nan"), "ci_low": float("nan"),
                "ci_high": float("nan")}
    error = np.abs(output - target)
    rng = np.random.default_rng(seed)
    samples = np.empty(n_boot)
    for index in range(n_boot):
        rows = rng.integers(0, len(error), len(error))
        samples[index] = error[rows].mean()
    return {
        "mae": float(error.mean()),
        "ci_low": float(np.quantile(samples, 0.025)),
        "ci_high": float(np.quantile(samples, 0.975)),
    }


def collect_batch(root: Path, tag: str) -> list[dict[str, object]]:
    rows = []
    for params_path in sorted(root.glob(f"{tag}*/params.json")):
        run = params_path.parent
        fusion = build_fusion_run(run)
        if fusion is None:
            continue
        rows.append({
            "run": run,
            "group": fusion.group,
            "tp_cmd": fusion.tp_cmd,
            "fusion": fusion,
        })
    return rows


def evaluate(
    root: Path, artifact_path: Path, manifest_path: Path, tag: str,
) -> tuple[dict[str, object], list[dict[str, object]], list[dict[str, object]]]:
    manifest = _read_json(manifest_path)
    actual_hash = _sha256(artifact_path)
    if actual_hash != manifest.get("artifact_sha256"):
        raise ValueError(
            f"artifact hash mismatch: {actual_hash} vs {manifest.get('artifact_sha256')}")
    artifact = np.load(artifact_path, allow_pickle=False)
    model = (
        artifact["mean"], artifact["scale"],
        float(np.asarray(artifact["target_mean"]).reshape(-1)[0]),
        artifact["coef"],
    )
    rows = collect_batch(root, tag)
    if not rows:
        raise ValueError(f"no Gate 3 runs found for {tag}")
    groups: dict[str, list[dict[str, object]]] = {}
    for row in rows:
        groups.setdefault(str(row["group"]), []).append(row)
    group_rows = []
    for group, members in groups.items():
        target = np.asarray([float(item["tp_cmd"]) for item in members])
        X = np.concatenate([
            item["fusion"].visual
            for item in members
        ], axis=0)
        heave = np.stack([item["fusion"].imu_heave for item in members])
        acc = np.stack([item["fusion"].imu_acc for item in members])
        X = np.concatenate([X, heave, acc], axis=1)
        pred = _ridge_predict(X, model)
        group_rows.append({
            "group": group,
            "tp_cmd": float(target.mean()),
            "tp_pred": float(pred.mean()),
            "error": float(pred.mean() - target.mean()),
            "runs": len(members),
        })
    target = np.asarray([row["tp_cmd"] for row in group_rows])
    output = np.asarray([row["tp_pred"] for row in group_rows])
    core = target <= 10.0
    core_long = (target >= 8.0) & (target <= 10.0)
    ext = target > 10.0
    metrics = {
        "groups": len(group_rows),
        "core_groups": int(core.sum()),
        "core_long_groups": int(core_long.sum()),
        "ext_groups": int(ext.sum()),
        "core": _metrics(target[core], output[core]),
        "core_long": _metrics(target[core_long], output[core_long]),
        "all": _metrics(target, output),
    }
    if int(ext.sum()) >= 2:
        metrics["ext"] = _metrics(target[ext], output[ext])
    metrics["core_bootstrap"] = _bootstrap_mae(
        target[core], output[core], seed=20261208)
    metrics["core_long_bootstrap"] = _bootstrap_mae(
        target[core_long], output[core_long], seed=20261208)
    coverage_ok = (
        metrics["groups"] >= MIN_GROUPS
        and metrics["core_long_groups"] >= MIN_CORE_LONG
    )
    gate3_ok = (
        coverage_ok
        and metrics["core"]["mae"] <= CORE_MAE
        and metrics["core_long"]["mae"] <= CORE_LONG_MAE
        and metrics["core"]["r2"] >= CORE_R2
    )
    metrics["coverage_ok"] = coverage_ok
    metrics["gate3_ok"] = gate3_ok
    metrics["artifact_sha256"] = actual_hash
    metrics["tag"] = tag
    return metrics, group_rows, [
        {"group": row["group"], "tp_cmd": row["tp_cmd"],
         "tp_pred": row["tp_pred"], "error": row["error"]}
        for row in group_rows
    ]


def report(metrics: dict[str, object]) -> str:
    core = metrics["core"]
    long = metrics["core_long"]
    lines = [
        "# Gate 3 冻结模型外部验收",
        "",
        "日期：2026-12-08",
        "",
        f"- 批次：`{metrics['tag']}`；组数 {metrics['groups']}，"
        f"核心 {metrics['core_groups']}，核心 8–10 s {metrics['core_long_groups']}，"
        f"扩展 >10 s {metrics['ext_groups']}。",
        f"- 模型工件：`{metrics['artifact_sha256']}`。",
        "",
        "| 子集 | n | MAE | 95% CI | Bias | R² | ≤0.5 s | ≤10% |",
        "|---|---:|---:|---|---:|---:|---:|---:|",
        f"| 核心 3–10 | {core['n']} | {core['mae']:.3f} | "
        f"[{metrics['core_bootstrap']['ci_low']:.3f}, "
        f"{metrics['core_bootstrap']['ci_high']:.3f}] | "
        f"{core['bias']:+.3f} | {core['r2']:.3f} | "
        f"{100*core['within_0p5s']:.1f}% | {100*core['within_10pct']:.1f}% |",
        f"| 核心 8–10 | {long['n']} | {long['mae']:.3f} | "
        f"[{metrics['core_long_bootstrap']['ci_low']:.3f}, "
        f"{metrics['core_long_bootstrap']['ci_high']:.3f}] | "
        f"{long['bias']:+.3f} | {long['r2']:.3f} | "
        f"{100*long['within_0p5s']:.1f}% | "
        f"{100*long['within_10pct']:.1f}% |",
        "",
        "## Gate 3 判定",
        "",
        f"- 覆盖 ≥40 组且 ≥15 个核心长周期组："
        f"`{'PASS' if metrics['coverage_ok'] else 'FAIL'}`。",
        f"- 核心 MAE ≤0.70 s、8–10 s MAE ≤1.00 s、核心 R² ≥0.65："
        f"`{'PASS' if metrics['gate3_ok'] else 'FAIL'}`。",
        "",
        "## 证据",
        "",
        "- `reports/tp_gate3_20261208.json`",
        "- `reports/tp_gate3_20261208_groups.csv`",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", type=Path,
        default=Path("/media/lyh/新加卷/sim2wass_datasets"))
    parser.add_argument("--tag", default=TAG)
    parser.add_argument(
        "--artifact", type=Path,
        default=Path("models/tp_core_visual_imu_20261208.npz"))
    parser.add_argument(
        "--manifest", type=Path,
        default=Path("reports/tp_core_freeze_20261208.json"))
    parser.add_argument(
        "--json-output", type=Path,
        default=Path("reports/tp_gate3_20261208.json"))
    parser.add_argument(
        "--groups-output", type=Path,
        default=Path("reports/tp_gate3_20261208_groups.csv"))
    parser.add_argument(
        "--report-output", type=Path,
        default=Path("reports/tp_gate3_20261208.md"))
    args = parser.parse_args(argv)
    metrics, group_rows, _ = evaluate(
        args.root, args.artifact, args.manifest, args.tag)
    args.json_output.parent.mkdir(parents=True, exist_ok=True)
    args.json_output.write_text(
        json.dumps({"metrics": metrics, "groups": group_rows},
                   indent=2, ensure_ascii=False), encoding="utf-8")
    _write_csv(args.groups_output, group_rows)
    args.report_output.write_text(report(metrics), encoding="utf-8")
    print(
        f"groups={metrics['groups']} core_long={metrics['core_long_groups']} "
        f"core_mae={metrics['core']['mae']:.3f} "
        f"gate3={'PASS' if metrics['gate3_ok'] else 'FAIL'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
