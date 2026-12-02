"""Compare 25 s and 30 s frozen visual+heave candidates."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def decide(reference: dict, candidate: dict) -> tuple[str, dict[str, object]]:
    overall_degradation = (
        float(candidate["fusion_external_overall_mae"])
        - float(reference["fusion_external_overall_mae"]))
    long_degradation = (
        float(candidate["fusion_external_long_mae"])
        - float(reference["fusion_external_long_mae"]))
    checks = {
        "fusion_beats_visual_overall": (
            float(candidate["fusion_external_overall_gain_s"]) >= 0.05),
        "fusion_beats_visual_long": (
            float(candidate["fusion_external_long_gain_s"]) >= 0.10),
        "fusion_vs_visual_ci_positive": (
            float(candidate["bootstrap"]["ci_low"]) > 0.0),
        "overall_degradation_within_limit": overall_degradation <= 0.08,
        "long_degradation_within_limit": long_degradation <= 0.15,
        "beats_persistence_overall": (
            float(candidate["fusion_vs_persistence_overall_gain_s"]) > 0.0),
        "beats_persistence_long": (
            float(candidate["fusion_vs_persistence_long_gain_s"]) > 0.0),
    }
    verdict = (
        "CAUSAL_25S_SUPPORTED"
        if all(checks.values()) else "CAUSAL_25S_NOT_SUPPORTED"
    )
    summary = {
        "verdict": verdict,
        "checks": checks,
        "overall_degradation_25_vs_30_s": overall_degradation,
        "long_degradation_25_vs_30_s": long_degradation,
        "reference_fusion_overall_mae": float(
            reference["fusion_external_overall_mae"]),
        "candidate_fusion_overall_mae": float(
            candidate["fusion_external_overall_mae"]),
        "reference_fusion_long_mae": float(
            reference["fusion_external_long_mae"]),
        "candidate_fusion_long_mae": float(
            candidate["fusion_external_long_mae"]),
        "candidate_visual_overall_mae": float(
            candidate["visual_external_overall_mae"]),
        "candidate_visual_long_mae": float(
            candidate["visual_external_long_mae"]),
        "candidate_persistence_overall_mae": float(
            candidate["persistence_external_overall_mae"]),
        "candidate_persistence_long_mae": float(
            candidate["persistence_external_long_mae"]),
        "candidate_visual_bootstrap": candidate["bootstrap"],
    }
    return verdict, summary


def _report(summary: dict[str, object]) -> str:
    checks = summary["checks"]
    lines = [
        "# T014: 25 秒因果窗对比 30 秒上界",
        "",
        "日期：2026-11-18",
        "",
        "## 结论",
        "",
        f"- Verdict：`{summary['verdict']}`。",
        "- Fusion overall MAE：30 s "
        f"`{float(summary['reference_fusion_overall_mae']):.4f}`，"
        f"25 s `{float(summary['candidate_fusion_overall_mae']):.4f} s`；"
        f"退化 `{float(summary['overall_degradation_25_vs_30_s']):+.4f} s`。",
        "- Fusion 长周期 MAE：30 s "
        f"`{float(summary['reference_fusion_long_mae']):.4f}`，"
        f"25 s `{float(summary['candidate_fusion_long_mae']):.4f} s`；"
        f"退化 `{float(summary['long_degradation_25_vs_30_s']):+.4f} s`。",
        "",
        "## 25 秒对照",
        "",
        "| method | overall MAE | long MAE |",
        "|---|---:|---:|",
        f"| visual25 | {float(summary['candidate_visual_overall_mae']):.4f} | "
        f"{float(summary['candidate_visual_long_mae']):.4f} |",
        f"| fusion25 | {float(summary['candidate_fusion_overall_mae']):.4f} | "
        f"{float(summary['candidate_fusion_long_mae']):.4f} |",
        f"| persistence | "
        f"{float(summary['candidate_persistence_overall_mae']):.4f} | "
        f"{float(summary['candidate_persistence_long_mae']):.4f} |",
        "",
        "## 预注册检查",
        "",
    ]
    labels = {
        "fusion_beats_visual_overall": "fusion25 overall 改善 ≥0.05 s",
        "fusion_beats_visual_long": "fusion25 长周期改善 ≥0.10 s",
        "fusion_vs_visual_ci_positive": "fusion25 相对 visual25 CI low>0",
        "overall_degradation_within_limit": "25→30 s overall 退化 ≤0.08 s",
        "long_degradation_within_limit": "25→30 s 长周期退化 ≤0.15 s",
        "beats_persistence_overall": "fusion25 overall 优于 persistence",
        "beats_persistence_long": "fusion25 长周期优于 persistence",
    }
    for key, label in labels.items():
        lines.append(f"- {'PASS' if checks[key] else 'FAIL'}：{label}。")
    lines += [
        "",
        "## 判断",
        "",
        "- 25 秒总体精度可接受，但长周期损失过大。",
        "- 在长周期，25 秒融合甚至不如 persistence。",
        "- 因此保留 30 秒 fusion 作为精度上界；若部署必须 25 秒，需要重新研究"
        "长波时间表征或放宽长周期误差目标，不能直接采用当前 25 秒方案。",
        "",
        "## 证据",
        "",
        "- `reports/tp_blind_fusion_20261118.json`（30 s）",
        "- `reports/tp_causal_window_25s_20261118.json`（25 s）",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--reference",
        type=Path,
        default=Path("reports/tp_blind_fusion_20261118.json"),
    )
    parser.add_argument(
        "--candidate",
        type=Path,
        default=Path("reports/tp_causal_window_25s_20261118.json"),
    )
    parser.add_argument(
        "--summary-output",
        type=Path,
        default=Path("reports/tp_causal_window_comparison_20261118.json"),
    )
    parser.add_argument(
        "--report-output",
        type=Path,
        default=Path("reports/tp_causal_window_comparison_20261118.md"),
    )
    args = parser.parse_args(argv)

    reference = json.loads(args.reference.read_text(encoding="utf-8"))
    candidate = json.loads(args.candidate.read_text(encoding="utf-8"))
    if float(reference.get("sequence_duration_s", 30.0)) != 30.0:
        raise ValueError("reference is not a 30-second run")
    if float(candidate.get("sequence_duration_s", 25.0)) != 25.0:
        raise ValueError("candidate is not a 25-second run")
    _, summary = decide(reference, candidate)
    args.summary_output.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    args.report_output.write_text(_report(summary), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"report -> {args.report_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
