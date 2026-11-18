# Current handoff

- Task ID: `T013`
- Status: `REVIEW_UNVERIFIED`
- Updated: `2026-11-18 Asia/Shanghai`
- Owner: Main agent
- Plan revision: `1`
- Next owner: none（Reviewer 自动链路连续失效）

## Work completed

生成全新 seed 批 `tpblind_20261118_180000`：20 个 run、20 个独立 seed，
seed 22001–22020 均未在已有数据中出现。完成 180 帧图像、49 浮标标签、
192 px frame cache 和 temporal/scale cache。新批严格只用于测试。

## Data audit

- 20/20 run usable；
- 19 个核心域组；
- 9 个 `Tp>=7.5 s` 组；
- 覆盖 Tp `3.98–9.89 s`、Hs `0.63–1.85 m`；
- 无参数、标签或缓存不完整。

## Model protocol

- Visual：既有 310 维；
- Heave：25 维；
- Fusion：335 维；
- Ridge λ=30，固定；
- 训练仍为原 114 个开发组，新批不进入训练。

## Results

- 四套开发平均 MAE：visual `0.6392`、heave `0.6186`、
  fusion `0.5324 s`。
- 新 seed overall MAE：visual `0.9926`、heave `1.1271`、
  fusion `0.7587 s`。
- 新 seed `Tp>=7.5 s` MAE：visual `1.5280`、heave `1.6965`、
  fusion `1.1195 s`。
- 新 seed persistence overall/long MAE：`1.3958/1.2120 s`。
- Fusion 相对 persistence overall/long 改善 `0.6371/0.0925 s`；长周期
  ≤0.5 s 命中率 fusion 33.3%，persistence 44.4%。
- Fusion vs visual bootstrap `+0.2340 s`，CI `[+0.0633,+0.4191]`；
  fusion 在 13/19 组获胜。
- 预注册 verdict：`FUSION_EXTERNALLY_SUPPORTED`。
- 完整测试 70 项通过。

## Decision

- visual+heave 的增益已在真正新 seed 批复现。
- 总体明显超过 persistence；长周期 MAE 略优，但命中率不占优。
- 绝对精度仍未达到项目验收目标；这是视觉+IMU 辅助候选，不是纯视觉验收通过。
- 下一项评估 25 秒因果窗的同一融合方案；30 秒结果作为上界。

## Risk

- 真实 IMU 噪声、标定和跨设备泛化尚未验证。
- T006–T013 均为 `REVIEW_UNVERIFIED`，不得标 PASS。
- 本轮未执行 Git 写操作。
