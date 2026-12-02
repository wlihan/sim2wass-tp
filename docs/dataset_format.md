# 数据集格式与导出链路

## 目录结构

一次运行产出一个数据集目录：

```
datasets/paperb_run_000/
├─ manifest.json             运行级元数据（Unity 写出）
├─ input/
│  ├─ cam0/00000000.png ...  左图，2208x1242
│  └─ cam1/00000000.png ...  右图
├─ metadata/
│  ├─ poses.json             每帧相机矩阵、船体姿态、四元数、同步 IMU
│  └─ imu.json               物理步机体系比力/角速度（默认约 50 Hz）
├─ config/                   ← 由 Python 生成，可直接作为 WASS 的 calibdir
│  ├─ intrinsics_00.xml      3x3
│  ├─ intrinsics_01.xml
│  ├─ distortion_00.xml      5x1（全零）
│  ├─ distortion_01.xml
│  ├─ ext_R.xml              3x3 单位阵
│  └─ ext_T.xml              3x1 [B, 0, 0]
└─ truth/
   ├─ grid.json              真值网格定义（Unity 写出）
   ├─ Z_meters.bin           真值波面立方体 (count, Ny, Nx) float32 米
   ├─ gridded.nc             ← 由 Python 生成，对齐 wassgridsurface
   └─ stats.json             ← 由 Python 生成
```

## 运行链路

```bash
# 1) Unity 侧：双目同步导出 + 真值采样
~/Unity/Hub/Editor/2022.3.61f1/Editor/Unity \
  -projectPath ~/sim2wass/sim \
  -executeMethod Sim2Wass.EditorTools.BuildPaperBScene.RunRecord

# 2) Python 侧：转成 WASS 可直接消费的格式
~/miniconda3/envs/sim2wass/bin/python tools/build_dataset.py datasets/paperb_run_000
```

## 关于 gridded.nc：说明书有误，以源码为准

说明书 `SIM2WASS_BRIEF.md` §6.3 的格式描述与 WASS 源码
`gridding/wassgridsurface/netcdfoutput.py` **不一致**。下面是我逐字段核对源码后的结论。

| 项目 | 说明书写的 | 源码实际 |
| --- | --- | --- |
| X_grid / Y_grid / maskZ 形状 | (X, Y) | **("Y","X")** |
| Z 形状 | (count, X, Y) | **("count","Y","X")** |
| count 维度 | 固定为帧数 | **无限维** |
| scale 字段 | "网格的尺度缩放" | **是双目基线**（源码 outdata.scale[:] = baseline） |
| inputpoints | 未提及 | 存在，f4 (count,Y,X)，单位**米** |
| cam0images / cam0masks | 未提及 | 存在，变长 u8（JPEG / PNG 字节流） |

单位方面说明书是对的：X_grid / Y_grid / Z 都是**毫米**（源码里统一乘了 1000）。

### Kx / Ky 的算法

复刻自 `wassgridsurface.py`：对 i 取 `range(-Nx//2, Nx//2)`，令
`kx[i] = i/Nx * (2π/dx)`；ky 同理；最后 `meshgrid(kx, ky)` 得到 (Ny, Nx) 的两个矩阵。

### 网格坐标系

**真值网格定义在船体水平坐标系里**：网格 X 沿船头方向，网格 Y 指向右舷，原点在船体位置。

这样做的原因是 WASS 的格式只允许一份 X_grid / Y_grid（对全部帧共用），而船是在运动的。
用船体坐标系就自洽了：网格固定，Z 逐帧变化，而每帧的相机—网格关系由
`metadata/poses.json` 里的相机位姿给出（本工程中相机与船刚性固连，所以这个关系其实是恒定的）。

> 摄像机到网格的变换（Cam0toGrid 等）目前**没有写入**。WASS 源码里这些字段本来就是可选的，
> 而 wasspost 的核心谱计算只读 Z。等实际跑 WASS 时若发现下游需要，再补。

## 关于标定 XML

文件名与要求来自 `src/wass_prepare/wass_prepare.cpp`。WASS 用
`cv::FileStorage::getFirstTopLevelNode()` 读取，**只取第一个顶层节点，节点名不影响解析**。

**外参符号约定：说明书写反了，以 WASS 源码为准。**

判据来自 `wass_stereo.cpp` 的 `rectify()`：

```
if( env.T.at<double>(0) > 0 )  ->  "CAM1 (L) ---------  CAM0 (R)"
```

即 **T.x > 0 时 WASS 认为 cam0 是右相机**，也就是 `ext_T = cam0 在 cam1 坐标系中的位置`。

我们的相机支架上 cam0 位于 −B/2（左）、cam1 位于 +B/2（右），
所以 cam0 相对 cam1 的位置是 x = −B，即 **`ext_T = [−B, 0, 0]`**，`ext_R = I`。

写成 +B（说明书的说法）的后果实测：

| ext_T | WASS 判定 | 最大连通域 | RANSAC 平面 |
| --- | --- | --- | --- |
| `[+B, 0, 0]` | CAM1(L) / CAM0(R)，**左右颠倒** | 2,194 px（0.8%） | **失败** |
| `[−B, 0, 0]` | CAM0(L) / CAM1(R) ✓ | **1,771,950 px（98.4%）** | **成功** |

原因是左右颠倒后视差变负，而 SGBM 只搜索正视差，于是视差图退化成噪声。

> 等价做法：保持 `ext_T = [+B,0,0]` 但在 `wass_prepare` 时把两张图对调
> （`--c0` 传右图、`--c1` 传左图）。推荐前者，数据集自洽。

## 关于真值采样：两个必须知道的行为

### 一、查询是异步双缓冲的，结果对应上一帧

Crest 的 `Query()` 在提交本帧查询点的同时，返回的是**上一帧提交**所对应的结果。
因此导出时的配对关系必须是「本帧取回的结果 → 配给上一帧」，否则真值与图像会错开一帧。
`StereoRecorder.StepTruth()` 已经按这个关系处理。

### 二、网格起点必须避开船体自身的扰动区

实测：船体上的 `SphereWaterInteraction` 会把周围约 10 m 内的水面**持续性抬高约 1 m**
（不是尖峰）。真实船舶也如此，但它不是我们要的波浪真值——包含这段区域的网格算出
Hs = 0.936 m，剔除后是 0.742 m，虚高了 26%。

因此默认网格从船前 15 m 起算（CenterForward=60、AreaSizeX=90），
既避开扰动区，又覆盖相机在 5 m 高、俯角 10 度下的有效观测范围（最近可见水面约 9 m）。

## 采样分辨率上限

Crest 的 `QueryBase.MAX_QUERY_COUNT_DEFAULT = 4096`，且船体浮力（BoatProbes）也占用查询名额，
所以真值网格默认取 **60x60 = 3600** 点（留出余量）。要提高到 128x128 需调大
`SimSettingsAnimatedWaves` 的 `MaxQueryCount`——注意查询缓冲在初始化时就已分配，
必须在进入播放前改好。

## 打通 WASS 的完整流程（已验证）

```bash
# 1) 生成数据集（含 WASS 标定目录）
python tools/build_dataset.py datasets/paperb_run_000

# 2) 准备一帧工作目录（--c0 传左图、--c1 传右图，与 ext_T=[-B,0,0] 配套）
stripwass/build/wass_prepare/wass_prepare \
  --workdir <run>/output/000000_wd --calibdir <run>/config \
  --c0 <run>/input/cam0/00000000.png --c1 <run>/input/cam1/00000000.png

# 3) 立体匹配重建（外参已知，可跳过 wass_match / wass_autocalibrate）
stripwass/build/wass_stereo/wass_stereo <run>/config/stereo_config.txt <run>/output/000000_wd
```

stereo_config.txt 用官方默认参数：`MIN_DISPARITY=1 MAX_DISPARITY=640 WINSIZE=13 DENSE_SCALE=1`。
注意 `DENSE_SCALE=1` 需要 stripwass 里对 `scale==1.0` 分支的修复（见下）。

### 对原版 WASS 的两处必要修复

1. **`DENSE_SCALE == 1.0` 时崩溃**。`sgbm_dense_stereo()` 只写了 `scale>1.0` 与 `scale<1.0`
   两个分支，等于 1.0 时输入图像从未被赋值，随后 resize 得到 0×0 抛异常。
   而官方默认配置正是这个值，所以不修的话官方配置也跑不起来。
2. 无（其余保持原样）。

### 验证结果（对照官方数据）

| 指标 | 我们的仿真数据 | 官方真实数据 |
| --- | --- | --- |
| 有效点 | 1,801,697 | 3,496,441 |
| 最大连通域 | 1,771,950 px（98.4%） | 3,461,150 px（99.0%） |
| RANSAC 平面 | 成功 [-0.027, 0.977, 0.211, -6.96] | 成功 [0.009, 0.910, 0.413, -6.46] |
