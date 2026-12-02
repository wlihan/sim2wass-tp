# T011: 长周期低频 oracle 信号

日期：2026-11-18

## 结论

- Verdict：`PLATFORM_SIGNAL_ONLY`。
- Image true-frequency percentile 中位数：`0.400`，CI `[0.300, 0.500]`；local contrast 中位数：`-0.068`。
- Heave percentile 中位数：`0.950`，CI `[0.900, 0.950]`；local contrast 中位数：`+0.785`。
- Image rule：`False`；Heave rule：`True`。

## 口径

- 固定底部 3×3 ROI；每帧与训练相同的 192×192 center crop。
- 频带 `0.08–0.40 Hz`，真实频率只用于评价。
- Welch：Hann、nperseg=min(128,n)、50% overlap、线性去趋势。
- 组内对 ROI/run 取中位数；CI 为组级 bootstrap。

## 逐组结果

| source | group | Tp | image pct | image contrast | heave pct | heave contrast |
|---|---|---:|---:|---:|---:|---:|
| development | tp_balance_20261111_102005_longmore02 | 8.120 | 0.250 | -0.068 | 0.950 | +0.602 |
| development | tp_balance_20261111_102005_longmore04 | 9.060 | 0.400 | -0.311 | 0.900 | +1.628 |
| development | tp_balance_20261111_102005_longmore05 | 9.621 | 0.450 | +0.590 | 0.950 | +1.319 |
| development | tp_balance_20261111_102005_mode02 | 7.771 | 0.575 | -0.885 | 0.775 | -0.549 |
| external_tpval20 | tpval20_20261118_130000_ctrl07a | 8.285 | 0.350 | +0.878 | 0.700 | +1.862 |
| external_tpval20 | tpval20_20261118_130000_long09b | 9.374 | 0.500 | -0.359 | 0.500 | -0.845 |
| external_tpval20 | tpval20_20261118_130000_long10a | 9.259 | 0.200 | -0.459 | 0.300 | -2.220 |
| external_tpval20 | tpval20_20261118_130000_long10c | 7.570 | 0.150 | -0.647 | 0.950 | +0.503 |
| external_tpval20 | tpval20_20261118_130000_long11b | 9.948 | 0.300 | -1.429 | 1.000 | +0.899 |
| external_tpval20 | tpval20_20261118_130000_long11d | 8.021 | 0.350 | -0.529 | 1.000 | +0.818 |
| external_tpval20 | tpval20_20261118_130000_long11e | 9.498 | 0.450 | +1.433 | 0.900 | +0.907 |
| external_tpval20 | tpval20_20261118_130000_long11f | 8.873 | 0.350 | -0.206 | 0.650 | -2.069 |
| external_tpval20 | tpval20_20261118_130000_long11g | 8.658 | 0.500 | +0.775 | 0.950 | +0.155 |
| development | wave_0b8088ec2501 | 8.560 | 0.250 | -0.171 | 0.950 | +0.334 |
| development | wave_1f7dd3c48ca4 | 7.939 | 0.750 | +0.173 | 1.000 | +1.543 |
| development | wave_47fbbf226572 | 8.300 | 0.800 | +0.401 | 1.000 | +0.785 |
| development | wave_541e6696d002 | 7.864 | 0.250 | +0.380 | 1.000 | +1.485 |
| development | wave_91d0138cab3b | 8.964 | 0.900 | +0.353 | 0.950 | +0.904 |
| development | wave_a97bc8af059b | 8.570 | 0.750 | +0.474 | 0.950 | +0.366 |

## 判定

- Image 信号成立：percentile median `>=0.75`，contrast median `>0`，percentile CI lower `>0.50`。
- Heave 使用相同规则。
- 若 image 不成立而 heave 成立，优先考虑平台运动辅助或视觉-惯导融合；若两者均不成立，当前局部成像缺少稳定长周期信号。

## 限制

- 这是 oracle 诊断，不生成可部署 Tp 标签。
- 固定 ROI 的亮度时序可能受纹理平移、曝光和相机姿态影响。
- 只有 19 个长周期组，CI 仍较宽。
