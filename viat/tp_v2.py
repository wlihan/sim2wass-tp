"""V2: separate visual/IMU predictors with a pre-registered disagreement gate.

Development protocol:
  * four frozen group splits train visual (546-d) and IMU (68-d) ridges;
  * out-of-sample dev predictions select the gate rule;
  * a combined 614-d ridge is kept as the v1 baseline;
  * Gate 3 is only a post-freeze diagnostic, never used for rule selection.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import numpy as np

from .group_learning_curve import _ridge_fit, _ridge_predict
from .tp_imu90_fusion import (
    EXTERNAL_PREFIXES,
    FusionRun,
    _external_groups,
    _metric,
    build_fusion_run,
    collect,
)


LAMBDA = 30.0
TAUS = (0.5, 1.0, 1.5, 2.0, 2.5, 3.0)


@dataclass(frozen=True)
class Rule:
    name: str
    kind: str
    weight: float = 0.8
    tau: float = 2.0
    band: float = 8.0


RULES = (
    Rule("visual_only", "visual"),
    Rule("imu_only", "imu"),
    *[Rule(f"weighted_{w:.1f}", "weighted", weight=w)
      for w in (0.5, 0.6, 0.7, 0.8, 0.9)],
    *[Rule(f"gate_imu_{tau:.1f}", "gate_imu", tau=tau) for tau in TAUS],
    *[Rule(f"gate_band_{tau:.1f}", "gate_band", tau=tau) for tau in TAUS],
)


def _features(run: FusionRun, which: str):
    if which == "visual":
        return np.asarray(run.visual, dtype=np.float32)
    if which == "imu":
        return np.concatenate(
            [run.imu_heave[None], run.imu_acc[None]], axis=1)
    if which == "combined":
        return np.concatenate(
            [run.visual, run.imu_heave[None], run.imu_acc[None]], axis=1)
    raise ValueError(which)


def _fit_predict(
    runs: Sequence[FusionRun],
    train_groups: set[str],
    test_groups: set[str],
):
    train_runs = [run for run in runs if run.group in train_groups]
    test_runs = [run for run in runs if run.group in test_groups]
    outputs = {}
    for which in ("visual", "imu", "combined"):
        xtr = np.concatenate([_features(run, which) for run in train_runs])
        ytr = np.asarray([run.tp_cmd for run in train_runs])
        model = _ridge_fit(xtr, ytr, LAMBDA)
        xte = np.concatenate([_features(run, which) for run in test_runs])
        outputs[which] = _ridge_predict(xte, model)
    return test_runs, outputs


def _dev_oos(runs, splits):
    rows = []
    for split, (selected, holdout) in splits.items():
        test_runs, outputs = _fit_predict(
            runs, set(selected), set(holdout))
        grouped = {}
        for index, run in enumerate(test_runs):
            grouped.setdefault(run.group, []).append(index)
        for group, indices in grouped.items():
            truth = float(np.mean([test_runs[i].tp_cmd for i in indices]))
            rows.append({
                "split": split,
                "group": group,
                "tp_cmd": truth,
                "visual": float(np.mean([outputs["visual"][i] for i in indices])),
                "imu": float(np.mean([outputs["imu"][i] for i in indices])),
                "combined": float(np.mean([outputs["combined"][i] for i in indices])),
            })
    return rows


def apply_rule(rule: Rule, visual, imu):
    visual = np.asarray(visual, dtype=float)
    imu = np.asarray(imu, dtype=float)
    diff = np.abs(visual - imu)
    if rule.kind == "visual":
        return visual
    if rule.kind == "imu":
        return imu
    if rule.kind == "weighted":
        return rule.weight * visual + (1.0 - rule.weight) * imu
    blend = 0.8 * visual + 0.2 * imu
    if rule.kind == "gate_imu":
        return np.where(diff > rule.tau, imu, blend)
    if rule.kind == "gate_band":
        long_visual = (visual >= rule.band) & (imu < visual - rule.tau)
        return np.where(
            long_visual, visual,
            np.where(diff > rule.tau, imu, blend))
    raise ValueError(rule)


def _group_mae(rows, rule: Rule) -> float:
    target = np.asarray([row["tp_cmd"] for row in rows])
    visual = np.asarray([row["visual"] for row in rows])
    imu = np.asarray([row["imu"] for row in rows])
    pred = apply_rule(rule, visual, imu)
    return float(np.mean(np.abs(pred - target)))


def select_rule(rows):
    scores = [(rule, _group_mae(rows, rule)) for rule in RULES]
    scores.sort(key=lambda item: (item[1], item[0].kind, item[0].name))
    return scores[0][0], scores


def _metrics_for_groups(groups, group_rows, truth, pred):
    rows = []
    for mode in ("all", "core", "core_long", "long"):
        rows.append({"subset": mode, **_metric(groups, group_rows, truth, pred, mode)})
    return rows


def evaluate_external(runs, rule: Rule):
    dev_groups = {run.group for run in runs if not any(
        run.name.startswith(prefix) for prefix in EXTERNAL_PREFIXES.values())}
    external = _external_groups(runs)
    all_dev = sorted(dev_groups)
    test = [run for run in runs if run.group in dev_groups]
    # all-dev models
    xtr = {which: np.concatenate([_features(run, which) for run in test])
           for which in ("visual", "imu", "combined")}
    ytr = np.asarray([run.tp_cmd for run in test])
    models = {which: _ridge_fit(xtr[which], ytr, LAMBDA) for which in xtr}

    output = {}
    for stage, groups in external.items():
        stage_runs = [run for run in runs if run.group in groups]
        if not stage_runs:
            continue
        pv = _ridge_predict(
            np.concatenate([_features(run, "visual") for run in stage_runs]),
            models["visual"])
        pi = _ridge_predict(
            np.concatenate([_features(run, "imu") for run in stage_runs]),
            models["imu"])
        pc = _ridge_predict(
            np.concatenate([_features(run, "combined") for run in stage_runs]),
            models["combined"])
        truth = np.asarray([run.tp_cmd for run in stage_runs])
        group = np.asarray([run.group for run in stage_runs])
        group_rows = {
            str(name): np.flatnonzero(group == name)
            for name in np.unique(group)
        }
        metrics = {}
        for label, pred in (
            ("v1_combined", pc),
            ("visual_only", pv),
            ("imu_only", pi),
            ("v2_gate", apply_rule(rule, pv, pi)),
        ):
            metrics[label] = _metrics_for_groups(
                list(group_rows), group_rows, truth, pred)
        output[stage] = metrics
    return output


def evaluate_gate3(root: Path, rule: Rule):
    runs = []
    for params in sorted(root.glob("tpgate3_20261208_*/params.json")):
        run = build_fusion_run(params.parent)
        if run is not None:
            runs.append(run)
    if not runs:
        return {}
    # Train v2 predictors on the same dev groups via collect() would re-scan;
    # caller passes the dev runs separately in run_v2(), so this helper is
    # filled there.
    return runs


def run_v2(root: Path, reports: Path):
    runs, splits = collect(root, reports)
    dev_rows = _dev_oos(runs, splits)
    rule, scores = select_rule(dev_rows)
    external = evaluate_external(runs, rule)

    # Gate 3 diagnostic after rule is frozen.
    dev_groups = {run.group for run in runs if not any(
        run.name.startswith(prefix) for prefix in EXTERNAL_PREFIXES.values())}
    dev_runs = [run for run in runs if run.group in dev_groups]
    models = {}
    for which in ("visual", "imu", "combined"):
        X = np.concatenate([_features(run, which) for run in dev_runs])
        y = np.asarray([run.tp_cmd for run in dev_runs])
        models[which] = _ridge_fit(X, y, LAMBDA)
    gate3_runs = evaluate_gate3(root, rule)
    gate3 = {}
    if gate3_runs:
        pv = _ridge_predict(
            np.concatenate([_features(run, "visual") for run in gate3_runs]),
            models["visual"])
        pi = _ridge_predict(
            np.concatenate([_features(run, "imu") for run in gate3_runs]),
            models["imu"])
        pc = _ridge_predict(
            np.concatenate([_features(run, "combined") for run in gate3_runs]),
            models["combined"])
        pred = apply_rule(rule, pv, pi)
        truth = np.asarray([run.tp_cmd for run in gate3_runs])
        group = np.asarray([run.group for run in gate3_runs])
        group_rows = {
            str(name): np.flatnonzero(group == name)
            for name in np.unique(group)
        }
        gate3 = {
            "v1_combined": _metrics_for_groups(list(group_rows), group_rows, truth, pc),
            "v2_gate": _metrics_for_groups(list(group_rows), group_rows, truth, pred),
            "g06": None,
        }
        for index, run in enumerate(gate3_runs):
            if run.group.endswith("g06"):
                gate3["g06"] = {
                    "visual": float(pv[index]),
                    "imu": float(pi[index]),
                    "combined": float(pc[index]),
                    "v2": float(pred[index]),
                    "truth": float(truth[index]),
                }
    return {
        "rule": rule.__dict__,
        "dev_rule_scores": [
            {"rule": item.name, "mae": score}
            for item, score in scores[:10]
        ],
        "external": external,
        "gate3_diagnostic": gate3,
    }


def _write_csv(path: Path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    import csv
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def _report(result):
    lines = [
        "# V2：视觉/IMU 分离预测 + 分歧门控",
        "",
        "## 预注册规则",
        "",
        f"- 选中规则：`{result['rule']['name']}`",
        f"- 规则参数：`{result['rule']}`",
        "- 规则只在四套开发划分的 out-of-sample 预测上选择；Gate 3 只做冻结后诊断。",
        "",
        "## 开发集规则前 10 名",
        "",
        "| 规则 | 开发 OOS MAE |",
        "|---|---:|",
    ]
    for row in result["dev_rule_scores"]:
        lines.append(f"| {row['rule']} | {row['mae']:.3f} s |")
    lines += ["", "## 外部批", ""]
    for stage, metrics in result["external"].items():
        lines.append(f"### {stage}")
        lines.append("")
        lines.append("| 方法 | 子集 | MAE | Bias | R² |")
        lines.append("|---|---|---:|---:|---:|")
        for method, rows in metrics.items():
            for row in rows:
                if row["subset"] in ("all", "core", "core_long"):
                    lines.append(
                        f"| {method} | {row['subset']} | {row['mae']:.3f} | "
                        f"{row['bias']:+.3f} | {row['r2']:.3f} |")
        lines.append("")
    if result["gate3_diagnostic"]:
        lines += ["## Gate 3 冻结后诊断", ""]
        for method in ("v1_combined", "v2_gate"):
            lines.append(f"### {method}")
            for row in result["gate3_diagnostic"][method]:
                if row["subset"] in ("all", "core", "core_long"):
                    lines.append(
                        f"- {row['subset']}: MAE {row['mae']:.3f}, "
                        f"Bias {row['bias']:+.3f}, R² {row['r2']:.3f}")
        if result["gate3_diagnostic"].get("g06"):
            lines.append(f"- g06: `{result['gate3_diagnostic']['g06']}`")
    lines += [
        "",
        "## 结论",
        "",
        "- 本报告只选择规则并做外部/Gate 3 诊断，不在 Gate 3 上调参。",
        "- 若 v2 没有同时改善短周期和长周期，不应把它当作最终候选。",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", type=Path,
        default=Path("/media/lyh/新加卷/sim2wass_datasets"))
    parser.add_argument("--reports", type=Path, default=Path("reports"))
    parser.add_argument(
        "--json-output", type=Path,
        default=Path("reports/tp_v2_20261211.json"))
    parser.add_argument(
        "--report-output", type=Path,
        default=Path("reports/tp_v2_20261211.md"))
    args = parser.parse_args(argv)
    result = run_v2(args.root, args.reports)
    args.json_output.parent.mkdir(parents=True, exist_ok=True)
    args.json_output.write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    args.report_output.write_text(_report(result), encoding="utf-8")
    print(f"rule={result['rule']['name']}")
    print(json.dumps(result["external"], indent=2)[:2000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
