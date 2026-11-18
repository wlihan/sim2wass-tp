"""Audit sim2wass run directories before expanding a Tp dataset.

The audit separates three questions that are often conflated:
  * is the data physically available and internally complete;
  * is the sea-state group and label resolvable;
  * does the effective independent-group coverage match the target domain.

It never uses a short-window Welch peak as the training label. Missing labels are
derived from the full-duration fixed-buoy record with ``array_truth`` and written
only when ``--write-labels`` is explicitly requested.
"""

from __future__ import annotations

import argparse
import csv
import glob
import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from .grouping import infer_group_id, stable_group_id


CAMERA_KEYS = (
    "SIM2WASS_BASELINE",
    "SIM2WASS_CAMY",
    "SIM2WASS_CAMZ",
    "SIM2WASS_PITCH",
    "SIM2WASS_WIDTH",
    "SIM2WASS_HEIGHT",
    "SIM2WASS_FOV",
)
RUN_FIELDS = [
    "name", "path", "available", "status", "group_id", "original_group_id",
    "errors", "warnings", "platform_mode", "tp_s", "hs_m", "wave_dir_deg",
    "speed_mps", "seed", "dt_s", "frames_cam0", "frames_manifest", "image_bytes",
    "config_fingerprint", "label_source", "label_cycles", "label_reestimated",
    "label_delta_s", "manifest_sha256", "buoy_sha256",
]


def _read_json(path: Path, default=None):
    if not path.exists():
        return {} if default is None else default
    return json.loads(path.read_text(encoding="utf-8"))


def _sha256(path: Path) -> str:
    if not path.exists():
        return ""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _finite_float(value, default=float("nan")) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    return out if math.isfinite(out) else default


def _fingerprint(params: dict) -> str:
    payload = {
        key: str(params[key])
        for key in CAMERA_KEYS
        if params.get(key) not in (None, "")
    }
    if not payload:
        return ""
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:12]


def _platform_mode(speed: float) -> str:
    if not math.isfinite(speed):
        return "unknown"
    if abs(speed) <= 1e-6:
        return "stationary"
    return "moving"


def _discover(patterns: list[str]) -> list[Path]:
    found = {
        Path(path)
        for pattern in patterns
        for path in glob.glob(pattern)
        if (Path(path) / "manifest.json").exists()
    }
    return sorted(found, key=lambda path: path.name)


def _label_from_buoy(run_dir: Path) -> dict | None:
    buoy_path = run_dir / "truth" / "buoy.json"
    if not buoy_path.exists():
        return None
    from .array_truth import estimate_from_run
    return estimate_from_run(run_dir)


def _row_from_directory(run_dir: Path, args) -> tuple[dict, dict | None]:
    errors, warnings = [], []
    manifest = _read_json(run_dir / "manifest.json")
    params = _read_json(run_dir / "params.json")
    labels = _read_json(run_dir / "truth" / "labels.json")
    original_group = str(params.get("SIM2WASS_GROUP_ID", "")).strip()
    group_id = infer_group_id(params, labels, run_dir.name)
    if not group_id:
        errors.append("group_unresolved")

    images = sorted((run_dir / "input" / "cam0").glob("*.png"))
    frames_cam0 = len(images)
    frames_manifest = int(manifest.get("frame_count", 0) or 0)
    poses_path = run_dir / "metadata" / "poses.json"
    buoy_path = run_dir / "truth" / "buoy.json"
    grid_path = run_dir / "truth" / "Z_meters.bin"

    if not params:
        errors.append("missing_params")
    if frames_cam0 == 0:
        errors.append("missing_cam0")
    if frames_manifest and frames_cam0 != frames_manifest:
        errors.append("frame_count_mismatch")
    if not poses_path.exists():
        warnings.append("missing_poses")
    if not buoy_path.exists():
        warnings.append("missing_buoy_truth")
    if not grid_path.exists():
        warnings.append("missing_grid_truth")

    source = str(labels.get("source", ""))
    linked_label = bool(
        labels.get("sea_state_group_id")
        or "reference sea state" in source.lower()
        or re.search(r"(?:^|_)(?:speed|u)[0-9]", run_dir.name)
    )
    reestimated = None
    if buoy_path.exists() and not linked_label and (
        args.relabel == "all"
        or (args.relabel == "missing" and labels.get("tp_s") is None)
    ):
        try:
            reestimated = _label_from_buoy(run_dir)
        except Exception as exc:
            errors.append(f"relabel_failed:{type(exc).__name__}")
            warnings.append(str(exc))

    tp_s = _finite_float(labels.get("tp_s"))
    hs_m = _finite_float(labels.get("hs_m"))
    label_source = str(labels.get("source", "existing"))
    label_delta = float("nan")
    if reestimated is not None:
        if math.isfinite(tp_s):
            label_delta = float(reestimated["tp_s"]) - tp_s
        tp_s = float(reestimated["tp_s"])
        hs_m = float(reestimated["hs_m"])
        label_source = "full buoy array (audit recomputation)"
        if args.write_labels:
            payload = {
                "hs_m": hs_m,
                "tp_s": tp_s,
                "direction_deg": _finite_float(
                    params.get("SIM2WASS_WIND_DIR"), 0.0),
                "source": label_source,
                "sea_state_group_id": group_id,
            }
            labels_path = run_dir / "truth" / "labels.json"
            labels_path.parent.mkdir(parents=True, exist_ok=True)
            labels_path.write_text(
                json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    if not math.isfinite(tp_s) or tp_s <= 0:
        errors.append("invalid_tp")
    if not math.isfinite(hs_m) or hs_m <= 0:
        errors.append("invalid_hs")
    if math.isfinite(label_delta) and abs(label_delta) > args.label_tolerance:
        warnings.append(f"label_delta={label_delta:+.3f}s")

    dt_s = _finite_float(manifest.get("dt_s"), float("nan"))
    if not math.isfinite(dt_s) or dt_s <= 0:
        errors.append("invalid_dt")
    label_cycles = (
        frames_cam0 * dt_s / tp_s
        if math.isfinite(tp_s) and tp_s > 0 and math.isfinite(dt_s)
        else float("nan")
    )
    if math.isfinite(label_cycles) and label_cycles < args.min_cycles:
        warnings.append(f"label_cycles={label_cycles:.1f}")

    speed = _finite_float(params.get("SIM2WASS_SPEED"))
    wave_dir = _finite_float(params.get("SIM2WASS_WIND_DIR"))
    seed = params.get("SIM2WASS_SEED")
    if "smoke" in run_dir.name.lower():
        warnings.append("smoke_run")
    if "calib" in run_dir.name.lower():
        warnings.append("calibration_run")

    status = "usable" if not errors else "rejected"

    row = {
        "name": run_dir.name,
        "path": str(run_dir),
        "available": True,
        "status": status,
        "group_id": group_id,
        "original_group_id": original_group,
        "errors": ";".join(dict.fromkeys(errors)),
        "warnings": ";".join(dict.fromkeys(warnings)),
        "platform_mode": _platform_mode(speed),
        "tp_s": tp_s,
        "hs_m": hs_m,
        "wave_dir_deg": wave_dir,
        "speed_mps": speed,
        "seed": seed,
        "dt_s": dt_s,
        "frames_cam0": frames_cam0,
        "frames_manifest": frames_manifest,
        "image_bytes": sum(path.stat().st_size for path in images),
        "config_fingerprint": _fingerprint(params),
        "label_source": label_source,
        "label_cycles": label_cycles,
        "label_reestimated": reestimated is not None,
        "label_delta_s": label_delta,
        "manifest_sha256": _sha256(run_dir / "manifest.json") if args.hash_files else "",
        "buoy_sha256": _sha256(buoy_path) if args.hash_files else "",
    }
    return row, reestimated


def _row_from_registry(item: dict, args) -> dict:
    params = {
        "SIM2WASS_GROUP_ID": item.get("group_id", ""),
        "SIM2WASS_WIND_DIR": item.get("wave_dir_deg"),
        "SIM2WASS_SPEED": item.get("speed_mps"),
    }
    name = str(item.get("name", ""))
    group_id = infer_group_id(params, {}, name)
    path = Path(str(item.get("path", "")))
    available = bool(path and (path / "manifest.json").exists())
    tp_s = _finite_float(item.get("tp_s"))
    hs_m = _finite_float(item.get("hs_m"))
    speed = _finite_float(item.get("speed_mps"))
    dt_s = _finite_float(item.get("dt_s"))
    frames = int(item.get("frames_cam0", 0) or 0)
    errors, warnings = [], []
    if re.search(r"_speed[^_]*_\d{8}_\d{6}", name) and not item.get("group_id"):
        # A legacy speed sweep stores labels inherited from a reference sea
        # state. Until that reference is resolved from labels.json, the sweep is
        # an observation set, not an independent wave group.
        group_id = f"pending_link:{group_id or name}"
        errors.append("group_requires_reference")
    if not group_id:
        errors.append("group_unresolved")
    if not math.isfinite(tp_s) or tp_s <= 0:
        errors.append("invalid_tp")
    if not math.isfinite(hs_m) or hs_m <= 0:
        errors.append("invalid_hs")
    if not available:
        warnings.append("filesystem_unavailable")
    if item.get("labels_sha256") == "":
        warnings.append("labels_missing_at_registration")
    if item.get("group_id") == "":
        warnings.append("legacy_group_missing")
    if errors:
        status = "needs_recovery"
    elif available:
        status = "usable"
    else:
        status = "metadata_ready"
    label_cycles = frames * dt_s / tp_s if tp_s > 0 and dt_s > 0 else float("nan")
    return {
        "name": name,
        "path": str(path),
        "available": available,
        "status": status,
        "group_id": group_id,
        "original_group_id": item.get("group_id", ""),
        "errors": ";".join(errors),
        "warnings": ";".join(warnings),
        "platform_mode": _platform_mode(speed),
        "tp_s": tp_s,
        "hs_m": hs_m,
        "wave_dir_deg": _finite_float(item.get("wave_dir_deg")),
        "speed_mps": speed,
        "seed": "",
        "dt_s": dt_s,
        "frames_cam0": frames,
        "frames_manifest": int(item.get("frames_manifest", 0) or 0),
        "image_bytes": int(item.get("image_bytes", 0) or 0),
        "config_fingerprint": "",
        "label_source": "dataset_registry",
        "label_cycles": label_cycles,
        "label_reestimated": False,
        "label_delta_s": float("nan"),
        "manifest_sha256": item.get("manifest_sha256", ""),
        "buoy_sha256": item.get("buoy_sha256", ""),
    }


def _group_rows(rows: list[dict]) -> list[dict]:
    grouped = defaultdict(list)
    for row in rows:
        if (
            row["group_id"]
            and not row["group_id"].startswith("pending_link:")
            and math.isfinite(row["tp_s"])
        ):
            grouped[row["group_id"]].append(row)
    out = []
    for group_id, members in sorted(
        grouped.items(),
        key=lambda item: (
            min(_finite_float(row["tp_s"], 1e9) for row in item[1]),
            item[0],
        ),
    ):
        group_tp = float(sum(row["tp_s"] for row in members) / len(members))
        group_hs = float(sum(row["hs_m"] for row in members) / len(members))
        source_ok = all(
            all(token not in row["name"].lower()
                for token in ("smoke", "calib", "test", "spatial_grid"))
            for row in members
        )
        configs = {
            row["config_fingerprint"] for row in members
            if row["config_fingerprint"]
        }
        out.append({
            "group_id": group_id,
            "runs": len(members),
            "usable_runs": sum(row["status"] == "usable" for row in members),
            "tp_s": group_tp,
            "hs_m": group_hs,
            "directions": ";".join(sorted({
                f"{row['wave_dir_deg']:g}" for row in members
                if math.isfinite(row["wave_dir_deg"])
            }, key=float)),
            "speeds": ";".join(sorted({
                f"{row['speed_mps']:g}" for row in members
                if math.isfinite(row["speed_mps"])
            }, key=float)),
            "modes": ";".join(sorted({row["platform_mode"] for row in members})),
            "configs": ";".join(sorted({
                row["config_fingerprint"] for row in members
                if row["config_fingerprint"]
            })),
            "candidate": bool(
                3.0 <= group_tp <= 10.0
                and 0.3 <= group_hs <= 3.0
                and not group_id.startswith("pending_link:")
                and source_ok
                and len(configs) <= 1
            ),
        })
    return out


def _band(value: float, edges: list[float]) -> str:
    if not math.isfinite(value):
        return "unknown"
    for low, high in zip(edges[:-1], edges[1:]):
        if low <= value < high:
            return f"[{low:g},{high:g})"
    return f">={edges[-1]:g}"


def _coverage(groups: list[dict]) -> dict:
    tp_edges = [0.0, 4.0, 6.0, 8.0, 10.0, 12.0, 15.0]
    hs_edges = [0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 5.0]
    out = {
        "tp": Counter(_band(group["tp_s"], tp_edges) for group in groups),
        "hs": Counter(_band(group["hs_m"], hs_edges) for group in groups),
        "directions": Counter(),
        "modes": Counter(),
        "multirun_groups": sum(group["runs"] > 1 for group in groups),
        "config_conflicts": sum(
            len([value for value in group["configs"].split(";") if value]) > 1
            for group in groups
        ),
    }
    for group in groups:
        for direction in filter(None, group["directions"].split(";")):
            out["directions"][direction] += 1
        for mode in filter(None, group["modes"].split(";")):
            out["modes"][mode] += 1
    return out


def _candidate_groups(groups: list[dict]) -> list[dict]:
    return [group for group in groups if group["candidate"]]


def _write_outputs(rows: list[dict], groups: list[dict], args) -> dict:
    status = Counter(row["status"] for row in rows)
    modes = Counter(row["platform_mode"] for row in rows)
    coverage = _coverage(groups)
    candidates = _candidate_groups(groups)
    candidate_coverage = _coverage(candidates)
    available_rows = sum(bool(row["available"]) for row in rows)
    file_verified_groups = sum(group["usable_runs"] > 0 for group in groups)
    file_verified_candidates = sum(
        group["candidate"] and group["usable_runs"] > 0 for group in groups)
    payload = {
        "version": 2,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": args.source_label,
        "run_count": len(rows),
        "available_runs": available_rows,
        "resolved_group_count": len(groups),
        "candidate_group_count": len(candidates),
        "file_verified_group_count": file_verified_groups,
        "file_verified_candidate_group_count": file_verified_candidates,
        "file_verified_run_count": sum(group["usable_runs"] for group in groups),
        "metadata_ready_run_count": status.get("metadata_ready", 0),
        "status": dict(status),
        "modes": dict(modes),
        "coverage": {
            "tp": dict(coverage["tp"]),
            "hs": dict(coverage["hs"]),
            "directions": dict(coverage["directions"]),
            "modes": dict(coverage["modes"]),
            "multirun_groups": coverage["multirun_groups"],
            "config_conflicts": coverage["config_conflicts"],
        },
        "candidate_coverage": {
            "tp": dict(candidate_coverage["tp"]),
            "hs": dict(candidate_coverage["hs"]),
            "directions": dict(candidate_coverage["directions"]),
            "modes": dict(candidate_coverage["modes"]),
            "multirun_groups": candidate_coverage["multirun_groups"],
            "config_conflicts": candidate_coverage["config_conflicts"],
        },
        "groups": groups,
        "runs": rows,
    }

    json_path = Path(args.output_json)
    csv_path = Path(args.output_csv)
    groups_csv = Path(args.groups_csv)
    report_path = Path(args.report)
    for path in (json_path, csv_path, groups_csv, report_path):
        path.parent.mkdir(parents=True, exist_ok=True)

    json_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=True),
        encoding="utf-8")
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=RUN_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    with groups_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "group_id", "runs", "usable_runs", "tp_s", "hs_m",
                "directions", "speeds", "modes", "configs", "candidate",
            ],
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(groups)

    lines = [
        "# sim2wass 数据审计",
        "",
        f"生成时间：{payload['generated_at']}",
        "",
        "## 摘要",
        "",
        f"- 登记/发现 run：{len(rows)}",
        f"- 当前文件可访问：{available_rows}",
        f"- 可解析独立波浪组：{len(groups)}",
        f"- 核心域候选组（3–10 s，排除 smoke/calib）：{len(candidates)}",
        f"- 文件验证可用组：{file_verified_groups}",
        f"- 状态：{dict(status)}",
        f"- 平台模式：{dict(modes)}",
        f"- 多 run 波浪组：{coverage['multirun_groups']}",
        f"- 组内相机配置冲突：{coverage['config_conflicts']}",
        "",
        "## 海况覆盖",
        "",
        f"- 候选 Tp 分组：{dict(candidate_coverage['tp'])}",
        f"- 候选 Hs 分组：{dict(candidate_coverage['hs'])}",
        f"- 候选浪向：{dict(candidate_coverage['directions'])}",
        "",
        "## 独立波浪组",
        "",
        "| group | candidate | runs | usable | Tp | Hs | dirs | speeds | modes |",
        "|---|---|---:|---:|---:|---:|---|---|---|",
    ]
    for group in groups:
        lines.append(
            f"| {group['group_id']} | {group['candidate']} | "
            f"{group['runs']} | {group['usable_runs']} | "
            f"{group['tp_s']:.2f} | {group['hs_m']:.2f} | {group['directions']} | "
            f"{group['speeds']} | {group['modes']} |"
        )

    issues = []
    if len(candidates) < args.target_groups:
        issues.append(
            f"核心域候选组只有 {len(candidates)}，低于开发目标 {args.target_groups}。"
        )
    if file_verified_groups == 0:
        issues.append("尚无文件级验证通过的波浪组，不能直接开始扩量训练。")
    if coverage["config_conflicts"]:
        issues.append("存在同一波浪组内相机/观测配置不一致，禁止直接合并训练。")
    if not candidate_coverage["modes"].get("stationary"):
        issues.append("没有零速/固定平台组，无法分离平动、姿态和波浪可观测性。")
    if (
        not candidate_coverage["hs"].get("[2,2.5)")
        and not candidate_coverage["hs"].get("[2.5,3)")
    ):
        issues.append("没有实测 Hs >= 2 m 的独立组，目标 Hs 上界覆盖不足。")
    if not candidate_coverage["hs"].get("[0,0.5)"):
        issues.append("没有实测 Hs < 0.5 m 的独立组，目标 Hs 下界覆盖不足。")
    if available_rows == 0:
        issues.append("数据目录当前不可访问；本报告只能审计登记信息。")
    lines.extend(["", "## 阻塞项与下一步", ""])
    lines.extend(f"- {issue}" for issue in issues)
    lines.extend([
        "",
        "## 文件",
        "",
        f"- 完整审计：`{json_path}`",
        f"- run 清单：`{csv_path}`",
        f"- 波浪组清单：`{groups_csv}`",
    ])
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return payload


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="审计 sim2wass 波浪组、标签和覆盖")
    parser.add_argument("--runs", nargs="+", default=None,
                        help="run 目录或 glob；未指定 --registry-json 时扫描")
    parser.add_argument("--dataset-root",
                        default="/media/lyh/新加卷/sim2wass_datasets")
    parser.add_argument("--registry-json", default=None,
                        help="数据盘不可用时审计已有轻量登记表")
    parser.add_argument("--relabel", choices=["missing", "all", "none"],
                        default="missing",
                        help="用完整浮标记录重估标签；默认只补缺失标签")
    parser.add_argument("--write-labels", action="store_true",
                        help="把重估结果写回 truth/labels.json")
    parser.add_argument("--label-tolerance", type=float, default=0.25,
                        help="已有标签与重估标签的告警阈值，秒")
    parser.add_argument("--min-cycles", type=float, default=3.0,
                        help="完整记录至少包含的主波周期数")
    parser.add_argument("--target-groups", type=int, default=30)
    parser.add_argument("--hash-files", action="store_true")
    parser.add_argument("--output-json", default="reports/data_audit.json")
    parser.add_argument("--output-csv", default="reports/data_audit_runs.csv")
    parser.add_argument("--groups-csv", default="reports/data_audit_groups.csv")
    parser.add_argument("--report", default="reports/data_audit.md")
    args = parser.parse_args(argv)

    if args.registry_json:
        payload = _read_json(Path(args.registry_json))
        rows = [_row_from_registry(item, args) for item in payload.get("runs", [])]
        args.source_label = f"registry:{args.registry_json}"
    else:
        patterns = args.runs or [str(Path(args.dataset_root) / "*")]
        dirs = _discover(patterns)
        rows = []
        for index, run_dir in enumerate(dirs, start=1):
            row, _ = _row_from_directory(run_dir, args)
            rows.append(row)
            print(
                f"[{index}/{len(dirs)}] {run_dir.name}: {row['status']}"
                + (f" ({row['errors']})" if row["errors"] else "")
            )
        args.source_label = args.dataset_root if not args.runs else "run globs"

    groups = _group_rows(rows)
    payload = _write_outputs(rows, groups, args)
    print(
        f"审计完成：run {len(rows)}，独立组 {len(groups)}，"
        f"可访问 {payload['available_runs']}"
    )
    print(f"报告 -> {args.report}")
    return 0 if rows else 2


if __name__ == "__main__":
    raise SystemExit(main())
