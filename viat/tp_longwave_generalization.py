"""Compare development and blind gains for the frozen long-wave model."""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy.stats import spearmanr

from .tp_error_anatomy import _read_csv, _write_csv


def deduplicate_predictions(
    rows: list[dict[str, str]],
) -> dict[str, dict[str, float]]:
    grouped = defaultdict(lambda: {"truth": [], "pred": [], "error": []})
    for row in rows:
        grouped[str(row["group"])]["truth"].append(float(row["tp_truth"]))
        grouped[str(row["group"])]["pred"].append(float(row["tp_pred"]))
        grouped[str(row["group"])]["error"].append(float(row["error"]))
    output = {}
    for group, values in grouped.items():
        output[group] = {
            "tp_truth": float(np.mean(values["truth"])),
            "tp_pred": float(np.mean(values["pred"])),
            "error": float(np.mean(values["error"])),
        }
    return output


def group_gains(
    visual: dict[str, dict[str, float]],
    candidate: dict[str, dict[str, float]],
) -> dict[str, float]:
    output = {}
    for group in visual:
        output[group] = (
            abs(visual[group]["error"])
            - abs(candidate[group]["error"])
        )
    return output


def _decision(summary: dict[str, object]) -> str:
    dev_gain = float(summary["development_mean_gain_s"])
    blind_gain = float(summary["blind_mean_gain_s"])
    blind_win_rate = float(summary["blind_win_rate"])
    if blind_gain < 0.01 or blind_win_rate < 0.65:
        return "DEV_GAIN_NOT_REPLICATED"
    if blind_gain < dev_gain * 0.5:
        return "DEV_GAIN_PARTIALLY_REPLICATED"
    return "DEV_GAIN_REPLICATED"


def run(
    development_predictions: Path,
    blind_predictions: Path,
    blind_groups: Path,
) -> tuple[list[dict[str, object]], dict[str, object]]:
    dev_rows = _read_csv(development_predictions)
    blind_rows = _read_csv(blind_predictions)
    group_meta = {
        row["group_id"]: row
        for row in _read_csv(blind_groups)
        if row["group_id"]
    }

    dev_by_method = {
        method: deduplicate_predictions([
            row for row in dev_rows if row["method"] == method
        ])
        for method in ("visual", "visual+longwave24")
    }
    blind_by_method = {
        method: deduplicate_predictions([
            row for row in blind_rows if row["model"] == method
        ])
        for method in ("visual", "visual+longwave24")
    }
    dev_gains = group_gains(
        dev_by_method["visual"], dev_by_method["visual+longwave24"])
    blind_gains = group_gains(
        blind_by_method["visual"], blind_by_method["visual+longwave24"])

    binned_rows = []
    for dimension, low, high in (
        ("tp_s", 3.0, 6.0),
        ("tp_s", 6.0, 8.0),
        ("tp_s", 8.0, 10.0),
        ("hs_m", 0.3, 1.0),
        ("hs_m", 1.0, 1.5),
        ("hs_m", 1.5, 3.0),
    ):
        selected = [
            group for group, metadata in group_meta.items()
            if metadata["candidate"].lower() == "true"
            and low <= float(metadata[dimension])
            and (
                float(metadata[dimension]) < high
                or (high in {6.0, 10.0, 3.0}
                     and float(metadata[dimension]) <= high)
            )
        ]
        if not selected:
            continue
        gains = [blind_gains[group] for group in selected if group in blind_gains]
        visual_errors = [
            abs(blind_by_method["visual"][group]["error"])
            for group in selected if group in blind_by_method["visual"]
        ]
        fusion_errors = [
            abs(blind_by_method["visual+longwave24"][group]["error"])
            for group in selected
            if group in blind_by_method["visual+longwave24"]
        ]
        binned_rows.append({
            "dimension": dimension,
            "bin_low": low,
            "bin_high": high,
            "n": len(gains),
            "gain_mean_s": float(np.mean(gains)) if gains else float("nan"),
            "gain_median_s": float(np.median(gains)) if gains else float("nan"),
            "win_rate": float(np.mean(np.asarray(gains) > 0)) if gains else float("nan"),
            "visual_mae_s": float(np.mean(visual_errors)) if visual_errors else float("nan"),
            "fusion_mae_s": float(np.mean(fusion_errors)) if fusion_errors else float("nan"),
        })

    blind_truth = np.asarray([
        blind_by_method["visual"][group]["tp_truth"]
        for group in blind_by_method["visual"]
    ])
    blind_abs_error = np.asarray([
        abs(blind_by_method["visual+longwave24"][group]["error"])
        for group in blind_by_method["visual+longwave24"]
    ])
    summary = {
        "development_groups": len(dev_gains),
        "blind_groups": len(blind_gains),
        "development_mean_gain_s": float(np.mean(list(dev_gains.values()))),
        "development_median_gain_s": float(np.median(list(dev_gains.values()))),
        "development_win_rate": float(np.mean(np.asarray(list(dev_gains.values())) > 0)),
        "blind_mean_gain_s": float(np.mean(list(blind_gains.values()))),
        "blind_median_gain_s": float(np.median(list(blind_gains.values()))),
        "blind_win_rate": float(np.mean(np.asarray(list(blind_gains.values())) > 0)),
        "blind_spearman_abs_error_tp": float(
            spearmanr(blind_truth, blind_abs_error).statistic),
    }
    summary["verdict"] = _decision(summary)
    return binned_rows, summary


def _report(
    binned_rows: list[dict[str, object]],
    summary: dict[str, object],
) -> str:
    lines = [
        "# T026: 长波模型开发集与盲测增益比较",
        "",
        "日期：2026-11-30",
        "",
        "## 结论",
        "",
        f"- Verdict：`{summary['verdict']}`。",
        f"- 开发集去重后：{summary['development_groups']} 组，"
        f"平均增益 `{float(summary['development_mean_gain_s']):+.4f} s`，"
        f"胜率 `{float(summary['development_win_rate']):.1%}`。",
        f"- 盲测：{summary['blind_groups']} 组，平均增益 "
        f"`{float(summary['blind_mean_gain_s']):+.4f} s`，"
        f"胜率 `{float(summary['blind_win_rate']):.1%}`。",
        "",
        "## 分档",
        "",
        "| dimension | bin | n | gain mean | gain median | win rate | visual MAE | fusion MAE |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for row in binned_rows:
        lines.append(
            f"| {row['dimension']} | [{row['bin_low']:.1f},{row['bin_high']:.1f}) | "
            f"{row['n']} | {float(row['gain_mean_s']):+.4f} | "
            f"{float(row['gain_median_s']):+.4f} | "
            f"{float(row['win_rate']):.1%} | "
            f"{float(row['visual_mae_s']):.4f} | "
            f"{float(row['fusion_mae_s']):.4f} |")
    lines += [
        "",
        "## 证据边界",
        "",
        "- 只读取 T024 与 T025 的原始逐组预测。",
        "- 开发集 split 有组重叠，已按组去重。",
        "- 不使用本结果重新选择特征、λ 或模型。",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--development-predictions",
        type=Path,
        default=Path(
            "reports/tp_temporal_longwave_aggregate_20261130_predictions.csv"),
    )
    parser.add_argument(
        "--blind-predictions",
        type=Path,
        default=Path("reports/tp_longwave_blind_20261130_predictions.csv"),
    )
    parser.add_argument(
        "--blind-groups",
        type=Path,
        default=Path("reports/tplongwave_blind_audit_20261130_groups.csv"),
    )
    parser.add_argument(
        "--binned-output",
        type=Path,
        default=Path("reports/tp_longwave_generalization_20261130_bins.csv"),
    )
    parser.add_argument(
        "--summary-output",
        type=Path,
        default=Path("reports/tp_longwave_generalization_20261130.json"),
    )
    parser.add_argument(
        "--report-output",
        type=Path,
        default=Path("reports/tp_longwave_generalization_20261130.md"),
    )
    args = parser.parse_args(argv)
    binned_rows, summary = run(
        args.development_predictions,
        args.blind_predictions,
        args.blind_groups,
    )
    _write_csv(args.binned_output, binned_rows)
    args.summary_output.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    args.report_output.write_text(
        _report(binned_rows, summary), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"report -> {args.report_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
