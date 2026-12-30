# 真实数据迁移契约（Tp 核心模型）

日期：2026-12-08

当前仓库与数据根均未发现真实船载数据；本文件定义交付和审计要求，
在数据到位前不修改冻结模型。

## 必需输入

每次记录一个完整的 `run` 目录：

1. `video/cam0.mp4` 或逐帧 PNG：1920×1080，时间戳列表；
2. 相机内参：fx/fy/cx/cy、畸变模型与系数、分辨率；
3. IMU：高频加速度/角速度、采样率、时间戳、机体坐标系说明；
4. 姿态/航向（若与 IMU 融合输出同源，需说明）；
5. 船速、航向、GPS/世界系轨迹（至少用于遭遇频率诊断）；
6. 波浪真值：浮标/波雷达的长记录谱与 Tp；同时保留其估计不确定度；
7. 标定文件：相机-IMU 外参、时间偏移、安装高度/俯角。

## 标签要求

- Tp 必须来自完整谱或足够长记录（建议 ≥20–30 min），
  不能把 90 s Welch 峰当唯一真值。
- 同时报告 `tp_buoy` 与不确定度；核心域 3–10 s 与扩展域分开。
- 记录海况组 id；同一波浪组的不同航速/航向不得跨训练/测试。

## 迁移审计顺序

1. **格式**：分辨率、帧率、时间戳单调性、IMU 覆盖；
2. **标定**：内参重投影误差、相机-IMU 外参、时间偏移；
3. **对齐**：视觉/IMU 时间偏差、平台运动相关性；
4. **特征分布**：与开发集逐特征 SMD、异常值、饱和/运动模糊；
5. **冻结推理**：直接加载 `tp_core_visual_imu_20261208.npz`，
   不重训；报告预测与真值的 MAE/Bias/CI；
6. **失效分析**：按 Hs、方向、船速、Tp 分层；记录与仿真的偏差。

## 迁移门槛

- 先完成 ≥10 个真实海况的格式/标定/对齐审计，不训练；
- 冻结模型在核心域的真实数据上报告 baseline，不因单批结果改模型；
- 只有确认域偏移来源后，才讨论少量微调；微调必须另立版本并重新做
  group-wise 外部验证。

## 已实现的接入与审计工具

模块：`viat/real_data_audit.py`。

它只加载冻结模型，不训练、不改 λ，输出：

- 格式、IMU、姿态、时间同步、长记录真值检查；
- 一次 90 s 冻结推理的 Tp；
- 与长记录参考 Tp 的误差（若真值可用）；
- 视觉 / IMU heave / IMU acc 相对训练均值的特征偏移（平均 |z|、
  最大 |z|、|z|>3 比例）；
- `GO` / `NO-GO` 和阻塞项。

### 目录约定

```text
run/
  manifest.json          # frame_count, dt_s, image_width/height,
                         # fx/fy/cx/cy, camera_imu_time_offset_s
  input/cam0/*.png       # 或 input/cam0.mp4
  metadata/imu.json      # samples: t, ax, ay, az, gx, gy, gz
  metadata/poses.json    # t_s, cam0_world 4x4, boat_pose
  truth/wave_truth.csv   # t_s,elevation_m（建议 ≥10 分钟）
```

### 命令

```bash
/home/lyh/miniconda3/envs/sim2wass/bin/python -m viat.real_data_audit \
  --run /path/to/real_run \
  --expected-size 1920x1080 \
  --min-truth-seconds 600 \
  --output-json reports/real_data_audit.json \
  --output-report reports/real_data_audit.md
```

当前没有真实数据，因此还没有真实精度结论。工具已用一条 Gate 3 仿真
run 转换成真实目录格式做过端到端 dry-run：检查全 PASS，冻结推理成功。
这个 dry-run 只验证工程链路，不代表真实数据精度。
