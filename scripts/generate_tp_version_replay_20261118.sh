#!/usr/bin/env bash
# Re-record frozen development wave groups with identical simulation parameters.
#
# This batch is a version-pairing diagnostic. Its run names deliberately do not
# match MAIN_RUN_PATTERNS and must never enter model training or validation.
set -euo pipefail

ROOT=/home/lyh/sim2wass
OUT="${SIM2WASS_DATASET_ROOT:-/media/lyh/新加卷/sim2wass_datasets}"
STAMP="${STAMP:-20261118_150000}"
DRY_RUN="${DRY_RUN:-1}"
ONLY="${ONLY:-}"

SOURCES=(
  "short3_low|tp_balance_shortmore05_tp3_w1.6_d60_s815_u0p5_20261111_102005"
  "short3_mid|tp_balance_shortmore04_tp3_w2.8_d0_s814_u0p5_20261111_102005"
  "short4_mid|tp_balance_short02_tp4_w2.8_d60_s732_u0p5_20261111_102005"
  "mid_low|tp_balance_low01_tp6_w1.0_d60_s741_u0p5_20261111_102005"
  "mid_static|tp_balance_mode01_tp6_w2.8_d0_s761_u0p0_20261111_102005"
  "mid_high|tp_balance_high01_tp6_w6.0_d0_s751_u0p5_20261111_102005"
  "long7|tp_balance_long03_tp7_w1.6_d-60_s723_u0p5_20261111_102005"
  "long8|tp_balance_long01_tp8_w2.8_d0_s721_u0p5_20261111_102005"
  "long9|tp_balance_long02_tp9_w4.4_d60_s722_u0p5_20261111_102005"
  "long11_d60|tp_balance_longmore02_tp11_w2.8_d60_s802_u0p5_20261111_102005"
  "long11_d0|tp_balance_longmore04_tp11_w2.8_d0_s804_u0p5_20261111_102005"
  "long11_d60b|tp_balance_longmore05_tp11_w2.8_d60_s805_u0p5_20261111_102005"
)

REQUIRED_KEYS=(
  SIM2WASS_CAMY SIM2WASS_CAMZ SIM2WASS_PITCH
  SIM2WASS_WIDTH SIM2WASS_HEIGHT
  SIM2WASS_WIND_SPEED SIM2WASS_WIND_DIR SIM2WASS_SUN_ELEV SIM2WASS_SUN_AZIM
  SIM2WASS_WAVE_WEIGHT SIM2WASS_TP SIM2WASS_SPECTRUM_SIGMA SIM2WASS_SEED
  SIM2WASS_NORM_STRENGTH SIM2WASS_NORM_SCALE
  SIM2WASS_SPEED SIM2WASS_FRAMES SIM2WASS_DT SIM2WASS_WARMUP
  SIM2WASS_TRUTH_FWD SIM2WASS_TRUTH_SIZEX SIM2WASS_TRUTH_SIZEY
  SIM2WASS_TRUTH_NX SIM2WASS_TRUTH_NY SIM2WASS_MAX_QUERY_COUNT
  SIM2WASS_BUOY_ROWS SIM2WASS_BUOY_COLS
  SIM2WASS_BUOY_SPACING_X SIM2WASS_BUOY_SPACING_Y
  SIM2WASS_BUOY_FWD SIM2WASS_BUOY_LATERAL SIM2WASS_BUOY_MAXDIST
)

[[ -d "$OUT" ]] || { echo "数据根目录不存在：$OUT" >&2; exit 1; }
test -w "$OUT" || { echo "数据根目录不可写：$OUT" >&2; exit 1; }

PY=/home/lyh/miniconda3/envs/sim2wass/bin/python
count=0
selected_count=0
for spec in "${SOURCES[@]}"; do
  IFS='|' read -r slug source <<<"$spec"
  if [[ -n "$ONLY" && ",$ONLY," != *",$slug,"* ]]; then
    continue
  fi
  selected_count=$((selected_count + 1))
  count=$((count + 1))
  source_path="$OUT/$source"
  source_params="$source_path/params.json"
  run="tpreplay_${slug}_${STAMP}"
  group="tpreplay_${STAMP}_${slug}"
  target="$OUT/$run"

  [[ -f "$source_params" ]] || {
    echo "缺少源参数：$source_params" >&2
    exit 1
  }
  for key in "${REQUIRED_KEYS[@]}"; do
    if ! jq -e --arg key "$key" 'has($key)' "$source_params" >/dev/null; then
      echo "$source 缺少必需参数 $key" >&2
      exit 1
    fi
  done
  [[ "$(jq -r '.SIM2WASS_FRAMES' "$source_params")" == "180" ]] || {
    echo "$source 不是 180 帧，拒绝配对" >&2
    exit 1
  }
  [[ "$(jq -r '.SIM2WASS_DT' "$source_params")" == "0.5" ]] || {
    echo "$source 不是 0.5 s 采样，拒绝配对" >&2
    exit 1
  }

  old_group="$(jq -r '.SIM2WASS_GROUP_ID // empty' "$source_params")"
  echo "[$count] source=$source"
  echo "    old_group=${old_group:-<missing>}"
  echo "    new_run=$run"
  echo "    new_group=$group"
  echo "    Tp=$(jq -r '.SIM2WASS_TP' "$source_params")"
  echo "    seed=$(jq -r '.SIM2WASS_SEED' "$source_params")"
  echo "    pitch=$(jq -r '.SIM2WASS_PITCH' "$source_params")"
  if [[ "$DRY_RUN" == "1" ]]; then
    continue
  fi

  if [[ -e "$target" ]]; then
    complete=1
    for required in \
      manifest.json truth/buoy.json truth/labels.json \
      cache/temporal_cam0_s192_T60_S32_c00000.npy \
      cache/scale_v2_s192_T60_S32_crop_top0.npy; do
      [[ -f "$target/$required" ]] || complete=0
    done
    if [[ "$complete" == "1" ]]; then
      echo "    已有完整重录，跳过：$target"
      continue
    fi
    echo "目标目录存在但不完整，拒绝覆盖：$target" >&2
    exit 1
  fi

  # Replay every SIM2WASS_* source setting. Output identity is replaced below.
  while IFS=$'\t' read -r key value; do
    case "$key" in
      SIM2WASS_RUNNAME|SIM2WASS_GROUP_ID) continue ;;
    esac
    export "$key=$value"
  done < <(
    jq -r '
      to_entries[]
      | select(.key | startswith("SIM2WASS_"))
      | [.key, .value]
      | @tsv
    ' "$source_params"
  )

  export SIM2WASS_DATASET_ROOT="$OUT"
  export SIM2WASS_RUNNAME="$run"
  export SIM2WASS_GROUP_ID="$group"
  export SIM2WASS_WRITE_CAM1=0

  SIM2WASS_BUILD_TIMEOUT="${SIM2WASS_BUILD_TIMEOUT:-600}" \
  SIM2WASS_RECORD_TIMEOUT="${SIM2WASS_RECORD_TIMEOUT:-1800}" \
    "$ROOT/scripts/run_sim.sh"

  "$PY" "$ROOT/tools/build_dataset.py" "$target"
  "$PY" - "$target" "$group" "$source" "$source_params" <<'PY'
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, "/home/lyh/sim2wass")
from viat.array_truth import estimate_from_run

target = Path(sys.argv[1])
group = sys.argv[2]
source_name = sys.argv[3]
source_params = Path(sys.argv[4])
source_root = source_params.parent

estimate = estimate_from_run(target)
params = json.loads((target / "params.json").read_text(encoding="utf-8"))
payload = {
    "hs_m": estimate["hs_m"],
    "tp_s": estimate["tp_s"],
    "direction_deg": float(params["SIM2WASS_WIND_DIR"]),
    "source": f"reference sea state {target.name}",
    "sea_state_group_id": group,
}
labels_path = target / "truth" / "labels.json"
labels_path.write_text(
    json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

source_labels_path = source_root / "truth" / "labels.json"
source_labels = (
    json.loads(source_labels_path.read_text(encoding="utf-8"))
    if source_labels_path.exists() else None
)
source_payload = {
    "source_run": source_name,
    "source_path": str(source_root),
    "source_params": json.loads(
        source_params.read_text(encoding="utf-8")),
    "source_labels": source_labels,
    "replay_run": target.name,
    "replay_group": group,
}
(target / "replay_source.json").write_text(
    json.dumps(source_payload, indent=2, ensure_ascii=False),
    encoding="utf-8",
)
shutil.copyfile(source_params, target / "replay_source_params.json")
print(
    f"replay labels -> {labels_path}: "
    f"Hs={estimate['hs_m']:.3f}, Tp={estimate['tp_s']:.3f}"
)
PY

  "$PY" -m viat.cache_dataset \
    --runs "$target" \
    --image-size 192 \
    --fit crop \
    --workers 1
  "$PY" -m viat.build_tp_feature_cache \
    --runs "$target" \
    --image-size 192 \
    --sequence-length 60 \
    --stride 32 \
    --fit crop
done

echo "完成 $selected_count 个选定 run；DRY_RUN=$DRY_RUN；stamp=$STAMP"
