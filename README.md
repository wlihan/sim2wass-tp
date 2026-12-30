# sim2wass

船载单目视觉估计海浪固有谱峰周期 `Tp` 的数字孪生研究仓库。

## 当前一句话

仿真数据链已经成熟；视觉为主、IMU 为辅的 90 秒核心模型在 3–10 秒域
平均误差约 `0.77 s`、R² `0.80`，Gate 2 已通过，但 Gate 3 新 50 组
窄幅未达标。V2b 加入 Tp=10/11 定向训练后，三个集合均优于 v1，
已冻结为 Gate 4 候选；Gate 3 诊断核心 0.733 仍未过 0.70。
Gate 4 已评估：核心 0.801（FAIL）、8–10 s 0.966、R²0.775；
下一步不再调权重，转 v3 视觉误差处理与新 Gate 5。
WASS 真实数据只作为支线 smoke test，不作为主线验收。

## 先读什么

1. [PROJECT_STATE.md](./PROJECT_STATE.md)：当前状态和下一步。
2. [docs/PROJECT_GUIDE.md](./docs/PROJECT_GUIDE.md)：整个项目的 30 分钟讲解稿。
3. [docs/RESULTS.md](./docs/RESULTS.md)：当前所有关键数字。
4. [docs/DATASETS.md](./docs/DATASETS.md)：开发集、Gate 3、WASS 数据。
5. [docs/MODELS.md](./docs/MODELS.md)：冻结模型和适用边界。
6. [docs/DECISIONS.md](./docs/DECISIONS.md)：已经冻结的研究决定。
7. [reports/INDEX.md](./reports/INDEX.md)：507 份报告的索引。
8. [reports/negative_results.md](./reports/negative_results.md)：不要重复的路线。

## 当前主线

- 主任务：估计 `Tp`，不同时输出 Hs 和波向。
- 核心域：`Tp=3–10 s`，`Hs=0.3–3 m`；扩展域 2–12 s 只做压力测试。
- 观测：90 秒、1920×1080、2 Hz、180 帧；25–30 秒只作为部署低延迟分支。
- 模型：90 秒视觉 raw+att（546）+ IMU heave/acc（68），614 维 ridge λ=30。
- 真值：`tp_cmd` 为主，`tp_buoy` 只作噪声参照；WASS `Z` 只作重建参照。

## 关键结果

| 项目 | 结果 |
|---|---|
| 核心 visual+IMU，旧外部批 | native `0.816/1.055 s`，tpval20 `0.820/0.740 s`；Gate 2 PASS |
| Gate 3，50 组新 seed | 核心 `0.771 s`、8–10 s `1.061 s`、R² `0.804`；窄幅 FAIL |
| 纯视觉 raw，无 IMU | native `1.002 s`，tpval20 `1.372 s` |
| WASS 直接迁移 | 失败；直接峰落在 90 s，模型输出负值 |
| WASS 高通直接峰 | 与 WASS 重建参考平均差约 `0.31 s`；HP ridge 仍差 `3.55 s` |

## 目录

| 路径 | 用途 |
|---|---|
| `sim/` | Unity + Crest 仿真工程 |
| `viat/` | 特征、ridge、评估、冻结模型、真实数据审计 |
| `tests/` | Python 测试 |
| `scripts/` | 数据生成、项目检查和评估脚本 |
| `tools/` | 数据构建与报告生成工具 |
| `models/` | 三个小型冻结模型工件 |
| `docs/` | 项目指南、结果、数据、模型和决策 |
| `reports/` | 507 份实验报告、CSV 和负结果索引 |
| `reports/INDEX.md` | 报告分类索引，从这里进入历史材料 |

## 运行

```bash
# 测试
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
  /home/lyh/miniconda3/envs/sim2wass/bin/python -m pytest -q

# Gate 3 评估
/home/lyh/miniconda3/envs/sim2wass/bin/python -m viat.tp_gate3_eval

# 真实数据审计
/home/lyh/miniconda3/envs/sim2wass/bin/python -m viat.real_data_audit --run /path/to/run
```

## 重要边界

- 不在 Gate 3 的 50 组上调参；它已经作为最终测试集使用。
- 不把 WASS 的重建 `Z` 当作独立真值；WASS 不进主线。
- `sim/` 和 `thirdparty/wass` 当前含有另一个项目的改动，不修改、不暂存。
- 大体积历史输出在外部归档；本仓库只保留代码、文档、轻量报告和小模型。
