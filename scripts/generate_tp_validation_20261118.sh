#!/usr/bin/env bash
# Independent Tp validation batch. Generate one run per independent wave group.
set -euo pipefail

ROOT=/home/lyh/sim2wass
OUT="${SIM2WASS_DATASET_ROOT:-/media/lyh/新加卷/sim2wass_datasets}"
TAG="${TAG:-tpval20}"
STAMP="${STAMP:-20261118_130000}"
PITCH="${PITCH:-20}"
DRY_RUN="${DRY_RUN:-1}"
ONLY="${ONLY:-}"

SPECS=(
  "long10a|10|10101|1.6|0"
  "long10b|10|10102|2.4|-60"
  "long10c|10|10103|3.2|60"
  "long10d|10|10104|4.0|0"
  "long11a|11|11101|2.0|0"
  "long11b|11|11102|2.8|60"
  "long11c|11|11103|3.6|-60"
  "long11d|11|11104|4.4|0"
  "long11e|11|11105|2.4|-60"
  "long11f|11|11106|3.2|60"
  "long11g|11|11107|4.0|0"
  "long09b|9|9102|2.8|0"
  "ctrl04a|4|4101|1.6|0"
  "ctrl04b|4|4102|2.8|60"
  "ctrl05a|5|5101|1.6|-60"
  "ctrl05b|5|5102|2.8|0"
  "ctrl06a|6|6101|1.6|60"
  "ctrl06b|6|6102|2.8|-60"
  "ctrl07a|7|7101|1.6|0"
  "ctrl07b|7|7102|2.8|60"
)

[[ -d "$OUT" ]] || { echo "数据根目录不存在：$OUT" >&2; exit 1; }
test -w "$OUT" || { echo "数据根目录不可写：$OUT" >&2; exit 1; }

py=/home/lyh/miniconda3/envs/sim2wass/bin/python
count=0
for spec in "${SPECS[@]}"; do
  IFS='|' read -r name tp seed weight direction <<<"$spec"
  if [[ -n "$ONLY" && "$name" != "$ONLY" ]]; then
    continue
  fi
  count=$((count + 1))
  group="${TAG}_${STAMP}_${name}"
  run="${TAG}_${name}_tp${tp}_w${weight}_d${direction}_s${seed}_u0p5_${STAMP}"
  echo "[$count] group=$group"
  echo "    run=$run"
  if [[ "$DRY_RUN" == "1" ]]; then
    continue
  fi
  if [[ -f "$OUT/$run/manifest.json" \
        && -f "$OUT/$run/truth/buoy.json" \
        && -f "$OUT/$run/truth/labels.json" ]]; then
    echo "    已存在，跳过"
    continue
  fi
  SIM2WASS_DATASET_ROOT="$OUT" \
  SIM2WASS_RUNNAME="$run" \
  SIM2WASS_GROUP_ID="$group" \
  SIM2WASS_TP="$tp" \
  SIM2WASS_SEED="$seed" \
  SIM2WASS_SPECTRUM_SIGMA=0.5 \
  SIM2WASS_WIND_SPEED=150 \
  SIM2WASS_WIND_DIR="$direction" \
  SIM2WASS_WAVE_WEIGHT="$weight" \
  SIM2WASS_CAMY=7.5 \
  SIM2WASS_CAMZ=3.0 \
    SIM2WASS_PITCH="$PITCH" \
  SIM2WASS_SPEED=0.5 \
  SIM2WASS_FRAMES=180 \
  SIM2WASS_WARMUP=30 \
  SIM2WASS_WRITE_CAM1=0 \
    "$ROOT/scripts/run_sim.sh"

  "$py" "$ROOT/tools/build_dataset.py" "$OUT/$run"
  "$py" - "$OUT/$run" "$group" <<'PY'
import json
import sys
from pathlib import Path

sys.path.insert(0, "/home/lyh/sim2wass")
from viat.array_truth import estimate_from_run

run = Path(sys.argv[1])
group = sys.argv[2]
estimate = estimate_from_run(run)
params = json.loads((run / "params.json").read_text(encoding="utf-8"))
payload = {
    "hs_m": estimate["hs_m"],
    "tp_s": estimate["tp_s"],
    "direction_deg": float(params["SIM2WASS_WIND_DIR"]),
    "source": f"reference sea state {run.name}",
    "sea_state_group_id": group,
}
target = run / "truth" / "labels.json"
target.write_text(
    json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
print(f"labels -> {target}: Hs={estimate['hs_m']:.3f}, Tp={estimate['tp_s']:.3f}")
PY

  "$py" -m viat.cache_dataset \
    --runs "$OUT/$run" \
    --image-size 192 \
    --fit crop \
    --workers 1
done

echo "完成 $count 个 run；DRY_RUN=$DRY_RUN"
