# Current task

- Task ID: `T013`
- Revision: `1`
- Mode: `COMPACT`
- Status: `COMPLETED_REVIEW_UNVERIFIED`
- Created by: Main agent
- Updated: `2026-11-18 Asia/Shanghai`

## Objective

生成一批从未参与特征、阈值或模型选择的新 seed 波浪组，冻结 T012 的
visual+heave 配置并做一次外部验证，判断融合增益是否可复现。

## Scope

- 新批次：`tpblind_20261118_180000`，20 个 run、20 个独立 seed。
- 海况网格复用已冻结的 Tp/weight/direction 设计，seed 使用 22001–22020。
- 固定：CAMY 7.5 m、PITCH 20°、180 帧、2 Hz、192 px、完整浮标标签。
- Models：visual、heave、visual+heave；ridge λ=30，特征维度固定 310/25。
- 新批次只做 test，不进入训练或超参数选择。

## Constraints

- Workflow mode：`COMPACT`
- Planner required：`no`
- Reviewer required：`yes`；自动链路再次失败则标记未签收。
- 不执行 Git 写操作。
- 生成后先在核心域 `Tp 3–10 s, Hs 0.3–3 m` 审计；只用审计后的组。
- 不允许根据新批次结果修改 λ、ROI、PSD、特征或融合方式。

## Pre-registered success

- 核心域至少 15 个独立组，其中 `Tp>=7.5 s` 至少 6 个。
- Fusion 相对 visual：
  - overall MAE 改善 `>=0.05 s`；
  - `Tp>=7.5 s` MAE 改善 `>=0.10 s`；
  - group bootstrap CI 下界 `>0`；
  - ≤0.5 s 命中率下降不超过 5 个百分点。
- 满足则 `FUSION_EXTERNALLY_SUPPORTED`；否则 `FUSION_NOT_CONFIRMED`。
- 即使成功，也先作为候选，不修改 canonical 训练代码。

## Definition of done

- [x] 20 个 run 完成 build、record、truth、labels、cache。
- [x] 审计核心域组数和长周期覆盖。
- [x] 构建对齐 heave windows，核验行数/group truth。
- [x] 三种模型指标、长周期指标和 group bootstrap 完整。
- [x] 按预注册 verdict 输出并更新项目状态。

## Stop conditions

- 新 batch 与旧 seed/group 重复；
- 核心组或长周期组不足；
- 新批次被纳入训练；
- 任一 label/cache/pose 不完整。

## Review outcome

- 自动 Reviewer 链路连续失效；本轮不新增无效调度。
- 结果记为 `REVIEW_UNVERIFIED`，但预注册外部验证本身通过。
