# T005: 非线性模型比较

日期：2026-11-18

## 口径

- 主 run：150；核心组：114。
- 输入固定为 310 维 temporal+scale cache。
- 四套冻结 split 不变；所有超参数在训练组内部 5 折选择。
- ridge baseline 必须逐组复现历史 temporal+scale 预测。

## 模型汇总

| model | MAE | MAPE | ≤0.5 s | ≤10% | R2 | Bias | long MAE |
|---|---:|---:|---:|---:|---:|---:|---:|
| ridge | 0.639 | 11.1% | 52.2% | 54.3% | 0.630 | +0.009 | 1.422 |
| kernel_rbf | 0.597 | 10.2% | 48.9% | 53.3% | 0.653 | -0.035 | 1.389 |
| hist_gradient_boosting | 0.630 | 10.6% | 53.3% | 53.3% | 0.596 | -0.009 | 1.591 |
| extra_trees | 0.651 | 11.4% | 46.7% | 48.9% | 0.582 | +0.006 | 1.604 |

## 相对 ridge 的晋级检查

| model | 平均改善 | 长周期改善 | 最差 split 退化 | 全组 Δ 的 95% CI | 结论 |
|---|---:|---:|---:|---:|---|
| kernel_rbf | +0.0425 s | +0.0334 s | -0.0035 s | [-0.011, +0.086] | PASS |
| hist_gradient_boosting | +0.0095 s | -0.1682 s | +0.0284 s | [-0.069, +0.064] | RETURN |
| extra_trees | -0.0117 s | -0.1818 s | +0.0474 s | [-0.083, +0.030] | RETURN |

## 判断

通过晋级门槛的非线性模型：`kernel_rbf`。候选仍需独立盲测确认，不能直接替换 canonical ridge。
kernel RBF 的配对差异 CI 分别为：全组 `[-0.011, +0.086]`，长周期 `[-0.063, +0.142]`。区间仍跨零，且 0.5 s 命中率下降，因此结论只能定义为“独立验证候选”，不能根据当前开发集继续调参。

证据：

- `reports/tp_nonlinear_comparison_20261118.csv`
- `reports/tp_nonlinear_comparison_20261118_predictions.csv`
