#!/usr/bin/env bash
# Tier 0：小规模验证（默认 2 Tp × 2 Hs × 3 波向 = 12 个海况）
#
# 目的：确认完整链路——三分支输出、浮标阵列反演波向、船速输入、真值合理性。
# 不改分辨率/俯角/船速等基础设置，只扫三个实验因子。
#
# 用法：
#   ./scripts/sweep_tier0.sh
#   TP_LIST="5 6 7" W_LIST="0.17 0.3 0.45" DIR_LIST="-60 0 60" ./scripts/sweep_tier0.sh
set -euo pipefail

ROOT=/home/lyh/sim2wass
TP_LIST="${TP_LIST:-5 7}"
W_LIST="${W_LIST:-0.17 0.45}"
DIR_LIST="${DIR_LIST:--60 0 60}"
FRAMES="${FRAMES:-200}"
TAG="${TAG:-tier0}"
STAMP=$(date +%Y%m%d_%H%M%S)

echo "Tier 0 扫描"
echo "  Tp      : $TP_LIST"
echo "  Hs权重  : $W_LIST"
echo "  波向    : $DIR_LIST"
echo "  帧数    : $FRAMES"
echo "  输出    : ${SIM2WASS_DATASET_ROOT:-$ROOT/datasets}"
echo

n=0
for tp in $TP_LIST; do
  for w in $W_LIST; do
    for d in $DIR_LIST; do
      n=$((n+1))
      run="${TAG}_tp${tp}_w${w}_d${d}_${STAMP}"
      echo "───────────────────────────────────────────────"
      echo "[$n] Tp=${tp}s  weight=${w}  dir=${d}°  -> ${run}"
      SIM2WASS_RUNNAME="$run" \
      SIM2WASS_TP="$tp" \
      SIM2WASS_SPECTRUM_SIGMA=0.5 \
      SIM2WASS_WIND_SPEED=150 \
      SIM2WASS_WIND_DIR="$d" \
      SIM2WASS_WAVE_WEIGHT="$w" \
      SIM2WASS_PITCH=20 \
      SIM2WASS_SPEED=0.5 \
      SIM2WASS_FRAMES="$FRAMES" \
      SIM2WASS_WRITE_CAM1=0 \
        "$ROOT/scripts/run_sim.sh"
    done
  done
done

echo "───────────────────────────────────────────────"
echo "Tier 0 完成，共 $n 个海况。"
