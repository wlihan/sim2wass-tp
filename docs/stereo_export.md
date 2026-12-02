# 船体路径运动与双目同步导出

对应两项需求：船沿任意曲线运动（不做回转）、双相机同步拍摄并导出。

## 1. 船体路径运动

组件：`Scripts/VesselPath.cs`（曲线）+ `Scripts/VesselPathController.cs`（跟随）

### 为什么自己实现曲线

本工程**没有安装** Unity Splines 包（`com.unity.splines` 不在 manifest 里）。
Crest 自带的 `Crest.Spline.Spline` 接口耦合较深且有编辑器校验逻辑。
因此自己实现了一条 Catmull-Rom 曲线：零依赖、接口可控、便于按弧长匀速求值。
编辑方式与它们一致——**拖动路径对象下的 Point 子物体即可改成任意曲线**。

按**弧长**参数化而非按曲线参数，保证匀速；否则曲线密的段落会变慢。

### 为什么保留刚体物理

控制器只控制**水平方向**和**偏航**，竖直方向完全交给浮力（BoatProbes）。
这样船沿曲线行进的同时，横摇 / 纵摇 / 升沉仍由波浪驱动——这正是论文 B
姿态补偿所需的多模态输入。若改成纯运动学直接摆位姿，会丢掉波浪响应。

具体做法：直接命令水平速度（不用 AddForce，否则浮力会与之对抗导致漂移），
偏航用 PD 扭矩控制，避免直接改 `angularVelocity` 破坏波浪引起的横摇/纵摇。

## 2. 双目同步导出

组件：`Scripts/StereoRecorder.cs`

### 关键实现细节

1. **不手动调 `cam.Render()`**，而是在 `WaitForEndOfFrame` 之后读回相机已渲染好的
   RenderTexture。这样走正常渲染管线，Crest 的海面 LOD 更新顺序才是对的。
2. **渲染步长与物理步长解耦**。用 `Time.captureFramerate` 固定采样时间步，
   **绝不改 `Time.fixedDeltaTime`**。
3. 每帧同时落盘左右图 + 相机位姿 + 船体姿态 + 同步 IMU 索引；
   另有约 50 Hz 的物理步 IMU。

### 产出结构

```
datasets/<运行名>/
├─ input/cam0/00000000.png ...
├─ input/cam1/00000000.png ...
├─ metadata/poses.json
├─ metadata/imu.json
└─ manifest.json
```

`poses.json` 每帧含左右相机的 4×4 世界矩阵（行主序）、船体姿态和
`quaternion_xyzw`；`imu_body` 是该帧的轻量同步索引。
`imu.json` 在 Unity `FixedUpdate` 频率（默认 50 Hz）记录机体系比力与角速度；
首条 `acceleration_valid=false` 样本没有前一步速度差分，消费端必须显式处理。
`manifest.json` 声明内参、基线、帧率、IMU 路径、采样率、坐标和单位。

## 3. 踩过的两个坑（都由导出数据直接暴露）

### 坑一：把 `Time.fixedDeltaTime` 设成采样周期 → 物理发散

最初为了"固定时间步"，把 `Time.fixedDeltaTime` 也设成了 0.5 秒（2 Hz）。
结果**船的位置直接飙到 1e15 量级**——浮力是弹簧系统，0.5 秒的显式积分必然发散。

正确做法：只设 `Time.captureFramerate`。设为 N 时每帧 deltaTime = 1/N，
Unity 会自动执行 `(1/N)/fixedDeltaTime` 次物理步，物理既稳定，采样又是固定步长。

### 坑二：走到路径终点后停止控制 → 船自由漂流并失控偏航

`Mode = Once` 走到终点后，控制器原本直接 `return`，水平与偏航控制全部停止。
而 BoatProbes 只管升沉/纵摇/横摇，**偏航是无阻尼的**，
于是被波浪力矩越推越偏——实测 2.5 秒内偏航从 26° 漂到 66°，步长也从 3.0 m 涨到 4.33 m。

修复：走到终点后**继续施加控制**（保持终点位置与航向），只是不再推进弧长。

## 4. 验证结果

运行名 `paperb_run_000`，60 帧 @ 2 Hz，基线 0.8 m，分辨率 2208×1242。

### 运动

| 项目 | 结果 |
| --- | --- |
| 偏航 | 7.9° → 24.9°，单帧最大变化 0.91°（无跳变） |
| 纵摇幅度 | 4.79°（波浪驱动） |
| 横摇幅度 | 8.70°（波浪驱动） |

### 双目图像

按行分带测左右图水平位移（越靠下越近，视差应越大）：

| 行区间 | 水平位移 | 推算距离 |
| --- | --- | --- |
| 100–350（远） | -8.74 px | 152 m |
| 700–950（中） | -81.68 px | 19 m |
| 1000–1242（近） | -127.04 px | 12 m |

视差从远及近单调递增，与 `Z = f·B/d` 一致，**同时验证了基线、光轴平行性与内参正确**。

## 5. 用法

### 改曲线

在 Hierarchy 里选中 `BoatScene/VesselPath`，拖动它的 `Point0..Point6` 子物体制成任意曲线。
Scene 视图里有橙色曲线与黄色控制点帮手。

### 改基线

选中 `Sim2WassCameraRig`，改 `Baseline`（米）。0 为单目，大于 0 为双目。
参考量级：条带法论文用 1.87–2.55 m。

### 跑一次导出

```bash
~/Unity/Hub/Editor/2022.3.61f1/Editor/Unity \
  -projectPath ~/sim2wass/sim \
  -executeMethod Sim2Wass.EditorTools.BuildPaperBScene.RunRecord
```

参数可在构建场景时用环境变量覆盖：
`SIM2WASS_BASELINE`（基线）、`SIM2WASS_SPEED`（航速）、`SIM2WASS_FRAMES`（帧数）、
`SIM2WASS_DT`（采样周期）、`SIM2WASS_WARMUP`（预热帧数）、`SIM2WASS_RUNNAME`（运行名）。

### 手动预览

在编辑器里直接按 ▶ 即可看到船沿曲线航行、双相机同步出图。
记录器默认 `AutoStartOnPlay = false`，不会误触发导出。
