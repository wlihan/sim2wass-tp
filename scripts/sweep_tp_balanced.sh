#!/usr/bin/env bash
# 只补当前大规模 Tp 数据集的覆盖缺口。
#
# 批次：
#   long  : 8–10 s 独立实现，混合 Hs 和浪向
#   short : 3–4 s 独立实现
#   low   : Hs < 1 m
#   high  : Hs > 2.5 m
#   mode  : 相同波浪下的零速锚泊/低速移动配对
#
# 用法：
#   ./scripts/sweep_tp_balanced.sh
#   PHASES="long short" ./scripts/sweep_tp_balanced.sh
#   DRY_RUN=1 ./scripts/sweep_tp_balanced.sh
set -euo pipefail

ROOT=/home/lyh/sim2wass
set -a
# shellcheck disable=SC1091
source "$ROOT/configs/sim.env"
set +a

PHASES="${PHASES:-long short low high mode}"
FRAMES="${FRAMES:-180}"
TAG="${TAG:-tp_balance}"
STAMP="${STAMP:-$(date +%Y%m%d_%H%M%S)}"
OUT="${SIM2WASS_DATASET_ROOT:-$ROOT/datasets}"
DRY_RUN="${DRY_RUN:-0}"
SKIP_EXISTING="${SKIP_EXISTING:-1}"
ONLY="${ONLY:-}"

if [[ ! -d "$OUT" ]]; then
  echo "输出目录不存在：$OUT" >&2
  exit 1
fi
avail_kb=$(df -Pk "$OUT" | awk 'NR==2 {print $4}')
if (( avail_kb < 12 * 1024 * 1024 )); then
  echo "剩余空间不足 12 GiB：$(( avail_kb / 1024 / 1024 )) GiB" >&2
  exit 1
fi

SPECS=()
for phase in $PHASES; do
  case "$phase" in
    long)
      SPECS+=(
        "long01|8|721|2.8|0|0.5|$FRAMES"
        "long02|9|722|4.4|60|0.5|$FRAMES"
        "long03|7|723|1.6|-60|0.5|$FRAMES"
        "long04|8|724|4.4|0|0.5|$FRAMES"
      )
      ;;
    longmore)
      SPECS+=(
        "longmore01|11|801|2.8|0|0.5|$FRAMES"
        "longmore02|11|802|2.8|60|0.5|$FRAMES"
        "longmore03|11|803|2.8|-60|0.5|$FRAMES"
        "longmore04|11|804|2.8|0|0.5|$FRAMES"
        "longmore05|11|805|2.8|60|0.5|$FRAMES"
        "longmore06|11|806|2.8|-60|0.5|$FRAMES"
        "longmore07|11|807|2.8|0|0.5|$FRAMES"
        "longmore08|11|808|2.8|60|0.5|$FRAMES"
        "longmore09|11|809|2.8|-60|0.5|$FRAMES"
        "longmore10|11|810|2.8|0|0.5|$FRAMES"
      )
      ;;
    short)
      SPECS+=(
        "short01|4|731|1.6|-60|0.5|$FRAMES"
        "short02|4|732|2.8|60|0.5|$FRAMES"
        "short03|3|733|2.8|0|0.5|$FRAMES"
        "short04|4|734|1.6|0|0.5|$FRAMES"
      )
      ;;
    shortmore)
      SPECS+=(
        "shortmore01|3|811|1.6|0|0.5|$FRAMES"
        "shortmore02|3|812|2.8|60|0.5|$FRAMES"
        "shortmore03|3|813|1.6|-60|0.5|$FRAMES"
        "shortmore04|3|814|2.8|0|0.5|$FRAMES"
        "shortmore05|3|815|1.6|60|0.5|$FRAMES"
        "shortmore06|3|816|2.8|-60|0.5|$FRAMES"
      )
      ;;
    low)
      SPECS+=(
        "low01|6|741|1.0|60|0.5|$FRAMES"
        "low02|7|742|1.0|-60|0.5|$FRAMES"
      )
      ;;
    high)
      SPECS+=(
        "high01|6|751|6.0|0|0.5|$FRAMES"
        "high02|7|752|6.5|-60|0.5|$FRAMES"
      )
      ;;
    mode)
      SPECS+=(
        "mode01|6|761|2.8|0|0.0|$FRAMES"
        "mode01|6|761|2.8|0|0.5|$FRAMES"
        "mode02|7|762|2.8|60|0.0|$FRAMES"
        "mode02|7|762|2.8|60|0.5|$FRAMES"
      )
      ;;
    *)
      echo "未知 phase：$phase" >&2
      exit 1
      ;;
  esac
done

echo "Tp balanced：phases=[$PHASES]，${#SPECS[@]} runs，stamp=$STAMP"
n=0
for spec in "${SPECS[@]}"; do
  IFS='|' read -r name tp seed weight direction speed frames <<<"$spec"
  if [[ -n "$ONLY" && "$name" != $ONLY ]]; then
    continue
  fi
  n=$((n + 1))
  speed_tag="${speed//./p}"
  group="${TAG}_${STAMP}_${name}"
  run="${TAG}_${name}_tp${tp}_w${weight}_d${direction}_s${seed}_u${speed_tag}_${STAMP}"
  echo "[$n/${#SPECS[@]}] $run"
  if [[ "$DRY_RUN" == "1" ]]; then
    continue
  fi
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
  SIM2WASS_PITCH=20 \
  SIM2WASS_SPEED="$speed" \
  SIM2WASS_FRAMES="$frames" \
  SIM2WASS_WRITE_CAM1=0 \
    "$ROOT/scripts/run_sim.sh"
done

if [[ "$DRY_RUN" == "1" ]]; then
  echo "dry-run 完成：$n 个 run。"
  exit 0
fi

PY=/home/lyh/miniconda3/envs/sim2wass/bin/python
"$PY" - "$OUT" "$TAG" "$STAMP" <<'PY'
import json
import sys
from pathlib import Path

sys.path.insert(0, "/home/lyh/sim2wass")
from viat.array_truth import estimate_from_run

root = Path(sys.argv[1])
tag, stamp = sys.argv[2:]
by_group = {}
for run in sorted(root.glob(f"{tag}_*_{stamp}")):
    params_path = run / "params.json"
    if not params_path.exists():
        continue
    params = json.loads(params_path.read_text(encoding="utf-8"))
    group = params.get("SIM2WASS_GROUP_ID")
    if group:
        by_group.setdefault(group, []).append(run)

for group, members in sorted(by_group.items()):
    reference = min(
        members,
        key=lambda path: float(
            json.loads((path / "params.json").read_text(encoding="utf-8"))
            .get("SIM2WASS_SPEED", 1e9)),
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
    for run in members:
        target = run / "truth" / "labels.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(
        f"{group}: Hs={payload['hs_m']:.3f} Tp={payload['tp_s']:.3f} "
        f"runs={len(members)}"
    )
PY

echo "完成：${#SPECS[@]} 个 run。"
