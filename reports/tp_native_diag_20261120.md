# T019: Native IMU 与视觉主融合链诊断

日期：2026-11-20

## 结论

- Verdict：`NATIVE_DIAG_PARTIAL`。
- 核心诊断组：4；长周期组：2。
- 四组均通过高频 IMU 工程审计；combined 同时优于 visual 和 persistence 的 overall/long。
- combined 相对 true-heave 上界的 overall 退化满足门槛，但 long 超出门槛 `+0.2638 s`。
- 因此原生 IMU 已可接入，但尚不能替代/超过 true-heave 链路。

## Native IMU 审计

| run | verdict | rate | acc norm median | orientation median |
|---|---|---:|---:|---:|
| tpnative_diag_ctrl04a_tp4_w1.6_d0_s32013_u0p5 | NATIVE_IMU_PASS | 50.00 Hz | 9.812 | 1.138° |
| tpnative_diag_ctrl06a_tp6_w1.6_d60_s32017_u0p5 | NATIVE_IMU_PASS | 50.00 Hz | 9.810 | 1.134° |
| tpnative_diag_long09b_tp9_w2.8_d0_s32012_u0p5 | NATIVE_IMU_PASS | 50.00 Hz | 9.821 | 1.136° |
| tpnative_diag_long10a_tp10_w1.6_d0_s32001_u0p5 | NATIVE_IMU_PASS | 50.00 Hz | 9.808 | 1.133° |

## Heave 重建

| Tp label | true peak Tp | native corr | ratio | native peak Tp | legacy corr | legacy peak Tp | roll RMSE | pitch RMSE |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3.91 | 4.75 | 0.795 | 0.868 | 4.75 | 0.904 | 5.37 | 0.0176 | 0.0069 |
| 4.60 | 6.46 | 0.867 | 0.900 | 6.46 | 0.940 | 6.46 | 0.0082 | 0.0071 |
| 8.13 | 7.56 | 0.889 | 0.829 | 7.56 | 0.960 | 7.56 | 0.0182 | 0.0075 |
| 9.05 | 7.48 | 0.864 | 0.924 | 7.48 | 0.948 | 9.90 | 0.0075 | 0.0032 |

Native heave 的峰值周期与真实船体 heave 的分窗中位数一致；长周期误差主要继承自冻结模型和训练/标签域，而不是高频数据解析失败。

## 冻结模型诊断

| method | subset | n | MAE | Bias | ≤0.5 s | ≤10% |
|---|---|---:|---:|---:|---:|---:|
| visual | all | 4 | 1.8065 | -0.1779 | 0.0% | 0.0% |
| visual | tp>=7.5 | 2 | 1.9844 | -1.9844 | 0.0% | 0.0% |
| true_fusion | all | 4 | 1.2004 | +0.0394 | 0.0% | 25.0% |
| true_fusion | tp>=7.5 | 2 | 1.1609 | -1.1609 | 0.0% | 50.0% |
| integrated | all | 4 | 1.2969 | -0.1609 | 0.0% | 25.0% |
| integrated | tp>=7.5 | 2 | 1.4578 | -1.4578 | 0.0% | 50.0% |
| acc | all | 4 | 1.2842 | -0.1721 | 0.0% | 25.0% |
| acc | tp>=7.5 | 2 | 1.4563 | -1.4563 | 0.0% | 50.0% |
| combined | all | 4 | 1.2366 | -0.1882 | 25.0% | 25.0% |
| combined | tp>=7.5 | 2 | 1.4247 | -1.4247 | 0.0% | 50.0% |
| persistence | all | 4 | 2.5472 | -0.0220 | 0.0% | 0.0% |
| persistence | tp>=7.5 | 2 | 2.2281 | -2.2281 | 0.0% | 0.0% |

## 检查

- `enough_core_groups`：PASS
- `enough_long_groups`：PASS
- `all_native_imu_audits_pass`：PASS
- `combined_beats_visual_overall`：PASS
- `combined_beats_visual_long`：PASS
- `combined_beats_persistence_overall`：PASS
- `combined_beats_persistence_long`：PASS
- `within_true_upper_overall`：PASS
- `within_true_upper_long`：FAIL

## 证据边界

- 四个 seed/海况复用已查看的 tpblind2 代表组，只用于链路诊断，不是新的未见组盲测。
- 未根据本批结果调整 λ、窗口、频带、滤波 α、特征或标签。
- 原生 IMU 是 Unity Rigidbody 物理步输出，不是硬件实测；下一步仍需独立 native 批次和实机标定。

## 下一步

生成至少 12 个未参与选择和查看的独立 native 波浪组，保持当前冻结配置，先验证长周期；在此之前不再改模型结构。
