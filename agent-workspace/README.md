# Research workflow

本目录服务于 sim2wass 主线：单目视觉为主估计固有谱峰周期 `Tp`，IMU/heave
作为辅助输入。

## 当前工作流

- 单一主代理负责规划、实现、实验、测试、报告和 Git 操作。
- 不再启动 Planner 或 Reviewer 叶子代理。
- 不再维护基于等待、心跳、重试和 verdict 的自动接力。
- `task.md`、`plan.md`、`handoff.md` 和 `state.md` 仅作为可审计实验记录。
- 大范围、不可快速重跑或高风险变量仍按业务需要单独与用户确认。

自动 Reviewer 在 T006–T017 期间连续出现空返回、角色混淆、自等待和无交付，
已证明会降低研究质量与效率。历史 `REVIEW_UNVERIFIED` 记录保留，但不再构成
后续任务必须重复调度的条件。

## 研究范围

- 视觉输入是主方法，不能移除。
- IMU/heave 是辅助模态，用于长波可观测性、运动补偿和频率估计。
- 视觉-only、true-heave fusion 和 complete-IMU fusion 都要保留为对照。
- 最终仍只输出固有 `Tp`，不把遭遇周期当作标签。

## 单一生产协议

每个研究任务必须：

1. 在 `plan.md` 中预注册问题、固定输入、成功门槛和停止条件；
2. 只改变一个主要变量；
3. 使用完整波浪组划分，禁止跨 run/window 随机切分；
4. 保存可复现命令、原始 CSV/JSON、Markdown 报告和测试；
5. 同时报告 MAE、RMSE、MAPE、R2、Bias、≤0.5 s、≤10%；
6. 对强基线 visual/persistence 使用同一测试组；
7. 运行针对性测试和完整测试；
8. 更新 `state.md`、`handoff.md` 和 `PROJECT_STATE.md`。

## 证据规则

- 原始预测、标签、数据清单和可复现脚本优先于 Markdown 汇总。
- 已查看过的测试集只能继续作为诊断集。
- 模型或最终候选晋级必须使用未参与选择的新 seed 批。
- 任何新结果都要写明训练组、测试组、是否 blind、是否使用 IMU。
- 不确定或部分通过时写真实 verdict，不伪造独立签收。

## 数据与 Git

- 数据集、缓存、图像、日志不进入 Git。
- 不使用 `git add .`、`git reset --hard`、`git clean` 或跨分支全量 checkout。
- 大历史问题通过轻量源码快照分支发布，不直接推送数 GiB 历史对象。
- 每个里程碑提交一次，避免长期积累未提交实验代码。

## 关键约束

- 主实验固定 `CAMY=7.5 m`、`PITCH=20°`、30 秒、60 帧、2 Hz、192 px。
- 标签来自完整浮标阵列谱估计。
- 当前验收目标：MAE≤0.5 s、MAPE≤10%、R2≥0.80，并优于 persistence。
- 已否定路线见 `reports/negative_results.md`。
