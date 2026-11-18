"""ViAt 复现用的全部超参数。

论文只公布了少数几个数（时间窗口 T=7~9、相机内参、MSE 损失、K 折），
其余（d、头数、学习率……）原文没写，这里给的是工程默认值，可自由调整。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class ViAtConfig:
    # ---------------- 数据 ----------------
    sequence_length: int = 7          # 论文 4.1.3：7~9 帧最佳，7 已足够
    stride: int = 2                   # 窗口步长 S
    image_size: int = 128             # 送入网络的边长（论文原图 2208x1242，必然要缩）
    cam: str = "cam0"                 # 论文是单目；sim2wass 有 cam0/cam1
    fit: str = "crop"                 # "crop" = 保宽高比中心裁剪；"squash" = 直接缩放
    label_mode: str = "paper"         # "paper"/"buoy" = 定点浮标过零+谱矩；"grid" = 4*sqrt(var)

    # ---------------- 模型（论文 2.3）----------------
    d_model: int = 256                # 嵌入维度 d
    n_heads: int = 8                  # 多头自注意力头数 h
    n_encoder_layers: int = 1         # 论文 Fig.4 只画了一层 MHSA
    attitude_hidden: int = 64         # 姿态 MLP 隐藏维 d_h（Eq.14）
    regression_hidden: int = 128      # 回归头隐藏维（Eq.24）
    backbone: str = "torchvision"     # "torchvision" = 用 torchvision 的 ResNet-18；"scratch" = 自带实现
    pretrained: bool = True           # 是否加载 ImageNet 预训练权重（数据少时强烈建议开）
    resnet_width: float = 0.5         # ResNet-18 通道宽度倍率，1.0 = 标准
    dropout: float = 0.1              # 论文未指定；数据量小，轻度正则
    use_ffn: bool = False             # 论文 Fig.4/Eq.16-24 未提 FFN，默认关
    use_velocity: bool = True         # 是否把船速(vx,vz)作为运动学输入
    normalize_direction: bool = True  # 波向输出是否 L2 归一化到单位圆
    ablate: str = "none"              # none | image_only | kinematics_only（基线消融）
    tp_image_only: bool = True         # Tp 是否用独立分支（只看图像特征，不吃运动学）
    freeze_backbone: bool = False      # 冻结 ResNet-18 主干（小数据抗过拟合）
    use_image_stats: bool = True       # 把梯度/亮度/对比度等物理统计量喂给网络
    use_orientation: bool = False      # 梯度主方向特征：实验证明有害，默认关闭
    crop_bottom: float = 0.0           # 裁掉画面底部比例（去船体），0 表示不裁
    loss_weights: tuple = (1.0, 1.0, 1.0)  # (Hs, Tp, Dir) 损失权重
    cache_frames: bool = False         # 无缓存时是否自动建立缩略图缓存
    cache_dir: str = "cache"           # 位于每个 run 目录下
    tp_loss: str = "mse"               # mse | log_huber
    use_temporal_spectral: bool = False  # 将粗网格时序谱特征接入 Tp 分支
    temporal_features: int = 273       # (3 个全局统计 + 6x6 网格) x 7
    temporal_hidden: int = 128
    temporal_gate: bool = True         # 在 ResNet 与频率特征之间学习门控

    # ---------------- 训练（论文 2.5）----------------
    epochs: int = 30
    batch_size: int = 8
    lr: float = 1e-3
    weight_decay: float = 1e-4
    k_folds: int = 0                  # 0 = 自动取「海况数」（留一海况）；>1 指定折数
    seed: int = 42
    early_stop_patience: int = 8      # 连续多少轮验证无改善就停；0 = 不早停
    select_by_val_r2: bool = True     # 用验证集 R2 选最佳轮
    num_workers: int = 0              # 0 便于调试；批量实验建议 4~8
    pin_memory: bool = True
    persistent_workers: bool = True
    prefetch_factor: int = 2
    use_amp: bool = False             # CUDA BF16/FP16 自动混合精度
    amp_dtype: str = "bf16"

    # ---------------- 推理（论文 2.4）----------------
    slide_stride: int = 1
    slide_weighting: str = "triangular"   # uniform / triangular / exponential

    def clone(self, **kw) -> "ViAtConfig":
        import copy
        c = copy.deepcopy(self)
        for k, v in kw.items():
            if not hasattr(c, k):
                raise AttributeError(f"未知配置项：{k}")
            setattr(c, k, v)
        return c
