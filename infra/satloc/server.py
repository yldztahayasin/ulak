"""Where on the map is this satellite / aerial image? Internal network only.

POST /world                               whole Earth, EarthLoc archive (each tile 75-300 km wide)
POST /region?scene=<file>&lat&lon&radius_km  inside one place, on a Sentinel-2 scene the backend has downloaded
Both: retrieve similar references, then keep only those the image can be laid over (match.py). An empty list means
"not found". Footprints are the image corners as [lon, lat]."""

from __future__ import annotations

import io
import json
import math
import os
import re
import threading
from pathlib import Path

import match
import net
import numpy as np
import rasterio
import torch
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from PIL import Image
from rasterio.warp import transform as warp
from rasterio.windows import Window

RAW = Path(os.environ.get("SATLOC_RAW", "/raw"))
INDEX = Path(os.environ.get("SATLOC_INDEX", "/index"))
SCENES = Path(os.environ.get("SATLOC_SCENES", "/scenes"))
MAX_BYTES = 20_000_000
MAX_RADIUS_KM = 15
VERIFY = 20  # references checked by matching, best first
GOOD = 100  # inliers: clear enough to stop looking
RESULTS = 3
Image.MAX_IMAGE_PIXELS = 40_000_000

torch.set_num_threads(int(os.environ.get("SATLOC_THREADS", "8")))
app = FastAPI(title="satloc", docs_url=None, redoc_url=None, openapi_url=None)
_lock = threading.Lock()  # one search at a time: CPU-bound, minutes at most
_state: dict = {}


def _model():
    if "model" not in _state:
        _state["model"] = net.load(RAW / "best_trained_model.pt")
    return _state["model"]


def _index():
    if "desc" not in _state:
        names = json.loads((INDEX / "names.json").read_text())
        if int((INDEX / "done.txt").read_text()) != len(names):
            raise HTTPException(503, "world index is not complete")
        _state["names"], _state["desc"] = (
            names,
            np.load(INDEX / "desc.npy", mmap_mode="r"),
        )
    return _state["names"], _state["desc"]


@app.get("/health")
def health() -> dict:
    try:
        n, done = (
            len(json.loads((INDEX / "names.json").read_text())),
            int((INDEX / "done.txt").read_text()),
        )
    except (OSError, ValueError):
        n = done = 0
    return {
        "status": "ok",
        "weights": (RAW / "best_trained_model.pt").exists(),
        "world_ready": 0 < n == done,
    }


async def _image(request: Request) -> Image.Image:
    data = await request.body()
    if not data or len(data) > MAX_BYTES:
        raise HTTPException(413 if data else 400, "image required (max 20 MB)")
    try:
        return Image.open(io.BytesIO(data)).convert("RGB")
    except (OSError, Image.DecompressionBombError) as exc:
        raise HTTPException(422, f"not an image: {exc}") from exc


def _rotations(im: Image.Image) -> np.ndarray:
    """Descriptors of the image turned by 0/90/180/270 degrees: the reference is always north-up."""
    return _model()(torch.stack([net.to_input(im.rotate(a, expand=True)) for a in (0, 90, 180, 270)])).numpy()


def _mercator(lat: float) -> float:
    return math.asinh(math.tan(math.radians(lat)))


def _tile_lonlat(name: str, corners: np.ndarray, hw: tuple[int, int]) -> list[list[float]]:
    """Reference pixels of an archive tile (web mercator, north-up; corners in the file name) -> lon/lat."""
    v = [float(x) for x in Path(name).name.split("@")[1:9]]
    lats, lons = v[0::2], v[1::2]
    west, east, top, bottom = (
        min(lons),
        max(lons),
        _mercator(max(lats)),
        _mercator(min(lats)),
    )
    out = []
    for x, y in corners:
        my = top - y / hw[0] * (top - bottom)
        out.append(
            [
                round(west + x / hw[1] * (east - west), 5),
                round(math.degrees(math.atan(math.sinh(my))), 5),
            ]
        )
    return out


def _center(fp: list[list[float]]) -> tuple[float, float]:
    return sum(p[0] for p in fp) / 4, sum(p[1] for p in fp) / 4


def _collect(found: list[dict]) -> list[dict]:
    """Best first, one per place: overlapping references find the same ground again."""
    out: list[dict] = []
    for f in sorted(found, key=lambda f: -f["inliers"]):
        (x, y), size = (
            _center(f["footprint"]),
            abs(f["footprint"][0][1] - f["footprint"][2][1]) + 1e-4,
        )
        near = [o for o in out if math.dist((x, y), _center(o["footprint"])) < size]
        if near:
            near[0]["agreeing"] += 1
        elif len(out) < RESULTS:
            out.append({**f, "agreeing": 1})
    return out


def _world(im: Image.Image) -> list[dict]:
    names, desc = _index()
    q = _rotations(im).astype(np.float32)
    score = np.concatenate([(desc[i : i + 20000].astype(np.float32) @ q.T).max(1) for i in range(0, len(names), 20000)])
    found = []
    for i in np.argsort(-score)[:VERIFY]:
        with Image.open(RAW / names[i]) as t:
            ref = np.asarray(t.convert("RGB"))
        if m := _match_rotated(im, ref):
            found.append(
                {
                    "footprint": _tile_lonlat(names[i], m.corners, ref.shape[:2]),
                    "inliers": m.inliers,
                }
            )
            if m.inliers >= GOOD:
                break
    return _collect(found)


def _match_rotated(im: Image.Image, ref: np.ndarray):
    """DISK is not rotation-invariant: try the four turns and map the corners back to the original image."""
    fr, best = match.features(ref), None
    for k in range(4):
        key = ("rot", id(im), k)
        if key not in _state:
            _state[key] = match.features(np.ascontiguousarray(np.rot90(np.asarray(im), k)))
        m = match.match(_state[key], fr)
        if m and (best is None or m.inliers > best.inliers):
            # rot90 (counter-clockwise) by k: the original top-left corner is now corner index (-k) mod 4
            best = match.Match(np.roll(m.corners, k, axis=0), m.inliers, m.ratio)
    return best


def _area(scene: Path, lat: float, lon: float, radius_km: float):
    """Pixels around the place and the descriptors of its windows. The last area is kept: a second image of the
    same place, or a retry, skips the slow part."""
    key = (scene.name, lat, lon, radius_km)
    if _state.get("area_key") == key:
        return _state["area"]
    with rasterio.open(scene) as ds:
        res = abs(ds.transform.a)
        (x,), (y,) = warp("EPSG:4326", ds.crs, [lon], [lat])
        col, row = (int(v) for v in ~ds.transform * (x, y))
        r = int(radius_km * 1000 / res)
        c0, r0 = max(0, col - r), max(0, row - r)
        win = Window(c0, r0, min(ds.width, col + r) - c0, min(ds.height, row + r) - r0)
        if win.width < 128 or win.height < 128:
            raise HTTPException(422, "the place is outside the scene")
        area = ds.read([1, 2, 3], window=win).transpose(1, 2, 0)
        to_ground, crs = ds.transform, ds.crs
    boxes = []
    for px in (192, 384, 768, 1536, 3072):  # 2-30 km windows, half overlapping
        if px <= max(area.shape[:2]) * 1.5:
            step = px // 2
            tops = range(0, max(1, area.shape[0] - step), step)
            lefts = range(0, max(1, area.shape[1] - step), step)
            boxes += [(a, b, px) for a in tops for b in lefts]
    pil, desc = Image.fromarray(area), []
    for i in range(0, len(boxes), 32):
        batch = torch.stack([net.to_input(pil.crop((b, a, b + px, a + px))) for a, b, px in boxes[i : i + 32]])
        desc.append(_model()(batch).numpy())
    _state["area_key"], _state["area"] = (
        key,
        (area, boxes, np.concatenate(desc), to_ground, crs, c0, r0),
    )
    return _state["area"]


def _region(im: Image.Image, scene: Path, lat: float, lon: float, radius_km: float) -> list[dict]:
    area, boxes, desc, to_ground, crs, c0, r0 = _area(scene, lat, lon, radius_km)
    found = []
    for i in np.argsort(-(desc @ _rotations(im).T).max(1))[:VERIFY]:
        a, b, px = boxes[i]
        ref = area[a : a + px, b : b + px]
        up = max(1, round(512 / px))  # small windows: enlarge so that features are found
        ref_img = np.asarray(
            Image.fromarray(ref).resize((ref.shape[1] * up, ref.shape[0] * up), Image.Resampling.BICUBIC)
        )
        if m := _match_rotated(im, ref_img):
            gx, gy = zip(
                *(to_ground * (c0 + b + cx / up, r0 + a + cy / up) for cx, cy in m.corners),
                strict=True,
            )
            lons, lats = warp(crs, "EPSG:4326", gx, gy)
            footprint = [[round(o, 6), round(t, 6)] for o, t in zip(lons, lats, strict=True)]
            found.append({"footprint": footprint, "inliers": m.inliers})
            if m.inliers >= GOOD:
                break
    return _collect(found)


def _run(im: Image.Image, fn, *args) -> dict:
    with _lock:
        try:
            return {"matches": fn(im, *args)}
        finally:
            for k in [k for k in _state if isinstance(k, tuple)]:
                del _state[k]


@app.post("/world")
async def world(request: Request) -> dict:
    im = await _image(request)
    return await run_in_threadpool(_run, im, _world)


@app.post("/region")
async def region(request: Request, scene: str, lat: float, lon: float, radius_km: float = 10) -> dict:
    path = SCENES / scene
    if not re.fullmatch(r"[A-Za-z0-9_]{5,80}\.tif", scene) or not path.is_file():
        raise HTTPException(404, "scene not found")
    if not (0 < radius_km <= MAX_RADIUS_KM and -80 <= lat <= 84 and -180 <= lon <= 180):
        raise HTTPException(422, "invalid region")
    im = await _image(request)
    return await run_in_threadpool(_run, im, _region, path, lat, lon, radius_km)
