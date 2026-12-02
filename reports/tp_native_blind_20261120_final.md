# T020: Native IMU 独立盲测

日期：2026-11-20

## 结论

- Verdict：`NATIVE_BLIND_PARTIAL`。
- 核心组：16；长周期组：6；全新 seed：18。
- combined 同时优于 visual 和 persistence 的 overall，也优于 visual long；但 long 比 persistence 差 `+0.1401 s`。
- combined overall/long 均落在一对一 true-heave 上界容差内，说明native IMU 数据链可用；当前阻塞是长周期相对 persistence 的稳健性。

## 数据与 IMU

- 18/18 run usable；16/16 核心组通过 native IMU 审计。
- 采样率中位 `50.00 Hz`；重力模长 `9.782–9.882 m/s²`。
- gyro-vs-pose 角度误差中位 `1.135°`；p95 最大 `1.167°`。
- native heave 波形相关中位 `0.863`；幅度比中位 `0.899`。

## 冻结模型

| method | subset | n | MAE | RMSE | MAPE | R2 | Bias | ≤0.5 s | ≤10% |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| visual | all | 16 | 1.1747 | 1.4662 | 16.9% | 0.408 | -0.4219 | 25.0% | 31.2% |
| visual | tp>=7.5 | 6 | 1.9529 | 2.1017 | 21.3% | -10.104 | -1.9529 | 0.0% | 0.0% |
| true_fusion | all | 16 | 0.9515 | 1.1568 | 13.5% | 0.631 | -0.2647 | 31.2% | 37.5% |
| true_fusion | tp>=7.5 | 6 | 1.5060 | 1.6585 | 16.3% | -5.914 | -1.5060 | 16.7% | 16.7% |
| integrated | all | 16 | 0.9856 | 1.2244 | 13.8% | 0.587 | -0.3546 | 31.2% | 31.2% |
| integrated | tp>=7.5 | 6 | 1.6365 | 1.7762 | 17.8% | -6.930 | -1.6365 | 16.7% | 16.7% |
| acc | all | 16 | 0.9869 | 1.2252 | 13.8% | 0.586 | -0.3623 | 31.2% | 31.2% |
| acc | tp>=7.5 | 6 | 1.6347 | 1.7716 | 17.8% | -6.890 | -1.6347 | 16.7% | 16.7% |
| combined | all | 16 | 0.9824 | 1.2220 | 13.7% | 0.589 | -0.3700 | 31.2% | 31.2% |
| combined | tp>=7.5 | 6 | 1.6295 | 1.7769 | 17.7% | -6.937 | -1.6295 | 16.7% | 16.7% |
| persistence | all | 16 | 1.5294 | 1.9631 | 24.6% | -0.062 | +0.0562 | 18.8% | 25.0% |
| persistence | tp>=7.5 | 6 | 1.4894 | 1.9265 | 16.6% | -8.329 | -0.9434 | 33.3% | 50.0% |

- combined 逐组优于 visual：8/16。
- combined 逐组优于 persistence：12/16。

## 长周期逐组

| Tp truth | Hs | dir | visual pred | true pred | combined pred | combined err | persistence pred | persistence err |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 8.953 | 1.158 | 0 | 6.555 | 7.071 | 7.047 | -1.906 | 5.880 | -3.073 |
| 9.293 | 1.430 | 0 | 6.944 | 7.474 | 7.487 | -1.806 | 8.953 | -0.340 |
| 9.702 | 1.424 | -60 | 7.534 | 7.507 | 7.326 | -2.376 | 6.595 | -3.108 |
| 9.626 | 1.392 | 0 | 6.648 | 7.625 | 7.361 | -2.265 | 9.702 | +0.076 |
| 8.266 | 1.354 | 0 | 7.326 | 7.996 | 7.914 | -0.352 | 7.488 | -0.778 |
| 8.064 | 0.785 | -60 | 7.180 | 7.196 | 6.993 | -1.071 | 9.626 | +1.562 |

## 预注册检查

- PASS：`enough_core_groups`
- PASS：`enough_long_groups`
- PASS：`all_native_imu_audits_pass`
- PASS：`combined_beats_visual_overall`
- PASS：`combined_beats_visual_long`
- PASS：`combined_beats_persistence_overall`
- FAIL：`combined_beats_persistence_long`
- PASS：`within_true_upper_overall`
- PASS：`within_true_upper_long`

## 证据边界

- seed 33001–33018 在生成前未出现在历史结果中；模型、λ、窗口、频带、姿态滤波和降采样协议均冻结。
- 模型只做冻结预测；未根据本批结果修改任何参数。
- 四组长周期补充数据只依据标签覆盖不足补采（其中三组最终达到 `Tp>=7.5 s`），发生在模型运行之前。
- native IMU 来自 Unity 物理步，不是硬件实测。

## 下一步

停止模型调参，先对已保存的逐组原始预测做 `Tp×Hs×方向` 误差解剖，重点解释长周期为何仍逊于 persistence；在新的机制假设和预注册完成前不启动下一次盲测。
