# T023: 低维 temporal 长波表征开发集验证

日期：2026-11-30

## 结论

- Verdict：`LONGWAVE_DEV_NOT_SUPPORTED`。
- 每个 split 只使用训练组，从 T022 的 156 个候选中选出 8 个去冗余特征。
- ridge λ 固定为 30；未读取 blind。
- visual+lowwave 平均 overall 改善：`-0.0006 s`；long 改善：`-0.0041 s`。

## 四套开发划分

| method | subset | mean MAE | mean Bias |
|---|---|---:|---:|
| visual | all | 0.6392 | +0.0092 |
| visual | long | 1.4544 | -1.4544 |
| lowwave | all | 0.9220 | +0.0318 |
| lowwave | long | 2.3135 | -2.3135 |
| visual+lowwave | all | 0.6398 | +0.0083 |
| visual+lowwave | long | 1.4585 | -1.4585 |
| persistence | all | 0.8161 | +0.0404 |
| persistence | long | 1.0096 | -0.9044 |

- visual+lowwave 最差 split 退化：`+0.0022 s`。

## 各 split 选择的 8 个特征

| split | rank | index | name | training |r| |
|---|---:|---:|---|---:|
| 20261111 | 1 | 75 | temporal_centroid_ch36 | 0.5500 |
| 20261111 | 2 | 41 | temporal_centroid_ch2 | 0.5297 |
| 20261111 | 3 | 74 | temporal_centroid_ch35 | 0.5225 |
| 20261111 | 4 | 128 | temporal_band_>=9s_ch2 | 0.5022 |
| 20261111 | 5 | 76 | temporal_centroid_ch37 | 0.4844 |
| 20261111 | 6 | 40 | temporal_centroid_ch1 | 0.4828 |
| 20261111 | 7 | 264 | temporal_band_>=9s_ch36 | 0.4740 |
| 20261111 | 8 | 124 | temporal_band_>=9s_ch1 | 0.4640 |
| 20261112 | 1 | 75 | temporal_centroid_ch36 | 0.5356 |
| 20261112 | 2 | 40 | temporal_centroid_ch1 | 0.4889 |
| 20261112 | 3 | 74 | temporal_centroid_ch35 | 0.4864 |
| 20261112 | 4 | 124 | temporal_band_>=9s_ch1 | 0.4685 |
| 20261112 | 5 | 41 | temporal_centroid_ch2 | 0.4500 |
| 20261112 | 6 | 119 | temporal_band_6-9s_ch0 | 0.4382 |
| 20261112 | 7 | 76 | temporal_centroid_ch37 | 0.4367 |
| 20261112 | 8 | 264 | temporal_band_>=9s_ch36 | 0.4345 |
| 20261113 | 1 | 75 | temporal_centroid_ch36 | 0.5228 |
| 20261113 | 2 | 74 | temporal_centroid_ch35 | 0.5147 |
| 20261113 | 3 | 40 | temporal_centroid_ch1 | 0.4986 |
| 20261113 | 4 | 123 | temporal_band_6-9s_ch1 | 0.4801 |
| 20261113 | 5 | 76 | temporal_centroid_ch37 | 0.4744 |
| 20261113 | 6 | 119 | temporal_band_6-9s_ch0 | 0.4646 |
| 20261113 | 7 | 124 | temporal_band_>=9s_ch1 | 0.4601 |
| 20261113 | 8 | 77 | temporal_centroid_ch38 | 0.4308 |
| 20261114 | 1 | 74 | temporal_centroid_ch35 | 0.5268 |
| 20261114 | 2 | 75 | temporal_centroid_ch36 | 0.5242 |
| 20261114 | 3 | 40 | temporal_centroid_ch1 | 0.4941 |
| 20261114 | 4 | 76 | temporal_centroid_ch37 | 0.4785 |
| 20261114 | 5 | 119 | temporal_band_6-9s_ch0 | 0.4677 |
| 20261114 | 6 | 41 | temporal_centroid_ch2 | 0.4527 |
| 20261114 | 7 | 77 | temporal_centroid_ch38 | 0.4370 |
| 20261114 | 8 | 123 | temporal_band_6-9s_ch1 | 0.4322 |

## 证据边界

- 特征筛选只使用每个 split 的训练组，不接触 holdout。
- 四套划分使用的波浪组有重叠，只用于开发稳健性判断，不能当作独立验收。
- 本轮不启动 blind；只有开发门槛通过后再进入独立 native 验证。
