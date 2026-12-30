#!/usr/bin/env bash
# 仿真导出：一条命令完成「构建场景 -> 记录数据」。
#
# 为什么要有这个脚本：仿真参数原本只能靠一长串环境变量传给 Unity 的 batchmode，
# 敲错一个就白等两分钟，而且改过什么、这次跑的是什么海况，事后完全查不到。
# 现在参数集中在 configs/sim.env，这里读它、导出成环境变量、跑两步、再把
# 生效参数连同配置副本一起存进数据集目录。
#
# 用法：
#   ./scripts/run_sim.sh                      # 用 configs/sim.env 跑完整流程
#   ./scripts/run_sim.sh --print              # 只打印当前生效参数
#   ./scripts/run_sim.sh -c configs/xxx.env   # 指定另一份参数文件
#   ./scripts/run_sim.sh --build-only         # 只重建场景（改了几何想先看画面时用）
#   ./scripts/run_sim.sh --record-only        # 只重新导出（场景没动过时用）
#   ./scripts/run_sim.sh --write-params-only  # 仅补写/刷新 params.json
#   SIM2WASS_FRAMES=8 ./scripts/run_sim.sh    # 临时覆盖文件里的某个值
set -euo pipefail

ROOT=/home/lyh/sim2wass
UNITY_BIN="$HOME/Unity/Hub/Editor/2022.3.61f1/Editor/Unity"
PROJECT="${SIM2WASS_SIM_PROJECT:-$ROOT/sim}"
LOG_DIR="$ROOT/logs"

CONFIG="$ROOT/configs/sim.env"
MODE=all

# 写进 params.json 的参数清单（顺序即展示顺序）
PARAM_KEYS=(
  SIM2WASS_BASELINE SIM2WASS_CAMY SIM2WASS_CAMZ SIM2WASS_PITCH
  SIM2WASS_WIDTH SIM2WASS_HEIGHT
  SIM2WASS_WIND_SPEED SIM2WASS_WIND_DIR SIM2WASS_SUN_ELEV SIM2WASS_SUN_AZIM
  SIM2WASS_WAVE_WEIGHT SIM2WASS_TP SIM2WASS_SPECTRUM_SIGMA SIM2WASS_SEED
  SIM2WASS_NORM_STRENGTH SIM2WASS_NORM_SCALE
  SIM2WASS_SPEED SIM2WASS_FRAMES SIM2WASS_DT SIM2WASS_WARMUP SIM2WASS_RUNNAME
  SIM2WASS_WRITE_CAM1 SIM2WASS_GROUP_ID
  SIM2WASS_TRUTH_FWD SIM2WASS_TRUTH_SIZEX SIM2WASS_TRUTH_SIZEY
  SIM2WASS_TRUTH_NX SIM2WASS_TRUTH_NY
  SIM2WASS_MAX_QUERY_COUNT
  SIM2WASS_BUOY_ROWS SIM2WASS_BUOY_COLS SIM2WASS_BUOY_SPACING_X SIM2WASS_BUOY_SPACING_Y
  SIM2WASS_BUOY_FWD SIM2WASS_BUOY_LATERAL SIM2WASS_BUOY_MAXDIST
)

usage() { sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    -c|--config) CONFIG="$2"; shift 2 ;;
    --build-only)  MODE=build;  shift ;;
    --record-only) MODE=record; shift ;;
    --write-params-only) MODE=params; shift ;;
    --print)       MODE=print;  shift ;;
    -h|--help)     usage 0 ;;
    -*) echo "未知选项：$1" >&2; usage 1 ;;
    *) CONFIG="$1"; shift ;;
  esac
done

[[ -f "$CONFIG" ]] || { echo "找不到参数文件：$CONFIG" >&2; exit 1; }
CONFIG="$(readlink -f "$CONFIG")"

# ---- 读参数文件 ----------------------------------------------------------
# 规则：文件里给默认值，**命令行上已经设好的同名环境变量优先**。
# 这样既能"改文件一次管很久"，也能"临时只改一个值"。
# 只认 `KEY=VALUE`、`#` 注释和空行，值里不要带空格。
OVERRIDES=()
while IFS='=' read -r key val; do
  [[ -z "$key" ]] && continue
  if [[ -n "${!key:-}" ]]; then
    OVERRIDES+=("$key=${!key}  (文件里是 $val)")
  else
    export "$key=$val"
  fi
done < <(sed -e 's/#.*//' -e 's/[[:space:]]//g' "$CONFIG" \
         | grep -E '^[A-Za-z_][A-Za-z0-9_]*=')

RUNNAME="${SIM2WASS_RUNNAME:-paperb_run_000}"
DATASET_ROOT="${SIM2WASS_DATASET_ROOT:-$ROOT/datasets}"
DATASET="$DATASET_ROOT/$RUNNAME"

print_params() {
  echo "参数文件：$CONFIG"
  for k in "${PARAM_KEYS[@]}"; do printf '  %-26s %s\n' "$k" "${!k:-<未设置>}"; done
  if [[ ${#OVERRIDES[@]} -gt 0 ]]; then
    echo "  -- 命令行覆盖："
    for o in "${OVERRIDES[@]}"; do printf '     %s\n' "$o"; done
  fi
  echo
  echo "输出目录：$DATASET"
}

if [[ "$MODE" == print ]]; then print_params; exit 0; fi

# ---- 前置检查 ------------------------------------------------------------
[[ -x "$UNITY_BIN" ]] || { echo "找不到 Unity：$UNITY_BIN" >&2; exit 1; }
mkdir -p "$LOG_DIR"

# Unity 一个工程同时只能开一个实例。手动开着编辑器时跑批量导出，
# 轻则报 "another instance is running" 直接退出，重则两个进程互相抢工程。
if ps -eo pid=,args= | grep '[E]ditor/Unity' | grep -q -- "$PROJECT"; then
  echo "检测到已有一个 Unity 实例占着本工程，请先关掉它再导出。" >&2
  ps -eo pid=,args= | grep '[E]ditor/Unity' | grep -- "$PROJECT" | head -3 >&2
  exit 1
fi

# 上次批处理被强杀会留下锁文件（Unity 自己不清理），下次启动会卡在这里。
# 上面已经确认没有进程在跑，所以这个锁一定是残留的，直接挪走而不是删掉。
LOCK="$PROJECT/Temp/UnityLockfile"
if [[ -e "$LOCK" ]]; then
  mv "$LOCK" "$LOG_DIR/UnityLockfile.$(date +%s).stale"
  echo "清掉残留的 Unity 锁文件（已挪到 logs/，不是删除）"
fi

write_params() {
  mkdir -p "$DATASET"
  cp -f "$CONFIG" "$DATASET/sim.env"
  {
    echo "{"
    printf '  "_source": "%s",\n' "$CONFIG"
    printf '  "_recorded_at": "%s",\n' "$(date -Iseconds)"
    n=${#PARAM_KEYS[@]}
    for ((i=0; i<n; i++)); do
      printf '  "%s": "%s"%s\n' "${PARAM_KEYS[$i]}" "${!PARAM_KEYS[$i]:-}" \
             "$([[ $i -lt $((n-1)) ]] && echo ,)"
    done
    echo "}"
  } > "$DATASET/params.json"
  echo "生效参数已存：$DATASET/params.json"
}

print_params
if [[ "$MODE" == "params" ]]; then
  write_params
  exit 0
fi

# 先写一次参数，再启动 Unity。批处理即使被 Hub 或超时中断，
# 数据集目录也不会出现“图像和真值齐全但没有 params.json”的半成品。
write_params

# ---- 第 1 步：构建场景 ---------------------------------------------------
# 参数是在这一步被写进 Assets/Sim2Wass/Scenes/PaperB.unity 的，
# 所以任何参数改动都必须重新构建才生效。
if [[ "$MODE" == all || "$MODE" == build ]]; then
  echo
  echo "== [1/2] 构建场景 =="
  BUILD_LOG="$LOG_DIR/sim_build.log"
  BUILD_TIMEOUT="${SIM2WASS_BUILD_TIMEOUT:-600}"
  set +e
  timeout --signal=TERM --kill-after=15s "${BUILD_TIMEOUT}s" \
    "$UNITY_BIN" -batchmode -quit -projectPath "$PROJECT" \
      -executeMethod Sim2Wass.EditorTools.BuildPaperBScene.Build \
      -logFile "$BUILD_LOG" >"$BUILD_LOG.console" 2>&1
  rc=$?
  set -e
  if [[ $rc -ne 0 ]]; then
    echo "构建失败（退出码 $rc），完整日志：$BUILD_LOG" >&2
    tail -80 "$BUILD_LOG" >&2 || true
    exit $rc
  fi
  # 构建脚本自己写的报告里有相机位置、俯角、风速等，失败也会写在这里
  grep -E '^(相机支架|相机模型|成像调优|海况调优|记录器|真值网格|波面查询上限|路径跟随|已保存|!!)' \
    "$ROOT/logs/build_scene.txt" 2>/dev/null || true
fi

# ---- 第 2 步：导出数据 ---------------------------------------------------
# 这一步要真正渲染，所以**不能**加 -batchmode/-nographics，它会开一个窗口、
# 跑完自动退出（记录器的 QuitWhenDone）。Unity Hub 偶尔在 Editor 已退出后继续挂住，
# 因此这里监视记录器的完成日志，数据写完后主动结束本次进程组。
if [[ "$MODE" == all || "$MODE" == record ]]; then
  echo
  echo "== [2/2] 导出数据（$SIM2WASS_FRAMES 帧 -> datasets/$RUNNAME） =="
  RECORD_LOG="$LOG_DIR/sim_record_${RUNNAME}.log"
  RECORD_TIMEOUT="${SIM2WASS_RECORD_TIMEOUT:-1800}"
  : >"$RECORD_LOG"
  : >"$RECORD_LOG.console"
  set +e
  setsid env DISPLAY="${DISPLAY:-:1}" "$UNITY_BIN" -projectPath "$PROJECT" \
    -executeMethod Sim2Wass.EditorTools.BuildPaperBScene.RunRecord \
    -logFile "$RECORD_LOG" >"$RECORD_LOG.console" 2>&1 &
  unity_pid=$!
  record_started=$SECONDS
  rc=1
  while kill -0 "$unity_pid" 2>/dev/null; do
    if grep -qE '\[StereoRecorder\].*完成' "$RECORD_LOG" 2>/dev/null; then
      sleep 3
      kill -TERM -- "-$unity_pid" 2>/dev/null
      sleep 1
      kill -KILL -- "-$unity_pid" 2>/dev/null
      rc=0
      break
    fi
    if (( SECONDS - record_started >= RECORD_TIMEOUT )); then
      echo "导出超时（${RECORD_TIMEOUT}s），终止 Unity 进程组" >&2
      kill -TERM -- "-$unity_pid" 2>/dev/null
      sleep 1
      kill -KILL -- "-$unity_pid" 2>/dev/null
      rc=124
      break
    fi
    sleep 2
  done
  wait "$unity_pid"
  native_rc=$?
  if [[ $rc -eq 1 ]]; then
    rc=$native_rc
    if grep -qE '\[StereoRecorder\].*完成' "$RECORD_LOG" 2>/dev/null; then
      rc=0
    fi
  fi
  set -e
  if [[ $rc -ne 0 ]]; then
    echo "导出失败（退出码 $rc），完整日志：$RECORD_LOG" >&2
    tail -80 "$RECORD_LOG" >&2 || true
    exit $rc
  fi
  # Unity Hub 有时把自身留在另一个会话里，进程组 kill 不一定覆盖。
  # 只结束命令行中明确带有本次日志路径的 Hub 主进程。
  for hub_pid in $(pgrep -x unityhub-bin 2>/dev/null || true); do
    if tr '\0' ' ' <"/proc/$hub_pid/cmdline" 2>/dev/null | grep -qF "$RECORD_LOG"; then
      kill -KILL "$hub_pid" 2>/dev/null || true
    fi
  done
  grep -E '\[(StereoRecorder|FixedBuoy)\]' "$RECORD_LOG" | tail -20 || true
fi

write_params

echo
echo "完成。下一步："
echo "  ~/miniconda3/envs/sim2wass/bin/python tools/build_dataset.py $DATASET"
echo "  或者直接打开 GUI： ~/sim2wass/scripts/run_gui.sh"
