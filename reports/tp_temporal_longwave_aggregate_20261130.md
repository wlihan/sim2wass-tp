# T024: 固定聚合 temporal 长波表征

日期：2026-11-30

## 结论

- Verdict：`LONGWAVE_DEV_SUPPORTED`。
- 固定 24 维长波特征；每套 split 使用相同物理聚合，不做标签驱动筛选。
- ridge λ 固定为 30；未读取 blind。
- visual+longwave24 平均 overall 改善：`+0.0251 s`；long 改善：`+0.0631 s`。

## 四套开发划分

| method | subset | mean MAE | mean Bias |
|---|---|---:|---:|
| visual | all | 0.6392 | +0.0092 |
| visual | long | 1.4544 | -1.4544 |
| longwave24 | all | 0.9125 | +0.0066 |
| longwave24 | long | 2.2685 | -2.2685 |
| visual+longwave24 | all | 0.6141 | +0.0062 |
| visual+longwave24 | long | 1.3913 | -1.3913 |
| persistence | all | 0.8161 | +0.0404 |
| persistence | long | 1.0096 | -0.9044 |

- visual+longwave24 最差 split 退化：`-0.0099 s`。

## 特征

24 维由 3x3 ROI 的 `6–9 s`/`>=9 s` 长波占比 logit、全局长波占比，以及 temporal 峰周期和质心周期的均值/标准差组成。

## 证据边界

- 四套划分共享部分波浪组，只用于开发稳健性判断。
- 没有根据 holdout 选择特征或超参数。
- 未启动 blind；开发门槛通过后才进入独立 native 验证。
