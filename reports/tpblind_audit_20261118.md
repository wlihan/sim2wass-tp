# sim2wass 数据审计

生成时间：2026-11-18T15:03:18+08:00

## 摘要

- 登记/发现 run：20
- 当前文件可访问：20
- 可解析独立波浪组：20
- 核心域候选组（3–10 s，排除 smoke/calib）：19
- 文件验证可用组：20
- 状态：{'usable': 20}
- 平台模式：{'moving': 20}
- 多 run 波浪组：0
- 组内相机配置冲突：0

## 海况覆盖

- 候选 Tp 分组：{'[0,4)': 1, '[4,6)': 5, '[6,8)': 7, '[8,10)': 6}
- 候选 Hs 分组：{'[1.5,2)': 5, '[0.5,1)': 8, '[1,1.5)': 6}
- 候选浪向：{'60': 6, '0': 8, '-60': 5}

## 独立波浪组

| group | candidate | runs | usable | Tp | Hs | dirs | speeds | modes |
|---|---|---:|---:|---:|---:|---|---|---|
| tpblind_20261118_180000_ctrl04b | True | 1 | 1 | 3.98 | 1.52 | 60 | 0.5 | moving |
| tpblind_20261118_180000_ctrl04a | True | 1 | 1 | 4.35 | 0.98 | 0 | 0.5 | moving |
| tpblind_20261118_180000_ctrl05a | True | 1 | 1 | 4.71 | 0.84 | -60 | 0.5 | moving |
| tpblind_20261118_180000_ctrl05b | True | 1 | 1 | 5.33 | 1.60 | 0 | 0.5 | moving |
| tpblind_20261118_180000_ctrl06a | True | 1 | 1 | 5.84 | 0.87 | 60 | 0.5 | moving |
| tpblind_20261118_180000_ctrl06b | True | 1 | 1 | 5.95 | 1.32 | -60 | 0.5 | moving |
| tpblind_20261118_180000_ctrl07a | True | 1 | 1 | 6.48 | 0.70 | 0 | 0.5 | moving |
| tpblind_20261118_180000_long10b | True | 1 | 1 | 7.01 | 0.93 | -60 | 0.5 | moving |
| tpblind_20261118_180000_long09b | True | 1 | 1 | 7.36 | 1.51 | 0 | 0.5 | moving |
| tpblind_20261118_180000_long11e | True | 1 | 1 | 7.42 | 0.94 | -60 | 0.5 | moving |
| tpblind_20261118_180000_long11f | True | 1 | 1 | 7.60 | 1.10 | 60 | 0.5 | moving |
| tpblind_20261118_180000_ctrl07b | True | 1 | 1 | 7.64 | 1.43 | 60 | 0.5 | moving |
| tpblind_20261118_180000_long11g | True | 1 | 1 | 7.76 | 1.69 | 0 | 0.5 | moving |
| tpblind_20261118_180000_long10c | True | 1 | 1 | 8.30 | 1.45 | 60 | 0.5 | moving |
| tpblind_20261118_180000_long11c | True | 1 | 1 | 8.59 | 1.31 | -60 | 0.5 | moving |
| tpblind_20261118_180000_long11d | True | 1 | 1 | 9.02 | 1.85 | 0 | 0.5 | moving |
| tpblind_20261118_180000_long11a | True | 1 | 1 | 9.19 | 0.74 | 0 | 0.5 | moving |
| tpblind_20261118_180000_long11b | True | 1 | 1 | 9.40 | 1.30 | 60 | 0.5 | moving |
| tpblind_20261118_180000_long10a | True | 1 | 1 | 9.89 | 0.63 | 0 | 0.5 | moving |
| tpblind_20261118_180000_long10d | False | 1 | 1 | 11.94 | 1.91 | 0 | 0.5 | moving |

## 阻塞项与下一步

- 核心域候选组只有 19，低于开发目标 30。
- 没有零速/固定平台组，无法分离平动、姿态和波浪可观测性。
- 没有实测 Hs >= 2 m 的独立组，目标 Hs 上界覆盖不足。
- 没有实测 Hs < 0.5 m 的独立组，目标 Hs 下界覆盖不足。

## 文件

- 完整审计：`reports/tpblind_audit_20261118.json`
- run 清单：`reports/tpblind_audit_20261118_runs.csv`
- 波浪组清单：`reports/tpblind_audit_20261118_groups.csv`
