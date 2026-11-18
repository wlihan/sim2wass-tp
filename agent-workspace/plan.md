# T013 plan

- Task ID: `T013`
- Revision: `1`
- Status: `COMPLETED_REVIEW_UNVERIFIED`
- Owner: Main agent
- Updated: `2026-11-18 Asia/Shanghai`

## Question

T012 在同一 tpval20 上得到 `HEAVE_HELPS_VISUAL`，但该集合已反复查看。唯一能
判断融合是否真实泛化的是使用未触碰 seed 的冻结外部测试。

## Frozen model

- Visual：310 维 temporal+scale。
- Heave：25 维 30 s PSD。
- Fusion：直接拼接 335 维，ridge λ=30。
- 训练：114 个既有开发组，不加入新批次。
- Test：T013 新 batch 的核心域组。

## Data generation

- Batch：`tpblind_20261118_180000`。
- 20 组、seed 22001–22020，沿用已冻结的 target Tp/weight/direction 网格。
- CAMY 7.5 m、PITCH 20°、180 帧、0.5 s、192 px。
- 每组独立 group；写完整 180 帧浮标标签。

## Primary endpoints

- Visual overall MAE。
- Visual+heave overall MAE。
- `Tp>=7.5 s` MAE。
- Paired group bootstrap fusion vs visual。
- ≤0.5 s 命中率。

## Decision

- `FUSION_EXTERNALLY_SUPPORTED`：核心组≥15、长周期组≥6；fusion overall
  改善≥0.05 s；long 改善≥0.10 s；bootstrap CI low>0；命中率下降≤5pp。
- `FUSION_NOT_CONFIRMED`：任一条件失败。
- 所有指标只计算一次；不允许修改参数后重试。

## Operational checkpoints

1. DRY_RUN 打印 20 个组，核对 seed 不与已有 params 重复。
2. 完成 2 个 pilot（短+长），检查 cache/pose。
3. 完成剩余 18 个。
4. 数据审计仅针对新 batch。
5. 若核心组不足，停止；不补挑第二批。

## Non-goals

- 不将新批次并入训练；
- 不搜索 λ 或特征；
- 不修改旧的 canonical 配置；
- 不执行 Git 写操作。
