#!/usr/bin/env bash
# T025 independent native-IMU blind batch for the frozen T024 long-wave model.
set -euo pipefail

ROOT=/home/lyh/sim2wass
OUT="${SIM2WASS_DATASET_ROOT:-/media/lyh/新加卷/sim2wass_datasets}"
TAG="${TAG:-tplongwave_blind}"
STAMP="${STAMP:-20261130_160000}"
DRY_RUN="${DRY_RUN:-1}"
ONLY="${ONLY:-}"

SPECS=(
  "ctrl04a|4|34001|1.6|0"
  "ctrl04b|4|34002|2.8|60"
  "ctrl05a|5|34003|1.6|-60"
  "ctrl05b|5|34004|2.4|0"
  "ctrl06a|6|34005|2.0|60"
  "ctrl06b|6|34006|2.8|-60"
  "ctrl07a|7|34007|1.6|0"
  "long08a|8|34008|2.8|60"
  "long09a|9|34009|2.4|0"
  "long09b|9|34010|2.8|-60"
  "long09c|9|34011|3.2|0"
  "long10a|10|34012|1.6|60"
  "long10b|10|34013|2.4|-60"
  "long10c|10|34014|3.2|0"
  "long09d|9|34015|2.0|60"
  "long09e|9|34016|2.6|-60"
  "long09f|9|34017|3.0|0"
  "long10d|10|34018|2.0|-60"
)

[[ -d "$OUT" ]] || { echo "数据根目录不存在：$OUT" >&2; exit 1; }
test -w "$OUT" || { echo "数据根目录不可写：$OUT" >&2; exit 1; }

PY=/home/lyh/miniconda3/envs/sim2wass/bin/python
selected_count=0
for spec in "${SPECS[@]}"; do
  IFS='|' read -r name tp seed weight direction <<<"$spec"
  if [[ -n "$ONLY" && ",$ONLY," != *",$name,"* ]]; then
    continue
  fi
  selected_count=$((selected_count + 1))
  group="${TAG}_${STAMP}_${name}"
  run="${TAG}_${name}_tp${tp}_w${weight}_d${direction}_s${seed}_u0p5_${STAMP}"
  echo "group=$group"
  echo "run=$run"
  if [[ "$DRY_RUN" == "1" ]]; then
    continue
  fi
  if [[ -f "$OUT/$run/manifest.json" \
        && -f "$OUT/$run/metadata/imu.json" \
        && -f "$OUT/$run/truth/labels.json" \
        && -f "$OUT/$run/cache/temporal_cam0_s192_T60_S32_c00000.npy" ]]; then
    echo "已存在，跳过"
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
  SIM2WASS_BUILD_TIMEOUT=600 \
  SIM2WASS_RECORD_TIMEOUT=1800 \
    "$ROOT/scripts/run_sim.sh"

  [[ -f "$OUT/$run/metadata/imu.json" ]] || {
    echo "缺少 metadata/imu.json：$OUT/$run" >&2
    exit 1
  }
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
(run / "truth" / "labels.json").write_text(
    json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
print(
    f"labels -> {run / 'truth' / 'labels.json'}: "
    f"Hs={estimate['hs_m']:.3f}, Tp={estimate['tp_s']:.3f}")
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
  "$PY" -m viat.imu_io \
    --run "$OUT/$run" \
    --output-json "reports/imu_longwave_blind_${name}_20261130.json" \
    --output-report "reports/imu_longwave_blind_${name}_20261130.md" >/dev/null
  echo "native IMU audit: PASS"
done

echo "完成 $selected_count 个 T025 run；DRY_RUN=$DRY_RUN；stamp=$STAMP"
