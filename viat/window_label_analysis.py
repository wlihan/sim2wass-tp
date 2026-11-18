"""比较整段浮标 Tp 标签与短时间窗口内的 Tp 估计。"""

from __future__ import annotations

import argparse
import csv
import glob
import json
from pathlib import Path

import numpy as np

from . import metrics as M
from .array_truth import estimate_from_array
from .dataset import _stable_group_id


def _load_truth(run_dir: Path):
    labels = run_dir / "truth" / "labels.json"
    if labels.exists():
        row = json.loads(labels.read_text(encoding="utf-8"))
    else:
        from .array_truth import estimate_from_run
        row = estimate_from_run(run_dir)
    return float(row["tp_s"])


def _windows(heave, pos, dt, length, stride):
    vals = []
    for start in range(0, len(heave) - length + 1, stride):
        est = estimate_from_array(heave[start:start + length], pos, dt)
        vals.append((start, float(est["tp_s"])))
    return vals


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="整段 Tp 与窗口级 Tp 一致性分析")
    p.add_argument("--runs", nargs="+", required=True)
    p.add_argument("--sequence-lengths", nargs="+", type=int,
                   default=[50, 80, 100])
    p.add_argument("--stride", type=int, default=32)
    p.add_argument("--window-csv", default="")
    p.add_argument("--summary-csv", default="")
    args = p.parse_args(argv)

    dirs = sorted({d for pat in args.runs for d in glob.glob(pat)})
    all_windows, summaries = [], []
    for d in map(Path, dirs):
        params = json.loads((d / "params.json").read_text(encoding="utf-8")) \
            if (d / "params.json").exists() else {}
        bj = json.loads((d / "truth" / "buoy.json").read_text(encoding="utf-8"))
        heave = np.asarray(bj["heave_m"], dtype=np.float64)
        pos = np.asarray(bj["world_xz"], dtype=np.float64)
        dt = float(bj["dt_s"])
        label = _load_truth(d)
        group = str(params.get("SIM2WASS_GROUP_ID")
                    or _stable_group_id(params, d.name))
        speed = float(params.get("SIM2WASS_SPEED", float("nan")))
        direction = float(params.get("SIM2WASS_WIND_DIR", float("nan")))

        for length in args.sequence_lengths:
            vals = _windows(heave, pos, dt, length, args.stride)
            if not vals:
                continue
            pred = np.asarray([v for _, v in vals], dtype=float)
            for start, value in vals:
                all_windows.append([
                    d.name, group, speed, direction, dt, length, start,
                    label, value, value - label,
                ])
            summaries.append([
                d.name, group, speed, direction, length, len(vals),
                label, float(pred.mean()), float(np.median(pred)),
                float(pred.std()), M.mae(np.full_like(pred, label), pred),
                float(np.mean(np.abs(pred - label) <= 0.5)),
                float(np.mean(np.abs(pred - label) / max(label, 1e-8) <= 0.10)),
                float(label * label / (length * dt)),
            ])

    print("整体窗口一致性")
    print(f"{'T(s)':>6}{'N':>6}{'MAE':>9}{'±0.5s':>9}{'±10%':>9}{'窗口STD':>10}")
    for length in args.sequence_lengths:
        rows = [r for r in all_windows if r[5] == length]
        summary_rows = [r for r in summaries if r[4] == length]
        if not rows:
            continue
        err = np.asarray([r[9] for r in rows])
        truth = np.asarray([r[7] for r in rows])
        print(f"{length * 0.5:>6.0f}{len(rows):>6}{np.mean(np.abs(err)):>9.3f}"
              f"{np.mean(np.abs(err) <= 0.5) * 100:>8.0f}%"
              f"{np.mean(np.abs(err) / truth <= 0.10) * 100:>8.0f}%"
              f"{np.mean([r[9] for r in summary_rows]):>10.3f}")

    print("\n同组不同船速的窗口平均 Tp 离散度")
    for length in args.sequence_lengths:
        groups = {}
        for r in summaries:
            if r[4] == length:
                groups.setdefault(r[1], []).append(r[7])
        stds = [np.std(vals) for vals in groups.values() if len(vals) > 1]
        if stds:
            print(f"  {length * 0.5:>4.0f}s 窗口：mean std={np.mean(stds):.3f}s，"
                  f"max std={np.max(stds):.3f}s")

    if args.window_csv:
        out = Path(args.window_csv)
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["run", "group", "speed_mps", "wave_dir_deg", "dt_s",
                        "window_frames", "start_frame", "run_tp", "window_tp",
                        "error_s"])
            w.writerows(all_windows)
        print("windows ->", out)
    if args.summary_csv:
        out = Path(args.summary_csv)
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["run", "group", "speed_mps", "wave_dir_deg",
                        "window_frames", "n_windows", "run_tp", "mean_tp",
                        "median_tp", "std_tp", "mae_to_run", "within_0.5s",
                        "within_10pct", "approx_period_uncertainty_s"])
            w.writerows(summaries)
        print("summary ->", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
