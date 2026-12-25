"""EarthLoc descriptor network, re-written for inference from gmberton/EarthLoc (MIT; Berton et al., CVPR 2024):
ResNet-50 up to layer3 -> MixVPR aggregation -> 4096-d unit vector. Parameter names match the published weights."""

from __future__ import annotations

import numpy as np
import torch
import torch.nn.functional as F
import torchvision
from PIL import Image
from torch import nn

SIZE = 320
DIM = 4096
MEAN = torch.tensor([0.485, 0.456, 0.406]).view(3, 1, 1)
STD = torch.tensor([0.229, 0.224, 0.225]).view(3, 1, 1)


class _Mixer(nn.Module):
    def __init__(self, dim: int):
        super().__init__()
        self.mix = nn.Sequential(nn.LayerNorm(dim), nn.Linear(dim, dim), nn.ReLU(), nn.Linear(dim, dim))

    def forward(self, x):
        return x + self.mix(x)


class _MixVPR(nn.Module):
    def __init__(self, hw: int):
        super().__init__()
        self.mix = nn.Sequential(*[_Mixer(hw) for _ in range(4)])
        self.channel_proj = nn.Linear(1024, DIM // 4)
        self.row_proj = nn.Linear(hw, 4)

    def forward(self, x):
        x = self.mix(x.flatten(2)).permute(0, 2, 1)
        x = self.row_proj(self.channel_proj(x).permute(0, 2, 1))
        return F.normalize(x.flatten(1), p=2, dim=1)


class _ResNet(nn.Module):
    def __init__(self):
        super().__init__()
        self.model = torchvision.models.resnet50(weights=None)
        self.model.layer4 = self.model.avgpool = self.model.fc = None

    def forward(self, x):
        m = self.model
        return m.layer3(m.layer2(m.layer1(m.maxpool(m.relu(m.bn1(m.conv1(x)))))))


class EarthLoc(nn.Module):
    def __init__(self):
        super().__init__()
        self.backbone = _ResNet()
        self.aggregator = _MixVPR((SIZE // 16) ** 2)
        self.fc = nn.Linear(DIM, DIM)

    @torch.inference_mode()
    def forward(self, x):
        return F.normalize(self.fc(self.aggregator(self.backbone(x))), p=2, dim=-1)


def load(path) -> EarthLoc:
    m = EarthLoc()
    m.load_state_dict(torch.load(path, map_location="cpu", weights_only=True), strict=True)  # tensors only
    return m.eval()


def to_input(im: Image.Image) -> torch.Tensor:
    im = im.convert("RGB").resize((SIZE, SIZE), Image.Resampling.BILINEAR)
    x = torch.from_numpy(np.asarray(im, dtype=np.float32) / 255).permute(2, 0, 1)
    return (x - MEAN) / STD
