# V2b 冻结：Gate 4 候选

- 视觉 546 维 + IMU 68 维；两个独立 ridge，λ=30。
- 融合：0.5 × 视觉 + 0.5 × IMU。
- 训练：114 开发组 + 12 个 Tp=10/11 定向组（seed 38001–38012）。
- 工件：`/home/lyh/sim2wass/models/tp_v2b_visual_imu_20261212.npz`
- SHA256：`6e54efb3d5e958abc1b4ac7d2859bf954ae27c20ca5b6ec5a3a0e14eabf570eb`
- Gate 3 只做诊断，未参与融合权重选择。

## 外部指标

| 外部批 | 子集 | MAE | Bias | R² |
|---|---|---:|---:|---:|
| tpval20 | all | 1.040 | -0.365 | 0.775 |
| tpval20 | core | 0.750 | +0.248 | 0.853 |
| tpval20 | core_long | 0.683 | -0.515 | -2.658 |
| native_blind | all | 0.695 | -0.032 | 0.820 |
| native_blind | core | 0.695 | -0.032 | 0.820 |
| native_blind | core_long | 0.867 | -0.188 | -1.951 |

## Gate 3 诊断

- all: MAE 0.774, Bias -0.375, R² 0.829
- core: MAE 0.733, Bias -0.300, R² 0.809
- core_long: MAE 0.952, Bias -0.571, R² -1.139

## 规则

- Gate 4 只加载该工件评估，不再调权重、λ 或特征。