"""Turn downloaded slots into stored variables.

Generic band handling follows the band tables (spec: Band Tables). Derived
variables need code (spec: NDVI and VWC, Land Cover Year, Surface Roughness,
ERA5 variables, Terrain).
"""

from __future__ import annotations

import datetime as dt
import math
import warnings

import numpy as np

from .config import DAILY_STATS, DatasetSpec
from .model import Var
from .timeslots import SlotPlan, day_start

NODATA = {"categorical": 255, "flag": 255}

# The surface reflectance dataset NDVI and VWC are computed from (spec: NDVI
# and VWC). Aqua's MYD09GA since Terra ended on 2026-12-01; its bands and QA
# bits are the same as Terra's MOD09GA.
NDVI_DATASET = "myd09ga"

# ------------------------------------------------------------------- planning


def history_days(ds: DatasetSpec, settings) -> int:
    """Days before each requested day a dataset's daily values read (the
    NDVI gap fill). The previous year's NDVI extremes are separate."""
    if ds.key == NDVI_DATASET:
        return int(settings["max_gap_fill_days"])
    return 0


def extremes_year(d: dt.date) -> int:
    """Year whose NDVI extremes day d's VWC uses (spec: NDVI and VWC)."""
    return d.year - 1


def provisional_flags(days, built: dt.date, provisional_days: int) -> np.ndarray:
    """1 for days within provisional_days of the build date (spec: ERA5T)."""
    cut = built - dt.timedelta(days=int(provisional_days))
    return np.array([int(d > cut) for d in days], np.uint8)


def lookback_stamps(plan: SlotPlan, d: dt.date, hour: int, hours: int) -> list[int]:
    """Stamps after `overpass - hours`, through the overpass hour."""
    t = day_start(d) + hour * 60
    s = t - ((t - plan.phase) % plan.step)
    out = []
    while s > t - hours * 60:
        out.append(s)
        s -= plan.step
    return out


def day_stamps(ds: DatasetSpec, plan: SlotPlan, d: dt.date, settings) -> set[int]:
    """Every stamp day d's values use (all bands, all aggregations)."""
    out = set()
    hours = settings["overpass_hours_utc"]
    for b in ds.bands.values():
        for agg in b.aggregation:
            if agg == "daily" or agg in DAILY_STATS:
                out.update(plan.day_stamps(b.time_stamp, d))
            elif agg == "overpass":
                for h in hours:
                    out.update(plan.overpass_stamps(b.time_stamp, d, h))
    lb = settings.get("rain_lookback_hours")
    if ds.key == "era5" and lb and "total_precipitation" in ds.bands:
        for h in hours:
            out.update(lookback_stamps(plan, d, h, int(lb)))
    return out


# ---------------------------------------------------------------- time series

def _stack(vals):
    return np.stack(vals).astype(np.float32)


def timeseries_vars(ds: DatasetSpec, plan: SlotPlan, slots: dict, days, grid_shape,
                    settings) -> list[Var]:
    """Stored bands of a time-series dataset plus aoi_coverage(date)."""
    hours = settings["overpass_hours_utc"]
    nd = len(days)
    H, W = grid_shape
    out = []
    for b in ds.bands.values():
        if not b.store:
            continue
        for agg, name in zip(b.aggregation, b.output_names()):
            if agg == "overpass":
                if not hours:
                    continue
                arr = np.full((nd, len(hours), H, W), np.nan, np.float32)
                for i, d in enumerate(days):
                    for j, h in enumerate(hours):
                        vals = [slots[s].value(b.id)
                                for s in plan.overpass_stamps(b.time_stamp, d, h)]
                        vals = [v for v in vals if v is not None]
                        if vals:
                            arr[i, j] = _stack(vals).mean(axis=0)
                out.append(Var(name, ("date", "overpass", "y", "x"), arr, "continuous",
                               {"cell_methods": "date: point (nearest slot; mean of the "
                                                "two nearest when equally close)",
                                **b.cf_attrs()}))
                continue
            if agg == "daily" and b.kind in ("categorical", "flag", "bitmask"):
                fill = NODATA.get(b.kind, 0)
                arr = None
                for i, d in enumerate(days):
                    (s,) = plan.day_stamps(b.time_stamp, d)
                    raw = slots[s].raw(b.id)
                    if arr is None:
                        dtype = next(v.bands[b.id].dtype for v in slots.values()
                                     if v.present) if any(v.present for v in slots.values()) else np.uint8
                        arr = np.full((nd, H, W), fill, dtype)
                    if raw is not None:
                        arr[i] = np.where(slots[s].valid, raw, fill)
                out.append(Var(name, ("date", "y", "x"), arr, b.kind, b.cf_attrs()))
                continue
            arr = np.full((nd, H, W), np.nan, np.float32)
            for i, d in enumerate(days):
                vals = [slots[s].value(b.id) for s in plan.day_stamps(b.time_stamp, d)]
                if any(v is None for v in vals):
                    continue          # a missing slot makes the statistic NaN
                st = _stack(vals)
                arr[i] = {"daily": lambda x: x[0], "daily_mean": lambda x: x.mean(0),
                          "daily_min": lambda x: x.min(0), "daily_max": lambda x: x.max(0),
                          "daily_sum": lambda x: x.sum(0)}[agg](st)
            out.append(Var(name, ("date", "y", "x"), arr, "continuous",
                           {"cell_methods": f"date: {agg.replace('daily_', '')}"
                            if agg != "daily" else "date: point",
                            **b.cf_attrs()}))
    return out


def coverage_by_day(ds, plan, slots, days, settings) -> np.ndarray:
    cov = np.zeros(len(days), np.float32)
    for i, d in enumerate(days):
        used = day_stamps(ds, plan, d, settings)
        cov[i] = min((slots[s].coverage if s in slots else 0.0) for s in used)
    return cov


def era5_extras(ds, plan, slots, days, grid_shape, settings) -> list[Var]:
    hours = settings["overpass_hours_utc"]
    out = []
    if not hours:
        return out
    H, W = grid_shape
    lb = settings.get("rain_lookback_hours")
    if lb and "total_precipitation" in ds.bands:
        lo, hi = (float(t) for t in settings["precip_flag_mm_per_hour"])
        total = np.full((len(days), len(hours), H, W), np.nan, np.float32)
        flag = np.full((len(days), len(hours), H, W), 255, np.uint8)
        for i, d in enumerate(days):
            for j, h in enumerate(hours):
                vals = [slots[s].value("total_precipitation")
                        for s in lookback_stamps(plan, d, h, int(lb))]
                if not vals or any(v is None for v in vals):
                    continue      # a missing hour leaves both NaN / 255
                st = _stack(vals)
                total[i, j] = st.sum(0)
                rate = st.max(0) * 1000.0         # m per hour -> mm/h
                f = np.where(rate > hi, 2, np.where(rate >= lo, 1, 0)).astype(np.uint8)
                flag[i, j] = np.where(np.isnan(rate), 255, f)
        out.append(Var("precip_lookback", ("date", "overpass", "y", "x"), total,
                       "continuous",
                       {"units": "m", "standard_name": "lwe_thickness_of_precipitation_amount",
                        "long_name": "precipitation in the hours before the overpass",
                        "lookback_hours": int(lb)}))
        out.append(Var("precip_flag", ("date", "overpass", "y", "x"), flag,
                       "categorical",
                       {"long_name": "SMAP-style precipitation flag from the highest "
                                     "hourly rate in the lookback window",
                        "flag_values": np.array([0, 1, 2], np.uint8),
                        "flag_meanings": "below_lower_threshold uncertain_quality "
                                         "above_upper_threshold",
                        "thresholds_mm_per_hour": np.array([lo, hi], np.float32),
                        "lookback_hours": int(lb)}))
    return out


# ---------------------------------------------------------------- NDVI / VWC

def ndvi_from_slot(slot) -> np.ndarray | None:
    """NDVI with the state_1km / QC_500m masks; None for a missing day."""
    if slot is None or not slot.present or slot.dropped:
        return None
    b1 = slot.bands["sur_refl_b01"].astype(np.float32)
    b2 = slot.bands["sur_refl_b02"].astype(np.float32)
    st = slot.bands["state_1km"].astype(np.uint32)
    qc = slot.bands["QC_500m"].astype(np.uint32)
    cloud = st & 0b11
    bad = ((cloud == 1) | (cloud == 2) |
           (((st >> 2) & 1) == 1) |
           (((st >> 6) & 0b11) == 3) |
           (((st >> 12) & 1) == 1) | (((st >> 15) & 1) == 1) |
           (((qc >> 2) & 0b1111) != 0) | (((qc >> 6) & 0b1111) != 0) |
           (b1 < 0) | (b2 < 0) | ((b1 + b2) <= 0) | ~slot.valid)
    with np.errstate(divide="ignore", invalid="ignore"):
        ndvi = (b2 - b1) / (b2 + b1)
    ndvi[bad] = np.nan
    return ndvi.astype(np.float32)


def ndvi_vwc_vars(req_days, ndvi_by_day: dict, extremes_by_day: dict, stem_by_day: dict,
                  lc_by_day: dict, grid_shape, settings) -> list[Var]:
    """ndvi (gap filled), ndvi_max / ndvi_min, vwc and flags for the requested
    days (spec: NDVI and VWC).

    ndvi_by_day: masked daily NDVI (None for a missing day), for the requested
    days and the max_gap_fill_days before them. extremes_by_day: for each
    requested day, the previous year's {ndvi_low, ndvi_high, ndvi_count}.
    """
    H, W = grid_shape
    nd = len(req_days)
    gap = int(settings["max_gap_fill_days"])
    lo_p, hi_p = settings["ndvi_percentiles"]
    min_obs = int(settings["ndvi_min_valid_obs"])
    fb_min = float(settings["ndvi_fallback_table"]["ndvi_min"])
    current_cls = tuple(int(c) for c in settings["ndvi_max_current_classes"])
    nan = np.full((H, W), np.nan, np.float32)

    def raw(d):
        v = ndvi_by_day.get(d)
        return nan if v is None else v

    ndvi = np.full((nd, H, W), np.nan, np.float32)
    nmax = np.full_like(ndvi, np.nan)
    nmin = np.full_like(ndvi, np.nan)
    vwc = np.full_like(ndvi, np.nan)
    gflag = np.zeros((nd, H, W), np.uint8)
    fflag = np.zeros((nd, H, W), np.uint8)
    for i, d in enumerate(req_days):
        cur = raw(d).copy()
        missing = np.isnan(cur)
        for k in range(1, gap + 1):
            if not missing.any():
                break
            prev = raw(d - dt.timedelta(days=k))
            take = missing & ~np.isnan(prev)
            cur[take] = prev[take]
            gflag[i][take] = 1
            missing &= ~take
        ndvi[i] = cur
        ext = extremes_by_day[d]
        lc = lc_by_day[d]
        fb = ext["ndvi_count"] < min_obs
        p_lo = np.where(fb, fb_min, ext["ndvi_low"]).astype(np.float32)
        p_hi = np.where(fb, cur, ext["ndvi_high"]).astype(np.float32)
        # Chan et al.: croplands and grasslands use the current NDVI as NDVI_max
        p_hi = np.where(np.isin(lc, current_cls), cur, p_hi)
        p_lo[fb & np.isnan(cur)] = np.nan     # no NDVI that day: nothing to fall back on
        fflag[i][fb] = 1
        nmin[i], nmax[i] = p_lo, p_hi
        stem = stem_by_day[d]
        with np.errstate(invalid="ignore", divide="ignore"):
            stem_term = stem * np.maximum(p_hi - p_lo, 0.0) / (1.0 - p_lo)
            v = 1.9134 * cur ** 2 - 0.3215 * cur + stem_term
        v = np.where(np.isnan(v), v, np.maximum(v, 0.0))
        v[np.isin(lc, (15, 16, 17))] = 0.0
        vwc[i] = v
    return [
        Var("ndvi", ("date", "y", "x"), ndvi, "continuous",
            {"long_name": "NDVI (gap filled)", "units": "1"}),
        Var("ndvi_max", ("date", "y", "x"), nmax, "continuous",
            {"long_name": f"NDVI_max used for VWC: {hi_p}th percentile of the previous "
                          "year's NDVI (current NDVI for grasslands, croplands and the "
                          "fallback)", "units": "1"}),
        Var("ndvi_min", ("date", "y", "x"), nmin, "continuous",
            {"long_name": f"NDVI_min used for VWC: {lo_p}th percentile of the previous "
                          "year's NDVI (the fallback constant where too few days)",
             "units": "1"}),
        Var("vwc", ("date", "y", "x"), vwc, "continuous",
            {"long_name": "vegetation water content", "units": "kg m-2"}),
        Var("gapfill_flag", ("date", "y", "x"), gflag, "flag",
            {"long_name": "NDVI held from an earlier day"}),
        Var("fallback_flag", ("date", "y", "x"), fflag, "flag",
            {"long_name": "fallback NDVI_min / NDVI_max used (too few valid NDVI days "
                          "in the previous year)"}),
    ]


def class_lookup(lc: np.ndarray, table: dict) -> np.ndarray:
    out = np.full(lc.shape, np.nan, np.float32)
    for cls, val in table.items():
        out[lc == int(cls)] = val
    return out


# -------------------------------------------------------------------- terrain

def terrain_vars(elev: np.ndarray, grid) -> list[Var]:
    """slope (degrees) and aspect sin/cos from central differences."""
    H, W = elev.shape
    if grid.is_geographic():
        lat = np.radians(grid.y_centers())[:, None]
        dx = 111320.0 * np.cos(lat) * abs(grid.a) * np.ones((1, W))
        dy = np.full((H, W), 110574.0 * abs(grid.e))
    else:
        dx = np.full((H, W), abs(grid.a))
        dy = np.full((H, W), abs(grid.e))
    z = elev.astype(np.float64)
    dzdx = np.full((H, W), np.nan)
    dzdy = np.full((H, W), np.nan)
    sx = 1.0 if grid.a > 0 else -1.0       # +col is east when a > 0
    sy = 1.0 if grid.e < 0 else -1.0       # +row is south when e < 0
    dzdx[:, 1:-1] = sx * (z[:, 2:] - z[:, :-2]) / (2 * dx[:, 1:-1])
    dzdy[1:-1, :] = sy * (z[:-2, :] - z[2:, :]) / (2 * dy[1:-1, :])
    slope = np.degrees(np.arctan(np.hypot(dzdx, dzdy)))
    aspect = np.arctan2(-dzdx, -dzdy)           # downslope, clockwise from north
    asin, acos = np.sin(aspect), np.cos(aspect)
    flat = slope == 0
    asin[flat] = np.nan
    acos[flat] = np.nan
    return [
        Var("slope", ("y", "x"), slope.astype(np.float32), "continuous",
            {"units": "degree", "long_name": "terrain slope"}),
        Var("aspect_sin", ("y", "x"), asin.astype(np.float32), "continuous",
            {"long_name": "sine of downslope aspect (clockwise from north)"}),
        Var("aspect_cos", ("y", "x"), acos.astype(np.float32), "continuous",
            {"long_name": "cosine of downslope aspect (clockwise from north)"}),
    ]
