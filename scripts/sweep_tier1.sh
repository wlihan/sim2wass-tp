#!/usr/bin/env bash
# Tier 1：3 Tp × 3 Hs × 3 波向 = 27 个海况（300 帧，主数据集）
#        + 船速研究集：固定 Tp=6/Hs~1.4/波向0，扫 0.5/1/3/6 m/s（120 帧）
#
# 用法：
#   ./scripts/sweep_tier1.sh
#   TP_LIST="5 6 7" W_LIST="0.17 0.3 0.45" DIR_LIST="-60 0 60" ./scripts/sweep_tier1.sh
set -euo pipefail

ROOT=/home/lyh/sim2wass
set -a
# shellcheck disable=SC1091
source "$ROOT/configs/sim.env"
set +a

TP_LIST="${TP_LIST:-5 6 7}"
W_LIST="${W_LIST:-1.6 2.8 4.4}"
W_REF="${W_REF:-2.8}"
DIR_LIST="${DIR_LIST:--60 0 60}"
FRAMES="${FRAMES:-300}"
TAG="${TAG:-tier1}"
STAMP=$(date +%Y%m%d_%H%M%S)
OUT="${SIM2WASS_DATASET_ROOT:-$ROOT/datasets}"

echo "Tier 1"
echo "  Tp=$TP_LIST  W=$W_LIST  Dir=$DIR_LIST"
echo "  主集 $FRAMES 帧；船速研究 120 帧"
echo "  输出 ${OUT}/${TAG}_*_${STAMP}"
echo

REF_RUN=""
n=0
for tp in $TP_LIST; do
  for w in $W_LIST; do
    for d in $DIR_LIST; do
      n=$((n+1))
      run="${TAG}_tp${tp}_w${w}_d${d}_${STAMP}"
      [[ "$tp" == "6" && "$w" == "$W_REF" && "$d" == "0" ]] && REF_RUN="$run"
      echo "[$n/31] Tp=${tp}s W=${w} Dir=${d}° -> $run"
      SIM2WASS_RUNNAME="$run" \
      SIM2WASS_TP="$tp" SIM2WASS_SPECTRUM_SIGMA=0.5 \
      SIM2WASS_WIND_SPEED=150 SIM2WASS_WIND_DIR="$d" \
      SIM2WASS_WAVE_WEIGHT="$w" \
      SIM2WASS_PITCH=20 SIM2WASS_SPEED=0.5 \
      SIM2WASS_FRAMES="$FRAMES" SIM2WASS_WRITE_CAM1=0 \
        "$ROOT/scripts/run_sim.sh"
    done
  done
done

# ---- 船速研究集：海况固定，只改船速 ----
# 高速时船会很快开过浮标阵列、可能飘出 Crest 查询域，所以只用 120 帧；
# 标签统一复用同一海况的参考 run（海况本身不随船速变化）。
for v in 0.5 1 3 6; do
  n=$((n+1))
  run="${TAG}_speed${v}_${STAMP}"
  echo "[$n/31] 船速研究 v=${v} m/s -> $run"
  SIM2WASS_RUNNAME="$run" \
  SIM2WASS_TP=6 SIM2WASS_SPECTRUM_SIGMA=0.5 \
  SIM2WASS_WIND_SPEED=150 SIM2WASS_WIND_DIR=0 \
  SIM2WASS_WAVE_WEIGHT="$W_REF" \
  SIM2WASS_PITCH=20 SIM2WASS_SPEED="$v" \
  SIM2WASS_FRAMES=120 SIM2WASS_WRITE_CAM1=0 \
    "$ROOT/scripts/run_sim.sh"
done

# ---- 给船速研究集写参考标签 ----
if [[ -n "$REF_RUN" ]]; then
  PY=/home/lyh/miniconda3/envs/sim2wass/bin/python
  "$PY" - "$OUT/$REF_RUN" "$OUT" "$TAG" "$STAMP" <<'PY'
import json, sys
from pathlib import Path
sys.path.insert(0, "/home/lyh/sim2wass")
from viat.array_truth import estimate_from_run

ref = Path(sys.argv[1]); out = Path(sys.argv[2]); tag = sys.argv[3]; stamp = sys.argv[4]
est = estimate_from_run(ref)
labels = {
    "hs_m": est["hs_m"], "tp_s": est["tp_s"], "direction_deg": 0.0,
    "source": f"reference sea state {ref.name}",
}
for d in sorted(out.glob(f"{tag}_speed*_{stamp}")):
    p = d / "truth" / "labels.json"
    p.write_text(json.dumps(labels, indent=2, ensure_ascii=False), encoding="utf-8")
    print("labels ->", p)
PY
fi

echo
echo "Tier 1 完成：$n 个 run（27 主 + 4 速度）"
