"""Scene files: NetCDF4 with CF attributes (spec: Scene File).

Each group is self-contained: its own dimensions and coordinate variables, a
`spatial_ref` grid mapping with a GDAL GeoTransform, and a CF `coordinates`
attribute on every variable so GDAL/QGIS treat the file as raster only.
"""

from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path

import netCDF4
import numpy as np

from .model import STORAGE, Group, Scene, Var

EPOCH = dt.date(1970, 1, 1)


def date_values(days) -> np.ndarray:
    return np.array([(d - EPOCH).days for d in days], np.int32)


def _xy_attrs(grid):
    if grid.is_geographic():
        return ({"standard_name": "longitude", "long_name": "longitude of pixel center",
                 "units": "degrees_east"},
                {"standard_name": "latitude", "long_name": "latitude of pixel center",
                 "units": "degrees_north"})
    return ({"standard_name": "projection_x_coordinate", "long_name": "x of pixel center",
             "units": "m"},
            {"standard_name": "projection_y_coordinate", "long_name": "y of pixel center",
             "units": "m"})


def _store(v: Var):
    dtype, fill = STORAGE.get(v.kind, (None, None))
    data = v.data
    if dtype is None:
        dtype = data.dtype
        fill = None
    data = np.asarray(data)
    if np.dtype(dtype).kind in "ui" and data.dtype.kind == "f":
        data = np.where(np.isnan(data), fill if fill is not None else 0, data)
    return data.astype(dtype), np.dtype(dtype), fill


def write(path: Path, scene: Scene) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    if tmp.exists():
        tmp.unlink()
    with netCDF4.Dataset(tmp, "w", format="NETCDF4") as nc:
        nc.Conventions = "CF-1.8"
        for k, v in scene.attrs.items():
            nc.setncattr(k, v)
        g = nc.createGroup("aoi")
        g.createDimension("vertex", len(scene.vertices))
        lat = g.createVariable("lat", "f8", ("vertex",))
        lon = g.createVariable("lon", "f8", ("vertex",))
        lat[:] = [p[0] for p in scene.vertices]
        lon[:] = [p[1] for p in scene.vertices]
        lat.units, lon.units = "degrees_north", "degrees_east"
        lat.long_name, lon.long_name = "AOI vertex latitude", "AOI vertex longitude"
        lats = [p[0] for p in scene.vertices]
        lons = [p[1] for p in scene.vertices]
        g.bbox = json.dumps([min(lons), min(lats), max(lons), max(lats)])
        g.crs = "EPSG:4326"
        for grp in scene.groups:
            _write_group(nc, grp)
    os.replace(tmp, path)


def _write_group(nc, grp: Group):
    g = nc
    for part in grp.path.split("/"):
        g = g.groups[part] if part in g.groups else g.createGroup(part)
    for k, v in grp.attrs.items():
        g.setncattr(k, v)
    dims_used = {d for v in grp.vars for d in v.dims}
    for dim, (vals, attrs) in grp.coords.items():
        if dim not in dims_used:
            continue
        g.createDimension(dim, len(vals))
        cv = g.createVariable(dim, np.asarray(vals).dtype, (dim,))
        cv[:] = vals
        for k, a in attrs.items():
            cv.setncattr(k, a)
    if grp.grid is not None and ("x" in dims_used or "y" in dims_used):
        grid = grp.grid
        g.createDimension("y", grid.height)
        g.createDimension("x", grid.width)
        xa, ya = _xy_attrs(grid)
        xv = g.createVariable("x", "f8", ("x",))
        yv = g.createVariable("y", "f8", ("y",))
        xv[:], yv[:] = grid.x_centers(), grid.y_centers()
        for k, a in xa.items():
            xv.setncattr(k, a)
        for k, a in ya.items():
            yv.setncattr(k, a)
        sr = g.createVariable("spatial_ref", "i4")
        sr.crs_wkt = grid.wkt
        sr.spatial_ref = grid.wkt
        sr.GeoTransform = grid.geotransform()
    # 1-D variables such as aoi_coverage(date) are listed as CF auxiliary
    # coordinates of the maps that share their dimension. Otherwise GDAL/OGR
    # reads them as a vector table, and QGIS then locks the file.
    aux = [v for v in grp.vars if len(v.dims) == 1 and v.dims[0] not in ("x", "y")]
    for v in grp.vars:
        data, dtype, fill = _store(v)
        chunks = None
        if v.is_map:
            chunks = [1] * (len(v.dims) - 2) + [min(grp.grid.height, 512),
                                                 min(grp.grid.width, 512)]
        kw = {"zlib": True, "complevel": 4}
        if chunks:
            kw["chunksizes"] = chunks
        if fill is not None:
            kw["fill_value"] = fill
        var = g.createVariable(v.name, dtype, v.dims, **kw)
        var.set_auto_mask(False)
        var[:] = data
        if v.is_map:
            var.grid_mapping = "spatial_ref"
        other = [d for d in v.dims if d not in ("x", "y")]
        if v.is_map:
            other += [a.name for a in aux if a.dims[0] in v.dims]
        elif v in aux and not any(m.is_map and v.dims[0] in m.dims for m in grp.vars):
            # No map uses this dimension (e.g. landcover_year(date) in an
            # annual group): the 1-D variables list each other instead.
            peers = [a.name for a in aux if a.dims == v.dims and a is not v]
            other += peers or [v.name]
        if other:
            var.coordinates = " ".join(other)
        for k, a in v.attrs.items():
            var.setncattr(k, a if not isinstance(a, bool) else int(a))


# ----------------------------------------------------------------- reading

def read_header(path: Path):
    """(config dict, vertices, start, end, processing_version) or None if
    unreadable. Scenes without processing_version count as version 1."""
    try:
        with netCDF4.Dataset(path) as nc:
            cfg = json.loads(nc.getncattr("config"))
            lat = nc["aoi"]["lat"][:].tolist()
            lon = nc["aoi"]["lon"][:].tolist()
            pv = int(nc.getncattr("processing_version"))                 if "processing_version" in nc.ncattrs() else 1
            return (cfg, [[a, b] for a, b in zip(lat, lon)],
                    nc.getncattr("start_date"), nc.getncattr("end_date"), pv)
    except Exception:  # noqa: BLE001
        return None


def provisional_days(path: Path) -> dict[str, int]:
    """{provisional variable: number of days flagged} for every per-day
    provisional variable with at least one day flagged."""
    out = {}
    with netCDF4.Dataset(path) as nc:
        for key in nc["native"].groups:
            g = nc["native"][key]
            for name in g.variables:
                if name.endswith("_provisional"):
                    n = int(np.asarray(g[name][:]).sum())
                    if n:
                        out[name] = n
    return out


def scene_files(scene_dir: Path):
    if not scene_dir.exists():
        return []
    return sorted(p for p in scene_dir.glob("*.nc"))


def free_path(scene_dir: Path, aoi: str, start: dt.date, end: dt.date) -> Path:
    base = f"{aoi}_{start:%Y%m%d}_{end:%Y%m%d}"
    p = scene_dir / f"{base}.nc"
    n = 2
    while p.exists():
        p = scene_dir / f"{base}_{n}.nc"
        n += 1
    return p


def read_days(path: Path, key: str, want: set[dt.date]):
    """Day slices of a /native time-series group: ({date: {var: array}},
    grid dict), or ({}, None) if the scene has no such group. Each variable
    is read once, whatever the number of days."""
    with netCDF4.Dataset(path) as nc:
        if "native" not in nc.groups or key not in nc["native"].groups:
            return {}, None
        g = nc["native"][key]
        g.set_auto_mask(False)
        dates = [EPOCH + dt.timedelta(days=int(v)) for v in g["date"][:]]
        sr = g["spatial_ref"]
        gt = [float(t) for t in sr.GeoTransform.split()]
        grid = {"geotransform": gt, "shape": (len(g.dimensions["y"]), len(g.dimensions["x"])),
                "wkt": sr.crs_wkt}
        picks = [(i, d) for i, d in enumerate(dates) if d in want]
        out = {d: {} for _, d in picks}
        if not picks:
            return out, grid
        for name, var in g.variables.items():
            if "date" not in var.dimensions or name == "date":
                continue
            ax = var.dimensions.index("date")
            data = var[:]
            for i, d in picks:
                out[d][name] = np.take(data, i, axis=ax)
        return out, grid


def per_day_years(path: Path, names: list[str]) -> dict:
    """{var name: {date: value}} for landcover_year / vcf year variables."""
    out = {}
    with netCDF4.Dataset(path) as nc:
        for key in nc["native"].groups:
            g = nc["native"][key]
            for name in names:
                if name in g.variables:
                    dates = [EPOCH + dt.timedelta(days=int(v)) for v in g["date"][:]]
                    out[name] = dict(zip(dates, np.asarray(g[name][:]).tolist()))
    return out
