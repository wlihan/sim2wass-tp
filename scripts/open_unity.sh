#!/usr/bin/env bash
# 直接启动 Unity 打开 sim2wass 工程，绕过 Unity Hub。
#
# 为什么不走 Hub：本机装的是 Unity 中国版（版本号带 c1 后缀，如 2022.3.61f1c1），
# 而 Hub 把同一个编辑器注册成不带 c1 的 2022.3.61f1，
# 于是 Hub 认为项目要求的 2022.3.61f1c1 "未安装"，每次都要弹版本警告。
# 工程本身没问题，直接起编辑器即可。
#
# 用法：
#   ./open_unity.sh                 # 打开工程（手动选场景）
#   ./open_unity.sh --scene PaperB  # 打开工程并直接载入指定场景
#   ./open_unity.sh --boatdev       # 打开 Crest 原始演示场景
set -euo pipefail

UNITY_BIN="$HOME/Unity/Hub/Editor/2022.3.61f1/Editor/Unity"
PROJECT="$HOME/sim2wass/sim"
LOG_DIR="$HOME/sim2wass/logs"

mkdir -p "$LOG_DIR"

if [[ ! -x "$UNITY_BIN" ]]; then
  echo "找不到 Unity 编辑器：$UNITY_BIN" >&2
  echo "可用的编辑器：" >&2
  ls "$HOME/Unity/Hub/Editor/" >&2 || true
  exit 1
fi

# Unity 同一时刻只能开一个工程实例；发现残留进程时给出提示而不是直接杀
if ps aux | grep -q "[H]ub/Editor/.*/Editor/Unity "; then
  echo "注意：已有 Unity 实例在运行。若它占用了同一个工程，请先正常关闭它。" >&2
fi

case "${1:-}" in
  --scene)
    SCENE_NAME="${2:-PaperB}"
    export SIM2WASS_SCENE="Assets/Sim2Wass/Scenes/${SCENE_NAME}.unity"
    echo "打开工程并载入场景：$SIM2WASS_SCENE"
    setsid nohup env DISPLAY="${DISPLAY:-:1}" "$UNITY_BIN" \
      -projectPath "$PROJECT" \
      -executeMethod Sim2Wass.EditorTools.OpenDemo.Run \
      -logFile "$LOG_DIR/editor_session.log" > /dev/null 2>&1 < /dev/null &
    ;;
  --boatdev)
    export SIM2WASS_SCENE="Assets/Crest/Crest-Examples/BoatDev/Scenes/boat.unity"
    echo "打开工程并载入 Crest 演示场景"
    setsid nohup env DISPLAY="${DISPLAY:-:1}" "$UNITY_BIN" \
      -projectPath "$PROJECT" \
      -executeMethod Sim2Wass.EditorTools.OpenDemo.Run \
      -logFile "$LOG_DIR/editor_session.log" > /dev/null 2>&1 < /dev/null &
    ;;
  *)
    echo "打开工程：$PROJECT"
    setsid nohup env DISPLAY="${DISPLAY:-:1}" "$UNITY_BIN" \
      -projectPath "$PROJECT" \
      -logFile "$LOG_DIR/editor_session.log" > /dev/null 2>&1 < /dev/null &
    ;;
esac

echo "已启动（日志：$LOG_DIR/editor_session.log）"
echo "首次加载需要几十秒，窗口出现后下方 Project 面板里找 Assets/Sim2Wass/Scenes/"
