# sim2wass 数据审计

生成时间：2026-11-18T16:31:27+08:00

## 摘要

- 登记/发现 run：20
- 当前文件可访问：20
- 可解析独立波浪组：20
- 核心域候选组（3–10 s，排除 smoke/calib）：16
- 文件验证可用组：20
- 状态：{'usable': 20}
- 平台模式：{'moving': 20}
- 多 run 波浪组：0
- 组内相机配置冲突：0

## 海况覆盖

- 候选 Tp 分组：{'[0,4)': 2, '[4,6)': 4, '[6,8)': 5, '[8,10)': 5}
- 候选 Hs 分组：{'[1,1.5)': 7, '[0.5,1)': 7, '[1.5,2)': 1, '[2,2.5)': 1}
- 候选浪向：{'60': 4, '0': 7, '-60': 5}

## 独立波浪组

| group | candidate | runs | usable | Tp | Hs | dirs | speeds | modes |
|---|---|---:|---:|---:|---:|---|---|---|
| tpblind2_20261118_200000_ctrl04b | True | 1 | 1 | 3.35 | 1.48 | 60 | 0.5 | moving |
| tpblind2_20261118_200000_ctrl04a | True | 1 | 1 | 3.91 | 0.88 | 0 | 0.5 | moving |
| tpblind2_20261118_200000_ctrl05a | True | 1 | 1 | 4.37 | 0.79 | -60 | 0.5 | moving |
| tpblind2_20261118_200000_ctrl06a | True | 1 | 1 | 4.60 | 0.82 | 60 | 0.5 | moving |
| tpblind2_20261118_200000_ctrl05b | True | 1 | 1 | 4.78 | 1.51 | 0 | 0.5 | moving |
| tpblind2_20261118_200000_ctrl06b | True | 1 | 1 | 5.60 | 1.40 | -60 | 0.5 | moving |
| tpblind2_20261118_200000_ctrl07b | True | 1 | 1 | 6.05 | 1.42 | 60 | 0.5 | moving |
| tpblind2_20261118_200000_ctrl07a | True | 1 | 1 | 6.81 | 0.86 | 0 | 0.5 | moving |
| tpblind2_20261118_200000_long10c | True | 1 | 1 | 7.21 | 1.05 | 60 | 0.5 | moving |
| tpblind2_20261118_200000_long10b | True | 1 | 1 | 7.62 | 0.83 | -60 | 0.5 | moving |
| tpblind2_20261118_200000_long11c | True | 1 | 1 | 7.68 | 1.36 | -60 | 0.5 | moving |
| tpblind2_20261118_200000_long11e | True | 1 | 1 | 8.07 | 0.74 | -60 | 0.5 | moving |
| tpblind2_20261118_200000_long09b | True | 1 | 1 | 8.13 | 1.30 | 0 | 0.5 | moving |
| tpblind2_20261118_200000_long10d | True | 1 | 1 | 8.40 | 2.09 | 0 | 0.5 | moving |
| tpblind2_20261118_200000_long11g | True | 1 | 1 | 8.78 | 1.40 | 0 | 0.5 | moving |
| tpblind2_20261118_200000_long10a | True | 1 | 1 | 9.05 | 0.73 | 0 | 0.5 | moving |
| tpblind2_20261118_200000_long11d | False | 1 | 1 | 11.85 | 1.98 | 0 | 0.5 | moving |
| tpblind2_20261118_200000_long11b | False | 1 | 1 | 12.34 | 1.19 | 60 | 0.5 | moving |
| tpblind2_20261118_200000_long11a | False | 1 | 1 | 13.24 | 0.83 | 0 | 0.5 | moving |
| tpblind2_20261118_200000_long11f | False | 1 | 1 | 15.12 | 1.51 | 60 | 0.5 | moving |

## 阻塞项与下一步

- 核心域候选组只有 16，低于开发目标 30。
- 没有零速/固定平台组，无法分离平动、姿态和波浪可观测性。
- 没有实测 Hs < 0.5 m 的独立组，目标 Hs 下界覆盖不足。

## 文件

- 完整审计：`reports/tpblind2_audit_20261118.json`
- run 清单：`reports/tpblind2_audit_20261118_runs.csv`
- 波浪组清单：`reports/tpblind2_audit_20261118_groups.csv`
