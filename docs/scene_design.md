# 论文 B 场景设计

场景文件：`sim/Assets/Sim2Wass/Scenes/PaperB.unity`
构建脚本：`sim/Assets/Sim2Wass/Editor/BuildPaperBScene.cs`（可重复运行，每次都从上游演示场景重新生成）

## 1. 构建方式

**从 Crest 的 BoatDev 演示场景改造，而不是从零搭。** 原因是 Crest 的 `Ocean` 对象内部组件互相依赖很多
（`OceanRenderer` + 各类 LOD 数据 + 着色器全局参数），从零搭容易漏掉关键组件。改造法保留了上游验证过的配置。

具体步骤：
1. 打开 `Assets/Crest/Crest-Examples/BoatDev/Scenes/boat.unity`
2. 解开 `BoatScene` prefab 实例，得到可编辑的普通层级
3. 剪掉演示用杂物
4. 挂上我们的相机支架与姿态记录器
5. 另存为 `Assets/Sim2Wass/Scenes/PaperB.unity`

### 保留与删除

| 保留 | 说明 |
| --- | --- |
| `Ocean` | OceanRenderer，海面本体 |
| `OceanInputs/Waves` | ShapeFFT，FFT 波浪 |
| `Environment/DemoLighting/Sun` | 方向光 |
| `Objects/BoatProbes` | 浮力点驱动的船（多浮力点算力与力矩，六自由度响应） |

| 删除 | 原因 |
| --- | --- |
| `DemoCamera` | 演示用的第三人称跟拍相机，由我们的相机支架取代 |
| `OceanInputs/WavesPatch` | 岸线波浪（Spline） |
| `OceanInputs/WaveParticles` / `RippleTest` / `AddBumpsToWater` / `PushWaterBelowSphere` / `SetWaterHeight` | 演示用的水面交互效果 |
| `Objects/FloatingObject` / `BoatAlignNormalAI` / `BoatAlignNormalPlayer` / `AnimatedObject` / `Spinner` / `SphereInteraction` / `FloatingOpenContainer` | 演示用的浮体与障碍物 |

## 2. 相机模型

`sim/Assets/Sim2Wass/Scripts/PinholeCameraModel.cs`

论文 B 的采集相机参数：

```
分辨率 2208 × 1242
fx = 1896.741   fy = 1893.687
cx = 1112.940   cy = 622.896
```

推导出的视场角：水平 **60.403°**，垂直 **36.312°**。

### 主点必须翻转 —— 这是最容易埋雷的地方

`cx`/`cy` 是 OpenCV 约定（原点在左上角、v 向下），而 Unity 的投影矩阵用原点在左下角、y 向上的约定：

- `cx` 不用变（两者都以左边缘为基准）
- **`cy` 必须翻转**：`cy_unity = height - cy_opencv = 1242 - 622.896 = 619.104`

所以相机支架不是靠设 `fieldOfView` 来复现内参的，而是直接覆盖 `Camera.projectionMatrix`
（见 `PinholeCameraModel.ToProjectionMatrix()`），这样连**非居中的主点**也能准确复现——
论文的 `cx=1112.940` 相对画面中心 1104 偏了约 9 像素，用 FOV 是表达不出来的。

验证结果符合预期：画面地平线出现在纵向 50.1% 处，与 `cy/height = 50.1%` 吻合。

## 3. 相机安装位置（实测比对后选定）

### 踩过的坑

BoatProbes 自带一个 `CameraPos` 子对象，但它是**演示场景的第三人称跟拍机位**
（实测局部坐标 `(0, 8, -16.82)`，高出船体 8 m、位于船后 16.8 m），与论文 B 的"艏部刚性前视相机"完全不是一回事。**不能用它。**

船体几何实测：+Z 为船头方向（`InteractionSphereFront` 在 z=+5.44，`Back` 在 z=−5.90），
包围盒 z ∈ [−8.00, 8.28]、y ∈ [−1.78, 2.96]。

### 俯角是双刃剑

相机与船体是**刚性固连**的，所以往下压镜头只会让船体更多地进入画面：

| 配置 | 船体遮挡画面比例 | 结论 |
| --- | --- | --- |
| 艏部 2.5 m，俯角 0° | 约 15%（底部） | 地平线居中，画面以远处水面为主 |
| 艏部 2.5 m，俯角 8° | 约 35% | 更糟 |
| 艏部 2.5 m，俯角 16° | 约 55% | 更糟 |
| 中前部 4 m，俯角 5° | 0 | 干净，但余量只有约 1° |
| **中前部 5 m，俯角 10°** | **0** | **选定**：水面占画面约 78% |

选定配置：**离水 5.0 m、位于船中前部（局部 z=3.0）、俯角 10°**。
可用环境变量 `SIM2WASS_CAMY` / `SIM2WASS_CAMZ` / `SIM2WASS_PITCH` 覆盖后重新构建，便于继续扫描。

> 由于相机与船刚性固连，船体遮挡比例不随船体晃动变化，不会出现"船时隐时现"的穿帮。

## 4. 组件清单

| 组件 | 文件 | 作用 |
| --- | --- | --- |
| `PinholeCameraModel` | `Scripts/PinholeCameraModel.cs` | 内参 → Unity 投影矩阵 |
| `CameraRig` | `Scripts/CameraRig.cs` | 生成并配置相机；`Baseline=0` 单目，`>0` 双目 |
| `AttitudeRecorder` | `Scripts/AttitudeRecorder.cs` | 逐帧记录船体位置、四元数与 偏航/纵摇/横摇 |
| `BuildPaperBScene` | `Editor/BuildPaperBScene.cs` | 可重复的场景构建 |

### 已经为"更进一步"留好的口子

- **相机支架支持双目**：把 `CameraRig.Baseline` 设为大于 0 的值即可从单目切到双目，
  两台相机沿支架局部 X 对称分布、光轴平行。这是为条带法立体 WASS 预留的。
- **姿态同时存了原始四元数**：即使以后发现欧拉角约定需要调整，也能从四元数重算，不必重跑仿真。

## 5. 验证结果

| 项目 | 结果 |
| --- | --- |
| 相机 | cam0，2208×1242，垂直视场角 36.312° |
| 海面分块 | 88 个，全部激活 |
| 波面高度采样 | 5/5 采样点有效且随时间演化 |
| 姿态记录 | 正常，例：t=0.299 s 时 yaw=1.09° pitch=0.19° roll=−0.19° |
| 画面 | 船体零遮挡，水面约占 78%，可见波浪细节与太阳镜面闪烁 |

## 6. 已知问题与待办

1. **地平线处有一条暗带**。水面在接近地平线的掠射角处反射的是天空盒的地平线附近，
   而 Crest 演示用的天空盒在该处偏暗。后续需换成程序化天空或合适的 HDRI。
2. **船体是演示用的粗糙几何**（立方体、胶囊、圆柱拼的），不是论文里的"中型游艇"。
   若要提高画面真实度需要替换模型。
3. **编辑器播放模式跑在约 480 fps**（没有垂直同步），110 帧只推进 0.23 秒。
   记录模式**必须显式控制时间步**，不能依赖墙钟。
4. 尚未实现：固定时间步的记录模式、双目同帧导出、海况参数化、虚拟浮标真值。
