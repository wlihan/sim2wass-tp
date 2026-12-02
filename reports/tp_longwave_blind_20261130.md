# T025: 固定长波聚合表征独立盲测

日期：2026-11-30

## 结论

- Verdict：`LONGWAVE_BLIND_NOT_SUPPORTED`。
- 核心组：17；长周期组：7。
- visual mean overall/long：`1.0243/1.4092 s`。
- visual+longwave24：`1.0144/1.3701 s`。
- persistence：`1.1002/0.9819 s`。
- overall/long gain：`+0.0099/+0.0392 s`。

## 指标

| method | subset | n | MAE | RMSE | MAPE | R2 | Bias | ≤0.5 s | ≤10% |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| visual | all | 17 | 1.0243 | 1.2380 | 15.3% | 0.361 | -0.4370 | 41.2% | 47.1% |
| visual | tp>=7.5 | 7 | 1.4092 | 1.5577 | 16.8% | -8.793 | -1.4092 | 14.3% | 28.6% |
| longwave24 | all | 17 | 1.5021 | 1.6788 | 22.3% | -0.175 | -0.8420 | 5.9% | 17.6% |
| longwave24 | tp>=7.5 | 7 | 2.1604 | 2.2293 | 25.9% | -19.057 | -2.1604 | 0.0% | 0.0% |
| visual+longwave24 | all | 17 | 1.0144 | 1.2184 | 15.3% | 0.381 | -0.4437 | 29.4% | 41.2% |
| visual+longwave24 | tp>=7.5 | 7 | 1.3701 | 1.5272 | 16.3% | -8.413 | -1.3701 | 14.3% | 28.6% |
| persistence | all | 17 | 1.1002 | 1.5319 | 18.0% | 0.021 | +0.0328 | 23.5% | 47.1% |
| persistence | tp>=7.5 | 7 | 0.9819 | 1.1373 | 11.6% | -4.220 | -0.5267 | 14.3% | 42.9% |

## 检查

- PASS：`enough_core_groups`
- PASS：`enough_long_groups`
- PASS：`fusion_beats_visual_overall`
- PASS：`fusion_beats_visual_long`
- FAIL：`overall_gain_at_least_threshold`
- FAIL：`long_gain_at_least_threshold`
- PASS：`fusion_beats_persistence_overall`
- FAIL：`fusion_beats_persistence_long`
- FAIL：`overall_bootstrap_noninferior`
- FAIL：`long_bootstrap_positive`

## 证据边界

- T024 的 24 维聚合、λ=30 和 30 秒窗口在本批运行前已冻结。
- seed `34001–34018` 未参与 T022–T024 的选择或查看。
- 本报告是一次独立 blind；不根据结果调整模型。
