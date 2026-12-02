# Current handoff

- Workflow: `SINGLE_AGENT`
- Research scope: `VISUAL_PRIMARY_IMU_AUXILIARY`
- Last completed task: `T028`
- Next task: `T029` candidate image-quality screening
- Updated: `2026-11-20 Asia/Shanghai`

## Frozen hybrid candidate

- visual：310 维 temporal+scale。
- integrated heave：25 维 PSD。
- acceleration-equivalent heave：25 维 PSD。
- ridge λ=30；30 秒/60 帧。
- 原生高频 IMU：50 Hz `metadata/imu.json`，2 Hz 区间均值降采样。
- 姿态滤波 α、PSD 频带和降采样协议固定。

## Current evidence

- T013 true-heave fusion 新 seed 验证通过。
- T014 25 秒 integrated candidate 长周期不通过。
- T015 合成 IMU 扰动稳健。
- T016 complete IMU chain partial。
- T018 combined candidate on untouched tpblind2：
  - 16 个核心、7 个长周期组；
  - overall `0.7996 s`；
  - long `0.9382 s`；
  - visual `1.0648/1.4118 s`；
  - persistence `1.5684/1.4638 s`；
  - true-heave upper bound `0.7816/0.8392 s`。
- 六项 T018 预注册检查全部通过。
- T019 native smoke 与 4 个代表组全部通过工程审计。
- Native 4 组诊断不是盲测：
  - combined overall/long `1.2366/1.4247 s`；
  - visual `1.8065/1.9844 s`；
  - persistence `2.5472/2.2281 s`；
  - true-heave upper `1.2004/1.1609 s`；
  - long 比上界多 `0.2638 s`；
  - verdict `NATIVE_DIAG_PARTIAL`。
- Native heave 波形相关中位 `0.865`，峰值周期与真实船体 heave 一致。
- 旧 T018 输出逐字节复现，完整测试 `95/95`。
- T020 盲测：
  - 18 个全新 seed、16 个核心组、6 个长周期组；
  - combined overall/long `0.9824/1.6295 s`；
  - visual `1.1747/1.9529 s`；
  - persistence `1.5294/1.4894 s`；
  - true upper `0.9515/1.5060 s`；
  - long 比 persistence 差 `0.1401 s`；
  - verdict `NATIVE_BLIND_PARTIAL`。
- T021：
  - `[8,10)` combined/true fusion Bias `-1.630/-1.506 s`；
  - combined vs persistence long CI `[-1.175,+0.745]`，逐组胜 4/6；
  - pose-derived combined overall/long `1.0207/1.5737 s`，native
    `0.9824/1.6295 s`，差异 CI 跨零；
  - `|error|` 与 Tp Spearman `+0.547`。
- 当前完整测试 `122/122`。
- T022：
  - 114 开发组，156 个 temporal 长波候选；
  - family-wise p `0.0005`，最佳单特征 r `0.521`；
  - long 子集最强 `temporal_band_6-9s_ch16` r `0.798`；
  - verdict `LONGWAVE_VISUAL_SIGNAL_PRESENT`。
- T019–T021 快照提交 `1176d0e`，标签
  `snapshot/t019-t021-20261130`。
- T022 快照提交 `16c1111`。
- T023：
  - 每套划分训练组内选 8 个 temporal 长波特征，λ=30；
  - visual `0.6392/1.4544 s`；
  - visual+lowwave `0.6398/1.4585 s`；
  - verdict `LONGWAVE_DEV_NOT_SUPPORTED`。
- T023 review：负结果主要来自重复列拼接和整体相关性选择，不否定 T022
  信号；长周期强相关的 `temporal_band_6-9s_ch16` 未被各 split 选中。
- T024：固定 24 维 ROI/长波聚合的非重复 temporal 表征；
  visual+longwave24 开发集 mean overall/long
  `0.6141/1.3913 s`；verdict `LONGWAVE_DEV_SUPPORTED`。
- T025：17 核心组、7 长周期组；visual `1.0243/1.4092 s`，
  visual+longwave24 `1.0144/1.3701 s`，persistence
  `1.1002/0.9819 s`；gain 未过门槛，verdict
  `LONGWAVE_BLIND_NOT_SUPPORTED`。
- T026：开发集平均增益 `+0.0239 s`、盲测 `+0.0099 s`；verdict
  `DEV_GAIN_NOT_REPLICATED`。停止继续扩展 temporal 长波特征。
- T027：T025 长周期组 0/7 达到 λ/2，单帧孔径/半波长中位数 `0.301`；
  verdict `GEOMETRY_LIMITED`。
- T028：9/9 组合达到 λ/2；10° 俯角约 `2.46–2.52` 倍半波长，
  15/20° 俯角约 `1.28–1.31` 倍半波长。verdict
  `CANDIDATE_REACHES_HALF_WAVELENGTH`。

## Workflow change

- Planner/Reviewer 自动接力已停止。
- 旧 `review.md` 和叶子代理提示词已删除。
- 后续由主代理完成实验、测试、证据核验和 Git 快照。

## Next action

保持不训练模型。T029 只做候选图像质量筛选：海天线、遮挡、纹理和运动
模糊；不启动 blind。
