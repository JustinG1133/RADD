"""Download slots for each dataset and score their AOI coverage.

Spec: File Specifications step 4, Raw File Cache, Image Selection and
Coverage, Land Cover Year (latest-year rule) and Terrain (3DEP / Copernicus
GLO-30).
"""

from __future__ import annotations

import datetime as dt
import sys
from dataclasses import dataclass, field
from pathlib import Path

import ee
import numpy as np

from . import gee, store
from .config import DatasetSpec
from .errors import DataNotAvailable, InputError
from .grid import (LATTICE_TOLERANCE_PX, Grid, aoi_pixel_mask, grid_outline,
                   lattice_offset_px, native_window, project_polygon)
from .timeslots import SlotPlan, fmt, minute_to_date

MAX_BANDS_PER_REQUEST = 100


def warn(msg: str) -> None:
    print(f"WARNING: {msg}", file=sys.stderr, flush=True)


def info(msg: str) -> None:
    print(msg, flush=True)


@dataclass
class Slot:
    label: str
    present: bool
    valid: np.ndarray | None = None
    bands: dict = field(default_factory=dict)
    coverage: float = 0.0
    dropped: bool = True

    def value(self, band: str) -> np.ndarray | None:
        """Band as float32 with NaN where the source has no data; None for a
        missing or dropped slot."""
        if not self.present or self.dropped:
            return None
        v = self.bands[band].astype(np.float32)
        v[~self.valid] = np.nan
        return v

    def raw(self, band: str) -> np.ndarray | None:
        if not self.present or self.dropped:
            return None
        return self.bands[band]


@dataclass
class Source:
    """What a run knows about one dataset before downloading pixels."""
    ds: DatasetSpec
    collection: str
    folder: str
    grid: Grid
    dtypes: dict
    aoi_mask: np.ndarray
    gap: np.ndarray | None = None          # True = pixel ever has data
    plan: SlotPlan | None = None
    latest: int | None = None              # minutes
    earliest: int | None = None
    rename: dict | None = None             # stored band -> source band (fallback DEM)

    @property
    def rhash(self) -> str:
        """{req_hash} of this source's cache files (spec: File Names)."""
        return store.request_hash(self.ds.band_ids, self.dtypes, self.grid)


@dataclass
class Ctx:
    cfg: object
    paths: store.Paths
    vertices: list
    aoi: object                            # ee.Geometry
    min_cov: float
    target: Grid                           # target_grid for /resampled

    @property
    def max_mb(self):
        return self.cfg["max_request_mb"]

    @property
    def max_splits(self):
        return self.cfg["max_tile_splits"]


def coverage(valid: np.ndarray | None, aoi_mask: np.ndarray, gap: np.ndarray | None) -> float:
    considered = aoi_mask if gap is None else (aoi_mask & gap)
    n = int(considered.sum())
    if valid is None or n == 0:
        return 0.0
    return float((valid & considered).sum() / n)


def _source(ctx: Ctx, ds: DatasetSpec, collection: str, folder: str,
            image: ee.Image, rename: dict | None = None) -> Source:
    image = gee.select_as(image, ds.band_ids, rename)
    inf = gee.image_info(image, f"reading {ds.key} band information")
    if not inf or not inf.get("bands"):
        raise DataNotAvailable(f"{ds.key}: no image of {collection} covers the AOI.")
    dtypes = gee.band_dtypes(ds, inf)
    crs, wkt, t = gee.base_projection(ds, inf, image)
    poly = project_polygon(ctx.vertices, wkt)
    # The window covers the AOI and the target_grid footprint, so edge pixels
    # of /resampled have source pixels under them.
    extent = poly.union(grid_outline(ctx.target, wkt))
    grid = native_window(crs, wkt, t, extent)
    return Source(ds=ds, collection=collection, folder=folder, grid=grid,
                  dtypes=dtypes, aoi_mask=aoi_pixel_mask(grid, poly), rename=rename)


def _meta_ok(meta, src: Source) -> bool:
    """A saved file is reused only if it was downloaded from the same
    collection with the same bands, data types and native grid (spec: File
    Specifications step 4)."""
    return (meta is not None and meta.get("collection") == src.collection and
            meta.get("bands") == src.ds.band_ids and
            meta.get("dtypes") == src.dtypes and
            Grid.from_dict(meta["grid"]).same_as(src.grid))


def _meta(src: Source, **extra) -> dict:
    return {"bands": src.ds.band_ids, "dtypes": src.dtypes,
            "grid": src.grid.to_dict(), "collection": src.collection, **extra}


def _score(src: Source, label: str, valid: np.ndarray | None, arrays: dict,
           min_cov: float, gap=None) -> Slot:
    cov = coverage(valid, src.aoi_mask, gap)
    return Slot(label=label, present=valid is not None, valid=valid,
                bands=arrays, coverage=cov, dropped=cov < min_cov)


# ---------------------------------------------------------------- time series

def describe_timeseries(ctx: Ctx, ds: DatasetSpec) -> Source:
    """Record edges and slot phase. The grid is filled in by `attach_grid`."""
    latest = gee.edge_minute(ds.collection, ctx.aoi, True, f"querying {ds.key}")
    earliest = gee.edge_minute(ds.collection, ctx.aoi, False, f"querying {ds.key}")
    if latest is None:
        raise DataNotAvailable(f"{ds.key}: {ds.collection} has no images over the AOI.")
    plan = SlotPlan(ds.step_minutes, latest % ds.step_minutes)
    src = Source(ds=ds, collection=ds.collection, folder=ds.key, grid=None,
                 dtypes={}, aoi_mask=None, plan=plan, latest=latest,
                 earliest=earliest)
    return src


def attach_grid(ctx: Ctx, src: Source, near_ms: tuple[int, int]) -> None:
    img = gee.first_image(src.collection, ctx.aoi, *near_ms)
    full = _source(ctx, src.ds, src.collection, src.folder, img)
    src.grid, src.dtypes, src.aoi_mask = full.grid, full.dtypes, full.aoi_mask


def fetch_gapmask(ctx: Ctx, src: Source) -> np.ndarray:
    """Pixels with data in any image of coverage_reference_year (the
    dataset's own, if its table sets one)."""
    year = int(src.ds.coverage_reference_year or ctx.cfg["coverage_reference_year"])
    path = ctx.paths.gapmask(src.folder, src.collection, year, src.rhash)
    meta, arrays = store.load(path)
    if _meta_ok(meta, src):
        return arrays["has_data"].astype(bool)
    col = (ee.ImageCollection(src.collection)
           .filterDate(f"{year}-01-01", f"{year + 1}-01-01")
           .filterBounds(ctx.aoi).select(src.ds.band_ids))
    n = gee.get_info(col.size(), f"counting {src.ds.key} images in {year}")
    if n == 0:
        raise InputError(
            f"{src.ds.key} has no images in coverage_reference_year {year}; "
            "pick a year every dataset covers.")
    info(f"  {src.ds.key}: gap mask from {n} images in {year}")

    def has_data(c):
        return (c.map(lambda i: i.mask().reduce(ee.Reducer.min()).gt(0))
                .max().unmask(0).toUint8().rename("has_data"))

    what = f"downloading the {src.ds.key} gap mask"
    try:
        out, parts = gee.fetch(has_data(col), src.grid, {"has_data": "uint8"},
                               what, ctx.max_mb, ctx.max_splits, path)
        mask = out["has_data"].astype(bool)
    except gee.TooBig:
        # Too many images for one request: OR the months together locally.
        info(f"  {src.ds.key}: gap mask too large for one request; by month")
        # The failed whole-year attempt's tiles are removed with the file.
        mask, parts = np.zeros(src.grid.shape, bool), gee.tile_files(path)
        for m in range(1, 13):
            t0 = f"{year}-{m:02d}-01"
            t1 = f"{year + (m == 12)}-{(m % 12) + 1:02d}-01"
            sub = col.filterDate(t0, t1)
            out, p = gee.fetch(has_data(sub), src.grid, {"has_data": "uint8"},
                               f"{what} ({t0[:7]})", ctx.max_mb, ctx.max_splits)
            mask |= out["has_data"].astype(bool)
    store.save(path, _meta(src, year=year), {"has_data": mask.astype(np.uint8)})
    store.remove(parts)
    return mask


def fetch_timeseries(ctx: Ctx, src: Source, stamps: set[int]) -> tuple[dict, list[Path]]:
    """Slots for every needed nominal stamp. Returns ({stamp: Slot}, raw files)."""
    plan, ds = src.plan, src.ds
    if not stamps:
        return {}, []
    t0 = plan.window_ms(min(stamps))[0]
    t1 = plan.window_ms(max(stamps))[1]
    present = {plan.nominal(m) for m in
               gee.list_minutes(src.collection, ctx.aoi, t0, t1, f"listing {ds.key} images")}
    by_day: dict[dt.date, list[int]] = {}
    for s in sorted(stamps):
        by_day.setdefault(minute_to_date(s), []).append(s)

    slots: dict[int, Slot] = {}
    raw_files = []
    for day, day_stamps in sorted(by_day.items()):
        need = [s for s in day_stamps if s in present]
        for s in day_stamps:
            if s not in present:
                slots[s] = Slot(label=fmt(s), present=False)
        if not need:
            continue
        path = ctx.paths.raw(ds.key, day.strftime("%Y%m%d"))
        raw_files.append(path)
        meta, arrays = store.load(path)
        stored = list(meta["stamps"]) if _meta_ok(meta, src) else []
        if not set(need) <= set(stored):
            keep = sorted(set(need) | set(stored))
            info(f"  {ds.key} {day}: downloading {len(keep)} slot(s)")
            arrays = _download_stamps(ctx, src, keep, path)
            stored = keep
            store.save(path, _meta(src, stamps=stored), arrays)
            store.remove(path.parent.glob(f"{path.stem}*.tile_*.npz"))
        idx = {s: i for i, s in enumerate(stored)}
        for s in need:
            i = idx[s]
            valid = arrays["valid"][i].astype(bool)
            bands = {b: arrays[b][i] for b in ds.band_ids}
            slots[s] = _score(src, fmt(s), valid, bands, ctx.min_cov, src.gap)
    return slots, raw_files


def _download_stamps(ctx: Ctx, src: Source, stamps: list[int], path: Path) -> dict:
    ds, plan = src.ds, src.plan
    per_req = max(1, MAX_BANDS_PER_REQUEST // (len(ds.band_ids) + 1))
    stacks = {b: [] for b in ds.band_ids}
    stacks["valid"] = []
    for k in range(0, len(stamps), per_req):
        chunk = stamps[k:k + per_req]
        parts, names = [], {}
        for i, s in enumerate(chunk):
            t0, t1 = plan.window_ms(s)
            mos = gee.slot_mosaic(src.collection, ctx.aoi, t0, t1)
            parts.append(gee.prepare(mos, ds.band_ids, src.dtypes, f"__{i}"))
            for b in ds.band_ids:
                names[f"{b}__{i}"] = src.dtypes[b]
            names[f"valid__{i}"] = "uint8"
        img = ee.Image.cat(parts)
        # Tiles are {day}.tile_{row}_{col}.npz, or {day}_{k}.tile_{row}_{col}.npz
        # for the request that starts at image k (spec: File Names).
        prefix = path.with_name(f"{path.stem}_{k}{path.suffix}" if k else path.name)
        out, tile_parts = gee.fetch(img, src.grid, names,
                                    f"downloading {ds.key} {fmt(chunk[0])[:10]}",
                                    ctx.max_mb, ctx.max_splits, prefix)
        for i in range(len(chunk)):
            for b in ds.band_ids:
                stacks[b].append(out[f"{b}__{i}"])
            stacks["valid"].append(out[f"valid__{i}"])
    return {k: np.stack(v) for k, v in stacks.items()}


# --------------------------------------------------------------------- annual

def describe_annual(ctx: Ctx, ds: DatasetSpec) -> tuple[Source, list[int]]:
    ms = gee.get_info(ee.ImageCollection(ds.collection).filterBounds(ctx.aoi)
                      .aggregate_array("system:time_start"),
                      f"listing {ds.key} years")
    years = sorted({dt.datetime.fromtimestamp(m / 1000, dt.timezone.utc).year for m in ms}
                   if ms else set())
    if not years:
        raise DataNotAvailable(f"{ds.key}: {ds.collection} has no images over the AOI.")
    img = gee.first_image(ds.collection, ctx.aoi,
                          *_year_ms(years[-1]))
    src = _source(ctx, ds, ds.collection, ds.key, img)
    return src, years


def _year_ms(y: int):
    a = int(dt.datetime(y, 1, 1, tzinfo=dt.timezone.utc).timestamp() * 1000)
    b = int(dt.datetime(y + 1, 1, 1, tzinfo=dt.timezone.utc).timestamp() * 1000)
    return a, b


def fetch_year(ctx: Ctx, src: Source, year: int) -> Slot:
    path = ctx.paths.annual(src.folder, src.collection, year, src.rhash)
    meta, arrays = store.load(path)
    if not _meta_ok(meta, src):
        info(f"  {src.ds.key} {year}: downloading")
        mos = gee.slot_mosaic(src.collection, ctx.aoi, *_year_ms(year))
        img = gee.prepare(mos, src.ds.band_ids, src.dtypes)
        names = {**src.dtypes, "valid": "uint8"}
        arrays, parts = gee.fetch(img, src.grid, names,
                                  f"downloading {src.ds.key} {year}",
                                  ctx.max_mb, ctx.max_splits, path)
        store.save(path, _meta(src, year=year), arrays)
        store.remove(parts)
    valid = arrays["valid"].astype(bool)
    return _score(src, str(year), valid, {b: arrays[b] for b in src.ds.band_ids},
                  ctx.min_cov, src.gap)


# ---------------------------------------------------------------- NDVI extremes

EXTREME_BANDS = {"ndvi_low": "float32", "ndvi_high": "float32", "ndvi_count": "uint16"}


def fetch_ndvi_extremes(ctx: Ctx, src: Source, year: int, percentiles) -> dict:
    """The previous-year NDVI extremes for VWC: {ndvi_low, ndvi_high,
    ndvi_count} on the MYD09GA native window, from the cache or GEE (spec:
    NDVI and VWC). ndvi_low / ndvi_high are NaN and ndvi_count 0 where the
    year has no valid NDVI."""
    pct = [float(p) for p in percentiles]
    extra = {"percentiles": pct, "percentile_method": gee.PERCENTILE_METHOD}
    rhash = store.request_hash(list(EXTREME_BANDS), EXTREME_BANDS, src.grid, extra)
    path = ctx.paths.ndvi_extremes(src.folder, src.collection, year, rhash)
    meta, arrays = store.load(path)
    ok = (meta is not None and meta.get("collection") == src.collection and
          meta.get("bands") == list(EXTREME_BANDS) and meta.get("dtypes") == EXTREME_BANDS and
          meta.get("percentiles") == pct and
          meta.get("percentile_method") == gee.PERCENTILE_METHOD and
          Grid.from_dict(meta["grid"]).same_as(src.grid))
    if not ok:
        info(f"  {src.ds.key}: NDVI extremes of {year} (computed in GEE)")
        img = gee.prepare(gee.ndvi_extremes_image(src.collection, ctx.aoi, year, pct),
                          list(EXTREME_BANDS), EXTREME_BANDS)
        names = {**EXTREME_BANDS, "valid": "uint8"}
        arrays, parts = gee.fetch(img, src.grid, names,
                                  f"computing {src.ds.key} NDVI extremes of {year}",
                                  ctx.max_mb, ctx.max_splits, path)
        meta = {"collection": src.collection, "bands": list(EXTREME_BANDS),
                "dtypes": EXTREME_BANDS, "grid": src.grid.to_dict(),
                **extra, "year": year}
        store.save(path, meta, arrays)
        store.remove(parts)
    valid = arrays["valid"].astype(bool)
    count = np.where(valid, arrays["ndvi_count"], 0).astype(np.uint16)
    out = {"ndvi_count": count}
    for b in ("ndvi_low", "ndvi_high"):
        v = arrays[b].astype(np.float32)
        v[~valid] = np.nan
        out[b] = v
    return out


def choose_latest_year(ctx: Ctx, src: Source, years: list[int]) -> tuple[int, dict]:
    """Newest year whose aoi_coverage meets min_aoi_coverage."""
    slots = {}
    for y in sorted(years, reverse=True):
        slots[y] = fetch_year(ctx, src, y)
        if not slots[y].dropped:
            return y, slots
        warn(f"{src.ds.key} {y}: aoi_coverage {slots[y].coverage:.3f} < "
             f"{ctx.min_cov}; skipped when choosing the latest year")
    best = max(s.coverage for s in slots.values())
    y = max(yr for yr, s in slots.items() if s.coverage == best)
    warn(f"{src.ds.key}: no year meets min_aoi_coverage {ctx.min_cov}; using "
         f"{y}, the newest year with the highest coverage ({best:.3f})")
    return y, slots


# --------------------------------------------------------------------- static

def static_source(ctx: Ctx, ds: DatasetSpec, collection: str, folder: str,
                  rename: dict | None = None) -> Source | None:
    """`rename` maps stored band names to the collection's (the fallback DEM's
    `fallback_bands`)."""
    kind = gee.asset_type(collection)
    if kind == "IMAGE_COLLECTION":
        col = ee.ImageCollection(collection).filterBounds(ctx.aoi)
        n = gee.get_info(col.size(), f"counting {collection} tiles")
        if n == 0:
            return None
        col = col.sort("system:index")
        img = ee.Image(col.first())
        if n > 1:
            _check_tile_lattice(ds, collection, col, n, rename)
    else:
        img = ee.Image(collection)
    return _source(ctx, ds, collection, folder, img, rename)


def _check_tile_lattice(ds: DatasetSpec, collection: str, col, n: int,
                        rename: dict | None = None) -> None:
    """Warn if the tiles over the AOI are not on the first tile's pixel grid
    (spec: Terrain). The mosaic is read on the first tile's grid, so a tile
    off that grid would be resampled by GEE."""
    band = (rename or {}).get(ds.band_ids[0], ds.band_ids[0])
    projs = gee.get_info(
        ee.List(col.toList(n)).map(lambda i: ee.Image(i).select(band).projection()),
        f"reading the {collection} tile grids")
    ids = gee.get_info(col.aggregate_array("system:index"), f"listing {collection} tiles")
    ref = projs[0]
    for tile_id, p in zip(ids[1:], projs[1:]):
        px = lattice_offset_px(ref["crs"], ref["transform"], p["crs"], p["transform"])
        if px > LATTICE_TOLERANCE_PX:
            warn(f"{ds.key}: tile {tile_id} is {px:.3g} pixels off the grid of tile "
                 f"{ids[0]}; GEE will resample it onto that grid")


def fetch_static(ctx: Ctx, src: Source) -> Slot:
    path = ctx.paths.static(src.folder, src.collection, src.rhash)
    meta, arrays = store.load(path)
    if not _meta_ok(meta, src):
        info(f"  {src.ds.key}: downloading {src.collection}")
        if gee.asset_type(src.collection) == "IMAGE_COLLECTION":
            mos = (ee.ImageCollection(src.collection).filterBounds(ctx.aoi)
                   .sort("system:time_start").mosaic())
        else:
            mos = ee.Image(src.collection)
        mos = gee.select_as(mos, src.ds.band_ids, src.rename)
        img = gee.prepare(mos, src.ds.band_ids, src.dtypes)
        names = {**src.dtypes, "valid": "uint8"}
        arrays, parts = gee.fetch(img, src.grid, names,
                                  f"downloading {src.collection}",
                                  ctx.max_mb, ctx.max_splits, path)
        store.save(path, _meta(src), arrays)
        store.remove(parts)
    valid = arrays["valid"].astype(bool)
    return _score(src, src.collection, valid,
                  {b: arrays[b] for b in src.ds.band_ids}, ctx.min_cov)
