"""OSV-5M baseline, cell classifier only (no regression head: no point is ever computed).

Re-implemented from gastruc/osv5m (MIT) models/networks/{backbones.py, mlp.py}: CLIPVisionModel -> CLS token of
last_hidden_state -> MLPCentroid.classif (LayerNorm, Linear 1024->1024, GroupNorm(4), GELU, Linear 1024->512,
GroupNorm(4), GELU, Linear 512->11399). Built from config files only; no hydra, no remote code, no download.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import torch
from PIL import Image
from torch import nn
from transformers import CLIPVisionConfig, CLIPVisionModel

CELLS = 11399
MEAN = np.array([0.48145466, 0.4578275, 0.40821073], dtype=np.float32)
STD = np.array([0.26862954, 0.26130258, 0.27577711], dtype=np.float32)


def classifier() -> nn.Sequential:
    return nn.Sequential(
        nn.LayerNorm(1024),
        nn.Linear(1024, 1024),
        nn.GroupNorm(4, 1024),
        nn.GELU(),
        nn.Linear(1024, 512),
        nn.GroupNorm(4, 512),
        nn.GELU(),
        nn.Linear(512, CELLS),
    )


class CellClassifier(nn.Module):
    def __init__(self, clip_config_path: Path):
        super().__init__()
        cfg = json.loads(Path(clip_config_path).read_text(encoding="utf-8"))
        self.clip = CLIPVisionModel(CLIPVisionConfig(**cfg["vision_config"]))
        self.classif = classifier()

    @torch.inference_mode()
    def forward(self, pixels: torch.Tensor) -> torch.Tensor:
        cls = self.clip(pixel_values=pixels)["last_hidden_state"][:, 0, :]
        return self.classif(cls)


def preprocess(im: Image.Image) -> torch.Tensor:
    """Resize shorter side to 224 (bicubic), center crop 224, CLIP normalisation (same as the published config)."""
    im = im.convert("RGB")
    w, h = im.size
    s = 224 / min(w, h)
    im = im.resize((max(224, round(w * s)), max(224, round(h * s))), Image.BICUBIC)
    w, h = im.size
    left, top = (w - 224) // 2, (h - 224) // 2
    im = im.crop((left, top, left + 224, top + 224))
    a = (np.asarray(im, dtype=np.float32) / 255.0 - MEAN) / STD
    return torch.from_numpy(a.transpose(2, 0, 1)).unsqueeze(0)
