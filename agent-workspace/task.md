# Current task

- Task ID: `T028`
- Mode: `SINGLE_AGENT`
- Status: `COMPLETED`
- Updated: `2026-11-30 Asia/Shanghai`

## Objective

在同一 Tp9 海况下生成 9 组机位/俯角数据，只比较几何孔径。

## Scope

- 机位 10/12/15 m，俯角 10/15/20°，零航速。
- 最大几何采样距离 150 m，仍要求 λ/8 地面采样。
- 只读取 pose/manifest，不训练模型。

## Frozen candidate

- visual 310；
- integrated-heave 25；
- acceleration-equivalent heave 25；
- λ=30；30 秒窗口。
- 输入为 T028 的 9 个 geometry_sweep run。

## Definition of done

- [x] 9 组 run 完成生成和几何计算。
- [x] 9/9 达到 λ/2。
- [x] Verdict：`CANDIDATE_REACHES_HALF_WAVELENGTH`。
- [x] 报告和测试完成。

## Stop conditions

- 训练新模型；
- 启动新 blind；
- 用几何孔径替代图像质量判断；
- 忽略海天线和船体遮挡。
