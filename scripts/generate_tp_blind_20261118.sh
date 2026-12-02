#!/usr/bin/env bash
# Unseen-seed external validation batch for the frozen visual+heave candidate.
set -euo pipefail

ROOT=/home/lyh/sim2wass
OUT="${SIM2WASS_DATASET_ROOT:-/media/lyh/新加卷/sim2wass_datasets}"
TAG="${TAG:-tpblind}"
STAMP="${STAMP:-20261118_180000}"
SEED_BASE="${SEED_BASE:-22001}"
DRY_RUN="${DRY_RUN:-1}"
ONLY="${ONLY:-}"

SPECS=(
  "long10a|10|22001|1.6|0"
  "long10b|10|22002|2.4|-60"
  "long10c|10|22003|3.2|60"
  "long10d|10|22004|4.0|0"
  "long11a|11|22005|2.0|0"
  "long11b|11|22006|2.8|60"
  "long11c|11|22007|3.6|-60"
  "long11d|11|22008|4.4|0"
  "long11e|11|22009|2.4|-60"
  "long11f|11|22010|3.2|60"
  "long11g|11|22011|4.0|0"
  "long09b|9|22012|2.8|0"
  "ctrl04a|4|22013|1.6|0"
  "ctrl04b|4|22014|2.8|60"
  "ctrl05a|5|22015|1.6|-60"
  "ctrl05b|5|22016|2.8|0"
  "ctrl06a|6|22017|1.6|60"
  "ctrl06b|6|22018|2.8|-60"
  "ctrl07a|7|22019|1.6|0"
  "ctrl07b|7|22020|2.8|60"
)

[[ -d "$OUT" ]] || { echo "数据根目录不存在：$OUT" >&2; exit 1; }
test -w "$OUT" || { echo "数据根目录不可写：$OUT" >&2; exit 1; }

PY=/home/lyh/miniconda3/envs/sim2wass/bin/python
count=0
selected_count=0
for spec in "${SPECS[@]}"; do
  IFS='|' read -r name tp seed weight direction <<<"$spec"
  seed=$((SEED_BASE + seed - 22001))
  if [[ -n "$ONLY" && ",$ONLY," != *",$name,"* ]]; then
    continue
  fi
  selected_count=$((selected_count + 1))
  count=$((count + 1))
  group="${TAG}_${STAMP}_${name}"
  run="${TAG}_${name}_tp${tp}_w${weight}_d${direction}_s${seed}_u0p5_${STAMP}"
  echo "[$count] group=$group"
  echo "    run=$run"
  if [[ "$DRY_RUN" == "1" ]]; then
    continue
  fi
  if [[ -f "$OUT/$run/manifest.json" \
        && -f "$OUT/$run/truth/labels.json" \
        && -f "$OUT/$run/cache/temporal_cam0_s192_T60_S32_c00000.npy" ]]; then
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
  SIM2WASS_PITCH=20 \
  SIM2WASS_SPEED=0.5 \
  SIM2WASS_FRAMES=180 \
  SIM2WASS_WARMUP=30 \
  SIM2WASS_WRITE_CAM1=0 \
    "$ROOT/scripts/run_sim.sh"

  "$PY" "$ROOT/tools/build_dataset.py" "$OUT/$run"
  "$PY" - "$OUT/$run" "$group" <<'PY'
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

  "$PY" -m viat.cache_dataset \
    --runs "$OUT/$run" \
    --image-size 192 \
    --fit crop \
    --workers 1
  "$PY" -m viat.build_tp_feature_cache \
    --runs "$OUT/$run" \
    --image-size 192 \
    --sequence-length 60 \
    --stride 32 \
    --fit crop
done

echo "完成 $selected_count 个选定 run；DRY_RUN=$DRY_RUN；stamp=$STAMP"
