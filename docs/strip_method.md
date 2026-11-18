# 条带法实现与复现结果

复现对象：Yao et al., *An efficient three-dimensional ocean wave reconstruction method
based on adaptive strip-wise stereo matching*, Ocean Engineering 365 (2026) 127350。

代码：`stripwass/src/wass_stereo/AdaptiveStripStereo.{hpp,cpp}`

## 1. 与 WASS 的集成方式

论文的核心主张是"只替换匹配阶段，其余处理链保持不变"。对应到 WASS 源码，
匹配阶段就是 `sgbm_dense_stereo()` 这一个函数，调用点只有一处。

因此改动是：

1. 把 `sgbm_dense_stereo()` 尾部的后处理（膨胀 → 腐蚀 → 缩放回 ROI → 中值 →
   最大连通域 → 写 `env.disparity`）抽成独立的 `finalize_disparity()`；
2. 新增 `strip_wise_stereo()`，产出同样语义的 `disp_float`；
3. 调用点改为按 `STRIP_ENABLED` 二选一，两条路径共用 `finalize_disparity()`。

这样"立体匹配策略是唯一变量"这一实验设计在代码层面成立。

## 2. 实现要点

### Algorithm 1：行视差先验

全范围 SGBM 求 D0 → 逐行统计 μ(y)、σ(y)、r(y) → 取满足 `r ≥ rmin` 且 `σ ≤ σmax`
的最长连续区间 → 以有效像素数加权的最小二乘拟合 `d̂(y) = a + b·y`。

实测拟合质量 **R²fit = 0.997、RMSE = 0.74 px**，与论文报告的
R²fit > 0.998、RMSE 0.59–1.99 px 在同一水平。

### 分带与安全裕度

四种策略：uniform、equal-disparity（默认）、equal-cost、hybrid。
局部搜索区间按论文 Eq.7 的**不对称**方式扩展：下界 `d̂(top)/ks`、上界 `d̂(bot)·ks`。

### Algorithm 2：稀疏匹配与边界融合

降采样 s 后做条带级 SGBM，按 `(u,v,d) = (s·us, s·vs, s·ds)` 还原；
相邻条带重叠 ωov 用三次 Hermite 权重 `ωl(t)=3t²−2t³、ωu=1−ωl` 融合（Eq.12），
融合前过一致性-梯度条件（Eq.13），不满足时取梯度更小的一条（Eq.14）。

### 先验跨帧复用

论文强调先验是**一次性初始化、之后所有帧复用**。而 WASS 每帧启动一个独立进程，
先验无法只靠内存传递，因此落盘到 `<workdir>/../strip_prior.txt`（与 planes.txt 同级）。

### 条带并行

论文 3.2.1 节明确说条带间是并行执行的。实现上用 `std::thread` 显式并行，
**同时把 OpenCV 内部线程数压到 1**——否则 6 条带并发 × 每条带内部 OpenCV
自己的并行会严重超订（本机 28 核）。

融合阶段必须串行：相邻条带的扩展行范围互相重叠，并行写会竞争。

## 3. 实现中踩的三个坑

### 坑一：零填充宽度

原版稠密路径的填充宽度是 `numberOfDisparities`，因为它的 `minDisparity` 恒为 1，
恰好等于最大搜索视差。条带版的 `minDisparity` 是该带的绝对视差下界，
填充必须用 **`min_disp + num_disp`**，否则每带最左侧一段会去和零填充区匹配。

### 坑二：稀疏还原与形态学腐蚀冲突（最隐蔽）

论文的还原式给出的是**稀疏**样本（每隔 s 像素一个）。但 `finalize_disparity`
假设视差图是稠密的：它先缩放再**腐蚀**以剔除孤立点，稀疏图会被腐蚀几乎全部抹掉。

实测：`s=1` 时最大连通域 201 万 px，`s=2` 时骤降到 5 万 px。

修法：把每个采样值铺满它代表的 s×s 块。既保留"以 1/s 分辨率匹配"的计算收益，
又产出与后处理兼容的稠密图。

### 坑三：每帧重算先验会使加速比消失

最初每帧都跑一次全范围 SGBM 求先验，结果条带法（3.07 s）比稠密基线（2.79 s）还慢。
改为先验落盘复用后，后续帧降到 0.23 s。

## 4. 复现结果

32 帧序列，参数按论文 Table 3（N=6、ks=1.5、s=2、ωov=32、τ=3、γ=5、rmin=0.5、σmax=25），
图像 2208×1242，基线 2.0 m。

### 匹配阶段耗时

| 帧 | 稠密基线 | 条带并行 | 加速 |
| --- | --- | --- | --- |
| 1 | 2.812 s | 0.122 s | 23.1× |
| 5 | 2.776 s | 0.122 s | 22.8× |
| 15 | 2.768 s | 0.125 s | 22.2× |
| 31 | 2.835 s | 0.118 s | 24.1× |

先验初始化是一次性开销（约等于一次稠密匹配，2.8 s），之后所有帧受益——
与论文的 one-shot 设定一致。

### 重建精度（共同区间 15–35 m，统一到真值网格分辨率）

| | Hs | 与真值偏差 |
| --- | --- | --- |
| 真值（Crest 采样） | 1.975 m | — |
| 稠密基线（原版 WASS） | 1.953 m | 1.1% |
| 条带法（串行） | 1.921 m | 2.7% |
| **条带法（并行）** | **1.925 m** | **2.5%** |

**结论：匹配阶段约 23× 加速，重建精度仅从 1.1% 退化到 2.5%。**
论文报告 27.9× 平均加速、R²=0.967，量级一致。

## 5. 需要说明的两处偏差

1. **`σmax` 的绝对像素阈值不可直接移植**。论文的 `σmax = 25 px` 是按他们那套
   塔架数据的视差量级标定的；我们的几何视差范围是 126–602 px（大 3–5 倍），
   用 25 会把近场全部排除（实测有效行区间只剩顶部 237 行）。本次实验用 150。
   论文自己也写了这些参数"可针对具体部署配置进一步优化"。
   **建议后续按视差范围做归一化**，而不是硬编码绝对值。

2. **`min_disp` 的处理**：论文的 Algorithm 1 只输出 `{ystart, yend, dtop, dbot}`，
   没有涉及 SGBM 的 `minDisparity` 参数。我们的实现把每带的视差下界同时用作
   SGBM 的 `minDisparity`（这是让局部搜索真正变窄所必需的）。

## 6. 复现命令

```bash
# 在数据集 config 里打开条带法
cat >> datasets/paperb_run_000/config/stereo_config.txt <<'EOF'
STRIP_ENABLED=true
STRIP_SIGMA_MAX=150      # 按你的视差量级调整
EOF

# 跑整条序列
./scripts/run_wass_sequence.sh datasets/paperb_run_000 wass_par 32

# 网格化
python -m wassgridsurface <run>/output /tmp/gs --action setup --gridconfig <cfg> -b 2.0 -f 2 -Iw 2208 -Ih 1242
python -m wassgridsurface <run>/output /tmp/gs --action grid --gridsetup /tmp/gs/config.mat -f 2
```
