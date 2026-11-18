#!/usr/bin/env bash
# 条带法参数敏感性扫描：逐次改变一个参数，测匹配耗时与重建精度。
# 用法: sweep_strip.sh <数据集> <帧数>
set -euo pipefail
DS="$(cd "$1" && pwd)"; N="${2:-32}"
B=/home/lyh/sim2wass/stripwass/build
G=/home/lyh/sim2wass/thirdparty/wass/gridding
PY=~/miniconda3/envs/sim2wass/bin/python
W=/home/lyh/sim2wass/sweep
mkdir -p "$W"
printf '[Area]\narea_center_x=0.0\narea_center_y=-20.0\narea_size=30\nN=256\n' > "$W/gridconfig.txt"

run_one() {
  local tag="$1" extra="$2"
  local R="$W/$tag"
  mkdir -p "$R/output" "$R/config" "$R/gs"
  cp -a "$DS/config/." "$R/config/"
  { echo "DENSE_SCALE=1"; echo "MIN_DISPARITY=1"; echo "MAX_DISPARITY=640"; echo "WINSIZE=13";
    echo "STRIP_ENABLED=true"; echo "STRIP_SIGMA_MAX_REL=0.25"; echo "$extra"; } > "$R/config/stereo_config.txt"
  for ((i=0;i<N;i++)); do
    local f wd; f=$(printf "%08d" $i); wd=$(printf "%06d" $i)
    $B/wass_prepare/wass_prepare --workdir "$R/output/${wd}_wd" --calibdir "$R/config" \
       --c0 "$DS/input/cam0/${f}.png" --c1 "$DS/input/cam1/${f}.png" --continue-if-existing >/dev/null 2>&1
    $B/wass_stereo/wass_stereo "$R/config/stereo_config.txt" "$R/output/${wd}_wd" >/dev/null 2>&1
  done
  : > "$R/output/planes.txt"
  for ((i=0;i<N;i++)); do wd=$(printf "%06d" $i); tr '\n' ' ' < "$R/output/${wd}_wd/plane.txt" >> "$R/output/planes.txt"; echo >> "$R/output/planes.txt"; done
  cd "$G"
  $PY -m wassgridsurface "$R/output" "$R/gs" --action setup --gridconfig "$W/gridconfig.txt" -b 2.0 -f 2 -Iw 2208 -Ih 1242 >/dev/null 2>&1
  $PY -m wassgridsurface "$R/output" "$R/gs" --action grid --gridsetup "$R/gs/config.mat" -f 2 >/dev/null 2>&1
  # 汇总：匹配耗时中位数（跳过首帧）、Hs 偏差
  $PY - "$R" "$tag" <<'PYEOF'
import sys, glob, re, numpy as np, netCDF4 as nc, json
R, tag = sys.argv[1], sys.argv[2]
times=[]
for f in sorted(glob.glob(R+"/output/*_wd/wass_stereo_log.txt")):
    t=open(f,errors='ignore').read()
    m=re.search(r"Strip-wise Stereo\s*\|\s*([0-9.]+)", t)
    if m: times.append(float(m.group(1)))
med=float(np.median(times[1:])) if len(times)>1 else float('nan')
d=nc.Dataset(R+"/gs/gridded.nc"); Y=np.array(d.variables['Y_grid'][:])/1000.; Z=np.array(d.variables['Z'][:])/1000.; d.close()
sel=(Y[:,0]>=-35)&(Y[:,0]<=-15); a=Z[:,sel,:]
z=int(round(0.508/(Y[1,0]-Y[0,0])))
h=4*a.reshape(a.shape[0],sel.sum(),z,-1,z).mean(axis=(2,4)).std()
t=nc.Dataset('/home/lyh/sim2wass/datasets/paperb_run_000/truth/gridded.nc')
Xt=np.array(t.variables['X_grid'][:])/1000.; Zt=np.array(t.variables['Z'][:])/1000.; t.close()
st=(Xt[0,:]>=15)&(Xt[0,:]<=35); ht=4*Zt[:,st,:].std()
print(f"RESULT {tag} {med:.4f} {h:.4f} {abs(h-ht)/ht*100:.2f}")
PYEOF
}

for cfg in "N3|STRIP_N=3" "N6|STRIP_N=6" "N12|STRIP_N=12" \
           "ks1.2|STRIP_KS=1.2" "ks1.5|STRIP_KS=1.5" "ks2.5|STRIP_KS=2.5" \
           "s1|STRIP_DOWNSAMPLE=1" "s2|STRIP_DOWNSAMPLE=2" "s4|STRIP_DOWNSAMPLE=4"; do
  tag="${cfg%%|*}"; extra="${cfg##*|}"
  printf "%-8s " "$tag"
  run_one "$tag" "$extra"
done
