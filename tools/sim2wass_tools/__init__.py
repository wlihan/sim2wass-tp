"""sim2wass 数据集工具。

把 Unity/Crest 仿真导出的原始数据，转换成 WASS 能直接消费的格式：
  - config/*.xml      OpenCV FileStorage 格式的标定参数
  - truth/gridded.nc  与 wassgridsurface 完全一致的真值波面网格
  - truth/stats.json  波浪统计量
"""

__all__ = ["calib", "truth", "stats"]
