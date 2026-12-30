#!/usr/bin/env bash
# Targeted Tp=10/11 training data for V2 (new seeds, not Gate 3).
set -euo pipefail

ROOT=/home/lyh/sim2wass
OUT="${SIM2WASS_DATASET_ROOT:-/home/lyh/sim2wass_targeted_20261212}"
TAG="${TAG:-tptarget_20261212}"
STAMP="${STAMP:-20261212_100000}"
DRY_RUN="${DRY_RUN:-1}"
ONLY="${ONLY:-}"
AUDIT_IMU="${AUDIT_IMU:-1}"

SPECS=(
  "t01|10|38001|1.6|-60|0.5"
  "t02|10|38002|2.4|0|1.0"
  "t03|10|38003|3.2|60|0.5"
  "t04|10|38004|4.0|0|0.5"
  "t05|10|38005|2.0|-60|1.0"
  "t06|10|38006|2.8|60|0.5"
  "t07|11|38007|1.6|60|0.5"
  "t08|11|38008|2.4|-60|1.0"
  "t09|11|38009|3.2|0|0.5"
  "t10|11|38010|4.0|60|0.5"
  "t11|11|38011|2.0|-60|0.5"
  "t12|11|38012|2.8|0|1.0"
)

mkdir -p "$OUT" "$ROOT/reports"
SIM_PROJECT="${SIM2WASS_SIM_PROJECT:-}"
if [[ -z "$SIM_PROJECT" ]]; then
  echo "必须设置 SIM2WASS_SIM_PROJECT 指向干净仿真 worktree。" >&2
  exit 1
fi
[[ -d "$SIM_PROJECT" ]] || { echo "干净工程不存在：$SIM_PROJECT" >&2; exit 1; }
SIM_CLONE="$(cd "$SIM_PROJECT/.." && pwd)"
UNEXPECTED="$(git -C "$SIM_CLONE" status --porcelain -- sim thirdparty/wass 2>/dev/null \
  | grep -vE 'PaperBSpectrum\.asset|PaperB\.unity' || true)"
if [[ -n "$UNEXPECTED" ]]; then
  echo "拒绝运行：$SIM_CLONE 有非预期改动。" >&2
  echo "$UNEXPECTED" >&2
  exit 1
fi

PY=/home/lyh/miniconda3/envs/sim2wass/bin/python
SPECS_CSV="$ROOT/reports/tptarget_20261212_specs.csv"
printf 'group,tp,seed,weight,direction,speed,run\n' > "$SPECS_CSV"
selected=0
for spec in "${SPECS[@]}"; do
  IFS='|' read -r name tp seed weight direction speed <<<"$spec"
  if [[ -n "$ONLY" && ",$ONLY," != *",$name,"* ]]; then continue; fi
  selected=$((selected + 1))
  group="${TAG}_${name}"
  run="${TAG}_${name}_tp${tp}_w${weight}_d${direction}_s${seed}_u${speed}_${STAMP}"
  printf '%s,%s,%s,%s,%s,%s,%s\n' "$group" "$tp" "$seed" "$weight" "$direction" "$speed" "$run" >> "$SPECS_CSV"
  echo "group=$group run=$run"
  [[ "$DRY_RUN" == "1" ]] && continue
  if [[ -f "$OUT/$run/manifest.json" \
        && -f "$OUT/$run/metadata/poses.json" \
        && -f "$OUT/$run/truth/labels.json" \
        && -f "$OUT/$run/cache/cam0_s192_crop_c00000.npy" ]]; then
    echo "已存在，跳过"
    continue
  fi

  SIM2WASS_SIM_PROJECT="$SIM_PROJECT" \
  SIM2WASS_DATASET_ROOT="$OUT" \
  SIM2WASS_RUNNAME="$run" \
  SIM2WASS_GROUP_ID="$group" \
  SIM2WASS_TP="$tp" \
  SIM2WASS_SEED="$seed" \
  SIM2WASS_WAVE_WEIGHT="$weight" \
  SIM2WASS_SPECTRUM_SIGMA=0.5 \
  SIM2WASS_WIND_SPEED=150 \
  SIM2WASS_WIND_DIR="$direction" \
  SIM2WASS_CAMY=7.5 SIM2WASS_CAMZ=3.0 SIM2WASS_PITCH=20 \
  SIM2WASS_SPEED="$speed" \
  SIM2WASS_FRAMES=180 SIM2WASS_WARMUP=30 SIM2WASS_WRITE_CAM1=0 \
  SIM2WASS_BUILD_TIMEOUT=900 SIM2WASS_RECORD_TIMEOUT=1800 \
    "$ROOT/scripts/run_sim.sh"

  "$PY" "$ROOT/tools/build_dataset.py" "$OUT/$run"
  "$PY" - "$OUT/$run" "$group" <<'PY'
import json, sys
from pathlib import Path
sys.path.insert(0, "/home/lyh/sim2wass")
from viat.array_truth import estimate_from_run
run, group = Path(sys.argv[1]), sys.argv[2]
estimate = estimate_from_run(run)
params = json.loads((run / "params.json").read_text())
(run / "truth" / "labels.json").write_text(json.dumps({
    "hs_m": estimate["hs_m"], "tp_s": estimate["tp_s"],
    "direction_deg": float(params["SIM2WASS_WIND_DIR"]),
    "source": f"reference sea state {run.name}", "sea_state_group_id": group,
}, indent=2), encoding="utf-8")
print(f"labels tp={estimate['tp_s']:.3f} hs={estimate['hs_m']:.3f}")
PY
  "$PY" -m viat.cache_dataset --runs "$OUT/$run" --image-size 192 --fit crop --workers 1
  if [[ "$AUDIT_IMU" == "1" ]]; then
    "$PY" -m viat.imu_io --run "$OUT/$run" \
      --output-json "$ROOT/reports/imu_${TAG}_${name}_20261212.json" \
      --output-report "$ROOT/reports/imu_${TAG}_${name}_20261212.md" >/dev/null
  fi
  for required in manifest.json metadata/poses.json truth/labels.json \
                  cache/cam0_s192_crop_c00000.npy; do
    [[ -f "$OUT/$run/$required" ]] || { echo "缺少 $required" >&2; exit 1; }
  done
  echo "Targeted run PASS: $run"
done
echo "完成 $selected 个 targeted spec；DRY_RUN=$DRY_RUN"
