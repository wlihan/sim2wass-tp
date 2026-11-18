# 整套流程手动操作手册

> 第一次接触这个工程，建议先看 `docs/tutorial_wave_simulation.md`（从零上手教程，讲原理、代码与参数）；
> 本文是操作速查表，适合已经熟悉的人查命令。

## 0. 环境与路径速查

| 项 | 路径 / 命令 |
| --- | --- |
| Unity 编辑器 | `~/Unity/Hub/Editor/2022.3.61f1/Editor/Unity` |
| Unity 工程 | `~/sim2wass/sim` |
| Python 环境 | `~/miniconda3/envs/sim2wass/bin/python` |
| WASS 构建（含条带法） | `~/sim2wass/stripwass/build/` |
| 数据集 | `~/sim2wass/datasets/<运行名>/` |
| 网格化工具 | `~/sim2wass/thirdparty/wass/gridding/` |
| **仿真参数文件** | `~/sim2wass/configs/sim.env` ← 改仿真参数就改这个 |
| 一条命令跑仿真 | `~/sim2wass/scripts/run_sim.sh` |
| 图形界面 | `~/sim2wass/scripts/run_gui.sh` |

Unity 请用 `~/sim2wass/scripts/open_unity.sh` 启动，**不要走 Unity Hub**
（本机装的是 Unity 中国版，Hub 会误报版本缺失）。

## 1. 参数在哪里改（先看这一节）

参数一共只有两处，都是**文本文件**，不需要记任何命令行参数：

| 你想调的东西 | 改哪里 | 怎么让它生效 |
| --- | --- | --- |
| 相机高度/俯角、双目基线、风速浪向、太阳角、船速、帧数、采样周期、真值网格 | `configs/sim.env` | 跑 `./scripts/run_sim.sh`（它自动重建场景再导出） |
| 立体匹配与条带法的参数（N、ks、s、MAX_DISPARITY…） | `datasets/<运行名>/config/stereo_config.txt` | 重跑第 4、5、6 节 |

两个文件里每一行都有中文注释写着"这个值调大调小会怎样"，直接改数字就行。

三种改法，按场景选：

```bash
# A. 常规：编辑 configs/sim.env，然后
./scripts/run_sim.sh

# B. 只看不改：打印这次会用的全部参数，不跑仿真
./scripts/run_sim.sh --print

# C. 临时改一个值（不动文件）
SIM2WASS_BASELINE=3.0 ./scripts/run_sim.sh
```

不想碰命令行就用图形界面：`~/sim2wass/scripts/run_gui.sh`，
第 ⓪ 页把 `configs/sim.env` 的每一项都做成了表单，改完点「构建 + 导出」；
第 ②～⑤ 页对应 WASS 侧的重建、网格化、对比和参数扫描。

### 三个最值得先动的参数

| 参数 | 默认 | 调大 | 调小 |
| --- | --- | --- | --- |
| `SIM2WASS_BASELINE` | 2.0 m | 深度精度变好、可测距离更远，但左右图差异变大，可能匹配失败 | 远处波面的深度误差会超过波高本身，重建变噪声（0.8 m 实测不可用） |
| `SIM2WASS_PITCH` | 32° | 看得更近、深度误差更小，但船体容易进入画面形成遮挡 | 看得更远，但远处一个像素对应的深度误差急剧变大 |
| `SIM2WASS_WIND_SPEED` | 150 km/h | 浪更高、波面起伏更大，信噪比更好 | 浪变平缓，立体匹配没有可用纹理，重建趋于纯噪声 |

其余参数（`SIM2WASS_CAMY` 相机高度、`SIM2WASS_SUN_*` 光照、`SIM2WASS_FRAMES` 帧数、
`SIM2WASS_TRUTH_*` 真值网格等）的说明都在 `configs/sim.env` 的注释里。

> **每次导出的参数会自动留档**：`run_sim.sh` 会把这份参数存成
> `datasets/<运行名>/params.json`，并把参数文件原样复制一份到
> `datasets/<运行名>/sim.env`。以后想复现某份数据，直接看这两个文件即可。

## 2. 仿真导出（Unity 侧）

```bash
cd ~/sim2wass
./scripts/run_sim.sh               # 构建场景 + 导出数据
./scripts/run_sim.sh --build-only  # 只重建场景（改了几何想先看画面时用）
./scripts/run_sim.sh --record-only # 只重新导出（场景没动过时用）
```

它内部就是两步，理解这两步有助于排错：

1. **构建场景**（batchmode）：把 `configs/sim.env` 里的参数写进组件字段，
   存成 `sim/Assets/Sim2Wass/Scenes/PaperB.unity`。
   **参数改动只有经过这一步才会生效**，所以 `run_sim.sh` 每次都先构建。
   代价：它会覆盖场景文件，你在 Unity 编辑器里手动拖出来的改动会被冲掉。
2. **导出数据**（非 batchmode）：进播放模式，按固定时间步渲染双目图像、
   同步记录相机位姿与船体姿态、采样波面真值，完成后自动退出。
   这一步会开一个 Unity 窗口，**运行期间别关它**。

手动等价的命令（`run_sim.sh` 只是帮你把参数和日志管起来）：

```bash
U=~/Unity/Hub/Editor/2022.3.61f1/Editor/Unity
P=~/sim2wass/sim
set -a; source ~/sim2wass/configs/sim.env; set +a   # 不 source 就是代码里的默认值

# 1) 构建/重建场景
$U -batchmode -quit -projectPath $P \
  -executeMethod Sim2Wass.EditorTools.BuildPaperBScene.Build

# 2) 导出
$U -projectPath $P \
  -executeMethod Sim2Wass.EditorTools.BuildPaperBScene.RunRecord
```

**两条硬约束**（都是踩过坑的）：

1. **真值网格必须避开船体扰动区**。船上的 `SphereWaterInteraction` 会把周围约 10 m
   内的水面抬高约 1 m，混进统计会让真值 Hs 虚高（实测 0.73 → 1.75 m）。
   因此 `TRUTH_FWD - SIZEX/2` 应 **≥ 15 m**。
2. **俯角与船体遮挡是矛盾的**：俯角越大观测越近（好），但船体越容易进入视野。
   抬高相机可缓解（7.5 m + 32° 时船体几乎不遮挡）。

想看画面效果：`~/sim2wass/scripts/open_unity.sh --scene PaperB`，然后按 ▶。
记录器默认 `AutoStartOnPlay=false`，手动预览不会误触发导出。

> 注意：手动打开编辑器看画面时，**别同时跑 `run_sim.sh`**。Unity 一个工程
> 同时只能有一个实例，批处理会直接报错退出。

## 3. 数据集整理（Python 侧）

```bash
cd ~/sim2wass
~/miniconda3/envs/sim2wass/bin/python tools/build_dataset.py datasets/paperb_run_000
```

产出 `config/*.xml`（标定）、`config/stereo_config.txt`（立体匹配参数）、
`truth/gridded.nc`、`truth/stats.json`。

## 4. WASS 重建

```bash
cd ~/sim2wass
./scripts/run_wass_sequence.sh datasets/paperb_run_000 wass_run 32
```

逐帧跑 `wass_prepare` + `wass_stereo`，最后汇总各帧平面到 `planes.txt`。
外参已知，**不需要** `wass_match` / `wass_autocalibrate`。

**是否启用条带法**由数据集里的 `config/stereo_config.txt` 决定：

```ini
STRIP_ENABLED=true              # false 则走原版全范围 SGBM（稠密基线）
STRIP_N=6                       # 条带数 N（论文 Table 3）
STRIP_KS=1.5                    # 安全裕度系数 ks（最敏感的参数）
STRIP_DOWNSAMPLE=2              # 降采样因子 s
STRIP_OVERLAP=32                # 重叠宽度 ov
STRIP_CONSISTENCY_THRESHOLD=3   # 一致性阈值 tau
STRIP_GRADIENT_THRESHOLD=5      # 梯度稳定性阈值 gamma
STRIP_RMIN=0.5                  # 有效匹配率阈值（论文原值）
STRIP_SIGMA_MAX_REL=0.25        # 离散度阈值（相对该行视差量级，见下）
STRIP_PARTITION_STRATEGY=equal-disparity
MIN_DISPARITY=1
MAX_DISPARITY=640               # 必须覆盖最大视差
WINSIZE=13
DENSE_SCALE=1
```

两个关键说明：

- **`DENSE_SCALE=1` 会触发原版 WASS 的一个 bug**：源码里只写了 `>1.0` 和 `<1.0`
  两个分支，等于 1 时输入图像从未被赋值，随后 resize 得到 0×0 抛异常崩溃。
  `stripwass` 里已补上恒等分支，所以可以安全用 1。若改用 `thirdparty/wass`
  的原版构建，**必须设成 ≠1**（例如 2）。
- **`STRIP_SIGMA_MAX_REL` 是本工程新增的尺度归一化阈值**，等价于论文的
  `sigma_max`，但按该行自身的视差量级归一化。论文的绝对值 25 px 是按他们那套
  塔架数据的视差量级标定的，本工程视差范围 126~602 px（大 3~5 倍），直接用 25
  会把近场整段排除。设为 0 则回落到论文的绝对阈值。

## 5. 网格化

```bash
G=~/sim2wass/thirdparty/wass/gridding
PY=~/miniconda3/envs/sim2wass/bin/python
R=~/sim2wass/wass_run
mkdir -p /tmp/gs          # 输出目录必须预先存在，否则工具直接退出

printf '[Area]\narea_center_x=0.0\narea_center_y=-20.0\narea_size=30\nN=256\n' > /tmp/gs/gridconfig.txt

# setup：拟合平面、生成投影关系，并输出 area_grid.png 供人工确认
cd $G && $PY -m wassgridsurface $R/output /tmp/gs --action setup \
    --gridconfig /tmp/gs/gridconfig.txt -b 2.0 -f 2 -Iw 2208 -Ih 1242

# grid：生成 gridded.nc
$PY -m wassgridsurface $R/output /tmp/gs --action grid --gridsetup /tmp/gs/config.mat -f 2
```

**`setup` 之后一定要打开 `area_grid.png` 看一眼**：黑框是网格区域、彩色点是重建点云，
两者必须重叠。

坐标系提醒：`area_center_y` 用的是海面坐标系，**y 为负表示向前**
（近场 y≈0）。而真值网格用的是船体坐标系，**X 为正表示向前**——方向相反。
区域大小目前只能是正方形（工具只提供 `area_size` 一个值）。

## 6. 对比

```bash
cd ~/sim2wass
~/miniconda3/envs/sim2wass/bin/python scripts/compare_result.py \
    datasets/paperb_run_000/truth/gridded.nc /tmp/gs/gridded.nc
```

脚本自动处理两件必要的事：

1. 取真值与重建的**公共区域**（两者覆盖范围可能不同）；
2. 把重建**降采样到真值网格的分辨率**——重建网格通常细 2~4 倍，会多解析出细尺度
   结构、把方差抬高约 15%。这本质上就是论文说的"重建的低通效应"。

默认对比区间是前向 15~35 m，**用于避开船体扰动区**，可用 `--near/--far` 调整。

## 7. 参数扫描

```bash
./scripts/sweep_strip.sh datasets/paperb_run_000 32
```

逐次改变 N / ks / s，输出每个配置的匹配耗时、重建 Hs 与偏差。
结果与解读见 `docs/strip_sensitivity.md`。

## 8. 结果解读须知

### 当前状态（32 帧，基线 2.0 m，观测 6~30 m）

| | Hs | 与真值偏差 |
| --- | --- | --- |
| 真值（Crest 采样） | 1.632 m | — |
| 稠密基线（原版 WASS） | 2.273 m | 偏高 39.2% |
| 条带法 | 2.267 m | 偏高 38.8% |

> **这张表是 `datasets/paperb_run_000` 的结果**，它的真值网格是 30×30 m、中心前向 20 m。
> 当前 `configs/sim.env` 里写的是 25 / 20（即 15~35 m，满足避让船体扰动区的要求），
> 用这套参数重新导出会得到**不同的真值网格，真值 Hs 会从 1.632 m 变成约 1.874 m**。
> 原因见 `docs/verification.md` 第 6.3 节：真值 Hs 对统计区域非常敏感，20 m 见方的
> 水面只有约 15% 的采样不确定性。所以**别把新老数据集的 Hs 直接比**，
> 每次对比都要用同一个数据集自带的 `truth/stats.json`。

**重建整体偏高约 39%，这一点尚未解决。** 但稠密与条带两条路径彼此只差 0.4 个百分点，
说明条带法忠实复现了基线的行为——偏差来自更上游（整条重建链路的绝对精度），
不是条带法引入的。

### 加速比

匹配阶段：稠密 2.79 s/帧 → 条带并行 0.09~0.12 s/帧，**约 23~39×**。
首帧额外有一次先验初始化（约 2.8 s），之后所有帧复用。

### 两个容易犯的对比错误

1. **选错轴**。真值网格的 `X_grid` 沿**列**变化（前向）、`Y_grid` 沿**行**变化（横向）；
   重建网格正好相反（`Y_grid` 沿行、`X_grid` 沿列）。按错轴选区域会得到完全不同的
   统计量——这个坑我踩过，一度报出错误的 1.1% 偏差。`compare_result.py` 已按正确
   轴处理。
2. **分辨率不对齐**。见第 6 节。

## 9. 快速排错

| 现象 | 原因与处理 |
| --- | --- |
| Game 视图显示 `No cameras rendering` | 相机的 `RenderToScreen` 为 false（导出模式），属正常 |
| 点云碎裂、平面拟合失败 | 检查 `ext_T` 符号（应为 `-B`）与 `MAX_DISPARITY` 是否覆盖真实视差 |
| 重建点云为空 | 看 `area_grid.png`，网格区域可能落在点云之外 |
| 条带视差图只有窄带有效 | `STRIP_SIGMA_MAX`（绝对阈值）不适用于本视差量级，改用 `STRIP_SIGMA_MAX_REL` |
| 加速比消失 | 先验缓存被删，每帧重算；检查 `<run>/output/strip_prior.txt` |
| 真值 Hs 异常偏高 | 真值网格侵入了船体扰动区（前向应 ≥15 m） |
| Unity 报 "another instance is running" | 用 `mv sim/Temp/UnityLockfile /tmp/` 清掉残留锁 |
| 改了 `configs/sim.env` 但结果没变化 | 参数只在**构建场景**时写入，必须走 `run_sim.sh`（含构建）或勾「构建 + 导出」；只做 `--record-only` 不会生效 |
| 批处理报 Unity 已在运行 | 手动开着的 Unity 窗口占着工程，先关掉它；`run_sim.sh` 会提前检测并提示 |
| GUI 启动报 `xcb-cursor0 ... core dumped` | `sudo apt-get install -y libxcb-cursor0` |
| 两次导出的 Hs 对不上 | 对比时用的统计区域不同。固定 `SIM2WASS_TRUTH_*`，并只用同一个数据集的 `truth/stats.json` |
