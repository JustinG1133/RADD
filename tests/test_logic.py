"""Offline tests of RADD's rules (no Earth Engine needed)."""

import datetime as dt
from pathlib import Path

import numpy as np
import pytest

from radd.aoi import normalize, parse_vertex
from radd.config import load_config
from radd.errors import InputError
from radd.fetch import Slot, coverage
from radd.grid import (LATTICE_TOLERANCE_PX, Grid, crs_obj, fix_gee_wkt, lattice_offset_px,
                       native_window, project_polygon, target_grid, transformer)
from radd.model import Var
from radd.process import era5_extras, lookback_stamps, ndvi_vwc_vars, terrain_vars
from radd.resample import Sampler, choose_n, resample_var
from radd.timeslots import SlotPlan, day_start, fmt

ROOT = Path(__file__).resolve().parents[1]
D = dt.date(2023, 7, 1)


def hhmm(stamps):
    return [fmt(s)[5:16] for s in stamps]


# ------------------------------------------------------------------ slots

def test_era5_day_rules():
    plan = SlotPlan(60, 0)
    t = plan.day_stamps("instant", D)
    assert hhmm(t)[0] == "07-01 00:00" and hhmm(t)[-1] == "07-01 23:00" and len(t) == 24
    p = plan.day_stamps("end", D)          # precip: 01:00 through next 00:00
    assert hhmm(p)[0] == "07-01 01:00" and hhmm(p)[-1] == "07-02 00:00" and len(p) == 24
    assert hhmm(plan.overpass_stamps("instant", D, 12)) == ["07-01 12:00"]


def test_smap_day_and_ties():
    plan = SlotPlan(180, 90)               # stamps at 01:30, 04:30, ...
    d = plan.day_stamps("instant", D)
    assert hhmm(d) == ["07-01 01:30", "07-01 04:30", "07-01 07:30", "07-01 10:30",
                       "07-01 13:30", "07-01 16:30", "07-01 19:30", "07-01 22:30"]
    assert hhmm(plan.overpass_stamps("instant", D, 12)) == ["07-01 10:30", "07-01 13:30"]
    assert hhmm(plan.overpass_stamps("instant", D, 0)) == ["06-30 22:30", "07-01 01:30"]


def test_smap_start_stamps_on_the_hour():
    plan = SlotPlan(180, 0)                # stamps 00:00, 03:00 = step starts
    assert hhmm(plan.day_stamps("start", D))[0] == "07-01 00:00"
    assert hhmm(plan.overpass_stamps("start", D, 0)) == ["06-30 21:00", "07-01 00:00"]


def test_myd09ga_daily():
    plan = SlotPlan(1440, 0)
    assert hhmm(plan.day_stamps("start", D)) == ["07-01 00:00"]
    assert plan.nominal(day_start(D) + 5) == day_start(D)


def test_lookback():
    plan = SlotPlan(60, 0)
    s = lookback_stamps(plan, D, 12, 3)
    assert hhmm(s) == ["07-01 12:00", "07-01 11:00", "07-01 10:00"]


def test_precip_flag_uses_smap_rate_thresholds():
    cfg = load_config(ROOT / "config.toml")
    ds = cfg.datasets["era5"]
    plan = SlotPlan(60, 0)
    settings = {**cfg.settings, "overpass_hours_utc": [12], "rain_lookback_hours": 3}
    # 3 pixels: dry, 5 mm in the wettest hour, 30 mm in the wettest hour
    # (ERA5 total_precipitation is metres per hour)
    rates_mm = {10: [0.0, 1.0, 0.0], 11: [0.5, 5.0, 30.0], 12: [0.2, 0.0, 1.0]}
    slots = {}
    for hour, mm in rates_mm.items():
        stamp = day_start(D) + hour * 60
        slots[stamp] = Slot("t", True, np.ones((1, 3), bool),
                            {"total_precipitation": np.array([mm], np.float32) / 1000},
                            1.0, False)
    out = {v.name: v for v in era5_extras(ds, plan, slots, [D], (1, 3), settings)}
    assert set(out) == {"precip_lookback", "precip_flag"}
    assert out["precip_flag"].data[0, 0, 0].tolist() == [0, 1, 2]
    assert np.allclose(out["precip_lookback"].data[0, 0, 0] * 1000, [0.7, 6.0, 31.0])
    # a missing hour leaves the window unflagged (255) and the sum NaN
    slots[day_start(D) + 11 * 60] = Slot("t", False)
    out = {v.name: v for v in era5_extras(ds, plan, slots, [D], (1, 3), settings)}
    assert (out["precip_flag"].data == 255).all()
    assert np.isnan(out["precip_lookback"].data).all()


# WKT exactly as GEE returns it for MODIS (SR-ORG:6974): a WGS 84 datum, but
# the projection is on a sphere given by PARAMETER semi_major / semi_minor.
GEE_MODIS_WKT = """PROJCS["MODIS Sinusoidal", GEOGCS["WGS 84", DATUM["World Geodetic System 1984",
  SPHEROID["WGS 84", 6378137.0, 298.257223563, AUTHORITY["EPSG","7030"]], AUTHORITY["EPSG","6326"]],
  PRIMEM["Greenwich", 0.0, AUTHORITY["EPSG","8901"]], UNIT["degree", 0.017453292519943295],
  AXIS["Geodetic longitude", EAST], AXIS["Geodetic latitude", NORTH], AUTHORITY["EPSG","4326"]],
  PROJECTION["Sinusoidal"], PARAMETER["semi_major", 6371007.181], PARAMETER["semi_minor", 6371007.181],
  PARAMETER["central_meridian", 0.0], PARAMETER["false_easting", 0.0], PARAMETER["false_northing", 0.0],
  UNIT["m", 1.0], AXIS["x", EAST], AXIS["y", NORTH], AUTHORITY["SR-ORG","6974"]]"""


def test_modis_sinusoidal_matches_gee():
    # GEE puts (33.4504 N, 88.8184 W) at pixel (25414.3645, 13571.9040) of
    # the 463.3127 m MYD09GA grid; read as-is, pyproj is ~17 km off.
    a, x0, y0 = 463.3127165279165, -20015109.354, 10007554.677003
    gx, gy = x0 + 25414.36454076182 * a, y0 - 13571.903999281458 * a
    x, y = transformer("EPSG:4326", fix_gee_wkt(GEE_MODIS_WKT)).transform(-88.8184, 33.4504)
    assert abs(x - gx) < 1 and abs(y - gy) < 1
    x, y = transformer("EPSG:4326", GEE_MODIS_WKT).transform(-88.8184, 33.4504)
    assert abs(y - gy) > 10_000          # the bug the fix exists for
    wkt = crs_obj("EPSG:6933").to_wkt()
    assert fix_gee_wkt(wkt) == wkt       # other WKT is left alone


def test_3dep_tiles_share_a_lattice():
    # real 3DEP tile transforms (GEE, checked 2026-12-03): n33w088 and n33w089
    t88 = [9.25925927753796e-05, 0, -88.00055555649311, 0, -9.259259269220167e-05,
           33.00055555599499]
    t89 = [9.259259269220167e-05, 0, -89.00055555629325, 0, -9.259259269220167e-05,
           33.00055555599499]
    assert lattice_offset_px("EPSG:4269", t89, "EPSG:4269", t88) < LATTICE_TOLERANCE_PX
    half = list(t88)
    half[2] += t88[0] / 2                           # half a pixel off
    assert lattice_offset_px("EPSG:4269", t89, "EPSG:4269", half) == pytest.approx(0.5, abs=1e-3)
    assert lattice_offset_px("EPSG:4269", t89, "EPSG:4326", t88) == float("inf")


# --------------------------------------------------------------- coverage

def test_coverage_ignores_permanent_gaps():
    aoi = np.array([[1, 1], [1, 1]], bool)
    gap = np.array([[1, 1], [0, 0]], bool)         # bottom row is ocean
    valid = np.array([[1, 1], [0, 0]], bool)
    assert coverage(valid, aoi, gap) == 1.0
    assert coverage(valid, aoi, None) == 0.5
    assert coverage(None, aoi, gap) == 0.0
    assert coverage(valid, aoi, np.zeros_like(gap)) == 0.0


def test_dropped_slot_has_no_values():
    s = Slot("x", True, np.ones((2, 2), bool), {"b": np.ones((2, 2))}, 0.5, True)
    assert s.value("b") is None


# ------------------------------------------------------------------- NDVI

SETTINGS = {"max_gap_fill_days": 8, "ndvi_percentiles": [5, 95], "ndvi_min_valid_obs": 20,
            "ndvi_max_current_classes": [10, 12],
            "ndvi_fallback_table": {"ndvi_min": 0.1, "ndvi_max": "current"}}


def _ext(low=0.3, high=0.8, count=100):
    return {"ndvi_low": np.full((1, 1), low, np.float32),
            "ndvi_high": np.full((1, 1), high, np.float32),
            "ndvi_count": np.full((1, 1), count, np.uint16)}


def _ndvi_run(series, ext=None, lc_class=4, stem=12.77):
    """VWC for the last day of `series` (one pixel)."""
    days = [D + dt.timedelta(days=i) for i in range(len(series))]
    by_day = {d: (None if v is None else np.full((1, 1), v, np.float32))
              for d, v in zip(days, series)}
    req = days[-1:]
    exts = {req[0]: ext or _ext()}
    stems = {req[0]: np.full((1, 1), stem, np.float32)}
    lc = {req[0]: np.full((1, 1), lc_class, np.uint8)}
    return {v.name: v.data[0, 0, 0] for v in
            ndvi_vwc_vars(req, by_day, exts, stems, lc, (1, 1), SETTINGS)}


def test_gap_fill_holds_last_value():
    out = _ndvi_run([0.5] * 10 + [None] * 3)
    assert out["ndvi"] == pytest.approx(0.5)
    assert out["gapfill_flag"] == 1


def test_gap_longer_than_limit_stays_nan():
    out = _ndvi_run([0.5] + [None] * 9)
    assert np.isnan(out["ndvi"])


def test_vwc_uses_previous_year_extremes():
    # deciduous broadleaf forest: NDVI_max / NDVI_min are the year's percentiles,
    # not the current NDVI (Chan et al. 2013, annual extremes)
    out = _ndvi_run([0.6], _ext(0.3, 0.85))
    assert out["ndvi_min"] == pytest.approx(0.3) and out["ndvi_max"] == pytest.approx(0.85)
    expect = 1.9134 * 0.6 ** 2 - 0.3215 * 0.6 + 12.77 * (0.85 - 0.3) / (1 - 0.3)
    assert out["vwc"] == pytest.approx(expect, rel=1e-5)
    assert out["fallback_flag"] == 0


def test_crops_and_grass_use_current_ndvi_as_max():
    out = _ndvi_run([0.6], _ext(0.25, 0.85), lc_class=12, stem=3.5)
    assert out["ndvi_max"] == pytest.approx(0.6) and out["ndvi_min"] == pytest.approx(0.25)
    expect = 1.9134 * 0.6 ** 2 - 0.3215 * 0.6 + 3.5 * (0.6 - 0.25) / (1 - 0.25)
    assert out["vwc"] == pytest.approx(expect, rel=1e-5)


def test_stem_term_clamped_at_zero():
    # cropland before green-up: current NDVI (NDVI_max) below last year's NDVI_min
    out = _ndvi_run([0.2], _ext(0.3, 0.85), lc_class=12, stem=3.5)
    assert out["vwc"] == pytest.approx(1.9134 * 0.2 ** 2 - 0.3215 * 0.2, rel=1e-5)


def test_fallback_when_too_few_obs_in_year():
    out = _ndvi_run([0.6], _ext(0.3, 0.85, count=19))
    assert out["fallback_flag"] == 1
    assert out["ndvi_min"] == pytest.approx(0.1) and out["ndvi_max"] == pytest.approx(0.6)
    out = _ndvi_run([None], _ext(0.3, 0.85, count=19))
    assert np.isnan(out["ndvi_min"]) and np.isnan(out["ndvi_max"]) and np.isnan(out["vwc"])


def test_vwc_clamped_and_zero_for_bare_classes():
    assert _ndvi_run([0.1], _ext(0.1, 0.1))["vwc"] == 0.0           # NDVI term < 0
    assert _ndvi_run([0.6], lc_class=16)["vwc"] == 0.0


def test_extremes_year_and_history():
    from radd.process import extremes_year, history_days
    cfg = load_config(ROOT / "config.toml")
    assert extremes_year(dt.date(2023, 1, 1)) == 2022
    assert history_days(cfg.datasets["myd09ga"], cfg.settings) == 8


def test_provisional_flags():
    from radd.process import provisional_flags
    built = dt.date(2026, 12, 3)
    # 2026-09-04 is exactly 90 days old: not provisional (day > built - 90)
    days = [dt.date(2026, 9, 4), dt.date(2026, 9, 5), dt.date(2026, 11, 25)]
    assert provisional_flags(days, built, 90).tolist() == [0, 1, 1]


def test_overpass_cell_methods_mention_ties():
    cfg = load_config(ROOT / "config.toml")
    ds = cfg.datasets["smap_l4"]
    plan = SlotPlan(180, 90)
    tie = dict(zip(plan.overpass_stamps("instant", D, 12), (0.2, 0.3)))
    slots = {s: Slot("t", True, np.ones((1, 1), bool),
                     {b: np.full((1, 1), tie.get(s, 0.1), np.float32) for b in ds.bands},
                     1.0, False)
             for s in plan.day_stamps("instant", D)}
    from radd.process import timeseries_vars
    out = {v.name: v for v in timeseries_vars(ds, plan, slots, [D], (1, 1),
                                              {**cfg.settings, "overpass_hours_utc": [12]})
           if v.name == "sm_surface_overpass"}
    v = out["sm_surface_overpass"]
    assert v.data[0, 0, 0, 0] == pytest.approx(0.25)           # mean of the tie
    assert "equally close" in v.attrs["cell_methods"]


# ---------------------------------------------------------------- terrain

def test_terrain_plane_facing_east():
    g = Grid("EPSG:6933", crs_obj("EPSG:6933").to_wkt(), (10.0, 0, 0, 0, -10.0, 0), 5, 5)
    cols = np.arange(5)[None, :] * 10.0
    elev = np.broadcast_to(-cols, (5, 5)).astype(np.float32)   # falls toward +x (east)
    v = {x.name: x.data for x in terrain_vars(elev, g)}
    assert v["slope"][2, 2] == pytest.approx(45.0, abs=1e-4)
    assert v["aspect_sin"][2, 2] == pytest.approx(1.0, abs=1e-6)   # downslope = east
    assert v["aspect_cos"][2, 2] == pytest.approx(0.0, abs=1e-6)
    assert np.isnan(v["slope"][0, 0])


# --------------------------------------------------------------- resample

def _grids():
    wkt = crs_obj("EPSG:6933").to_wkt()
    src = Grid("EPSG:6933", wkt, (10.0, 0, 0, 0, -10.0, 400.0), 40, 40)
    dst = Grid("EPSG:6933", wkt, (200.0, 0, 0, 0, -200.0, 400.0), 2, 2)
    return src, dst


def test_area_weighted_mean_and_min_valid():
    src, dst = _grids()
    data = np.ones((40, 40), np.float32)
    data[:, 20:] = 3.0
    data[:20, :20] = np.nan                 # top-left output pixel fully NaN
    s = Sampler(src, dst, choose_n(src, dst))
    out = resample_var(Var("v", ("y", "x"), data, "continuous"), s,
                       {"min_valid_fraction": 0.5, "upsample_method": "nearest"}).data
    assert np.isnan(out[0, 0])
    assert out[0, 1] == pytest.approx(3.0)
    assert out[1, 0] == pytest.approx(1.0)


def test_blockwise_resampling_matches_one_piece():
    from radd.resample import resample_maps
    src, dst = _grids()
    rng = np.random.default_rng(0)
    cont = rng.random((3, 40, 40)).astype(np.float32)
    cont[1, :7, :9] = np.nan
    cat = rng.integers(1, 5, (40, 40)).astype(np.uint8)
    maps = [Var("v", ("date", "y", "x"), cont, "continuous"),
            Var("c", ("y", "x"), cat, "categorical")]
    st = {"min_valid_fraction": 0.5, "upsample_method": "nearest"}
    whole = {v.name: v.data for v in resample_maps(maps, src, dst, st, budget=1 << 30)}
    tiny = {v.name: v.data for v in resample_maps(maps, src, dst, st, budget=1)}
    for k in whole:
        assert np.array_equal(whole[k], tiny[k], equal_nan=True)


def test_mode_for_categorical():
    src, dst = _grids()
    data = np.full((40, 40), 12, np.uint8)
    data[:20, :15] = 5
    s = Sampler(src, dst, choose_n(src, dst))
    out = resample_var(Var("c", ("y", "x"), data, "categorical"), s,
                       {"min_valid_fraction": 0.5, "upsample_method": "nearest"}).data
    assert out[0, 0] == 5 and out[1, 1] == 12


# -------------------------------------------------------------------- AOI

def test_aoi_normalize():
    cw = [(1, 0), (1, 1), (0, 1), (0, 0), (1, 0)]            # clockwise, repeated
    v = normalize(cw)
    assert len(v) == 4
    from shapely.geometry import LinearRing
    assert LinearRing([(b, a) for a, b in v]).is_ccw
    with pytest.raises(InputError):
        normalize([(0, 0), (1, 1), (0, 1), (1, 0)])          # bow tie
    with pytest.raises(InputError):
        parse_vertex("33.1234567,-88.1")
    with pytest.raises(InputError):
        parse_vertex("95,-88.1")


def test_target_grid_snaps_to_origin():
    v = normalize([(33.44, -88.83), (33.44, -88.80), (33.46, -88.80), (33.46, -88.83)])
    g = target_grid({"crs": "EPSG:6933", "resolution": 200, "origin_x": -17367530.45,
                     "origin_y": 7314540.83}, v)
    assert ((g.c + 17367530.45) / 200) == pytest.approx(round((g.c + 17367530.45) / 200))
    assert ((7314540.83 - g.f) / 200) == pytest.approx(round((7314540.83 - g.f) / 200))


def test_native_window_has_margin():
    v = normalize([(33.44, -88.83), (33.44, -88.80), (33.46, -88.80), (33.46, -88.83)])
    wkt = crs_obj("EPSG:4326").to_wkt()
    poly = project_polygon(v, wkt)
    g = native_window("EPSG:4326", wkt, (0.25, 0, -180.125, 0, -0.25, 90.125), poly)
    assert g.width >= 3 and g.height >= 3


# ----------------------------------------------------------------- config

def test_aoi_rules_on_load_and_antimeridian():
    from radd.aoi import check_in_crs, check_vertices
    with pytest.raises(InputError):
        normalize([(10, 179), (11, -179), (11, 179)])           # 358 degrees wide
    good = normalize([(33.44, -88.83), (33.44, -88.80), (33.46, -88.80)])
    check_vertices("ok", good)
    for bad in (good[::-1],                                     # clockwise
                good + [good[0]],                               # closed ring
                [[33.1234567, -88.8]] + good[1:]):              # 7 decimals
        with pytest.raises(InputError):
            check_vertices("bad", bad)
    check_in_crs("ok", good, "EPSG:6933")
    with pytest.raises(InputError):
        check_in_crs("polar", [[87, 0], [87, 1], [88, 1]], "EPSG:6933")


def test_cache_names_change_with_window_and_bands():
    from radd.store import Paths, request_hash
    src, dst = _grids()
    h1 = request_hash(["b0"], {"b0": "float32"}, src)
    assert h1 == request_hash(["b0"], {"b0": "float32"}, src)
    assert h1 != request_hash(["b10"], {"b10": "float32"}, src)
    assert h1 != request_hash(["b0"], {"b0": "float32"}, src.subgrid(0, 39, 0, 40))
    paths = Paths(ROOT, "X", "abc")
    assert paths.static("soil", "OpenLandMap/SOL/x/v02", h1).name == f"v02_abc_{h1}.npz"


def test_tile_reused_only_for_the_same_grid(tmp_path, monkeypatch):
    from radd import gee
    src, _ = _grids()
    calls = []

    def fake_compute(image, grid, what):
        calls.append(grid)
        return {"b": np.full(grid.shape, len(calls), np.float32)}

    monkeypatch.setattr(gee, "_compute", fake_compute)
    nd = {"b": "float32"}
    part = tmp_path / "20230701.tile_0_0.npz"
    tile = src.subgrid(0, 20, 0, 20)
    first = gee._fetch_split(None, tile, nd, "t", 0, 3, part)
    again = gee._fetch_split(None, tile, nd, "t", 0, 3, part)       # read from the file
    assert len(calls) == 1 and np.array_equal(first["b"], again["b"])
    moved = src.subgrid(1, 21, 0, 20)                                # another plan's tile
    gee._fetch_split(None, moved, nd, "t", 0, 3, part)
    assert len(calls) == 2


def test_tile_names(tmp_path):
    from radd import gee
    raw = tmp_path / "20230701.npz"
    for n in ("20230701.tile_0_1.npz", "20230701.tile_0_1_10.npz", "20230701.npz"):
        (tmp_path / n).write_bytes(b"")
    assert [p.name for p in gee.tile_files(raw)] == ["20230701.tile_0_1.npz",
                                                     "20230701.tile_0_1_10.npz"]


def test_config_removed_and_new_keys(tmp_path):
    cfg = load_config(ROOT / "config.toml")
    assert cfg.datasets["era5"].provisional_var == "era5_provisional"
    assert cfg.datasets["dem"].fallback_bands == {"elevation": "DEM"}
    assert "snow_depth" in cfg.datasets["era5"].bands
    text = (ROOT / "config.toml").read_text(encoding="utf-8")
    old = tmp_path / "config.toml"
    old.write_text("ndvi_window_days = 16\n" + text, encoding="utf-8")
    with pytest.raises(InputError):
        load_config(old)


def test_config_record_excludes_non_output_keys():
    cfg = load_config(ROOT / "config.toml")
    rec = cfg.record(cfg.requested(False))
    for k in ("availability_lag_days", "gee_project", "max_request_mb", "max_tile_splits"):
        assert k not in rec
    assert "mod44b" not in rec["datasets"]
    assert "mod44b" in cfg.record(cfg.requested(True))["datasets"]


def test_band_cf_attributes_reach_the_variables():
    cfg = load_config(ROOT / "config.toml")
    t2m = cfg.datasets["era5"].bands["temperature_2m"]
    assert t2m.cf_attrs() == {"source_band": "temperature_2m", "units": "K",
                              "long_name": "air temperature at 2 m",
                              "standard_name": "air_temperature"}
    # every stored continuous band has units
    for ds in cfg.datasets.values():
        for b in ds.bands.values():
            if b.store and b.kind == "continuous":
                assert b.units, f"{ds.key}.{b.id} has no units"


# ------------------------------------------------------------ input errors

def test_bad_aois_json_is_an_input_error(tmp_path):
    from radd.aoi import load_aois
    from radd.cli import main
    bad = tmp_path / "aois.json"
    for text in ("{ not json", '["a list"]', '{"X": {"verts": []}}'):
        bad.write_text(text, encoding="utf-8")
        with pytest.raises(InputError):
            load_aois(bad)
        # --define-aoi reads the file too: exit 2, not a traceback
        assert main(["--define-aoi", "Y", "1,1", "1,2", "2,2"], root=tmp_path) == 2


def test_gee_init_network_vs_setup(monkeypatch):
    from radd import gee
    from radd.errors import NetworkError
    monkeypatch.setattr(gee.time, "sleep", lambda s: None)

    def failing(exc):
        def init(**kw):
            raise exc
        return init

    monkeypatch.setattr(gee.ee, "Initialize", failing(ConnectionError("offline")))
    with pytest.raises(NetworkError):
        gee.init("p")
    try:                                     # wrapped, as the EE client does
        raise RuntimeError("request failed") from ConnectionError("reset")
    except RuntimeError as wrapped:
        monkeypatch.setattr(gee.ee, "Initialize", failing(wrapped))
    with pytest.raises(NetworkError):
        gee.init("p")
    monkeypatch.setattr(gee.ee, "Initialize",
                        failing(Exception("Please run earthengine authenticate")))
    with pytest.raises(InputError):
        gee.init("p")


# --------------------------------------------------------- resample / tiles

def test_choose_n_with_geographic_target():
    src, _ = _grids()                                      # 10 m, EPSG:6933
    geo = Grid("EPSG:4326", crs_obj("EPSG:4326").to_wkt(),
               (0.002, 0, -88.83, 0, -0.002, 33.46), 10, 10)   # ~200 m pixels
    assert choose_n(src, geo) > 1                          # area-weighted, not nearest


def test_split_quarters_of_a_single_request_are_saved(tmp_path, monkeypatch):
    from radd import gee
    from radd.errors import NetworkError
    src, _ = _grids()
    computed = []
    fail_once = {"left": 1}

    def fake_compute(image, grid, what):
        if grid.shape == src.shape:
            raise gee.SplitNeeded("User memory limit exceeded")
        if grid.c > 0 and grid.f < 400 and fail_once["left"]:   # bottom-right quarter
            fail_once["left"] -= 1
            raise NetworkError("dropped")
        computed.append((grid.c, grid.f))
        return {"b": np.full(grid.shape, grid.c + grid.f, np.float32)}

    monkeypatch.setattr(gee, "_compute", fake_compute)
    prefix = tmp_path / "20230701.npz"
    with pytest.raises(NetworkError):
        gee.fetch(None, src, {"b": "float32"}, "t", 32, 3, prefix)
    assert len(computed) == 3                                # three quarters saved
    assert len(gee.tile_files(prefix)) == 3
    out, tiles = gee.fetch(None, src, {"b": "float32"}, "t", 32, 3, prefix)
    assert len(computed) == 4                                # only the failed one again
    assert [p.name for p in tiles] == [f"20230701.tile_0_0_{q}.npz"
                                       for q in ("00", "01", "10", "11")]
    assert out["b"][0, 0] == 400 and out["b"][-1, -1] == 200 + 200


# ------------------------------------------------------------------ scenes

def test_read_days_returns_the_requested_days(tmp_path):
    from radd import scene
    from radd.model import Group, Scene
    src, _ = _grids()
    days = [D + dt.timedelta(days=i) for i in range(4)]
    t2m = np.arange(4 * 40 * 40, dtype=np.float32).reshape(4, 40, 40)
    cov = np.array([1.0, 0.5, 0.9, 0.0], np.float32)
    coords = {"date": (scene.date_values(days), {"units": "days since 1970-01-01"})}
    grp = Group("native/era5", src, coords,
                [Var("t2m", ("date", "y", "x"), t2m, "continuous"),
                 Var("aoi_coverage", ("date",), cov, "coverage")])
    path = tmp_path / "s.nc"
    scene.write(path, Scene({}, [[0, 0], [0, 1], [1, 1]], [grp]))
    got, grid = scene.read_days(path, "era5", {days[1], days[3]})
    assert set(got) == {days[1], days[3]}
    assert np.array_equal(got[days[3]]["t2m"], t2m[3])
    assert float(got[days[1]]["aoi_coverage"]) == pytest.approx(0.5)
    assert grid["shape"] == (40, 40)
    assert scene.read_days(path, "smap_l4", {days[0]}) == ({}, None)
