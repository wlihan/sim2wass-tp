# Workflow state

- Task ID: `T013`
- Mode: `COMPACT`
- Phase: `REVIEW_UNVERIFIED`
- Review round: `0`
- Planner status: `SKIPPED`
- Main Producer status: `COMPLETED`
- Reviewer status: `REVIEW_UNVERIFIED`
- Main model/effort: `Codex (GPT-5)`（当前窗口）
- Planner model/effort: `not used`
- Reviewer model/effort: `自动链路连续失败，后置`
- Last updated: `2026-11-18 Asia/Shanghai`

## Previous tasks

- `T006`–`T012` 均为 `REVIEW_UNVERIFIED`。
- T012 生产侧候选：visual+heave 在四套开发均改善；tpval20 overall 与长周期
  明显改善，但 tpval20 已不是盲测。

## Current evidence

- T013 预注册 verdict：`FUSION_EXTERNALLY_SUPPORTED`。
- 新 seed 批 19 个核心组、9 个长周期组，均未参与训练或 T012 选择。
- 新批 visual MAE `0.9926 s`，fusion `0.7587 s`；
  visual long `1.5280 s`，fusion long `1.1195 s`。
- Fusion 相对 visual bootstrap `+0.2340 s`，CI `[+0.0633,+0.4191]`。
- 完整测试 70 项通过。

## Next action

冻结 visual+heave 候选。下一项评估 25 秒因果窗的同一融合方案，并保留
30 秒结果作为上界；不继续调 heave 维数或 λ。

## Governance

- 禁止 Git 写操作。
- 新批次仅作 test，不进入训练或任何参数选择。
- 冻结 T012 的 λ、视觉特征、heave PSD 和拼接方式。
