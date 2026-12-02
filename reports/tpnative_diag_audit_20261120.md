# sim2wass 数据审计

生成时间：2026-11-20T09:15:20+08:00

## 摘要

- 登记/发现 run：4
- 当前文件可访问：4
- 可解析独立波浪组：4
- 核心域候选组（3–10 s，排除 smoke/calib）：4
- 文件验证可用组：4
- 状态：{'usable': 4}
- 平台模式：{'moving': 4}
- 多 run 波浪组：0
- 组内相机配置冲突：0

## 海况覆盖

- 候选 Tp 分组：{'[0,4)': 1, '[4,6)': 1, '[8,10)': 2}
- 候选 Hs 分组：{'[0.5,1)': 3, '[1,1.5)': 1}
- 候选浪向：{'0': 3, '60': 1}

## 独立波浪组

| group | candidate | runs | usable | Tp | Hs | dirs | speeds | modes |
|---|---|---:|---:|---:|---:|---|---|---|
| tpnative_diag_20261120_092000_ctrl04a | True | 1 | 1 | 3.91 | 0.88 | 0 | 0.5 | moving |
| tpnative_diag_20261120_092000_ctrl06a | True | 1 | 1 | 4.60 | 0.82 | 60 | 0.5 | moving |
| tpnative_diag_20261120_092000_long09b | True | 1 | 1 | 8.13 | 1.30 | 0 | 0.5 | moving |
| tpnative_diag_20261120_092000_long10a | True | 1 | 1 | 9.05 | 0.73 | 0 | 0.5 | moving |

## 阻塞项与下一步

- 没有零速/固定平台组，无法分离平动、姿态和波浪可观测性。
- 没有实测 Hs >= 2 m 的独立组，目标 Hs 上界覆盖不足。
- 没有实测 Hs < 0.5 m 的独立组，目标 Hs 下界覆盖不足。

## 文件

- 完整审计：`reports/tpnative_diag_audit_20261120.json`
- run 清单：`reports/tpnative_diag_audit_20261120_runs.csv`
- 波浪组清单：`reports/tpnative_diag_audit_20261120_groups.csv`
