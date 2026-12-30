# T030：Tp 标签真值审计

日期：2026-12-02

## 结论

- Verdict：`LABEL_FLOOR_BLOCKS_0p5S`。
- 对当前 90 s 浮标 Welch-argmax 标签，0.5 s 总体验收在组级就不可达：
  即使模型精确输出命令 Tp，`|tp_cmd - tp_buoy|` 的组级 MAE 仍在
  `0.96–1.21 s`（长周期 `1.32–1.63 s`）。
- 现有模型对这套标签的误差（native blind 最好 `0.951 s`）已经贴着
  标签地板（`0.957 s`）。继续在该标签上训练不会降低这个数字。
- 换估计器不能解决：90 s 单段、单浮标中位数、局部二次拟合的组级地板
  仍在 `0.76–1.81 s`；一次简单的已知谱形模板拟合也没有复现
  “组内 SD < 0.4 s”。
- 主因是有限记录本身：64 s 段在 Tp=10 s 只有 `6.4` 个周期；90 s 记录
  下不同随机种子的实现谱峰仍相差约 `1.0–1.6 s`。空间平均不是主因，
  单浮标中位数与 49 点平均结果几乎一致。
- 决策：仿真评测主真值改为 `tp_cmd`（命令谱峰），`tp_buoy` 保留为
  “现实噪声观测”参照；历史预测全部按 `tp_cmd` 重算。

## 真值定义核验

`BuildPaperBScene.ConfigureSpectrum` 把基础谱的整体八度平移到
`lambda_p = g Tp^2 / (2*pi)`。Crest 的
`OceanWaveSpectrum.GetAmplitude` 使用

```text
power = 10 ^ powerLog
a^2   = 2 * power * domega
```

因此 `10^_powerLog` 就是角频率谱密度 `S(omega)`，平移后的谱峰位置
就是 `tp_cmd`。`tp_cmd` 是总体谱真值；`tp_buoy` 只是同一海况的
有限样本估计量。

## 组内标签离散度

56 个 180 帧 run，按命令 Tp 分组。`tp_buoy` 为现状标签；
`tp_buoy90` 用整段 90 s 单段 Welch；`tp_quad90` 为 90 s 谱上的
局部二次拟合。

| 命令 Tp | run 数 | tp_buoy 均值±SD | tp_buoy90 均值±SD | tp_quad90 均值±SD |
|---:|---:|---:|---:|---:|
| 4 | 6 | 4.30±0.11 | 4.47±0.22 | 4.48±0.16 |
| 5 | 6 | 4.73±0.34 | 4.69±0.38 | 5.11±0.50 |
| 6 | 6 | 6.24±0.73 | 6.20±0.73 | 6.34±0.76 |
| 7 | 4 | 7.00±1.10 | 7.26±1.27 | 7.22±1.30 |
| 8 | 2 | 6.10±0.22 | 6.61±0.89 | 6.84±0.63 |
| 9 | 13 | 8.63±1.17 | 9.17±1.34 | 9.41±1.34 |
| 10 | 12 | 8.46±1.63 | 8.98±1.24 | 9.34±1.27 |
| 11 | 7 | 9.57±1.06 | 10.54±1.28 | 11.06±0.95 |

状态标签对 Tp=10/11 的系统偏低 `1.5/1.4 s`；改用 90 s 单段或局部
拟合可以减小偏差，但组内 SD 仍在 `0.95–1.34 s`。

## 组级标签地板

组级误差 `mean(label) - tp_cmd`。模型预测在组级产生，因此这是
“完美命令模型”对该标签的误差，也是任何模型的 MAE 下界。

| 批次 | 估计器 | 全部组 MAE | 长周期组 MAE |
|---|---|---:|---:|
| native blind | tp_buoy | 0.96 | 1.32 |
| native blind | tp_buoy90 | 1.14 | 1.56 |
| native blind | tp_quad90 | 1.09 | 1.50 |
| longwave blind | tp_buoy | 1.19 | 1.55 |
| longwave blind | tp_buoy90 | 0.76 | 0.83 |
| longwave blind | tp_quad90 | 0.77 | 0.79 |
| tpval20 | tp_buoy | 1.21 | 1.63 |
| tpval20 | tp_buoy90 | 1.05 | 1.29 |
| tpval20 | tp_quad90 | 0.88 | 0.99 |

现状标签下，native blind 最好模型（true fusion）对标签 MAE 为
`0.951 s`，地板为 `0.957 s`；模型已经贴着标签天花板。

## 重贴到 tp_cmd 的诚实基线

历史组级预测不改动，只把真值换成 `tp_cmd`：

| 批次 | 模型 | 全部组 MAE | 长周期 MAE | R²（全部组） |
|---|---|---:|---:|---:|
| native blind | visual | 1.64 | 2.23 | 0.24 |
| native blind | integrated | 1.41 | 2.04 | 0.39 |
| native blind | true fusion | 1.33 | 1.92 | 0.45 |
| native blind | persistence | 1.36 | 1.33 | 0.21 |
| longwave blind | visual+longwave24 | 1.64 | 2.31 | 0.16 |
| longwave blind | persistence | 1.40 | 1.50 | 0.18 |
| tpval20 | kernel RBF | 1.97 | 2.93 | 0.18 |
| tpval20 | persistence | 1.59 | 1.91 | 0.32 |

真实状态：总体 MAE 约 `1.3–2.0 s`，长周期 `1.9–2.9 s`，
R² `0.13–0.45`。此前“0.55 s / R² 0.84”是对噪声标签拟合的结果。

## 短窗分辨率

纯浮标观测（无相机、无模型），30 s 窗对同一 run 的 90 s 标签：

| 命令 Tp | run 数 | 首窗 MAE | 窗均值 MAE |
|---:|---:|---:|---:|
| 4–7 | 22 | 0.83 | 0.62 |
| 9 | 13 | 2.62 | 1.86 |
| 10 | 12 | 1.75 | 1.19 |
| 11 | 7 | 3.18 | 2.06 |
| 9–11 | 32 | 2.42 | 1.65 |

`viat/temporal_features.py` 的 `nperseg = min(t, 64)` 在 30 s 窗上
只有约 `0.033 Hz` 分辨率；Tp=9 s 的峰落在 10 s / 7.5 s 两个 bin
之间。延长到 60 s 仍只用 32 s 段，之前“长窗没有收益”的负结果被这个
上限污染。25–30 s 因果窗可以部署，但不能承担长周期验收。

## 下一步

1. 评测口径切换：所有 Tp 指标同时报 `vs tp_cmd`（主）和
   `vs tp_buoy`（噪声观测参照）；persistence 改为训练均值或上一
   预测值，标签 oracle 版本单独标注。
2. 重设分阶段验收线。当前 `vs tp_cmd` 最好 `1.33 s` 总体、
   `1.92 s` 长周期，直接锁 0.5 s 没有证据支持；先定义
   Gate 1（如总体 ≤1.5 s、8–10 s ≤2.0 s），再谈收缩。
3. 特征侧保留 30 s 部署分支，但精度主线改用 90 s 上下文并去掉
   `nperseg=64` 上限；同时做世界系稳定，这两项一起评估。
4. 标签侧不再追求“把 90 s 浮标 argmax 修到 0.4 s”。若需要现实
   观测参照，用更长记录或已知仪器响应的参数化估计，并单独报告。

## 复现

```bash
/home/lyh/miniconda3/envs/sim2wass/bin/python -m viat.tp_label_audit \
  --root "$SIM2WASS_DATASET_ROOT" \
  --include tpval20_ tpnative_blind_ tplongwave_blind_ \
  --frames 180 \
  --prediction reports/tp_native_blind_20261120_predictions.csv \
  --prediction reports/tp_longwave_blind_20261130_predictions.csv \
  --prediction reports/tp_external_validation_tpval20_20261118_predictions.csv \
  --output-json reports/tp_label_audit_20261202.json \
  --output-runs reports/tp_label_audit_20261202_runs.csv \
  --output-summary reports/tp_label_audit_20261202_summary.csv \
  --output-floor reports/tp_label_audit_20261202_floor.csv \
  --output-predictions reports/tp_label_audit_20261202_predictions.csv \
  --output-windows reports/tp_label_audit_20261202_windows.csv
```
