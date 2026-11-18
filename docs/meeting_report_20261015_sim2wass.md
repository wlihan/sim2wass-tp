# 组会汇报：船载海浪仿真系统与 WASS 立体重建

**汇报人**：（待填）
**日期**：2026-10-15
**覆盖周期**：2026-09-28 – 2026-10-15
**对应仓库**：`~/sim2wass`（提交 `b3ed749` → `89a6af7`）

---

## 0. 这段时间做了什么

三件事，按依赖顺序排：

1. 用 Unity + Crest 搭起一套船载海浪仿真系统，能同步导出双目图像、相机位姿、船体姿态和波面真值网格。
2. 把仿真数据和 WASS 立体重建链路接通，从"跑不起来"做到"对齐网格分辨率后重建有效波高与真值差 1.1%"。
3. 复现了 Yao et al. 2026 的自适应条带立体匹配，匹配阶段大约 23 倍加速，精度从 1.1% 退化到 2.5%；随后做了参数敏感性扫描。

下面按"仿真系统 → WASS 逐步解析 → 我们的改造与实测"展开。WASS 部分我把每一步的实现方法、以及在文献里能替换它的方法都列了。

---

## 1. 海浪仿真系统（最终版本）

### 1.1 这套系统要解决什么

做船载双目测波，直接上海试的成本太高，而且拿不到真值。所以先做数字孪生：在仿真里造一片已知波场的海面，按目标论文的相机参数拍双目图像，同时把每个时刻、每个位置的真实波高存下来。这样重建精度才有可比对的基准。

定位是"给 WASS 提供带真值的输入"，不是做海面渲染效果。

### 1.2 技术栈与整体结构

| 项 | 选择 |
| --- | --- |
| 引擎 | Unity 2022.3.61f1 |
| 海面 | Crest Water 4（BIRP，MIT 许可） |
| 波浪模型 | `OceanInputs/Waves` 的 ShapeFFT，FFT 合成海面 |
| 浮力 | `Objects/BoatProbes`，多浮力点算力与力矩 |
| 平台 | Ubuntu 24.04.2 + RTX 4080 SUPER 16 GB |

主场景 `sim/Assets/Sim2Wass/Scenes/PaperB.unity`，构建脚本 `Editor/BuildPaperBScene.cs` 可以重复运行，每次从 Crest 上游演示场景重新生成。

### 1.3 为什么是从演示场景改，而不是从零搭

Crest 的 `Ocean` 对象内部组件互相依赖（`OceanRenderer`、各类 LOD 数据、着色器全局参数），从零搭容易漏掉关键组件，而且漏了不会报错，只是海面渲染不对。

改造法的做法：打开 `Crest-Examples/BoatDev/Scenes/boat.unity`，解开 `BoatScene` prefab 实例得到可编辑层级，剪掉演示用杂物，挂上我们自己的相机支架与姿态记录器，另存为 `PaperB.unity`。

保留的是 `Ocean`、`OceanInputs/Waves`、方向光、`BoatProbes`。删掉的是演示相机、岸线波浪、以及一堆水面交互和浮体（`SphereInteraction`、`AddBumpsToWater`、`FloatingObject` 等）。

### 1.4 相机模型：主点必须翻转

目标相机参数（`Scripts/PinholeCameraModel.cs`）：

```
分辨率 2208 × 1242
fx = 1896.741   fy = 1893.687
cx = 1112.940   cy = 622.896
水平视场角 60.403°，垂直视场角 36.312°
```

这里有个最容易埋雷的地方。`cx`/`cy` 是 OpenCV 约定，原点在左上角、v 向下；Unity 的投影矩阵原点在左下角、y 向上。所以 `cx` 不变，`cy` 必须翻转：

```
cy_unity = 1242 - 622.896 = 619.104
```

相机支架不是靠设 `fieldOfView` 来复现内参的，而是直接覆盖 `Camera.projectionMatrix`。原因很实际：论文的 `cx = 1112.940` 相对画面中心 1104 偏了约 9 个像素，用 FOV 表达不出非居中主点。

验证方式是把画面地平线位置和 `cy/height` 对照，实测地平线在纵向 50.1% 处，与 `622.896/1242 = 50.1%` 吻合。

### 1.5 相机装在哪：俯角是双刃剑

相机与船体刚性固连，所以往下压镜头，船体就更多地进画面。实测过四种配置：

| 配置 | 船体遮挡画面比例 | 结论 |
| --- | --- | --- |
| 艏部 2.5 m，俯角 0° | 约 15% | 地平线居中，画面以远处水面为主 |
| 艏部 2.5 m，俯角 8° | 约 35% | 更糟 |
| 艏部 2.5 m，俯角 16° | 约 55% | 更糟 |
| 中前部 4 m，俯角 5° | 0 | 干净，但余量只有约 1° |
| 中前部 5 m，俯角 10° | 0 | 水面占约 78%，选定 |


最终版本按第 3.1 节的深度误差分析又调整了一次：基线 0.8 → 2.0 m、相机高度 5 → 7.5 m、俯角 10° → 32°，观测区从 15–105 m 拉到约 6–30 m。

由于相机与船刚性固连，遮挡比例不随船体晃动变化，不会出现"船时隐时现"的穿帮。

### 1.6 船体运动：自己写曲线，但保留刚体物理

工程里没装 Unity Splines 包，Crest 自带的 Spline 接口耦合较深。所以自己实现了一条 Catmull-Rom 曲线（`Scripts/VesselPath.cs` + `VesselPathController.cs`），零依赖，按弧长参数化保证匀速。编辑方式与 Splines 一致，拖动路径对象下的 `Point` 子物体即可。

控制器只控制水平方向和偏航，竖直方向完全交给浮力。这点是刻意的：如果改成纯运动学直接摆位姿，船就不会随波浪起伏，横摇/纵摇/升沉全丢了，而这三样正是姿态补偿需要的输入。

实现细节上，水平方向直接命令速度（用 `AddForce` 会和浮力对抗导致漂移），偏航用 PD 扭矩控制（直接改 `angularVelocity` 会破坏波浪引起的横摇纵摇）。

### 1.7 双目同步导出

记录器是 `Scripts/StereoRecorder.cs`，两个关键决定：

不手动调 `cam.Render()`，而是在 `WaitForEndOfFrame` 之后读回相机已渲染好的 RenderTexture。这样走正常渲染管线，Crest 的海面 LOD 更新顺序才对。

渲染步长与物理步长解耦，用 `Time.captureFramerate` 固定采样步长，绝不改 `Time.fixedDeltaTime`。

导出结构：

```
datasets/<运行名>/
├─ input/cam0/00000000.png ...
├─ input/cam1/00000000.png ...
├─ metadata/poses.json      # 每帧左右相机 4×4 世界矩阵 + 船体姿态
└─ manifest.json            # 内参、基线、帧率、坐标系约定
```


### 1.8 验证结果

一次 60 帧 @ 2 Hz 的导出（运行名 `paperb_run_000`，当时基线 0.8 m）：

运动上，偏航从 7.9° 到 24.9°，单帧最大变化 0.91°，无跳变；纵摇幅度 4.79°，横摇幅度 8.70°，都是波浪驱动的。

双目图像上，按行分带测左右图的水平位移：

| 行区间 | 水平位移 | 推算距离 |
| --- | --- | --- |
| 100–350（远） | −8.74 px | 152 m |
| 700–950（中） | −81.68 px | 19 m |
| 1000–1242（近） | −127.04 px | 12 m |

视差从远及近单调递增，与 `Z = f·B/d` 一致。这一条同时验证了基线、光轴平行性和内参都对。

### 1.9 已知限制

`-batchmode` 下海面不渲染（高度采样仍正常），所以记录模式必须走图形界面模式或 Xvfb。已经决定走图形界面模式，本机有真实 X 会话，全程可自动化。

画面地平线处有一条暗带。水面在掠射角处反射的是天空盒地平线附近，而 Crest 演示用的天空盒在该处偏暗。后续要换程序化天空或合适的 HDRI。

船体是演示用的粗糙几何（立方体、胶囊、圆柱拼的），不是论文里的中型游艇。要提高画面真实度需要替换模型。

编辑器播放模式跑在约 480 fps（无垂直同步），110 帧只推进 0.23 秒。记录模式必须显式控制时间步，不能依赖墙钟，这一点已在 1.7 节落实。

---

## 2. WASS 逐步解析

### 2.0 WASS 是什么

WASS（Waves Acquisition Stereo System，波浪采集立体系统）由 Filippo Bergamasco 开发，是威尼斯卡福斯卡里大学与 CNR ISMAR 的合作成果，GPL v3 许可，专门为海面三维重建做了优化。原始论文是 2017 年 *Computers & Geosciences* 上的 "WASS: An open-source pipeline for 3D stereo reconstruction of ocean waves"（doi:10.1016/j.cageo.2017.07.001）。

它和通用摄影测量软件的区别在于：海面是低纹理、高动态、快速变化的曲面，通用 SfM/MVS 在这类目标上表现很差，WASS 的每一步都针对这个场景做了取舍。

### 2.0.1 完整链路

```
wass_prepare        去马赛克 → CLAHE 增强 → 去畸变
      ↓
wass_match          OpenSURF 特征 → 博弈匹配 → 本质矩阵 RANSAC → 位姿恢复
      ↓
wass_autocalibrate  SBA 稀疏光束法平差（自标定）
      ↓
wass_stereo         极线校正 → SGBM 稠密匹配 → 视差后处理
                    → 三角化 → 海平面拟合与对齐 → 离群剔除
      ↓
wassgridsurface     平均海平面 → 定义网格 → 逐帧插值 → gridded.nc
      ↓
wasspost            逐格点时序 → 功率谱 → 谱矩 → 波高/周期
```

`wass_prepare`、`wass_match`、`wass_autocalibrate`、`wass_stereo` 是 C++ 可执行文件，`wassgridsurface` 和 `wasspost` 是 Python 包。

在我们的项目里外参已知（仿真直接给），所以 `wass_match` 和 `wass_autocalibrate` 跳过，直接给 `wass_prepare` 传标定文件。

### 2.1 wass_prepare：图像预处理

**它做了什么。** 源码 `src/wass_prepare/wass_prepare.cpp` 三步：

去马赛克。`demosaic()` 把 Bayer 阵列拆成 4 个通道，供后续按需取用。

局部对比度增强。用 OpenCV 的 CLAHE（限制对比度自适应直方图均衡化），参数是 `CAM0_CLAHE_CLIPLIMIT`（默认 2.0）和 `CAM0_CLAHE_TILEGRIDSIZE`。注意默认 tile grid size 是 0，也就是**默认关闭**。官网文档说 150 是个不错的起点。

去畸变。读 `calibdir` 里的 `K`（3×3 内参）和 `dist`（畸变系数），对全图做重映射，输出命名与 WASS 约定一致的去畸变图。

**可替代的方法。**

去马赛克这一步，除了双线性插值，还有 Malvar-He-Cutler 的梯度校正线性法、AHD（自适应同质性）、AMaZE，以及用 CNN/GAN 做端到端去马赛克。对测波来说这一步其实可以绕过：直接用去马赛克的灰度通道做匹配，代价是损失色彩信息（用于太阳耀斑识别）。

对比度增强，除了 CLAHE 还有全局直方图均衡、Retinex / MSRCR（更适合处理非均匀照明）、以及简单的 gamma 校正。海面场景真正的难点是太阳镜面闪烁（sun glitter），这一块有专门的耀斑抑制算法，也有人用多曝光融合。

### 2.2 wass_match：稀疏特征匹配与相对定向

**它做了什么。** 三步串起来（`src/wass_match/`）：

特征提取用 OpenSURF，参数在 `matcher_config.txt` 里：`FEATURE_HESSIAN_THRESHOLD`（默认 1e-4）、`FEATURE_N_OCTAVES`（4）、`FEATURE_N_LAYERS`（4）、`FEATURE_INIT_SAMPLES`（1）、`FEATURE_MIN_DISTANCE`（10 px）、每图标称最多 `NUM_FEATURES_PER_IMAGE`（默认 2000）。

特征匹配不是常规的最近邻比率检验，而是博弈论匹配（`GTMatcher.cpp` + `iidyn.cpp`）。做法是把候选匹配对当作"参与者"，构造收益矩阵（payoff matrix），用 `MATCHER_LAMBDA` 控制对冲突的惩罚，反复迭代到稳定，选出互相一致的匹配群体（`MATCHER_MIN_GROUP_SIZE`、`MATCHER_POPULATION_THRESHOLD`）。`NNDR`（0.25）是备用的最近邻比率检验，`GTMatcher` 开启时忽略。

外点剔除用极线几何：把匹配点归一化后调 `cv::findEssentialMat`，RANSAC，置信度 0.9999，阈值取 `MATCHER_MAX_EPI_DISTANCE / focal`（默认 0.5 px 除以焦距），然后用 `cv::recoverPose` 恢复相对位姿。`src/wass_lib/epipolar.cpp` 里还有对称极线距离的评估代码，用于统计误差分布。

**可替代的方法。**

特征检测器：SIFT、SURF / OpenSURF（WASS 用的）、KAZE、AKAZE、ORB、BRISK、AGAST、Harris / Shi-Tomasi 配合 GFTT、MSER。有一篇 2018 年 iCoMET 的对比和一篇 2023 年同名续作系统比较了 SIFT/SURF/KAZE/AKAZE/ORB/BRISK/AGAST 等十余种算法（doi:10.1109/icomet.2018.8346440、doi:10.1109/icomet57998.2023.10099250）。ORB 和 BRISK 快得多，但海面的重复纹理容易让二进制描述子产生大量误匹配；SIFT/KAZE 更稳但更慢。

匹配策略：暴力匹配加比率检验、FLANN（kd-tree / LSH）、互最近邻交叉检验、GMS（网格运动统计）、谱匹配（Leordeanu & Hebert）、以及 WASS 用的博弈匹配。

学习类方法：SuperPoint + SuperGlue（CVPR 2020，doi:10.1109/cvpr42600.2020.00499）、LoFTR（CVPR 2021，无检测器，doi:10.1109/cvpr46437.2021.00881）、EfficientLoFTR（CVPR 2024，doi:10.1109/cvpr52733.2024.02047）、DISK、R2D2、DKM，以及 2024 年 *Applied Intelligence* 上那篇从有检测器到无检测器的综述（doi:10.1007/s10489-024-05330-3）。海面低纹理且波纹重复，学习类方法理论上更有优势，但训练集与海上场景的域差异需要单独评估。

鲁棒估计：RANSAC、USAC / MAGSAC++、PROSAC、LMEDS，以及五点法（Nistér）和八点法（Hartley）求本质/基础矩阵。

### 2.3 wass_autocalibrate：自标定与光束法平差

**它做了什么。** 先用 5 点法加 RANSAC 求本质矩阵，失败时回退到 LMEDS；用 `recoverPose` 得到旋转和平移初值；然后进入 SBA 做稀疏光束法平差。

SBA 部分在 `src/wass_autocalibrate/sba_driver.cpp`，代码是从 Lourakis 的 sba 包（`ext/sba-1.6`）改编的。它是基于 Levenberg-Marquardt 的通用稀疏光束法平差实现，旋转用单位四元数参数化，最大重投影误差门限 `SBA_MAX_REPROJ_ERROR = 4.0` 像素，支持只优化运动、只优化结构、或两者同时优化四种模式。

自标定的含义是相机内参（焦距、主点、畸变）也作为待估参数进入优化，这样就允许标定文件不精确。

**可替代的方法。**

优化器层面：Ceres Solver（Google，自动微分、稀疏求解器选择多）、g2o（图优化，SLAM 圈常用）、GTSAM / iSAM2（增量式，适合在线）、COLMAP 内置的 bundle adjuster。这些在工程成熟度和社区支持上都强于 sba-1.6，代价是要重写标定逻辑。

标定方法层面：张正友平面标定（棋盘格，工程上最常用）、自标定（Kruppa 方程、绝对二次曲线）、以及把标定并入 SfM 的联合优化。

SfM 框架层面：增量式（COLMAP 是代表，稳健但对海面这种低纹理目标匹配困难）、全局式（LUD、1DSfM，对初值敏感但快）、层次式（HSfM）。

针对海面还有一类特殊做法：把物理约束加进平差，比如用海面近似平面约束、用深水色散关系约束、或者用 GNSS/IMU 提供绝对约束。船载场景下 IMU 融合几乎是必需的，因为纯视觉在两个自由度的尺度和平移上会退化。

### 2.4 wass_stereo（一）：极线校正

**它做了什么。** 校正实现在 `src/wass_stereo/stereorectify.cpp` 的 `stereoRectifyUndistorted()`。

值得说的是它**没有用 OpenCV 的 `stereoRectify`（Bouguet 算法）**。它先构造一对初始化单应，然后用 `cv::DownhillSolver`（Nelder-Mead 单纯形）对单应矩阵做数值优化，把某个代价函数压到最小。代价函数里用到了极点和旋转的构造（`ep1`、`Rplane`、`Rodrigues`），并在每次迭代后按行列式归一化 `H0`、`H1`，保持面积尺度。

输出是 `H0`、`H1` 和有效 ROI，后续 SGBM 在 ROI 内做。

**可替代的方法。**

Bouguet 算法（OpenCV `stereoRectify` 用的那个）：最小化重投影误差，鲁棒性好、文档全，是最常见的选择。

Fusiello 等 2000 年的方法：从本质矩阵的旋转直接构造校正旋转，解析解，速度快。

Hartley 的方法：不依赖标定，只从基础矩阵 F 求单应，但校正结果不是欧氏意义下的。

Loop & Zhang 1999 年的准欧氏校正、Pollefeys 的极坐标校正（适合大视差和退化配置）。

鱼眼和全向相机：球面极线校正（ISPRS Annals 2022，doi:10.5194/isprs-annals-v-2-2022-47-2022）、参考平面法（doi:10.5220/0006261003080320）。

近几年还出现了"不校正直接匹配"的思路，比如 2026 年 *Pattern Recognition* 上的 Unrectified-stereo（doi:10.1016/j.patcog.2026.114069），以及用神经网络做校正（ICASSP 2021，doi:10.1109/icassp39728.2021.9413735）。

对我们的场景，值得一提的是：仿真给的位姿是精确的，校正这一步的误差来源主要是数值优化的收敛精度，不是标定误差。所以如果后续发现校正引入偏差，可以直接用解析法替换，用真值验证。

### 2.5 wass_stereo（二）：稠密匹配

**它做了什么。** `sgbm_dense_stereo()`（`src/wass_stereo/wass_stereo.cpp:764`）用的是 OpenCV 的 `cv::StereoSGBM`，也就是半全局匹配（Semi-Global Matching）。

参数与构造方式：

```cpp
const int minDisparity = INCFG_GET(MIN_DISPARITY);
const int numberOfDisparities = INCFG_GET(MAX_DISPARITY);
const int winsize = INCFG_GET(WINSIZE);
const int P1 = INCFG_GET(DENSE_P1_MULT) * winsize * winsize;
const int P2 = INCFG_GET(DENSE_P2_MULT) * winsize * winsize;
cv::Ptr<cv::StereoSGBM> dense_stereo =
    cv::StereoSGBM::create(minDisparity, numberOfDisparities, winsize, P1, P2);
```

然后设置 `setUniquenessRatio`、`setDisp12MaxDiff`、`setPreFilterCap`、`setSpeckleRange`、`setSpeckleWindowSize`。`DENSE_SCALE` 控制匹配前的缩放，默认 1（全分辨率）。

几个工程细节值得记：

SGBM 要求左图右侧补 `numberOfDisparities` 列零填充，否则 OpenCV 会踩到已知的边界 bug。

`DISPARITY_OFFSET` 用来把最远点调到零视差、最近点压进 `MAX_DISPARITY` 以内。调它的方法是看工作目录里生成的 `stereo_input.jpg`，那是一张右图叠左图的可视化。

有自动左右检测（`DISABLE_AUTO_LEFT_RIGHT` 可以关掉）。垂直立体暂不支持。

**可替代的方法。** 这是整条链路里替代方案最多的一步，大致分四类。

半全局匹配的变体：原版 SGM（Hirschmüller 2005/2008）、tSGM（Fraunhofer 的变体，用 tile 降低内存）、MGM（More Global Matching，把路径聚合做得更全局）、rSGM（递归形式）。代价函数的改进也很活跃，Census 变换的各种改良（快速 Census、梯度图 Census）在不同文献里报告了更低的误匹配率。

经典稠密算法：块匹配（BM，最快但精度低）、ELAS（基于先验的稀疏支撑点）、ADCensus（AD + Census 代价，常作为 SGBM 的强基线）、PatchMatch Stereo（连续视差，适合倾斜面）、PM-Huber、MeshStereo（把视差场建成网格）。

全局优化：图割（Graph Cut，Boykov）、置信传播（BP）、以及变分方法。变分方法在波浪领域有专门工作，比如 Gallego 等 2013 年在 OMAE 上的两种变分立体方法用于海浪时空测量（doi:10.1115/omae2013-10553）。

深度学习：GC-Net（2017）、PSMNet（CVPR 2018）、GA-Net、GwcNet、AANet、RAFT-Stereo、CREStereo、IGEV。近两年出现了一批强调零样本泛化的工作，比如 FoundationStereo（CVPR 2025，doi:10.1109/cvpr52734.2025.00495）、Stereo Anywhere（CVPR 2025，doi:10.1109/cvpr52734.2025.00103）、RobuSTereo（ICCV 2025，针对恶劣天气，doi:10.1109/iccv51701.2025.02331）。海面场景和恶劣天气的成像退化有相似之处，这类方法是值得试的方向。

波浪专用：Wang 等 2023 年的自适应多尺度双目匹配（doi:10.1109/csrswtc60855.2023.10427528）、CITA 2023 上的海面三维测量立体匹配（doi:10.1117/12.2690073），以及我们复现的 Yao 等 2026 年条带法（doi:10.1016/j.oceaneng.2026.127350）。还有把立体测量和网络结合的做法，比如 2026 年 *Ocean Engineering* 上的 DSGP-Net，直接从稀疏立体测量估波高（doi:10.1016/j.oceaneng.2026.125086）。

WASS 源码里还留了光流细化的编译开关（`WASS_ENABLE_OPTFLOW` / `USE_OPTICAL_FLOW`），编译后可选的 `refine_flow()` 用光流对视差做时间维细化。这在时序数据上是个便宜且有效的补充。

### 2.6 wass_stereo（三）：视差后处理

**它做了什么。** `finalize_disparity()` 按固定顺序做：膨胀（`DISP_DILATE_STEPS`）→ 腐蚀（`DISP_EROSION_STEPS`）→ 缩放回 ROI → 中值滤波（`MEDIAN_FILTER_WSIZE`，0 表示关闭）→ 取最大连通域 → 写入 `env.disparity`。

膨胀用来补空洞，腐蚀用来剔除边缘的错误点，这个顺序不能颠倒。

**可替代的方法。**

滤波：双边滤波、引导滤波、以及 OpenCV `ximgproc` 里的 WLS 滤波（加权最小二乘，能很好地保持边缘）。WLS 是 SGBM 最常配的后处理，通常比中值滤波更能保住波峰波谷。

左右一致性检验：算出右视差图再比对，是剔除遮挡区错误的经典手段。

亚像素细化：抛物线拟合或等角拟合，能把视差精度提到 0.1–0.2 像素量级。对深度分辨率受限的场景，这一项收益直接。

学习类细化：SDR（CVPR 2018）、CSPN（ECCV 2018）。也有直接做"空洞填充"的专门网络。

### 2.7 wass_stereo（四）：三角化

**它做了什么。** `src/wass_lib/triangulate.hpp` 是线性最小二乘三角化：把左右相机的投影关系写成 4 个方程，构造 `A = AfᵀAf`、`b = AfᵀBf` 正规方程，用 `cv::solve` 的 LU 分解求解三维点。这个形式源自 Hartley 和 Sturm 1997 年在 *CVIU* 上的三角化方法。

同文件里还有 `LinearLSTriangulation`，直接用相机投影矩阵 `P` 和 `P1` 做。

**可替代的方法。**

中点法（midpoint）：取两条反投影射线的最近点，实现最简单，不是最优但很稳。

Hartley-Sturm 的最优三角化：在重投影误差意义下最优，代价是需要迭代求解多项式。

非线性最小二乘：把三角化写成一个重投影误差最小化问题，用 LM 求解，可以顺便加鲁棒核（Huber、Tukey）抗外点。多视情况下还可以直接进入光束法平差。

对我们来说，视差误差是主要误差源，三角化方法本身的选择影响很小。线性 LS 已经够用。

### 2.8 wass_stereo（五）：海平面拟合、对齐与离群剔除

**它做了什么。** 这是 WASS 里最有海面特色的一步，全在 `src/wass_stereo/PovMesh.cpp` 里。

首先用加权最小二乘拟合平均海平面。权重可以是点与相机距离的函数（`PLANE_WEIGHT_PROPORTIONAL_TO_DISTANCE`，默认开），也可以只用画面中央三分之一（`PLANE_USE_CENTRAL_THIRD_ONLY`）。

然后用 RANSAC 精修平面（`ransac_find_plane`），默认 400 轮、内点阈值 1.0（`PLANE_RANSAC_ROUNDS`、`PLANE_RANSAC_THRESHOLD`）。

接着做三件清理：`refine_plane` 用 `PLANE_REFINEMENT_MAX_DISTANCE`（默认 70）限制参与精修的点；`crop_plane` 把离平面超过 `PLANE_MAX_DISTANCE` 的点丢掉；`compute_zgap_percentile` + `cluster_biggest_connected_component` 按 Z 方向间隙的百分位数（`ZGAP_PERCENTILE`）做连通域分析，只保留最大的一块。

最后 `align_plane()` + `RT_from_plane()` 做坐标变换，把海平面转到水平，之后的 Z 就是相对平均海平面的高程。

还有可选的 `laplacian_smooth()` 做拉普拉斯平滑。

在 `main()` 里的调用顺序（`wass_stereo.cpp:2063` 起）是：RANSAC 找平面 → 裁剪平面外点 → z-gap 统计 → 最大连通域 → 保存。

**可替代的方法。**

平面拟合：除了 RANSAC，还有 MSAC、MLESAC、PROSAC、Hough 变换平面检测、以及 PCA（对点云协方差矩阵做特征分解，最小特征值对应的向量就是法向）。如果海面有明显倾斜趋势，加权 LLS 配合鲁棒核（Huber、Cauchy）也很实用。

深度学习平面分割：PlaneNet、PlaneRCNN 之类，但对海面这种单一平面场景是用大炮打蚊子。

离群剔除：统计滤波（SOR，按邻域距离分布的均值加标准差设阈值）、半径滤波、体素滤波（下采样）、以及基于法向一致性的聚类。Z 方向间隙的连通域分析是 WASS 的特有做法，思路接近"按高程分裂再取主成分"，适合海面这种"主面 + 飞点"的结构。

平滑：移动最小二乘（MLS）、双边滤波、引导滤波、总变差（TV）正则化。WASS 的拉普拉斯平滑是最简单的一种，容易过度平滑掉高频短波，用的时候要谨慎。

### 2.9 wassgridsurface：点云网格化

**它做了什么。** 两步，`setup` 和 `grid`。

`setup` 读所有帧的 `plane.txt` 求平均海平面（`nanmean`），据此定义固定网格（原点、朝向、步长、尺寸）。注意这个平均是在各帧自己的相机坐标系里做的，这在静态平台成立，在动态平台不成立（见 2.10 节末尾）。

`grid` 把每帧的点云对齐到海平面系、量化到网格、然后插值。三种插值器都在 `gridding/wassgridsurface/` 下：

`IDWInterpolator`：反距离加权，`KSIZE=5`、`exp=2.4`、`reps=3`，也就是取 5 个最近邻、距离的 2.4 次方反比加权、迭代 3 轮。这是默认而且最便宜的选择。

`DCTInterpolator`：用离散余弦变换做全局插值，最多 500 次迭代，`Nfreqs=150` 截断（小于网格尺寸 256，所以是低通）。

`TFVariationalRefinement`：用 TensorFlow 做变分细化，损失里同时包含光度一致性（在左右图采样）和平滑项，`max_iters=400`、`alpha=10`。这是精度最高也最贵的一个。

输出是 netCDF（`Z`、掩膜、波数 `kx/ky`、相机参数等元数据），其中 `Z` 的形状是 `(帧数, Ny, Nx)`。我们跑出来是 `(32, 256, 256)`，单位毫米，与真值文件同构。

**可替代的方法。**

插值方法：克里金 / 高斯过程回归（带协方差核，能给出不确定度，但计算量大）、径向基函数（RBF）、薄板样条、B 样条曲面拟合、移动最小二乘、Delaunay 三角化后线性插值、Poisson 表面重建、压缩感知 / 稀疏重建（利用海浪谱的稀疏性）。WASS 自己的论文里有 IDW 和 DCT 的对比。

如果关心波数谱的高频段，插值核的选择会很关键：任何全局低通（比如 DCT 的 `Nfreqs` 截断）都会压低高波数能量，直接影响后面算出来的有效波高和谱形。我们的实测也印证了这一点，重建网格比真值网格细 4 倍时会多解析出细尺度结构、把方差抬高 15%（见 3.3 节）。

### 2.10 wasspost：波浪参数解算

**它做了什么。** 对网格上的每个格点取时间序列 `ζ(t)`，用 Welch 型功率谱密度估计（`scipy.signal.csd`，`nperseg=512`，海宁窗，去均值），然后按谱矩出参数：

| 参数 | 公式 | 物理含义 |
| --- | --- | --- |
| `m0` | `Σ S·df` | 波面方差，正比于波浪能量 |
| `Hm0` | `4√m0` | 有效波高（Rayleigh 分布下最高 1/3 波高的均值） |
| `Tp` | `1/argmax S(f)` | 谱峰周期 |
| `Tm01` | `m0/m1` | 一阶矩周期（谱质心） |
| `Tm02` | `√(m0/m2)` | 上跨零平均周期 |

当前实现对中心点及其 11×11 邻域各取一条时序，分别估谱后平均。

**可替代的方法。**

谱估计：Welch 是标准做法，但还有多窗谱（multitaper，谱泄漏更小）、最大熵法（MEM，短记录下分辨率更高）、参数化谱拟合（直接拟合 JONSWAP 或 Pierson-Moskowitz 谱形，参数少、方差低）、以及贝叶斯谱估计（带先验，能给后验分布）。

时空二维分析：把 `Z(帧, Y, X)` 做三维 FFT 得到 `(k, ω)` 时空谱，再用深水色散关系 `ω = √(gk)` 做色散壳滤波，能把噪声和非波浪信号压掉。这是目前海浪遥感里的主流做法之一。

直接由图像估计：2023 年 *IJNAOE* 上有一篇用 CNN 做波检测器加 PPM 计算器、直接从海浪图像估波高的工作（doi:10.1016/j.ijnaoe.2023.100542），完全不重建三维点云。

其他观测手段（作为对照）：浮标阵列（点测量，无法给出空间结构）、X 波段航海雷达（大范围，但分辨率低，且对短波不敏感）、激光雷达（精度高，成本也高）、卫星 SAR 和雷达测高（大范围但重访周期长）。Benetazzo 等 2018 年在 *Ocean Engineering* 上专门做了立体视觉与 X 波段雷达的融合评估（doi:10.1016/j.oceaneng.2018.01.077），可以作为"为什么还要做立体视觉"的论据。

关于动态平台：WASS 的整套参数解算建立在"平台静止"之上。格点逐帧对应同一世界位置，时序才是欧拉观测。相机一旦装到船上，多普勒会让实测频率偏移（按我们 6 m/s 航速、5.33 s 主周期算，偏移量可达真实频率的 ±72%），`wassgridsurface` 对各帧平面直接求平均也不再有物理意义。Benetazzo 等 2014 年就讨论过运动平台上的立体测波（doi:10.1115/omae2014-24024）。我们单独做了一份分析（`docs/dynamic_platform_wave_params_report.md`），结论是主波参数无法由单帧可靠解算，核心原因是观测视场装不下一个主导波长（`L/λ ≈ 0.69`），可行路径是滑窗时空谱联合估计。

### 2.11 汇总：每一步的替代方案

| 步骤 | WASS 的选择 | 主要替代方案 | 对我们场景的适配度 |
| --- | --- | --- | --- |
| 去马赛克 | 通道拆分 | Malvar-He-Cutler、AHD、AMaZE、CNN | 影响小 |
| 对比度 | CLAHE（默认关） | 直方图均衡、Retinex、gamma、耀斑抑制 | 光照仿真可控，暂不需要 |
| 特征提取 | OpenSURF | SIFT、KAZE、AKAZE、ORB、BRISK、SuperPoint | 跳过了这一步 |
| 特征匹配 | 博弈匹配 | NNDR、FLANN、GMS、谱匹配、SuperGlue、LoFTR | 跳过了这一步 |
| 相对定向 | 本质矩阵 RANSAC + recoverPose | 八点法、USAC、MAGSAC++ | 跳过了这一步 |
| 自标定 | SBA（LM，四元数） | Ceres、g2o、GTSAM、COLMAP | 外参已知，跳过 |
| 极线校正 | 自定义单应优化 | Bouguet、Fusiello、Hartley、Loop-Zhang、不校正直接匹配 | 可用解析法替换并验证 |
| 稠密匹配 | OpenCV SGBM | MGM、tSGM、ELAS、ADCensus、PatchMatch、RAFT-Stereo、FoundationStereo、条带法 | **当前主战场** |
| 视差后处理 | 膨胀/腐蚀/中值/连通域 | WLS、引导滤波、左右一致性、亚像素、SDR | 有明确收益空间 |
| 三角化 | 线性 LS | 中点法、Hartley-Sturm 最优、非线性 LM | 影响小 |
| 平面拟合 | 加权 LLS + RANSAC | MSAC、MLESAC、PCA、Hough | 够用 |
| 离群剔除 | Z 间隙连通域 | 统计滤波、半径滤波、体素滤波 | 够用 |
| 网格化 | IDW / DCT / TF 变分 | 克里金、RBF、样条、Poisson、压缩感知 | 对谱有直接影响，值得再试 |
| 参数解算 | Welch + 谱矩 | 多窗谱、MEM、参数化拟合、时空 3D FFT | 静态可用 |

---

## 3. 我们的改造与实测

### 3.1 先诊断：几何深度分辨率不够

链路刚打通时重建完全不能用。真值有效波高 0.727 m，重建出来逐帧标准差中位数 1.0497 m，最好的一帧也有 0.3489 m，对应波高约 1.87 m，比真值大 3 到 6 倍。

但这不是"没匹配上"。98.4% 的点聚成一个连通域，平面拟合也成功。问题是深度噪声把波面起伏淹没了。

立体视觉的深度误差传播是平方放大：

```
ΔZ = Z² / (f · B) · Δd
```

当时配置 `f = 1896.7 px`、`B = 0.8 m`，`f·B = 1517`：

| 距离 Z | ΔZ / 像素 | 波面起伏 σ = 0.18 m 相当于 |
| --- | --- | --- |
| 10 m | 0.066 m | 2.73 px |
| 15 m | 0.148 m | 1.21 px |
| 20 m | 0.264 m | 0.68 px |
| 30 m | 0.593 m | 0.30 px |
| 50 m | 1.648 m | 0.11 px |
| 100 m | 6.590 m | 0.03 px |

50 m 以外，一个像素的视差误差对应 1.65 m 的深度误差，比波面起伏大近十倍。信号在深度上根本不可分辨，重建出来当然是噪声。

按"ΔZ ≤ 0.05 m"（取亚像素精度 Δd = 0.5 px）反推可用距离上限：基线 0.8 m 只有 12.3 m，2.0 m 是 19.5 m，4.0 m 是 27.5 m。而当时真值网格覆盖船前 15–105 m，几乎全部落在可用范围之外。

结论是这不是 bug，是观测几何的设计问题。

### 3.2 重新设计观测几何后的结果

按上面的公式把基线从 0.8 m 提到 2.0 m、相机从 5 m 抬到 7.5 m、俯角从 10° 加到 32°，观测区从 15–105 m 收缩到约 6–30 m。

噪声随距离的分布是近场 1.67 倍、中场 3.00 倍、远场 3.19 倍，与 `Z²` 规律一致，反过来佐证了诊断。

最终对比（共同区间 15–35 m，避开船体扰动区）：

| | 网格步长 | σ | Hs |
| --- | --- | --- | --- |
| 真值 | 0.51 m | 0.4939 m | 1.975 m |
| 重建（原始） | 0.118 m | 0.5668 m | 2.267 m（比值 1.148） |
| 重建（降采样到同分辨率） | 0.51 m | 0.4882 m | **1.953 m（比值 0.989）** |

对齐网格分辨率后，重建有效波高与真值差 1.1%。

### 3.3 两条必须记住的约束

真值网格必须避开船体扰动区。船上的 `SphereWaterInteraction` 会把周围约 10 m 内的水面抬高约 1 m。不排除的话真值波高会虚高，实测从 0.73 m 变成 1.75 m。现在默认网格取船前 15–35 m。

对比必须在相同网格分辨率下做。重建网格 0.118 m 比真值网格 0.51 m 细 4 倍，会多解析出细尺度结构、把方差抬高 15%。降采样到同一分辨率后差异消失。这本质上就是论文所说的"重建的低通效应"，做对比时必须计入。

### 3.4 条带法复现

复现对象是 Yao 等 2026 年在 *Ocean Engineering* 上的自适应条带立体匹配（doi:10.1016/j.oceaneng.2026.127350）。论文的核心主张是"只替换匹配阶段，其余处理链不变"，对应到 WASS 源码就是 `sgbm_dense_stereo()` 这一个函数，而且调用点只有一处。

集成方式：把 `sgbm_dense_stereo()` 尾部的后处理抽成独立的 `finalize_disparity()`，新增 `strip_wise_stereo()` 产出同样语义的 `disp_float`，调用点按 `STRIP_ENABLED` 二选一。这样"匹配策略是唯一变量"在代码层面成立。改动在 `stripwass/src/wass_stereo/AdaptiveStripStereo.{hpp,cpp}`。

论文 Algorithm 1 是行视差先验：全范围 SGBM 求 D0，逐行统计均值、标准差和有效率，取满足条件的最长连续行区间，再做加权最小二乘拟合 `d̂(y) = a + b·y`。我们实测拟合质量 `R² = 0.997`、`RMSE = 0.74 px`，论文报告是 `R² > 0.998`、`RMSE 0.59–1.99 px`，同一水平。

Algorithm 2 是稀疏匹配与边界融合：降采样后做条带级 SGBM，相邻条带重叠区域用三次 Hermite 权重融合，融合前过一致性-梯度条件。

实现中踩的三个坑，前两个值得单独说：

零填充宽度。原版稠密路径填充 `numberOfDisparities` 就够了，因为它 `minDisparity` 恒为 1。条带版的 `minDisparity` 是每个带的绝对视差下界，填充必须用 `min_disp + num_disp`，否则每带最左侧一段会去和零填充区匹配。

稀疏还原与形态学腐蚀冲突，这个最隐蔽。论文的还原式给出的是每隔 s 像素一个的稀疏样本，而 `finalize_disparity` 假设视差图是稠密的：它先缩放再腐蚀以剔除孤立点，稀疏图会被腐蚀掉几乎全部。实测 `s=1` 时最大连通域 201 万像素，`s=2` 时骤降到 5 万。修法是把每个采样值铺满它代表的 s×s 块。

第三个坑是性能上的：最初每帧都跑全范围 SGBM 求先验，结果条带法 3.07 s 比稠密基线 2.79 s 还慢。改成先验落盘复用（写在 `<workdir>/../strip_prior.txt`）后，后续帧降到 0.23 s。论文强调先验是"一次性初始化、之后所有帧复用"，但 WASS 每帧启动一个独立进程，内存传不过去，只能落盘。

条带间并行用的是 `std::thread`，同时把 OpenCV 内部线程数压到 1。不这么做的话，6 条带并发乘以每条带内部的 OpenCV 并行会严重超订（本机 28 核）。融合阶段必须串行，因为相邻条带的扩展行范围互相重叠。

结果（32 帧 @ 2 Hz，2208×1242，基线 2.0 m，参数按论文 Table 3）：

| | Hs | 与真值偏差 | 匹配耗时 |
| --- | --- | --- | --- |
| 真值 | 1.975 m | — | — |
| 稠密基线（原版 WASS） | 1.953 m | 1.1% | 2.79 s |
| 条带法（串行） | 1.921 m | 2.7% | — |
| 条带法（并行） | 1.925 m | 2.5% | 0.09–0.12 s |

结论是匹配阶段大约 23 倍加速，精度从 1.1% 退化到 2.5%。论文报告 27.9 倍平均加速和 `R² = 0.967`，量级一致。

### 3.5 参数敏感性扫描

逐次只改一个参数，其余保持论文 Table 3 默认值（N=6、ks=1.5、s=2、ωov=32、τ=3、γ=5、rmin=0.5）。匹配耗时取后续帧的中位数，因为首帧包含一次性先验初始化。

| 配置 | 匹配耗时 | 加速 | 重建 Hs | 与真值偏差 |
| --- | --- | --- | --- | --- |
| 稠密基线 | 2.790 s | 1× | 1.953 m | 1.1% |
| N=3 | 0.099 s | 28× | 1.939 m | 1.85% |
| N=6（默认） | 0.091 s | 31× | 1.936 m | 2.02% |
| N=12 | 0.089 s | 31× | 1.951 m | 1.26% |
| ks=1.2 | 0.083 s | 34× | 1.870 m | 5.34% |
| ks=1.5（默认） | 0.092 s | 30× | 1.935 m | 2.05% |
| ks=2.5 | 0.119 s | 24× | 1.928 m | 2.43% |
| s=1 | 0.334 s | 8× | 1.944 m | 1.57% |
| s=2（默认） | 0.092 s | 31× | 1.920 m | 2.82% |
| s=4 | 0.072 s | 39× | 1.948 m | 1.37% |

三条结论：

安全裕度 ks 是最敏感的参数。`ks=1.2` 最快但精度崩到 5.34%，裕度不足时真实视差会落到局部搜索窗口外面。`ks=2.5` 精度略降而且变慢，因为搜索区间变宽。`ks=1.5` 是折中点，与论文选择一致。

条带数 N 在我们的数据上影响很弱。N 从 3 增到 12，耗时只从 0.099 s 降到 0.089 s，精度在 1.26%–2.02% 之间波动，没有明显单峰。N=6 仍是合理默认。

降采样因子 s 是纯粹的速度-精度开关。从 s=1 到 s=2 收益最大（3.6 倍），再往上递减（4.6 倍）。精度上 s=1/2/4 分别是 1.57%/2.82%/1.37%，没有单调关系。这说明在 32 帧的样本量下，2.8% 和 1.4% 之间的差异还不足以断言趋势，需要更多帧才能分辨。

### 3.6 与论文的两处偏差，以及两处需要统一的口径

`σmax` 的绝对像素阈值不能直接移植。论文的 25 px 是按他们那套塔架数据的视差量级标定的，我们的几何视差范围是 126–602 px，大 3 到 5 倍。用 25 会把近场全部排除（实测有效行区间只剩顶部 237 行）。本次实验改用尺度归一化阈值 `σ_limit(y) = 0.25·μ(y)`（新增 `STRIP_SIGMA_MAX_REL` 参数），归一化后先验拟合质量 `R² = 0.9988`、`RMSE = 1.25 px`，正好落进论文报告的区间。建议后续一律用归一化形式，不要硬编码绝对值。

`min_disp` 的处理论文没提。Algorithm 1 只输出 `{ystart, yend, dtop, dbot}`，没有涉及 SGBM 的 `minDisparity` 参数。我们的实现把每带的视差下界同时用作 SGBM 的 `minDisparity`，这是让局部搜索真正变窄所必需的。

两处口径需要统一。加速比在两份记录里不一致：`docs/strip_method.md` 记的是逐帧 22–24 倍，`docs/strip_sensitivity.md` 记的是后续帧中位数 30–31 倍。差异来自统计口径（是否含首帧、是否取中位数）和运行次数，不是矛盾，但对外引用前应当统一。同理，重建波高在两次运行里也有 1.925 m 和 1.936 m 的小差异，属于正常运行间波动。

---

## 4. 下一步

观测几何这条线已经收敛，深度误差公式和实测一致，可以认为诊断闭环了。

算法这条线，条带法复现完成，下一步可以考虑三个方向：一是把 `σmax`、`ks` 这类参数按视差量级在线自适应，而不是手工标定；二是试基础模型类的稠密匹配（FoundationStereo、Stereo Anywhere），看零样本泛化在低纹理海面上是否成立；三是把视差后处理从"膨胀-腐蚀-中值"换成 WLS 或引导滤波，配合亚像素细化，看能不能把深度噪声再压一档。

数据这条线，当前 32 帧 @ 2 Hz 的样本量不足以分辨 1.4% 和 2.8% 的精度差异。要做参数结论的话需要把帧数提上去。

真值这条线，网格必须继续避开船体扰动区，对比也必须在同一分辨率下做，这两条已经写进流程。

---

## 附录 A：论点与证据对照

| 结论 | 证据 |
| --- | --- |
| 场景搭建、双目同步导出 | commits `66d78cf`、`d57a653`；`docs/scene_design.md`、`docs/stereo_export.md` |
| 相机主点翻转、投影矩阵覆盖 | `sim/Assets/Sim2Wass/Scripts/PinholeCameraModel.cs`；`docs/scene_design.md` §2 |
| 几何深度分辨率诊断 | `docs/wass_baseline.md` §3；commit `6a30bae` |
| 观测几何重设计、基线验证 1.1% | commits `369d8c0`、`2ad2737`；`docs/wass_baseline.md` §6 |
| 条带法复现与三个实现坑 | `docs/strip_method.md`；commit `ab49ea8` |
| 条带并行加速 | commit `eec205f`；`docs/strip_method.md` §2 |
| 参数敏感性扫描 | `docs/strip_sensitivity.md`；commit `d351079` |
| WASS 各步方法 | `thirdparty/wass/src/`、`thirdparty/wass/gridding/`、`thirdparty/wass/doc/` |
| WASS 原始论文 | doi:10.1016/j.cageo.2017.07.001 |
| 动态平台可行性分析 | `docs/dynamic_platform_wave_params_report.md` |

## 附录 B：本文引用的外部文献

1. Bergamasco F. 等. WASS: An open-source pipeline for 3D stereo reconstruction of ocean waves. *Computers & Geosciences*, 2017. doi:10.1016/j.cageo.2017.07.001
2. Yao 等. An efficient three-dimensional ocean wave reconstruction method based on adaptive strip-wise stereo matching. *Ocean Engineering* 365 (2026) 127350. doi:10.1016/j.oceaneng.2026.127350
3. Wang 等. An Adaptive Multi-Scale Binocular Stereo-Matching Method for Wave Surface Reconstruction. CSRSWTC 2023. doi:10.1109/csrswtc60855.2023.10427528
4. Benetazzo 等. Stereo imaging and X-band radar wave data fusion: An assessment. *Ocean Engineering*, 2018. doi:10.1016/j.oceaneng.2018.01.077
5. Benetazzo 等. Towards an Operational Stereo System for Directional Wave Measurements From Moving Platforms. OMAE 2014. doi:10.1115/omae2014-24024
6. Gallego 等. Two Variational Stereo Methods for Space-Time Measurements of Ocean Waves. OMAE 2013. doi:10.1115/omae2013-10553
7. DSGP-Net: A dual-space guided propagation network for ocean wave height estimation from sparse stereo measurements. *Ocean Engineering*, 2026. doi:10.1016/j.oceaneng.2026.125086
8. FoundationStereo: Zero-Shot Stereo Matching. CVPR 2025. doi:10.1109/cvpr52734.2025.00495
9. Stereo Anywhere: Robust Zero-Shot Deep Stereo Matching Even Where Either Stereo or Mono Fail. CVPR 2025. doi:10.1109/cvpr52734.2025.00103
10. RobuSTereo: Robust Zero-Shot Stereo Matching under Adverse Weather. ICCV 2025. doi:10.1109/iccv51701.2025.02331
11. SuperGlue: Learning Feature Matching With Graph Neural Networks. CVPR 2020. doi:10.1109/cvpr42600.2020.00499
12. LoFTR: Detector-Free Local Feature Matching with Transformers. CVPR 2021. doi:10.1109/cvpr46437.2021.00881
13. Efficient LoFTR: Semi-Dense Local Feature Matching with Sparse-Like Speed. CVPR 2024. doi:10.1109/cvpr52733.2024.02047
14. Local feature matching from detector-based to detector-free: a survey. *Applied Intelligence*, 2024. doi:10.1007/s10489-024-05330-3
15. A comparative analysis of SIFT, SURF, KAZE, AKAZE, ORB, and BRISK. iCoMET 2018. doi:10.1109/icomet.2018.8346440
16. Unrectified-stereo: A new paradigm for stereo matching without epipolar rectification. *Pattern Recognition*, 2026. doi:10.1016/j.patcog.2026.114069
17. Investigating Spherical Epipolar Rectification for Multi-View Stereo 3D Reconstruction. ISPRS Annals, 2022. doi:10.5194/isprs-annals-v-2-2022-47-2022
18. Stereo Rectification Based on Epipolar Constrained Neural Network. ICASSP 2021. doi:10.1109/icassp39728.2021.9413735
19. Hartley R. I., Sturm P. Triangulation. *Computer Vision and Image Understanding*, 1997.
20. Wave height measurement scheme using wave detector based on CNN and PPM calculator with ocean wave images. *IJNAOE*, 2023. doi:10.1016/j.ijnaoe.2023.100542
21. Lourakis M., Argyros A. SBA: A Generic Sparse Bundle Adjustment C/C++ Package Based on the Levenberg-Marquardt Algorithm.
