#!/usr/bin/env bash
# 海况扫描：按不同风速依次跑仿真，生成多个 run（=多个海况）的数据集。
#
# 用法：
#   ./scripts/sweep_sea_states.sh [--frames N] [--tag TAG] [--speed V] SPEC1 SPEC2 ...
#
# 每个 SPEC 是 "风速" 或 "风速:波面倍率"（风速 km/h，倍率默认 1.0）：
#   ./scripts/sweep_sea_states.sh --frames 300 60 100 150 150:2.0 150:3.5
#
# 备注：
#   · 一组 (风速, 倍率) 建一个数据集 datasets/<TAG>_w<风速>x<倍率>_<时间戳>/；
#   · run_sim.sh 每次都会「先重建场景、再导出」，会串行占用 Unity；
#   · 实际浪高不是风速的线性函数，导出后看各 run 的 truth/stats.json 的 hs_full_m 标定；
#   · Crest 风速上限 150 km/h，超过这个浪高范围要靠 ":倍率" 拉。
#   · 长记录（≥300 帧）会把船开得很远，记得把 --speed 调低，
#     否则定点浮标会飘出 Crest 查询域（≈±250 m）。
set -euo pipefail

ROOT=/home/lyh/sim2wass
FRAMES=${SIM2WASS_FRAMES:-300}
TAG=${SIM2WASS_SWEEP_TAG:-sweep}
SPEED=${SIM2WASS_SPEED:-1}

SPECS=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --frames) FRAMES="$2"; shift 2 ;;
    --tag)    TAG="$2";    shift 2 ;;
    --speed)  SPEED="$2";  shift 2 ;;
    -h|--help) sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) SPECS+=("$1"); shift ;;
  esac
done

if [[ ${#SPECS[@]} -eq 0 ]]; then
  echo "至少给一个风速（km/h，可写 风速:倍率）。例：$0 --frames 300 60 100 150 150:2.0" >&2
  exit 1
fi

STAMP=$(date +%Y%m%d_%H%M%S)
echo "海况扫描：${#SPECS[@]} 个海况，每个 $FRAMES 帧，船速 $SPEED m/s"

for spec in "${SPECS[@]}"; do
  wind="${spec%%:*}"
  weight="1.0"
  [[ "$spec" == *:* ]] && weight="${spec##*:}"
  tag_w="${wind//./p}"
  tag_x="${weight//./p}"
  RUNNAME="${TAG}_w${tag_w}x${tag_x}_${STAMP}"
  echo "-----------------------------------------------"
  echo " 风速 ${wind} km/h  波面倍率 ${weight}  ->  datasets/${RUNNAME}/"
  SIM2WASS_WIND_SPEED="$wind" \
  SIM2WASS_WAVE_WEIGHT="$weight" \
  SIM2WASS_SPEED="$SPEED" \
  SIM2WASS_FRAMES="$FRAMES" \
  SIM2WASS_RUNNAME="$RUNNAME" \
    "$ROOT/scripts/run_sim.sh"
done

echo "-----------------------------------------------"
echo "完成。各海况 Hs 见：datasets/${TAG}_*_${STAMP}/truth/stats.json"
