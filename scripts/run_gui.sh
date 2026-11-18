#!/usr/bin/env bash
# 启动 WASS 流程桌面工具（PySide6）
#
# 依赖：sim2wass conda 环境里的 PySide6（已随环境安装）。
# 无图形界面（ssh）时，可设置 QT_QPA_PLATFORM=offscreen 做冒烟测试。
set -euo pipefail

PY=/home/lyh/miniconda3/envs/sim2wass/bin/python
APP_DIR=/home/lyh/sim2wass

cd "$APP_DIR"
exec "$PY" -m gui.main
