# ViAt — 论文 B 的 Python 复现

复现 Yang et al., *Ocean Engineering* 352 (2026) 124517 的 **ViAt** 模型：
用 Unity+Crest 数字孪生产生「海面图像序列 + 船舶姿态 + 浮标真值」，
训练一个「ResNet-18 + 姿态编码 + 多头自注意力」的时空回归网络来估计有效波高。

数据来自本仓库的 Unity 工程（`sim/`），不是程序化近似——这正是论文的做法。

## 目录

| 文件 | 对应论文 |
|---|---|
| `config.py` | 全部超参（论文未公布的部分给了工程默认值） |
| `labeling.py` | Stage II：时域过零法 Eq.7 + 频域谱矩法 Eq.8-9 + 取平均 |
| `dataset.py` | Stage I：读 sim2wass 的 run 目录 -> 切窗口样本 |
| `model.py` | Stage III：ResNet-18 / 姿态编码 Eq.13-15 / MHSA Eq.19-21 / 回归头 Eq.24 |
| `train.py` | Stage IV：MSE Eq.26 + 按海况 K 折 |
| `metrics.py` | Eq.27-29 + Wilcoxon/Table 3 |
| `slidewin.py` | 2.4 节滑动窗口推理 Eq.25 |
| `run_smoke.py` | 端到端冒烟测试入口 |

## 快速开始（小规模验证）

```bash
cd ~/sim2wass
~/miniconda3/envs/sim2wass/bin/python -m viat.run_smoke
```

它读 `datasets/paperb_run_*`，打印每个海况的标签，跑 K 折训练与评估，
最后对第一个海况做一次滑动窗口推理。

现有两个 run 其实是同一个海况（wind=150），指标没有科学意义，
这个命令只用来确认整条链路（读数据 -> 前向 -> 反向 -> 评估 -> 滑窗）能跑通。

## 数据审计与学习曲线

数据扩量前先审计独立波浪组、标签和覆盖：

```bash
~/miniconda3/envs/sim2wass/bin/python -m viat.data_audit \
  --dataset-root '/media/lyh/新加卷/sim2wass_datasets' \
  --relabel missing
```

审计通过后，用学习曲线判断误差是否随独立组数量下降：

```bash
~/miniconda3/envs/sim2wass/bin/python -m viat.group_learning_curve \
  --runs '/media/lyh/新加卷/sim2wass_datasets/tpvar_*' \
         '/media/lyh/新加卷/sim2wass_datasets/tier0_tp*' \
         '/media/lyh/新加卷/sim2wass_datasets/tier1_tp*' \
         '/media/lyh/新加卷/sim2wass_datasets/tier1b_tp*' \
         '/media/lyh/新加卷/sim2wass_datasets/dir_tp*' \
         '/media/lyh/新加卷/sim2wass_datasets/enc_dir90_*' \
         '/media/lyh/新加卷/sim2wass_datasets/tp_pilot_tp*' \
         '/media/lyh/新加卷/sim2wass_datasets/tp_balance_long*' \
         '/media/lyh/新加卷/sim2wass_datasets/tp_balance_short*' \
         '/media/lyh/新加卷/sim2wass_datasets/tp_balance_low*' \
         '/media/lyh/新加卷/sim2wass_datasets/tp_balance_high*' \
         '/media/lyh/新加卷/sim2wass_datasets/tp_balance_mode*' \
  --sequence-length 60 \
  --group-counts 10 20 40 60 80 91 --repeats 10
```

完整检查点和扩量条件见
[`docs/data_quality_workflow.md`](../docs/data_quality_workflow.md)。

## 生成真正的多海况数据集

```bash
# 例：扫 8 个海况、每个 300 帧（论文用 300 帧 / 2 Hz）
./scripts/sweep_sea_states.sh --frames 300 \
    80 100 120 140 150 160 180 200
```

每个风速建一个数据集（`datasets/sweep_w<风速>_<时间戳>/`）。
风速 -> 实际 Hs 不是线性的，导出后看各 run 的 `truth/stats.json` 的 `hs_full_m` 标定即可。

跑完后再用：

```bash
~/miniconda3/envs/sim2wass/bin/python -m viat.run_smoke --pattern 'sweep_w*'
```

## Tp 专用实验：18-run 小规模验证

生成两个 Tp 档、三个相对浪向、三个船速的配对海况：

```bash
SMOKE=1 ./scripts/sweep_tp_pilot.sh   # 先跑一个 180 帧 run 验证链路
./scripts/sweep_tp_pilot.sh           # 正式跑 18 个 run
```

建立 192 像素 memmap 缓存：

```bash
~/miniconda3/envs/sim2wass/bin/python -m viat.cache_dataset \
  --runs '/media/lyh/新加卷/sim2wass_datasets/tp_pilot_*' \
  --image-size 192 --workers 4
```

按完整波浪配置留组，训练两个单任务 Tp 方案并导出逐 run 预测：

```bash
~/miniconda3/envs/sim2wass/bin/python -m viat.cv_benchmark \
  --runs '/media/lyh/新加卷/sim2wass_datasets/tp_pilot_*' \
  --folds 6 --image-size 192 --sequence-length 50 --stride 32 \
  --epochs 30 --batch-size 16 --workers 4 --amp \
  --variants tp_image tp_only \
  --predictions-csv reports/tp_pilot_cv.csv
```

`tp_image` 只使用图像及图像统计量；`tp_only` 还使用姿态和船速。
同一 `sea_state_group_id` 的不同船速、航向观测不会跨训练/测试折。

长周期独立实现通过 `SIM2WASS_SEED` 控制 FFT 随机相位：

```bash
TP_LIST='11' SEED_LIST='101 202 303 404' \
  ./scripts/sweep_tp_long.sh
```

同一频谱参数、不同 seed 会产生互不相关的波浪实现。

不训练 ResNet 的图像频率/空间尺度基线：

```bash
~/miniconda3/envs/sim2wass/bin/python -m viat.tp_baseline \
  --runs '/media/lyh/新加卷/sim2wass_datasets/tp_pilot_*' \
  --image-size 192 --sequence-length 50 --stride 32 --folds 11 \
  --feature-set temporal --predictions-csv reports/tp_temporal.csv
```

`temporal` 使用 6x6 粗网格和全局亮度/梯度时序谱；`spatial` 使用多尺度细节
能量及纵向分带 2D 径向谱；`both` 融合两者。岭回归的正则强度在训练组内部选择。

ViAt 中可通过 `use_temporal_spectral=True` 将同一组 temporal 特征接入 Tp 门控分支。
在 `cv_benchmark` 中使用 `tp_freq` 或 `tp_freq_motion` 消融。

周期输出形式对照（直接回归、硬分类、soft-CE、有序 EMD）：

```bash
~/miniconda3/envs/sim2wass/bin/python -m viat.tp_soft_distribution \
  --runs '/media/lyh/新加卷/sim2wass_datasets/tp_pilot_*' \
  --folds 11 --bins 48 --epochs 100 --architecture mlp \
  --seeds 42 43 44 --predictions-csv reports/tp_soft_distribution.csv
```

使用 49 个浮标平均实测 PSD 作为完整分布目标：

```bash
... --target-mode spectrum --spectrum-gamma 1.0
```

分析整段 Tp 标签与短窗口浮标谱峰的一致性：

```bash
~/miniconda3/envs/sim2wass/bin/python -m viat.window_label_analysis \
  --runs '/media/lyh/新加卷/sim2wass_datasets/tp_pilot_*' \
  --sequence-lengths 30 40 50 60 80 100
```

生成可提交到 Git 的大型外部数据轻量登记表：

```bash
~/miniconda3/envs/sim2wass/bin/python -m viat.dataset_registry \
  --root '/media/lyh/新加卷/sim2wass_datasets'
```

## 与论文的差异（已知）

- 原图 2208x1242，这里缩到 `--image-size`（默认 96）。
- sim2wass 的真值网格定义在**船体坐标系**里，船的运动会混进时序统计；
  做正式标注时应改到固定世界点或加虚拟浮标（见 `labeling.buoy_hs_from_grid` 的注释）。
- 论文没公布 d、头数、学习率等，这里用的是工程默认值。
- 论文只做单目；本工程有 cam0/cam1，这里只用 cam0。

## 依赖与"尽量不自己写"的取舍

论文**没有开源代码**，但它的模型是标准组件的拼装，所以本包尽量站在现成实现上：

| 论文部件 | 使用的现成实现 |
|---|---|
| ResNet-18 骨干 | `torchvision.models.resnet18`（`--backbone torchvision`，**默认带 ImageNet 预训练权重**） |
| 多头自注意力 | `torch.nn.MultiheadAttention`；`--use-ffn` 时直接用 `nn.TransformerEncoder` |
| 姿态 MLP / 回归头 | `nn.Sequential` + 官方层 |
| 指标 | `viat/metrics.py`（30 行，公式与论文 Eq.27-29 一一对应） |
| 波谱统计（可选） | `wavespectra` |
| 训练循环 | `viat/train.py`（基础版）；`viat/train_pl.py`（PyTorch Lightning 版） |

安装额外依赖见 `viat/requirements.txt`（**注意 torchvision 必须用 CPU 索引装**）。

`--backbone scratch` 会退回本仓库自带的 ResNet-18 实现（不依赖 torchvision），
用于没有 torchvision 或想完全复刻论文结构的场合。
