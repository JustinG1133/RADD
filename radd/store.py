"""Raw files and the raw file cache (spec: File Specifications step 4, Raw
File Cache). Every file is written to `.part` and renamed when complete."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import numpy as np

from .config import collection_version


class Paths:
    def __init__(self, root: Path, aoi: str, ghash: str):
        self.root = Path(root)
        self.aoi = aoi
        self.ghash = ghash
        self.ancillary = self.root / "ancillary"

    @property
    def scene_dir(self) -> Path:
        return self.ancillary / "scene" / self.aoi

    def raw(self, key: str, yyyymmdd: str) -> Path:
        return (self.ancillary / "raw" / f"{self.aoi}_{self.ghash}" / key /
                f"{yyyymmdd}.npz")

    def cache_dir(self, folder: str) -> Path:
        return self.ancillary / "cache" / folder / self.aoi

    # Cache names end in {req_hash}, so a different native window or band
    # list is a new file and a cache file is never overwritten (spec: File
    # Names, Raw File Cache).
    def annual(self, folder: str, collection: str, year: int, rhash: str) -> Path:
        v = collection_version(collection)
        return self.cache_dir(folder) / f"{v}_{year}_{self.ghash}_{rhash}.npz"

    def ndvi_extremes(self, folder: str, collection: str, year: int, rhash: str) -> Path:
        v = collection_version(collection)
        return self.cache_dir(folder) / f"{v}_ndviext_{year}_{self.ghash}_{rhash}.npz"

    def static(self, folder: str, collection: str, rhash: str) -> Path:
        v = collection_version(collection)
        return self.cache_dir(folder) / f"{v}_{self.ghash}_{rhash}.npz"

    def gapmask(self, folder: str, collection: str, year: int, rhash: str) -> Path:
        v = collection_version(collection)
        return self.cache_dir(folder) / f"{v}_gapmask_{year}_{self.ghash}_{rhash}.npz"


def request_hash(bands: list[str], dtypes: dict, grid, extra: dict | None = None) -> str:
    """{req_hash}: first 8 hex digits of the SHA-256 of the request's band
    list, data types and native window, plus `extra` settings that change the
    file's contents (the NDVI extremes' percentiles; spec: File Names)."""
    req = {"bands": list(bands), "dtypes": dict(dtypes),
           "grid": {"crs": grid.crs, "transform": [float(v) for v in grid.transform],
                    "width": int(grid.width), "height": int(grid.height)}}
    if extra:
        req.update(extra)
    return hashlib.sha256(json.dumps(req, sort_keys=True).encode()).hexdigest()[:8]


def dem_folder(collection: str) -> str:
    return "dem_" + collection.lower().replace("/", "_")


def save(path: Path, meta: dict, arrays: dict[str, np.ndarray]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    with open(tmp, "wb") as fh:
        np.savez_compressed(fh, __meta__=np.array(json.dumps(meta, sort_keys=True)),
                            **arrays)
    os.replace(tmp, path)


def load(path: Path):
    """(meta, arrays) or (None, None) if missing or unreadable."""
    if not path.exists():
        return None, None
    try:
        with np.load(path, allow_pickle=False) as z:
            meta = json.loads(str(z["__meta__"]))
            arrays = {k: z[k] for k in z.files if k != "__meta__"}
        return meta, arrays
    except Exception:  # noqa: BLE001 - a broken file is simply re-downloaded
        return None, None


def remove(paths) -> None:
    for p in paths:
        try:
            Path(p).unlink()
        except FileNotFoundError:
            pass
