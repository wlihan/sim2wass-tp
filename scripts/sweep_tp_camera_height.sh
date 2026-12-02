#!/usr/bin/env bash
# Matched camera-height observability test.
#
# Six wave seeds spanning short to long Tp are rendered at 3 m and 15 m camera
# heights. Existing 7.5 m runs provide the third height. Camera height changes
# only the observation; all heights in one group share the same wave seed.
set -euo pipefail

ROOT=/home/lyh/sim2wass
set -a
# shellcheck disable=SC1091
source "$ROOT/configs/sim.env"
set +a

HEIGHTS="${HEIGHTS:-3 15}"
FRAMES="${FRAMES:-180}"
TAG="${TAG:-tp_height}"
STAMP="${STAMP:-$(date +%Y%m%d_%H%M%S)}"
OUT="${SIM2WASS_DATASET_ROOT:-$ROOT/datasets}"
SKIP_EXISTING="${SKIP_EXISTING:-1}"
ONLY="${ONLY:-}"

# name|nominal Tp|seed|weight|direction
SPECS=(
  "shorta|3|813|1.6|-60"
  "shortb|4|734|1.6|0"
  "mida|6|0|2.8|0"
  "longa|11|807|2.8|0"
  "longb|11|802|2.8|60"
  "longc|11|805|2.8|60"
)

count=$(( ${#SPECS[@]} * $(wc -w <<<"$HEIGHTS") ))
echo "Camera-height test：heights=[$HEIGHTS]，$count runs"

n=0
for spec in "${SPECS[@]}"; do
  IFS='|' read -r name tp seed weight direction <<<"$spec"
  [[ -n "$ONLY" && "$name" != "$ONLY" ]] && continue
  group="${TAG}_${STAMP}_${name}"
  for height in $HEIGHTS; do
    n=$((n + 1))
    run="${TAG}_${name}_tp${tp}_w${weight}_d${direction}_s${seed}_h${height}_${STAMP}"
    echo "[$n/$count] $run"
    if [[ "$SKIP_EXISTING" == "1" \
          && -f "$OUT/$run/manifest.json" \
          && -f "$OUT/$run/truth/buoy.json" \
          && -n "$(find "$OUT/$run/input/cam0" -maxdepth 1 -name '*.png' -print -quit 2>/dev/null)" ]]; then
      echo "  已存在，跳过"
      continue
    fi
    SIM2WASS_RUNNAME="$run" \
    SIM2WASS_GROUP_ID="$group" \
    SIM2WASS_TP="$tp" \
    SIM2WASS_SEED="$seed" \
    SIM2WASS_SPECTRUM_SIGMA=0.5 \
    SIM2WASS_WIND_SPEED=150 \
    SIM2WASS_WIND_DIR="$direction" \
    SIM2WASS_WAVE_WEIGHT="$weight" \
    SIM2WASS_CAMY="$height" \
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

root = Path(sys.argv[1])
tag, stamp = sys.argv[2:]
groups = {}
for run in sorted(root.glob(f"{tag}_*_{stamp}")):
    params_path = run / "params.json"
    if params_path.exists():
        params = json.loads(params_path.read_text(encoding="utf-8"))
        if params.get("SIM2WASS_GROUP_ID"):
            groups.setdefault(params["SIM2WASS_GROUP_ID"], []).append(run)

for group, runs in sorted(groups.items()):
    reference = min(
        runs,
        key=lambda path: float(json.loads(
            (path / "params.json").read_text(encoding="utf-8")
        )["SIM2WASS_CAMY"]),
    )
    estimate = estimate_from_run(reference)
    params = json.loads((reference / "params.json").read_text(encoding="utf-8"))
    payload = {
        "hs_m": estimate["hs_m"],
        "tp_s": estimate["tp_s"],
        "direction_deg": float(params["SIM2WASS_WIND_DIR"]),
        "source": f"reference sea state {reference.name}",
        "sea_state_group_id": group,
    }
    for run in runs:
        target = run / "truth" / "labels.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"{group}: Hs={payload['hs_m']:.3f} Tp={payload['tp_s']:.3f}")
PY

echo "完成：$n 个 run。"
