"""Earth Engine access: init, retries, slot images and tiled downloads.

Spec: Processing rules (Native grids, Tiling), Image Selection and Coverage
(mosaic every image in the slot) and Error Handling.
"""

from __future__ import annotations

import json
import os
import socket
import sys
import time
from pathlib import Path

import ee
import numpy as np

from .errors import InputError, NetworkError
from .grid import Grid, fix_gee_wkt, plan_tiles

SETUP_HELP = (
    "Earth Engine is not set up. Run `earthengine authenticate` (or "
    "`python -c \"import ee; ee.Authenticate()\"`), then set gee_project in "
    "config.toml or the EE_PROJECT environment variable to your Earth Engine "
    "Cloud project.")

NET_WAITS = (5, 5)       # 3 attempts, 5 s apart
RATE_WAITS = (5, 10)     # 3 attempts, backoff 5 then 10 s

DTYPE_BYTES = {"float32": 4, "uint8": 1, "int8": 1, "uint16": 2, "int16": 2,
               "uint32": 4, "int32": 4}


class SplitNeeded(Exception):
    pass


class TooBig(NetworkError):
    """GEE still refused a request after max_tile_splits splits."""


NETWORK_HINTS = ("connection", "timed out", "timeout", "name resolution",
                 "getaddrinfo", "nodename nor servname", "max retries exceeded",
                 "temporarily unavailable", "network is unreachable",
                 "service unavailable", "bad gateway", "transporterror",
                 "failed to establish", "remote end closed")


def is_network_error(exc: BaseException) -> bool:
    """True if `exc`, or an exception it was raised from, is a connection
    failure rather than a setup or request problem."""
    seen = set()
    e = exc
    while e is not None and id(e) not in seen:
        seen.add(id(e))
        if isinstance(e, (socket.timeout, TimeoutError, ConnectionError, socket.gaierror)):
            return True
        text = f"{type(e).__name__} {e}".lower()
        if any(s in text for s in NETWORK_HINTS):
            return True
        e = e.__cause__ or e.__context__
    return False


def init(project: str) -> None:
    """Connect to Earth Engine. A connection failure is retried like any
    request and ends as a network error (exit 4); anything else is a setup
    problem (exit 2)."""
    project = project or os.environ.get("EE_PROJECT") or None
    attempt = 0
    while True:
        try:
            if project:
                ee.Initialize(project=project)
            else:
                ee.Initialize()
            ee.Number(1).getInfo()
            return
        except Exception as e:  # noqa: BLE001
            if not is_network_error(e):
                raise InputError(f"{SETUP_HELP}\n  ({e})") from e
            if attempt >= len(NET_WAITS):
                raise NetworkError(
                    f"Network error while connecting to Earth Engine (failed 3 "
                    f"times): {e}\nCheck the internet connection and run the "
                    "same command again.") from e
            print(f"  retrying connecting to Earth Engine in {NET_WAITS[attempt]} s ({e})",
                  file=sys.stderr, flush=True)
            time.sleep(NET_WAITS[attempt])
            attempt += 1


def classify(exc: Exception) -> str:
    msg = str(exc).lower()
    if any(s in msg for s in ("memory limit", "payload", "too large",
                              "request size", "too many pixels")):
        return "split"
    if any(s in msg for s in ("429", "too many concurrent", "rate limit",
                              "quota exceeded", "resource_exhausted")):
        return "rate"
    if any(s in msg for s in ("did not match any bands", "not found",
                              "does not exist", "doesn't exist",
                              "unknown band", "no band named")):
        return "config"
    if any(s in msg for s in ("authenticat", "credential", "not signed up",
                              "no project", "project is not",
                              "permission denied", "caller does not have")):
        return "auth"
    return "network"


def call(fn, what: str):
    """Run one GEE request with the spec's retry rules."""
    waits = None
    attempt = 0
    while True:
        try:
            return fn()
        except (SplitNeeded, InputError):
            raise
        except Exception as e:  # noqa: BLE001
            kind = classify(e)
            if isinstance(e, (socket.timeout, TimeoutError, ConnectionError)):
                kind = "network"
            if kind == "split":
                raise SplitNeeded(str(e)) from e
            if kind == "auth":
                raise InputError(f"{SETUP_HELP}\n  ({e})") from e
            if kind == "config":
                raise InputError(f"bad config while {what}: {e}") from e
            if waits is None:
                waits = RATE_WAITS if kind == "rate" else NET_WAITS
            if attempt >= len(waits):
                raise NetworkError(
                    f"Network error while {what} (failed 3 times): {e}\n"
                    "Files downloaded so far are kept. Run the same command "
                    "again to continue.") from e
            print(f"  retrying {what} in {waits[attempt]} s ({e})",
                  file=sys.stderr, flush=True)
            time.sleep(waits[attempt])
            attempt += 1


def get_info(obj, what: str):
    return call(obj.getInfo, what)


def asset_type(asset_id: str) -> str:
    info = call(lambda: ee.data.getAsset(asset_id), f"looking up {asset_id}")
    return info["type"]


def pixel_dtype(band_info: dict) -> str:
    """Smallest numpy integer type holding a GEE int band's range."""
    t = band_info["data_type"]
    if t.get("precision") != "int":
        return "float32"
    lo, hi = t.get("min", 0), t.get("max", 0)
    for name in ("uint8", "uint16", "uint32") if lo >= 0 else ("int8", "int16", "int32"):
        info = np.iinfo(name)
        if info.min <= lo and hi <= info.max:
            return name
    return "int32" if lo < 0 else "uint32"


def band_dtypes(ds, image_info: dict) -> dict[str, str]:
    """Request type per band from its kind (spec: Band Tables, Kinds)."""
    by_id = {b["id"]: b for b in image_info["bands"]}
    out = {}
    for b, spec in ds.bands.items():
        if b not in by_id:
            raise InputError(f"band '{b}' not found in {ds.collection} "
                             f"(bands: {', '.join(by_id)})")
        out[b] = {"continuous": "float32", "categorical": "uint8",
                  "flag": "uint8"}.get(spec.kind) or pixel_dtype(by_id[b])
    return out


def base_projection(ds, image_info: dict, image: ee.Image):
    """(crs, wkt, transform) of the finest requested band."""
    by_id = {b["id"]: b for b in image_info["bands"]}
    best = min(ds.band_ids, key=lambda b: abs(by_id[b]["crs_transform"][0]))
    crs = by_id[best]["crs"]
    t = tuple(float(v) for v in by_id[best]["crs_transform"])
    wkt = get_info(image.select(best).projection().wkt(),
                   f"reading the {ds.key} projection")
    return crs, fix_gee_wkt(wkt), t


def _cast(img: ee.Image, dtype: str) -> ee.Image:
    return {"float32": img.toFloat, "uint8": img.toUint8, "int8": img.toInt8,
            "uint16": img.toUint16, "int16": img.toInt16,
            "uint32": img.toUint32, "int32": img.toInt32}[dtype]()


def prepare(img: ee.Image, bands: list[str], dtypes: dict, suffix: str = "") -> ee.Image:
    """Requested bands (masked pixels set to 0) plus a `valid` band: 1 where
    no requested band is masked."""
    img = img.select(bands)
    valid = (img.mask().reduce(ee.Reducer.min()).gt(0).unmask(0)
             .toUint8().rename("valid" + suffix))
    parts = [_cast(img.select(b).unmask(0), dtypes[b]).rename(b + suffix)
             for b in bands]
    return ee.Image.cat(parts + [valid])


def select_as(img: ee.Image, bands: list[str], rename: dict | None) -> ee.Image:
    """`bands` of img, read from the band names in `rename` where given
    (e.g. Copernicus GLO-30's DEM band stored as elevation)."""
    if not rename:
        return img.select(bands)
    return img.select([rename.get(b, b) for b in bands], bands)


# Values ee.Reducer.percentile keeps raw (exact) before using a histogram.
PERCENTILE_MAX_RAW = 1000
PERCENTILE_METHOD = f"exact (maxRaw {PERCENTILE_MAX_RAW})"

# NDVI masks (spec: NDVI and VWC), the same bits as process.ndvi_from_slot.
def _bits(img: ee.Image, first: int, width: int = 1) -> ee.Image:
    return img.rightShift(first).bitwiseAnd((1 << width) - 1)


def ndvi_extremes_image(collection: str, aoi, year: int, percentiles) -> ee.Image:
    """ndvi_low / ndvi_high (the ndvi_percentiles) and ndvi_count of one
    calendar year's masked MYD09GA NDVI, per pixel (spec: NDVI and VWC).
    With maxRaw = PERCENTILE_MAX_RAW, ee.Reducer.percentile is exact (a year
    has at most 366 values) and matches np.percentile(method=
    "averaged_inverted_cdf"). Its default maxRaw is much smaller: above it,
    GEE switches to an approximate histogram and the result drifts (~0.001)."""
    col = (ee.ImageCollection(collection)
           .filterDate(f"{year}-01-01", f"{year + 1}-01-01").filterBounds(aoi))

    def ndvi(img):
        b1 = img.select("sur_refl_b01").toFloat()
        b2 = img.select("sur_refl_b02").toFloat()
        st = img.select("state_1km").toInt64()
        qc = img.select("QC_500m").toInt64()
        cloud = _bits(st, 0, 2)
        bad = (cloud.eq(1).Or(cloud.eq(2)).Or(_bits(st, 2).eq(1))
               .Or(_bits(st, 6, 2).eq(3)).Or(_bits(st, 12).eq(1)).Or(_bits(st, 15).eq(1))
               .Or(_bits(qc, 2, 4).neq(0)).Or(_bits(qc, 6, 4).neq(0))
               .Or(b1.lt(0)).Or(b2.lt(0)).Or(b1.add(b2).lte(0)))
        return b2.subtract(b1).divide(b2.add(b1)).updateMask(bad.Not()).rename("ndvi")

    lo, hi = percentiles
    red = ee.Reducer.percentile([lo, hi], ["low", "high"], None, None,
                                PERCENTILE_MAX_RAW).combine(
        ee.Reducer.count(), sharedInputs=True)
    return col.map(ndvi).reduce(red)        # ndvi_low, ndvi_high, ndvi_count


def slot_mosaic(collection: str, aoi, t0_ms: int, t1_ms: int) -> ee.Image:
    """Every image in the slot that intersects the AOI, newest on top."""
    col = (ee.ImageCollection(collection).filterDate(t0_ms, t1_ms)
           .filterBounds(aoi).sort("system:time_start"))
    return col.mosaic()


def _compute(image: ee.Image, grid: Grid, what: str):
    a, b, c, d, e, f = grid.transform
    req = {
        "expression": image,
        "fileFormat": "NUMPY_NDARRAY",
        "grid": {
            "dimensions": {"width": grid.width, "height": grid.height},
            "affineTransform": {"scaleX": a, "shearX": b, "translateX": c,
                                "shearY": d, "scaleY": e, "translateY": f},
            "crsCode": grid.crs,
        },
    }
    return call(lambda: ee.data.computePixels(req), what)


def _tile_meta(grid: Grid, nd: dict) -> dict:
    return {"names": dict(nd), "grid": {"crs": grid.crs, "width": grid.width,
                                        "height": grid.height,
                                        "transform": [float(v) for v in grid.transform]}}


def _read_tile(part: Path, grid: Grid, nd: dict):
    """A saved tile's arrays, or None if missing, unreadable, or saved for a
    different tile (another window, plan or band list; spec: Tiling)."""
    if part is None or not part.exists():
        return None
    try:
        with np.load(part, allow_pickle=False) as z:
            meta = json.loads(str(z["__meta__"]))
            want = _tile_meta(grid, nd)
            if (meta.get("names") != want["names"] or
                    meta.get("grid", {}).get("crs") != grid.crs or
                    (meta["grid"]["width"], meta["grid"]["height"]) != (grid.width, grid.height) or
                    not np.allclose(meta["grid"]["transform"], want["grid"]["transform"],
                                    rtol=0, atol=1e-9)):
                return None
            return {n: z[n] for n in nd}
    except Exception:  # noqa: BLE001 - a broken tile is downloaded again
        return None


def _fetch_split(image, grid: Grid, nd: dict, what, depth, max_splits, part: Path | None,
                 save: bool = True):
    """Download one tile (`nd`: band name -> data type), splitting it 2 x 2
    on a GEE size or memory error. Saved as `part` when given and `save`;
    split quarters are always saved when `part` is given."""
    names = list(nd)
    saved = _read_tile(part, grid, nd)
    if saved is not None:
        return saved
    try:
        arr = _compute(image, grid, what)
        out = {n: np.asarray(arr[n]) for n in names}
    except SplitNeeded as e:
        if depth >= max_splits or (grid.width < 2 and grid.height < 2):
            raise TooBig(
                f"GEE refused {what} even after {depth} tile splits: {e}") from e
        hr, hc = max(grid.height // 2, 1), max(grid.width // 2, 1)
        pieces = {}
        for i, (r0, r1) in enumerate([(0, hr), (hr, grid.height)]):
            for j, (c0, c1) in enumerate([(0, hc), (hc, grid.width)]):
                if r1 <= r0 or c1 <= c0:
                    continue
                sub_part = (part.with_name(f"{part.stem}_{i}{j}.npz")
                            if part is not None else None)
                pieces[(r0, r1, c0, c1)] = _fetch_split(
                    image, grid.subgrid(r0, r1, c0, c1), nd, what,
                    depth + 1, max_splits, sub_part)
        out = {}
        for n in names:
            first = next(iter(pieces.values()))[n]
            full = np.zeros(grid.shape, dtype=first.dtype)
            for (r0, r1, c0, c1), p in pieces.items():
                full[r0:r1, c0:c1] = p[n]
            out[n] = full
        return out
    if part is not None and save:
        part.parent.mkdir(parents=True, exist_ok=True)
        tmp = part.with_name(part.name + ".part")
        with open(tmp, "wb") as fh:
            np.savez(fh, __meta__=np.array(json.dumps(_tile_meta(grid, nd))), **out)
        os.replace(tmp, part)
    return out


def fetch(image: ee.Image, grid: Grid, names_dtypes: dict[str, str], what: str,
          max_mb: float, max_splits: int, part_prefix: Path | None = None):
    """Download `image` on `grid`, tiling to stay under max_request_mb.
    Tiles are kept as `{prefix without .npz}.tile_{row}_{col}.npz` until the
    caller has written its file. A window small enough for one request is
    tile (0, 0): it is not saved itself, but if GEE refuses it, its split
    quarters are (`.tile_0_0_{r}{c}.npz`), so a failure part way through
    does not re-download the quarters already fetched.
    Returns ({band: array}, [tile files])."""
    bpp = sum(DTYPE_BYTES[t] for t in names_dtypes.values())
    tiles = plan_tiles(grid, bpp, int(max_mb * 1024 * 1024))
    names = list(names_dtypes)

    def tile_path(i, j):
        if part_prefix is None:
            return None
        return part_prefix.with_name(f"{part_prefix.stem}.tile_{i}_{j}.npz")

    if len(tiles) == 1:
        out = _fetch_split(image, grid, names_dtypes, what, 0, max_splits,
                           tile_path(0, 0), save=False)
        return out, tile_files(part_prefix)
    out = {n: np.zeros(grid.shape, dtype=t) for n, t in names_dtypes.items()}
    for (i, j, r0, r1, c0, c1) in tiles:
        piece = _fetch_split(image, grid.subgrid(r0, r1, c0, c1), names_dtypes,
                             f"{what} (tile {i},{j})", 0, max_splits, tile_path(i, j))
        for n in names:
            out[n][r0:r1, c0:c1] = piece[n]
    return out, tile_files(part_prefix)


def tile_files(prefix: Path | None) -> list[Path]:
    """Tile files of the file `prefix` (including split quarters)."""
    if prefix is None:
        return []
    return sorted(prefix.parent.glob(prefix.stem + ".tile_*.npz"))


def list_minutes(collection: str, aoi, t0_ms: int, t1_ms: int, what: str) -> list[int]:
    col = ee.ImageCollection(collection).filterDate(t0_ms, t1_ms).filterBounds(aoi)
    ms = get_info(col.aggregate_array("system:time_start"), what)
    return sorted({int(m) // 60000 for m in ms})


def edge_minute(collection: str, aoi, newest: bool, what: str) -> int | None:
    col = (ee.ImageCollection(collection).filterBounds(aoi)
           .limit(1, "system:time_start", not newest))
    ms = get_info(col.aggregate_array("system:time_start"), what)
    return int(ms[0]) // 60000 if ms else None


def image_info(image: ee.Image, what: str) -> dict:
    return get_info(image, what)


def first_image(collection: str, aoi, t0_ms=None, t1_ms=None) -> ee.Image:
    col = ee.ImageCollection(collection).filterBounds(aoi)
    if t0_ms is not None:
        col = col.filterDate(t0_ms, t1_ms)
    return ee.Image(col.sort("system:time_start").first())
