"""OSV-5M cell scores over HTTP, internal network only (compose profile "geoml").

POST /predict (raw image bytes) -> {"cells": [[index, score], ...]} — the top cells of the classifier, softmax
scores. The service holds no cell coordinates and computes no point; the backend maps cells to countries.
Loads safetensors only (never a pickle).
"""

from __future__ import annotations

import io
import os
import threading
from pathlib import Path

import torch
from fastapi import FastAPI, HTTPException, Request
from PIL import Image
from safetensors.torch import load_file

from net import CellClassifier, preprocess

MODEL_DIR = Path(os.environ.get("OSV5M_DIR", "/models"))
MAX_BYTES = 20_000_000
TOP_CELLS = 300
Image.MAX_IMAGE_PIXELS = 40_000_000

torch.set_num_threads(int(os.environ.get("OSV5M_THREADS", "4")))
app = FastAPI(title="osv5m-cells", docs_url=None, redoc_url=None, openapi_url=None)
_model: CellClassifier | None = None
_lock = threading.Lock()


def model() -> CellClassifier:
    global _model
    with _lock:
        if _model is None:
            m = CellClassifier(MODEL_DIR / "clip_config.json")
            m.load_state_dict(load_file(MODEL_DIR / "osv5m_cells.safetensors"), strict=True)
            _model = m.eval()
    return _model


@app.get("/health")
def health() -> dict:
    ok = (MODEL_DIR / "osv5m_cells.safetensors").exists() and (MODEL_DIR / "clip_config.json").exists()
    return {"status": "ok" if ok else "missing_weights", "loaded": _model is not None}


@app.post("/predict")
async def predict(request: Request) -> dict:
    data = await request.body()
    if not data or len(data) > MAX_BYTES:
        raise HTTPException(413 if data else 400, "image required (max 20 MB)")
    try:
        with Image.open(io.BytesIO(data)) as im:
            x = preprocess(im)
    except (OSError, Image.DecompressionBombError) as exc:
        raise HTTPException(422, f"not an image: {exc}") from exc
    probs = torch.softmax(model()(x)[0].float(), dim=-1)
    top = torch.topk(probs, TOP_CELLS)
    return {"cells": [[int(i), round(float(p), 6)] for p, i in zip(top.values, top.indices, strict=True)]}
