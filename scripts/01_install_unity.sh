#!/usr/bin/env bash
# 安装 Unity Hub 与 Unity 2022.3.61f1 编辑器（无需 AppImage / 无需 Unity 官网账号）
#
# 背景：本网络下 download.unity3d.com 会被重定向到 Unity 中国镜像
#   download.unitychina.cn，该镜像上缺少 2022.3.62f3（Crest 声明的版本），
#   故使用最新的可用补丁版 2022.3.61f1。
#
# 需要 sudo 权限（仅用于安装 Unity Hub 的 apt 包）。
set -euo pipefail

UNITY_VERSION="2022.3.61f1"
UNITY_CHANGESET="6c53ebaf375d"
EDITOR_ROOT="$HOME/Unity/Hub/Editor"
INSTALL_DIR="$EDITOR_ROOT/$UNITY_VERSION"
TARBALL="/tmp/Unity-$UNITY_VERSION.tar.xz"
URL="https://download.unity3d.com/download_unity/$UNITY_CHANGESET/LinuxEditorInstaller/Unity-$UNITY_VERSION.tar.xz"

echo "==> [1/4] 安装 Unity Hub"
if ! command -v unityhub >/dev/null 2>&1; then
  curl -fsSL https://hub.unity3d.com/linux/keys/public -o /tmp/unity_key.asc
  sudo bash -c 'gpg --dearmor < /tmp/unity_key.asc > /usr/share/keyrings/Unity_Technologies_ApS.gpg'
  sudo bash -c 'echo "deb [signed-by=/usr/share/keyrings/Unity_Technologies_ApS.gpg] https://hub.unity3d.com/linux/repos/deb stable main" > /etc/apt/sources.list.d/unityhub.list'
  sudo apt-get update
  sudo apt-get install -y unityhub
else
  echo "    unityhub 已安装：$(command -v unityhub)"
fi

echo "==> [2/4] 下载 Unity $UNITY_VERSION"
if [[ ! -s "$TARBALL" ]]; then
  curl -L -C - --retry 3 --retry-delay 3 -o "$TARBALL" "$URL"
fi
echo "    $(du -h "$TARBALL" | cut -f1)  $TARBALL"

echo "==> [3/4] 解压到 $INSTALL_DIR"
if [[ ! -x "$INSTALL_DIR/Editor/Unity" ]]; then
  mkdir -p "$INSTALL_DIR"
  tar -xJf "$TARBALL" -C "$INSTALL_DIR"
else
  echo "    已存在，跳过"
fi

echo "==> [4/4] 注册到 Unity Hub"
unityhub --headless editors --add "$INSTALL_DIR" || true
unityhub --headless editors --installed

echo
echo "完成。启动工程："
echo "  $INSTALL_DIR/Editor/Unity -projectPath $HOME/sim2wass/sim"
