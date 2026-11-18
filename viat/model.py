"""ViAt 模型（论文 Stage III，2.3 节）。

数据流：
  图像序列 [B,T,3,H,W] -> ResNet-18(前4阶段+GAP) -> 投影 -> f_img in R^{B,T,d}
  姿态序列 [B,T,3]     -> sin/cos 六维(Eq.13) -> 两层 MLP(Eq.14) -> f_att in R^{B,T,d}
                         融合(Eq.16) -> 位置编码(Eq.17-18) -> MHSA(Eq.19-21)
                          -> 时间均值池化(Eq.23) -> 回归头(Eq.24) -> Hhat in R^{B,1}

骨干默认直接用 torchvision 的官方 ResNet-18（可加载 ImageNet 预训练权重）——
论文本身也用 ResNet-18，没必要自己重写一遍。若环境里没有 torchvision，
可以退回到本文件里的自带实现（backbone="scratch"）。
"""

from __future__ import annotations

import math

import torch
import torch.nn as nn
import torch.nn.functional as F

try:
    from torchvision.models import resnet18 as _tv_resnet18, ResNet18_Weights
    _HAS_TORCHVISION = True
except Exception:                      # 没装 torchvision 也能跑
    _HAS_TORCHVISION = False

# ImageNet 归一化参数：用预训练权重时必须配套（否则预训练特征失效）
IMAGENET_MEAN = (0.485, 0.456, 0.406)
IMAGENET_STD = (0.229, 0.224, 0.225)


# ---------------------------------------------------------------------------
#  2.3.1 图像编码器：ResNet-18（Eq.10-12）
# ---------------------------------------------------------------------------
class BasicBlock(nn.Module):
    def __init__(self, in_ch: int, out_ch: int, stride: int = 1):
        super().__init__()
        self.conv1 = nn.Conv2d(in_ch, out_ch, 3, stride, 1, bias=False)
        self.bn1 = nn.BatchNorm2d(out_ch)
        self.conv2 = nn.Conv2d(out_ch, out_ch, 3, 1, 1, bias=False)
        self.bn2 = nn.BatchNorm2d(out_ch)
        self.down = None
        if stride != 1 or in_ch != out_ch:
            self.down = nn.Sequential(
                nn.Conv2d(in_ch, out_ch, 1, stride, 0, bias=False),
                nn.BatchNorm2d(out_ch),
            )

    def forward(self, x):
        ident = self.down(x) if self.down is not None else x
        o = F.relu(self.bn1(self.conv1(x)))
        o = self.bn2(self.conv2(o))
        return F.relu(o + ident)


class ResNet18(nn.Module):
    """只保留前 4 个残差阶段 + 全局平均池化，输出 c4 维特征。"""

    def __init__(self, in_channels: int = 3, width_mult: float = 1.0):
        super().__init__()
        def w(c):
            return max(8, int(round(c * width_mult)))
        c1, c2, c3, c4 = w(64), w(128), w(256), w(512)
        self.out_features = c4

        self.stem = nn.Sequential(
            nn.Conv2d(in_channels, c1, 7, 2, 3, bias=False),
            nn.BatchNorm2d(c1), nn.ReLU(inplace=True),
            nn.MaxPool2d(3, 2, 1),
        )
        self.stage1 = self._stage(c1, c1, 2, 1)
        self.stage2 = self._stage(c1, c2, 2, 2)
        self.stage3 = self._stage(c2, c3, 2, 2)
        self.stage4 = self._stage(c3, c4, 2, 2)

    @staticmethod
    def _stage(in_ch, out_ch, blocks, stride):
        layers = [BasicBlock(in_ch, out_ch, stride)]
        for _ in range(blocks - 1):
            layers.append(BasicBlock(out_ch, out_ch, 1))
        return nn.Sequential(*layers)

    def forward(self, x):
        x = self.stem(x)
        x = self.stage1(x)
        x = self.stage2(x)
        x = self.stage3(x)
        x = self.stage4(x)
        return F.adaptive_avg_pool2d(x, 1).flatten(1)


class TorchVisionResNet18(nn.Module):
    """官方 torchvision ResNet-18，去掉 avgpool/fc。

    等价于论文的“前四个残差阶段 + 全局平均池化”，但用的是经过大规模验证、
    并且可以加载 ImageNet 预训练权重的官方实现。输出 512 维。
    """

    def __init__(self, pretrained: bool = True):
        super().__init__()
        if not _HAS_TORCHVISION:
            raise RuntimeError(
                "没装 torchvision；把 cfg.backbone 设为 'scratch'，或先 pip install torchvision")
        weights = ResNet18_Weights.IMAGENET1K_V1 if pretrained else None
        net = _tv_resnet18(weights=weights)
        # children = [conv1, bn1, relu, maxpool, layer1..layer4, avgpool, fc] -> 去掉后两个
        self.body = nn.Sequential(*list(net.children())[:-2])
        self.out_features = 512

    def forward(self, x):
        return F.adaptive_avg_pool2d(self.body(x), 1).flatten(1)


# ---------------------------------------------------------------------------
#  2.3.2 姿态编码器（Eq.13-15）
# ---------------------------------------------------------------------------
class AttitudeEncoder(nn.Module):
    def __init__(self, d_model: int, hidden: int = 64, in_dim: int = 8):
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(in_dim, hidden), nn.ReLU(inplace=True), nn.Linear(hidden, d_model),
        )

    @staticmethod
    def sincos(euler):                      # [..,3] -> [..,6]
        return torch.cat([torch.sin(euler), torch.cos(euler)], dim=-1)

    def forward(self, kinematics):
        """输入已经是 [sin/cos(roll,pitch,yaw), vx, vz] 的 8 维编码。"""
        return self.net(kinematics)


# ---------------------------------------------------------------------------
#  2.3.3 正弦位置编码 + 多头自注意力（Eq.17-21）
# ---------------------------------------------------------------------------
class SinusoidalPositionalEncoding(nn.Module):
    def __init__(self, d_model: int, max_len: int = 512):
        super().__init__()
        pe = torch.zeros(max_len, d_model)
        pos = torch.arange(0, max_len, dtype=torch.float32).unsqueeze(1)
        div = torch.exp(torch.arange(0, d_model, 2, dtype=torch.float32)
                        * (-math.log(10000.0) / d_model))
        ang = pos * div
        pe[:, 0::2] = torch.sin(ang)
        pe[:, 1::2] = torch.cos(ang)
        self.register_buffer("pe", pe.unsqueeze(0), persistent=False)   # [1,max_len,d]

    def forward(self, x):                   # [B,T,d]
        return x + self.pe[:, :x.size(1)]


class MHSAOnlyBlock(nn.Module):
    """论文 Fig.4 的编码层：多头自注意力 + 残差 + LayerNorm（不加 FFN）。

    注意力和 LayerNorm 都用 PyTorch 官方算子，自定义的只有那三行“残差 + 归一化”。
    """

    def __init__(self, d_model: int, n_heads: int, dropout: float):
        super().__init__()
        self.attn = nn.MultiheadAttention(d_model, n_heads, dropout=dropout, batch_first=True)
        self.norm = nn.LayerNorm(d_model)

    def forward(self, x):                   # [B,T,d]
        a, _ = self.attn(x, x, x, need_weights=False)
        return self.norm(x + a)


# ---------------------------------------------------------------------------
#  主模型
# ---------------------------------------------------------------------------
class ViAt(nn.Module):
    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        d = cfg.d_model

        # ---- 2.3.1 图像骨干：默认用官方 ResNet-18（可带 ImageNet 预训练权重）----
        use_torchvision = _HAS_TORCHVISION and getattr(cfg, "backbone", "torchvision") == "torchvision"
        if use_torchvision:
            self.image_encoder = TorchVisionResNet18(getattr(cfg, "pretrained", True))
            self.imagenet_norm = bool(getattr(cfg, "pretrained", True))
        else:
            self.image_encoder = ResNet18(3, cfg.resnet_width)
            self.imagenet_norm = False
        if getattr(cfg, "freeze_backbone", False):
            for p in self.image_encoder.parameters():
                p.requires_grad = False
        self.image_proj = nn.Linear(self.image_encoder.out_features, d)

        # 归一化参数注册成 buffer，随模型一起搬到 GPU / 存档
        mean = IMAGENET_MEAN if self.imagenet_norm else (0.5, 0.5, 0.5)
        std = IMAGENET_STD if self.imagenet_norm else (0.5, 0.5, 0.5)
        self.register_buffer("pix_mean", torch.tensor(mean).view(1, 3, 1, 1), persistent=False)
        self.register_buffer("pix_std", torch.tensor(std).view(1, 3, 1, 1), persistent=False)

        in_dim = (8 if getattr(cfg, "use_velocity", True) else 6)
        self.kin_base_dim = in_dim
        if getattr(cfg, "use_image_stats", True):
            in_dim += 3
        if getattr(cfg, "use_orientation", True):
            in_dim += 3
        self.use_temporal_spectral = bool(
            getattr(cfg, "use_temporal_spectral", False))
        if self.use_temporal_spectral:
            tf_dim = int(cfg.temporal_features)
            self.temporal_encoder = nn.Sequential(
                nn.LayerNorm(tf_dim),
                nn.Linear(tf_dim, cfg.temporal_hidden),
                nn.GELU(),
                nn.Dropout(cfg.dropout),
                nn.Linear(cfg.temporal_hidden, d),
                nn.GELU(),
            )
            self.temporal_gate = nn.Linear(2 * d, 1)
        self.attitude_encoder = AttitudeEncoder(d, cfg.attitude_hidden, in_dim=self.kin_base_dim)
        self.fusion = nn.Linear(2 * d, d)          # Eq.16：拼接后线性投影
        self.pos_enc = SinusoidalPositionalEncoding(d, max_len=512)

        # 2.3.3 时序编码：
        #   默认（use_ffn=False）用论文 Fig.4 那套——只有 MHSA；
        #   打开 use_ffn 则改用官方的 nn.TransformerEncoder（多了前馈层）。
        self.use_ffn = bool(cfg.use_ffn)
        if self.use_ffn:
            layer = nn.TransformerEncoderLayer(
                d_model=d, nhead=cfg.n_heads, dim_feedforward=4 * d,
                dropout=cfg.dropout, activation="relu", batch_first=True)
            self.transformer = nn.TransformerEncoder(layer, num_layers=cfg.n_encoder_layers)
        else:
            self.layers = nn.ModuleList([
                MHSAOnlyBlock(d, cfg.n_heads, cfg.dropout)
                for _ in range(cfg.n_encoder_layers)])

        self.dropout = nn.Dropout(cfg.dropout)
        # 四输出：Hs, Tp, sin(dir), cos(dir)
        self.reg_head = nn.Sequential(
            nn.Linear(d, cfg.regression_hidden), nn.ReLU(inplace=True),
            nn.Dropout(cfg.dropout), nn.Linear(cfg.regression_hidden, 4),
        )

        # Tp 独立分支：只用图像特征（消融实验证明运动学会干扰 Tp）
        self.tp_image_only = bool(getattr(cfg, "tp_image_only", True))
        if self.tp_image_only or self.use_temporal_spectral:
            self.tp_head = nn.Sequential(
                nn.Linear(d, cfg.regression_hidden), nn.ReLU(inplace=True),
                nn.Dropout(cfg.dropout), nn.Linear(cfg.regression_hidden, 1),
            )

    def train(self, mode: bool = True):
        """冻结骨干时保持其 BatchNorm 使用稳定的 ImageNet 统计量。"""
        super().train(mode)
        if getattr(self.cfg, "freeze_backbone", False):
            self.image_encoder.eval()
        return self

    def forward(self, images, kinematics):
        """images [B,T,3,H,W]；kinematics [B,T,8]；返回 [B,4]=[Hs,Tp,sin,cos]。"""
        B, T = images.shape[0], images.shape[1]
        c, h, w = images.shape[2:]

        # 2.3.1 图像编码（批内所有帧共享同一套权重）
        x = images.reshape(B * T, c, h, w)
        x = (x - self.pix_mean.to(x.dtype)) / self.pix_std.to(x.dtype)
        f_img = self.image_proj(self.image_encoder(x)).reshape(B, T, -1)

        # 2.3.2 姿态编码
        f_att = self.attitude_encoder(kinematics[..., :self.kin_base_dim])

        # 2.3.3 融合 + 位置编码 + 多头自注意力
        fused = self.fusion(torch.cat([f_img, f_att], dim=-1))
        seq = self.pos_enc(fused)
        if self.use_ffn:
            seq = self.transformer(seq)
        else:
            for layer in self.layers:
                seq = layer(seq)

        # 2.3.4 时间均值池化 + 回归头
        z_global = seq.mean(dim=1)
        out = self.reg_head(self.dropout(z_global))

        # Tp 独立分支：用图像特征的均值，替代共享头里的 Tp 输出
        if self.tp_image_only or self.use_temporal_spectral:
            z_img_global = f_img.mean(dim=1)
            tp_source = z_img_global if self.tp_image_only else z_global
            if self.use_temporal_spectral:
                freq = kinematics[:, 0, self.kin_base_dim +
                                  (3 if getattr(self.cfg, "use_image_stats", True) else 0) +
                                  (3 if getattr(self.cfg, "use_orientation", True) else 0):]
                z_freq = self.temporal_encoder(freq)
                if getattr(self.cfg, "temporal_gate", True):
                    gate = torch.sigmoid(
                        self.temporal_gate(torch.cat([tp_source, z_freq], dim=-1)))
                    tp_source = gate * z_freq + (1.0 - gate) * tp_source
                else:
                    tp_source = 0.5 * (tp_source + z_freq)
            tp = self.tp_head(self.dropout(tp_source))
            out = torch.cat([out[:, :1], tp, out[:, 2:]], dim=-1)

        # 波向分量 (sin, cos) 归一化到单位圆：
        # 这样 MSE(sin,cos) 严格等价于圆周损失 2(1-cosΔθ)，
        # 且 atan2 不会因向量趋近原点而变得病态。
        if getattr(self.cfg, "normalize_direction", True):
            v = out[:, 2:4]
            v = v / (v.norm(dim=-1, keepdim=True) + 1e-8)
            out = torch.cat([out[:, :2], v], dim=-1)
        return out


def count_parameters(model: nn.Module) -> int:
    return sum(p.numel() for p in model.parameters() if p.requires_grad)
