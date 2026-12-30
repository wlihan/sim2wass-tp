# Sim2Wass 交接入口

本文件给新的开发者或 AI 代理快速接手仓库。不要一开始遍历 191 GB 数据盘。

## 项目目标

用数字孪生平台生成船载单目波浪视频和同步真值，以视觉为主、IMU/heave
为辅助，估计小型无人船的固有谱峰周期 `Tp`。

- 核心域：`Tp=3–10 s`，`Hs=0.3–3 m`
- 扩展域：2–12 s，只做压力测试
- 当前只做仿真；真实数据迁移不是主线

## 先读什么

1. [README.md](./README.md)
2. [PROJECT_STATE.md](./PROJECT_STATE.md)
3. [docs/PROJECT_GUIDE.md](./docs/PROJECT_GUIDE.md)
4. [docs/RESULTS.md](./docs/RESULTS.md)
5. [docs/DATASETS.md](./docs/DATASETS.md)
6. [docs/MODELS.md](./docs/MODELS.md)
7. [docs/DECISIONS.md](./docs/DECISIONS.md)
8. [reports/INDEX.md](./reports/INDEX.md)
9. [reports/negative_results.md](./reports/negative_results.md)

## 当前状态摘要

- 视觉+IMU 核心模型已冻结：`tp_core_visual_imu_20261208`。
- Gate 2 在 native blind 与 tpval20 的核心域通过。
- Gate 3 的 50 组新 seed 已用完：核心 0.771 s、8–10 s 1.061 s，窄幅失败。
- WASS 真实数据只做支线：直接 raw 迁移失败；高通直接峰与 WASS 重建参考差约 0.31 s。
- 下一步是 v2 分歧门控 + Tp=10/11 定向数据 + 新 Gate 4。

## 数据与模型

原始数据根：

```text
/media/lyh/新加卷/sim2wass_datasets
```

开发集 114 组；Gate 3 50 组（seed 37001–37050）；WASS 2017 在
`/home/lyh/桌面/wyh/sample2017/2017`。详见 [docs/DATASETS.md](./docs/DATASETS.md)。

模型工件在 `models/`，不要随意覆盖。详见 [docs/MODELS.md](./docs/MODELS.md)。

## 代码在哪里

- `sim/Assets/Sim2Wass/`：Unity 相机、IMU、数据导出
- `viat/`：特征、ridge、评估、Gate 3、真实数据审计
- `scripts/`：生成、检查和评估脚本
- `tools/`：数据构建、报告生成
- `tests/`：Python 测试

## Git 规则

- 不执行 `git add .`
- 不修改、不暂存 `sim/` 和 `thirdparty/wass` 的另一个项目改动
- 只按白名单提交 `README.md`、`PROJECT_STATE.md`、`AGENTS_ONBOARDING.md`、
  `docs/`、`viat/`、`tests/`、`models/`、`reports/`、`scripts/`、`tools/`
- 大体积数据、缓存、日志、benchmark 输出不进入 Git
- 不执行 `git reset --hard`、`git checkout --`、`git clean`

## 当前下一步

1. v2：视觉/IMU 分离预测 + 分歧门控。
2. 补 Tp=10/11 定向训练组。
3. 新 Gate 4 验收，阈值 0.70 / 1.00 / R²0.65。
4. 真实数据先走 `viat.real_data_audit`，不训练。

历史交接入口保存在 [AGENTS_ONBOARDING_HISTORY_20261211.md](./docs/AGENTS_ONBOARDING_HISTORY_20261211.md)。
