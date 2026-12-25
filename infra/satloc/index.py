"""One-off: descriptors of the EarthLoc 2021 tiles. python index.py /raw /index   (resumes where it stopped)"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import net
import numpy as np
import torch
from PIL import Image

BATCH = 32


class Tiles(torch.utils.data.Dataset):
    def __init__(self, root, names):
        self.root, self.names = root, names

    def __len__(self):
        return len(self.names)

    def __getitem__(self, i):
        with Image.open(self.root / self.names[i]) as im:
            return net.to_input(im)


def main(raw: Path, out: Path) -> None:
    torch.set_num_threads(int(os.environ.get("SATLOC_THREADS", "8")))
    listing = out / "names.json"
    if listing.exists():
        names = json.loads(listing.read_text())
    else:
        names = sorted(str(p.relative_to(raw)) for p in (raw / "database").glob("2021_*/*/*.jpg") if p.name[0] != ".")
        listing.write_text(json.dumps(names))
    done_file = out / "done.txt"
    done = int(done_file.read_text()) if done_file.exists() else 0
    path = out / "desc.npy"
    mode = "r+" if path.exists() else "w+"
    desc = np.lib.format.open_memmap(path, mode=mode, dtype=np.float16, shape=(len(names), net.DIM))
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    model = net.load(raw / "best_trained_model.pt").to(dev, memory_format=torch.channels_last)
    ds = torch.utils.data.Subset(Tiles(raw, names), range(done, len(names)))
    t = time.time()
    for k, x in enumerate(torch.utils.data.DataLoader(ds, batch_size=BATCH, num_workers=6)):
        with torch.autocast(dev, dtype=torch.bfloat16, enabled=dev == "cuda"):  # as in the original evaluation
            d = model(x.to(dev, memory_format=torch.channels_last))
        d = d.float().cpu().numpy()
        desc[done : done + len(d)] = d
        done += len(d)
        if k % 50 == 0 or done == len(names):
            desc.flush()
            done_file.write_text(str(done))
            print(done, "/", len(names), round(time.time() - t), "s", flush=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
