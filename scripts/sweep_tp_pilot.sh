#!/usr/bin/env bash
# Tp 小规模动态观测集：2 Tp × 3 相对浪向 × 3 船速 = 18 run。
# 同组 run 共用 SIM2WASS_GROUP_ID，训练时整组进入同一折。
#
# 用法：
#   ./scripts/sweep_tp_pilot.sh
#   DRY_RUN=1 ./scripts/sweep_tp_pilot.sh
#   SMOKE=1 ./scripts/sweep_tp_pilot.sh
set -euo pipefail

ROOT=/home/lyh/sim2wass
set -a
# shellcheck disable=SC1091
source "$ROOT/configs/sim.env"
set +a

TP_LIST="${TP_LIST:-4 9}"
DIR_LIST="${DIR_LIST:-0 90 180}"
SPEED_LIST="${SPEED_LIST:-0.5 3 6}"
WAVE_WEIGHT="${WAVE_WEIGHT:-2.8}"
FRAMES="${FRAMES:-180}"
TAG="${TAG:-tp_pilot}"
STAMP="${STAMP:-$(date +%Y%m%d_%H%M%S)}"
OUT="${SIM2WASS_DATASET_ROOT:-$ROOT/datasets}"
DRY_RUN="${DRY_RUN:-0}"

if [[ "${SMOKE:-0}" == "1" ]]; then
  TP_LIST="4"
  DIR_LIST="0"
  SPEED_LIST="0.5"
  FRAMES="180"
  TAG="tp_pilot_smoke"
fi

count=$(( $(wc -w <<<"$TP_LIST") * $(wc -w <<<"$DIR_LIST") * $(wc -w <<<"$SPEED_LIST") ))
echo "Tp pilot：Tp=[$TP_LIST] dir=[$DIR_LIST] speed=[$SPEED_LIST]"
echo "重量=$WAVE_WEIGHT，帧数=$FRAMES，共 $count 个 run，输出 $OUT/${TAG}_*_${STAMP}"

write_group_labels() {
  local ref_run="$1"
  local group="$2"
  local py=/home/lyh/miniconda3/envs/sim2wass/bin/python
  "$py" - "$OUT/$ref_run" "$OUT" "$TAG" "$STAMP" "$group" <<'PY'
import json
import sys
from pathlib import Path

sys.path.insert(0, "/home/lyh/sim2wass")
from viat.array_truth import estimate_from_run

ref = Path(sys.argv[1])
out, tag, stamp, group = sys.argv[2:]
est = estimate_from_run(ref)
params = json.loads((ref / "params.json").read_text(encoding="utf-8"))
labels = {
    "hs_m": est["hs_m"],
    "tp_s": est["tp_s"],
    "direction_deg": float(params["SIM2WASS_WIND_DIR"]),
    "source": f"reference sea state {ref.name}",
    "sea_state_group_id": group,
}
for d in sorted(Path(out).glob(f"{tag}_tp*_d*_u*_{stamp}")):
    p = d / "params.json"
    if not p.exists():
        continue
    row = json.loads(p.read_text(encoding="utf-8"))
    if row.get("SIM2WASS_GROUP_ID") != group:
        continue
    target = d / "truth" / "labels.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(labels, indent=2, ensure_ascii=False), encoding="utf-8")
    print("reference labels ->", target)
PY
}

n=0
for tp in $TP_LIST; do
  for d in $DIR_LIST; do
    group="${TAG}_${STAMP}_tp${tp}_w${WAVE_WEIGHT}_d${d}"
    ref_run=""
    for speed in $SPEED_LIST; do
      n=$((n + 1))
      run="${TAG}_tp${tp}_d${d}_u${speed}_${STAMP}"
      [[ -z "$ref_run" ]] && ref_run="$run"
      echo "[$n/$count] Tp=$tp dir=$d speed=$speed -> $run"
      if [[ "$DRY_RUN" == "1" ]]; then
        continue
      fi
      SIM2WASS_RUNNAME="$run" \
      SIM2WASS_GROUP_ID="$group" \
      SIM2WASS_TP="$tp" \
      SIM2WASS_SPECTRUM_SIGMA=0.5 \
      SIM2WASS_WIND_SPEED=150 \
      SIM2WASS_WIND_DIR="$d" \
      SIM2WASS_WAVE_WEIGHT="$WAVE_WEIGHT" \
      SIM2WASS_PITCH=20 \
      SIM2WASS_SPEED="$speed" \
      SIM2WASS_FRAMES="$FRAMES" \
      SIM2WASS_WRITE_CAM1=0 \
        "$ROOT/scripts/run_sim.sh"
    done
    if [[ "$DRY_RUN" != "1" ]]; then
      write_group_labels "$ref_run" "$group"
    fi
  done
done

echo "完成：$n 个 run。"
echo "随后建立缓存："
echo "  ~/miniconda3/envs/sim2wass/bin/python -m viat.cache_dataset \\"
echo "    --runs '$OUT/${TAG}_*_${STAMP}' --image-size 192 --workers 4"
