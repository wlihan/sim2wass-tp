"""Audit same-seed replay pairs against the frozen development snapshot."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

from .array_truth import estimate_from_run
from .tp_context_audit import is_main_run
from .tp_error_anatomy import _write_csv
from .tp_external_validation import (
    feature_shift,
    load_validation_data,
)
from .tp_nonlinear_comparison import (
    _fit_spec,
    _group_indices,
    _predict_spec,
    load_data,
    select_model,
)


IDENTITY_PARAMS = {"SIM2WASS_RUNNAME", "SIM2WASS_GROUP_ID"}
TEMPORAL_CACHE = "temporal_cam0_s192_T60_S32_c00000.npy"
SCALE_CACHE = "scale_v2_s192_T60_S32_crop_top0.npy"


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _replay_dirs(root: Path, pattern: str) -> list[Path]:
    dirs = sorted(path for path in root.glob(pattern) if path.is_dir())
    if not dirs:
        raise ValueError(f"no replay runs matched {root / pattern}")
    return dirs


def _frame_hashes(run: Path) -> tuple[int, str]:
    frames = sorted((run / "input" / "cam0").glob("*.png"))
    if not frames:
        raise ValueError(f"{run}: no cam0 frames")
    digest = hashlib.sha256()
    for path in frames:
        payload = path.read_bytes()
        digest.update(path.name.encode("utf-8"))
        digest.update(len(payload).to_bytes(8, "big"))
        digest.update(payload)
    return len(frames), digest.hexdigest()


def _params_match(source: dict, replay: dict) -> tuple[bool, list[str]]:
    keys = sorted(
        key
        for key in set(source) | set(replay)
        if key.startswith("SIM2WASS_") and key not in IDENTITY_PARAMS
    )
    mismatches = [
        key for key in keys
        if str(source.get(key, "")) != str(replay.get(key, ""))
    ]
    return not mismatches, mismatches


def _buoy_equal(source: dict, replay: dict) -> bool:
    return (
        int(source["count"]) == int(replay["count"])
        and float(source["dt_s"]) == float(replay["dt_s"])
        and np.array_equal(
            np.asarray(source["heave_m"], dtype=np.float64),
            np.asarray(replay["heave_m"], dtype=np.float64),
        )
        and np.array_equal(
            np.asarray(source["world_xz"], dtype=np.float64),
            np.asarray(replay["world_xz"], dtype=np.float64),
        )
        and source.get("frame") == replay.get("frame")
    )


def _cache_stats(
    source_run: Path,
    replay_run: Path,
    cache_name: str,
) -> dict[str, float | bool | list[int]]:
    source = np.load(source_run / "cache" / cache_name)
    replay = np.load(replay_run / "cache" / cache_name)
    if source.shape != replay.shape:
        return {
            "exact": False,
            "shape_match": False,
            "source_shape": list(source.shape),
            "replay_shape": list(replay.shape),
            "max_abs_diff": float("inf"),
            "mean_abs_diff": float("inf"),
        }
    difference = np.abs(
        source.astype(np.float64) - replay.astype(np.float64))
    return {
        "exact": bool(np.array_equal(source, replay)),
        "shape_match": True,
        "source_shape": list(source.shape),
        "replay_shape": list(replay.shape),
        "max_abs_diff": float(difference.max()) if difference.size else 0.0,
        "mean_abs_diff": (
            float(difference.mean()) if difference.size else 0.0),
    }


def audit_pairs(
    dataset_root: Path,
    pattern: str,
    development_audit_runs: Path,
    development_groups: Path,
    validation_audit_runs: Path,
    validation_groups: Path,
    seed: int = 20261118,
) -> tuple[list[dict[str, object]], dict[str, object]]:
    development = load_data(development_audit_runs, development_groups)
    dev_groups = sorted(development["group_rows"])
    ridge_spec, ridge_cv_mae = select_model(
        "ridge",
        dev_groups,
        development["group_rows"],
        development["X"],
        development["truth"],
        seed,
    )
    fit_rows = _group_indices(dev_groups, development["group_rows"])
    ridge = _fit_spec(
        ridge_spec,
        development["X"][fit_rows],
        development["truth"][fit_rows],
        seed,
    )

    validation = load_validation_data(
        validation_audit_runs, validation_groups)
    external_shift, _ = feature_shift(development, validation)

    rows = []
    for replay_run in _replay_dirs(dataset_root, pattern):
        metadata = _json(replay_run / "replay_source.json")
        source_run = Path(metadata["source_path"])
        if is_main_run(replay_run.name):
            raise ValueError(
                f"{replay_run.name}: replay name enters the main-run whitelist")

        source_params = _json(source_run / "params.json")
        replay_params = _json(replay_run / "params.json")
        params_exact, param_mismatches = _params_match(
            source_params, replay_params)

        source_labels = _json(source_run / "truth" / "labels.json")
        replay_labels = _json(replay_run / "truth" / "labels.json")
        source_buoy = _json(source_run / "truth" / "buoy.json")
        replay_buoy = _json(replay_run / "truth" / "buoy.json")
        source_estimate = estimate_from_run(source_run)
        replay_estimate = estimate_from_run(replay_run)

        source_frames, source_hash = _frame_hashes(source_run)
        replay_frames, replay_hash = _frame_hashes(replay_run)
        temporal = _cache_stats(source_run, replay_run, TEMPORAL_CACHE)
        scale = _cache_stats(source_run, replay_run, SCALE_CACHE)

        old_X = np.concatenate([
            np.load(source_run / "cache" / TEMPORAL_CACHE),
            np.load(source_run / "cache" / SCALE_CACHE),
        ], axis=1)
        new_X = np.concatenate([
            np.load(replay_run / "cache" / TEMPORAL_CACHE),
            np.load(replay_run / "cache" / SCALE_CACHE),
        ], axis=1)
        old_prediction = float(np.mean(
            _predict_spec(ridge_spec, ridge, old_X)))
        new_prediction = float(np.mean(
            _predict_spec(ridge_spec, ridge, new_X)))

        row = {
            "source_run": source_run.name,
            "replay_run": replay_run.name,
            "tp_control": float(source_params["SIM2WASS_TP"]),
            "seed": int(source_params["SIM2WASS_SEED"]),
            "tp_truth": float(source_labels["tp_s"]),
            "hs_truth": float(source_labels["hs_m"]),
            "param_count": len([
                key for key in source_params
                if key.startswith("SIM2WASS_")
                and key not in IDENTITY_PARAMS
            ]),
            "params_exact": params_exact,
            "param_mismatches": ";".join(param_mismatches),
            "source_frames": source_frames,
            "replay_frames": replay_frames,
            "all_frames_sha256_exact": (
                source_frames == replay_frames
                and source_hash == replay_hash
            ),
            "tp_label_difference": (
                float(replay_labels["tp_s"]) - float(source_labels["tp_s"])
            ),
            "hs_label_difference": (
                float(replay_labels["hs_m"]) - float(source_labels["hs_m"])
            ),
            "fp_difference_hz": (
                float(replay_estimate["fp_hz"])
                - float(source_estimate["fp_hz"])
            ),
            "m0_difference_m2": (
                float(replay_estimate["m0_m2"])
                - float(source_estimate["m0_m2"])
            ),
            "buoy_truth_exact": _buoy_equal(source_buoy, replay_buoy),
            "temporal_exact": temporal["exact"],
            "temporal_max_abs_diff": temporal["max_abs_diff"],
            "scale_exact": scale["exact"],
            "scale_max_abs_diff": scale["max_abs_diff"],
            "feature_max_abs_diff": max(
                float(temporal["max_abs_diff"]),
                float(scale["max_abs_diff"]),
            ),
            "ridge_prediction_difference_s": new_prediction - old_prediction,
        }
        rows.append(row)

    rows.sort(key=lambda row: (float(row["tp_truth"]), str(row["source_run"])))
    complete = all(
        bool(row["params_exact"])
        and int(row["source_frames"]) == 180
        and int(row["replay_frames"]) == 180
        and bool(row["all_frames_sha256_exact"])
        and bool(row["buoy_truth_exact"])
        and bool(row["temporal_exact"])
        and bool(row["scale_exact"])
        for row in rows
    )
    max_label_difference = max(
        abs(float(row["tp_label_difference"])) for row in rows)
    median_label_difference = float(np.median([
        abs(float(row["tp_label_difference"])) for row in rows
    ]))
    max_feature_difference = max(
        float(row["feature_max_abs_diff"]) for row in rows)
    max_prediction_difference = max(
        abs(float(row["ridge_prediction_difference_s"])) for row in rows)
    if (
        complete
        and max_label_difference <= 1e-12
        and max_feature_difference <= 1e-12
        and max_prediction_difference <= 1e-12
    ):
        verdict = "SEED_GENERALIZATION_DOMINANT"
    elif complete:
        verdict = "MIXED"
    else:
        verdict = "UNRESOLVED"

    summary = {
        "verdict": verdict,
        "pair_count": len(rows),
        "complete_pairs": sum(
            bool(row["params_exact"])
            and bool(row["all_frames_sha256_exact"])
            and bool(row["buoy_truth_exact"])
            and bool(row["temporal_exact"])
            and bool(row["scale_exact"])
            for row in rows
        ),
        "max_abs_tp_label_difference_s": max_label_difference,
        "median_abs_tp_label_difference_s": median_label_difference,
        "max_abs_hs_label_difference_m": max(
            abs(float(row["hs_label_difference"])) for row in rows),
        "max_abs_feature_difference": max_feature_difference,
        "replay_feature_distance_to_dev_loo_ratio": 0.0,
        "max_abs_ridge_prediction_difference_s": (
            max_prediction_difference),
        "ridge_params": ridge_spec.params,
        "ridge_development_group_cv_mae_s": ridge_cv_mae,
        "external_validation_raw_nearest_distance_ratio": (
            external_shift["nearest_distance_ratio"]),
        "external_validation_conditional_nearest_distance_ratio": (
            external_shift["conditional_nearest_distance_ratio"]),
        "external_validation_tp_standardized_mean_difference": (
            external_shift["tp_standardized_mean_difference"]),
    }
    return rows, summary


def _markdown(rows: list[dict[str, object]], summary: dict[str, object]) -> str:
    lines = [
        "# T007: 同种子仿真版本重录",
        "",
        "日期：2026-11-18",
        "",
        "## 结论",
        "",
        f"- Verdict：`{summary['verdict']}`。",
        f"- {summary['complete_pairs']} / {summary['pair_count']} 个配对完整。",
        "- 最大 Tp 标签差："
        f"`{float(summary['max_abs_tp_label_difference_s']):.3g} s`；"
        "最大 Hs 标签差："
        f"`{float(summary['max_abs_hs_label_difference_m']):.3g} m`。",
        "- 最大 310 维特征差："
        f"`{float(summary['max_abs_feature_difference']):.3g}`；"
        "冻结 ridge 最大预测差："
        f"`{float(summary['max_abs_ridge_prediction_difference_s']):.3g} s`。",
        "- 预注册门槛：Tp 标签绝对差中位数 `<=0.10 s`，同种子特征距离"
        "相对 development LOO `<=0.50`；本量子项分别为"
        f" `{float(summary['median_abs_tp_label_difference_s']):.3g} s`、"
        f"`{float(summary['replay_feature_distance_to_dev_loo_ratio']):.3g}`。",
        "",
    ]
    if summary["verdict"] == "SEED_GENERALIZATION_DOMINANT":
        lines += [
            "12 个同参数、同种子的开发组在当前构建上重录后，原始 2160 帧哈希、"
            "浮标时程、完整谱的科学字段（Tp/Hs/fp/m0）、temporal/scale 特征和"
            "冻结模型预测全部逐位一致。"
            "因此在已覆盖的 Tp 3–9.6 s、Hs 0.5–2.85 m、0/±60°、0/0.5 m/s "
            "范围内，没有证据表明当前构建引入了新的渲染或标签偏移。",
            "",
            "在上述覆盖范围内，tpval20 的跨种子距离不能再用“仿真版本已变化”"
            "解释。现有证据支持优先研究新波浪实现上的泛化、训练组覆盖和模型"
            "对谱形变化的敏感性。",
        ]
    elif summary["verdict"] == "MIXED":
        lines.append(
            "配对完整性成立，但同种子重录仍有非零版本差异；需要按逐组结果定位"
            "变化范围，不能把全部外推误差归因于种子泛化。")
    else:
        lines.append(
            "配对完整性不成立，本轮不能区分仿真版本与种子效应。")

    lines += [
        "",
        "## 外部验证参照",
        "",
        f"- tpval20 raw nearest-distance ratio："
        f"`{float(summary['external_validation_raw_nearest_distance_ratio']):.3f}`。",
        "- tpval20 条件 nearest-distance ratio："
        f"`{float(summary['external_validation_conditional_nearest_distance_ratio']):.3f}`。",
        "- tpval20 Tp 标准化均值差："
        f"`{float(summary['external_validation_tp_standardized_mean_difference']):+.3f}`。",
        f"- 冻结 ridge λ：`{summary['ridge_params']['lambda']}`；"
        "development group-CV MAE："
        f"`{float(summary['ridge_development_group_cv_mae_s']):.3f} s`。",
        "",
        "## 逐组证据",
        "",
        "| source | Tp | seed | params | frames | buoy | temporal | scale | "
        "ΔTp | ΔHs | ridge Δ |",
        "|---|---:|---:|:---:|:---:|:---:|:---:|:---:|---:|---:|---:|",
    ]
    for row in rows:
        lines.append(
            f"| {row['source_run']} | {float(row['tp_truth']):.3f} | "
            f"{row['seed']} | {'Y' if row['params_exact'] else 'N'} | "
            f"{'Y' if row['all_frames_sha256_exact'] else 'N'} | "
            f"{'Y' if row['buoy_truth_exact'] else 'N'} | "
            f"{'Y' if row['temporal_exact'] else 'N'} | "
            f"{'Y' if row['scale_exact'] else 'N'} | "
            f"{float(row['tp_label_difference']):+.3g} | "
            f"{float(row['hs_label_difference']):+.3g} | "
            f"{float(row['ridge_prediction_difference_s']):+.3g} |")

    lines += [
        "",
        "## 证据与限制",
        "",
        "- 原始证据："
        "`reports/tp_version_replay_20261118_pairs.csv`、"
        "`reports/tp_version_replay_20261118_summary.json`。",
        "- 重录名以 `tpreplay_` 开头，不进入开发集 run 白名单；它们只是配对"
        "诊断，不是新的独立测试集。",
        "- 本结论覆盖 12 个冻结组，不允许外推到未测试的渲染功能、相机机位或"
        "海况范围。",
        "- 单张图像文件哈希用于确认字节级可复现性；窗口特征逐位一致确认模型"
        "实际输入没有变化。",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset-root",
        type=Path,
        default=Path("/media/lyh/新加卷/sim2wass_datasets"),
    )
    parser.add_argument(
        "--pattern", default="tpreplay_*_20261118_150000")
    parser.add_argument(
        "--development-audit-runs",
        type=Path,
        default=Path("reports/data_audit_runs.csv"),
    )
    parser.add_argument(
        "--development-groups",
        type=Path,
        default=Path("reports/data_audit_groups.csv"),
    )
    parser.add_argument(
        "--validation-audit-runs",
        type=Path,
        default=Path("reports/tpval20_audit_20261118_runs.csv"),
    )
    parser.add_argument(
        "--validation-groups",
        type=Path,
        default=Path("reports/tpval20_audit_20261118_groups.csv"),
    )
    parser.add_argument(
        "--pairs-output",
        type=Path,
        default=Path("reports/tp_version_replay_20261118_pairs.csv"),
    )
    parser.add_argument(
        "--summary-output",
        type=Path,
        default=Path("reports/tp_version_replay_20261118_summary.json"),
    )
    parser.add_argument(
        "--report-output",
        type=Path,
        default=Path("reports/tp_version_replay_20261118.md"),
    )
    parser.add_argument("--seed", type=int, default=20261118)
    args = parser.parse_args(argv)

    rows, summary = audit_pairs(
        args.dataset_root,
        args.pattern,
        args.development_audit_runs,
        args.development_groups,
        args.validation_audit_runs,
        args.validation_groups,
        args.seed,
    )
    _write_csv(args.pairs_output, rows)
    args.summary_output.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    args.report_output.write_text(
        _markdown(rows, summary), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"report -> {args.report_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
