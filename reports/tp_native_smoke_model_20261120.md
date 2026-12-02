# T018: Hybrid 全新 seed 盲测

日期：2026-11-18

## 结论

- Verdict：`HYBRID_BLIND_NOT_SUPPORTED`。
- 核心组：1；长周期组：0。

## tpblind2

| method | subset | n | MAE | RMSE | MAPE | R2 | Bias | ≤0.5 s | ≤10% |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| visual | all | 1 | 0.8922 | 0.8922 | 14.9% | nan | -0.892 | 0.0% | 0.0% |
| visual | tp>=7.5 | 0 | nan | nan | nan% | nan | +nan | nan% | nan% |
| true_fusion | all | 1 | 0.4058 | 0.4058 | 6.8% | nan | +0.406 | 100.0% | 100.0% |
| true_fusion | tp>=7.5 | 0 | nan | nan | nan% | nan | +nan | nan% | nan% |
| integrated | all | 1 | 0.1080 | 0.1080 | 1.8% | nan | +0.108 | 100.0% | 100.0% |
| integrated | tp>=7.5 | 0 | nan | nan | nan% | nan | +nan | nan% | nan% |
| acc | all | 1 | 0.1305 | 0.1305 | 2.2% | nan | +0.130 | 100.0% | 100.0% |
| acc | tp>=7.5 | 0 | nan | nan | nan% | nan | +nan | nan% | nan% |
| combined | all | 1 | 0.2504 | 0.2504 | 4.2% | nan | +0.250 | 100.0% | 100.0% |
| combined | tp>=7.5 | 0 | nan | nan | nan% | nan | +nan | nan% | nan% |
| persistence | all | 1 | 2.9641 | 2.9641 | 49.4% | nan | +2.964 | 0.0% | 0.0% |
| persistence | tp>=7.5 | 0 | nan | nan | nan% | nan | +nan | nan% | nan% |

## 预注册检查

- PASS：combined overall 优于 visual。
- FAIL：combined long 优于 visual。
- PASS：combined overall 优于 persistence。
- FAIL：combined long 优于 persistence。
- PASS：相对 true-heave 上界 overall 退化≤0.10 s。
- FAIL：相对 true-heave 上界 long 退化≤0.20 s。

## 限制

- 完整 IMU 仍由仿真 pose 生成，不等同于硬件输出。
- 未使用磁力计；yaw 对垂直比力投影不敏感。
- 新批未参与任何训练或参数选择。
