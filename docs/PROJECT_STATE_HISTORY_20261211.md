# Project State

更新时间：2026-11-20

## 当前目标

利用数字孪生单目视频为主、IMU/heave 为辅助输入，估计小型无人船的
**固有谱峰周期 Tp**。最终输出只保留 Tp；船速、方向和空间波长作为内部辅助量。

## 已冻结的决策

- 东海、南海核心开发域：Tp 3–10 s，Hs 0.3–3 m。
- 扩展仿真域：Tp 2–12 s，Hs 0.2–5 m。
- 当前只使用仿真数据，真实数据留到仿真验收通过后。
- 主评测采用完整波浪组留出；同一波浪组的不同船速/航向不得跨折。
- 主指标：MAE、RMSE、MAPE、R2、Bias，并报告误差≤0.5 s 和≤10%的比例。
- 暂定验收：MAE≤0.5 s、MAPE≤10%、R2≥0.80，并且明显优于 persistence。
- 当前不使用多任务共享头，不继续堆叠 ResNet 或视频大模型。
- 不直接用短窗 Welch 峰值替代整段 Tp 标签。
- 测试集必须包含完全未参与结构和超参数选择的独立波浪组。
- 当前研究阶段冻结船载相机机位为相对 `BoatProbes` 的 `CAMY=7.5 m`；
  `3/5/15 m` 仅作为可观测性诊断，不进入主训练候选集。
- 视觉输入是主方法，不能移除；IMU/heave 是正式辅助模态，用于长波可观测性、
  运动补偿和周期估计。
- 当前 hybrid 候选为 310 维 visual + 25 维 integrated-heave PSD +
  25 维 acceleration-equivalent PSD，ridge λ=30，30 秒窗口。
- 研究工作流改为单一主代理：不再启动 Planner/Reviewer 叶子代理，不再使用
  `review.md` 作为每个任务的质量门。

## 当前最佳结果

| 方法 | 数据 | Tp MAE | Tp R2 | 备注 |
|---|---|---:|---:|---|
| visual+integrated+acc，Unity 原生 IMU 独立盲测 | 114 训练组 / 16 个全新核心组 | **0.982 s** | **0.589** | 长周期 1.630 s；总体胜 visual/persistence，long 输 persistence 0.140 s |
| visual+integrated+acc，Unity 原生 IMU | 114 训练组 / 4 个已查看代表组 | **1.237 s diagnostic** | **0.595 diagnostic** | 长周期 1.425 s；优于 visual/persistence，但 long 比 true 上界多 0.264 s |
| visual+integrated+acc IMU, blind tpblind2 | 114 训练组 / 16 个全新 seed 组 | **0.800 s** | **0.692** | 长周期 0.938 s；六项预注册检查全部通过 |
| visual+integrated+acc IMU candidate, 30 s | 114 训练组 / 19 已查看 tpblind | **0.812 s diagnostic** | **0.604 diagnostic** | 长周期 1.190 s，过 persistence 1.212 s；尚需全新 blind |
| visual+heave ridge candidate, 30 s | 114 训练组 / 19 新 seed 测试组 | **0.759 s external** | **0.654 external** | 纯视觉为 0.993 s / 0.367；需辅助 IMU，绝对精度未达验收 |
| temporal+scale ridge, 30 s（4 套分层外部划分） | 91 训练组 / 23 测试组 | **0.639 s** | **0.630** | 当前最佳泛化配置；优于 persistence 0.816 s |
| temporal spectral ridge, 30 s（4 套分层外部划分） | 同上 | 0.648 s | 0.595 | 原基线 |
| temporal spectral ridge, 25 s（4 套分层外部划分） | 同上 | 0.702 s | 0.542 | 原基线 |
| temporal spectral ridge | 23 runs / 11 groups | 0.551 s | 0.843 | 早期开发结果；覆盖较窄，偏乐观 |
| persistence | 同上 | 0.684 s | 0.692 | 强基线 |
| ViAt tp_only | 同上 | 0.956 s | 0.534 | 未超过 persistence |
| ViAt + frequency gate | 同上 | 1.025 s | 0.392 | 暂不采用 |
| soft distribution MLP EMD | 同上 | 0.809 s | 0.694 | 暂不采用 |

## 当前主要问题

1. 已有 119 个核心域独立组，但短、长周期仍存在明显动态范围压缩。
2. 短窗浮标谱峰与整段标签不一致；直接构造窗口标签不可靠。
3. 图像中的 Tp 信号已由置换检验确认，但高维 temporal ridge 尚未通过
   多套 Tp×Hs 分层外部划分的验收阈值。
4. 船载相机的世界系稳定和遭遇频率修正尚未真正进入模型。
5. 全量文件审计找到 112 个波浪组，其中 95 个位于 3–10 s、Hs 0.3–3 m
   核心域。

2026-11-11 已完成覆盖补采，数据更新为 186 个 run、143 个波浪组，其中
119 个位于核心域；包含 8 个 Tp 3–4 s、12 个 Tp 8–10 s 和 2 个零速锚泊组。

## 2026-11-11 数据量诊断

固定 18 个按 Tp×Hs 二维分层的独立外部组后，temporal ridge 的学习曲线为：

| 训练独立组 | Tp MAE | MAPE | R2 | Bias | persistence MAE |
|---:|---:|---:|---:|---:|---:|
| 10 | 0.729 s | 11.2% | 0.152 | -0.230 s | 1.112 s |
| 20 | 0.647 s | 10.0% | 0.307 | -0.183 s | 0.972 s |
| 40 | 0.530 s | 8.0% | 0.449 | -0.224 s | 0.842 s |
| 60 | 0.513 s | 7.5% | 0.474 | -0.276 s | 0.760 s |
| 72 | 0.486 s | 7.1% | 0.511 | -0.273 s | 0.767 s |

增加独立组数量明显改善性能，数据量是此前的主要限制。72 个训练组虽已略优于
0.5 s，但仍未达到 R2>=0.80 和内部目标 0.4 s；留出 Tp>=7.5 s 的 MAE 为
1.735 s，长周期低估仍是主要剩余问题。该 18 组外部集已用于诊断，后续模型必须
重新建立未触碰测试集。

加入短/长周期和高 Hs 覆盖后，用 4 套不同的 Tp×Hs 分层外部划分复评，91 个
训练组的平均结果为：MAE 0.702 s、MAPE 12.1%、R2 0.542、Bias +0.004 s，
persistence 为 0.816 s。模型仍优于 persistence，但未达到验收要求。

残余误差表现为周期动态范围压缩：约 3–5 s 被高估，约 8 s 附近被低估。
Tp 分箱加权 ridge 未改善，同一评测从 MAE 0.530 s 退化到 0.579 s。

显式米制空间谱特征已实现并测试：初版近场 37 维 scale-only MAE 为 0.897 s。
修正图像缩放/重采样并纳入远景后，temporal+scale 在同一划分上为 0.601 s，
四划分平均为 0.639 s，均优于 temporal。当前可见水面仍不足覆盖 8–10 s
对应的约 100–156 m 深水波长。

训练组 OOF 保序方差校准把四划分平均 MAE 从 0.702 s 降到 0.680 s、MAPE
从 12.1% 降到 11.3%、R2 从 0.542 升到 0.582；但存在单划分退化，且长周期
仍低估，暂仅保留为可选后处理。

短/中/长周期分组专家在同一外部划分上 MAE 0.954 s，明显差于全局 ridge
0.668 s，说明当前特征无法可靠预测周期带，不继续该路线。

时间窗口复评表明 30 s 在四划分平均 MAE/R2 上最优（0.648 s / 0.595），
40 s 的 ≤0.5 s 命中率略高但整体误差更大，60 s 退化。当前最佳窗口改为 30 s。

扩展 ridge 正则网格到 λ=3000 没有改善，四划分平均 MAE 反而约 0.674 s；
保留原 λ≤30 网格。

空间尺度分支修正图像缩放/重采样并包含远景后，temporal+scale 在四划分上的
平均 MAE 为 0.639 s、R2 0.630，优于纯 temporal 的 0.648 s / 0.595；
长周期仍低估约 2 s。

相机高度匹配实验（3/5/7.5/15 m）显示 7.5 m 是当前折中：6 组 temporal 留组
MAE 分别为 1.190/1.177/0.823/1.090 s。15 m 改善长波空间尺度但损害短周期，
且仍不能解决 8–10 s。机位实验数据作为诊断集，不进入主训练。

已实现移动平台三维空时谱与色散反演原型。7 个代表组的短周期可恢复到 3.15 s，
但长周期仍压缩到 4.4–4.9 s；修正重采样后 temporal+dispersion 在同一划分上为 0.656 s，
没有超过纯 temporal 的 0.648 s。直接融合暂不采用。

修正空间重采样后，局部波数候选与相位跟踪在 4 套划分上平均 MAE 为
0.642 s，优于纯 temporal 的 0.648 s，但不及 temporal+scale 的 0.639 s。
三支路融合 MAE 仍为 0.639 s，且命中率下降，因此不采用。

2026-11-18 scale 子组消融（生产侧复核，等待独立签收）：

- no-direction 四套平均 MAE 为 0.631 s，radial+peak 为 0.633 s，full scale
  为 0.639 s；
- 但 no-direction 的 `Tp>=7 s` MAE 从 full 的 1.422 s 退化到 1.434 s，
  radial+peak 退化到 1.445 s；
- 没有简化子组同时满足总体改善、最差 split 不退化超过 0.02 s、长周期不退化；
- 因此暂不替换 canonical temporal+scale，下一步转向多帧世界系空间孔径实验。

2026-11-18 多帧空间孔径几何可行性（生产侧复核）：

- 7.5 m 机位仅统计距离相机 30 m 内、地面采样优于 λ/8 的有效点；
- 单帧保守有效孔径中位数约 16.2 m；
- 29 帧/14 s 拼接只提高到约 20.0 m；
- 11 个 `Tp>=7 s` 组在 1/3/5/9/15/29 帧所有 burst 上达到 λ/2 的比例均为 0%；
- 普通强度图 world-plane mosaic 停止，不进入图像特征阶段。

2026-11-18 temporal 子组消融（生产侧复核）：

- 保留 273 维时平均 MAE 0.648 s、长周期 MAE 1.616 s；
- 去掉 peak/centroid/entropy/band-power 均使总体或长周期退化；
- 单独任一统计块或频带都明显退化；
- 没有简化 temporal 子集通过晋级门槛。问题不是单个特征块缺失，继续同类搜索
  收益很低。

2026-11-18 低容量非线性模型比较（生产侧复核）：

- 固定 310 维 temporal+scale 特征，四套平均结果：

| 模型 | MAE | R2 | Tp>=7 s MAE |
|---|---:|---:|---:|
| ridge | 0.639 s | 0.630 | 1.422 s |
| RBF kernel ridge | **0.597 s** | **0.653** | **1.389 s** |
| HistGradientBoosting | 0.630 s | 0.596 | 1.591 s |
| ExtraTrees | 0.651 s | 0.582 | 1.604 s |

- RBF kernel 通过预注册平均门槛，但配对组 bootstrap 全组和长周期 CI 均跨零，
  且 ≤0.5 s 命中率从 52.2% 降至 48.9%。
- RBF kernel 只能作为独立验证候选；现有四套开发集不能用于继续调 kernel 参数。

2026-11-18 独立波浪组外部验证：

- 新生成 41 个 run：21 个 PITCH=32° 视角诊断组，20 个 PITCH=20° 同视角组。
- 同视角 tpval20 中 18 组位于核心域，9 组 `Tp>=7.5 s`。
- 开发集冻结模型验证结果：

| 模型 | MAE | R2 | Tp>=7.5 s MAE |
|---|---:|---:|---:|
| ridge | 1.335 s | 0.307 | 1.927 s |
| RBF kernel | **1.159 s** | **0.481** | 1.624 s |
| persistence | 1.300 s | 0.002 | **1.173 s** |

- Kernel 相对 ridge 有显著改善（配对均值 `+0.176 s`，CI `[+0.056,+0.304]`），
  但绝对性能远低于验收目标，且长周期不如 persistence。
- 特征域检查发现 7.1% 特征 `|SMD|>0.5`，验证组到训练组最近邻距离是
  development LOO 的 `1.58x`；验证集 Tp 标准化均值差为 `+0.90`，因此该原始
  距离受偏长 Tp 分布混杂。限制到 `|dTp|<=0.5 s`、`|dHs|<=0.5 m` 后，18/18
  组仍有匹配候选，但条件最近邻距离比值仍有 `1.72x`。
- RBF kernel 不能晋级。下一阶段先定位训练集与当前仿真版本的特征域差异，
  不再继续调 ridge/kernel。现有证据不能把残余差异直接归因于仿真版本；
  需要复用开发集参数在当前构建上重录，分离版本与波浪种子效应。

2026-11-18 同种子仿真版本重录（生产侧复核，独立签收未完成）：

- 对 12 个冻结开发组复制源 `params.json` 的全部 34 个 `SIM2WASS_*` 参数，
  仅改变 run/group 身份，在当前构建上重录 180 帧。
- 12/12 配对的全部 2160 帧 SHA-256、浮标时程、完整谱标签、
  temporal 273 维与 scale 37 维特征、冻结 ridge 预测均逐位一致。
- 最大 Tp/Hs 标签差、310 维特征差和 ridge 预测差均为 0。
- 覆盖范围：Tp 3.00–9.62 s、Hs 0.50–2.85 m、0/±60°、0/0.5 m/s。
- 结论为 `SEED_GENERALIZATION_DOMINANT`：在已覆盖范围内，tpval20 的误差
  不能归因于当前仿真构建变化；剩余落差指向新波浪实现上的泛化、训练覆盖和
  谱形变化敏感性。
- `configs/sim.env` 的默认俯角已从诊断值 32° 修回主域 20°，避免直接运行
  `run_sim.sh` 时产生未标记的视角偏移。
- 数据限制：114 个核心开发组中只有 24 个在 `params.json` 保存了原始 seed；
  其余 90 组只能依赖组名/显式 group 保守分组。已知 seed 的组没有重复，但
  无法仅凭 seed 对全部旧组完成实现级独立性审计。
- T007 的两次 Reviewer 均无效：第一次生成嵌套代理，第二次未执行任务；因此
  状态为 `REVIEW_UNVERIFIED`，上述零差异结果不标记为正式 PASS。

2026-11-18 独立训练组数量学习曲线（生产侧复核，独立签收未完成）：

- 固定 canonical ridge（λ=30）、固定 310 维 temporal+scale 和固定 tpval20
  18 组测试集，只改变训练组数量。
- 训练规模为 12/24/36/48/60/72/84/96/114 组；小规模按 Tp×Hs 三分位分层，
  每规模 40 次确定性重复。
- N=114 指标复现 T006，最大绝对数值差 `9.72e-07`。
- 平均 MAE 从 12 组 `1.600 s` 降至 72 组 `1.345 s`，随后进入平台：
  84 组 `1.332 s`、96 组 `1.331 s`、114 组 `1.335 s`。
- 72→114 总体 MAE 仅改善 `0.0101 s`；`Tp>=7.5 s` 仅改善 `0.0147 s`。
  96→114 总体 MAE 反而变差 `0.0040 s`。
- 判定 `PLATEAU_OR_STRUCTURE`：当前瓶颈不再是“继续增加同域独立组”这一项。
  不应盲目扩大数据规模；应优先改善谱表征、长波可观测性或数据覆盖结构。
- tpval20 已在前序任务使用，本轮曲线是复用测试集的诊断，不是新的盲测。
- T008 的两次 Reviewer 调度均未执行有效核查，状态为 `REVIEW_UNVERIFIED`；
  上述曲线只能作为生产侧决策证据，不能标记为正式 PASS。

2026-11-18 组间等总权重 ridge（生产侧复核，独立签收未完成）：

- 开发集每组长并不一致：30 组 4 窗、12 组 5 窗、72 组 8 窗；window-equal
  ridge 使 300 帧组的训练权重最多为 180 帧组的两倍。
- 固定 λ=30，只把每个窗口权重设为 `1 / 该组窗口数`，然后重训。
- 四套冻结开发平均 MAE 从 `0.6392` 变为 `0.6467 s`；最差单套退化
  `0.0264 s`，且 split 20261113 的 ≤0.5 s 命中率从 56.5% 降到 39.1%。
- tpval20 overall MAE 从 `1.3349` 改善到 `1.3030 s`，
  `Tp>=7.5 s` 从 `1.9272` 改善到 `1.8024 s`；但组 bootstrap CI
  `[-0.0306,+0.0923]` 跨零，12/18 组获胜。
- 判定 `EXTERNAL_ONLY`，不替换 canonical ridge，也不把组权重修正作为后续
  搜索空间。
- T009 Reviewer 未执行任务；状态为 `REVIEW_UNVERIFIED`，该负结果只能作为
  生产侧决策证据。

2026-11-18 长波信息充分性审计（生产侧复核，独立签收未完成）：

- 汇总 development 10 个和 tpval20 9 个 `Tp>=7.5 s` 唯一组。
- 19/19 组的有效单帧几何孔径都小于 λ/2；`aperture/λ½` 仅为
  0.205–0.367。
- 30 s 窗口内周期数中位数为 `3.50`，所以“窗口短于 3 个周期”不能解释
  当前长周期误差。
- Development 长周期 MAE/Bias 为 `1.444/-1.444 s`，tpval20 为
  `1.927/-1.927 s`；两组均为 100% 低估。
- 物理 Tp/Hs 匹配后的特征距离与绝对误差 `rho=+0.186`，CI
  `[-0.302,+0.629]`，未通过预注册特征规则。
- roll/pitch/heave/水平速度在合并长周期组上均未通过运动规则。外部长周期
  pitch 有负相关，但开发组方向不一致，不视为稳定复现。
- 判定 `SPATIAL_OBSERVABILITY`：当前 7.5 m、20° 相机在单帧中无法容纳
  7.5–10 s 深水波的半波长。空间尺度分支不能可靠解析该波段，不应继续在
  现有单帧 scale 特征上搜索。
- 该结论不等同于“周期完全不可观测”：30 s 时间序列仍有 3–4 个周期，
  下一步应验证低频时间谱是否存在可恢复信息。
- T010 Reviewer 误调用 `wait_agent` 等待自身，已被中断并判为角色违规；
  状态为 `REVIEW_UNVERIFIED`，本结论只能作为生产侧研究约束。

2026-11-18 长周期低频 oracle 信号（生产侧复核，独立签收未完成）：

- 对 T010 的 19 个长周期组，固定 192 px 底部 3×3 ROI 和同步 heave 时序。
- 在 `0.08–0.40 Hz` Welch 频带中评价真实 `1/Tp` 的 oracle 百分位和局部
  log contrast；truth 只用于评价，不参与 ROI/参数选择。
- Image 真实频率百分位中位数 `0.400`，CI `[0.300,0.500]`；局部 contrast
  `-0.068`，未通过图像信号门槛。
- Heave 百分位中位数 `0.950`，CI `[0.900,0.950]`；局部 contrast
  `+0.785`，通过平台信号门槛。
- 判定 `PLATFORM_SIGNAL_ONLY`：简单固定 ROI 亮度时序没有稳定长周期，而
  船体垂荡包含强周期信号。
- 这不等同于所有视觉特征都失败；它说明长波不能靠低分辨率全局亮度均值恢复，
  应先量化 heave 频谱上界，再决定视觉-惯导融合或改变成像几何。
- T011 Reviewer 再次发生角色违规并调用 `wait_agent`，已被中断；状态为
  `REVIEW_UNVERIFIED`，结果只能作为生产侧研究证据。

2026-11-18 Heave 频谱上界与视觉融合（生产侧候选，独立签收未完成）：

- 构建与 310 维图像 cache 完全对齐的 25 维 30 秒 heave PSD 特征。
- 固定 ridge λ=30，比较 visual、heave-only、visual+heave。
- 四套冻结开发平均 MAE：visual `0.6392`、heave `0.6186`、
  visual+heave `0.5324 s`；fusion 在每一套 split 都优于 visual。
- tpval20 总体 MAE：visual `1.3349`、heave `1.3049`、fusion `1.0619 s`。
- tpval20 `Tp>=7.5 s` MAE：visual `1.9272`、heave `1.9731`、
  fusion `1.3577 s`。
- Fusion 相对 visual 的 group bootstrap 为 `+0.2730 s`，CI
  `[+0.0434,+0.4978]` 不跨零，12/18 组获胜。
- 判定 `HEAVE_HELPS_VISUAL`：heave 单独并不解决长周期，但与视觉互补明显。
- 该结果仍使用已看过的 tpval20，不能直接晋级；下一步必须用全新 seed 批冻结验证。

2026-11-18 全新 seed 批冻结融合验证（生产侧通过，独立签收未完成）：

- 生成 `tpblind_20261118_180000`：20 个新 seed run，19 个核心组、9 个
  `Tp>=7.5 s` 组；新批未进入训练或 T012 参数选择。
- 固定 visual 310 维、heave 25 维、fusion 335 维和 λ=30。
- 新批 overall MAE：visual `0.9926`、heave `1.1271`、
  visual+heave `0.7587 s`。
- 新批 `Tp>=7.5 s` MAE：visual `1.5280`、heave `1.6965`、
  visual+heave `1.1195 s`。
- Fusion 相对 visual bootstrap `+0.2340 s`，CI `[+0.0633,+0.4191]`；
  fusion 在 13/19 组获胜。
- 新批 persistence overall/long MAE 为 `1.3958/1.2120 s`；fusion 分别改善
  `0.6371/0.0925 s`。但长周期 ≤0.5 s 命中率 fusion 33.3%、persistence
  44.4%，所以长周期优势还不是全面超越。
- 预注册条件全部通过，verdict 为 `FUSION_EXTERNALLY_SUPPORTED`。
- 绝对精度仍未达到项目验收线：fusion `MAE=0.759 s`、长周期 `1.120 s`。
  当前结果支持“视觉+IMU 辅助”候选，而不是纯视觉验收通过。

2026-11-18 25 秒因果窗验证（生产侧完成，独立签收未完成）：

- 构建 T50 temporal/scale_v2 与 50 帧 heave 特征，固定 λ=30。
- 四套开发平均 MAE：visual25 `0.6787`、heave25 `0.6945`、
  fusion25 `0.5656 s`。
- tpblind 诊断 overall MAE：visual25 `1.1194`、fusion25 `0.8162`。
- tpblind 长周期 MAE：visual25 `1.7507`、fusion25 `1.3702 s`。
- 相对 30 秒 fusion：overall 退化 `0.0575 s`，长周期退化 `0.2507 s`。
- 25 秒 fusion 总体显著优于 persistence，但长周期比 persistence
  `1.2120 s` 更差。
- 判定 `CAUSAL_25S_NOT_SUPPORTED`：总体精度可接受，但长波损失超过预注册上限。
  精度优先时保留 30 秒 fusion；25 秒若作为硬约束，需要新的长波表征。

2026-11-18 IMU 鲁棒性（生产侧完成，独立签收未完成）：

- 使用 clean-trained 30 秒 visual+heave 模型，仅腐化 tpblind heave。
- `IMU_ROBUST`：typical（+5% 增益、1 cm 噪声、0.5 s 延迟、5% 丢帧）
  的 overall/long 退化仅 `0.0018/0.0049 s`。
- severe（+10% 增益、3 cm 噪声、1 s 延迟、10% 丢帧、2 cm 漂移）
  overall `0.7712 s`、long `1.1081 s`，仍优于 visual `0.9926/1.5280 s`
  和 persistence `1.3958/1.2120 s`。
- 单因素 ±10% 增益、5 cm 噪声、1 s 延迟、10% 丢帧和 2 cm 漂移均未造成
  超过 `0.05 s` 的总体或长周期退化。
- 该测试是“真值 heave 后加扰动”，尚不覆盖真实 IMU 加速度积分和姿态解算。

2026-11-18 完整 IMU 到 heave 链路（生产侧完成，独立签收未完成）：

- 从仿真世界位置生成三轴比力，从 roll/pitch/yaw 差分生成陀螺。
- 加入 MEMS bias/noise/random walk，使用陀螺积分与加速度计互补滤波估计姿态；
  重力补偿后以 0.05 Hz 高通和频域二次积分恢复 heave。
- Realistic IMU fusion 在 tpblind 上 overall/long 为 `0.8438/1.2280 s`。
- 相对 T013 true-heave 上界 `0.7587/1.1195 s`，退化
  `0.0852/0.1085 s`，满足预注册链路退化门槛。
- 明显优于 visual `0.9926/1.5280 s`，但长周期略差于 persistence
  `1.2120 s`。
- 重建 heave 窗口波形中位相关 `0.867`、幅度比 `1.024`；roll/pitch
  中位误差 `0.0162/0.0131 rad`。
- 判定 `IMU_CHAIN_PARTIAL`：链路基本可用，但尚未全面超过强基线。

2026-11-18 加速度等效谱与积分 heave 联合（生产侧完成，独立签收未完成）：

- 从同一 realistic IMU vertical acceleration PSD 按 `1/ω⁴` 直接构造
  heave-equivalent 25 维谱特征，避免时域反变换和积分边缘误差。
- tpblind overall MAE：integrated `0.8438`、acc-only `0.8271`、
  combined `0.8117 s`。
- tpblind 长周期 MAE：integrated `1.2280`、acc-only `1.2285`、
  combined `1.1902 s`。
- Combined 相对 integrated：overall 改善 `0.0321 s`、long 改善 `0.0379 s`；
  已略优于 persistence 长周期 `1.2120 s`。
- Acc-only 对总体有效，但没有解决长周期；联合特征才通过预注册。
- 判定 `ACCEL_PLUS_INTEGRATION_SUPPORTED`，但仍需新 seed 盲测。

2026-11-18 T018 全新 seed hybrid 盲测（single-agent 流程）：

- 生成 `tpblind2_20261118_200000`：20 个新 seed，16 个核心组、7 个
  `Tp>=7.5 s` 组；新批未进入训练或 T017 参数选择。
- combined overall/long MAE：`0.7996/0.9382 s`。
- visual：`1.0648/1.4118 s`。
- persistence：`1.5684/1.4638 s`。
- true-heave 上界：`0.7816/0.8392 s`。
- combined 相对 true 上界 overall 退化 `0.0180 s`、long 退化 `0.0990 s`。
- 预注册六项检查全部通过，verdict：`HYBRID_BLIND_SUPPORTED`。
- 绝对精度仍未达到项目验收线（MAE>0.5 s、MAPE 14.0%、R2 0.692）。

2026-11-20 T019 Unity 原生高频 IMU 链路（single-agent 流程）：

- 在每个 Unity `FixedUpdate` 导出约 50 Hz 机体系比力和角速度，写入
  `metadata/imu.json`；同步姿态四元数保留在 2 Hz `poses.json`，逐帧 IMU
  继续作为轻量同步索引。
- 修正 Unity 船体轴约定：`x` 为纵摇轴、`z` 为横摇轴；高频姿态滤波使用
  `gyro.x → pitch`、`gyro.z → roll`，并在降采样到 2 Hz 前做 0.5 秒区间均值，
  避免 50 Hz 运动混叠。
- 60 帧 smoke `imu_native_hr_smoke_v2_20261120`：2476 个有效时间戳、约
  `50 Hz`、重力模长中位 `9.843 m/s²`、陀螺积分对姿态四元数误差中位
  `1.142°`，`NATIVE_IMU_PASS`。
- 生成 4 个已查看代表组的 native 诊断批，覆盖 Tp
  `3.91/4.60/8.13/9.05 s`；四组 IMU 审计全部通过。
- Native 重建 heave 分窗波形相关中位 `0.865`、幅度比中位 `0.884`；
  native 与真实船体 heave 的峰值周期中位完全一致。
- 冻结 T018 ridge 模型：visual `1.807/1.984 s`（overall/long），
  integrated `1.297/1.458 s`，combined `1.237/1.425 s`，
  persistence `2.547/2.228 s`，true-heave 上界 `1.200/1.161 s`。
- combined 优于 visual 和 persistence，但 long 比 true-heave 上界多
  `0.264 s`，超过 `0.20 s` 门槛；verdict：`NATIVE_DIAG_PARTIAL`。
- 旧 tpblind2 在无 `imu.json` 时自动回退到原 pose 诊断链；summary、split、
  external CSV 与 T018 原件逐字节一致。
- 完整测试 `95/95` 通过。该 4 组诊断复用已查看 seed，不是新盲测。

2026-11-20 T020 独立 native 盲测：

- 生成 seed `33001–33018`：18 个可用 run，16 个核心组；其中 6 个
  `Tp>=7.5 s`，覆盖 `8.06–9.70 s`。
- 先按标签覆盖补采 4 个长周期候选，补采发生在模型运行之前；其中 3 个最终
  达到长周期门槛。
- 16/16 核心组通过 native IMU 审计；采样率中位 `50.00 Hz`，重力模长
  `9.782–9.882 m/s²`，姿态积分误差中位 `1.135°`。
- Native heave 波形相关中位 `0.863`，幅度比中位 `0.899`。
- overall MAE：visual `1.175`、true-heave `0.951`、integrated `0.986`、
  combined `0.982`、persistence `1.529 s`。
- long MAE：visual `1.953`、true-heave `1.506`、integrated `1.636`、
  combined `1.630`、persistence `1.489 s`。
- combined 逐组优于 visual `8/16`、优于 persistence `12/16`。
- combined overall 优于 visual 和 persistence；long 优于 visual、比 true
  上界高 `0.124 s`（容差内），但比 persistence 差 `0.140 s`。
- Verdict：`NATIVE_BLIND_PARTIAL`。原生 IMU 数据链有效，但长周期相对
  persistence 的稳健性尚未通过。
- 完整逐组预测、指标与报告已保存；未根据本批结果修改模型或处理参数。
- 当前完整测试 `122/122` 通过。

2026-11-20 T021 T020 误差解剖（仅读取已保存预测）：

- Tp 分档 combined MAE/Bias：
  `[3,6)` 为 `0.707/+0.707 s`，`[6,8)` 为 `0.425/-0.096 s`，
  `[8,10)` 为 `1.630/-1.630 s`。
- `[8,10)` 的 true-heave fusion 仍有 MAE/Bias `1.506/-1.506 s`，
  与 native combined 接近；native IMU 采样和姿态积分不是主因。
- 同束 pose-derived 对照：combined overall/long `1.021/1.574 s`；
  native 为 `0.982/1.630 s`。native 总体略好、long 配对退化约
  `0.056 s`，但 both 的 95% CI 均跨零。
- combined 与 persistence 的长周期差为 `-0.140 s`（combined 更差），
  但 group bootstrap 95% CI `[-1.175,+0.745] s` 跨零；逐组 combined
  赢 4/6。小样本下该差距方向不稳定。
- `|combined error|` 与 Tp 的 Spearman 相关为 `+0.547`，长周期误差随 Tp
  增大更明显；本批所有船速均为 `0.5 m/s`，不能分离船速效应。
- 证据支持的唯一方向是长周期动态范围压缩与 30 秒窗口可辨识性；不再从
  IMU、姿态滤波或更复杂 ResNet 入手。

2026-11-30 T022 开发集长波可分性审计：

- 提交 T019–T021 快照：`1176d0e`，标签
  `snapshot/t019-t021-20261130`。
- 只读 114 个开发集独立组，不读取 blind 数据，不训练模型。
- 候选长波描述符 156 个，来自 temporal 峰周期、质心周期以及
  `6–9 s`、`>=9 s` 频带功率。
- 候选族最大 |Pearson| `0.521`，置换检验 p=`0.0005`；
  最佳单特征 `temporal_centroid_ch35`，95% CI `[0.397,0.632]`。
- 长周期子集最强特征 `temporal_band_6-9s_ch16`，long r `0.798`，
  overall r `0.361`；存在可继续研究的低维视觉长波信号。
- true-heave peak period 正对照 r `0.791`；scale log peak lambda 仅
  `0.322`，确认近场空间尺度不是长波主信号。
- Verdict：`LONGWAVE_VISUAL_SIGNAL_PRESENT`。

2026-11-30 T023 低维 temporal 长波表征开发集验证：

- 对每套开发划分只用训练组，从 T022 的 156 个候选中筛出 8 个
  去冗余 temporal 特征；ridge λ=30，未读取 blind。
- visual 平均 overall/long MAE：`0.6392/1.4544 s`。
- lowwave-only：`0.9220/2.3135 s`。
- visual+lowwave：`0.6398/1.4585 s`。
- persistence：`0.8161/1.0096 s`。
- visual+lowwave 平均 overall/long 变化为
  `-0.0006/-0.0041 s`，最差 split 退化 `0.0022 s`。
- Verdict：`LONGWAVE_DEV_NOT_SUPPORTED`。T022 的相关信号没有通过简单的
  “训练组内选 8 特征再拼到 310 维 visual”转换成开发集增益。
- 不继续扫描 K、λ、阈值或将该配置带入 blind；下一轮先审查负结果是否来自
  表征方式缺乏互补性。
- 高推理审查结论：选出的 8 个特征本来就是 visual 310 的列，拼接只是给
  ridge 重新加权；每套 split 又按整体 |r| 选择，导致 `ch15/16/17/18`
  等长周期强相关但整体 r 偏低的候选没有被选中。该负结果主要否定了当前
  拼接机制，不否定 T022 的长波统计信号。

2026-11-30 T024 固定聚合 temporal 长波表征：

- 从 temporal 特征固定构造 24 维非重复长波描述符：3x3 ROI 的
  `6–9 s`/`>=9 s` 长波占比 logit、全局长波占比、峰周期和质心周期的
  均值/标准差。
- 四套开发划分固定，ridge λ=30，不做标签驱动筛选，未读取 blind。
- visual 平均 overall/long MAE：`0.6392/1.4544 s`。
- visual+longwave24：`0.6141/1.3913 s`。
- 平均改善：overall `0.0251 s`、long `0.0631 s`；四个 split 的
  overall 均改善，没有负向 split。
- Verdict：`LONGWAVE_DEV_SUPPORTED`。
- 该结果只是开发集门槛，不是 blind 验收。

2026-11-30 T025 固定长波聚合独立盲测：

- 新建 seed `34001–34018`：18 个 run、17 个核心组、7 个
  `Tp>=7.5 s` 组；18/18 native IMU 审计通过。
- T024 的 24 维特征、ridge λ=30 和 30 秒窗口在盲测前冻结。
- visual overall/long MAE：`1.0243/1.4092 s`。
- visual+longwave24：`1.0144/1.3701 s`。
- persistence：`1.1002/0.9819 s`。
- overall/long gain 仅 `+0.0099/+0.0392 s`，低于预注册
  `0.02/0.05 s` 门槛。
- group bootstrap overall/long CI 均跨零；长周期仍明显差于 persistence。
- Verdict：`LONGWAVE_BLIND_NOT_SUPPORTED`。T024 的开发集优势没有在
  独立数据上复现到可用幅度。
- 不根据本批结果修改 24 维特征、λ、窗口或 IMU 链。

2026-11-30 T026 开发集/盲测增益比较：

- 只读取 T024 开发集和 T025 盲测的逐组预测；开发集按组去重。
- 开发集平均增益 `+0.0239 s`，盲测 `+0.0099 s`，两者胜率均为
  `64.7%`。
- `Tp 3–6 s` 盲测分档增益 `-0.0390 s`，`Hs 1.5–3 m` 仅 1 组且退化
  `-0.2906 s`；正增益主要来自 `6–10 s` 和 `Hs 1–1.5 m`。
- Verdict：`DEV_GAIN_NOT_REPLICATED`。低维 temporal 长波聚合的增益
  不稳定，不应继续扩展为 blind 候选。
- 停止该 temporal 表征路线；下一项转向观测几何、机位或数据定义，而不是
  继续调模型。

2026-11-30 T027 观测几何与数据定义可行性：

- 对 T025 的 17 个核心组、7 个长周期组重新计算保守几何孔径：
  只保留 30 m 内且采样优于 λ/8 的有效点。
- 长周期组达到 λ/2 的组数：`0/7`；单帧孔径/半波长中位数 `0.301`。
- 单帧有效孔径约 `16.1–16.6 m`，而 8–10 s 深水波长约
  `110–156 m`，半波长约 `55–78 m`。
- 30 秒窗口周期数最小 `3.35`，时间维度不是当前主瓶颈。
- Verdict：`GEOMETRY_LIMITED`。当前机位和俯角的稳定空间视场不足以
  分辨长波。
- 下一项 T028 只做预注册几何数据扫掠，不训练模型。

2026-12-02 T028 机位/俯角几何扫掠：

- 同一 Tp9 海况、零航速，9 组组合：10/12/15 m 机位 × 10/15/20° 俯角。
- 几何口径使用最大采样距离 150 m，仍要求地面采样优于 λ/8。
- 9/9 组合达到 λ/2；10° 俯角 aperture/(λ/2) 约 `2.46–2.52`，
  15/20° 俯角约 `1.28–1.31`。
- 最好组合 `10 m / 10°` aperture `159.4 m`，但这是纯投影口径，未检查
  海天线、船体遮挡、远处纹理和运动模糊。
- Verdict：`CANDIDATE_REACHES_HALF_WAVELENGTH`。几何上存在可行候选，
  但不能据此直接训练模型。
- 下一项 T029 先对 `10 m/15°`、`12 m/10°`、`15 m/10°` 做图像质量
  筛选，再讨论模型。

2026-12-02 T030 Tp 标签真值审计：

- 核验 Crest `OceanWaveSpectrum.GetAmplitude`：`a^2 = 2*power*domega`，
  所以 `10^_powerLog` 是 `S(omega)`，平移后的谱峰就是 `tp_cmd`；
  `tp_buoy` 只是有限样本估计量。
- 56 个 180 帧 run 重算：Tp=10/11 现状标签均值 `8.46/9.57 s`
  （命令 10/11），组内 SD `1.63/1.06 s`；90 s 单段或局部拟合
  可减小偏差，组内 SD 仍 `0.95–1.34 s`。
- 组级标签地板：即使模型精确输出 `tp_cmd`，对 `tp_buoy` 的 MAE 仍为
  native blind `0.96 s`（长周期 `1.32 s`）、longwave blind `1.19 s`
  （长周期 `1.55 s`）、tpval20 `1.21 s`（长周期 `1.63 s`）。
  native blind 最好模型对标签 `0.951 s`，已经贴着地板。
- 单浮标中位数与 49 点平均几乎一致，空间平均不是主因；主因是 90 s
  有限记录（64 s 段在 Tp=10 s 只有 6.4 个周期）。
- 30 s 纯浮标窗口对 90 s 标签：Tp=9–11 首窗 MAE `2.42 s`、
  窗均值 `1.65 s`；30 s 因果窗不能承担长周期验收。
- 历史预测重贴 `tp_cmd`：总体 MAE `1.33–2.16 s`、长周期
  `1.92–3.18 s`、R² `0.13–0.45`；此前 0.55 s 指标来自噪声标签。
- Verdict：`LABEL_FLOOR_BLOCKS_0p5S`。评测主真值切换为 `tp_cmd`，
  `tp_buoy` 保留为现实噪声参照；不再追求把 90 s argmax 修到 0.4 s。
- 下一项：按 `tp_cmd` 重设分阶段验收线，再做 90 s + 去 `nperseg=64`
  上限 + 世界系稳定的特征原型。

2026-12-02 T031 90 s temporal + 姿态稳定原型：

- 评测口径先按 `docs/tp_evaluation_protocol.md` 固定：`tp_cmd` 主真值，
  `tp_buoy` 只作噪声参照；可部署 persistence 用训练均值，标签 oracle
  单独标注。
- 无新训练数据：从 192 px 帧缓存重建 60 帧与 180 帧 temporal 特征；
  90 s 用 `nperseg=180`，不再受 `min(t,64)` 限制。
- 四套开发划分 + 两个独立外部批（native blind、tpval20），外部集只用
  `tp_cmd` 评估：
  - 30 s temporal：dev `0.836 s`，native `1.172 s`，tpval20 `1.741 s`；
    长周期 `1.596/1.432/2.159 s`。
  - 90 s raw：dev `0.813 s`，native `1.098 s`，tpval20 `1.512 s`；
    长周期 `1.165/1.398/1.848 s`。预注册窗口门槛 PASS。
  - 90 s 姿态稳定单独：dev `0.990 s`，native `1.148 s`，
    tpval20 `1.978 s`；单独使用 FAIL。
  - 90 s raw+att 拼接：dev `0.716 s`，native `1.011 s`，
    tpval20 `1.259 s`；长周期 `1.105/1.129/1.575 s`。
- 几何诊断：0.5 m/s 下世界固定公共视场中位在 30/60/90 s 为
  `46.5% / 16.6% / 2.2%`；完整 90 s 世界系平移稳定不可行。
  姿态稳定保留约 `22.8%`，但 3–6 m/s 失效。
- 补齐 24 个开发组的 192 px 帧缓存后，开发组覆盖 `114/114`；排除
  11 个只有 120 帧、无法构成 90 s 的 run 后，可用 run `179`。
- 训练均值 persistence 在 dev/native/tpval20 为
  `1.515/2.350/3.053 s`，模型明显优于可部署基线。
- Verdict：`WINDOW90_SUPPORTED`。90 s 上下文是有效方向，
  raw+att 拼接是当前最佳候选。
- Gate 1（overall <=1.5、long <=2.0、比训练均值 persistence 好 >=0.2）
  在两个外部批均通过：native `1.011/1.129 s`、tpval20 `1.259/1.575 s`。
  Gate 2（overall <=1.0、long <=1.3、R²>=0.5）尚未通过：native 总体
  `1.011 s` 略高于 1.0，tpval20 为 `1.259/1.575 s`。
- 下一项：做 90 s 内部子窗/因果对齐，评估离线 90 s 到可部署窗口的
  退化曲线；同时针对 Gate 2 的长周期误差做特征分析。

2026-12-02 T032 窗口长度退化曲线：

- 同一 273 维 temporal 特征、同一四套划分和外部批，窗口固定为
  25/30/45/60/90 s，每个窗长 `nperseg = window`。
- 开发集总体 MAE：25 s `0.812`、30 s `0.804`、45 s `0.780`、
  60 s `0.813`、90 s `0.777`。
- 外部总体：native `1.425/1.274/1.410/1.334/1.146`，
  tpval20 `1.898/1.791/1.790/1.818/1.578`（按 25/30/45/60/90 s）。
- 长周期外部：native `1.930/1.659/1.793/1.715/1.533`，
  tpval20 `2.705/2.410/2.232/2.320/2.001`。
- 25 s vs 90 s：总体退化 dev `+0.035`、native `+0.279`、
  tpval20 `+0.320 s`；长周期退化 `+0.509/+0.396/+0.703 s`。
- Verdict：`SHORT_WINDOW_LONG_BRANCH_FAIL`。25–30 s 总体仍可用，
  但长周期不能直接沿用 90 s 结论；部署分支需要独立短窗特征。
- 30–60 s 曲线非单调，主要是小组和 λ 噪声；只有 90 s 在两个外部批
  和长周期上同时最好。

2026-12-08 T033 90 s 视觉为主 + IMU 辅助融合：

- 视觉沿用 T031 90 s raw+att（546 维）；IMU 用 90 s、`nperseg=180`
  的积分 heave 与加速度等效谱（各 34 维）。
- IMU 来源：dev 和 tpval20 为 pose-derived realistic，native blind 为
  `metadata/imu.json`；共 179 个 run、152 组。
- 全 `tp_cmd` 口径（visual → visual+IMU）：
  - dev：`0.716 → 0.464 s`，R² `0.745 → 0.888`。
  - native blind：`1.011 → 0.827 s`，长周期 `1.129 → 1.040 s`，
    R² `0.687 → 0.755`；全量 Gate 2 PASS。
  - tpval20：`1.259 → 1.133 s`，长周期 `1.575 → 1.415 s`，
    R² `0.670 → 0.722`；因 Tp=11 尾部，全量 Gate 2 FAIL。
- 核心域 3–10 s（visual+IMU）：native `0.827/1.040/0.755`，
  tpval20 `0.769/0.862/0.843`（overall / 8–10 s / R²），
  **核心域 Gate 2 在两个外部批均 PASS**。
- 扩展域 Tp=10–12 s：tpval20 `1.808 s`；理想浮标 heave 融合可降到
  `1.100 s`，但船体 heave 受 RAO 滤波，单用 `imu_heave_only` 为
  `1.418/2.059 s`，不能覆盖扩展长波。
- 全局 RAO 谱校正（用 dev 浮标/IMU 谱比）失败：native `0.886/1.132`，
  tpval20 `1.222/1.564`，不采用。
- 开发集 Tp 覆盖仍缺 Tp=10（0 组），Tp=11 仅 4 组；核心域结论
  依赖插值，仍需补组。
- Verdict：`VIS_IMU_CORE_GATE2_PASSED`。视觉为主的方案在核心域
  3–10 s 达标；扩展 Tp=11 需要更多该频段数据或自由水面型长波传感器。
- 下一项二选一：若扩展域不是硬要求，冻结核心模型并进入 Gate 3
  （≥40 组、≥15 长周期、新 seed）；若扩展域必须覆盖，先补 Tp=10/11
  定向数据，再评估专用长波传感器。

2026-12-08 Gate 3 启动：核心模型冻结与新 seed 批次

- 冻结模型 `tp_core_visual_imu_20261208`：614 维（视觉 546 + IMU
  heave 34 + acc 34），ridge λ=30，在全部 114 个开发组上重训为
  单一部署模型；工件 `models/tp_core_visual_imu_20261208.npz`，
  SHA256 `ec17e5384979e1dc...`。
- 冻结模型外测：native 核心 `0.816/1.055`、R² `0.747`；
  tpval20 核心 `0.820/0.740`、R² `0.833`；核心域 Gate 2 均 PASS。
  扩展 Tp=11 仍失败（tpval20 1.851），不在核心冻结域内。
- Gate 3 批次：50 个全新组、seed 37001–37050；核心 3–10 s 46 组，
  核心 8–10 s 18 组，扩展 11 s 4 组；Tp=10 首次有 6 组。
- 生成必须使用独立干净 worktree：`/media/lyh/新加卷/sim2wass_gate3_clean`
  （HEAD 2539277）；当前 `sim/` 他项目改动不参与。
- pilot `g01`（Tp=3）与 `g41`（Tp=10）已完成，180 帧、49 浮标、
  原生 IMU、192px 缓存均通过；冻结模型预测 `3.42/10.92 s`。
- Gate 3 评估脚本 `viat/tp_gate3_eval.py`：只加载冻结工件，检查
  ≥40 组/≥15 核心长周期，核心 MAE≤0.7、8–10 s≤1.0、R²≥0.65。
- 真实数据迁移契约：`docs/real_data_migration.md`；当前没有真实
  船载数据，先做格式/标定/时间对齐审计，不重训。
- 50 组 Gate 3 批次已完成（`tpgate3_20261208_`）：50/50 完整，
  核心 46 组、核心 8–10 s 18 组、扩展 11 s 4 组；无生成失败。
- Gate 3 冻结模型结果：核心 3–10 s MAE `0.771 s`（门槛 0.70）、
  Bias `-0.266 s`、R² `0.804`；核心 8–10 s MAE `1.061 s`
  （门槛 1.00）。覆盖 PASS，阈值 FAIL，Verdict
  `GATE3_FAIL_NARROW`。
- 失败结构：Tp=9–11 系统性压缩；`g06`（Tp=4、d=+60）视觉离群
  预测 1.70 s，而同 run 原生 IMU 峰值 4.29 s 正常，联合 ridge
  没有分歧保护。
- 本批作为已花费外部测试集归档，不再在其上调参；下一步新模型
  v2（视觉/IMU 分离预测 + 分歧门控 + Tp=10/11 定向训练）后，
  用全新 Gate 4 批次验收。
- 失败分析：`reports/tp_gate3_20261208_failure_analysis.md`。

2026-12-10 真实数据接入工具与冻结基线

- 新增 `viat/real_data_audit.py`：按真实数据契约校验帧/内参/IMU/
  姿态/时间同步/长记录真值，转换到冻结特征输入，加载
  `tp_core_visual_imu_20261208.npz` 做一次 90 s 基线推理。
- 报告同时给出视觉、IMU heave、IMU acc 的特征偏移（平均 |z|、
  最大 |z|、|z|>3 比例）和 GO/NO-GO；不训练、不改 λ。
- 用 Gate 3 的 g01 转成真实目录格式做端到端 dry-run：格式/IMU/
  姿态/同步/真值检查全 PASS，冻结推理成功；该结果只验证链路，
  不是真实精度。
- 当前没有真实船载数据；数据到位后先跑一条基线，报告预测 Tp、
  长记录参考 Tp、误差和域偏移，再决定是否需要标定或微调。
- 真实数据目录约定和命令见 `docs/real_data_migration.md`。

2026-12-11 WASS 2017 真实数据 smoke test

- 数据：`/home/lyh/桌面/wyh/sample2017/2017`，cam1 2456×2058 灰度 TIFF、
  10 Hz；前 4500 帧与 WASS `Z`（4500×241×221，1 m 网格）对齐。
- 冻结的 273 维 raw 视觉模型直接迁移失败：5/5 窗口直接谱峰落在
  90 秒最低频，预测为负值，平均 |z| 2.55，21.6% 特征 |z|>3。
- 失败原因是 WASS 含天空/海平线和强慢亮度漂移；不是没有波浪信号。
- 去天空 + 逐帧亮度归一化 + 10.5 秒高通后，6×6 网格峰周期中位数
  在 5 个窗口为 `6.21/6.00/6.43/6.43/6.43 s`，与 WASS 90 秒参考
  `6.00/5.29/6.00/6.43/6.43 s` 一致；WASS 450 秒参考约 6.6 s。
- 结论：当前 raw 冻结模型不能直接用；下一步训练 WASS 兼容的
  归一化+高通视觉分支（仍在仿真开发集训练，不在 WASS 上调参）。
  WASS `Z` 是重建参考，不是独立真值，只能做一致性 smoke test。
- 证据：`reports/wass_real_20261211.md`、
  `reports/wass_hp_diagnostic_20261211.md`。

2026-12-11 WASS 高通视觉分支结果

- 新增 `viat/hp_visual_features.py`：去天空海洋 ROI、逐帧亮度归一化、
  10.5 秒高通、6×6 网格谱特征。
- 在仿真开发集训练并冻结 `tp_visual_hp_20261211`（273 维、ridge λ=30）。
  仿真外部集：native MAE `1.168 s`，tpval20 `1.834 s`。
- WASS 5 个 90 秒窗口：
  - **直接视觉峰**对 WASS 90 秒重建参考的平均绝对差 `0.31 s`；
  - **学习 ridge** 对同一参考的平均绝对差 `3.55 s`，整体高估到约
    `9.58 s`；特征峰值块仍有明显域偏移。
- 结论：真实图像中有可用波浪信号，直接峰是当前可靠的 WASS 基线；
  但学习模型还没有完成 sim-to-real 映射。不能把 WASS ridge 结果当
  精度结论，也不能在 WASS 上调参。
- 下一步选择：用直接高通峰作为真实数据基线，或给仿真加入
  天空/亮度漂移/灰度化等 WASS 风格增广后重新训练；若目标是
  带 IMU 的真实无人船，则改走 `real_data_audit.py` 的 614 维分支。

## 当前下一步

1. 冻结 T018 hybrid 候选：310 维视觉、25 维 integrated heave、25 维
   acceleration-equivalent heave、ridge λ=30、30 秒窗口。
2. 原生高频 IMU 已通过工程审计并接入冻结链；不再修改轴、采样、
   0.5 秒降采样和现有滤波参数。
3. T020 已完成独立 native 盲测；不再根据结果改 λ、模型、频带或滤波。
4. T021 已完成误差解剖：长周期 true-heave 上界仍低估约 1.5 s，核心问题
   是长波动态范围压缩，不是 native IMU。
5. T022 已确认视觉 temporal 低频带存在稳定的 Tp 信号；T023 的固定 8 维
   “筛选后拼接”没有转化为开发集增益。
6. T023 审查已完成；T024 的固定 24 维非重复 temporal 长波聚合在四套
   开发划分上 overall/long 均改善，开发集门槛通过。
7. T025 已完成独立 native blind：visual+longwave24 有小幅正向但不达
   预注册门槛，长周期仍输给 persistence。
8. T026 已确认 T024 的开发增益未在独立盲测复现，停止继续扩展
   temporal 低维长波特征。
9. T028 已确认 9/9 组合达到 λ/2，但仍是纯几何口径。
10. 下一项 T029 只做候选图像质量筛选：海天线、遮挡、纹理、运动模糊。
11. T029 选出候选后再讨论模型和 blind。
12. T030 已确认 `0.5 s / R² 0.80` 对现状 `tp_buoy` 标签不可达；所有
    Tp 评测主真值改为 `tp_cmd`，`tp_buoy` 只作噪声参照。
13. T031 已确认 90 s raw 对 30 s 在 dev/native/tpval20 全面提升；
   90 s raw+att 拼接是当前最佳候选（native `1.011/1.129 s`、
   tpval20 `1.259/1.575 s`），Gate 1 在两个外部批通过。
14. 世界固定 90 s 平移稳定不可行；主线采用姿态稳定 + 平移容忍，
   世界固定只用于短窗或拼接。
15. T032 已确认 25 s 总体仍可用，但外部长周期比 90 s 退化
   0.40–0.70 s；短窗必须独立建模，不能直接沿用 90 s 结论。
   精度主线用 90 s 上下文，25 秒只作为部署低延迟分支。
16. 主流程不再启动 Planner/Reviewer 自动接力；以测试、原始预测和可复现
   报告作为质量门。

## 不可重复的失败路线

详见 `reports/negative_results.md`。
