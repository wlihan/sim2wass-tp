# T006: 独立波浪组验证

日期：2026-11-18

## 数据

- Development：114 个已有核心组。
- Validation：18 个全新波浪组、18 个 run。
- Validation 的真实 Tp 范围为 4.32–9.95 s，其中 Tp>=7.5 s 有 9 组。
- 模型与超参数只使用 development 组选择；validation 标签只计算最终指标。

## 选定配置

- ridge: `{"lambda": 30.0}`，development group-CV MAE `0.714 s`。
- kernel_rbf: `{"alpha": 0.03, "gamma": 0.000967741935483871}`，development group-CV MAE `0.629 s`。

## Overall

| model | n | MAE | RMSE | MAPE | R2 | Bias | <=0.5 s | <=10% |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| ridge | 18 | 1.335 | 1.533 | 17.9% | 0.307 | -0.592 | 11.1% | 16.7% |
| kernel_rbf | 18 | 1.159 | 1.328 | 15.6% | 0.481 | -0.479 | 22.2% | 27.8% |
| persistence | 18 | 1.300 | 1.841 | 20.3% | 0.002 | +0.199 | 33.3% | 50.0% |

## Tp>=7.5 s

| model | n | MAE | RMSE | MAPE | R2 | Bias | <=0.5 s | <=10% |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| ridge | 9 | 1.927 | 2.018 | 21.7% | -6.726 | -1.927 | 0.0% | 0.0% |
| kernel_rbf | 9 | 1.624 | 1.709 | 18.3% | -4.542 | -1.624 | 11.1% | 11.1% |
| persistence | 9 | 1.173 | 1.555 | 13.0% | -3.588 | -0.558 | 33.3% | 55.6% |

## Kernel RBF vs ridge

- 配对组 bootstrap：ridge MAE − kernel MAE = `+0.176 s`，95% CI `[+0.056, +0.304]`。
- Kernel 在 12 / 18 个独立组上误差更低。

## 判断

Kernel RBF 相对 ridge 的独立验证改善成立，配对 bootstrap 区间不跨零。
但 Kernel RBF 的绝对 MAE/MAPE/R2 仍未达到项目验收目标。
Kernel RBF 的长周期或总体表现没有同时超过 persistence。
最终判定：Kernel RBF 不能替换 canonical ridge；只能保留为“相对 ridge 有改善但绝对性能不足”的研究结论。

## 特征域检查

- `|SMD|>0.5` 的特征比例：`7.1%`；`|SMD|>1`：`0.0%`。
- 特征 SMD 的 95 分位：`0.53`。
- Development 最近邻距离中位数：`7.78`；Validation 到 Development 的最近邻中位数：`12.33`；比值 `1.58`。
- 波浪参数分布：Tp 的标准化均值差为 `+0.90`，Hs 为 `-0.38`，因此原始特征 SMD 同时包含物理条件分布差异。
- 把最近邻候选限制在 `|dTp|<= 0.50 s`、`|dHs|<= 0.50 m` 后，18 / 18 个验证组有匹配候选；条件最近邻距离比值为 `1.72`。
- 因此，原始 `1.58x` 距离部分受验证集偏长的 Tp 分布混杂，但物理条件匹配后残余特征差异仍然存在。现有证据仍不能把误差直接归因于仿真版本；要分离版本与波浪种子效应，需要复用开发集参数在当前构建上重录。


证据：

- `reports/tp_external_validation_tpval20_20261118_predictions.csv`
- `reports/tp_external_validation_tpval20_20261118.csv`
- `reports/tp_external_feature_shift_tpval20_20261118.csv`
