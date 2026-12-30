"""V2b: add targeted Tp=10/11 groups to the V2 training pool.

The targeted groups use new seeds (38001-38012), separate from Gate 3.
Gate 3 remains diagnostic-only; it is not used to choose the gate rule.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from .group_learning_curve import _ridge_fit, _ridge_predict
from .tp_imu90_fusion import (
    EXTERNAL_PREFIXES,
    FusionRun,
    _metric,
    build_fusion_run,
    collect,
)
from .tp_v2 import (
    LAMBDA,
    Rule,
    _features,
    _metrics_for_groups,
    apply_rule,
    select_rule,
)


def _predict_groups(train_runs, test_runs, which):
    X = np.concatenate([_features(run, which) for run in train_runs])
    y = np.asarray([run.tp_cmd for run in train_runs])
    model = _ridge_fit(X, y, LAMBDA)
    return _ridge_predict(
        np.concatenate([_features(run, which) for run in test_runs]), model)


def _group_rows(runs):
    group = np.asarray([run.group for run in runs])
    return {
        str(name): np.flatnonzero(group == name)
        for name in np.unique(group)
    }


def _dev_oos(dev_runs, targeted, splits):
    rows = []
    for split, (selected, holdout) in splits.items():
        train_runs = [run for run in dev_runs if run.group in set(selected)]
        train_runs += targeted
        test_runs = [run for run in dev_runs if run.group in set(holdout)]
        pv = _predict_groups(train_runs, test_runs, "visual")
        pi = _predict_groups(train_runs, test_runs, "imu")
        groups = {}
        for index, run in enumerate(test_runs):
            groups.setdefault(run.group, []).append(index)
        for group, indices in groups.items():
            truth = float(np.mean([test_runs[i].tp_cmd for i in indices]))
            rows.append({
                "split": split,
                "group": group,
                "tp_cmd": truth,
                "visual": float(np.mean([pv[i] for i in indices])),
                "imu": float(np.mean([pi[i] for i in indices])),
            })
    return rows


def _external_metrics(dev_runs, targeted, external_runs, rule: Rule):
    output = {}
    for stage, prefixes in EXTERNAL_PREFIXES.items():
        test_runs = [run for run in external_runs
                     if run.name.startswith(prefixes)]
        if not test_runs:
            continue
        pv = _predict_groups(dev_runs + targeted, test_runs, "visual")
        pi = _predict_groups(dev_runs + targeted, test_runs, "imu")
        pc = _predict_groups(dev_runs + targeted, test_runs, "combined")
        truth = np.asarray([run.tp_cmd for run in test_runs])
        group_rows = _group_rows(test_runs)
        groups = list(group_rows)
        output[stage] = {}
        for label, pred in (
            ("v1_dev_combined", _predict_groups(dev_runs, test_runs, "combined")),
            ("v2b_combined", pc),
            ("v2b_gate", apply_rule(rule, pv, pi)),
        ):
            output[stage][label] = _metrics_for_groups(
                groups, group_rows, truth, pred)
    return output


def _gate3_diagnostic(dev_runs, targeted, gate3_runs, rule: Rule):
    if not gate3_runs:
        return {}
    truth = np.asarray([run.tp_cmd for run in gate3_runs])
    group_rows = _group_rows(gate3_runs)
    groups = list(group_rows)
    pv = _predict_groups(dev_runs + targeted, gate3_runs, "visual")
    pi = _predict_groups(dev_runs + targeted, gate3_runs, "imu")
    pc = _predict_groups(dev_runs + targeted, gate3_runs, "combined")
    v1 = _predict_groups(dev_runs, gate3_runs, "combined")
    gate = apply_rule(rule, pv, pi)
    output = {
        "v1_dev_combined": _metrics_for_groups(
            groups, group_rows, truth, v1),
        "v2b_combined": _metrics_for_groups(
            groups, group_rows, truth, pc),
        "v2b_gate": _metrics_for_groups(
            groups, group_rows, truth, gate),
    }
    for index, run in enumerate(gate3_runs):
        if run.group.endswith("g06"):
            output["g06"] = {
                "visual": float(pv[index]),
                "imu": float(pi[index]),
                "combined": float(pc[index]),
                "v2b": float(gate[index]),
                "truth": float(truth[index]),
            }
    return output


def run(main_root: Path, target_root: Path, reports: Path):
    runs, splits = collect(main_root, reports)
    dev_groups = {run.group for run in runs if not any(
        run.name.startswith(prefix) for prefix in EXTERNAL_PREFIXES.values())}
    dev_runs = [run for run in runs if run.group in dev_groups]
    external_runs = [run for run in runs if run.group not in dev_groups]
    targeted = []
    for params in sorted(target_root.glob("tptarget_20261212_*/params.json")):
        run_data = build_fusion_run(params.parent)
        if run_data is not None:
            targeted.append(run_data)
    if not targeted:
        raise ValueError(f"没有找到 targeted runs：{target_root}")
    dev_rows = _dev_oos(dev_runs, targeted, splits)
    rule, scores = select_rule(dev_rows)
    gate3_runs = []
    for params in sorted(main_root.glob("tpgate3_20261208_*/params.json")):
        run_data = build_fusion_run(params.parent)
        if run_data is not None:
            gate3_runs.append(run_data)
    result = {
        "target_groups": len({run.group for run in targeted}),
        "target_tp": sorted({run.tp_cmd for run in targeted}),
        "rule": rule.__dict__,
        "dev_rule_scores": [
            {"rule": item.name, "mae": value}
            for item, value in scores[:10]
        ],
        "external": _external_metrics(
            dev_runs, targeted, external_runs, rule),
        "gate3_diagnostic": _gate3_diagnostic(
            dev_runs, targeted, gate3_runs, rule),
    }
    return result


def _report(result):
    lines = [
        "# V2b：加入 Tp=10/11 定向训练组",
        "",
        f"- 定向组数：{result['target_groups']}；Tp：{result['target_tp']}",
        f"- 选中的门控规则：`{result['rule']['name']}`",
        "- 规则只用开发集 out-of-sample 选择；Gate 3 仅诊断。",
        "",
        "## 开发集规则前 10 名",
        "",
        "| 规则 | MAE |",
        "|---|---:|",
    ]
    for row in result["dev_rule_scores"]:
        lines.append(f"| {row['rule']} | {row['mae']:.3f} s |")
    lines += ["", "## 外部批", ""]
    for stage, methods in result["external"].items():
        lines.append(f"### {stage}")
        lines.append("")
        lines.append("| 方法 | 子集 | MAE | Bias | R² |")
        lines.append("|---|---|---:|---:|---:|")
        for method, rows in methods.items():
            for row in rows:
                if row["subset"] in ("all", "core", "core_long"):
                    lines.append(
                        f"| {method} | {row['subset']} | {row['mae']:.3f} | "
                        f"{row['bias']:+.3f} | {row['r2']:.3f} |")
        lines.append("")
    if result["gate3_diagnostic"]:
        lines += ["## Gate 3 诊断", ""]
        for method in ("v1_dev_combined", "v2b_combined", "v2b_gate"):
            lines.append(f"### {method}")
            for row in result["gate3_diagnostic"].get(method, []):
                if row["subset"] in ("all", "core", "core_long"):
                    lines.append(
                        f"- {row['subset']}: MAE {row['mae']:.3f}, "
                        f"Bias {row['bias']:+.3f}, R² {row['r2']:.3f}")
        if result["gate3_diagnostic"].get("g06"):
            lines.append(f"- g06: `{result['gate3_diagnostic']['g06']}`")
    lines += ["", "## 结论", ""]
    lines.append("- 不根据 Gate 3 改规则；只有外部批和 Gate 3 同时改善才考虑冻结 v2b。")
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
    parser.add_argument(
        "--json-output", type=Path,
        default=Path("reports/tp_v2b_20261212.json"))
    parser.add_argument(
        "--report-output", type=Path,
        default=Path("reports/tp_v2b_20261212.md"))
    args = parser.parse_args(argv)
    result = run(args.root, args.target_root, args.reports)
    args.json_output.parent.mkdir(parents=True, exist_ok=True)
    args.json_output.write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    args.report_output.write_text(_report(result), encoding="utf-8")
    print(json.dumps(result["rule"], indent=2))
    print(json.dumps(result["external"], indent=2)[:2000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
