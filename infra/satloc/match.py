"""Does a query image really show the same ground as a reference image? DISK + LightGlue (kornia, Apache-2.0)
correspondences, then a RANSAC homography that must also be geometrically plausible. No match -> None: a retrieval
result alone is never reported as a location."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import kornia.feature as KF
import numpy as np
import torch

MIN_INLIERS = 60  # 16 known photos, 2026-12-21: right places had 260+, a wrong one 31
MIN_RATIO = 0.25
MAX_SIDE = 640
_disk = _glue = None


@dataclass(frozen=True)
class Match:
    corners: np.ndarray  # query corners (tl, tr, br, bl) in reference pixels
    inliers: int
    ratio: float


def _models():
    global _disk, _glue
    if _disk is None:
        _disk = KF.DISK.from_pretrained("depth").eval()
        _glue = KF.LightGlue("disk").eval()
    return _disk, _glue


@torch.inference_mode()
def features(rgb: np.ndarray):
    """(keypoints in the pixels of `rgb`, descriptors, (h, w))"""
    h, w = rgb.shape[:2]
    s = min(1.0, MAX_SIDE / max(h, w))
    small = cv2.resize(
        rgb,
        (max(16, round(w * s)), max(16, round(h * s))),
        interpolation=cv2.INTER_AREA,
    )
    x = torch.from_numpy(small.astype(np.float32) / 255).permute(2, 0, 1)[None]
    f = _models()[0](x, 1536, pad_if_not_divisible=True)[0]
    scale = torch.tensor([w / small.shape[1], h / small.shape[0]])
    return f.keypoints * scale, f.descriptors, (h, w)


def _plausible(c: np.ndarray, ref_hw: tuple[int, int]) -> bool:
    if not np.isfinite(c).all() or not cv2.isContourConvex(c.astype(np.float32).reshape(-1, 1, 2)):
        return False
    sides = np.linalg.norm(c - np.roll(c, -1, axis=0), axis=1)
    area = cv2.contourArea(c.astype(np.float32))
    ref = ref_hw[0] * ref_hw[1]
    mirrored = cv2.contourArea(c.astype(np.float32), oriented=True) < 0
    return not mirrored and sides.max() < 4 * sides.min() + 1 and 0.01 * ref < area < 25 * ref


def _side(k, d, h, w) -> dict:
    return {"keypoints": k[None], "descriptors": d[None], "image_size": torch.tensor([[w, h]])}


@torch.inference_mode()
def match(q, r) -> Match | None:
    (kq, dq, (hq, wq)), (kr, dr, (hr, wr)) = q, r
    if len(kq) < MIN_INLIERS or len(kr) < MIN_INLIERS:
        return None
    m = _models()[1]({"image0": _side(kq, dq, hq, wq), "image1": _side(kr, dr, hr, wr)})["matches"][0]
    if len(m) < MIN_INLIERS:
        return None
    a, b = kq[m[:, 0]].numpy(), kr[m[:, 1]].numpy()
    H, mask = cv2.findHomography(a, b, cv2.USAC_MAGSAC, max(wr, hr) / 150, maxIters=5000, confidence=0.999)
    if H is None:
        return None
    n = int(mask.sum())
    corners = cv2.perspectiveTransform(np.float32([[[0, 0], [wq, 0], [wq, hq], [0, hq]]]), H)[0]
    if n < MIN_INLIERS or n / len(m) < MIN_RATIO or not _plausible(corners, (hr, wr)):
        return None
    return Match(corners, n, n / len(m))
