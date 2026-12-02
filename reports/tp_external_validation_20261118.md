# T006: 独立波浪组验证

日期：2026-11-18

## 数据

- Development：114 个已有核心组。
- Validation：19 个全新波浪组、19 个 run。
- Validation 的真实 Tp 范围为 4.32–9.95 s，其中 Tp>=7.5 s 有 9 组。
- 模型与超参数只使用 development 组选择；validation 标签只计算最终指标。

## 选定配置

- ridge: `{"lambda": 30.0}`，development group-CV MAE `0.714 s`。
- kernel_rbf: `{"alpha": 0.03, "gamma": 0.000967741935483871}`，development group-CV MAE `0.629 s`。

## Overall

| model | n | MAE | RMSE | MAPE | R2 | Bias | <=0.5 s | <=10% |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| ridge | 19 | 1.742 | 2.082 | 24.3% | -0.226 | -1.546 | 15.8% | 21.1% |
| kernel_rbf | 19 | 1.657 | 1.984 | 21.9% | -0.113 | -1.539 | 15.8% | 15.8% |
| persistence | 19 | 1.651 | 2.258 | 25.9% | -0.443 | +0.189 | 31.6% | 42.1% |

## Tp>=7.5 s

| model | n | MAE | RMSE | MAPE | R2 | Bias | <=0.5 s | <=10% |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| ridge | 9 | 2.477 | 2.690 | 27.4% | -12.724 | -2.477 | 0.0% | 11.1% |
| kernel_rbf | 9 | 2.579 | 2.713 | 28.7% | -12.956 | -2.579 | 0.0% | 0.0% |
| persistence | 9 | 1.615 | 2.169 | 17.8% | -7.923 | -1.001 | 33.3% | 44.4% |

## Kernel RBF vs ridge

- 配对组 bootstrap：ridge MAE − kernel MAE = `+0.085 s`，95% CI `[-0.118, +0.302]`。
- Kernel 在 12 / 19 个独立组上误差更低。

## 判断

Kernel RBF 没有在独立组上通过全部预注册门槛，不能替换 canonical ridge。

证据：

- `reports/tp_external_validation_20261118_predictions.csv`
- `reports/tp_external_validation_20261118.csv`
