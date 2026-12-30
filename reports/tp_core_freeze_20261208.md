# Tp 核心模型冻结（Gate 3 起点）

日期：2026-12-08

## 冻结内容

- 模型：`tp_core_visual_imu_20261208`。
- 特征：90 s 视觉 raw+att（546 维）+ 90 s IMU heave PSD（34 维）+ 加速度等效 PSD（34 维），共 614 维。
- Ridge：固定 λ=30；在全部 114 个开发组上重训一个部署模型。
- 域：Tp 3–10 s；核心长周期 8–10 s。
- 模型工件 SHA256：`ec17e5384979e1dcd47fc1f08c9f7c541d67272d8ee5d040c081e15d3d95d246`。
- 代码提交：`2539277f807cbdb9f6336d71193d62d4d9043035`。

## 外部指标（tp_cmd）

| stage | 核心 3–10 | 核心 8–10 | overall | 扩展 >10 | R² 核心 |
|---|---:|---:|---:|---:|---:|
| native_blind | 0.816 | 1.055 | 0.816 | nan | 0.747 |
| tpval20 | 0.820 | 0.740 | 1.181 | 1.851 | 0.833 |

## Gate 2 核对

- native_blind 核心域 Gate 2：`PASS`。
- tpval20 核心域 Gate 2：`PASS`。

## 冻结规则

- 不再修改特征、λ、窗口、IMU 链或阈值；所有 Gate 3 数据只做测试。
- 新 seed 数据必须来自干净仿真构建；当前 `sim/` 工作树的他项目改动不得进入 Gate 3。
- 真实数据迁移先走格式/标定/对齐审计，不直接重训。

## 证据

- `models/tp_core_visual_imu_20261208.npz`
- `reports/tp_core_freeze_20261208.json`
- `reports/tp_core_freeze_20261208_metrics.csv`
- `reports/tp_core_freeze_20261208_predictions.csv`