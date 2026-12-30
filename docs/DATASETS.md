# 数据与模型资产索引

更新时间：2026-12-11

## 原始数据根

```text
/media/lyh/新加卷/sim2wass_datasets
```

- 约 191 GB，401 个顶层条目
- 不进 Git；新代理不要全量扫描
- 数据通过 `SIM2WASS_DATASET_ROOT` 指定

## 主要数据集

| 数据集 | 规模与用途 |
|---|---|
| 开发集 | 114 个独立波浪组；训练和调参 |
| native blind | 18 个组；旧外部批，含原生 IMU |
| tpval20 | 20 个组；旧外部验证批 |
| longwave blind | 17 个核心组、7 个长周期组；旧外部批 |
| Gate 3 | 50 个全新组，seed 37001–37050；核心 46、8–10 s 18、11 s 4；已作为最终测试集 |
| V2b targeted | 12 个新训练组，seed 38001–38012；6×Tp=10、6×Tp=11；在 `/home/lyh/sim2wass_targeted_20261212` |
| Gate 4 | 40 个新组，seed 39001–39050 中选 40 个；18 个核心 8–10 s；在 `/home/lyh/sim2wass_gate4_20261212` |

## 有效数据要求

- 90 秒、1920×1080、2 Hz、180 帧；
- 49 个固定浮标 `truth/buoy.json`；
- 原生 IMU `metadata/imu.json`；
- 相机/船体姿态 `metadata/poses.json` 和 `manifest.json`；
- 每组有 `SIM2WASS_TP` 命令谱峰。

## WASS 2017 真实数据

```text
/home/lyh/桌面/wyh/sample2017/2017
```

- 约 53 GB；固定平台双目数据
- `cam1`：6000 张 TIFF，2456×2058，10 Hz
- `cam2`：5000 张 TIFF
- `nc/Surfaces_20170513_050000.nc`：4500×241×221，1 m 网格，10 Hz
- 双目基线 5.04 m
- 没有 IMU/船体姿态；`Z` 是重建表面，不是独立真值
- 只用于真实域偏移支线，不进主线

## Gate 3 干净构建

```text
/media/lyh/新加卷/sim2wass_gate3_clean
```

- 独立 Git worktree，HEAD `2539277`
- 当前 `sim/` 属于另一个项目，不能用于本项目新的仿真生成

## 归档

大体积历史输出已移到：

```text
/media/lyh/新加卷/sim2wass_archive_20261211
```

具体清单见归档目录中的 `ARCHIVE_MANIFEST.md`。
仓库内说明见 [ARCHIVE.md](./ARCHIVE.md)。

已移走：`benchmark_outputs` 14 G、`analysis_v2`、`wass_full/par/rel/strip/strip1/official/run`、
`runs`、`logs`。仍保留：`sweep` 6.2 G、本地 `datasets` 1.9 G、`sim` 1.6 G。

## 注意

- Gate 3 已经“花掉”，不能在上面调参；
- WASS `Z` 不是独立波浪真值；
- 真实船载数据尚未到位；
- 仓库内的 `datasets/` 是旧本地副本，不要当主数据根。
