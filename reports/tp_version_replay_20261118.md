# T007: 同种子仿真版本重录

日期：2026-11-18

## 结论

- Verdict：`SEED_GENERALIZATION_DOMINANT`。
- 12 / 12 个配对完整。
- 最大 Tp 标签差：`0 s`；最大 Hs 标签差：`0 m`。
- 最大 310 维特征差：`0`；冻结 ridge 最大预测差：`0 s`。
- 预注册门槛：Tp 标签绝对差中位数 `<=0.10 s`，同种子特征距离相对 development LOO `<=0.50`；本量子项分别为 `0 s`、`0`。

12 个同参数、同种子的开发组在当前构建上重录后，原始 2160 帧哈希、浮标时程、完整谱的科学字段（Tp/Hs/fp/m0）、temporal/scale 特征和冻结模型预测全部逐位一致。因此在已覆盖的 Tp 3–9.6 s、Hs 0.5–2.85 m、0/±60°、0/0.5 m/s 范围内，没有证据表明当前构建引入了新的渲染或标签偏移。

在上述覆盖范围内，tpval20 的跨种子距离不能再用“仿真版本已变化”解释。现有证据支持优先研究新波浪实现上的泛化、训练组覆盖和模型对谱形变化的敏感性。

## 外部验证参照

- tpval20 raw nearest-distance ratio：`1.584`。
- tpval20 条件 nearest-distance ratio：`1.717`。
- tpval20 Tp 标准化均值差：`+0.903`。
- 冻结 ridge λ：`30.0`；development group-CV MAE：`0.714 s`。

## 逐组证据

| source | Tp | seed | params | frames | buoy | temporal | scale | ΔTp | ΔHs | ridge Δ |
|---|---:|---:|:---:|:---:|:---:|:---:|:---:|---:|---:|---:|
| tp_balance_shortmore05_tp3_w1.6_d60_s815_u0p5_20261111_102005 | 3.001 | 815 | Y | Y | Y | Y | Y | +0 | +0 | +0 |
| tp_balance_shortmore04_tp3_w2.8_d0_s814_u0p5_20261111_102005 | 3.703 | 814 | Y | Y | Y | Y | Y | +0 | +0 | +0 |
| tp_balance_short02_tp4_w2.8_d60_s732_u0p5_20261111_102005 | 4.401 | 732 | Y | Y | Y | Y | Y | +0 | +0 | +0 |
| tp_balance_low01_tp6_w1.0_d60_s741_u0p5_20261111_102005 | 4.656 | 741 | Y | Y | Y | Y | Y | +0 | +0 | +0 |
| tp_balance_mode01_tp6_w2.8_d0_s761_u0p0_20261111_102005 | 5.518 | 761 | Y | Y | Y | Y | Y | +0 | +0 | +0 |
| tp_balance_high01_tp6_w6.0_d0_s751_u0p5_20261111_102005 | 6.025 | 751 | Y | Y | Y | Y | Y | +0 | +0 | +0 |
| tp_balance_long03_tp7_w1.6_d-60_s723_u0p5_20261111_102005 | 6.171 | 723 | Y | Y | Y | Y | Y | +0 | +0 | +0 |
| tp_balance_long01_tp8_w2.8_d0_s721_u0p5_20261111_102005 | 6.917 | 721 | Y | Y | Y | Y | Y | +0 | +0 | +0 |
| tp_balance_long02_tp9_w4.4_d60_s722_u0p5_20261111_102005 | 7.387 | 722 | Y | Y | Y | Y | Y | +0 | +0 | +0 |
| tp_balance_longmore02_tp11_w2.8_d60_s802_u0p5_20261111_102005 | 8.120 | 802 | Y | Y | Y | Y | Y | +0 | +0 | +0 |
| tp_balance_longmore04_tp11_w2.8_d0_s804_u0p5_20261111_102005 | 9.060 | 804 | Y | Y | Y | Y | Y | +0 | +0 | +0 |
| tp_balance_longmore05_tp11_w2.8_d60_s805_u0p5_20261111_102005 | 9.621 | 805 | Y | Y | Y | Y | Y | +0 | +0 | +0 |

## 证据与限制

- 原始证据：`reports/tp_version_replay_20261118_pairs.csv`、`reports/tp_version_replay_20261118_summary.json`。
- 重录名以 `tpreplay_` 开头，不进入开发集 run 白名单；它们只是配对诊断，不是新的独立测试集。
- 本结论覆盖 12 个冻结组，不允许外推到未测试的渲染功能、相机机位或海况范围。
- 单张图像文件哈希用于确认字节级可复现性；窗口特征逐位一致确认模型实际输入没有变化。
