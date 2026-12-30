"""Build a categorized index for the reports/ directory."""

from __future__ import annotations

import csv
import datetime as dt
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports"

CURRENT_PREFIXES = (
    "tp_label_audit", "tp_window90", "tp_window_sweep", "tp_imu90",
    "tp_core_freeze", "tp_gate3", "wass_", "tp_vision_raw",
    "tp_visual_hp", "real_data_audit",
)

HISTORICAL_PREFIXES = (
    "tp_native", "tp_longwave", "tp_temporal", "tp_scale", "tp_context",
    "tp_observation", "tp_geometry", "tp_aperture", "tp_error",
    "tp_heave", "tp_imu", "tp_nonlinear", "tp_hybrid", "tp_group",
    "tp_external", "tp_version", "tp_pilot", "tp_soft", "tp_spectrum",
)

DATA_PREFIXES = ("data_audit", "dataset_registry", "imu_")
REVIEW_PREFIXES = ("meeting", "review_", "v2", "task_", "报告", "补充")


def category(name: str) -> str:
    if name.startswith(CURRENT_PREFIXES):
        return "current"
    if name.startswith(HISTORICAL_PREFIXES):
        return "historical_tp"
    if name.startswith(DATA_PREFIXES):
        return "data_imu"
    if name.startswith(REVIEW_PREFIXES):
        return "review"
    if name == "negative_results.md":
        return "negative"
    return "other"


def main() -> int:
    rows = []
    for path in sorted(REPORTS.iterdir()):
        if not path.is_file():
            continue
        stat = path.stat()
        rows.append({
            "file": path.name,
            "category": category(path.name),
            "size_kb": round(stat.st_size / 1024, 1),
            "mtime": dt.datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
        })
    csv_path = REPORTS / "report_index.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    counts = Counter(row["category"] for row in rows)
    current = [row for row in rows if row["category"] == "current"]
    current.sort(key=lambda row: row["mtime"], reverse=True)
    lines = [
        "# 报告索引",
        "",
        f"共 {len(rows)} 份报告；原始清单见 [report_index.csv](./report_index.csv)。",
        "",
        "## 分类",
        "",
        "| 类别 | 数量 |",
        "|---|---:|",
    ]
    for name, count in sorted(counts.items()):
        lines.append(f"| {name} | {count} |")
    lines += [
        "",
        "## 当前主线（优先阅读）",
        "",
    ]
    key = [
        ("仓库入口", "../README.md"),
        ("当前状态", "../PROJECT_STATE.md"),
        ("项目讲解", "../docs/PROJECT_GUIDE.md"),
        ("结果总表", "../docs/RESULTS.md"),
        ("模型清单", "../docs/MODELS.md"),
        ("数据清单", "../docs/DATASETS.md"),
        ("决策记录", "../docs/DECISIONS.md"),
    ]
    for label, link in key:
        lines.append(f"- [{label}]({link})")
    lines += ["", "## 最新 T030–T033 / Gate 3 / WASS 报告", ""]
    for row in current[:40]:
        lines.append(f"- `{row['file']}`（{row['mtime']}）")
    lines += [
        "",
        "## 历史材料",
        "",
        "`historical_tp`、`data_imu`、`review` 和 `other` 是历史或辅助材料。"
        "按文件名和 CSV 中的时间查找，不要把全部 507 份报告当成当前结论。",
        "",
        "## 负结果",
        "",
        "先读 [negative_results.md](./negative_results.md)。已经失败的路线不要重复，"
        "除非标签、数据、几何或真实数据发生实质变化。",
    ]
    (REPORTS / "INDEX.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"indexed {len(rows)} files: {csv_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
