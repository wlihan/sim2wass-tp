# Sim2Wass 交接入口

本文件供新的开发者或 AI 代理快速接手仓库。先读本文件，再按下列顺序阅读
`PROJECT_STATE.md` 和最近报告，不要一开始遍历外部数据盘。

## 项目目标

利用数字孪生平台生成船载单目波浪视频和同步真值，以视觉为主、IMU/heave
为辅助输入，估计小型无人船观测到的固有谱峰周期 `Tp`。

当前只做仿真数据。真实数据迁移要等仿真模型和观测几何验收后再开始。

核心开发域：

- `Tp=3–10 s`
- `Hs=0.3–3 m`
- 扩展仿真域：`Tp=2–12 s`，`Hs=0.2–5 m`

目标验收线：

- MAE ≤ `0.5 s`
- MAPE ≤ `10%`
- `R²` ≥ `0.80`
- 明显优于 persistence

## 先读什么

1. `PROJECT_STATE.md`：长期目标、冻结决策、当前结果和下一步。
2. `agent-workspace/handoff.md`：当前任务、最新证据和停止条件。
3. `agent-workspace/plan.md`：T019 以后各任务的预注册协议和结论。
4. `agent-workspace/state.md`：当前研究阶段。
5. `reports/negative_results.md`：已经失败或暂缓的路线。
6. `reports/` 中最近日期的 `tp_*` 报告：按任务编号阅读，不要只看最新摘要。

当前最新主线的关键报告：

- `reports/tp_native_blind_20261120_final.md`
- `reports/tp_native_blind_anatomy_20261120.md`
- `reports/tp_longwave_separability_20261130.md`
- `reports/tp_temporal_longwave_aggregate_20261130.md`
- `reports/tp_longwave_blind_20261130.md`
- `reports/tp_longwave_generalization_20261130.md`
- `reports/tp_observation_geometry_20261130.md`
- `reports/tp_geometry_sweep_20261202.md`

## 代码在哪里

- `sim/Assets/Sim2Wass/Scripts/`：Unity 相机、船体姿态、IMU 和数据导出。
- `sim/Assets/Sim2Wass/Editor/`：场景构建、批量导出和 smoke 测试。
- `viat/`：特征、ridge、训练/评估、盲测和误差解剖。
- `scripts/`：数据生成与批处理脚本。
- `tools/`：Unity 原始数据转 WASS/真值格式。
- `tests/`：完整 Python 测试。
- `configs/`：基准仿真参数。

## Git 中不包含什么

以下内容不进入 Git：

- 原始图像、浮标真值、`Z_meters.bin`、`gridded.nc`、标签和运行参数；
- `cache/` 下的图像 memmap、temporal/scale 特征和全部模型特征缓存；
- 训练检查点、日志、GUI 运行产物和临时输出；
- Unity 的 `Library/`、`Temp/`、`Obj/`、`Build/`、`Logs/` 等生成物；
- 外部数据盘上的所有数据集。
- `sim/Assets/Crest/`、`thirdparty/crest/` 等大体积上游渲染资源；
- `thirdparty/wass/`、`wass_*` 输出目录和编译后的二进制；
- `stripwass/build/`、`stripwass/install/` 等构建产物。

当前本机原始数据根目录：

```text
/media/lyh/新加卷/sim2wass_datasets
```

该目录约 167 GB。新克隆者不应把它纳入 Git，也不应无目标地全量扫描。
很多 `reports/*.csv` 只是从这些原始数据生成的轻量摘要，不能替代原始 run。

因此，当前远端 `main` 适合：

- 阅读研究目标、计划、报告和失败路线；
- 阅读 Python 分析代码、测试和 Unity 自定义脚本；
- 继续修改轻量源码和生成新的实验设计。

若要在新机器上真正启动 Unity 渲染，还需要从上游恢复 Crest 资源和依赖；
若要复现已有实验，还需要单独传输外部数据根目录。仅有干净 Git 仓库不能
直接重跑全部仿真和模型评估。

## 克隆后的最低检查

```bash
git clone https://github.com/wlihan/sim2wass-tp.git
cd sim2wass-tp
/home/lyh/miniconda3/envs/sim2wass/bin/python -m unittest discover -s tests -q
```

如果 Python 路径不同，使用自己的 Python 环境执行同一测试命令。需要原始
数据时，把数据根目录挂载到本机对应位置，或通过 `SIM2WASS_DATASET_ROOT`
指定新位置。

## 当前状态摘要

- T019：Unity 物理步 native IMU 已接入并审计通过。
- T020：native IMU 独立盲测为 `NATIVE_BLIND_PARTIAL`。
- T021：长周期误差来自表示/动态范围压缩，不是 native IMU 主因。
- T022：开发集 temporal 长波信号存在。
- T023：重复列拼接无效。
- T024：固定 24 维长波聚合在开发集有效。
- T025：独立盲测未通过。
- T026：开发增益未在盲测复现。
- T027：原 7.5 m、20° 几何存在长波孔径不足。
- T028：几何扫掠显示提高机位/降低俯角可覆盖 λ/2，但尚未筛选海天线、
  遮挡、纹理和运动模糊。

当前下一步是 T029：候选机位图像质量筛选。不要重复已经失败的模型路线，
也不要根据 blind 结果继续扫超参数。
