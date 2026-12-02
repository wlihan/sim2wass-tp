# sim2wass 数据审计

生成时间：2026-11-20T09:10:59+08:00

## 摘要

- 登记/发现 run：1
- 当前文件可访问：1
- 可解析独立波浪组：1
- 核心域候选组（3–10 s，排除 smoke/calib）：0
- 文件验证可用组：1
- 状态：{'usable': 1}
- 平台模式：{'moving': 1}
- 多 run 波浪组：0
- 组内相机配置冲突：0

## 海况覆盖

- 候选 Tp 分组：{}
- 候选 Hs 分组：{}
- 候选浪向：{}

## 独立波浪组

| group | candidate | runs | usable | Tp | Hs | dirs | speeds | modes |
|---|---|---:|---:|---:|---:|---|---|---|
| imu_native_hr_smoke_v2 | False | 1 | 1 | 6.00 | 1.77 | 0 | 0.5 | moving |

## 阻塞项与下一步

- 核心域候选组只有 0，低于开发目标 1。
- 没有零速/固定平台组，无法分离平动、姿态和波浪可观测性。
- 没有实测 Hs >= 2 m 的独立组，目标 Hs 上界覆盖不足。
- 没有实测 Hs < 0.5 m 的独立组，目标 Hs 下界覆盖不足。

## 文件

- 完整审计：`reports/imu_native_hr_dataset_audit_20261120.json`
- run 清单：`reports/imu_native_hr_dataset_audit_20261120_runs.csv`
- 波浪组清单：`reports/imu_native_hr_dataset_audit_20261120_groups.csv`
