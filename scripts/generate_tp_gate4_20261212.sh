#!/usr/bin/env bash
# Gate 3 core validation batch: 50 new groups, new seeds, frozen model.
#
# The current /home/lyh/sim2wass/sim tree is reserved for another project.
# This script requires a separate CLEAN worktree via SIM2WASS_SIM_PROJECT.
set -euo pipefail

ROOT=/home/lyh/sim2wass
OUT="${SIM2WASS_DATASET_ROOT:-/home/lyh/sim2wass_gate4_20261212}"
TAG="${TAG:-tpgate4_20261212}"
STAMP="${STAMP:-20261212_160000}"
DRY_RUN="${DRY_RUN:-1}"
ONLY="${ONLY:-}"
AUDIT_IMU="${AUDIT_IMU:-1}"

SPECS=(
  "g01|3|39001|1.6|-60|0.5"
  "g02|3|39002|2.4|0|0.5"
  "g03|3|39003|3.2|60|1.0"
  "g04|3|39004|4.0|0|0.5"
  "g05|4|39005|1.6|0|0.5"
  "g06|4|39006|2.4|60|0.5"
  "g07|4|39007|3.2|-60|1.0"
  "g08|4|39008|4.0|0|0.5"
  "g09|4|39009|1.6|60|0.5"
  "g10|4|39010|2.4|-60|0.5"
  "g11|5|39011|1.6|-60|0.5"
  "g12|5|39012|2.4|0|0.5"
  "g13|5|39013|3.2|60|1.0"
  "g14|5|39014|4.0|0|0.5"
  "g15|5|39015|1.6|60|0.5"
  "g16|5|39016|2.4|-60|0.5"
  "g17|6|39017|1.6|0|0.5"
  "g18|6|39018|2.4|60|0.5"
  "g19|6|39019|3.2|-60|1.0"
  "g20|6|39020|4.0|0|0.5"
  "g21|6|39021|1.6|-60|0.5"
  "g22|6|39022|2.4|60|0.5"
  "g23|7|39023|1.6|60|0.5"
  "g24|7|39024|2.4|-60|0.5"
  "g25|7|39025|3.2|0|1.0"
  "g26|7|39026|4.0|60|0.5"
  "g27|7|39027|1.6|-60|0.5"
  "g28|7|39028|2.4|0|0.5"
  "g29|8|39029|1.6|-60|0.5"
  "g30|8|39030|2.4|0|0.5"
  "g31|8|39031|3.2|60|1.0"
  "g32|8|39032|4.0|-60|0.5"
  "g33|8|39033|1.6|0|0.5"
  "g34|9|39034|1.6|0|0.5"
  "g35|9|39035|2.4|60|0.5"
  "g36|9|39036|3.2|-60|1.0"
  "g37|9|39037|4.0|0|0.5"
  "g38|9|39038|1.6|60|0.5"
  "g39|9|39039|2.4|-60|0.5"
  "g40|9|39040|3.2|0|1.0"
  "g41|10|39041|1.6|0|0.5"
  "g42|10|39042|2.4|60|0.5"
  "g43|10|39043|3.2|-60|1.0"
  "g44|10|39044|4.0|0|0.5"
  "g45|10|39045|1.6|-60|0.5"
  "g46|10|39046|2.4|60|0.5"
  "g47|11|39047|1.6|60|0.5"
  "g48|11|39048|2.4|-60|0.5"
  "g49|11|39049|3.2|0|1.0"
  "g50|11|39050|4.0|60|0.5"
)

[[ -d "$OUT" ]] || { echo "数据根不存在：$OUT" >&2; exit 1; }
test -w "$OUT" || { echo "数据根不可写：$OUT" >&2; exit 1; }

SIM_PROJECT="${SIM2WASS_SIM_PROJECT:-}"
if [[ -z "$SIM_PROJECT" ]]; then
  echo "必须设置 SIM2WASS_SIM_PROJECT 指向干净仿真 worktree（不能使用 $ROOT/sim）。" >&2
  exit 1
fi
[[ -d "$SIM_PROJECT" ]] || { echo "干净仿真工程不存在：$SIM_PROJECT" >&2; exit 1; }
SIM_CLONE="$(cd "$SIM_PROJECT/.." && pwd)"
UNEXPECTED_CHANGES="$(git -C "$SIM_CLONE" status --porcelain -- sim thirdparty/wass 2>/dev/null \
  | grep -vE 'PaperBSpectrum\.asset|PaperB\.unity' || true)"
if [[ -n "$UNEXPECTED_CHANGES" ]]; then
  echo "拒绝运行：$SIM_CLONE 下的 sim/ 或 thirdparty/wass 不干净。" >&2
  echo "$UNEXPECTED_CHANGES" >&2
  exit 1
fi

PY=/home/lyh/miniconda3/envs/sim2wass/bin/python
SPECS_CSV="$ROOT/reports/tp_gate4_20261212_specs.csv"
mkdir -p "$ROOT/reports"
printf 'group,tp,seed,weight,direction,speed,run\n' > "$SPECS_CSV"

selected_count=0
for spec in "${SPECS[@]}"; do
  IFS='|' read -r name tp seed weight direction speed <<<"$spec"
  if [[ -n "$ONLY" && ",$ONLY," != *",$name,"* ]]; then
    continue
  fi
  selected_count=$((selected_count + 1))
  group="${TAG}_${name}"
  run="${TAG}_${name}_tp${tp}_w${weight}_d${direction}_s${seed}_u${speed}_${STAMP}"
  printf '%s,%s,%s,%s,%s,%s,%s\n' "$group" "$tp" "$seed" "$weight" "$direction" "$speed" "$run" \
    >> "$SPECS_CSV"
  echo "group=$group run=$run"
  if [[ "$DRY_RUN" == "1" ]]; then
    continue
  fi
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
  SIM2WASS_CAMY=7.5 \
  SIM2WASS_CAMZ=3.0 \
  SIM2WASS_PITCH=20 \
  SIM2WASS_SPEED="$speed" \
  SIM2WASS_FRAMES=180 \
  SIM2WASS_WARMUP=30 \
  SIM2WASS_WRITE_CAM1=0 \
  SIM2WASS_BUILD_TIMEOUT=900 \
  SIM2WASS_RECORD_TIMEOUT=1800 \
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
(run / "truth" / "labels.json").write_text(
    json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
print(f"labels tp={estimate['tp_s']:.3f} hs={estimate['hs_m']:.3f}")
PY

  "$PY" -m viat.cache_dataset \
    --runs "$OUT/$run" --image-size 192 --fit crop --workers 1
  if [[ "$AUDIT_IMU" == "1" ]]; then
    "$PY" -m viat.imu_io \
      --run "$OUT/$run" \
      --output-json "$ROOT/reports/imu_gate4_${name}_20261212.json" \
      --output-report "$ROOT/reports/imu_gate4_${name}_20261212.md" >/dev/null
  fi
  for required in manifest.json metadata/poses.json truth/labels.json \
                  cache/cam0_s192_crop_c00000.npy; do
    [[ -f "$OUT/$run/$required" ]] || {
      echo "缺少 $required：$OUT/$run" >&2
      exit 1
    }
  done
  echo "Gate 3 run PASS: $run"
done

echo "完成 $selected_count 个 Gate 4 spec；DRY_RUN=$DRY_RUN；stamp=$STAMP"
