# Gate 3：冻结模型外部验收协议

日期：2026-12-08

## 冻结模型

- 名称：`tp_core_visual_imu_20261208`。
- 工件：`models/tp_core_visual_imu_20261208.npz`，
  SHA256 `ec17e5384979e1dcd47fc1f08c9f7c541d67272d8ee5d040c081e15d3d95d246`。
- 特征：90 s 视觉 raw+att（546）+ IMU 积分 heave PSD（34）+
  加速度等效 PSD（34），共 614 维。
- Ridge λ=30；训练集为全部 114 个开发组，单模型部署。
- 适用域：核心 Tp 3–10 s；核心长周期 8–10 s。
- 冻结后不再改特征、窗口、λ、IMU 链、阈值或分组。

## 新数据要求

- **≥40 个全新波浪组**；其中 **≥15 个核心长周期组（8–10 s）**。
- 新 seed：37001–37050；不与已有 33001–34018 重叠。
- Tp 覆盖必须包含 Tp=10（当前开发集为 0 组）：
  3 s×4、4 s×6、5 s×6、6 s×6、7 s×6、8 s×5、9 s×7、10 s×6、
  11 s×4（扩展域单列）。
- Hs 0.3–3 m（用 wave weight 1.6/2.4/3.2/4.0 覆盖），方向 -60/0/60°，
  速度以 0.5 m/s 为主，含少量 1.0 m/s 运动样本。
- 相机固定 7.5 m、20°、1920×1080、180 帧、warmup 30。

## 干净构建要求

- 当前 `/home/lyh/sim2wass/sim` 属于另一个项目的未提交改动，
  **禁止用于 Gate 3 生成**。
- 必须提供 `SIM2WASS_SIM_PROJECT`，指向独立干净 worktree 的 `sim/`。
  脚本会检查该 worktree 的 `sim/` 与 `thirdparty/wass/` 是否干净。
- 生成脚本：`scripts/generate_tp_gate3_20261208.sh`
  （默认 `DRY_RUN=1`；先跑 `ONLY=g01,g41` pilot）。

## 评估

```bash
/home/lyh/miniconda3/envs/sim2wass/bin/python -m viat.tp_gate3_eval \
  --tag tpgate3_20261208_
```

- 只加载冻结工件，不训练、不调 λ、不改特征。
- 覆盖检查：组数 ≥40、核心长周期组 ≥15。
- Gate 3 指标：核心 3–10 s MAE ≤0.70 s、8–10 s MAE ≤1.00 s、
  核心 R² ≥0.65；组 bootstrap 95% CI。
- 扩展 >10 s 单独报告，不参与核心 Gate 3 判定。

## 真实数据迁移

真实数据到位前只做格式/标定/时间对齐审计，不重训模型。
要求见 `docs/real_data_migration.md`。

## 执行结果（2026-12-08）

- 50/50 组生成完成：核心 46 组、核心 8–10 s 18 组、扩展 Tp=11 4 组。
- 核心 3–10 s：MAE `0.771 s`（95% CI 0.605–0.961），Bias `-0.266 s`，
  R² `0.804`，≤0.5 s `45.7%`。
- 核心 8–10 s：MAE `1.061 s`（CI 0.775–1.378），Bias `-0.544 s`。
- 覆盖门槛 PASS；核心阈值 FAIL：`GATE3_FAIL_NARROW`。
- 本批冻结为失败外部测试集，不再调参；后续新模型用全新 Gate 4
  批次验收。失败分析见
  `reports/tp_gate3_20261208_failure_analysis.md`。
