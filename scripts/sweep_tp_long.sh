#!/usr/bin/env bash
# 生成独立的长周期 FFT 实现，用于检验 8-10 s 的泛化。
set -euo pipefail

ROOT=/home/lyh/sim2wass
set -a
# shellcheck disable=SC1091
source "$ROOT/configs/sim.env"
set +a

TP_LIST="${TP_LIST:-11 12}"
SEED_LIST="${SEED_LIST:-101 202}"
FRAMES="${FRAMES:-180}"
WAVE_WEIGHT="${WAVE_WEIGHT:-2.8}"
TAG="${TAG:-tp_long}"
STAMP="${STAMP:-$(date +%Y%m%d_%H%M%S)}"
OUT="${SIM2WASS_DATASET_ROOT:-$ROOT/datasets}"
DRY_RUN="${DRY_RUN:-0}"

count=$(( $(wc -w <<<"$TP_LIST") * $(wc -w <<<"$SEED_LIST") ))
echo "Tp long pilot：target Tp=[$TP_LIST]，seeds=[$SEED_LIST]，共 $count 个 run"

n=0
for tp in $TP_LIST; do
  for seed in $SEED_LIST; do
    n=$((n + 1))
    group="${TAG}_${STAMP}_tp${tp}_w${WAVE_WEIGHT}_seed${seed}"
    run="${TAG}_tp${tp}_w${WAVE_WEIGHT}_seed${seed}_${STAMP}"
    echo "[$n/$count] target Tp=$tp seed=$seed -> $run"
    if [[ "$DRY_RUN" == "1" ]]; then
      continue
    fi
    SIM2WASS_RUNNAME="$run" \
    SIM2WASS_GROUP_ID="$group" \
    SIM2WASS_TP="$tp" \
    SIM2WASS_SEED="$seed" \
    SIM2WASS_SPECTRUM_SIGMA=0.5 \
    SIM2WASS_WIND_SPEED=150 \
    SIM2WASS_WIND_DIR=0 \
    SIM2WASS_WAVE_WEIGHT="$WAVE_WEIGHT" \
    SIM2WASS_PITCH=20 \
    SIM2WASS_SPEED=0.5 \
    SIM2WASS_FRAMES="$FRAMES" \
    SIM2WASS_WRITE_CAM1=0 \
      "$ROOT/scripts/run_sim.sh"
  done
done

PY=/home/lyh/miniconda3/envs/sim2wass/bin/python
"$PY" - "$OUT" "$TAG" "$STAMP" <<'PY'
import json
import sys
from pathlib import Path

sys.path.insert(0, "/home/lyh/sim2wass")
from viat.array_truth import estimate_from_run

root, tag, stamp = sys.argv[1:]
for d in sorted(Path(root).glob(f"{tag}_*_{stamp}")):
    est = estimate_from_run(d)
    params = json.loads((d / "params.json").read_text(encoding="utf-8"))
    labels = {
        "hs_m": est["hs_m"],
        "tp_s": est["tp_s"],
        "direction_deg": float(params["SIM2WASS_WIND_DIR"]),
        "source": f"buoy array {d.name}",
        "sea_state_group_id": params["SIM2WASS_GROUP_ID"],
    }
    out = d / "truth" / "labels.json"
    out.write_text(json.dumps(labels, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"{d.name}: Hs={labels['hs_m']:.3f} Tp={labels['tp_s']:.3f}")
PY

echo "完成：$n 个长周期 run。"
