# sim2wass 数据审计

生成时间：2026-11-30T15:52:56+08:00

## 摘要

- 登记/发现 run：18
- 当前文件可访问：18
- 可解析独立波浪组：18
- 核心域候选组（3–10 s，排除 smoke/calib）：17
- 文件验证可用组：18
- 状态：{'usable': 18}
- 平台模式：{'moving': 18}
- 多 run 波浪组：0
- 组内相机配置冲突：0

## 海况覆盖

- 候选 Tp 分组：{'[4,6)': 4, '[6,8)': 9, '[8,10)': 4}
- 候选 Hs 分组：{'[0.5,1)': 5, '[1.5,2)': 1, '[1,1.5)': 11}
- 候选浪向：{'-60': 6, '0': 7, '60': 4}

## 独立波浪组

| group | candidate | runs | usable | Tp | Hs | dirs | speeds | modes |
|---|---|---:|---:|---:|---:|---|---|---|
| tplongwave_blind_20261130_160000_ctrl05a | True | 1 | 1 | 4.10 | 0.88 | -60 | 0.5 | moving |
| tplongwave_blind_20261130_160000_ctrl04a | True | 1 | 1 | 4.21 | 0.85 | 0 | 0.5 | moving |
| tplongwave_blind_20261130_160000_ctrl04b | True | 1 | 1 | 4.40 | 1.53 | 60 | 0.5 | moving |
| tplongwave_blind_20261130_160000_ctrl05b | True | 1 | 1 | 4.82 | 1.31 | 0 | 0.5 | moving |
| tplongwave_blind_20261130_160000_long08a | True | 1 | 1 | 6.33 | 1.44 | 60 | 0.5 | moving |
| tplongwave_blind_20261130_160000_ctrl06a | True | 1 | 1 | 6.81 | 1.09 | 60 | 0.5 | moving |
| tplongwave_blind_20261130_160000_long09a | True | 1 | 1 | 6.87 | 1.15 | 0 | 0.5 | moving |
| tplongwave_blind_20261130_160000_long09f | True | 1 | 1 | 7.11 | 1.30 | 0 | 0.5 | moving |
| tplongwave_blind_20261130_160000_ctrl06b | True | 1 | 1 | 7.16 | 1.41 | -60 | 0.5 | moving |
| tplongwave_blind_20261130_160000_long10b | True | 1 | 1 | 7.44 | 1.02 | -60 | 0.5 | moving |
| tplongwave_blind_20261130_160000_long10c | True | 1 | 1 | 7.66 | 1.21 | 0 | 0.5 | moving |
| tplongwave_blind_20261130_160000_ctrl07a | True | 1 | 1 | 7.67 | 0.73 | 0 | 0.5 | moving |
| tplongwave_blind_20261130_160000_long09e | True | 1 | 1 | 7.81 | 1.37 | -60 | 0.5 | moving |
| tplongwave_blind_20261130_160000_long09c | True | 1 | 1 | 8.37 | 1.36 | 0 | 0.5 | moving |
| tplongwave_blind_20261130_160000_long10d | True | 1 | 1 | 8.41 | 0.84 | -60 | 0.5 | moving |
| tplongwave_blind_20261130_160000_long09d | True | 1 | 1 | 8.83 | 0.87 | 60 | 0.5 | moving |
| tplongwave_blind_20261130_160000_long09b | True | 1 | 1 | 8.95 | 1.25 | -60 | 0.5 | moving |
| tplongwave_blind_20261130_160000_long10a | False | 1 | 1 | 12.83 | 0.72 | 60 | 0.5 | moving |

## 阻塞项与下一步

- 没有零速/固定平台组，无法分离平动、姿态和波浪可观测性。
- 没有实测 Hs >= 2 m 的独立组，目标 Hs 上界覆盖不足。
- 没有实测 Hs < 0.5 m 的独立组，目标 Hs 下界覆盖不足。

## 文件

- 完整审计：`reports/tplongwave_blind_audit_20261130.json`
- run 清单：`reports/tplongwave_blind_audit_20261130_runs.csv`
- 波浪组清单：`reports/tplongwave_blind_audit_20261130_groups.csv`
