# 仿真环境功能验证

Unity 授权激活后对 Crest 仿真链路做的端到端验证，以及过程中确认的关键 API 行为。

## 1. 验证方法

写了两个编辑器脚本（在 `sim/Assets/Sim2Wass/Editor/`）：

| 脚本 | 作用 |
| --- | --- |
| `SceneInspect.cs` | 打开场景，导出完整层级与组件清单，检查 Crest 关键类型是否可用 |
| `SmokeTest.cs` | 进播放模式跑 180 帧，采样海面高度、离屏抓图，输出报告 |

运行方式：

```bash
UNITY=~/Unity/Hub/Editor/2022.3.61f1/Editor/Unity
PROJ=~/sim2wass/sim

# 场景探测
$UNITY -batchmode -quit -projectPath $PROJ \
  -executeMethod Sim2Wass.EditorTools.SceneInspect.Inspect

# 冒烟测试（注意：不要加 -batchmode，见第 4 节）
$UNITY -projectPath $PROJ \
  -executeMethod Sim2Wass.EditorTools.SmokeTest.Run
```

## 2. 结果：全部通过

### 2.1 BoatDev 场景结构

```
BoatScene
├─ DemoCamera            [Camera, LerpCam, CamController, UnderwaterRenderer]
├─ Ocean                 [OceanRenderer]
├─ OceanInputs
│  ├─ Waves              [ShapeFFT]        ← FFT 波浪
│  ├─ WavesPatch         [ShapeFFT, Spline]
│  └─ WaveParticles / RippleTest / ...
├─ Environment / DemoLighting / Sun  [Light, Directional]
└─ Objects
   ├─ BoatProbes         [BoatProbes, Rigidbody]   ← 浮力点驱动的船
   ├─ BoatAlignNormalAI / BoatAlignNormalPlayer
   ├─ FloatingObject / FloatingOpenContainer       [SimpleFloatingObject]
   └─ ...
```

### 2.2 Crest 关键类型可用性

| 类型 | 状态 |
| --- | --- |
| `Crest.OceanRenderer` | OK |
| `Crest.SampleHeightHelper` | OK |
| `Crest.ICollProvider` | OK |
| `Crest.OceanWaveSpectrum` | OK（注意：**不叫** `WaveSpectrum`） |

### 2.3 海面渲染

相机离屏渲染到 1280×720 RenderTexture 并成功读回 PNG。
画面中可见波浪细节与**太阳镜面闪烁（sun glitter）**——这正是 WASS 立体匹配所依赖的特征。

### 2.4 波面高度采样

5 个采样点在 t≈0.07 s 与 t≈3 s 两个时刻的高度：

| 采样点 | 起始 (m) | 结束 (m) | 变化 (m) |
| --- | --- | --- | --- |
| p0 (0, 0, 0) | -0.0141 | +0.1077 | +0.1217 |
| p1 (-21.3, 2.3, 24.1) | -0.0576 | -0.0273 | +0.0302 |
| p2 (-21.3, 2.3, 19.1) | -0.3940 | -0.2888 | +0.1052 |
| p3 (-21.3, 2.3, 29.1) | -0.0176 | +0.0071 | +0.0247 |
| p4 (-11.3, 2.3, 24.1) | -0.1482 | +0.0095 | +0.1577 |

5/5 采样点都拿到有效高度且随时间演化 ⇒ FFT 波场在运行，碰撞查询可用。

## 3. 关键 API 行为（写导出代码时必须遵守）

### 3.1 高度查询是异步双缓冲的

**这是最容易踩的坑。** 读 `Collision/QueryBase.cs` 与 `CollProviderBakedFFT.cs` 确认：

```csharp
NativeArray<Vector3> _queryResults;       // 本帧结果
float _queryResultsTime = -1f;
NativeArray<Vector3> _queryResultsLast;   // 上一帧结果
```

`Query()` 只是把查询点写进环形缓冲，计算着色器在**下一帧**才把结果算回来。
因此：

- 必须**每帧调用** `Init()` + `Sample()`，第二次起才能拿到有效值
- 返回的高度**对应上一帧的波面**，存在一帧延迟
- 只在某一帧单独调用一次，必然返回 `false`

参考实现见 `smoke_report` 对应的 `SmokeTest.SubmitAndCollect()`。

### 3.2 其他要点

| 事项 | 说明 |
| --- | --- |
| `OceanRenderer.Instance` | 全局单例，`.SeaLevel`、`.CollisionProvider`、`.FrameCount` 可用 |
| 谱资产类名 | `Crest.OceanWaveSpectrum`（ScriptableObject，可编辑每个波长带的功率） |
| 程序集引用 | `Crest.asmdef` 的 `autoReferenced: true`，所以放在 `Assets/` 下的普通脚本能直接用 `Crest` 命名空间，无需额外配 asmdef |

## 4. batchmode 下海面不渲染（已排查，决策：走图形界面）

| 模式 | 高度采样 | 海面渲染 |
| --- | --- | --- |
| 图形界面（`-projectPath`，不加 `-batchmode`） | ✅ 正常 | ✅ 正常 |
| `-batchmode` | ✅ 正常 | ❌ **水面不出现**（202.8 恒定亮度，只见天空与物体黑剪影） |

已确认 Crest 源码中**没有**任何 batchmode 相关分支，属于 Unity 批处理模式渲染路径的差异。
批处理模式下 LOD 数据仍在生成（否则碰撞查询不会成功），只是最终水面没画出来。

### 排查过程与硬证据

在两种模式下打印渲染状态，得到的判别性证据：

| 指标 | 图形界面 | batchmode |
| --- | --- | --- |
| `OceanChunkRenderer` 数量 | **88**（全部 enabled/激活） | **0** |
| 首个分块 | `Tile_L6_FatXZOuter`，在视锥内 | 不存在 |
| 抓图均值亮度 | 167.5 → 145.6（变化） | 202.8 → 202.6（恒定） |
| `OceanRenderer.Instance` | 非空 | 非空 |
| `Camera.main` / `ViewCamera` / `Viewpoint` | DemoCamera | DemoCamera |
| 波面高度采样 | 正常 | 正常 |

关键结论：**batchmode 下不是"水面没画出来"，而是 Crest 的海面网格压根没有被创建**（0 vs 88）。
由于 `OceanRenderer.Instance` 非空，说明 `OnEnable` 确实执行过，问题出在建网格那一步被跳过了。

代码位置：`OceanRenderer.cs` 的 `OnEnable()`（约 584 行）在入口处有 `if (_isInitialized) { Enable(); return; }`，
真正的 `OceanBuilder.GenerateMesh()` 在约 684 行，位于这个提前返回之后。

机制推断（尚未最终坐实）：编辑器默认的 "Enter Play Mode Options" 关闭了 Reload Domain / Reload Scene，
进入播放模式时场景对象实例被复用，`_isInitialized` 已是 `true`，于是跳过建网格；而图形界面模式下有
Scene View 且应用处于激活态，Crest 注册的编辑期更新路径（`EditorUpdate`，其首道守卫是
`InternalEditorUtility.isApplicationActive`）能把海面补建出来，批处理下这条路径不生效。

> 尝试强制开启域重载来验证该推断时失败：域重载会清空编辑器脚本的静态字段与
> `EditorApplication.update` 订阅，导致测试脚手架自身挂死。
> 这反过来说明——**导出控制器必须写成挂在场景里的 MonoBehaviour，而不是编辑器脚本 + 静态状态**。

### 决策

**记录模式走图形界面模式。** 本机有真实 X 会话（`DISPLAY=:1`），会弹出编辑器窗口，但全程可自动化，无需人工干预。

后续若要无人值守，正确路径是先把导出控制器改成场景 MonoBehaviour，再重测 batchmode；
装 Xvfb 是最后的备选（Vulkan + Xvfb 不保证可用）。

## 5. 遗留观察

- 演示场景里的船体在画面中呈**黑色剪影**。当前视角太阳在船体后方，属逆光，暂时判断为正常。我们自己搭场景时要重新确认材质与光照。
- 日志里有 `Error opening a HTTP REST server port between 38000 and 38100`，非致命，暂未发现影响。

## 6. 参数化改造后的验证（2026-10-08）

这一节验证的不是渲染，而是**参数链路**：参数能不能从配置文件一路走到场景、再到数据集里可查。
顺带量了两个做受控实验必须先知道的性质。

### 6.1 端到端：`configs/sim.env` → `run_sim.sh` → 数据集

```bash
SIM2WASS_RUNNAME=paperb_run_001 ./scripts/run_sim.sh
```

结果：**通过，全程 23 秒**（构建约 7 s，导出约 16 s，32 帧）。产出：

| 检查项 | 结果 |
| --- | --- |
| 构建日志回显的参数 | `相机支架 (0, 7.5, 3.0) 俯角 32°`、`基线 2 m`、`风速 150 km/h` |
| 海况参数是否落到组件上 | 场景里 `_overrideGlobalWindSpeed: 1`、`_windSpeed: 150`（改之前是 `0` / `20`，实际生效值同为 150） |
| 图像 | `input/cam0`、`input/cam1` 各 32 张 PNG |
| 真值 | 32 帧 × 60 × 60，缺失 0 帧 |
| 参数留档 | `datasets/paperb_run_001/params.json` + `sim.env`（参数文件原样副本） |

> `SIM2WASS_WIND_SPEED` 是本轮新增的参数。它走的是 Crest `ShapeWaves._overrideGlobalWindSpeed`
> 这条组件级覆盖路径，标定基准是 `OceanRenderer._globalWindSpeed = 150`（km/h），
> 所以默认值 150 与原状态**完全等价**，只是从"隐式跟随全局值"变成"显式可调"。

### 6.2 可复现性：同一份参数重跑，结果一致

同样的参数再导出一遍（`paperb_run_002`），真值在 15~35 m 区间的 Hs：

| 数据集 | Hs（前向 15~35 m） |
| --- | --- |
| `paperb_run_001` | 1.8743 m |
| `paperb_run_002` | 1.8760 m |

差 0.09%。**结论：仿真是可复现的**，`Time.captureFramerate` 固定时间步起作用了，
没有引入随机性。这一点很重要——它意味着后面调参时观察到的差异来自参数本身，
而不是"每次跑都不一样"。

### 6.3 发现：真值 Hs 对统计区域非常敏感

对比 `paperb_run_000`（真值网格 30×30 m、中心前向 20 m）与 `paperb_run_001`
（20×20 m、中心前向 25 m），都取前向 15~35 m：

| 数据集 | 真值 Hs |
| --- | --- |
| `paperb_run_000` | 1.632 m |
| `paperb_run_001` | 1.874 m |

差 15%。把 `paperb_run_000` 的横向范围从 ±15 m 收到 ±10 m，Hs 立刻变成 1.864 m，
与 `paperb_run_001` 对上 —— 说明差异**不是**两次仿真的水不一样，而是统计区域不同。
进一步把 `paperb_run_001` 分带统计：

| 前向 | Hs | | 横向 | Hs |
| --- | --- | --- | --- | --- |
| 15~20 m | 2.038 m | | −10~−5 m | 0.800 m |
| 20~25 m | 2.049 m | | −5~0 m | 1.736 m |
| 25~30 m | 1.687 m | | 0~5 m | 2.617 m |
| 30~35 m | 1.283 m | | 5~10 m | 1.373 m |

同一片海、同样的时间，分带 Hs 能从 0.80 变到 2.62。原因是**有限样本**：
20×20 m 的一块水面 × 16 秒，只包含少数的长波分量，空间上远谈不上均匀。

**对后续工作的影响（重要）**：

1. 真值 Hs 不是一个"物理常数"，而是"某区域某时段的统计量"。**做受控实验时，
   真值网格的参数必须固定不变**，否则前后两次的 Hs 不可比。这正是要把参数写进
   `params.json` 的原因。
2. 论文里的对比都是在很大的一片海面上做的（塔架与船舶实测覆盖范围远大于 20 m），
   所以他们的 Hs 比我们稳定。要降低本工程的统计噪声，方向是**把真值网格做大**
   （在避开船体扰动区的前提下）和/或**增加帧数**。
3. 上一轮报出的"重建偏高 39%"，其真值基准本身带这个量级的采样不确定性，
   值得在排查时一并考虑：先用更大的统计区域把真值基准钉稳，再谈偏差。

### 6.4 顺带修掉的一个界面死锁

跑第 ⓪ 页时发现：从 Python 调 Unity，`_run()` 会**永久卡住**，一行日志都出不来。

原因不在 Unity，在读取方式。`_run()` 用 `select` 等数据、再用
`proc.stdout.read(1024)` 取数据。`proc.stdout` 是带缓冲的文件对象，
它的 `read(n)` 要**读满 n 字节或遇到 EOF** 才返回；而 Unity 会派生一个长期存活的
后台进程 `UnityPackageManager`，它继承了 stdout 管道 —— 于是 Unity 自己早就退出了
（`poll()` 返回 0，进程已是僵尸），管道却永远不 EOF，`read()` 就一直阻塞。

实测证据：卡住时 `ps --ppid <python> ` 只看到一个 `<defunct>` 的 Unity，
python 停在 `wchan = pipe_read`；顺着管道 inode 找，写端挂在
`/proc/<UnityPackageManager>/fd/2` 上。

改法：以「直接子进程是否退出」作为终止条件（退出后给 2 秒宽限期排空残留输出），
并把读取换成 `os.read(proc.stdout.fileno(), 4096)` —— 直接读文件描述符，
只返回当前可用的数据，不会等读满。

验证：构造 `bash -c 'sleep 45 & echo hi'` 这个"子进程退了但后台进程占着管道"的
最小复现，修复前挂满 60 秒被 timeout 杀掉，修复后 **2.0 秒**返回且输出完整；
Unity 构建经界面路径重跑 **7.8 秒**完成。
