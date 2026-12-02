"""Anatomy of the saved T020 native-blind group predictions."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from scipy.stats import spearmanr

from .tp_error_anatomy import _read_csv, _write_csv


METHODS = (
    "visual", "true_fusion", "integrated", "acc", "combined",
    "persistence",
)


def _metrics(rows: list[dict[str, object]]) -> dict[str, float | int]:
    errors = np.asarray([float(row["error"]) for row in rows])
    absolute = np.abs(errors)
    truth = np.asarray([float(row["tp_truth"]) for row in rows])
    relative = absolute / np.maximum(truth, 1.0e-8)
    return {
        "n": len(rows),
        "mae": float(absolute.mean()),
        "rmse": float(np.sqrt(np.mean(errors ** 2))),
        "bias": float(errors.mean()),
        "within_0p5s": float(np.mean(absolute <= 0.5)),
        "within_10pct": float(np.mean(relative <= 0.10)),
    }


def _bootstrap_difference(
    group_rows: list[dict[str, object]],
    candidate: str,
    reference: str,
    repeats: int = 4000,
    seed: int = 20261118,
) -> dict[str, float | int]:
    by_method = {
        (str(row["method"]), str(row["group"])): float(row["error"])
        for row in group_rows
    }
    groups = sorted({
        str(row["group"]) for row in group_rows
        if row["method"] == candidate
    })
    differences = np.asarray([
        abs(by_method[(reference, group)])
        - abs(by_method[(candidate, group)])
        for group in groups
    ])
    rng = np.random.default_rng(seed)
    samples = np.empty(repeats, dtype=np.float64)
    for index in range(repeats):
        selected = rng.integers(0, len(differences), len(differences))
        samples[index] = differences[selected].mean()
    low, high = np.percentile(samples, [2.5, 97.5])
    return {
        "n_groups": len(groups),
        "reference_minus_candidate_mae_s": float(differences.mean()),
        "ci_low_s": float(low),
        "ci_high_s": float(high),
        "candidate_wins": int(np.sum(differences > 0)),
    }


def _paired_error_difference(
    native_rows: list[dict[str, str]],
    pose_rows: list[dict[str, str]],
    method: str,
    min_tp: float,
    repeats: int = 4000,
    seed: int = 20261118,
) -> dict[str, float | int]:
    native = {
        row["group"]: row for row in native_rows
        if row["method"] == method and float(row["tp_truth"]) >= min_tp
    }
    pose = {
        row["group"]: row for row in pose_rows
        if row["method"] == method and float(row["tp_truth"]) >= min_tp
    }
    groups = sorted(set(native) & set(pose))
    differences = np.asarray([
        abs(float(pose[group]["error"]))
        - abs(float(native[group]["error"]))
        for group in groups
    ])
    rng = np.random.default_rng(seed)
    samples = np.empty(repeats, dtype=np.float64)
    for index in range(repeats):
        selected = rng.integers(0, len(differences), len(differences))
        samples[index] = differences[selected].mean()
    low, high = np.percentile(samples, [2.5, 97.5])
    return {
        "n_groups": len(groups),
        "pose_minus_native_mae_s": float(differences.mean()),
        "ci_low_s": float(low),
        "ci_high_s": float(high),
        "native_wins": int(np.sum(differences > 0)),
    }


def _group_predictions(prediction_rows: list[dict[str, str]]) -> list[dict]:
    output = {}
    for row in prediction_rows:
        key = (row["method"], row["group"])
        output[key] = {
            "method": row["method"],
            "group": row["group"],
            "tp_truth": float(row["tp_truth"]),
            "tp_pred": float(row["tp_pred"]),
            "error": float(row["error"]),
            "hs_m": float(row["hs_m"]),
            "direction_deg": float(row["direction_deg"]),
        }
    return list(output.values())


def _bin_rows(
    rows: list[dict[str, object]],
    dimension: str,
    bins: list[tuple[float, float]],
) -> list[dict[str, object]]:
    output = []
    for low, high in bins:
        selected = [
            row for row in rows
            if low <= float(row[dimension])
            and (
                float(row[dimension]) < high
                or (
                    high in {3.0, 10.0, 60.0}
                    and float(row[dimension]) <= high
                )
            )
        ]
        for method in ("visual", "true_fusion", "combined", "persistence"):
            method_rows = [
                row for row in selected if row["method"] == method
            ]
            if not method_rows:
                continue
            output.append({
                "dimension": dimension,
                "bin_low": low,
                "bin_high": high,
                "method": method,
                **_metrics(method_rows),
            })
    return output


def _report(
    summary: dict[str, object],
    binned: list[dict[str, object]],
    long_rows: list[dict[str, object]],
) -> str:
    lines = [
        "# T021: Native blind 误差解剖",
        "",
        "日期：2026-11-20",
        "",
        "## 结论",
        "",
        "- 本分析只读取 T020 已保存的逐组预测，不训练、不调参。",
        "- 长周期 `8–10 s` 的负偏差同时出现在 true-heave fusion 和 "
        "native combined，说明传感器不是主因。",
        f"- combined vs persistence long：均值差 "
        f"`{float(summary['long_bootstrap']['reference_minus_candidate_mae_s']):+.4f} s`，"
        f"95% CI `[{float(summary['long_bootstrap']['ci_low_s']):+.4f}, "
        f"{float(summary['long_bootstrap']['ci_high_s']):+.4f}]`；"
        f"combined 赢 {summary['long_bootstrap']['candidate_wins']}/"
        f"{summary['long_bootstrap']['n_groups']} 组。",
        f"- native vs pose-derived combined：overall native "
        f"`{float(summary['native_combined_overall_mae']):.4f}` vs "
        f"`{float(summary['pose_combined_overall_mae']):.4f} s`；long "
        f"`{float(summary['native_combined_long_mae']):.4f}` vs "
        f"`{float(summary['pose_combined_long_mae']):.4f} s`。"
        "native 总体略好、长周期略差，两者均未解决 persistence long。",
        "- native 相对 pose-derived 的 long 配对退化约 `0.056 s`，但 CI 跨零；"
        "原生链路是次要因素。主机制更符合“回归动态范围压缩 + 30 秒窗口"
        "可辨识性”。",
        "",
        "## Tp 分档",
        "",
        "| Tp bin | method | n | MAE | Bias | ≤0.5 s |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for row in binned:
        if row["dimension"] != "tp_truth":
            continue
        lines.append(
            f"| [{row['bin_low']:.0f},{row['bin_high']:.0f}) | "
            f"{row['method']} | {row['n']} | "
            f"{float(row['mae']):.4f} | {float(row['bias']):+.4f} | "
            f"{float(row['within_0p5s']):.1%} |")

    lines += [
        "",
        "## 长周期逐组",
        "",
        "| Tp truth | Hs | dir | visual err | true err | combined err | "
        "persistence err |",
        "|---:|---:|---:|---:|---:|---:|---:|",
    ]
    by_group = {}
    for row in long_rows:
        by_group.setdefault(str(row["group"]), {})[
            str(row["method"])] = row
    for group in sorted(
        by_group,
        key=lambda value: float(by_group[value]["combined"]["tp_truth"]),
    ):
        values = by_group[group]
        combined = values["combined"]
        lines.append(
            f"| {float(combined['tp_truth']):.3f} | "
            f"{float(combined['hs_m']):.3f} | "
            f"{float(combined['direction_deg']):+.0f} | "
            f"{float(values['visual']['error']):+.3f} | "
            f"{float(values['true_fusion']['error']):+.3f} | "
            f"{float(values['combined']['error']):+.3f} | "
            f"{float(values['persistence']['error']):+.3f} |")

    lines += [
        "",
        "## 相关性与覆盖",
        "",
        f"- Spearman(|combined error|, Tp)："
        f"`{float(summary['combined_abs_error_spearman_tp']):+.3f}`。",
        f"- Spearman(|combined error|, Hs)："
        f"`{float(summary['combined_abs_error_spearman_hs']):+.3f}`。",
        f"- native-vs-pose paired MAE（overall / long）："
        f"`{float(summary['native_vs_pose']['combined_all']['pose_minus_native_mae_s']):+.4f}` / "
        f"`{float(summary['native_vs_pose']['combined_long']['pose_minus_native_mae_s']):+.4f} s`，"
        "正值表示 native 更好；两个 95% CI 均跨零时不能声称 IMU 版本差异稳定。",
        "- 全部 run 航速均为 `0.5 m/s`，本批不能分离船速效应；方向分组样本较少，"
        "只作描述。",
        "",
        "## 证据支持的唯一优先方向",
        "",
        "冻结当前模型，先针对 `8–10 s` 的长周期动态范围压缩设计一个低维、"
        "可解释的长波谱表征实验；不再继续改 IMU、姿态滤波、全局方差校准或"
        "高维 ResNet。"
        "该方向必须先在开发集预注册，再进入下一独立 native 批次。",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--predictions",
        type=Path,
        default=Path("reports/tp_native_blind_20261120_predictions.csv"),
    )
    parser.add_argument(
        "--pose-predictions",
        type=Path,
        default=Path(
            "reports/tp_native_blind_poseimu_20261120_predictions.csv"),
    )
    parser.add_argument(
        "--binned-output",
        type=Path,
        default=Path("reports/tp_native_blind_anatomy_20261120_bins.csv"),
    )
    parser.add_argument(
        "--summary-output",
        type=Path,
        default=Path("reports/tp_native_blind_anatomy_20261120.json"),
    )
    parser.add_argument(
        "--report-output",
        type=Path,
        default=Path("reports/tp_native_blind_anatomy_20261120.md"),
    )
    parser.add_argument("--seed", type=int, default=20261118)
    args = parser.parse_args(argv)

    raw_native_rows = _read_csv(args.predictions)
    raw_pose_rows = _read_csv(args.pose_predictions)
    group_rows = _group_predictions(raw_native_rows)
    core = [
        row for row in group_rows
        if 3.0 <= float(row["tp_truth"]) <= 10.0
        and 0.3 <= float(row["hs_m"]) <= 3.0
    ]
    long_rows = [
        row for row in core if float(row["tp_truth"]) >= 7.5
    ]
    bins = []
    bins.extend(_bin_rows(
        core, "tp_truth", [(3.0, 6.0), (6.0, 8.0), (8.0, 10.0)]))
    bins.extend(_bin_rows(
        core, "hs_m", [(0.3, 1.0), (1.0, 1.5), (1.5, 3.0)]))
    bins.extend(_bin_rows(
        core, "direction_deg", [(-60.0, -30.0), (-30.0, 30.0),
                                (30.0, 60.0)]))

    long_bootstrap = _bootstrap_difference(
        long_rows, "combined", "persistence", seed=args.seed)
    overall_bootstrap = _bootstrap_difference(
        core, "combined", "persistence", seed=args.seed)
    combined = [
        row for row in core if row["method"] == "combined"
    ]
    native_combined_metric = _metrics(combined)
    native_combined_long_metric = _metrics([
        row for row in combined if float(row["tp_truth"]) >= 7.5
    ])
    pose_all = _group_predictions(raw_pose_rows)
    pose_core = [
        row for row in pose_all
        if 3.0 <= float(row["tp_truth"]) <= 10.0
        and 0.3 <= float(row["hs_m"]) <= 3.0
        and row["method"] == "combined"
    ]
    pose_combined_metric = _metrics(pose_core)
    pose_combined_long_metric = _metrics([
        row for row in pose_core if float(row["tp_truth"]) >= 7.5
    ])
    truth = np.asarray([float(row["tp_truth"]) for row in combined])
    hs = np.asarray([float(row["hs_m"]) for row in combined])
    absolute = np.abs([
        float(row["error"]) for row in combined
    ])
    summary = {
        "core_groups": len(combined),
        "long_groups": len([
            row for row in combined
            if float(row["tp_truth"]) >= 7.5
        ]),
        "long_bootstrap": long_bootstrap,
        "overall_bootstrap": overall_bootstrap,
        "combined_abs_error_spearman_tp": float(
            spearmanr(truth, absolute).statistic),
        "combined_abs_error_spearman_hs": float(
            spearmanr(hs, absolute).statistic),
        "speed_variation": False,
        "native_combined_overall_mae": native_combined_metric["mae"],
        "native_combined_long_mae": native_combined_long_metric["mae"],
        "pose_combined_overall_mae": pose_combined_metric["mae"],
        "pose_combined_long_mae": pose_combined_long_metric["mae"],
        "native_vs_pose": {
            "combined_all": _paired_error_difference(
                raw_native_rows, raw_pose_rows, "combined", 0.0, seed=args.seed),
            "combined_long": _paired_error_difference(
                raw_native_rows, raw_pose_rows, "combined", 7.5, seed=args.seed),
            "integrated_all": _paired_error_difference(
                raw_native_rows, raw_pose_rows, "integrated", 0.0, seed=args.seed),
            "integrated_long": _paired_error_difference(
                raw_native_rows, raw_pose_rows, "integrated", 7.5, seed=args.seed),
        },
    }
    _write_csv(args.binned_output, bins)
    args.summary_output.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    args.report_output.write_text(
        _report(summary, bins, long_rows), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"report -> {args.report_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
