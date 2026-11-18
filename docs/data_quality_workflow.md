# 数据审计与扩量流程

本流程用于回答两个问题：

1. 增加数据量是否真的能改善 Tp；
2. 当前误差来自独立海况不足，还是来自标签、覆盖或动态平台干扰。

不要用同一波浪组的更多时间窗代替独立样本。所有训练、验证和外部测试划分都以
完整波浪组为单位。

## 当前检查点

2026-11-11 补采后的全量只读审计结果：

- 数据盘已挂载，登记 run：186；
- 可解析独立波浪组：143；
- 3–10 s、Hs 0.3–3 m 核心域候选组：119；
- 文件级验证可用组：143；
- 候选组包含 8 个 Tp 3–4 s 和 12 个 Tp 8–10 s；
- 候选组 Hs 覆盖约 0.5–2.85 m；
- 有 2 个零速锚泊候选组和对应 0.5 m/s 移动配对。

此前只有“11 个独立组”的认识来自单次 pilot/长周期评测清单，并不等于数据盘中的
全部独立海况。旧 tier0/tier1/tier1b/dir/tpvar 数据经保守分组和标签核查后可以复用。
补充覆盖后，4 套不同分层外部划分的平均 MAE 为 0.702 s、MAPE 12.1%、
R2 0.542，persistence 为 0.816 s。

## 1. 恢复数据盘并做只读审计

先确认数据根目录可访问：

```bash
test -d "/media/lyh/新加卷/sim2wass_datasets"
find "/media/lyh/新加卷/sim2wass_datasets" -maxdepth 2 -name manifest.json | head
```

从项目根目录执行：

```bash
/home/lyh/miniconda3/envs/sim2wass/bin/python -m viat.data_audit \
  --dataset-root "/media/lyh/新加卷/sim2wass_datasets" \
  --relabel missing
```

审计会输出：

- `reports/data_audit.md`：覆盖和阻塞项；
- `reports/data_audit_runs.csv`：逐 run 状态；
- `reports/data_audit_groups.csv`：独立波浪组清单；
- `reports/data_audit.json`：完整机读结果。

先用 `--relabel missing` 检查缺标签的 run，不写回文件。

## 2. 标签核查

已有标签和完整浮标重估的差异可以只读比较：

```bash
/home/lyh/miniconda3/envs/sim2wass/bin/python -m viat.data_audit \
  --dataset-root "/media/lyh/新加卷/sim2wass_datasets" \
  --relabel all \
  --label-tolerance 0.25 \
  --hash-files
```

不要用 25 s 窗口 Welch 峰值替换整段标签。训练标签只使用完整记录的固定浮标阵列
谱估计，或仿真完整波浪组定义的真值。

确认差异合理后，才允许补写缺失标签：

```bash
/home/lyh/miniconda3/envs/sim2wass/bin/python -m viat.data_audit \
  --dataset-root "/media/lyh/新加卷/sim2wass_datasets" \
  --relabel missing \
  --write-labels
```

速度扫掠 run 的标签继承其参考海况；除非参考记录本身被判定无效，不要用高速
run 自己的浮标序列覆盖该标签。

## 3. 通过条件

进入学习曲线前，审计结果应满足：

- 至少 30 个文件级可用的核心域独立组；
- 同一组只对应一个相机/观测配置；
- 每组 Tp/Hs 来自完整记录；
- smoke、标定和配置不明的 run 不进入主训练集；
- 至少保留 20% 独立组作为外部测试集；
- 训练、验证和测试划分不按 run 随机，而按完整波浪组。

文件审计已达到数量门槛，但仍有覆盖缺口。下一次仿真应只补这些缺口，而不是
重复生成已有的大批 4–8 s 海况：

- Tp 3–4 s 独立组；
- Tp 8–10 s 的更多独立随机实现；
- Hs 0.3–0.7 m；
- Hs 2.5–3 m；
- 固定平台或零速/锚泊对照组；
- 与现有波浪组匹配的固定/锚泊/移动三模式对照。

## 4. 学习曲线

文件审计和标签核查完成后运行：

```bash
/home/lyh/miniconda3/envs/sim2wass/bin/python -m viat.group_learning_curve \
  --runs "/media/lyh/新加卷/sim2wass_datasets/tpvar_*" \
         "/media/lyh/新加卷/sim2wass_datasets/tier0_tp*" \
         "/media/lyh/新加卷/sim2wass_datasets/tier1_tp*" \
         "/media/lyh/新加卷/sim2wass_datasets/tier1b_tp*" \
         "/media/lyh/新加卷/sim2wass_datasets/dir_tp*" \
         "/media/lyh/新加卷/sim2wass_datasets/enc_dir90_*" \
         "/media/lyh/新加卷/sim2wass_datasets/tp_pilot_tp*" \
         "/media/lyh/新加卷/sim2wass_datasets/tp_balance_long*" \
         "/media/lyh/新加卷/sim2wass_datasets/tp_balance_short*" \
         "/media/lyh/新加卷/sim2wass_datasets/tp_balance_low*" \
         "/media/lyh/新加卷/sim2wass_datasets/tp_balance_high*" \
         "/media/lyh/新加卷/sim2wass_datasets/tp_balance_mode*" \
  --sequence-length 60 \
  --group-counts 10 20 40 60 80 91 \
  --repeats 10 \
  --holdout-fraction 0.2 \
  --output-csv reports/tp_group_learning_curve_20261111_final.csv
```

补充覆盖前的学习曲线使用 90 个组、固定留出 18 个组，说明独立组数量对性能有
明显影响：

| 训练组 | MAE | MAPE | ≤0.5 s | ≤10% | R² | Bias | persistence |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 5 | 1.047 s | 17.2% | 34.4% | 42.2% | -0.744 | +0.329 s | 1.222 s |
| 10 | 0.729 s | 11.2% | 51.7% | 57.2% | 0.152 | -0.230 s | 1.112 s |
| 20 | 0.647 s | 10.0% | 55.0% | 63.3% | 0.307 | -0.183 s | 0.972 s |
| 40 | 0.530 s | 8.0% | 67.2% | 68.3% | 0.449 | -0.224 s | 0.842 s |
| 60 | 0.513 s | 7.5% | 72.2% | 73.9% | 0.474 | -0.276 s | 0.760 s |
| 72 | 0.486 s | 7.1% | 72.2% | 72.2% | 0.511 | -0.273 s | 0.767 s |

补充覆盖后，最终数据在 3–10 s、Hs 0.3–3 m 内有 114 个可比较组。使用 4 套
不同的 Tp×Hs 二维分层外部划分，每套约 23 个留出组、91 个训练组：

| 划分 | MAE | MAPE | ≤0.5 s | R² | Bias | persistence |
|---|---:|---:|---:|---:|---:|---:|
| seed 1 | 0.668 s | 12.3% | 39.1% | 0.496 | +0.133 s | 0.677 s |
| seed 2 | 0.785 s | 13.6% | 30.4% | 0.445 | -0.124 s | 1.077 s |
| seed 3 | 0.741 s | 12.1% | 39.1% | 0.607 | +0.038 s | 0.635 s |
| seed 4 | 0.614 s | 10.5% | 56.5% | 0.617 | -0.029 s | 0.876 s |
| **均值** | **0.702 s** | **12.1%** | **41.3%** | **0.542** | **+0.004 s** | **0.816 s** |

误差模式是周期动态范围压缩：约 3–5 s 被高估，约 8 s 附近被低估。Tp 分箱
加权 ridge 在同一 108 组评测上从 0.530 s 退化到 0.579 s，因此不采用。

显式米制空间谱特征也已测试。初版近场 37 维 scale-only MAE 为 0.897 s；
修正图像缩放/重采样并纳入远景后，temporal+scale 在同一划分上为 0.601 s，
四划分平均为 0.639 s，均优于 temporal。当前相机覆盖仍不足容纳 8–10 s
对应的约 100–156 m 深水波长。因此下一步重点是多帧世界系拼接、提高视场或
非线性单调模型，而不是继续增加同类纹理谱。

使用训练组 OOF 预测拟合的保序方差校准，在 4 套划分上把平均 MAE 从 0.702 s
降到 0.680 s，但也存在单划分退化。该后处理可以缓解短周期压缩，不能替代长波
可观测性问题的解决。

短/中/长周期分组专家在同一划分上 MAE 为 0.954 s，明显差于全局 ridge，已记录为
负结果。当前优先方向改为扩大单帧或多帧有效空间孔径。

时间窗口复评中，30 s 在 4 套分层外部划分上取得最佳平均 MAE/R2：
0.648 s / 0.595；40 s 的 ≤0.5 s 命中率略高但整体误差更大，60 s 退化。
30 s 仍随 24+1 秒滚动推理产生约 5 秒额外历史需求，需要单独评估延迟。

将 ridge λ 上限扩展到 3000 后，四划分平均 MAE 约 0.674 s，比原网格的
0.648 s 更差；继续使用原 λ≤30 网格。

空间尺度特征修正重采样并自适应包含远景后，temporal+scale 在四划分上的平均
MAE 为 0.639 s、R2 0.630，优于 temporal 的 0.648 s / 0.595；长周期仍
低估约 2 s。

移动平台三维空时色散反演原型已实现，但修正重采样后直接追加 10 维反演特征
MAE 为 0.656 s，没有超过纯 temporal 的 0.648 s。后续需要局部相位跟踪、波数先验和
更高信噪比的空间采样，而不是直接融合全局三维谱主峰。

局部波数与相位跟踪版本在同一划分上将 MAE 改善到 0.632 s，四划分平均为
0.642 s，虽优于纯 temporal，但仍不及 temporal+scale 的 0.639 s。主峰选择
不是唯一瓶颈，单目强度纹理在长波尺度上的波数信噪比仍不足。

相机高度匹配实验中，6 个海况在 3/5/7.5/15 m 的 temporal 留组 MAE 分别为
1.190/1.177/0.823/1.090 s。7.5 m 是当前折中，但 15 m 仍不能解决长波且会损害
短周期。机位数据因为同一波浪组内配置不同，只作为诊断集，不进入主训练候选组。

2026-11-12 决策：当前研究阶段固定 `CAMY=7.5 m`，先完成算法验收；
3/5/15 m 数据保留用于可观测性与后续小型无人船适配分析。

结果解释：

- MAE 随独立组数量持续下降，且训练/测试差距缩小：继续增加独立组；
- MAE 很快平台化，误差仍集中在大 Tp、小 Hs 或固定平台：优先补覆盖和查标签；
- 如果零速/固定平台明显优于动态平台，再研究姿态和遭遇频率修正；
- 如果固定平台也失败，优先检查空间尺度、视场和谱形，而不是继续堆网络。

完整结果见 `reports/tp_balanced_batch_20261111.md`、四套外部划分 CSV 和逐组
预测文件。

## 5. 与现有基线的比较

任何新模型都必须同时报告：

- temporal spectral ridge；
- persistence；
- 按完整波浪组等权的 MAE、RMSE、MAPE、R² 和 Bias；
- 误差不超过 0.5 s 和 10% 的比例；
- 按 Tp 档、Hs 档、平台模式、船速和相对浪向分层结果。

不要用同一波浪组的不同时间窗数量放大评估样本量。
