# 冻结模型清单

更新时间：2026-12-11

| 模型 | 用途 | 特征 | 外部结果 |
|---|---|---|---:|
| `tp_core_visual_imu_20261208` | 主线：视觉为主、IMU 辅助 | 546 视觉 + 34 heave + 34 acc = 614 | native 核心 0.816/1.055；tpval20 0.820/0.740 |
| `tp_vision_raw_20261211` | 无 IMU 的纯视觉基线 | 273 raw temporal | native 1.002；tpval20 1.372 |
| `tp_visual_hp_20261211` | WASS 高通支线 | 273 HP visual | native 1.168；tpval20 1.834；WASS ridge 差 3.55 |
| `tp_v2b_visual_imu_20261212` | Gate 4 候选：双模型 0.5/0.5 融合 | 视觉 546 + IMU 68 | native 0.695/0.867；tpval20 1.040/0.683 |

## 工件

- `models/tp_core_visual_imu_20261208.npz`
  - SHA256：`ec17e5384979e1dcd47fc1f08c9f7c541d67272d8ee5d040c081e15d3d95d246`
  - 主模型；WASS 没有 IMU，不能直接使用
- `models/tp_vision_raw_20261211.npz`
  - SHA256：`33e90d631ad9858503b91fd99b1c0c454dea7d559a00765ff2196e9eb660dfe4`
  - 无 IMU 纯视觉基线；WASS 直接迁移失败
- `models/tp_visual_hp_20261211.npz`
  - SHA256：`d61325c1a8f69c6caf4055c1c75b70c816249d2bb7dd630321ff693809392723`
  - 高通视觉支线；WASS ridge 仍不可用
- `models/tp_v2b_visual_imu_20261212.npz`
  - 门控候选：0.5 × 视觉 ridge + 0.5 × IMU ridge
  - 训练：114 开发组 + 12 个 Tp=10/11 定向组（seed 38001–38012）
  - Gate 3 只作诊断，尚未 Gate 4 验收
  - Gate 4：核心 MAE 0.801（FAIL）、8–10 s 0.966（PASS）、R²0.775（PASS）

## 选择规则

- 有 90 秒视频 + 原生 IMU/姿态：用 `tp_core_visual_imu_20261208`。
- Gate 4 候选：用 `tp_v2b_visual_imu_20261212`，只评估，不再调权重。
- 只有 90 秒视频：用 `tp_vision_raw_20261211`，但不要期待主线精度。
- WASS 固定平台：只能做支线 smoke test；当前结论是直接峰可用，学习模型不可用。

## 不要做

- 不改冻结模型的 λ、特征和窗口后仍声称是原模型；
- 不在 Gate 3 上调参；
- 不把 WASS 重建 `Z` 当作独立真值；
- 不把 WASS 支线结果写进主线验收。

## 相关文件

- [tp_core_freeze_20261208.json](../reports/tp_core_freeze_20261208.json)
- [tp_vision_raw_20261211.json](../reports/tp_vision_raw_20261211.json)
- [tp_visual_hp_20261211.json](../reports/tp_visual_hp_20261211.json)
