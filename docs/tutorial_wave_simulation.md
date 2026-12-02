# 船载海浪仿真系统 · 从零上手教程

> **这份教程写给谁**：第一次接触这个工程、或者隔了一段时间回来重拾的人。
>
> **读完能做到**：自己跑出一份带真值的双目海浪数据集；知道每个参数动大动小会发生什么；知道每个代码文件负责哪一块。
>
> **和 `docs/howto.md` 的分工**：`howto.md` 是操作速查表，以命令为主，适合已经熟的人查。本文讲原理、代码和参数，适合从零建立理解。两份配合看。

---

## 第 0 章 先建立直觉：这套东西到底在干什么

### 0.1 要解决的问题

目标是验证一个想法：**用装在船上的双目相机，测出海面的波浪高度**。

直接出海做这件事有两个麻烦。一是贵，租船、天气、设备，一次试验动辄几十万。二是没有真值——你拍到照片、算出波高，但没法知道算得对不对，因为没有另一套设备告诉你那片水真实的高度是多少。

所以先做仿真：在计算机里造一片已知的波场，按目标相机的参数"拍"照片，同时把每个时刻、每个位置的真实波高记下来。这样重建算法算出来的结果就有东西可以对照了。

### 0.2 数据是怎么流动的

```
┌──────────────────────── Unity 仿真（C#） ────────────────────────┐
│                                                                  │
│   Crest 海面                                                        │
│   （FFT 合成波浪，随时间演化）                                        │
│        │                                                          │
│        ├──► 船体（浮力点驱动，随浪起伏）                              │
│        │        │                                                 │
│        │        ├──► 相机支架：拍双目图像 → PNG                       │
│        │        ├──► 姿态记录器：记船的位置与姿态                      │
│        │        └──► 路径控制器：让船沿曲线航行                        │
│        │                                                          │
│        ├──► 真值网格：在船前方一片水域采样波面高度                     │
│        └──► 定点浮标：在世界固定点采波面高度（欧拉时间序列）             │
└──────────────────────────────────────────────────────────────────┘
                              │
                              ▼
                    datasets/<运行名>/
                    ├── input/cam0|cam1/*.png
                    ├── metadata/poses.json
                    ├── manifest.json
                    └── truth/
                              │
                              ▼
                    tools/build_dataset.py
                    （整理成 WASS 能吃的格式）
                              │
                              ▼
                    WASS 立体重建
                    （标定 → 匹配 → 三角化 → 网格化）
                              │
                              ▼
                    重建波面  vs  真值波面
                       （比对，看误差多少）
```

记住这条线，后面所有代码和参数都挂在这条线上。

### 0.3 你需要先接受的三个词

**双目**：两台相机并排，看同一片水面。同一个点在左右图像里的位置差（叫视差）和它到相机的距离成反比。知道视差就能算深度，知道深度就能算波高。这是整套系统的物理基础。

**真值**：仿真里可以直接问 Crest 要水面高度。这个"标准答案"就是真值。它的作用是评价重建结果。

**姿态**：船在浪里会偏航（船头左右摆）、纵摇（船头上下点头）、横摇（船身左右翻）。相机跟着船动，所以每帧都要把姿态记下来，后面做补偿。

---

## 第 1 章 环境与目录

### 1.1 关键路径速查

| 项 | 路径 |
| --- | --- |
| Unity 编辑器 | `~/Unity/Hub/Editor/2022.3.61f1/Editor/Unity` |
| Unity 工程 | `~/sim2wass/sim` |
| Python 环境 | `~/miniconda3/envs/sim2wass/bin/python` |
| WASS 构建（含条带法） | `~/sim2wass/stripwass/build/` |
| **仿真参数文件** | `~/sim2wass/configs/sim.env` |
| 一条命令跑仿真 | `~/sim2wass/scripts/run_sim.sh` |
| 图形界面 | `~/sim2wass/scripts/run_gui.sh` |

Unity 请用 `~/sim2wass/scripts/open_unity.sh` 启动，**不要走 Unity Hub**。本机装的是 Unity 中国版（版本号带 `c1` 后缀），Hub 会把这个编辑器注册成不带 `c1` 的版本号，于是每次都误报"项目要求的版本未安装"。工程本身没问题。

### 1.2 目录各是干什么的

| 目录 | 内容 | 你会不会改它 |
| --- | --- | --- |
| `sim/` | Unity 工程本体。我们的代码在 `sim/Assets/Sim2Wass/` | 改代码时 |
| `sim/Assets/Sim2Wass/Scripts/` | 运行时组件（相机、记录器、真值采样等） | 改功能时 |
| `sim/Assets/Sim2Wass/Editor/` | 编辑器脚本（场景构建、批量导出入口） | 加参数时**必改** |
| `sim/Assets/Sim2Wass/Scenes/PaperB.unity` | 主场景。**由脚本自动生成，别手动编辑** | 不要改 |
| `thirdparty/crest/` | Crest 上游仓库（冻结参考，用来比对和更新） | 基本不动 |
| `thirdparty/wass/` | WASS 上游仓库 | 基本不动 |
| `stripwass/` | 我们改过的 WASS（加了条带法） | 改匹配算法时 |
| `tools/` | Python 工具链（标定 XML、真值网格、统计） | 改数据处理时 |
| `gui/` | PySide6 桌面工具（六页，覆盖全流程） | 想加界面功能时 |
| `configs/` | 参数文件 `sim.env` | **经常改** |
| `datasets/` | 每次导出的数据集 | 只读，别手改 |
| `runs/` | GUI 和新流程的输出 | 只读 |
| `scripts/` | 各种 shell / Python 脚本 | 加流程时 |
| `docs/` | 文档 | 写文档时 |
| `logs/` | Unity 构建与导出日志 | 排错时看 |

### 1.3 环境是否就绪

三条命令确认一遍：

```bash
ls ~/Unity/Hub/Editor/2022.3.61f1/Editor/Unity     # Unity 在不在
~/miniconda3/envs/sim2wass/bin/python -c "print('py ok')"   # Python 环境
ls ~/sim2wass/stripwass/build/wass_stereo/wass_stereo       # WASS 编译好了没
```

三条都有输出就说明环境没问题。如果 Unity 不在，跑 `scripts/01_install_unity.sh`（需要 sudo，只用来装 Hub 的 apt 包）。如果第一次打开工程、还没导入资源，跑 `scripts/02_open_project.sh`，它会批处理完成包解析和资源导入，耗时可能很久（要下 36 个 Unity 包）。

---

## 第 2 章 第一次跑通

### 2.1 四步走完整个流程

```bash
cd ~/sim2wass

# 第 1 步：仿真导出（Unity 构建场景 + 渲染导出）
./scripts/run_sim.sh

# 第 2 步：整理成 WASS 输入（标定 XML + 真值网格 + 统计量）
~/miniconda3/envs/sim2wass/bin/python tools/build_dataset.py datasets/paperb_run_000

# 第 3 步：WASS 立体重建
./scripts/run_wass_sequence.sh datasets/paperb_run_000 wass_run 32

# 第 4 步：网格化 + 对比看结果（这两步建议直接用 GUI 点）
./scripts/run_gui.sh
```

第一次建议就用 GUI（`run_gui.sh`），六个页面按顺序点过去，每一步的日志都能在界面上看到，比敲命令直观。第 4 步（网格化与对比）的手工命令见 `docs/howto.md` 第 5、6 节。

### 2.2 每一步应该看到什么

**第 1 步会打开一个 Unity 窗口**，别关它。它会跑完 30 帧预热加 32 帧记录，然后自己退出。终端里会打印生效参数，结尾提示输出目录。

注意这一步分两小步：先 `-batchmode` 构建场景（把参数写进场景文件），再开图形界面真正渲染。**参数改动只有经过构建才生效**，所以别单独跑导出那一步。

**第 2 步**会打印数据集信息（分辨率、帧数、基线）、生成六个标定 XML、真值网格 netCDF，最后报告真值浪高：

```
Hs(全谱)   = 1.975 m
Hs(带限)   = 1.9xx m
Tp = 5.33 s   Tz = ...
```

把这几个数字记下来，后面重建结果要和它们比。

**第 3 步**逐帧跑 `wass_prepare` 和 `wass_stereo`，终端会有进度条。32 帧大概几分钟。

### 2.3 产出的东西长什么样

```
datasets/paperb_run_000/
├── input/cam0/00000000.png ...     左相机图像
├── input/cam1/00000000.png ...     右相机图像
├── metadata/poses.json             每帧相机位姿 + 船体姿态
├── metadata/imu.json               约 50 Hz 机体系比力 + 角速度
├── manifest.json                   内参、基线、帧率、坐标系约定
├── truth/Z_meters.bin              真值波面立方体 (帧, Ny, Nx) float32
├── truth/grid.json                 真值网格定义
├── truth/buoy.json                 定点浮标垂荡时序
├── truth/gridded.nc                （第 2 步生成）WASS 格式的真值
├── truth/stats.json                （第 2 步生成）浪高统计
├── config/*.xml                    （第 2 步生成）WASS 标定
├── config/stereo_config.txt        （第 2 步生成）立体匹配参数
├── params.json                     本次生效的全部仿真参数
└── sim.env                         参数文件原样备份
```

`params.json` 和 `sim.env` 是自动留档的，以后想复现某次实验看这两个文件就够了，不用回忆当时改了什么。

---

## 第 3 章 代码地图

### 3.1 先记住一件事

**`PaperB.unity` 是脚本生成的，不是手搭的。**

`Editor/BuildPaperBScene.cs` 每次运行都会从 Crest 的演示场景重新造一遍场景，然后覆盖保存。所以：

- 你在 Unity 编辑器里手动拖出来的改动，下次构建就没了；
- 想永久改相机位置、船速、网格大小，**改的是 `configs/sim.env`**，不是场景；
- 想加一个新的组件，**必须在 `BuildPaperBScene.cs` 里 AddComponent**，不能只在编辑器里挂。

这一条理解错了会浪费很多时间。

### 3.2 文件总览

| 文件 | 行数 | 一句话作用 |
| --- | --- | --- |
| `Scripts/PinholeCameraModel.cs` | 80 | 内参 → Unity 投影矩阵 |
| `Scripts/CameraRig.cs` | 213 | 造相机、控制基线俯角、管 RenderTexture |
| `Scripts/AttitudeRecorder.cs` | 140 | 逐帧记录船体位置与姿态 |
| `Scripts/VesselPath.cs` | 173 | Catmull-Rom 曲线，按弧长匀速求值 |
| `Scripts/VesselPathController.cs` | 161 | 让船沿曲线走，但保留波浪响应 |
| `Scripts/TruthGridSampler.cs` | 145 | 在船前方规则网格上采波面真值 |
| `Scripts/FixedBuoySampler.cs` | 163 | 世界固定点浮标，产出欧拉时间序列 |
| `Scripts/StereoRecorder.cs` | 545 | **主控**：固定时间步、出图、写元数据 |
| `Editor/BuildPaperBScene.cs` | 670 | **场景构建器 + 所有参数的唯一入口** |
| `Editor/OpenDemo.cs` | 59 | 打开 Crest 演示场景看效果 |
| `Editor/SceneInspect.cs` | 161 | 导出场景层级与组件清单（排错用） |
| `Editor/SmokeTest.cs` | 355 | 冒烟测试：验证四条基础链路通不通 |

建议的阅读顺序：`BuildPaperBScene.cs`（知道场景怎么搭起来的）→ `StereoRecorder.cs`（知道导出流程）→ `CameraRig.cs`（知道相机怎么配的）→ 其余按需。

### 3.3 逐个讲

#### 3.3.1 `BuildPaperBScene.cs` — 场景构建器

**它做的事**：打开 Crest 的 `boat.unity` 演示场景，解开 prefab 实例、删掉演示用的杂物，挂上我们自己的组件，调好海面和光照，存成 `PaperB.unity`。

**为什么从演示场景改而不是从零搭**：Crest 的 `Ocean` 对象内部组件互相依赖（`OceanRenderer`、各种 LOD 数据、着色器全局参数），从零搭容易漏，而且漏了不报错，只是海面渲染不对。改造法保留了上游验证过的配置。

保留的是 `Ocean`、`OceanInputs/Waves`（FFT 波浪）、方向光、`Objects/BoatProbes`（浮力点驱动的船）。删掉的是演示相机、岸线波浪、以及一堆水面交互和浮体。

**里面的关键方法**：

| 方法 | 作用 |
| --- | --- |
| `Build()` | 总入口，按顺序调用下面这些 |
| `Prune()` | 删演示杂物 |
| `AttachCameraRig()` | 造相机支架、设基线俯角 |
| `AttachAttitudeRecorder()` | 挂姿态记录器 |
| `ConfigureOceanRenderer()` | 关掉"跟随场景视图相机"（否则 Game 视图看不到水） |
| `TuneRendering()` | 调海面法线强度、太阳高度角 |
| `TuneWaves()` | 设风速、浪向、波面倍率 |
| `BuildVesselPath()` | 造一条默认缓弧路径 |
| `AttachMotionAndRecorder()` | 挂路径控制器、记录器、真值网格、浮标 |
| `RunRecord()` | 批量导出的入口：打开场景 → 开自动记录 → 进播放模式 |
| `VerifyOceanBinding()` | 校验海面是围绕我们相机生成的 |
| `InspectBoat()` | 打印船体几何（排错用） |

**所有参数的唯一入口在这里**。文件里的 `EnvFloat("SIM2WASS_xxx", 默认值)` 就是"从环境变量读，读不到用默认值"。`scripts/run_sim.sh` 负责把 `configs/sim.env` 的内容导成环境变量再启动 Unity。

**你会在这里改什么**：加新参数、加新组件、改参数默认值。

#### 3.3.2 `PinholeCameraModel.cs` — 相机内参

**它做的事**：把 OpenCV 风格的相机内参（`fx, fy, cx, cy`）转成 Unity 用的投影矩阵。

**为什么需要专门一个文件**：两个引擎的图像坐标约定不一样。OpenCV 原点在左上角、`v` 向下；Unity 视口原点在左下角、`y` 向上。所以 `cx` 不变，**`cy` 必须翻转**：

```
cy_unity = height - cy_opencv = 1242 - 622.896 = 619.104
```

这个坑很隐蔽——搞错了画面不会崩，只是主点偏了，重建结果慢慢变差，很难定位。

**关键字段**（论文 B 的参数）：

```
width = 2208, height = 1242
fx = 1896.741, fy = 1893.687
cx = 1112.940, cy = 622.896
```

注意 `cx` 相对画面中心（1104）偏了约 9 像素。为什么不用 Unity 的 `fieldOfView`？因为 FOV 表达不了非居中的主点。所以 `CameraRig` 是直接覆盖 `Camera.projectionMatrix`。

`distortion` 字段预留给畸变系数（OpenCV 顺序 `k1 k2 p1 p2 k3`），目前全零，因为仿真渲染没有镜头畸变。**接真实数据时这里要填**。

**你会在这里改什么**：换相机时改 `PaperB()` 里的内参。

#### 3.3.3 `CameraRig.cs` — 相机支架

**它做的事**：在船体下造 1 或 2 台相机，配好投影矩阵和 RenderTexture。

**关键字段**：

| 字段 | 默认 | 作用 |
| --- | --- | --- |
| `Baseline` | 2.0 | 双目基线（米）。**0 表示单目** |
| `PitchDeg` | 32 | 向下俯角（度）。正值 = 镜头朝下 |
| `ApplyProjectionMatrix` | true | 用内参覆盖 Unity 自动投影矩阵 |
| `CreateRenderTextures` | true | 建与分辨率一致的离屏纹理 |
| `RenderToScreen` | true | 输出到屏幕（预览用）；导出时切成 false |

**三个设计细节值得知道**：

第一，`cam0` 被标成 `MainCamera`。原因是 Crest 的 Viewpoint 会回退到 `Camera.main`，如果没标，海面细节会围绕错误的相机生成。`cam1` 故意不标，避免 `Camera.main` 取到它。

第二，`LateUpdate` 里每帧重新应用投影矩阵。因为 Unity 在 FOV 或 aspect 变化时会重算投影矩阵，覆盖掉我们的值。

第三，RenderTexture **必须开抗锯齿（antiAliasing = 4）**。仿真的泡沫点和镜面高光是亚像素级细结构，不开抗锯齿会产生混叠，而且左右两台相机的亚像素采样相位不同，混叠图案对不上——图像看起来"有高频纹理"，但左右图不相关，立体匹配直接崩掉（实测 SGBM 输出像素级噪声、连通域碎成几千块）。真实相机的镜头光学低通不会出现这个问题。

**你会在这里改什么**：一般不用改代码，改 `configs/sim.env` 里的 `BASELINE` / `PITCH` / `CAMY` / `CAMZ` 就够了。

#### 3.3.4 `AttitudeRecorder.cs` — 姿态记录

**它做的事**：每帧记下船的**世界位置**和**四元数**，并派生出偏航/纵摇/横摇三个欧拉角。

**为什么同时存四元数和欧拉角**：四元数没有约定歧义，永远可以重算出欧拉角；反过来不行。所以即便以后发现欧拉角约定要调整，也不用重跑仿真。

角度约定（Unity 口径）：

```
yawDeg   绕世界 Y 轴，0 = 世界 +Z 方向
pitchDeg 绕（偏航后的）X 轴，正值 = 船头朝下
rollDeg  绕（偏航+纵摇后的）Z 轴，正值 = 船体顶部向左倾
```

`Decompose()` 的做法是：先取船头方向在水平面的投影得到偏航，再去掉偏航分量，剩下的就只含纵摇和横摇了。

**你会在这里改什么**：基本不用。

#### 3.3.5 `VesselPath.cs` + `VesselPathController.cs` — 船的动线

这两个配合工作，一个描述"走哪条路"，一个负责"怎么走"。

**`VesselPath.cs`** 实现 Catmull-Rom 插值曲线。没用 Crest 自带的 Spline，也没引 Unity Splines 包（工程里没装），自己写的好处是接口可控、零依赖。

关键设计是**按弧长参数化**。如果直接按曲线参数 `t` 插值，曲线密的地方船会变慢。所以它预先把曲线离散成弧长查找表，`EvaluateByDistance(s)` 按走过的米数求位置，`TangentByDistance(s)` 求切线方向。

编辑方式很直观：路径对象下面的 `Point0..Point6` 子物体就是控制点，在场景视图里拖动它们就能改成任意曲线。Scene 视图里会画橙色曲线和黄色控制点（`OnDrawGizmos`）。

**`VesselPathController.cs`** 是重点，它的取舍值得理解：

**它只控制水平方向和偏航，竖直方向完全交给浮力物理。** 这样船沿曲线行进的同时，横摇、纵摇、升沉仍然由波浪驱动——这三样正是姿态补偿需要的数据。如果改成纯运动学直接摆位姿，就丢掉了波浪响应，也就失去了"船在浪中"的物理意义。

| 字段 | 默认 | 作用 |
| --- | --- | --- |
| `Speed` | 6 | 航速（米/秒） |
| `Mode` | Once | 走完停、循环、还是往返 |
| `PositionGain` | 2 | 位置误差的比例增益，越大跟得越紧但会抖 |
| `MaxSpeedFactor` | 1.5 | 速度上限相对 `Speed` 的倍数 |
| `MaxCorrectionDistance` | 5 | 误差限幅（米），防止路径点突变时速度指令爆掉 |
| `HeadingGain` / `HeadingDamping` | 3 / 3 | 偏航 PD 控制的 P 和 D |
| `MaxYawRateDeg` | 30 | 最大偏航角速度（度/秒） |

实现上有个细节：水平方向**直接命令速度**，不用 `AddForce`——因为浮力会与推力对抗，导致船漂移。偏航用**角加速度**（`AddTorque`）而不是直接改 `angularVelocity`，否则会破坏波浪引起的横摇纵摇。

还有一个坑写在注释里：**走到路径终点后不能停止控制**。原本 `Mode = Once` 到终点就 `return`，结果水平与偏航控制全停，而 `BoatProbes` 只管升沉和纵摇横摇，**偏航是没有阻尼的**，船被波浪力矩越推越偏。实测 2.5 秒内偏航从 26° 漂到 66°。现在改成到终点后继续施加控制，保持位置和航向。

#### 3.3.6 `TruthGridSampler.cs` — 波面真值网格

**它做的事**：在船前方的规则网格上用 Crest 的批量查询接口采样水面高度，作为重建结果的对照真值。

**网格定义在船体水平坐标系里**：`X` 朝船头，`Y` 朝右舷，单位米。默认 60×60 = 3600 个点，覆盖 20×20 米，中心在船前 25 米。

**两个硬约束**：

第一，**Crest 的批量查询有上限**。默认 `MAX_QUERY_COUNT_DEFAULT = 4096`，而且船体浮力（`BoatProbes`）自己也占名额，所以网格点数要留余量，默认取 3600。想提高分辨率就得调大 `SimSettingsAnimatedWaves` 的 `MaxQueryCount`，而且**必须在进入播放前改好**，因为查询缓冲在初始化时就分配了。

第二，**查询是异步双缓冲的**。`Query()` 提交本帧查询点的同时，返回的是**上一帧提交**对应的结果。所以配对关系是"本帧拿到的数据属于上一帧"。`StereoRecorder` 里用 `_pendingTruthFrame` 处理这个错位，如果你自己写调用代码，一定要按这个语义配对，否则真值和图像会错开一帧。

**你会在这里改什么**：改 `configs/sim.env` 里的 `TRUTH_FWD` / `TRUTH_SIZEX` / `TRUTH_SIZEY` / `TRUTH_NX` / `TRUTH_NY`。

#### 3.3.7 `FixedBuoySampler.cs` — 定点浮标

**它为什么存在**：真值网格是**船体坐标系**的。船一前进，同一个网格下标对应的世界位置就变了，变成"随船移动的探针"，测出来的时间序列不是欧拉观测。短记录（几十帧）下这会让统计的浪高明显偏低——实测空间真值 1.75 m，网格时序只有 0.84 m。

定点浮标补上这一块：记录开始时按船的位置锚定在世界坐标，之后船开走、浮标不动，得到干净的定点垂荡时序。

默认布放 5 个浮标，在船前 25±5 米、横向 12~20 米（左右两侧交替）。**横向偏移不能小于约 10 米**，因为船体的 `SphereWaterInteraction` 会把周围约 10 米内的水面抬高约 1 米，浮标落在扰动区里真值就被污染了。

**约束**：Crest 的碰撞查询域只有视点周围约 ±250 米。船开太远，浮标会飘出可查询范围。记录器会在日志里按 `MaxValidDistance`（默认 200 米）报警。所以**做长记录（比如 300 帧）必须把船速降下来**，比如 `SPEED=1` 时 150 秒只走 150 米。

#### 3.3.8 `StereoRecorder.cs` — 主控

**它做的事**：进入播放后按固定时间步逐帧出图、同步记录位姿与姿态、采真值、写元数据，最后自动退出。整个导出流程由它编排。

**关键字段**：

| 字段 | 默认 | 作用 |
| --- | --- | --- |
| `RunName` | paperb_run_000 | 输出子目录名 |
| `FrameCount` | 60 | 记录多少帧 |
| `DeltaTime` | 0.5 | 采样周期（秒），0.5 = 2 Hz |
| `WarmupFrames` | 30 | 开始记录前空跑多少帧，等海面和船稳定 |
| `WriteCam1` | true | 是否导出右相机 |
| `AutoStartOnPlay` | false | 进播放模式就自动记录（手动预览时不会误触发） |
| `QuitWhenDone` | false | 记完退出（批处理用） |

**三个核心实现决定**：

**不手动调 `cam.Render()`**，而是在 `WaitForEndOfFrame` 之后读回相机已经渲染好的 RenderTexture。这样走正常渲染管线，Crest 的海面 LOD 更新顺序才对。

**用 `Time.captureFramerate` 固定时间步，绝不动 `Time.fixedDeltaTime`**。这是踩过大坑的：最初把 `fixedDeltaTime` 也设成采样周期 0.5 秒，结果船的位置直接飙到 1e15 量级——浮力本质是弹簧系统，0.5 秒的显式积分必然发散。正确做法是只设 `captureFramerate = N`，此时每帧 deltaTime = 1/N，Unity 会自动执行 `(1/N)/fixedDeltaTime` 次物理步，物理既稳定、采样又是固定步长。

**每帧同时落盘左右图、相机位姿、船体姿态和 IMU 同步索引**。位姿与四元数存在
`metadata/poses.json`；高频物理步 IMU 存在 `metadata/imu.json`，manifest 记录坐标与单位。

**产出**：`input/cam0|cam1/*.png`、`metadata/poses.json`、`metadata/imu.json`、
`manifest.json`、`truth/Z_meters.bin`、`truth/grid.json`、`truth/buoy.json`。

**你会在这里改什么**：改 `configs/sim.env` 里的 `FRAMES` / `DT` / `WARMUP` / `RUNNAME` / `WRITE_CAM1`。

#### 3.3.9 `Editor/` 下的辅助工具

| 文件 | 什么时候用 |
| --- | --- |
| `OpenDemo.cs` | 想直接看 Crest 原始演示场景时 |
| `SceneInspect.cs` | 怀疑场景结构不对，想把层级和组件清单导出来看 |
| `SmokeTest.cs` | 环境刚搭好，想验证"海面在动、相机能出图"这四条基础链路 |

冒烟测试的命令：

```bash
U=~/Unity/Hub/Editor/2022.3.61f1/Editor/Unity
$U -batchmode -quit -projectPath ~/sim2wass/sim \
   -executeMethod Sim2Wass.EditorTools.SmokeTest.Run -logFile -
```

---

## 第 4 章 Python 侧与图形界面

仿真导出的是一堆原始文件，还不能直接喂给 WASS。Python 这一侧负责整理和后续分析。

### 4.1 `tools/build_dataset.py` — 数据集整理

一条命令，做三件事：

```bash
~/miniconda3/envs/sim2wass/bin/python tools/build_dataset.py datasets/paperb_run_000
```

| 步骤 | 调用 | 产出 |
| --- | --- | --- |
| 1 | `sim2wass_tools/calib.py` | `config/*.xml`（内参、畸变、外参）+ `stereo_config.txt` |
| 2 | `sim2wass_tools/truth.py` | `truth/gridded.nc`（对齐 wassgridsurface 格式的真值） |
| 3 | `sim2wass_tools/stats.py` | `truth/stats.json`（Hs、Tp、Tz、一维谱、带限 Hs） |

三个模块的分工：

- `calib.py`：从 `manifest.json` 生成 WASS 要的标定 XML。外参固定为"右相机相对左相机平移 `-B`"，所以**不需要**跑 `wass_match` 和 `wass_autocalibrate`。
- `truth.py`：把 `truth/Z_meters.bin` 这个裸二进制立方体包成 netCDF，字段名对齐 WASS 的网格化工具。
- `stats.py`：算波浪统计量。注意它同时给"全谱 Hs"和"带限 Hs"，两者不一样，对比时要用对。

### 4.2 `scripts/` 下的流程脚本

| 脚本 | 作用 |
| --- | --- |
| `01_install_unity.sh` | 装 Unity Hub 与编辑器（需要 sudo） |
| `02_open_project.sh` | 首次打开工程，批处理完成资源导入 |
| `open_unity.sh` | 启动编辑器（绕过 Hub 的版本误报） |
| `run_sim.sh` | **仿真导出主入口**：构建场景 + 渲染导出 |
| `run_wass_sequence.sh` | 逐帧跑 WASS 重建 |
| `sweep_strip.sh` | 条带法参数扫描 |
| `sweep_sea_states.sh` | 多海况扫描（按风速批量建数据集） |
| `compare_result.py` | 真值 vs 重建的对比 |
| `run_gui.sh` | 启动图形界面 |

`run_sim.sh` 有几个很实用的开关，值得记住：

```bash
./scripts/run_sim.sh --print              # 只打印当前生效参数，不跑
./scripts/run_sim.sh --build-only         # 只重建场景（改了几何想先看画面）
./scripts/run_sim.sh --record-only        # 只导出（场景没动过）
./scripts/run_sim.sh -c configs/xxx.env   # 换一份参数文件
SIM2WASS_BASELINE=3.0 ./scripts/run_sim.sh  # 临时覆盖一个值
```

它还会做两件贴心的事：把生效参数存进 `datasets/<运行名>/params.json`，并把参数文件原样复制一份。另外它会自动检测有没有别的 Unity 实例占着工程，以及清理上次批处理被强杀留下的锁文件。

### 4.3 `gui/` — 桌面工具

六页界面，覆盖全流程：

| 页 | 做什么 |
| --- | --- |
| ⓪ 仿真导出 | 构建场景 + 导出数据（表单就是 `configs/sim.env`） |
| ① 数据集整理 | 相当于 `build_dataset.py` |
| ② 立体重建 | `wass_prepare` + `wass_stereo` |
| ③ 网格化 | `wassgridsurface` setup + grid |
| ④ 对比 | 真值 vs 重建的浪高与三维波面 |
| ⑤ 参数扫描 | 笛卡尔积批量跑"重建 → 网格化 → 对比" |

分层是 `pipeline.py`（纯流程，可无界面调用）、`viz.py`（画图）、`widgets.py`（日志面板和后台线程）、`main.py`（界面）。

用第 ⓪ 页之前**先关掉手动打开的 Unity 编辑器**，否则工程被占用、批处理会拒绝启动。还有一点：Unity 的批处理没法中途取消，点了就只能等它跑完。

---

## 第 5 章 参数详解

所有仿真参数都在 `configs/sim.env` 里，格式是 `KEY=VALUE`，`#` 后面是注释。改完跑 `run_sim.sh` 就生效（它会自动先重建场景）。

### 5.1 三个最值得先动的参数

如果只让你记三个，就是这三个：

| 参数 | 默认 | 它控制什么 | 调大会怎样 | 调小会怎样 |
| --- | --- | --- | --- | --- |
| `SIM2WASS_BASELINE` | 2.0 m | 双目基线，决定深度精度 | 深度精度变好、可测更远，但左右图差异变大，可能匹配失败 | 远处波面的深度误差超过波高本身，重建变成噪声 |
| `SIM2WASS_PITCH` | 32° | 镜头俯角，决定看哪一段水面 | 看得更近、深度误差更小，但船体容易进入画面 | 看得更远，但远处一个像素对应的深度误差急剧放大 |
| `SIM2WASS_WIND_SPEED` | 150 km/h | 海浪能量，决定浪有多高 | 波面起伏大、信噪比好 | 海面太平缓，立体匹配找不到可用纹理 |

为什么基线这么关键？因为立体视觉的深度误差是这样传播的：

```
ΔZ = Z² / (f · B) · Δd
```

`Z` 是距离、`f` 是焦距、`B` 是基线、`Δd` 是视差误差。注意 `Z` 是**平方**——距离翻倍，深度误差变四倍。

拿默认值算一下（`f ≈ 1896.7 px`、`B = 2.0 m`）：20 米处的深度误差约 0.11 米/像素，而浪面起伏（σ）约 0.5 米，还有余量。但如果基线只有 0.8 米，20 米处的可用距离上限就只有 12 米左右，观测区基本全在范围外，重建出来就是噪声。**这就是为什么工程里基线从 0.8 米提到了 2.0 米。**

### 5.2 观测几何这一组

| 参数 | 默认 | 说明 | 调整建议 |
| --- | --- | --- | --- |
| `SIM2WASS_BASELINE` | 2.0 | 基线（米），0 表示单目 | 论文 B 用 1.87~2.55 m；别低于 1.5 |
| `SIM2WASS_CAMY` | 7.5 | 相机离甲板高度（米） | 抬高能看见更近的水面，但船体更容易入画 |
| `SIM2WASS_CAMZ` | 3.0 | 相机沿船头方向的位置（米） | 船体包围盒 `z ∈ [-8.0, 8.28]`，船头是 `+Z` |
| `SIM2WASS_PITCH` | 32 | 俯角（度），正 = 朝下 | 见上表 |

这一组的物理含义是"相机能看见哪一片水"。32° 俯角配 7.5 米高度，画面覆盖约 6~30 米，船体零遮挡。三者是联动的：压低镜头看近处会更清楚，但船体挡住视野；抬高相机能缓解遮挡，但相机装太高不符合实际。

**改完怎么验证**：跑 `--build-only`，然后 `open_unity.sh --scene PaperB` 按播放键看画面。重点看船体有没有入画、水面占画面多大比例。

### 5.3 海况与光照这一组

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `SIM2WASS_WIND_SPEED` | 150 | 风速（km/h，0~150）。波谱能量的注入源 |
| `SIM2WASS_WAVE_WEIGHT` | 1.0 | 波面位移倍率，浪高近似线性随它变 |
| `SIM2WASS_WIND_DIR` | 0 | 主浪向（度，-180~180） |
| `SIM2WASS_SUN_ELEV` | 45 | 太阳高度角（度） |
| `SIM2WASS_SUN_AZIM` | 289 | 太阳方位角（度） |
| `SIM2WASS_NORM_STRENGTH` | 1.5 | 海面细节法线强度 |
| `SIM2WASS_NORM_SCALE` | 80 | 细节法线的重复频率 |

这里有两个不那么直观但很重要的点。

**为什么风速之外还要有 `WAVE_WEIGHT`**：Crest 的风速上限写死在 150 km/h，光靠它覆盖不到论文要求的 0.2~2.5 米浪高范围。`WAVE_WEIGHT` 是直接乘在 FFT 波面上的倍率，用它把范围拉开。想扫海况时两个一起用，导出后看 `truth/stats.json` 里的 `hs_full_m` 标定实际浪高。

**为什么太阳高度角要从 9° 改成 45°**：Crest 演示场景的太阳在 9°，低角度会把镜面反射全挤在地平线附近，形成一条过曝白带。这条白带和它旁边过于平滑的深蓝水面，转成灰度后都是没有高频变化的中灰色——SGBM 是块匹配，窗口内必须有可区分的明暗变化，平滑渐变给不出。把太阳抬到 45° 能把镜面反射铺开，水面才出现可用的纹理。

`NORM_STRENGTH` 和 `NORM_SCALE` 是配套的：调大让水面出现高频明暗供匹配使用，但过大会变成一片噪点，反而破坏大尺度波形的连续性。

### 5.4 记录这一组

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `SIM2WASS_SPEED` | 6 | 航速（米/秒） |
| `SIM2WASS_FRAMES` | 32 | 记录帧数（论文 B 用 300） |
| `SIM2WASS_DT` | 0.5 | 采样周期（秒），0.5 = 2 Hz |
| `SIM2WASS_WARMUP` | 30 | 预热帧数，等海面和船稳定 |
| `SIM2WASS_RUNNAME` | paperb_run_000 | 输出目录名，落在 `datasets/<名字>/` |
| `SIM2WASS_WRITE_CAM1` | 1 | 是否导出右相机。跑 WASS 立体时必须为 1 |

`DT` 决定了能解析的最高波浪频率：奈奎斯特频率 = `1/(2·DT)`。`DT = 0.5` 对应 1.0 Hz，也就是周期短于 1 秒的波动采不到。论文 B 用的就是 2 Hz。

`SPEED` 和 `FRAMES` 有个联动：总航程 = `SPEED × FRAMES × DT`。默认 6 m/s × 32 帧 × 0.5 s = 96 米。做 300 帧的长记录时如果用同样的 6 m/s，总航程 900 米，**定点浮标早就飘出 Crest 的查询域（约 ±250 米）了**。所以长记录要把速度降到 1 m/s 左右。

### 5.5 真值网格这一组

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `SIM2WASS_TRUTH_FWD` | 25 | 网格中心在船前方多少米 |
| `SIM2WASS_TRUTH_SIZEX` / `SIZEY` | 20 / 20 | 网格覆盖范围（米） |
| `SIM2WASS_TRUTH_NX` / `NY` | 60 / 60 | 网格点数 |

**一条硬约束**：`TRUTH_FWD - TRUTH_SIZEX/2 ≥ 15`。也就是说网格整片都要落在船体扰动区之外。船的 `SphereWaterInteraction` 会把周围约 10 米内的水面抬高约 1 米，而且这是持续偏移不是尖峰，混进统计会让真值浪高虚高——实测从 0.73 米变成 1.75 米。

**另一条**：网格要大致落在相机的有效观测区内，否则真值和重建根本不在看同一片水，对比没有意义。相机在 7.5 米高、32° 俯角时覆盖约 6~30 米，所以取前向 15~35 米是合理的。

**点数上限**：`NX × NY` 超过 4096 会撞上 Crest 批量查询的环形缓冲上限（而且船体浮力也占名额）。60×60 = 3600 是留了余量的选择。

### 5.6 定点浮标这一组

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `SIM2WASS_BUOY_COUNT` | 5 | 浮标个数 |
| `SIM2WASS_BUOY_FWD` | 25 | 前向中心距离（米） |
| `SIM2WASS_BUOY_SPREAD` | 10 | 前向散布范围（米） |
| `SIM2WASS_BUOY_LATOFF` | 12 | 横向基准偏移（米） |
| `SIM2WASS_BUOY_LATERAL` | 8 | 横向额外散布（米） |
| `SIM2WASS_BUOY_MAXDIST` | 200 | 超过这个距离读数不可信（会报警） |

横向偏移必须大于船体扰动区半径（约 10 米），否则船沿路径经过浮标旁边时会把附近水面抬高，污染真值。默认 12 米是留了余量的。

每个浮标占一次 Crest 批量查询名额，和真值网格共用 4096 的上限，所以别开太多，几个就够。

### 5.7 参数改动速查表

| 你想要的 | 改这个 |
| --- | --- |
| 重建精度不够、远处是噪声 | 调大 `BASELINE`，或调大 `PITCH` 把观测拉近 |
| 船体挡住画面了 | 调小 `PITCH`，或调大 `CAMY` |
| 海面太平、匹配不上 | 调大 `WIND_SPEED` 或 `WAVE_WEIGHT` |
| 海面太乱、连不成片 | 调小 `WAVE_WEIGHT`，或检查 `NORM_STRENGTH` 是否过大 |
| 想跑更长的记录 | 调大 `FRAMES`，同时把 `SPEED` 降下来 |
| 想复现论文的采集频率 | 保持 `DT = 0.5` |
| 真值浪高异常偏高 | 检查 `TRUTH_FWD - TRUTH_SIZEX/2` 是否 ≥ 15 |
| 浮标读数跳到 null | 浮标飘出查询域了，降 `SPEED` 或减 `FRAMES` |
| 只想练单目 | `WRITE_CAM1=0`（省一半磁盘和编码时间） |

---

## 第 6 章 坐标系、单位与时间

这一章看着枯燥，但它是最容易出错的地方。前面几个"莫名其妙"的 bug 基本都来自这里。

### 6.1 四套坐标系（这里最容易搞混）

工程里同时存在四套坐标系，它们的方向约定**互不相同**，混用会得到"看起来能跑但结果不对"的 bug。

| 名字 | 轴向约定 | 用在哪 |
| --- | --- | --- |
| 世界坐标系 | Unity 左手系，`Y` 向上，单位米 | 船的绝对位置、相机位姿 `poses.json` |
| 船体**物体**的局部系 | `+Z` 朝船头、`+Y` 朝上（Unity 物体的惯例） | `CAMZ` 参数、船体包围盒、相机子物体的挂点 |
| 真值网格的**船体水平系** | `X` 朝船头、`Y` 朝右舷（水平面内） | `TRUTH_*` 参数、`truth/grid.json`、浮标布放 |
| WASS 的**海面坐标系** | **`y` 为负表示向前**，近场 `y ≈ 0` | `wassgridsurface` 的 `area_center_y` |

注意头两行的区别：船体物体的局部系是 `+Z` 朝船头（Unity 的惯例，物体"朝向"就是 `+Z`），而真值网格用的是水平的 `X` 朝前 `Y` 朝右。所以 `CAMZ = 3.0` 指的是"沿船头方向 3 米"，而真值网格的前向偏移写作 `TRUTH_FWD`，两者方向一致但字段名和轴名不同。

最阴的是最后一条。WASS 的海面坐标系 `y` 为负表示向前，和真值网格的 `X` 为正表示向前**方向相反**。做网格化配置时如果把符号搞反，网格会落在点云外面，现象是"重建点云为空"或者对比结果荒谬。`docs/howto.md` 第 5 节也专门提了这一点。

浮标布放用的是真值网格那套（船体水平系）：前向 `ForwardOffset ± ForwardSpread/2`，横向 `±(LateralOffset + t·LateralSpread)`，左右两侧交替放置。

### 6.2 图像坐标系

只要记住 OpenCV 和 Unity 的 `v` 轴方向相反、`cy` 要翻转就够了（见 3.3.2）。`cx` 不用动。

### 6.3 真值网格的轴向（一个真踩过的坑）

真值网格的 `X_grid` 沿**列**变化（前向），`Y_grid` 沿**行**变化（横向）。而 WASS 重建出的网格正好相反（`Y_grid` 沿行、`X_grid` 沿列）。

按错轴选区域会得到完全不同的统计量——这个坑真的踩过，一度报出错误的 1.1% 偏差。`scripts/compare_result.py` 已经按正确的轴处理了，自己写分析代码时要小心。

### 6.4 时间

`Time.captureFramerate = N` 表示"让引擎以为每帧耗时 1/N 秒"，从而把采样步长固定下来。这是仿真可复现的关键：编辑器里不固定的话能跑到 480 fps，导出的序列没有稳定的时间基准。

物理步长（`Time.fixedDeltaTime`）是另一回事，**不要动它**。Unity 会自动在一个采样间隔里跑多个物理步。

---

## 第 7 章 常见任务怎么做

### 7.1 换一种海况

```bash
# 方式一：改文件
vim configs/sim.env      # 改 SIM2WASS_WIND_SPEED 和 SIM2WASS_WAVE_WEIGHT
./scripts/run_sim.sh

# 方式二：批量扫多个海况
./scripts/sweep_sea_states.sh --frames 300 60 100 150 150:2.0 150:3.5
```

第二种会给每个组合建一个数据集目录，名字带风速和倍率。**实际浪高不是风速的线性函数**，跑完看各自的 `truth/stats.json` 里的 `hs_full_m` 才能标定。

### 7.2 改成单目

把 `SIM2WASS_WRITE_CAM1=0` 或者 `SIM2WASS_BASELINE=0`。前者只是不导出右图，后者会让 `CameraRig` 真的只造一台相机。练 ViAt 之类的单目流程时省一半磁盘和一半 PNG 编码时间。

### 7.3 换一条船的运动轨迹

路径是生成的，控制点在 `BuildPaperBScene.BuildVesselPath()` 里的 `offsets` 数组。想临时改形状，也可以打开编辑器拖 `VesselPath/Point0..Point6`，但**构建一次就没了**。

要永久改，就改那个数组；只想改速度就改 `SIM2WASS_SPEED`。

### 7.4 换相机（换内参）

改 `PinholeCameraModel.PaperB()` 里的 `fx / fy / cx / cy / width / height`。如果新相机有畸变，还要填 `distortion`。真实数据的话畸变系数从标定文件里来，仿真里保持全零即可。

### 7.5 提高真值网格分辨率

先调大 `TRUTH_NX` / `TRUTH_NY`，但要注意 4096 的上限。真要更高分辨率，得去改 Crest 的 `SimSettingsAnimatedWaves` 里的 `MaxQueryCount`，而且**必须在进入播放前改好**，因为查询缓冲在初始化时就分配了。

### 7.6 加一个新参数

三步：

1. 在 `configs/sim.env` 里加一行 `SIM2WASS_XXX=默认值`（写清注释）；
2. 在 `run_sim.sh` 的 `PARAM_KEYS` 数组里加上这个键名（这样它才会被存进 `params.json`）；
3. 在 `BuildPaperBScene.cs` 里用 `EnvFloat("SIM2WASS_XXX", 默认值)` 读它，赋给对应组件字段。

漏掉第 2 步的话参数照样生效，但不会留档，事后复现不了。

---

## 第 8 章 排错

### 8.1 仿真侧的典型症状

| 现象 | 原因与处理 |
| --- | --- |
| Game 视图显示 `No cameras rendering` | 相机切到了导出模式（`RenderToScreen=false`），属正常 |
| 画面里看不到海 | 检查 `_followSceneCamera` 有没有被关掉；用 `VerifyOceanBinding()` 验证 |
| 改参数后结果没变 | 参数只在**构建场景**时写入，必须走 `run_sim.sh` 或勾"构建 + 导出"；单独 `--record-only` 不生效 |
| 批处理报"另一个 Unity 实例在运行" | 手动开着的编辑器占着工程，先关掉 |
| Unity 卡在启动 | 上次被强杀留下的 `sim/Temp/UnityLockfile`，挪走即可（`run_sim.sh` 会自动处理） |
| 船的位置数值爆炸（1e15 量级） | `fixedDeltaTime` 被设成了采样周期，浮力积分发散 |
| 船到终点后偏航一路漂 | 终点后没有继续施加偏航控制（已修，见 3.3.5） |
| 左右图"看起来有纹理"但匹配全崩 | RenderTexture 没开抗锯齿，混叠图案左右不相关 |
| 浮标读数末段变 null | 船开太远，浮标飘出 Crest 查询域；降速或减帧数 |

### 8.2 重建侧的症状

| 现象 | 原因与处理 |
| --- | --- |
| 点云碎裂、平面拟合失败 | 查外参符号（应为 `-B`）和 `MAX_DISPARITY` 是否覆盖真实视差 |
| 重建点云为空 | 打开 `area_grid.png` 看网格区域是否落在点云之外（通常是坐标系正负号反了） |
| 重建浪高比真值大好几倍 | 几何深度分辨率不够，看 `docs/wass_baseline.md` 的诊断方法 |
| 真值浪高异常偏高 | 真值网格侵入了船体扰动区 |
| 两次导出的浪高对不上 | 统计区域不同。固定 `TRUTH_*` 参数，只用同一个数据集的 `truth/stats.json` |

### 8.3 什么时候用哪个调试工具

| 想知道 | 用什么 |
| --- | --- |
| 场景里到底有什么 | `SceneInspect.Inspect`（导出层级与组件清单） |
| 海面在不在动、相机能不能出图 | `SmokeTest.Run` |
| 海面是不是围绕我们相机生成的 | `VerifyOceanBinding()` |
| 船体几何到底多大 | `InspectBoat()` |
| 这次用的什么参数 | `datasets/<运行名>/params.json` |
| 构建时到底读了哪些值 | `logs/build_scene.txt` |

---

## 第 9 章 术语表与延伸阅读

### 9.1 术语

| 词 | 意思 |
| --- | --- |
| 基线（baseline） | 两台相机光心之间的距离，立体视觉的"尺子" |
| 视差（disparity） | 同一个点在左右图像里的横坐标差，和距离成反比 |
| 真值（ground truth） | 仿真里直接采到的水面高度，用来评价重建结果 |
| 有效波高（Hs / Hm0） | 波高统计量，取最高的三分之一波的平均，也等于 `4√m0` |
| 欧拉观测 | 测点固定、水从旁边流过。反义是"随体观测" |
| 遭遇频率 | 平台运动时测到的频率，带多普勒偏移 |
| 姿态补偿 | 用记录的船体姿态把相机坐标系的结果换算到水平基准 |

### 9.2 工程内文档

| 文档 | 内容 |
| --- | --- |
| `docs/howto.md` | 操作速查表（命令为主） |
| `docs/environment.md` | 环境搭建与踩过的坑 |
| `docs/scene_design.md` | 场景设计与相机几何的推导 |
| `docs/stereo_export.md` | 路径运动与双目导出的实现细节 |
| `docs/wass_baseline.md` | WASS 基线重建链路与深度分辨率诊断 |
| `docs/strip_method.md` | 条带法复现的方法与实现 |
| `docs/strip_sensitivity.md` | 条带法参数敏感性扫描结果 |
| `docs/dynamic_platform_wave_params_report.md` | 动态平台波浪参数解算的可行性分析 |
| `docs/verification.md` | 端到端验证记录 |
| `docs/meeting_report_20261015_sim2wass.md` | 组会汇报（含 WASS 逐步解析） |

### 9.3 外部参考

| 参考 | 说明 |
| --- | --- |
| WASS 原始论文 | Bergamasco 等，*Computers & Geosciences* 2017，doi:10.1016/j.cageo.2017.07.001 |
| 条带法论文 | Yao 等，*Ocean Engineering* 365 (2026) 127350，doi:10.1016/j.oceaneng.2026.127350 |
| Crest 文档 | `thirdparty/crest/` 上游仓库自带的文档 |
| WASS 文档 | `thirdparty/wass/doc/src/render/documentation/`，含匹配器与立体参数的调参指南 |

---

## 附录：一页速查

```bash
# 环境检查
ls ~/Unity/Hub/Editor/2022.3.61f1/Editor/Unity

# 看当前参数
cd ~/sim2wass && ./scripts/run_sim.sh --print

# 完整跑一遍（仿真 + 整理 + 重建）
./scripts/run_sim.sh
~/miniconda3/envs/sim2wass/bin/python tools/build_dataset.py datasets/paperb_run_000
./scripts/run_wass_sequence.sh datasets/paperb_run_000 wass_run 32

# 只想看画面
./scripts/run_sim.sh --build-only
./scripts/open_unity.sh --scene PaperB

# 图形界面
./scripts/run_gui.sh

# 参数扫描
./scripts/sweep_strip.sh datasets/paperb_run_000 32
./scripts/sweep_sea_states.sh --frames 300 60 100 150
```

改参数就改 `configs/sim.env` 这一个文件。改完跑 `run_sim.sh`，它自己会先重建场景再导出。
