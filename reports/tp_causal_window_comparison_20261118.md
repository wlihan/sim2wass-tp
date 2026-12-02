# T014: 25 秒因果窗对比 30 秒上界

日期：2026-11-18

## 结论

- Verdict：`CAUSAL_25S_NOT_SUPPORTED`。
- Fusion overall MAE：30 s `0.7587`，25 s `0.8162 s`；退化 `+0.0575 s`。
- Fusion 长周期 MAE：30 s `1.1195`，25 s `1.3702 s`；退化 `+0.2507 s`。

## 25 秒对照

| method | overall MAE | long MAE |
|---|---:|---:|
| visual25 | 1.1194 | 1.7507 |
| fusion25 | 0.8162 | 1.3702 |
| persistence | 1.3958 | 1.2120 |

## 预注册检查

- PASS：fusion25 overall 改善 ≥0.05 s。
- PASS：fusion25 长周期改善 ≥0.10 s。
- PASS：fusion25 相对 visual25 CI low>0。
- PASS：25→30 s overall 退化 ≤0.08 s。
- FAIL：25→30 s 长周期退化 ≤0.15 s。
- PASS：fusion25 overall 优于 persistence。
- FAIL：fusion25 长周期优于 persistence。

## 判断

- 25 秒总体精度可接受，但长周期损失过大。
- 在长周期，25 秒融合甚至不如 persistence。
- 因此保留 30 秒 fusion 作为精度上界；若部署必须 25 秒，需要重新研究长波时间表征或放宽长周期误差目标，不能直接采用当前 25 秒方案。

## 证据

- `reports/tp_blind_fusion_20261118.json`（30 s）
- `reports/tp_causal_window_25s_20261118.json`（25 s）
