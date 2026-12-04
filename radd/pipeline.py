"""The run order from the spec (File Specifications, steps 1-5)."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import numpy as np

from . import PROCESSING_VERSION, __version__, gee, scene as scenefile, store
from .aoi import (check_in_crs, check_vertices, define_instructions, ee_geometry,
                  geom_hash, load_aois)
from .config import load_config
from .errors import DataNotAvailable, InputError
from .fetch import (Ctx, attach_grid, choose_latest_year, describe_annual,
                    describe_timeseries, fetch_gapmask, fetch_ndvi_extremes, fetch_static,
                    fetch_timeseries, fetch_year, info, static_source, warn)
from .grid import target_grid
from .model import Group, Scene, Var
from .process import (NDVI_DATASET, class_lookup, coverage_by_day, day_stamps, era5_extras,
                      extremes_year, history_days, ndvi_from_slot, ndvi_vwc_vars,
                      provisional_flags, terrain_vars, timeseries_vars)
from .resample import NCLASS, resample_maps, sample_nearest
from .store import Paths, dem_folder
from .timeslots import day_start, daterange, fmt, minute_to_date


def _same_vertices(a, b) -> bool:
    return len(a) == len(b) and all(
        round(p[0], 6) == round(q[0], 6) and round(p[1], 6) == round(q[1], 6)
        for p, q in zip(a, b))


def _date_coord(days):
    return (scenefile.date_values(days),
            {"standard_name": "time", "long_name": "UTC day",
             "units": "days since 1970-01-01", "calendar": "standard"})


def _group_attrs(src) -> dict:
    g = src.grid
    return {"collection": src.collection, "crs": g.crs,
            "transform": json.dumps(list(g.transform)),
            "resolution": json.dumps([abs(g.a), abs(g.e)])}


def run(root: Path, aoi_name: str, start: dt.date, end: dt.date, optional: bool) -> int:
    root = Path(root)
    cfg = load_config(root / "config.toml")
    aois = load_aois(root / "aois.json")
    if aoi_name not in aois:
        known = ", ".join(sorted(aois)) or "(none)"
        raise InputError(f"AOI '{aoi_name}' not recognized.\nKnown AOIs: {known}\n"
                         f"{define_instructions()}")
    vertices = aois[aoi_name]
    check_vertices(aoi_name, vertices)
    check_in_crs(aoi_name, vertices, cfg["target_grid"]["crs"])

    # ---- step 1: check the request before anything is downloaded
    if start > end:
        raise InputError(f"start date {start} is after end date {end}.")
    built_at = dt.datetime.now(dt.timezone.utc)      # created_utc; ERA5T flags use its date
    today = built_at.date()
    lag = int(cfg["availability_lag_days"])
    if end > today - dt.timedelta(days=lag):
        raise DataNotAvailable(
            f"Data (ERA5, the slowest dataset) is usually available only through "
            f"{today - dt.timedelta(days=lag)}, "
            f"try again after {end + dt.timedelta(days=lag)}.")

    gee.init(cfg["gee_project"])
    requested = cfg.requested(optional)
    paths = Paths(root, aoi_name, geom_hash(vertices))
    tgrid = target_grid(cfg["target_grid"], vertices)
    ctx = Ctx(cfg=cfg, paths=paths, vertices=vertices, aoi=ee_geometry(vertices),
              min_cov=float(cfg["min_aoi_coverage"]), target=tgrid)
    days = daterange(start, end)
    settings = cfg.settings

    print(f"RADD {__version__}: {aoi_name} {start} to {end}"
          f"{' (with optional datasets)' if optional else ''}", flush=True)
    ts = {}
    for ds in requested:
        if ds.kind != "timeseries":
            continue
        src = describe_timeseries(ctx, ds)
        hist = history_days(ds, settings)
        all_days = daterange(start - dt.timedelta(days=hist), end)
        need = set().union(*(day_stamps(ds, src.plan, d, settings) for d in all_days))
        lo, hi = min(need), max(need)
        if ds.key == NDVI_DATASET:
            # the previous calendar year's NDVI extremes (spec: NDVI and VWC)
            lo = min(lo, day_start(dt.date(extremes_year(start), 1, 1)))
        if src.latest < hi:
            behind = (today - minute_to_date(src.latest)).days
            raise DataNotAvailable(
                f"{ds.key} is only available through {fmt(src.latest)[:10]}, "
                f"try again after {minute_to_date(hi) + dt.timedelta(days=behind)}.")
        if src.earliest is not None and src.earliest > lo:
            raise DataNotAvailable(
                f"{ds.key} starts on {fmt(src.earliest)[:10]}; this request needs "
                f"data from {fmt(lo)[:10]}.")
        attach_grid(ctx, src, (src.plan.window_ms(lo)[0], src.plan.window_ms(hi)[1]))
        ts[ds.key] = src

    # ---- step 2: an existing matching scene
    record = json.loads(json.dumps(cfg.record(requested), sort_keys=True))
    others = []
    for p in scenefile.scene_files(paths.scene_dir):
        hdr = scenefile.read_header(p)
        if (not hdr or hdr[0] != record or hdr[4] != PROCESSING_VERSION or
                not _same_vertices(hdr[1], vertices)):
            continue
        if hdr[2] == start.isoformat() and hdr[3] == end.isoformat():
            print(f"Scene already exists: {p}")
            for name, n in scenefile.provisional_days(p).items():
                print(f"{n} days use provisional data ({name}); delete the scene "
                      "and re-run to update.")
            return 0
        s0, s1 = dt.date.fromisoformat(hdr[2]), dt.date.fromisoformat(hdr[3])
        if s0 <= end and s1 >= start:
            others.append(p)

    # ---- annual datasets: latest-year rule, cached
    annual = {}
    for ds in requested:
        if ds.kind != "annual":
            continue
        print(f"{ds.key}:", flush=True)
        src, years = describe_annual(ctx, ds)
        src.gap = fetch_gapmask(ctx, src)
        latest, slots = choose_latest_year(ctx, src, years)
        year_of = {d: min(d.year, latest) for d in days}
        for y in sorted(set(year_of.values())):
            if y not in slots:
                slots[y] = fetch_year(ctx, src, y)
            if slots[y].dropped:
                warn(f"{ds.key} {y}: aoi_coverage {slots[y].coverage:.3f} < "
                     f"{ctx.min_cov} (used: it is the year these days need)")
        annual[ds.key] = (src, year_of, slots)

    # ---- static datasets, cached
    static = {}
    dem_source = "none"
    for ds in requested:
        if ds.kind != "static":
            continue
        print(f"{ds.key}:", flush=True)
        chosen = None
        if ds.fallback_collection:
            src = static_source(ctx, ds, ds.collection, dem_folder(ds.collection))
            if src is not None:
                slot = fetch_static(ctx, src)
                if slot.coverage >= 1.0:
                    chosen = (src, slot)
                else:
                    info(f"  {ds.collection} covers {slot.coverage:.3f} of the AOI; "
                         f"using {ds.fallback_collection}")
            if chosen is None:
                src = static_source(ctx, ds, ds.fallback_collection,
                                    dem_folder(ds.fallback_collection), ds.fallback_bands)
                if src is None:
                    raise DataNotAvailable(
                        f"{ds.key}: neither {ds.collection} nor {ds.fallback_collection} "
                        "covers the AOI.")
                chosen = (src, fetch_static(ctx, src))
            dem_source = chosen[0].collection
        else:
            src = static_source(ctx, ds, ds.collection, ds.key)
            if src is None:
                raise DataNotAvailable(f"{ds.key}: {ds.collection} does not cover the AOI.")
            chosen = (src, fetch_static(ctx, src))
        src, slot = chosen
        if slot.dropped:
            warn(f"{ds.key}: aoi_coverage {slot.coverage:.3f} < {ctx.min_cov} "
                 "(kept: static datasets have nothing to fall back to)")
            slot.dropped = False
        static[ds.key] = (src, slot)

    # ---- step 3: copy days from overlapping scenes with the same config
    year_vars = {annual[k][0].ds.year_var: annual[k][1] for k in annual}
    copied = {k: {} for k in ts}
    for p in others:
        in_scene = scenefile.per_day_years(p, list(year_vars))
        for key, src in ts.items():
            want = set()
            for d in days:
                if d in copied[key]:
                    continue
                if all(in_scene.get(n, {}).get(d) == yo[d] for n, yo in year_vars.items()):
                    want.add(d)
            if not want:
                continue
            got, g = scenefile.read_days(p, key, want)
            if not got or g is None:
                continue
            # provisional days (e.g. ERA5T) are downloaded again, not copied
            got = {d: day for d, day in got.items()
                   if not any(int(np.asarray(v)) for n, v in day.items()
                              if n.endswith("_provisional"))}
            if not got:
                continue
            gt = [float(t) for t in src.grid.geotransform().split()]
            if tuple(g["shape"]) != src.grid.shape or not np.allclose(g["geotransform"], gt):
                continue
            for d, day in got.items():
                copied[key][d] = day
            info(f"{key}: {len(got)} day(s) copied from {p.name}")

    # ---- step 4: download time series and compute variables
    groups = []
    raw_files = []
    for key, src in ts.items():
        ds = src.ds
        print(f"{key}:", flush=True)
        compute = [d for d in days if d not in copied[key]]
        hist = history_days(ds, settings)
        all_days = sorted({d - dt.timedelta(days=k) for d in compute for k in range(hist + 1)})
        stamps = set().union(*(day_stamps(ds, src.plan, d, settings) for d in all_days)) \
            if all_days else set()
        slots = {}
        if stamps:
            src.gap = fetch_gapmask(ctx, src)
            slots, files = fetch_timeseries(ctx, src, stamps)
            raw_files += files
            for s in sorted(slots):
                sl = slots[s]
                if not sl.present:
                    warn(f"{key} {sl.label}: no image in GEE (aoi_coverage 0); slot missing")
                elif sl.dropped:
                    warn(f"{key} {sl.label}: aoi_coverage {sl.coverage:.3f} < "
                         f"{ctx.min_cov}; slot dropped")
        shape = src.grid.shape
        if key == NDVI_DATASET:
            if "mcd12q1" not in annual:
                raise InputError(f"{key} needs mcd12q1 (land cover) for VWC.")
            lsrc, lyear, lslots = annual["mcd12q1"]
            lc_on = {}
            for y, sl in lslots.items():
                lc = np.where(sl.valid, sl.bands["LC_Type1"], 255).astype(np.uint8)
                lc_on[y] = sample_nearest(lsrc.grid, lc, src.grid, 255)
            table = settings["stem_factor_table"]
            stem_by_day = {d: class_lookup(lc_on[lyear[d]], table) for d in compute}
            lc_by_day = {d: lc_on[lyear[d]] for d in compute}
            ndvi_by_day = {}
            for d in all_days:
                (s,) = src.plan.day_stamps(ds.bands["sur_refl_b01"].time_stamp, d)
                ndvi_by_day[d] = ndvi_from_slot(slots.get(s))
            ext = {y: fetch_ndvi_extremes(ctx, src, y, settings["ndvi_percentiles"])
                   for y in sorted({extremes_year(d) for d in compute})}
            ext_by_day = {d: ext[extremes_year(d)] for d in compute}
            vars_ = ndvi_vwc_vars(compute, ndvi_by_day, ext_by_day, stem_by_day,
                                  lc_by_day, shape, settings)
            vars_ += timeseries_vars(ds, src.plan, slots, compute, shape, settings)
        else:
            vars_ = timeseries_vars(ds, src.plan, slots, compute, shape, settings)
            if key == "era5":
                vars_ += era5_extras(ds, src.plan, slots, compute, shape, settings)
        vars_.append(Var("aoi_coverage", ("date",),
                         coverage_by_day(ds, src.plan, slots, compute, settings),
                         "coverage",
                         {"long_name": "lowest AOI coverage among the slots the day uses",
                          "units": "1"}))
        if ds.provisional_days is not None:
            vars_.append(Var(ds.provisional_var, ("date",),
                             provisional_flags(compute, today, ds.provisional_days), "bool",
                             {"long_name": "1 = preliminary data that may still change "
                                           f"(within {ds.provisional_days} days of the "
                                           "build date)"}))
        vars_ = _merge_days(vars_, compute, copied[key], days)
        coords = {"date": _date_coord(days),
                  "overpass": (np.array(settings["overpass_hours_utc"], np.int16),
                               {"long_name": "overpass hour (UTC)", "units": "hour"})}
        groups.append(Group(f"native/{key}", src.grid, coords, vars_, _group_attrs(src)))

    for key, (src, year_of, slots) in annual.items():
        ds = src.ds
        years = sorted(set(year_of.values()))
        shape = src.grid.shape
        vars_ = []
        for b in ds.bands.values():
            if not b.store:
                continue
            fill = 255 if b.kind in ("categorical", "flag") else np.nan
            arrs = []
            for y in years:
                sl = slots[y]
                if b.kind in ("categorical", "flag"):
                    arrs.append(np.where(sl.valid, sl.bands[b.id], fill).astype(np.uint8))
                elif b.kind == "bitmask":
                    arrs.append(sl.bands[b.id])
                else:
                    v = sl.bands[b.id].astype(np.float32)
                    v[~sl.valid] = np.nan
                    arrs.append(v)
            vars_.append(Var(b.name, (ds.year_dim, "y", "x"), np.stack(arrs), b.kind,
                             b.cf_attrs()))
        if key == "mcd12q1":
            lc = vars_[[v.name for v in vars_].index("LC_Type1")].data
            vars_.append(Var("stem_factor", (ds.year_dim, "y", "x"),
                             class_lookup(lc, settings["stem_factor_table"]), "continuous",
                             {"long_name": "stem factor (Chan et al. 2013, Table 1)",
                              "units": "kg m-2"}))
        vars_.append(Var("aoi_coverage", (ds.year_dim,),
                         np.array([slots[y].coverage for y in years], np.float32),
                         "coverage", {"units": "1",
                                     "long_name": "fraction of AOI pixels with data"}))
        vars_.append(Var(ds.year_var, ("date",),
                         np.array([year_of[d] for d in days], np.int16), "year",
                         {"long_name": f"{ds.year_dim} used by each day"}))
        vars_.append(Var(ds.provisional_var, ("date",),
                         np.array([int(year_of[d] < d.year) for d in days], np.uint8),
                         "bool", {"long_name": "1 = an older year stands in for this day"}))
        coords = {ds.year_dim: (np.array(years, np.int16), {"long_name": "year"}),
                  "date": _date_coord(days)}
        groups.append(Group(f"native/{key}", src.grid, coords, vars_, _group_attrs(src)))

    for key, (src, slot) in static.items():
        ds = src.ds
        vars_ = []
        for b in ds.bands.values():
            if not b.store:
                continue
            v = slot.bands[b.id].astype(np.float32)
            v[~slot.valid] = np.nan
            vars_.append(Var(b.name, ("y", "x"), v, "continuous" if b.kind == "continuous"
                             else b.kind, b.cf_attrs()))
        if ds.fallback_collection:
            elev = vars_[0].data
            vars_ += terrain_vars(elev, src.grid)
        attrs = {**_group_attrs(src), "aoi_coverage": float(slot.coverage)}
        groups.append(Group(f"native/{key}", src.grid, {}, vars_, attrs))

    # ---- resample every map variable onto target_grid
    tg = settings["target_grid"]
    for g in list(groups):
        key = g.path.split("/")[-1]
        frac = "LC_Type1" if key == "mcd12q1" else None
        rvars = resample_maps([v for v in g.vars if v.is_map], g.grid, tgrid, settings,
                              with_fraction=frac)
        coords = dict(g.coords)
        if frac:
            coords["igbp_class"] = (np.arange(1, NCLASS + 1, dtype=np.int16),
                                    {"long_name": "IGBP class (LC_Type1)"})
        attrs = {"target_grid": json.dumps(tg, sort_keys=True), "crs": tgrid.crs,
                 "resolution": float(tg["resolution"]),
                 "origin": json.dumps([tg["origin_x"], tg["origin_y"]]),
                 "source_group": g.path}
        groups.append(Group(f"resampled/{key}", tgrid, coords, rvars, attrs))

    # ---- step 5: write the scene (temporary name, then rename)
    out = scenefile.free_path(paths.scene_dir, aoi_name, start, end)
    attrs = {
        "radd_version": __version__,
        "processing_version": np.int32(PROCESSING_VERSION),
        "created_utc": built_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "aoi_name": aoi_name,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "day_basis": "UTC",
        "config": json.dumps(record, sort_keys=True),
        "dem_source": dem_source,
    }
    scenefile.write(out, Scene(attrs, vertices, groups))
    store.remove(raw_files)
    print(f"Scene written: {out}")
    return 0


def _merge_days(vars_: list[Var], compute: list, copied: dict, days: list) -> list[Var]:
    """Join computed days with days copied from other scenes."""
    if not copied:
        return vars_
    pos = {d: i for i, d in enumerate(compute)}
    out = []
    for v in vars_:
        ax = v.dims.index("date")
        shape = list(v.data.shape)
        shape[ax] = len(days)
        full = np.empty(shape, v.data.dtype)
        for i, d in enumerate(days):
            idx = [slice(None)] * len(shape)
            idx[ax] = i
            if d in pos:
                src_idx = [slice(None)] * len(shape)
                src_idx[ax] = pos[d]
                full[tuple(idx)] = v.data[tuple(src_idx)]
            else:
                full[tuple(idx)] = copied[d][v.name]
        out.append(Var(v.name, v.dims, full, v.kind, v.attrs))
    return out
