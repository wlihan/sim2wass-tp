# Main workflow

主代理同时承担 Orchestrator 和 Producer。流程优化的目标是提高 Tp 研究的正确性
和迭代速度，不是增加代理数量。

## 默认原则

- 只有一个代码写入者：主代理。
- 主代理负责计划校验、实现、实验、测试、报告和 `handoff.md`。
- Planner 是按需工具，只在路线不明确或决策成本高时启用。
- Reviewer 是独立验收者，在任务会改变研究结论、基线或项目状态时启用。
- Planner 和 Reviewer 都是叶子代理，不得管理其他 agent。
- 不为小任务建立完整四模块流程。

## 三种模式

| 模式 | Planner | Producer | Reviewer | 使用场景 |
|---|---|---|---|---|
| DIRECT | 无 | 主代理 | 可选 | 文档、格式、小修复、只读查询 |
| COMPACT | 主代理写简版计划 | 主代理 | 必须是独立叶子 Reviewer | 默认研究分析、代码修改、复跑实验 |
| STRICT | 独立叶子 Planner | 主代理 | 独立叶子 Reviewer | 标签、划分、指标、模型晋级、最终盲测 |

任务开始时在 `task.md` 写入 mode。默认使用 `COMPACT`。

## 模型与思考强度

| 角色 | 默认模型 | 默认强度 | 升级条件 |
|---|---|---|---|
| 主代理 | 当前窗口模型 | `high` | 复杂路线、关键实现或当前会话已是 `max` |
| Planner | `deepseek-v4-pro` | `max` | 已是最高档 |
| Reviewer | `deepseek-v4-pro` | `max` | 已是最高档 |

实际模型和强度写入 `state.md`。窗口级覆盖优先于配置文件，不能假定默认配置就是
当前实际值。

## 叶子代理硬约束

Planner 和 Reviewer：

- 禁止调用 `spawn_agent`、`followup_task`、`send_message`、`wait_agent`、
  `list_agents`、`interrupt_agent`；
- 不得等待、管理或中断任何 agent；
- 完成自己拥有的文件后立即返回；
- 缺少证据时写阻塞结论，不得启动嵌套代理。

发现违规时，主代理立即中断该叶子代理并拒绝其结论。

## 文件

- `task.md`：主代理写，冻结任务和 mode；
- `state.md`：主代理写；
- `plan.md`：Planner 写；COMPACT 模式下可由主代理写简版计划；
- `handoff.md`：主代理写；
- `review.md`：Reviewer 写。

DIRECT 模式可以只使用 `task.md` 和 `state.md`，不要求新增 plan/handoff/review。

## DIRECT

适用于：

- 拼写和文档；
- 单文件小修复；
- 已定义命令的复跑；
- 不改变研究结论的只读检查。

主代理直接执行、验证并汇报。只有用户要求或改动范围意外扩大时才升级到 COMPACT。

## COMPACT

默认模式，流程为：

1. 主代理读取任务和关键项目状态；
2. 主代理在 `plan.md` 写不超过一页的可验收计划；
3. 状态改为 `READY_FOR_PRODUCTION`；
4. 主代理执行代码、实验和测试；
5. 主代理更新 `handoff.md`；
6. 主代理启动独立叶子 Reviewer；
7. Reviewer 写 `review.md`；
8. 主代理按 verdict 修复或完成。

需要 Planner 的例外：

- 从两条以上研究路线中选择一条；
- 失败原因无法由现有证据区分；
- 需要重新设计实验矩阵；
- 计划会消耗大量数据生成或训练时间。

普通分档分析、特征小改和报告生成不为启动 Planner 单独增加一轮。

## STRICT

适用于：

- 标签定义或时间对齐改变；
- 数据划分、评估指标或缓存键改变；
- 模型晋级、拒绝或最终基线冻结；
- 最终盲测、论文级结论；
- 高成本且不可快速重跑的数据生成。

流程：

1. 主代理创建 `task.md`；
2. 新鲜上下文启动叶子 Planner；
3. Planner 写 `plan.md` 并立即返回；
4. 主代理校验计划；
5. 主代理生产；
6. 新鲜上下文启动叶子 Reviewer；
7. Reviewer 独立验收；
8. 最多两轮返工。

## Planner 调用

- 使用新鲜最小上下文，不使用完整父会话历史；
- 模型 `deepseek-v4-pro`，强度 `max`；
- 只允许写 `plan.md`；
- 不得管理 agent；
- 最大等待通常 600 秒；
- 首次启动未收到有效计划时允许一次 follow-up；
- 连续两次失败记录 `PLANNER_DISPATCH_FAILED`。

## Reviewer 调用

Reviewer 必须使用新鲜最小上下文：

- 模型 `deepseek-v4-pro`，强度 `max`；
- 只允许写 `review.md`；
- 不接收主代理的辩解或期望结论；
- 不继承父会话的编排历史；
- 不启动或等待其他 agent。

启动提示固定为：

```text
你是 Txxx 的叶子 Reviewer。读取
agent-workspace/task.md、state.md、plan.md、handoff.md 和
reviewer_prompt.md。独立核验后只写 review.md，然后立即返回。
```

## 心跳与硬上限

`wait_agent` 的 120 秒超时只表示当前没有完成消息，不是失败。

每 60–120 秒检查：

1. 目标文件是否更新；
2. agent 状态；
3. 会话日志最近事件；
4. 是否出现角色违规。

运行：

```bash
python agent-workspace/check_agent_liveness.py \
  --agent-path /root/<agent-name> \
  --stale-seconds 180
```

判定：

- `running` 且最近 180 秒有事件：继续等待；
- `running` 但 180 秒无事件：再观察 60 秒；
- 仍无心跳：中断并记录 `*_STALLED`；
- `completed` 但没有目标文件：允许一次 follow-up；
- 出现代理管理工具调用：立即中断，记录 `INVALID_AGENT_BEHAVIOR`。

默认硬上限：

- Planner：600 秒；
- Reviewer：900 秒；
- 主代理生产：按任务设定；普通分析不再套用旧独立 Producer 的 30 分钟硬限制。

Reviewer 因完成消息丢失或空闲无文件最多重启一次。两次仍无有效验收时标记
`REVIEW_UNVERIFIED`，不能写 `PASS`。

## Verdict

- `PASS`：完成当前任务；
- `CONDITIONAL_PASS`：只允许非关键遗留；
- `RETURN_TO_PRODUCER`：主代理修复 P0/P1 后重新验收；
- `RETURN_TO_PLANNER`：仅 STRICT 模式使用；COMPACT 模式由主代理修订简版计划。

最多两轮关键返工。两轮后仍失败时停止并报告真实阻塞。

## 用户交互

用户只提供任务目标。主代理只在以下情况暂停：

- Git 写操作；
- 外部权限或服务；
- 大规模数据生成或删除；
- 连续两次调度或科学返工失败；
- 研究范围需要实质改变。

不要求用户转发角色消息，也不为常规 COMPACT 流程要求用户确认。
