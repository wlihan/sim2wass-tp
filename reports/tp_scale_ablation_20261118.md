# T002: scale 特征子组消融

日期：2026-11-18

## 数据与口径

- 主 run：150；核心独立组：114。
- 仅使用现有 temporal/scale cache；未重新读取图像或提取特征。
- 四套冻结 split 的历史 holdout 和 selected 组保持不变。
- 每个 variant 独立在训练组内部选择 ridge λ，外部测试组不参与选择。
- full temporal+scale 复现：PASS。

## 四套划分汇总

| variant | 维度 | MAE | MAPE | ≤0.5 s | ≤10% | R2 | Bias |
|---|---:|---:|---:|---:|---:|---:|---:|
| temporal | 273 | 0.648 | 11.2% | 47.8% | 48.9% | 0.595 | -0.011 |
| temporal+scale_radial | 305 | 0.642 | 11.1% | 48.9% | 50.0% | 0.625 | +0.002 |
| temporal+scale_peak | 275 | 0.653 | 11.3% | 45.7% | 48.9% | 0.591 | -0.006 |
| temporal+scale_entropy | 274 | 0.639 | 11.1% | 45.7% | 48.9% | 0.611 | -0.001 |
| temporal+scale_direction | 275 | 0.652 | 11.3% | 47.8% | 48.9% | 0.592 | -0.011 |
| temporal+scale_descriptors | 278 | 0.648 | 11.3% | 44.6% | 47.8% | 0.604 | +0.004 |
| temporal+scale_radial+peak | 307 | 0.633 | 10.9% | 50.0% | 51.1% | 0.630 | -0.000 |
| temporal+scale_no_direction | 308 | 0.631 | 10.9% | 51.1% | 53.3% | 0.632 | +0.004 |
| temporal+scale_full | 310 | 0.639 | 11.1% | 52.2% | 54.3% | 0.630 | +0.009 |

## 长周期唯一组诊断（Tp>=7 s）

| variant | n | MAE | Bias | ≤0.5 s | ≤10% |
|---|---:|---:|---:|---:|---:|
| temporal | 11 | 1.616 | -1.616 | 0.0% | 0.0% |
| temporal+scale_radial | 11 | 1.462 | -1.462 | 0.0% | 0.0% |
| temporal+scale_peak | 11 | 1.618 | -1.618 | 0.0% | 0.0% |
| temporal+scale_entropy | 11 | 1.552 | -1.552 | 0.0% | 0.0% |
| temporal+scale_direction | 11 | 1.621 | -1.621 | 0.0% | 0.0% |
| temporal+scale_descriptors | 11 | 1.558 | -1.558 | 0.0% | 0.0% |
| temporal+scale_radial+peak | 11 | 1.445 | -1.445 | 0.0% | 0.0% |
| temporal+scale_no_direction | 11 | 1.434 | -1.434 | 0.0% | 0.0% |
| temporal+scale_full | 11 | 1.422 | -1.422 | 0.0% | 9.1% |

## 简化配置晋级检查

| variant | 平均 MAE 改善 | 最差 split 退化 | 长周期改善 | 结论 |
|---|---:|---:|---:|---|
| temporal+scale_radial | -0.0026 s | +0.0134 s | -0.0395 s | RETURN |
| temporal+scale_peak | -0.0143 s | +0.0471 s | -0.1958 s | RETURN |
| temporal+scale_entropy | -0.0000 s | +0.0313 s | -0.1296 s | RETURN |
| temporal+scale_direction | -0.0126 s | +0.0492 s | -0.1986 s | RETURN |
| temporal+scale_descriptors | -0.0090 s | +0.0362 s | -0.1359 s | RETURN |
| temporal+scale_radial+peak | +0.0063 s | +0.0034 s | -0.0222 s | RETURN |
| temporal+scale_no_direction | +0.0083 s | +0.0080 s | -0.0118 s | RETURN |

## 判断

- temporal MAE：`0.648 s`；full scale MAE：`0.639 s`。
- 当前四套平均 MAE 最低的配置：`temporal+scale_no_direction`。
- 只有当简化配置在 MAE 和长周期误差上同时不退化时，才把它作为后续候选；单一划分的小幅变化不构成晋级证据。

没有简化子组同时满足“平均 MAE 不差于 full、最差 split 退化不超过 `0.02 s`、长周期 MAE 不退化”。因此不晋级新的 scale 子集；下一步应把资源放在长波可观测性或多帧空间孔径，而不是继续在当前单帧 scale 特征内做特征选择。

## 证据

- `reports/tp_scale_ablation_20261118.csv`
- `reports/tp_scale_ablation_20261118_predictions.csv`
