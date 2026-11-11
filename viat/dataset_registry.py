"""为大型外部数据集生成可提交到 Git 的轻量登记表。"""

from __future__ import annotations

import argparse
import csv
import glob
import hashlib
import json
from pathlib import Path


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _optional_hash(path: Path) -> str:
    return _sha256(path) if path.exists() else ""


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="生成 sim2wass 数据登记表")
    p.add_argument("--runs", nargs="+", default=None)
    p.add_argument("--root", default="/media/lyh/新加卷/sim2wass_datasets")
    p.add_argument("--output-json", default="reports/dataset_registry.json")
    p.add_argument("--output-csv", default="reports/dataset_registry.csv")
    args = p.parse_args(argv)

    patterns = args.runs or [str(Path(args.root) / "*")]
    dirs = sorted({
        Path(d) for pat in patterns for d in glob.glob(pat)
        if (Path(d) / "manifest.json").exists()
    })
    rows = []
    for d in dirs:
        manifest = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
        params_path = d / "params.json"
        labels_path = d / "truth" / "labels.json"
        params = json.loads(params_path.read_text(encoding="utf-8")) \
            if params_path.exists() else {}
        labels = json.loads(labels_path.read_text(encoding="utf-8")) \
            if labels_path.exists() else {}
        cam = d / "input" / "cam0"
        images = sorted(cam.glob("*.png"))
        image_bytes = sum(fp.stat().st_size for fp in images)
        metadata = {
            "name": d.name,
            "path": str(d),
            "group_id": params.get("SIM2WASS_GROUP_ID", ""),
            "tp_s": labels.get("tp_s"),
            "hs_m": labels.get("hs_m"),
            "wave_dir_deg": params.get("SIM2WASS_WIND_DIR"),
            "speed_mps": params.get("SIM2WASS_SPEED"),
            "dt_s": manifest.get("dt_s"),
            "frames_manifest": manifest.get("frame_count"),
            "frames_cam0": len(images),
            "image_bytes": image_bytes,
            "manifest_sha256": _sha256(d / "manifest.json"),
            "params_sha256": _optional_hash(params_path),
            "labels_sha256": _optional_hash(labels_path),
            "buoy_sha256": _optional_hash(d / "truth" / "buoy.json"),
            "grid_sha256": _optional_hash(d / "truth" / "Z_meters.bin"),
        }
        rows.append(metadata)

    payload = {
        "version": 1,
        "run_count": len(rows),
        "runs": rows,
    }
    json_path = Path(args.output_json)
    csv_path = Path(args.output_csv)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(
            fh, fieldnames=list(rows[0]) if rows else ["name"],
            lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"登记 {len(rows)} 个 run -> {json_path} / {csv_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
