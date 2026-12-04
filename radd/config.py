"""Load and validate config.toml (spec: Customization, Configuration Keys)."""

from __future__ import annotations

import copy
import re
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

from .errors import InputError

AGGREGATIONS = {
    "static", "annual", "daily",
    "daily_mean", "daily_min", "daily_max", "daily_sum",
    "overpass",
}
DAILY_STATS = {"daily_mean": "_mean", "daily_min": "_min",
               "daily_max": "_max", "daily_sum": "_sum"}
KINDS = {"continuous", "categorical", "flag", "bitmask"}
TIME_STAMPS = {"instant", "start", "end"}
CF_BAND_KEYS = ("units", "long_name", "standard_name")

# Keys that do not affect the output, so they are left out of `config`.
NOT_RECORDED = ("availability_lag_days", "gee_project",
                "max_request_mb", "max_tile_splits")

SETTING_DEFAULTS = {
    "gee_project": "",
    "upsample_method": "nearest",
    "overpass_hours_utc": [],
    "precip_flag_mm_per_hour": [1.0, 25.4],
    "ndvi_percentiles": [5, 95],
    "ndvi_min_valid_obs": 20,
    "ndvi_max_current_classes": [10, 12],
    "max_gap_fill_days": 8,
    "min_valid_fraction": 0.5,
    "min_aoi_coverage": 0.9,
    "coverage_reference_year": 2020,
    "availability_lag_days": 8,
    "max_request_mb": 32,
    "max_tile_splits": 3,
}
REQUIRED = ("target_grid", "stem_factor_table", "ndvi_fallback_table")
# Keys that no longer exist, with what replaced them.
REMOVED = {"ndvi_window_days": "NDVI_max / NDVI_min now come from the previous "
                               "calendar year (spec: NDVI and VWC); remove it"}


@dataclass
class BandSpec:
    id: str
    aggregation: list
    kind: str
    time_stamp: str
    name: str
    store: bool
    units: str | None = None
    long_name: str | None = None
    standard_name: str | None = None

    def cf_attrs(self) -> dict:
        """Attributes written on every variable made from this band
        (spec: Variable Encoding)."""
        out = {"source_band": self.id}
        for k in CF_BAND_KEYS:
            if getattr(self, k):
                out[k] = getattr(self, k)
        return out

    def output_names(self) -> list[str]:
        out = []
        for agg in self.aggregation:
            if agg in DAILY_STATS:
                out.append(self.name + DAILY_STATS[agg])
            elif agg == "overpass":
                out.append(self.name + "_overpass")
            else:
                out.append(self.name)
        return out


@dataclass
class DatasetSpec:
    key: str
    collection: str
    step_hours: int | None
    year_dim: str | None
    year_var: str | None
    provisional_var: str | None
    optional: bool
    fallback_collection: str | None
    bands: dict[str, BandSpec]
    table: dict
    fallback_bands: dict | None = None        # stored band id -> fallback band id
    provisional_days: int | None = None       # time series: days that may still change
    coverage_reference_year: int | None = None

    @property
    def kind(self) -> str:
        if self.step_hours:
            return "timeseries"
        if self.year_dim:
            return "annual"
        return "static"

    @property
    def band_ids(self) -> list[str]:
        return list(self.bands)

    @property
    def step_minutes(self) -> int:
        return int(self.step_hours * 60)


@dataclass
class Config:
    settings: dict
    datasets: dict[str, DatasetSpec]
    path: Path

    def __getitem__(self, key):
        return self.settings[key]

    def get(self, key, default=None):
        return self.settings.get(key, default)

    def requested(self, optional: bool) -> list[DatasetSpec]:
        return [d for d in self.datasets.values() if optional or not d.optional]

    def record(self, requested: list[DatasetSpec]) -> dict:
        """The scene's `config` attribute (spec: Scene File)."""
        rec = {k: copy.deepcopy(v) for k, v in self.settings.items()
               if k not in NOT_RECORDED}
        rec["requested_datasets"] = sorted(d.key for d in requested)
        rec["datasets"] = {d.key: copy.deepcopy(d.table) for d in requested}
        return rec


def _fail(msg: str):
    raise InputError(f"config.toml: {msg}")


def _band(key: str, band_id: str, t: dict, ds_kind: str, step_hours) -> BandSpec:
    where = f"[datasets.{key}.bands.{band_id}]"
    agg = t.get("aggregation")
    if isinstance(agg, str):
        agg = [agg]
    if not agg or not all(a in AGGREGATIONS for a in agg):
        _fail(f"{where} aggregation must be a list of {sorted(AGGREGATIONS)}")
    kind = t.get("kind")
    if kind not in KINDS:
        _fail(f"{where} kind must be one of {sorted(KINDS)}")
    ts = t.get("time_stamp", "instant")
    if ts not in TIME_STAMPS:
        _fail(f"{where} time_stamp must be one of {sorted(TIME_STAMPS)}")
    allowed = {"timeseries": AGGREGATIONS - {"static", "annual"},
               "annual": {"annual"}, "static": {"static"}}[ds_kind]
    bad = [a for a in agg if a not in allowed]
    if bad:
        _fail(f"{where} aggregation {bad} does not fit a {ds_kind} dataset")
    if "daily" in agg and step_hours != 24:
        _fail(f"{where} aggregation 'daily' needs step_hours = 24")
    name = t.get("name", band_id)
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        _fail(f"{where} name '{name}' is not a valid variable name")
    for k in CF_BAND_KEYS:
        if k in t and not (isinstance(t[k], str) and t[k].strip()):
            _fail(f"{where} {k} must be a non-empty string")
    return BandSpec(id=band_id, aggregation=list(agg), kind=kind,
                    time_stamp=ts, name=name, store=bool(t.get("store", True)),
                    **{k: t.get(k) for k in CF_BAND_KEYS})


def _dataset(key: str, t: dict) -> DatasetSpec:
    where = f"[datasets.{key}]"
    if not re.fullmatch(r"[a-z0-9_]+", key):
        _fail(f"{where} dataset keys use lower-case letters, digits and _")
    coll = t.get("collection")
    if not coll:
        _fail(f"{where} needs a collection")
    step = t.get("step_hours")
    year_dim = t.get("year_dim")
    if step is not None and year_dim is not None:
        _fail(f"{where} sets both step_hours and year_dim")
    if step is not None and (step <= 0 or 24 % step):
        _fail(f"{where} step_hours must divide 24")
    ds_kind = "timeseries" if step else ("annual" if year_dim else "static")
    bands_t = t.get("bands") or {}
    if not bands_t:
        _fail(f"{where} has no band tables")
    bands = {b: _band(key, b, bt, ds_kind, step) for b, bt in bands_t.items()}
    prov_days = t.get("provisional_days")
    if prov_days is not None:
        if ds_kind != "timeseries":
            _fail(f"{where} provisional_days is for time-series datasets only")
        if not (isinstance(prov_days, int) and prov_days >= 0):
            _fail(f"{where} provisional_days must be a whole number of days")
    year_var = t.get("year_var", f"{year_dim}_used" if year_dim else None)
    if year_dim:
        prov_var = t.get("provisional_var", f"{year_dim.removesuffix('_year')}_provisional")
    else:
        prov_var = t.get("provisional_var", f"{key}_provisional") if prov_days is not None             else None
    fb_bands = t.get("fallback_bands")
    if fb_bands is not None:
        if not t.get("fallback_collection"):
            _fail(f"{where} fallback_bands needs fallback_collection")
        if not (isinstance(fb_bands, dict) and set(fb_bands) <= set(bands)
                and all(isinstance(v, str) and v for v in fb_bands.values())):
            _fail(f"{where} fallback_bands maps band table names to fallback band names")
    ref_year = t.get("coverage_reference_year")
    if ref_year is not None and not isinstance(ref_year, int):
        _fail(f"{where} coverage_reference_year must be a year")
    return DatasetSpec(
        key=key, collection=coll, step_hours=step, year_dim=year_dim,
        year_var=year_var, provisional_var=prov_var,
        optional=bool(t.get("optional", False)),
        fallback_collection=t.get("fallback_collection"),
        bands=bands, table=t, fallback_bands=fb_bands,
        provisional_days=prov_days, coverage_reference_year=ref_year)


def load_config(path: Path) -> Config:
    path = Path(path)
    if not path.exists():
        raise InputError(f"config file not found: {path}")
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise InputError(f"config.toml is not valid TOML: {e}") from e

    ds_tables = raw.pop("datasets", None) or {}
    for k, why in REMOVED.items():
        if k in raw:
            _fail(f"{k} is no longer used: {why}")
    settings = dict(SETTING_DEFAULTS)
    settings.update(raw)
    for k in REQUIRED:
        if k not in settings:
            _fail(f"missing required key {k}")

    tg = settings["target_grid"]
    for k in ("crs", "resolution", "origin_x", "origin_y"):
        if k not in tg:
            _fail(f"target_grid needs {k}")
    if settings["upsample_method"] not in ("nearest", "bilinear"):
        _fail("upsample_method must be 'nearest' or 'bilinear'")
    cov = settings["min_aoi_coverage"]
    if not 0 <= cov <= 1.01:
        _fail("min_aoi_coverage must be 0 to 1 (up to 1.01 when testing)")
    if cov > 1:
        print(f"WARNING: min_aoi_coverage = {cov} drops every slot "
              "(test setting).", file=sys.stderr)
    for h in settings["overpass_hours_utc"]:
        if not (isinstance(h, int) and 0 <= h <= 23):
            _fail("overpass_hours_utc must be whole hours 0-23")
    lb = settings.get("rain_lookback_hours")
    if lb is not None and not (isinstance(lb, int) and lb >= 1):
        _fail("rain_lookback_hours must be a whole number of hours, 1 or more")
    pf = settings["precip_flag_mm_per_hour"]
    if len(pf) != 2 or not 0 <= pf[0] <= pf[1]:
        _fail("precip_flag_mm_per_hour must be [lower, upper] with lower <= upper")
    if len(settings["ndvi_percentiles"]) != 2:
        _fail("ndvi_percentiles must be [low, high]")
    cur = settings["ndvi_max_current_classes"]
    if not (isinstance(cur, list) and all(isinstance(c, int) and 1 <= c <= 17 for c in cur)):
        _fail("ndvi_max_current_classes must be a list of IGBP classes (1-17)")
    fb = settings["ndvi_fallback_table"]
    if fb.get("ndvi_max") != "current" or "ndvi_min" not in fb:
        _fail('ndvi_fallback_table needs ndvi_min and ndvi_max = "current"')
    settings["stem_factor_table"] = {
        str(k): float(v) for k, v in settings["stem_factor_table"].items()}

    datasets = {k: _dataset(k, t) for k, t in ds_tables.items()}
    if not datasets:
        _fail("no [datasets.*] tables")
    return Config(settings=settings, datasets=datasets, path=path)


def collection_version(collection: str) -> str:
    """Pinned version for cache names: '061', '008', 'v02', or 'na'."""
    parts = collection.split("/")
    for p in parts:
        if re.fullmatch(r"v?\d{2,3}", p):
            return p
    m = re.search(r"_(\d{2,3})$", parts[-1])
    return m.group(1) if m else "na"
