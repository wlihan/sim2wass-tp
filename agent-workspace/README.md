# Agent workspace

这个目录服务于 sim2wass 的主线任务：从仿真单目视频稳定估计固有谱峰周期
`Tp`。流程优化只保留能提高研究正确性或迭代效率的环节。

## 默认结构

| 角色 | Agent | 职责 | 写入 |
|---|---|---|---|
| Orchestrator + Producer | 主代理 `/root` | 计划校验、代码、实验、测试、报告、用户沟通 | `task.md`、`state.md`、`plan.md`（COMPACT）、`handoff.md` |
| Planner | 按需叶子代理 | 研究路线、实验矩阵、停止条件 | `plan.md`（STRICT） |
| Reviewer | 独立叶子代理 | 原始证据审计和最终 verdict | `review.md` |

默认只有一个代码写入者：主代理。Planner 不是每个任务必需，Reviewer 在任务会改变
研究结论、模型基线或项目状态时启用。

## 三种模式

| 模式 | Planner | Producer | Reviewer | 使用场景 |
|---|---|---|---|---|
| `DIRECT` | 无 | 主代理 | 可选 | 文档、格式、小修复、只读检查 |
| `COMPACT` | 主代理写简版计划 | 主代理 | 独立 Reviewer | 默认实验、代码修改、分档分析 |
| `STRICT` | 独立 Planner | 主代理 | 独立 Reviewer | 标签、划分、指标、模型晋级、最终盲测 |

下一阶段的 scale 特征消融默认使用 `COMPACT`。

## 模型与思考强度

质量优先默认值：

| 角色 | 模型 | 强度 |
|---|---|---|
| 主代理 | 当前窗口模型 | `high`；复杂任务可用 `max` |
| Planner | `deepseek-v4-pro` | `max` |
| Reviewer | `deepseek-v4-pro` | `max` |

窗口级选择会覆盖 [config.toml](/home/lyh/.codex/config.toml) 中的默认值。实际模型
和强度必须写入 `state.md`。当前主窗口实际为 `deepseek-flash/max`，配置默认值为
`deepseek-flash/high`。

## 文件

| 文件 | 写入者 | 用途 |
|---|---|---|
| `task.md` | 主代理 | 任务目标、mode、范围和停止条件 |
| `state.md` | 主代理 | 阶段、实际模型、心跳和重试 |
| `plan.md` | Planner 或 COMPACT 主代理 | 可验收计划和成功门槛 |
| `handoff.md` | 主代理 | 改动、命令、测试、指标和限制 |
| `review.md` | Reviewer | Claim/evidence matrix 和 verdict |

## Planner 何时启用

只在以下情况使用独立 Planner：

- 两条以上路线难以选择；
- 现有证据无法区分失败原因；
- 需要重新设计实验矩阵；
- 计划消耗大量训练或数据生成时间。

普通报告、单特征修改、已知分析流程复跑不单独启动 Planner。

## Reviewer 何时启用

必须启用：

- 改变数据划分、标签、指标或模型；
- 结果将更新 `PROJECT_STATE.md`；
- 模型晋级、拒绝或基线冻结；
- 最终盲测和论文级结论。

可以跳过：

- 拼写和格式；
- 不影响结论的小修复；
- 已定义命令的简单复跑。

## 执行流程

COMPACT 默认流程：

1. 主代理创建 `task.md` 和 `state.md`；
2. 主代理写一页 `plan.md`；
3. 主代理直接生产并更新 `handoff.md`；
4. 新鲜上下文启动叶子 Reviewer；
5. Reviewer 只写 `review.md`；
6. 主代理按 verdict 修复或完成。

STRICT 只把第 2 步换成独立叶子 Planner。

## 叶子代理硬约束

Planner 和 Reviewer 禁止调用：

- `spawn_agent`
- `followup_task`
- `send_message`
- `wait_agent`
- `list_agents`
- `interrupt_agent`

禁止完整父会话历史 fork，禁止嵌套代理，完成自己的文件后立即返回。出现违规时，
主代理中断该叶子代理并拒绝其结论。

## 等待策略

- `wait_agent` 的 120 秒超时只是检查点，不是失败。
- `running` 且最近 180 秒有日志事件：继续等待。
- `running` 但连续 180 秒无事件：再观察 60 秒，然后中断并标记 `*_STALLED`。
- 默认硬上限：Planner 10 分钟、Reviewer 15 分钟；主代理生产时间按任务设定。
- Reviewer 因完成消息丢失或空闲无文件最多重启一次。
- 两次仍无有效 `review.md` 时标记 `REVIEW_UNVERIFIED`，不能 `PASS`。

可使用：

```bash
python agent-workspace/check_agent_liveness.py \
  --agent-path /root/<agent-name> \
  --stale-seconds 180
```

## 项目级研究约束

- 只估计固有谱峰周期 `Tp`，不把遭遇周期当成标签。
- 标签来自完整浮标记录，不直接使用短窗 Welch 峰值。
- 实验按完整波浪组划分，不按 run 或窗口划分。
- 主实验固定 `CAMY=7.5 m`，3/5/15 m 只作诊断。
- 主窗口目前为 30 秒、60 帧、2 Hz。
- 原始 `1920x1080` 像素坐标只用于地面几何；`warpPerspective` 使用缩放图坐标。
- 当前最佳为 temporal+scale，四划分平均 MAE `0.639 s`、R2 `0.630`。
- 验收目标为 MAE `<=0.5 s`、MAPE `<=10%`、R2 `>=0.80`。
- 已否定路线见 `reports/negative_results.md`，没有新证据不得重复。
- 禁止 `git add .`、`git reset --hard`、`git clean` 和跨分支全量 checkout。

## 用户指令

默认只发送：

```text
自动执行 T002：完成 scale 特征子组消融。
```

主代理自动选择 COMPACT 或 STRICT。只有 Git 写操作、外部权限、大规模数据生成、
连续调度失败或研究范围变化时才暂停询问用户。
