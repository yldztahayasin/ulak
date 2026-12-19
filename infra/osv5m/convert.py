"""One-off: pickle checkpoint -> safetensors. Run with NO network (docker compose run --rm --network none ...).

torch.load(weights_only=True) uses PyTorch's restricted unpickler: only tensors, containers and primitive types
are reconstructed; any other global in the pickle makes loading fail instead of executing code. Only the CLIP
backbone and the cell classifier are written; the regression head is dropped on purpose.

    python convert.py /models/raw/pytorch_model.bin /models/clip_config.json /models/osv5m_cells.safetensors
"""

from __future__ import annotations

import hashlib
import sys
from collections import Counter
from pathlib import Path

import torch
from safetensors.torch import load_file, save_file

from net import CellClassifier


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def pick(sd: dict, marker: str) -> tuple[str, dict]:
    """The checkpoint holds the same tensors under several prefixes (Geolocalizer aliases model.backbone as
    backbone, ...). Take the shortest prefix that ends right before `marker`."""
    prefixes = Counter(k[: k.index(marker)] for k in sd if marker in k)
    if not prefixes:
        raise SystemExit(f"no key contains {marker!r}")
    prefix = min(prefixes, key=len)
    return prefix, {k[len(prefix) + len(marker) :]: v for k, v in sd.items() if k.startswith(prefix + marker)}


def main(src: str, clip_cfg: str, dst: str) -> int:
    src_p = Path(src)
    digest = sha256(src_p)
    sd = torch.load(src_p, map_location="cpu", weights_only=True, mmap=True)
    if "state_dict" in sd and isinstance(sd["state_dict"], dict):
        sd = sd["state_dict"]
    bad = [k for k, v in sd.items() if not isinstance(v, torch.Tensor)]
    if bad:
        raise SystemExit(f"non-tensor entries: {bad[:5]}")
    print(f"{len(sd)} tensors; prefixes:", sorted(Counter(k.split('.')[0] for k in sd).items()))
    p1, clip = pick(sd, "clip.")
    p2, classif = pick(sd, "classif.")
    print(f"backbone prefix {p1!r}: {len(clip)} tensors; classifier prefix {p2!r}: {len(classif)} tensors")

    model = CellClassifier(Path(clip_cfg))
    out = {f"clip.{k}": v.contiguous().clone() for k, v in clip.items()}
    out |= {f"classif.{k}": v.contiguous().clone() for k, v in classif.items()}
    missing, unexpected = model.load_state_dict(out, strict=False)
    # position_ids is a non-persistent buffer in recent transformers versions
    unexpected = [k for k in unexpected if not k.endswith("position_ids")]
    if missing or unexpected:
        raise SystemExit(f"state dict mismatch: missing={missing[:10]} unexpected={unexpected[:10]}")
    out = {k: v for k, v in out.items() if not k.endswith("position_ids")}
    save_file(out, dst, metadata={"source": "osv5m/baseline pytorch_model.bin", "source_sha256": digest})
    # round trip: the service will load exactly this
    model2 = CellClassifier(Path(clip_cfg))
    model2.load_state_dict(load_file(dst), strict=True)
    print(f"wrote {dst} ({Path(dst).stat().st_size} bytes), source sha256 {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
