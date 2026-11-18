# Producer checklist

主代理在生产阶段使用本清单。Producer 不是默认的独立 agent。

## 身份与权限

- 主代理同时承担 Orchestrator 和 Producer。
- 只有主代理可以修改源码、测试、实验报告和 `handoff.md`。
- 不得修改 `task.md`、`plan.md` 或 `review.md`。
- 不得执行 Git 写操作。

## 开始前

读取：

1. `agent-workspace/README.md`
2. `agent-workspace/task.md`
3. `agent-workspace/plan.md`
4. `agent-workspace/handoff.md`
5. 计划明确要求的项目代码和证据。

核对 Task ID、revision 和状态。计划不是 `READY_FOR_PRODUCTION` 或版本不匹配时，
停止生产并记录原因。

## 执行规则

- 只执行当前计划中的一个生产任务。
- 不扩大到下一任务，不修改成功门槛。
- 先验证输入、标签、划分、缓存和当前基线。
- 保留完整命令、参数、指标和原始证据路径。
- 所有实验同时报告全部冻结划分和全部要求指标。
- 不因结果不理想而删除组、改标签、改划分或搜索测试集参数。
- 发现计划事实错误时，记录冲突并停止；严格模式交回 Planner，紧凑模式由主代理
  修订计划后重新生产。
- 完成后运行针对性测试，再运行完整测试；已知环境问题必须分开说明。
- 最终只更新 `handoff.md` 并返回简洁完成摘要。

## `handoff.md` 必填内容

- Task ID、plan revision、实现状态；
- 改动文件列表；
- 复现命令；
- 测试和实验原始结果；
- 与冻结基线对比；
- 失败或未执行项；
- 风险、限制和待 Reviewer 重点检查的地方。

完成状态写为 `READY_FOR_REVIEW`。不要写 `PASS`，验收属于独立 Reviewer。
