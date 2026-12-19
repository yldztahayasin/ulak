"""Train app/ai/relevance_model.json (logistic regression over bge-m3 embeddings) from labels.jsonl.

Run on a developer machine with Ollama; scikit-learn/numpy are not runtime dependencies:
    python evals/relevance/train.py            # measure only
    python evals/relevance/train.py --write    # also write the model (trained on train + test)
Labels: 1 strategic, 0 not, -1 debatable (never used). Test splits were drawn at random and labelled without seeing
scores: "test" from all reports, "topic_test" from reports about Türkiye, Greece, Cyprus and Syria. They are measured
with a model trained on "train" only and without the headline rule of pipeline.cheap_verdict.
"""

import json
import pathlib
import sys
import urllib.request

import numpy as np
from sklearn.linear_model import LogisticRegression

HERE = pathlib.Path(__file__).parent
OUT = HERE.parents[1] / "app" / "ai" / "relevance_model.json"
VERSION = "rel-v2"
THRESHOLD = 0.5


def embed(texts: list[str]) -> np.ndarray:
    out = []
    for i in range(0, len(texts), 16):
        body = json.dumps({"model": "bge-m3", "input": texts[i : i + 16]}).encode()
        req = urllib.request.Request("http://127.0.0.1:11434/api/embed", body, {"Content-Type": "application/json"})
        out += json.load(urllib.request.urlopen(req, timeout=120))["embeddings"]  # noqa: S310
    return np.array(out)


def fit(x, y) -> LogisticRegression:
    return LogisticRegression(C=10, max_iter=3000).fit(x, y)


rows = [json.loads(line) for line in (HERE / "labels.jsonl").open(encoding="utf-8")]
rows = [r for r in rows if r["label"] >= 0]
X, y = embed([r["text"] for r in rows]), np.array([r["label"] for r in rows])
split = np.array([r["split"] for r in rows])
train = split == "train"
passed = fit(X[train], y[train]).predict_proba(X)[:, 1] >= THRESHOLD
for name in ("test", "topic_test"):
    t = split == name
    precision, recall = y[t & passed].mean(), passed[t & (y == 1)].mean()
    print(f"train {train.sum()}, {name} {t.sum()}: precision {precision:.3f}, recall {recall:.3f}")
if "--write" in sys.argv:
    m = fit(X, y)
    model = {
        "version": VERSION,
        "embedding": "bge-m3",
        "intercept": round(float(m.intercept_[0]), 5),
        "coef": [round(float(c), 5) for c in m.coef_[0]],
    }
    OUT.write_text(json.dumps(model) + "\n", encoding="utf-8")
    print("written", OUT)
