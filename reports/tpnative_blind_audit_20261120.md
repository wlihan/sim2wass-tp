# sim2wass 数据审计

生成时间：2026-11-20T09:39:21+08:00

## 摘要

- 登记/发现 run：18
- 当前文件可访问：18
- 可解析独立波浪组：18
- 核心域候选组（3–10 s，排除 smoke/calib）：16
- 文件验证可用组：18
- 状态：{'usable': 18}
- 平台模式：{'moving': 18}
- 多 run 波浪组：0
- 组内相机配置冲突：0

## 海况覆盖

- 候选 Tp 分组：{'[4,6)': 6, '[6,8)': 4, '[8,10)': 6}
- 候选 Hs 分组：{'[0.5,1)': 6, '[1,1.5)': 10}
- 候选浪向：{'0': 7, '60': 4, '-60': 5}

## 独立波浪组

| group | candidate | runs | usable | Tp | Hs | dirs | speeds | modes |
|---|---|---:|---:|---:|---:|---|---|---|
| tpnative_blind_20261120_100000_ctrl04a | True | 1 | 1 | 4.12 | 0.90 | 0 | 0.5 | moving |
| tpnative_blind_20261120_100000_ctrl04b | True | 1 | 1 | 4.27 | 1.45 | 60 | 0.5 | moving |
| tpnative_blind_20261120_100000_ctrl05b | True | 1 | 1 | 4.51 | 1.41 | 0 | 0.5 | moving |
| tpnative_blind_20261120_100000_ctrl06b | True | 1 | 1 | 4.90 | 1.40 | -60 | 0.5 | moving |
| tpnative_blind_20261120_100000_ctrl05a | True | 1 | 1 | 5.04 | 0.87 | -60 | 0.5 | moving |
| tpnative_blind_20261120_100000_long08a | True | 1 | 1 | 5.88 | 1.18 | 60 | 0.5 | moving |
| tpnative_blind_20261120_100000_ctrl06a | True | 1 | 1 | 6.32 | 0.99 | 60 | 0.5 | moving |
| tpnative_blind_20261120_100000_long09d | True | 1 | 1 | 6.59 | 0.83 | 60 | 0.5 | moving |
| tpnative_blind_20261120_100000_ctrl07a | True | 1 | 1 | 6.66 | 0.79 | 0 | 0.5 | moving |
| tpnative_blind_20261120_100000_long10b | True | 1 | 1 | 7.49 | 1.05 | -60 | 0.5 | moving |
| tpnative_blind_20261120_100000_long10d | True | 1 | 1 | 8.06 | 0.78 | -60 | 0.5 | moving |
| tpnative_blind_20261120_100000_long10c | True | 1 | 1 | 8.27 | 1.35 | 0 | 0.5 | moving |
| tpnative_blind_20261120_100000_long09a | True | 1 | 1 | 8.95 | 1.16 | 0 | 0.5 | moving |
| tpnative_blind_20261120_100000_long09c | True | 1 | 1 | 9.29 | 1.43 | 0 | 0.5 | moving |
| tpnative_blind_20261120_100000_long09f | True | 1 | 1 | 9.63 | 1.39 | 0 | 0.5 | moving |
| tpnative_blind_20261120_100000_long09e | True | 1 | 1 | 9.70 | 1.42 | -60 | 0.5 | moving |
| tpnative_blind_20261120_100000_long10a | False | 1 | 1 | 10.48 | 0.83 | 60 | 0.5 | moving |
| tpnative_blind_20261120_100000_long09b | False | 1 | 1 | 10.69 | 1.35 | -60 | 0.5 | moving |

## 阻塞项与下一步

- 没有零速/固定平台组，无法分离平动、姿态和波浪可观测性。
- 没有实测 Hs >= 2 m 的独立组，目标 Hs 上界覆盖不足。
- 没有实测 Hs < 0.5 m 的独立组，目标 Hs 下界覆盖不足。

## 文件

- 完整审计：`reports/tpnative_blind_audit_20261120.json`
- run 清单：`reports/tpnative_blind_audit_20261120_runs.csv`
- 波浪组清单：`reports/tpnative_blind_audit_20261120_groups.csv`
