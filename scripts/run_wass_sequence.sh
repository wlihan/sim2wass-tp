#!/usr/bin/env bash
# 对仿真数据集跑完整的 WASS 重建链：prepare -> stereo（逐帧）
# 用法: run_wass_sequence.sh <数据集目录> <输出目录> [帧数] [stereo_config_override]
#   stereo_config_override 可选：提供一个配置文件路径，用它覆盖运行目录里的
#   stereo_config.txt（不修改数据集本身）。不传则沿用数据集自带的配置。
set -euo pipefail
DS="$1"; OUT="$2"; N="${3:-32}"
CFG_OVERRIDE="${4:-}"
B=/home/lyh/sim2wass/stripwass/build
mkdir -p "$OUT/output"
# 注意结尾的 /. ：目标目录已存在时 `cp -a src dst` 会把 src 复制成 dst/src 子目录，
# 导致 stereo_config.txt 不落在预期位置、wass_stereo 报 Unable to load。
mkdir -p "$OUT/config"
cp -a "$DS/config/." "$OUT/config/"
if [[ -n "$CFG_OVERRIDE" ]]; then
  cp -f "$CFG_OVERRIDE" "$OUT/config/stereo_config.txt"
fi
for ((i=0; i<N; i++)); do
  f=$(printf "%08d" $i); wd=$(printf "%06d" $i)
  "$B/wass_prepare/wass_prepare" --workdir "$OUT/output/${wd}_wd" --calibdir "$OUT/config" \
      --c0 "$DS/input/cam0/${f}.png" --c1 "$DS/input/cam1/${f}.png" --continue-if-existing > /dev/null 2>&1
  "$B/wass_stereo/wass_stereo" "$OUT/config/stereo_config.txt" "$OUT/output/${wd}_wd" > /dev/null 2>&1 || echo "  帧 $i stereo 失败"
  printf "\r  已完成 %d/%d 帧" $((i+1)) $N
done
echo
# 汇总各帧平面 → planes.txt（wassgridsurface 需要）
: > "$OUT/output/planes.txt"
for ((i=0; i<N; i++)); do
  wd=$(printf "%06d" $i); p="$OUT/output/${wd}_wd/plane.txt"
  [ -f "$p" ] && tr '\n' ' ' < "$p" >> "$OUT/output/planes.txt" && echo >> "$OUT/output/planes.txt"
done
echo "  planes.txt 行数: $(wc -l < "$OUT/output/planes.txt")"
