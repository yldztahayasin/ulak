"""Semantic relevance score of a report: logistic regression over its multilingual embedding (bge-m3).

Trained by evals/relevance/train.py on hand-labelled reports. The score is a filter value, not a probability that
the content is true. Changing the input text or the embedding model requires retraining and a new version."""

from __future__ import annotations

import json
import math
from pathlib import Path

_MODEL = json.loads(Path(__file__).with_name("relevance_model.json").read_text(encoding="utf-8"))
VERSION: str = _MODEL["version"]
EMBEDDING: str = _MODEL["embedding"]
_COEF: list[float] = _MODEL["coef"]
DEFAULT_THRESHOLD = 0.5
BODY_CHARS, MAX_CHARS = 400, 500


def model_input(title: str | None, body: str) -> str:
    """body: cleaned text without the title."""
    return f"{title or ''}\n{body[:BODY_CHARS]}"[:MAX_CHARS]


def score(vector: list[float]) -> float | None:
    """0..1; None when the vector is not from the embedding model the weights belong to, or is unusable."""
    norm = math.sqrt(sum(v * v for v in vector))
    if len(vector) != len(_COEF) or not norm or not math.isfinite(norm):
        return None
    z = _MODEL["intercept"] + sum(c * v for c, v in zip(_COEF, vector, strict=True)) / norm
    return round(1 / (1 + math.exp(-max(-30.0, min(30.0, z)))), 3)
