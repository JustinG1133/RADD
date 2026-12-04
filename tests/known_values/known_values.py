"""Known-answer check for the Starkville runs (spec: Acceptance Checks,
Values match GEE).

The reference values are computed here straight from the GEE collections with
plain getRegion / reduceRegion reads and numpy, without any RADD code, so a
bug in RADD's masks, time slots, units, grids or VWC rules shows up as a
mismatch. The stem factors and Chan et al.'s formula are typed in here, not
read from RADD's config.

    python tests/known_values/known_values.py reference base     # needs GEE
    python tests/known_values/known_values.py reference autumn   # needs GEE
    python tests/known_values/known_values.py check SCENE.nc     # no GEE needed

`reference` writes starkville_{start}_{end}.json next to this script; `check`
picks the JSON matching the scene's dates. Exit code 0 = every value matches,
1 = a mismatch (each is printed).
"""

from __future__ import annotations

import datetime as dt
import json
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent

# The runs (spec: Values match GEE): base = the base run, one clear NDVI day;
# autumn = a dry week with four clear NDVI days among masked ones.
SCENARIOS = {
    "base": (dt.date(2023, 7, 1), dt.date(2023, 7, 6)),
    "autumn": (dt.date(2023, 11, 2), dt.date(2023, 11, 7)),
}
OVERPASS_HOURS = [12, 0]
RAIN_HOURS = 3
RAIN_THRESHOLDS_MM_H = (1.0, 25.4)

# Sample points (lat, lon) inside the Starkville AOI: the center and four
# points about 500 m from it, so each lands in a different MODIS pixel.
POINTS = {
    "center": (33.4504, -88.8184),
    "north": (33.4549, -88.8184),
    "south": (33.4459, -88.8184),
    "east": (33.4504, -88.8130),
    "west": (33.4504, -88.8238),
}

# Tolerances: reference and scene read the same source pixels, so they should
# agree to float32 rounding.
TOL = {"temperature_K": 0.01, "precip_m": 1e-6, "ndvi": 1e-4, "sm": 1e-5,
       "snow_m": 1e-6, "vwc_smap": 1e-4, "vwc": 1e-3, "elevation_m": 0.01, "exact": 0}

# VWC (Chan et al. 2013, Equation 1 and Table 1; spec: NDVI and VWC)
STEM = {1: 15.96, 2: 19.15, 3: 7.98, 4: 12.77, 5: 12.77, 6: 3.00, 7: 1.50, 8: 4.00,
        9: 3.00, 10: 1.50, 11: 4.00, 12: 3.50, 13: 6.49, 14: 3.25, 15: 0.0, 16: 0.0,
        17: 0.0}
NDVI_PERCENTILES = (5, 95)
NDVI_MIN_OBS = 20
CURRENT_MAX_CLASSES = (10, 12)
FALLBACK_MIN = 0.1

ERA5_BANDS = ["temperature_2m", "total_precipitation", "soil_temperature_level_1",
              "volumetric_soil_water_layer_1", "snow_depth"]
MODIS_BANDS = ["sur_refl_b01", "sur_refl_b02", "state_1km", "QC_500m"]


def days(start, end):
    return [start + dt.timedelta(days=i) for i in range((end - start).days + 1)]


def reference_path(start, end) -> Path:
    return HERE / f"starkville_{start:%Y%m%d}_{end:%Y%m%d}.json"


# ------------------------------------------------------------- reference (GEE)

def _series(ee, collection, bands, lat, lon, t0, t1):
    """{time_start_ms: {band: value}} for the native pixel containing
    (lat, lon). Sampled on the collection's own grid (CRS and affine
    transform of its first band), so no pixel is resampled."""
    col = ee.ImageCollection(collection).filterDate(t0, t1).select(bands)
    p = ee.Image(col.first()).select(bands[0]).projection().getInfo()
    rows = col.getRegion(ee.Geometry.Point([lon, lat]), None, p["crs"],
                         p["transform"]).getInfo()
    head, out = rows[0], {}
    for r in rows[1:]:
        rec = dict(zip(head, r))
        out[int(rec["time"])] = {b: rec[b] for b in bands}
    return out


def _point_value(ee, image, band, lat, lon):
    """Value of `band` at the native pixel holding (lat, lon)."""
    img = image.select(band)
    p = img.projection().getInfo()
    r = img.reduceRegion(ee.Reducer.first(), ee.Geometry.Point([lon, lat]),
                         crs=p["crs"], crsTransform=p["transform"]).getInfo()
    return r.get(band)


def _utc(ms):
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).replace(tzinfo=None)


def _clear_ndvi(v):
    """NDVI if the pixel passes the masks of spec: NDVI and VWC, else None."""
    b1, b2, st, qc = (v[k] for k in MODIS_BANDS)
    if None in (b1, b2, st, qc):
        return None
    st, qc = int(st), int(qc)
    cloud = st & 3
    clear = (cloud == 0 or cloud == 3) and not (st >> 2) & 1 \
        and ((st >> 6) & 3) != 3 and not (st >> 12) & 1 and not (st >> 15) & 1 \
        and ((qc >> 2) & 15) == 0 and ((qc >> 6) & 15) == 0 \
        and b1 >= 0 and b2 >= 0 and b1 + b2 > 0
    return (b2 - b1) / (b2 + b1) if clear else None


def _vwc(ndvi, lo, hi, count, lc):
    """Chan et al. Equation 1 with RADD's year extremes, crop / grass rule,
    fallback and clamps. Returns (ndvi_min, ndvi_max, vwc)."""
    if count < NDVI_MIN_OBS:
        lo, hi = FALLBACK_MIN, ndvi
    if lc in CURRENT_MAX_CLASSES:
        hi = ndvi
    stem = STEM.get(lc, float("nan")) * max(hi - lo, 0.0) / (1.0 - lo)
    v = max(1.9134 * ndvi ** 2 - 0.3215 * ndvi + stem, 0.0)
    if lc in (15, 16, 17):
        v = 0.0
    return lo, hi, v


def reference(start, end) -> dict:
    import ee
    ee.Initialize()
    lat, lon = POINTS["center"]
    ref = {"scene": f"Starkville {start} to {end}", "computed_utc":
           dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
           "points": POINTS, "tolerance": TOL, "era5": {}, "smap_l4": {},
           "smap_vwc": {}, "ndvi": {}, "vwc": {}, "lc": {}, "static": {}}

    # ERA5: hourly series at the ERA5 pixel holding the AOI center, from
    # 21:00 the day before START (rain window) to 00:00 after END.
    t0 = dt.datetime.combine(start, dt.time()) - dt.timedelta(hours=RAIN_HOURS)
    t1 = dt.datetime.combine(end + dt.timedelta(days=1), dt.time(1))
    ser = _series(ee, "ECMWF/ERA5/HOURLY", ERA5_BANDS, lat, lon, t0.isoformat(),
                  t1.isoformat())
    by_hour = {_utc(ms): v for ms, v in ser.items()}

    def at(t, band):
        return by_hour[t][band]

    for d in days(start, end):
        midnight = dt.datetime.combine(d, dt.time())
        hours = [midnight + dt.timedelta(hours=h) for h in range(24)]
        # precipitation: each value is the hour ENDING at its stamp, so the
        # UTC day is the values stamped 01:00 through 00:00 of the next day
        precip_stamps = [midnight + dt.timedelta(hours=h) for h in range(1, 25)]

        def mean(band):
            return float(np.mean([at(t, band) for t in hours]))

        entry = {
            "temperature_2m_mean": mean("temperature_2m"),
            "temperature_2m_max": float(np.max([at(t, "temperature_2m") for t in hours])),
            "soil_temperature_level_1_mean": mean("soil_temperature_level_1"),
            "soil_moisture_l1_mean": mean("volumetric_soil_water_layer_1"),
            "snow_depth_mean": mean("snow_depth"),
            "precip_sum": float(np.sum([at(t, "total_precipitation") for t in precip_stamps])),
            "era5_provisional": 0,
            "overpass": {},
        }
        for h in OVERPASS_HOURS:
            t = midnight + dt.timedelta(hours=h)
            window = [at(t - dt.timedelta(hours=k), "total_precipitation")
                      for k in range(RAIN_HOURS)]
            wettest_mm = max(window) * 1000
            lo, hi = RAIN_THRESHOLDS_MM_H
            entry["overpass"][str(h)] = {
                "temperature_2m_overpass": at(t, "temperature_2m"),
                "soil_moisture_l1_overpass": at(t, "volumetric_soil_water_layer_1"),
                "precip_lookback": float(np.sum(window)),
                "precip_flag": 2 if wettest_mm > hi else 1 if wettest_mm >= lo else 0,
            }
        ref["era5"][d.isoformat()] = entry

    # SMAP L4: 3-hourly steps stamped at their :30 centers.
    t0 = dt.datetime.combine(start - dt.timedelta(days=1), dt.time())
    ser = _series(ee, "NASA/SMAP/SPL4SMGP/008", ["sm_surface"], lat, lon, t0.isoformat(),
                  t1.isoformat())
    steps = {_utc(ms): v["sm_surface"] for ms, v in ser.items()}
    for d in days(start, end):
        midnight = dt.datetime.combine(d, dt.time())
        in_day = [v for t, v in steps.items() if midnight <= t < midnight + dt.timedelta(days=1)]
        entry = {"sm_surface_mean": float(np.mean(in_day)) if len(in_day) == 8 else None,
                 "overpass": {}}
        for h in OVERPASS_HOURS:
            t = midnight + dt.timedelta(hours=h)
            dist = {s: abs((s - t).total_seconds()) for s in steps}
            best = min(dist.values())
            near = [steps[s] for s, dd in dist.items() if dd == best]   # ties: mean of both
            entry["overpass"][str(h)] = {"sm_surface_overpass": float(np.mean(near))}
        ref["smap_l4"][d.isoformat()] = entry

    # SMAP enhanced L3 VWC: one image per UTC day; None where the pass missed.
    ser = _series(ee, "NASA/SMAP/SPL3SMP_E/006",
                  ["vegetation_water_content_am", "vegetation_water_content_pm"], lat, lon,
                  start.isoformat(), (end + dt.timedelta(days=1)).isoformat())
    for ms, v in sorted(ser.items()):
        ref["smap_vwc"][_utc(ms).date().isoformat()] = {
            "am": v["vegetation_water_content_am"], "pm": v["vegetation_water_content_pm"]}

    # MCD12Q1: the year the scene uses (the newest year in GEE, at most the
    # day's year; the run's dates are all in one year).
    lc_col = ee.ImageCollection("MODIS/061/MCD12Q1").filterBounds(ee.Geometry.Point([lon, lat]))
    years = sorted({_utc(ms).year for ms in lc_col.aggregate_array("system:time_start").getInfo()})
    lc_year = min(start.year, years[-1])
    lc_img = ee.Image(lc_col.filterDate(f"{lc_year}-01-01", f"{lc_year + 1}-01-01").first())
    ref["lc_year"] = lc_year
    for name, (plat, plon) in POINTS.items():
        ref["lc"][name] = _point_value(ee, lc_img, "LC_Type1", plat, plon)

    # MYD09GA: daily NDVI over the run, and the previous year's extremes, at
    # each point's 500 m pixel on its own sinusoidal grid.
    ext_year = start.year - 1
    ref["ndvi_extremes_year"] = ext_year
    for name, (plat, plon) in POINTS.items():
        ser = _series(ee, "MODIS/061/MYD09GA", MODIS_BANDS, plat, plon,
                      start.isoformat(), (end + dt.timedelta(days=1)).isoformat())
        ref["ndvi"][name] = {_utc(ms).date().isoformat(): _clear_ndvi(v)
                             for ms, v in sorted(ser.items())}
        year = _series(ee, "MODIS/061/MYD09GA", MODIS_BANDS, plat, plon,
                       f"{ext_year}-01-01", f"{ext_year + 1}-01-01")
        vals = np.array([n for n in (_clear_ndvi(v) for v in year.values()) if n is not None])
        count = int(vals.size)
        lo, hi = (np.percentile(vals, NDVI_PERCENTILES, method="averaged_inverted_cdf")
                  if count else (math.nan, math.nan))
        ext = {"ndvi_low": float(lo), "ndvi_high": float(hi), "ndvi_count": count}
        lc = ref["lc"][name]
        out = {"extremes": ext}
        for d, n in ref["ndvi"][name].items():
            if n is None:
                continue
            nmin, nmax, v = _vwc(n, ext["ndvi_low"], ext["ndvi_high"], count, lc)
            out[d] = {"ndvi_min": nmin, "ndvi_max": nmax, "vwc": v}
        ref["vwc"][name] = out

    # Static datasets at the center.
    ref["static"]["clay"] = _point_value(
        ee, ee.Image("OpenLandMap/SOL/SOL_CLAY-WFRACTION_USDA-3A1A1A_M/v02"), "b0", lat, lon)
    tile = ee.Image(ee.ImageCollection("USGS/3DEP/10m_collection")
                    .filterBounds(ee.Geometry.Point([lon, lat])).first())
    ref["static"]["elevation"] = _point_value(ee, tile, "elevation", lat, lon)
    wc = ee.Image(ee.ImageCollection("ESA/WorldCover/v200").first())
    ref["static"]["worldcover"] = _point_value(ee, wc, "Map", lat, lon)
    return ref


# --------------------------------------------------------------- check (scene)

def _pixel(group, lat, lon):
    """(row, col) of the pixel holding (lat, lon) in a scene group's grid."""
    from pyproj import CRS, Transformer
    wkt = group["spatial_ref"].getncattr("crs_wkt")
    tr = Transformer.from_crs(CRS.from_epsg(4326), CRS.from_wkt(wkt), always_xy=True)
    x, y = tr.transform(lon, lat)
    return _nearest(group, x, y)


def _nearest(group, x, y):
    xs, ys = np.asarray(group["x"][:]), np.asarray(group["y"][:])
    return int(np.argmin(np.abs(ys - y))), int(np.argmin(np.abs(xs - x)))


def check(scene: Path) -> int:
    import netCDF4
    from pyproj import CRS, Transformer
    nc = netCDF4.Dataset(scene)
    nc.set_auto_mask(False)
    start = dt.date.fromisoformat(nc.getncattr("start_date"))
    end = dt.date.fromisoformat(nc.getncattr("end_date"))
    path = reference_path(start, end)
    if not path.exists():
        print(f"no reference for {start} to {end} ({path.name}); runs with one: "
              + ", ".join(f"{k} {a} to {b}" for k, (a, b) in SCENARIOS.items()))
        return 1
    ref = json.loads(path.read_text(encoding="utf-8"))
    tol = ref["tolerance"]
    fails, n = [], 0

    def compare(what, got, want, t):
        nonlocal n
        n += 1
        if want is None:
            ok = np.isnan(got)
        else:
            ok = not np.isnan(got) and abs(got - want) <= t
        if not ok:
            fails.append(f"{what}: scene {got}, GEE {want} (tolerance {t})")

    def dates_of(g):
        return [dt.date(1970, 1, 1) + dt.timedelta(days=int(v)) for v in g["date"][:]]

    # ERA5
    era5 = nc["native/era5"]
    hours = [int(h) for h in era5["overpass"][:]]
    r, c = _pixel(era5, *ref["points"]["center"])
    for i, d in enumerate(dates_of(era5)):
        e = ref["era5"][d.isoformat()]
        for var, t in (("temperature_2m_mean", "temperature_K"),
                       ("temperature_2m_max", "temperature_K"),
                       ("soil_temperature_level_1_mean", "temperature_K"),
                       ("soil_moisture_l1_mean", "sm"), ("snow_depth_mean", "snow_m"),
                       ("precip_sum", "precip_m")):
            compare(f"era5 {d} {var}", float(era5[var][i, r, c]), e[var], tol[t])
        compare(f"era5 {d} era5_provisional", float(era5["era5_provisional"][i]),
                e["era5_provisional"], 0)
        for j, h in enumerate(hours):
            o = e["overpass"][str(h)]
            for var, t in (("temperature_2m_overpass", "temperature_K"),
                           ("soil_moisture_l1_overpass", "sm"),
                           ("precip_lookback", "precip_m"), ("precip_flag", "exact")):
                compare(f"era5 {d} {h:02d}Z {var}", float(era5[var][i, j, r, c]), o[var], tol[t])

    # SMAP L4 and SMAP VWC
    sm = nc["native/smap_l4"]
    r, c = _pixel(sm, *ref["points"]["center"])
    sm_hours = [int(h) for h in sm["overpass"][:]]
    for i, d in enumerate(dates_of(sm)):
        e = ref["smap_l4"][d.isoformat()]
        compare(f"smap_l4 {d} sm_surface_mean", float(sm["sm_surface_mean"][i, r, c]),
                e["sm_surface_mean"], tol["sm"])
        for j, h in enumerate(sm_hours):
            compare(f"smap_l4 {d} {h:02d}Z sm_surface_overpass",
                    float(sm["sm_surface_overpass"][i, j, r, c]),
                    e["overpass"][str(h)]["sm_surface_overpass"], tol["sm"])
    for pas in ("am", "pm"):
        g = nc[f"native/smap_vwc_{pas}"]
        r, c = _pixel(g, *ref["points"]["center"])
        for i, d in enumerate(dates_of(g)):
            want = ref["smap_vwc"].get(d.isoformat(), {}).get(pas)
            compare(f"smap_vwc_{pas} {d} vwc", float(g["vwc"][i, r, c]), want, tol["vwc_smap"])

    # MCD12Q1 class at each point
    lcg = nc["native/mcd12q1"]
    years = [int(y) for y in lcg["lc_year"][:]]
    k = years.index(ref["lc_year"]) if ref["lc_year"] in years else None
    for name, (lat, lon) in ref["points"].items():
        r, c = _pixel(lcg, lat, lon)
        got = float(lcg["LC_Type1"][k, r, c]) if k is not None else float("nan")
        compare(f"LC_Type1 {name}", got, ref["lc"][name], 0)

    # MYD09GA: NDVI masks, and the VWC inputs on clear days
    modis = nc["native/myd09ga"]
    clear_days = 0
    for name, (lat, lon) in ref["points"].items():
        r, c = _pixel(modis, lat, lon)
        for i, d in enumerate(dates_of(modis)):
            want = ref["ndvi"][name].get(d.isoformat())
            if want is None:
                # not clear in GEE: the scene must have filled or left it empty
                n += 1
                if int(modis["gapfill_flag"][i, r, c]) == 0 and \
                        not np.isnan(modis["ndvi"][i, r, c]):
                    fails.append(f"ndvi {d} {name}: GEE masks this pixel, but the scene "
                                 "has an observed (not gap-filled) value")
                continue
            clear_days += 1
            compare(f"ndvi {d} {name}", float(modis["ndvi"][i, r, c]), want, tol["ndvi"])
            n += 1
            if int(modis["gapfill_flag"][i, r, c]) != 0:
                fails.append(f"ndvi {d} {name}: clear in GEE but marked gap-filled")
            v = ref["vwc"][name][d.isoformat()]
            for var, t in (("ndvi_min", "ndvi"), ("ndvi_max", "ndvi"), ("vwc", "vwc")):
                compare(f"{var} {d} {name}", float(modis[var][i, r, c]), v[var], tol[t])

    # Static datasets at the center
    for grp, var, t in (("soil", "clay", "exact"), ("dem", "elevation", "elevation_m"),
                        ("worldcover", "worldcover", "exact")):
        g = nc[f"native/{grp}"]
        r, c = _pixel(g, *ref["points"]["center"])
        compare(f"{grp} {var}", float(g[var][r, c]), ref["static"][var], tol[t])

    # /resampled: both groups go to a finer grid, so each target pixel holds
    # the /native pixel under its center (nearest).
    for grp, var in (("era5", "temperature_2m_mean"), ("myd09ga", "vwc")):
        rs, nat = nc[f"resampled/{grp}"], nc[f"native/{grp}"]
        r, c = _pixel(rs, *ref["points"]["center"])
        x, y = float(rs["x"][c]), float(rs["y"][r])
        tr = Transformer.from_crs(CRS.from_wkt(rs["spatial_ref"].getncattr("crs_wkt")),
                                  CRS.from_wkt(nat["spatial_ref"].getncattr("crs_wkt")),
                                  always_xy=True)
        nr, ncol = _nearest(nat, *tr.transform(x, y))
        for i in range(len(nat["date"][:])):
            a, b = float(rs[var][i, r, c]), float(nat[var][i, nr, ncol])
            n += 1
            if not (a == b or (np.isnan(a) and np.isnan(b))):
                fails.append(f"resampled/{grp} {var} day {i}: {a}, native {b}")

    print(f"{n} comparisons ({clear_days} clear NDVI pixel-days), {len(fails)} mismatches")
    for f in fails:
        print("  MISMATCH", f)
    return 1 if fails else 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["reference"] and len(sys.argv) == 3 and sys.argv[2] in SCENARIOS:
        a, b = SCENARIOS[sys.argv[2]]
        out = reference_path(a, b)
        out.write_text(json.dumps(reference(a, b), indent=2) + "\n", encoding="utf-8")
        print(f"wrote {out}")
    elif sys.argv[1:2] == ["check"] and len(sys.argv) == 3:
        sys.exit(check(Path(sys.argv[2])))
    else:
        print(__doc__)
        sys.exit(2)
