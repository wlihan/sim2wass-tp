#!/usr/bin/env bash
# 打开 sim/ 工程并强制完成首次导入（包解析 + 资源导入 + 着色器编译）
#
# 用法：
#   ./02_open_project.sh            # 批处理模式，导入完就退出（用于验证）
#   ./02_open_project.sh --gui      # 打开图形界面（用于实际开发）
#
# 前置条件：Unity 授权已激活（见 docs/environment.md 第 7 节）
set -euo pipefail

UNITY_BIN="$HOME/Unity/Hub/Editor/2022.3.61f1/Editor/Unity"
PROJECT="$HOME/sim2wass/sim"
LOG="$HOME/sim2wass/logs/unity_import.log"

mkdir -p "$(dirname "$LOG")"

if [[ ! -x "$UNITY_BIN" ]]; then
  echo "找不到 Unity 编辑器：$UNITY_BIN" >&2
  exit 1
fi

if [[ "${1:-}" == "--gui" ]]; then
  echo "==> 以图形界面打开工程：$PROJECT"
  exec "$UNITY_BIN" -projectPath "$PROJECT"
fi

echo "==> 批处理导入（日志：$LOG）"
echo "    首次运行需要下载 36 个 Unity 包，网络较慢时会花较长时间"
"$UNITY_BIN" \
  -batchmode \
  -quit \
  -projectPath "$PROJECT" \
  -logFile "$LOG" || true

echo
echo "==> 导入结果摘要"
grep -iE "error CS|Exception|Failed to|refused|Packages resolved" "$LOG" | head -20 || true
echo
echo "完整日志：$LOG"
echo "若无非零退出且无 error CS，即表示导入成功。之后可用 --gui 打开。"
