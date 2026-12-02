#!/usr/bin/env bash
# T028 geometry-only camera height/pitch sweep.
set -euo pipefail

ROOT=/home/lyh/sim2wass
OUT="${SIM2WASS_DATASET_ROOT:-/media/lyh/新加卷/sim2wass_datasets}"
TAG="${TAG:-geometry_sweep}"
STAMP="${STAMP:-20261202_150000}"
DRY_RUN="${DRY_RUN:-1}"
ONLY="${ONLY:-}"

SPECS=(
  "cam10_pitch10|10|10"
  "cam10_pitch15|10|15"
  "cam10_pitch20|10|20"
  "cam12_pitch10|12|10"
  "cam12_pitch15|12|15"
  "cam12_pitch20|12|20"
  "cam15_pitch10|15|10"
  "cam15_pitch15|15|15"
  "cam15_pitch20|15|20"
)

[[ -d "$OUT" ]] || { echo "数据根目录不存在：$OUT" >&2; exit 1; }
test -w "$OUT" || { echo "数据根目录不可写：$OUT" >&2; exit 1; }

selected_count=0
for spec in "${SPECS[@]}"; do
  IFS='|' read -r name cam_y pitch <<<"$spec"
  if [[ -n "$ONLY" && ",$ONLY," != *",$name,"* ]]; then
    continue
  fi
  selected_count=$((selected_count + 1))
  run="${TAG}_${name}_tp9_w2p8_d0_s5000_u0p0_${STAMP}"
  echo "run=$run  camY=$cam_y  pitch=$pitch"
  if [[ "$DRY_RUN" == "1" ]]; then
    continue
  fi
  if [[ -f "$OUT/$run/metadata/poses.json" && -f "$OUT/$run/params.json" ]]; then
    echo "已存在，跳过"
    continue
  fi

  SIM2WASS_DATASET_ROOT="$OUT" \
  SIM2WASS_RUNNAME="$run" \
  SIM2WASS_GROUP_ID="${TAG}_${STAMP}_${name}" \
  SIM2WASS_TP=9 \
  SIM2WASS_SPECTRUM_SIGMA=0.5 \
  SIM2WASS_WIND_SPEED=150 \
  SIM2WASS_WIND_DIR=0 \
  SIM2WASS_WAVE_WEIGHT=2.8 \
  SIM2WASS_SEED=5000 \
  SIM2WASS_CAMY="$cam_y" \
  SIM2WASS_CAMZ=3.0 \
  SIM2WASS_PITCH="$pitch" \
  SIM2WASS_SPEED=0 \
  SIM2WASS_FRAMES=60 \
  SIM2WASS_DT=0.5 \
  SIM2WASS_WARMUP=30 \
  SIM2WASS_WRITE_CAM1=0 \
  SIM2WASS_BUILD_TIMEOUT=600 \
  SIM2WASS_RECORD_TIMEOUT=1800 \
    "$ROOT/scripts/run_sim.sh"

  [[ -f "$OUT/$run/metadata/poses.json" ]] || {
    echo "缺少 poses.json：$OUT/$run" >&2
    exit 1
  }
done

echo "完成 $selected_count 个 T028 几何 run；DRY_RUN=$DRY_RUN；stamp=$STAMP"
