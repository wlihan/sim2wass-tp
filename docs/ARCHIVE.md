# 外部归档清单

归档日期：2026-12-11

归档根目录：

```text
/media/lyh/新加卷/sim2wass_archive_20261211
```

数据盘剩余空间约 3.3 GB，因此第二批只移了能容纳的历史输出。归档是
move，不是删除；需要恢复时按原路径移回。

## 已移走

| 原路径 | 归档路径 | 大小 |
|---|---|---:|
| `benchmark_outputs/` | `benchmark_outputs/` | 14 G |
| `analysis_v2/` | `analysis_v2/` | 189 M |
| `wass_full/` | `wass_full/` | 773 M |
| `wass_par/` | `wass_par/` | 767 M |
| `wass_rel/` | `wass_rel/` | 496 M |
| `wass_strip/` | `wass_strip/` | 767 M |
| `wass_strip1/` | `wass_strip1/` | 71 M |
| `wass_official/` | `wass_official/` | 110 M |
| `wass_run/` | `wass_run/` | 32 M |
| `runs/` | `runs/` | 710 M |
| `logs/` | `logs/` | 100 M |

## 恢复示例

```bash
mv /media/lyh/新加卷/sim2wass_archive_20261211/benchmark_outputs \
   /home/lyh/sim2wass/
```

其他目录同理。恢复前先确认目标路径不存在，避免覆盖。

## 暂未移动

以下目录仍留在仓库，原因是当前归档盘空间不足：

- `sweep/` 约 6.2 G：参数扫掠输出，历史材料
- `datasets/` 约 1.9 G：本地旧数据集副本，主数据根在外部
- `sim/` 约 1.6 G：项目源码和 Unity 工程，必须保留

如果需要彻底清空仓库，需要另一块至少有 8–10 G 空闲空间的外部归档盘。
