"""One-shot blind validation of the frozen visual+IMU hybrid candidate."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from .tp_acceleration_spectrum import _build_acceleration_matrix
from .tp_context_audit import default_splits
from .tp_error_anatomy import _read_csv, _write_csv
from .tp_external_validation import (
    _metrics as _external_metrics,
    _persistence_rows,
    load_validation_data,
)
from .tp_heave_upper_bound import (
    LAMBDA,
    build_development_heave,
    build_validation_heave,
)
from .tp_imu_chain import _build_heave_matrix
from .tp_nonlinear_comparison import (
    _group_indices,
    _group_metric,
    _ridge_fit,
    _ridge_predict,
    load_data,
)


def _predict(
    matrix: np.ndarray,
    truth: np.ndarray,
    train_rows: np.ndarray,
    test_rows: np.ndarray,
) -> np.ndarray:
    model = _ridge_fit(matrix[train_rows], truth[train_rows], LAMBDA)
    output = np.full(len(matrix), np.nan, dtype=np.float64)
    output[test_rows] = _ridge_predict(matrix[test_rows], model)
    return output


def _metrics(
    groups: list[str],
    group_rows: dict[str, np.ndarray],
    truth: np.ndarray,
    prediction: np.ndarray,
) -> dict[str, float | int]:
    return _group_metric(groups, group_rows, truth, prediction)


def _decision(
    summary: dict[str, object],
) -> tuple[str, dict[str, bool]]:
    checks = {
        "combined_beats_visual_overall": (
            float(summary["combined_overall_mae"])
            < float(summary["visual_overall_mae"])),
        "combined_beats_visual_long": (
            float(summary["combined_long_mae"])
            < float(summary["visual_long_mae"])),
        "combined_beats_persistence_overall": (
            float(summary["combined_overall_mae"])
            < float(summary["persistence_overall_mae"])),
        "combined_beats_persistence_long": (
            float(summary["combined_long_mae"])
            < float(summary["persistence_long_mae"])),
        "within_true_upper_overall": (
            float(summary["combined_overall_mae"])
            <= float(summary["true_fusion_overall_mae"]) + 0.10),
        "within_true_upper_long": (
            float(summary["combined_long_mae"])
            <= float(summary["true_fusion_long_mae"]) + 0.20),
    }
    if all(checks.values()):
        verdict = "HYBRID_BLIND_SUPPORTED"
    elif (
        checks["combined_beats_visual_overall"]
        and checks["combined_beats_visual_long"]
    ):
        verdict = "HYBRID_BLIND_PARTIAL"
    else:
        verdict = "HYBRID_BLIND_NOT_SUPPORTED"
    return verdict, checks


def run(
    reports: Path,
    development_audit_runs: Path,
    development_audit_groups: Path,
    validation_audit_runs: Path,
    validation_audit_groups: Path,
    seed: int = 20261118,
    imu_mode: str = "auto",
) -> tuple[
    list[dict[str, object]],
    list[dict[str, object]],
    list[dict[str, object]],
    dict[str, object],
]:
    development = load_data(
        development_audit_runs, development_audit_groups)
    dev_integrated, _ = _build_heave_matrix(
        development_audit_runs,
        development_audit_groups,
        validation=False,
        realistic=True,
        seed=seed,
        imu_mode=imu_mode,
    )
    dev_acc = _build_acceleration_matrix(
        development_audit_runs,
        development_audit_groups,
        validation=False,
        seed=seed,
        imu_mode=imu_mode,
    )
    dev_true = build_development_heave(
        development_audit_runs, development_audit_groups)
    visual = development["X"]
    matrices = {
        "visual": visual,
        "true_fusion": np.concatenate([visual, dev_true], axis=1),
        "integrated": np.concatenate([visual, dev_integrated], axis=1),
        "acc": np.concatenate([visual, dev_acc], axis=1),
        "combined": np.concatenate(
            [visual, dev_integrated, dev_acc], axis=1),
    }

    split_rows = []
    for split in default_splits(reports):
        split_summary = _read_csv(split.summary)
        if len(split_summary) != 1:
            raise ValueError(f"{split.summary}: expected one summary row")
        selected = split_summary[0]["selected"].split(";")
        holdout = split_summary[0]["holdout"].split(";")
        train_rows = _group_indices(selected, development["group_rows"])
        test_rows = _group_indices(holdout, development["group_rows"])
        for method, matrix in matrices.items():
            prediction = _predict(
                matrix, development["truth"], train_rows, test_rows)
            metric = _metrics(
                holdout,
                development["group_rows"],
                development["truth"],
                prediction,
            )
            split_rows.append({
                "split": split.name,
                "method": method,
                **metric,
            })

    validation = load_validation_data(
        validation_audit_runs, validation_audit_groups)
    group_metadata = {
        row["group_id"]: row
        for row in _read_csv(validation_audit_groups)
        if row["group_id"]
    }
    val_integrated, _ = _build_heave_matrix(
        validation_audit_runs,
        validation_audit_groups,
        validation=True,
        realistic=True,
        seed=seed,
        imu_mode=imu_mode,
    )
    val_acc = _build_acceleration_matrix(
        validation_audit_runs,
        validation_audit_groups,
        validation=True,
        seed=seed,
        imu_mode=imu_mode,
    )
    val_true = build_validation_heave(
        validation_audit_runs, validation_audit_groups)
    validation_matrices = {
        "visual": validation["X"],
        "true_fusion": np.concatenate([validation["X"], val_true], axis=1),
        "integrated": np.concatenate(
            [validation["X"], val_integrated], axis=1),
        "acc": np.concatenate([validation["X"], val_acc], axis=1),
        "combined": np.concatenate(
            [validation["X"], val_integrated, val_acc], axis=1),
    }
    dev_rows = _group_indices(
        sorted(development["group_rows"]), development["group_rows"])
    val_rows = _group_indices(
        sorted(validation["group_rows"]), validation["group_rows"])
    metric_rows = []
    prediction_rows = []
    external_metrics = {}
    for method, matrix in validation_matrices.items():
        model = _ridge_fit(
            matrices[method][dev_rows],
            development["truth"][dev_rows],
            LAMBDA,
        )
        prediction = np.full(
            len(validation["truth"]), np.nan, dtype=np.float64)
        prediction[val_rows] = _ridge_predict(
            matrix[val_rows], model)
        for group, rows in sorted(validation["group_rows"].items()):
            metadata = group_metadata.get(group, {})
            prediction_rows.append({
                "method": method,
                "group": group,
                "tp_truth": float(np.mean(validation["truth"][rows])),
                "tp_pred": float(np.mean(prediction[rows])),
                "error": float(
                    np.mean(prediction[rows])
                    - np.mean(validation["truth"][rows])),
                "hs_m": metadata.get("hs_m", ""),
                "direction_deg": metadata.get("directions", ""),
                "speed_mps": metadata.get("speeds", ""),
            })
        for subset, min_tp in (("all", 0.0), ("tp>=7.5", 7.5)):
            groups = [
                group for group in sorted(validation["group_rows"])
                if float(validation["group_tp"][group]) >= min_tp
            ]
            metric = _metrics(
                groups,
                validation["group_rows"],
                validation["truth"],
                prediction,
            )
            external_metrics[(method, subset)] = metric
            metric_rows.append({
                "method": method,
                "subset": subset,
                **metric,
            })

    persistence = _persistence_rows(validation, development)
    for subset, min_tp in (("all", 0.0), ("tp>=7.5", 7.5)):
        metric = _external_metrics(persistence, min_tp)
        external_metrics[("persistence", subset)] = metric
        metric_rows.append({
            "method": "persistence",
            "subset": subset,
            **metric,
        })
    for row in persistence:
        group = str(row["group"])
        metadata = group_metadata.get(group, {})
        prediction_rows.append({
            "method": "persistence",
            "group": group,
            "tp_truth": float(row["tp_truth"]),
            "tp_pred": float(row["tp_pred"]),
            "error": float(row["error"]),
            "hs_m": metadata.get("hs_m", ""),
            "direction_deg": metadata.get("directions", ""),
            "speed_mps": metadata.get("speeds", ""),
        })

    summary = {
        "batch": validation_audit_runs.parent.name,
        "core_groups": len(validation["group_rows"]),
        "long_groups": sum(
            float(tp) >= 7.5
            for tp in validation["group_tp"].values()),
        "lambda": LAMBDA,
        "native_imu": (
            imu_mode != "pose"
            and all(
                (Path(row["path"]) / "metadata" / "imu.json").exists()
                for row in _read_csv(validation_audit_runs)
                if row["status"] == "usable"
                and row["group_id"] in validation["group_rows"]
            )
        ),
        "imu_mode": imu_mode,
    }
    for method in (
        "visual", "true_fusion", "integrated", "acc", "combined",
    ):
        summary[f"{method}_overall_mae"] = float(
            external_metrics[(method, "all")]["mae"])
        summary[f"{method}_long_mae"] = float(
            external_metrics[(method, "tp>=7.5")]["mae"])
    summary["persistence_overall_mae"] = float(
        external_metrics[("persistence", "all")]["mae"])
    summary["persistence_long_mae"] = float(
        external_metrics[("persistence", "tp>=7.5")]["mae"])
    summary["verdict"], summary["checks"] = _decision(summary)
    return split_rows, metric_rows, prediction_rows, summary


def _report(
    split_rows: list[dict[str, object]],
    metric_rows: list[dict[str, object]],
    summary: dict[str, object],
) -> str:
    native = bool(summary.get("native_imu"))
    lines = [
        (
            "# T020: Native IMU Hybrid 独立盲测"
            if native else "# T018: Hybrid 全新 seed 盲测"
        ),
        "",
        f"日期：{'2026-11-20' if native else '2026-11-18'}",
        "",
        "## 结论",
        "",
        f"- Verdict：`{summary['verdict']}`。",
        f"- 核心组：{summary['core_groups']}；长周期组：{summary['long_groups']}。",
        "",
        f"## {'native blind' if native else 'tpblind2'}",
        "",
        "| method | subset | n | MAE | RMSE | MAPE | R2 | Bias | ≤0.5 s | ≤10% |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in metric_rows:
        lines.append(
            f"| {row['method']} | {row['subset']} | {row['n']} | "
            f"{float(row['mae']):.4f} | {float(row['rmse']):.4f} | "
            f"{float(row['mape']):.1%} | {float(row['r2']):.3f} | "
            f"{float(row['bias']):+.3f} | "
            f"{float(row['within_0p5s']):.1%} | "
            f"{float(row['within_10pct']):.1%} |")

    lines += [
        "",
        "## 预注册检查",
        "",
    ]
    labels = {
        "combined_beats_visual_overall": "combined overall 优于 visual",
        "combined_beats_visual_long": "combined long 优于 visual",
        "combined_beats_persistence_overall": "combined overall 优于 persistence",
        "combined_beats_persistence_long": "combined long 优于 persistence",
        "within_true_upper_overall": "相对 true-heave 上界 overall 退化≤0.10 s",
        "within_true_upper_long": "相对 true-heave 上界 long 退化≤0.20 s",
    }
    for key, label in labels.items():
        lines.append(
            f"- {'PASS' if summary['checks'][key] else 'FAIL'}：{label}。")

    lines += [
        "",
        "## 限制",
        "",
        (
            "- 完整 IMU 来自 Unity 物理步，不等同于硬件输出。"
            if native
            else "- 完整 IMU 仍由仿真 pose 生成，不等同于硬件输出。"
        ),
        "- 未使用磁力计；yaw 对垂直比力投影不敏感。",
        "- 新批未参与任何训练或参数选择。",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, default=Path("reports"))
    parser.add_argument(
        "--development-audit-runs",
        type=Path,
        default=Path("reports/data_audit_runs.csv"),
    )
    parser.add_argument(
        "--development-audit-groups",
        type=Path,
        default=Path("reports/data_audit_groups.csv"),
    )
    parser.add_argument(
        "--validation-audit-runs",
        type=Path,
        default=Path("reports/tpblind2_audit_20261118_runs.csv"),
    )
    parser.add_argument(
        "--validation-audit-groups",
        type=Path,
        default=Path("reports/tpblind2_audit_20261118_groups.csv"),
    )
    parser.add_argument(
        "--split-output",
        type=Path,
        default=Path("reports/tp_hybrid_blind_20261118_splits.csv"),
    )
    parser.add_argument(
        "--metrics-output",
        type=Path,
        default=Path("reports/tp_hybrid_blind_20261118_external.csv"),
    )
    parser.add_argument(
        "--predictions-output",
        type=Path,
        default=Path("reports/tp_hybrid_blind_20261118_predictions.csv"),
    )
    parser.add_argument(
        "--summary-output",
        type=Path,
        default=Path("reports/tp_hybrid_blind_20261118.json"),
    )
    parser.add_argument(
        "--report-output",
        type=Path,
        default=Path("reports/tp_hybrid_blind_20261118.md"),
    )
    parser.add_argument("--seed", type=int, default=20261118)
    parser.add_argument(
        "--imu-mode",
        choices=("auto", "native", "pose"),
        default="auto",
    )
    args = parser.parse_args(argv)

    split_rows, metric_rows, prediction_rows, summary = run(
        args.reports,
        args.development_audit_runs,
        args.development_audit_groups,
        args.validation_audit_runs,
        args.validation_audit_groups,
        args.seed,
        args.imu_mode,
    )
    _write_csv(args.split_output, split_rows)
    _write_csv(args.metrics_output, metric_rows)
    _write_csv(args.predictions_output, prediction_rows)
    args.summary_output.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    args.report_output.write_text(
        _report(split_rows, metric_rows, summary), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"report -> {args.report_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
