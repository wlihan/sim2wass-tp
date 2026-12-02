# Plan history

## T028: camera geometry sweep

- Status: `COMPLETED`
- Updated: `2026-12-02 Asia/Shanghai`

### Protocol

同一 Tp9 海况、零航速，生成 10/12/15 m 机位 × 10/15/20° 俯角；
最大几何采样距离 150 m，要求 λ/8 地面采样。

### Outcome

9/9 组合达到 λ/2。10° 俯角 aperture/(λ/2) 约 `2.46–2.52`，
15/20° 俯角约 `1.28–1.31`。Verdict
`CANDIDATE_REACHES_HALF_WAVELENGTH`。

### Next

T029 只做候选图像质量筛选，再讨论模型。

## T027: observation geometry feasibility

- Status: `COMPLETED`
- Updated: `2026-11-30 Asia/Shanghai`

### Objective

只使用 T025 pose/manifest，判断当前 7.5 m、20° 俯角的稳定空间孔径是否
足以解析 8–10 s 长波。

### Outcome

长周期组 0/7 达到 λ/2；单帧孔径/半波长中位数 `0.301`；30 秒窗口
周期数最少 `3.35`。Verdict `GEOMETRY_LIMITED`。

### Next

T028 只做 10/12/15 m 机位、10/15/20° 俯角的几何数据扫掠。

## T026: development-to-blind gain comparison

- Status: `COMPLETED`
- Updated: `2026-11-30 Asia/Shanghai`

### Objective

只读 T024/T025 原始预测，判断 24 维 temporal 长波聚合的开发增益是否
在独立盲测复现。

### Outcome

开发集平均增益 `+0.0239 s`，盲测 `+0.0099 s`；两者胜率均为
`64.7%`，但短周期和高 Hs 分档退化。Verdict
`DEV_GAIN_NOT_REPLICATED`。

### Next

T027 只做观测几何、机位或数据定义可行性分析。

## T025: independent long-wave blind validation

- Status: `COMPLETED`
- Updated: `2026-11-30 Asia/Shanghai`

### Protocol

在 seed `34001–34018` 的独立 native blind 上验证 T024 的
`visual+longwave24`，冻结 24 维聚合、ridge λ=30 和 30 秒窗口。

### Outcome

17 个核心组、7 个长周期组。visual overall/long
`1.0243/1.4092 s`；visual+longwave24 `1.0144/1.3701 s`；
persistence `1.1002/0.9819 s`。增益未过预注册门槛，Verdict
`LONGWAVE_BLIND_NOT_SUPPORTED`。

### Next

T026 只读 T025 原始预测做误差解剖，解释开发集增益为何未复现。

## T024: fixed aggregate temporal long-wave features

- Status: `COMPLETED`
- Updated: `2026-11-30 Asia/Shanghai`

### Protocol

从 temporal 特征固定构造 24 维非重复长波聚合，使用四套开发划分和
ridge λ=30；不读取 blind，不做标签驱动特征选择。

### Outcome

visual mean overall/long `0.6392/1.4544 s`；visual+longwave24
`0.6141/1.3913 s`；四个 split overall 均改善。Verdict
`LONGWAVE_DEV_SUPPORTED`。

### Next

T025 只做一次独立 native blind，冻结 `visual+longwave24`、λ=30 和
当前开发结果。

## T023: low-dimensional temporal long-wave validation

- Status: `COMPLETED_REVIEWED`
- Updated: `2026-11-30 Asia/Shanghai`

### Protocol

每套开发 split 只用训练组，从 T022 的 156 个候选中选出 8 个相关性较强且
彼此 |r|<0.95 的 temporal 特征；ridge λ=30；比较 visual、lowwave-only、
visual+lowwave 和 persistence。

### Outcome

visual mean overall/long `0.6392/1.4544 s`；visual+lowwave
`0.6398/1.4585 s`。拼接后平均 overall/long 轻微退化，
Verdict `LONGWAVE_DEV_NOT_SUPPORTED`。

### Next

审查结论：负结果主要来自重复列拼接和“整体 |r| 优先”的选择目标。
T024 只预注册非重复列的低维长波表征，优先使用长周期子集相关性更强的
temporal band 特征；不扫 K/λ，不进入 blind。

## T022: development-only long-wave separability

- Status: `COMPLETED`
- Updated: `2026-11-30 Asia/Shanghai`

### Objective

只读开发集，确认视觉 temporal 低频特征中是否存在稳定的低维长波 Tp 信号。

### Outcome

114 个开发组、156 个 temporal 长波候选；family-wise 置换检验
p=`0.0005`，最佳单特征 r=`0.521`。长周期子集最强特征
`temporal_band_6-9s_ch16` r=`0.798`。Verdict：
`LONGWAVE_VISUAL_SIGNAL_PRESENT`。

### Next

T023 在开发集预注册一个低维 temporal 长波表征，固定四套划分；
开发稳健性通过后再进入 blind。

## T020: independent native blind validation

- Status: `COMPLETED`
- Updated: `2026-11-20 Asia/Shanghai`

### Objective

在未参与 T013–T019 选择、未查看的新 seed 上，冻结验证 Unity 原生
高频 IMU + visual hybrid 的实际泛化能力。

### Fixed protocol

- seed：`33001–33018`，生成前检查未出现。
- 初始 14 组；若只看标签覆盖仍未达到长周期门槛，在模型运行前用同一协议
  补采 `33015–33018`。目标至少 12 个核心组、6 个 `Tp>=7.5 s` 组。
- CAMY=7.5 m、PITCH=20°、180 帧、2 Hz、0.5 m/s、完整浮标标签。
- visual 310 + integrated 25 + acceleration-equivalent 25。
- ridge λ=30、30 秒窗口、native IMU 轴/符号/0.5 秒均值降采样固定。
- 数据只做一次冻结模型预测，不用于训练或任何参数选择。

### Pre-registered success

- `NATIVE_BLIND_SUPPORTED`：
  - 至少 12 个核心组、6 个长周期组；
  - combined overall/long 均优于 visual；
  - combined overall/long 均优于 persistence；
  - combined 相对 true-heave 上界 overall 退化≤0.10 s、long≤0.20 s。
- `NATIVE_BLIND_PARTIAL`：相对 visual/persistence 有增益，但上界检查未全过。
- `NATIVE_BLIND_NOT_SUPPORTED`：未优于 visual 或 persistence。
- `NATIVE_BLIND_INSUFFICIENT`：数据覆盖不满足前置条件。

### Stop conditions

- seed、参数组或 run 名与已有数据重复；
- 任一 run 缺少 native IMU、标签、truth 或 cache；
- 看到测试指标后修改模型或处理链；
- 新批被重新用于训练。

### Outcome

18 个全新 seed、16 个核心组、6 个长周期组；全部 IMU 审计通过。
combined overall/long `0.9824/1.6295 s`，优于 visual 和 persistence 的
overall，也优于 visual long；但 long 比 persistence 差 `0.1401 s`。
Verdict：`NATIVE_BLIND_PARTIAL`。

## T021: native-blind error anatomy

- Status: `COMPLETED`
- Updated: `2026-11-20 Asia/Shanghai`

### Scope

只读取 T020 已保存的逐组预测，不训练、不调参；按 Tp、Hs、方向分档，
并计算 combined vs persistence 的 group bootstrap。

### Outcome

- `[8,10)` combined 与 true-heave fusion 均低估约 `1.5–1.63 s`。
- combined vs persistence long 均值差 `-0.140 s`，CI
  `[-1.175,+0.745]`，逐组胜 4/6；方向不稳定。
- pose-derived combined overall/long `1.021/1.574 s`，native
  `0.982/1.630 s`；native long 略差但 CI 跨零。
- `|error|` 与 Tp 的 Spearman `+0.547`。
- 下一项只研究长周期动态范围压缩与 30 秒可辨识性，停止 IMU 再调参。

## T019: native IMU integration diagnostic

- Status: `COMPLETED`
- Updated: `2026-11-20 Asia/Shanghai`

### Objective

验证 Unity 物理步原生高频 IMU，并将它接入冻结 hybrid 模型；独立确认原生输入
是否仍能带来视觉之外的增益。

### Protocol

- 高频 IMU 约 50 Hz；2 Hz 姿态窗口前做 0.5 秒区间均值。
- Unity 船体轴固定为 `x=pitch, y=yaw, z=roll`。
- 原生物理步样本优先；无 `imu.json` 的旧 run 回退 pose 诊断链。
- smoke 检查采样率、dt、有限值、重力模长、坐标契约和陀螺积分姿态误差。
- 4 个已查看代表组只做链路诊断，不进入训练，不是盲测。
- 模型、λ、窗口、频带和 α 全部冻结。

### Decision

- `NATIVE_DIAG_SUPPORTED`：IMU 审计全过，combined 优于 visual/persistence，
  且 overall/long 都在 true-heave 上界容差内。
- `NATIVE_DIAG_PARTIAL`：IMU 审计全过且相对基线有增益，但 true 上界检查失败。
- `NATIVE_DIAG_NOT_SUPPORTED`：相对 visual 或 persistence 没有增益。
- `NATIVE_DIAG_INSUFFICIENT`：组数或长周期覆盖不足。

### Outcome

`NATIVE_DIAG_PARTIAL`：四组 IMU 审计全过，combined 优于 visual/persistence；
long `1.4247 s`，比 true-heave 上界多 `0.2638 s`，仍高于 `0.20 s` 容差。

## T018: independent hybrid validation

- Task ID: `T018`
- Revision: `1`
- Status: `COMPLETED`
- Owner: Main agent
- Updated: `2026-11-18 Asia/Shanghai`

## Objective

在完全未参与 T013–T017 选择的**全新 seed** 批上验证冻结的
visual + integrated-heave + acceleration-spectrum candidate。

## Frozen candidate

- 310 维 visual temporal+scale。
- 25 维 integrated-heave PSD。
- 25 维 acceleration-equivalent heave PSD。
- 360 维拼接特征；ridge λ=30。
- 30 秒窗口、60 帧、2 Hz。
- 固定 realistic IMU profile 和姿态滤波参数。

## Test batch

- 新 tag，例如 `tpblind2_20261119_*`。
- 至少 20 个独立 seed。
- PITCH=20°、CAMY=7.5 m、180 帧、完整浮标标签。
- 新批只做 test，不进入训练或参数选择。

## Comparisons

- pure visual；
- true-heave visual+heave upper bound；
- integrated-heave full IMU；
- acceleration-equivalent full IMU；
- frozen combined full IMU；
- persistence。

## Decision

- `HYBRID_BLIND_SUPPORTED`：
  - combined overall/long 均优于 visual；
  - overall/long 均优于 persistence；
  - combined 相对 true-heave 上界 overall 退化≤0.10 s、long 退化≤0.20 s。
- `HYBRID_BLIND_PARTIAL`：topline 改善但未满足全部门槛。
- `HYBRID_BLIND_NOT_SUPPORTED`：combined 未优于 visual 或相对上界退化超限。

## Stop conditions

- 新 seed 与旧数据重复；
- 核心组长周期覆盖不足；
- 任何模型参数根据新批结果再次修改；
- 完整 IMU/visual/truth 窗口未对齐。
