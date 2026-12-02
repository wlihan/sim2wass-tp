# Research state

- Workflow: `SINGLE_AGENT`
- Planner: `DISABLED`
- Reviewer subagents: `DISABLED`
- Research scope: `VISUAL_PRIMARY_IMU_AUXILIARY`
- Task ID: `T028`
- Phase: `GEOMETRY_CANDIDATES_FOUND`
- Main model/effort: `Codex (GPT-5)`, current session effort
- Last updated: `2026-11-20 Asia/Shanghai`

## Frozen candidate

- visual 310；
- integrated-heave 25；
- acceleration-equivalent heave 25；
- ridge λ=30；
- 30 秒窗口。
- 原生高频 IMU 优先：50 Hz `metadata/imu.json`；旧数据回退 pose 诊断链。

## Current evidence

- T018 on untouched tpblind2：16 个核心组、7 个长周期组。
- combined overall/long：`0.7996/0.9382 s`。
- visual：`1.0648/1.4118 s`。
- persistence：`1.5684/1.4638 s`。
- true-heave upper bound：`0.7816/0.8392 s`。
- T019 native IMU 工程审计：smoke 和 4 个代表组全部
  `NATIVE_IMU_PASS`。
- Native heave 波形相关中位 `0.865`，峰值周期与真实 heave 一致。
- 4 组冻结模型诊断：combined overall/long `1.237/1.425 s`；
  visual `1.807/1.984 s`；persistence `2.547/2.228 s`。
- combined 相对 true-heave long 超门槛 `0.264 s`，verdict
  `NATIVE_DIAG_PARTIAL`。
- 旧 T018 结果逐字节复现；完整测试 `95/95`。
- T020 独立 native 盲测：18 个新 seed、16 个核心组、6 个长周期组。
- combined overall/long `0.9824/1.6295 s`；visual `1.1747/1.9529 s`；
  persistence `1.5294/1.4894 s`；true upper `0.9515/1.5060 s`。
- combined 总体胜 visual/persistence；long 胜 visual、在 true 上界容差内，
  但比 persistence 差 `0.1401 s`。
- Verdict：`NATIVE_BLIND_PARTIAL`。
- T021：`[8,10)` combined 与 true fusion 均低估约 `1.5–1.63 s`；
  `|error|` 与 Tp 的 Spearman `+0.547`。
- combined vs persistence long CI 跨零，逐组胜 4/6；不能把 `0.14 s`
  聚合差解释为稳定机制差异。
- pose-derived combined overall/long `1.0207/1.5737 s`；native
  `0.9824/1.6295 s`。native 总体略好、long 略差，CI 均跨零。
- 当前完整测试 `122/122` 通过。
- T022：114 个开发组中，temporal 长波描述符族最大 |r| `0.521`，
  置换检验 p `0.0005`；长周期子集最强 `temporal_band_6-9s_ch16`
  r `0.798`。
- T019–T021 快照已提交：`1176d0e`。
- T022 快照已提交：`16c1111`。
- T023：每套划分训练组内选 8 个 temporal 长波特征；visual+lowwave
  mean overall/long `0.6398/1.4585 s`，相对 visual
  `0.6392/1.4544 s` 轻微退化；verdict
  `LONGWAVE_DEV_NOT_SUPPORTED`。
- T023 审查：负结果主要来自重复列拼接和“整体 r 优先”的选择目标；
  不是长波视觉信号被否定。
- T024：固定 24 维非重复 temporal 长波聚合；visual+longwave24
  mean overall/long `0.6141/1.3913 s`，相对 visual
  `0.6392/1.4544 s` 改善；四个 split overall 均改善。
- T025：独立 native blind 17 个核心组、7 个长周期组；visual
  `1.0243/1.4092 s`，visual+longwave24 `1.0144/1.3701 s`，
  persistence `1.1002/0.9819 s`；增益未过门槛，verdict
  `LONGWAVE_BLIND_NOT_SUPPORTED`。
- T026：开发集平均增益 `+0.0239 s`、盲测 `+0.0099 s`，短周期和高
  Hs 分档退化；verdict `DEV_GAIN_NOT_REPLICATED`。
- T027：T025 长周期组 0/7 达到 λ/2，孔径/半波长中位数 `0.301`；
  verdict `GEOMETRY_LIMITED`。
- T028：9/9 组合达到 λ/2；10° 俯角约 `2.46–2.52` 倍半波长，
  15/20° 俯角约 `1.28–1.31` 倍半波长。verdict
  `CANDIDATE_REACHES_HALF_WAVELENGTH`。

## Next action

保持不训练模型。下一项 T029 只做候选图像质量筛选：海天线、遮挡、
纹理和运动模糊；筛选通过后再讨论模型与 blind。
