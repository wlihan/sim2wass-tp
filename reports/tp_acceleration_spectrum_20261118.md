# T017: 加速度谱与积分 heave 对比

日期：2026-11-18

## 结论

- Verdict：`ACCEL_PLUS_INTEGRATION_SUPPORTED`。
- tpblind overall MAE：integrated `0.8438`，acc `0.8271`，combined `0.8117 s`。
- tpblind long MAE：integrated `1.2280`，acc `1.2285`，combined `1.1902 s`。

## tpblind

| method | subset | n | MAE | RMSE | MAPE | R2 | Bias | ≤0.5 s | ≤10% |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| visual | all | 19 | 0.9926 | 1.3583 | 13.5% | 0.367 | -0.611 | 42.1% | 47.4% |
| visual | tp>=7.5 | 9 | 1.5280 | 1.8419 | 17.0% | -4.487 | -1.528 | 11.1% | 22.2% |
| integrated | all | 19 | 0.8438 | 1.0996 | 11.5% | 0.585 | -0.417 | 47.4% | 52.6% |
| integrated | tp>=7.5 | 9 | 1.2280 | 1.4643 | 13.6% | -2.468 | -1.119 | 33.3% | 33.3% |
| acc | all | 19 | 0.8271 | 1.0958 | 11.2% | 0.588 | -0.401 | 42.1% | 52.6% |
| acc | tp>=7.5 | 9 | 1.2285 | 1.4681 | 13.6% | -2.486 | -1.131 | 33.3% | 33.3% |
| combined | all | 19 | 0.8117 | 1.0741 | 11.0% | 0.604 | -0.383 | 36.8% | 57.9% |
| combined | tp>=7.5 | 9 | 1.1902 | 1.4325 | 13.2% | -2.319 | -1.079 | 22.2% | 33.3% |
| persistence | all | 19 | 1.3958 | 2.0940 | 22.6% | -0.504 | +0.070 | 31.6% | 47.4% |
| persistence | tp>=7.5 | 9 | 1.2120 | 1.9977 | 13.3% | -5.455 | -1.031 | 44.4% | 55.6% |

## 判定

- Acc-spectrum 必须相对 integrated：overall 退化≤0.02 s、long 改善≥0.03 s。
- 候选还必须优于 visual，且 long 优于 persistence。
- 若 acc 单支失败而 combined 通过，则采用联合候选。

## 限制

- Acceleration-equivalent PSD 不包含时域相位，适合当前 PSD ridge。
- 未搜索频率变换指数、cutoff 或特征维度。
- tpblind 已查看，本报告只作开发诊断。
