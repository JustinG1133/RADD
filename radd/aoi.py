"""Areas of interest saved in aois.json (spec: User Inputs)."""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from shapely.geometry import LinearRing, Polygon

from .errors import InputError

NAME_RE = re.compile(r"^[A-Za-z0-9_-]+$")
VERTEX_FORMAT = ("lat,lon in decimal degrees with up to 6 decimal places, "
                 "e.g. 33.4504,-88.8184")


def define_instructions() -> str:
    return ("Define an AOI with:\n"
            "  python RADD.py --define-aoi NAME lat,lon lat,lon lat,lon "
            "[lat,lon ...]\n"
            f"  (at least 3 vertices; each vertex is {VERTEX_FORMAT}; NAME uses "
            "letters, digits, _ and -)")


def _number(text: str, what: str, lo: float, hi: float) -> float:
    text = text.strip()
    if not re.fullmatch(r"[+-]?\d+(\.\d+)?", text):
        raise InputError(f"{what} '{text}' is not a decimal number. "
                         f"Use {VERTEX_FORMAT}.")
    if "." in text and len(text.split(".")[1]) > 6:
        raise InputError(f"{what} '{text}' has more than 6 decimal places. "
                         f"Use {VERTEX_FORMAT}.")
    v = float(text)
    if not lo <= v <= hi:
        raise InputError(f"{what} {v} is out of range ({lo} to {hi}). "
                         f"Use {VERTEX_FORMAT}.")
    return v


def parse_vertex(text: str) -> tuple[float, float]:
    parts = text.split(",")
    if len(parts) != 2:
        raise InputError(f"vertex '{text}' is not lat,lon. Use {VERTEX_FORMAT}.")
    return (_number(parts[0], "latitude", -90, 90),
            _number(parts[1], "longitude", -180, 180))


def normalize(vertices: list[tuple[float, float]]) -> list[list[float]]:
    """Drop a repeated last vertex, reject bad polygons, store CCW."""
    v = [tuple(p) for p in vertices]
    if len(v) > 1 and v[-1] == v[0]:
        v = v[:-1]
    if len(v) < 3:
        raise InputError("an AOI needs at least 3 distinct vertices.")
    _check_shape(v)
    if not LinearRing([(lon, lat) for lat, lon in v]).is_ccw:
        v = v[::-1]
    return [[lat, lon] for lat, lon in v]


def _check_shape(v) -> None:
    ring = LinearRing([(lon, lat) for lat, lon in v])
    if not ring.is_simple:
        raise InputError("the AOI polygon intersects itself.")
    if Polygon(ring).area == 0:
        raise InputError("the AOI polygon has no area.")
    lons = [lon for _, lon in v]
    if max(lons) - min(lons) >= 180:
        raise InputError(
            "the AOI spans 180 degrees of longitude or more. Edges are straight "
            "lines in lat/lon, so an AOI across the antimeridian would wrap the "
            "long way round the globe; split it into two AOIs instead.")


def check_vertices(name: str, vertices) -> None:
    """Re-check an AOI read from aois.json against the stored-form rules
    (spec: AOI File), since the file may be edited by hand."""
    def bad(why):
        raise InputError(f"AOI '{name}' in aois.json {why}. Re-define it with "
                         "--define-aoi.\n" + define_instructions())
    try:
        v = [(float(p[0]), float(p[1])) for p in vertices if len(p) == 2]
    except (TypeError, ValueError, IndexError):
        bad("has a vertex that is not a [lat, lon] pair of numbers")
    if len(v) != len(vertices):
        bad("has a vertex that is not a [lat, lon] pair")
    if len(v) < 3:
        bad("has fewer than 3 vertices")
    for lat, lon in v:
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            bad(f"has a vertex out of range ({lat}, {lon})")
        if round(lat, 6) != lat or round(lon, 6) != lon:
            bad(f"has a vertex with more than 6 decimal places ({lat}, {lon})")
    if v[0] == v[-1]:
        bad("repeats its first vertex at the end (the ring must not be closed)")
    try:
        _check_shape(v)
    except InputError as e:
        bad(f"is not valid: {e}")
    if not LinearRing([(lon, lat) for lat, lon in v]).is_ccw:
        bad("is not stored counter-clockwise")


def check_in_crs(name: str, vertices, crs: str) -> None:
    """The AOI must lie inside the area of use of target_grid's CRS."""
    from pyproj import CRS
    area = CRS.from_user_input(crs).area_of_use
    if area is None:
        return
    lats = [p[0] for p in vertices]
    lons = [p[1] for p in vertices]
    if (min(lats) < area.south or max(lats) > area.north or
            min(lons) < area.west or max(lons) > area.east):
        raise InputError(
            f"AOI '{name}' is outside the area of use of target_grid's CRS {crs} "
            f"({area.south} to {area.north} latitude, {area.west} to {area.east} "
            "longitude).")


def _read_aoi_file(path: Path) -> dict:
    """aois.json as {name: {"vertices": ...}}; an input error (exit 2) if the
    file is not valid JSON of that shape, since it may be edited by hand."""
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise InputError(f"{path.name} is not valid JSON: {e}. Fix or delete it, "
                         "then re-define the AOIs.\n" + define_instructions()) from e
    if not isinstance(data, dict):
        raise InputError(f"{path.name} must be a JSON object of "
                         '{"NAME": {"vertices": [[lat, lon], ...]}}.')
    for k, v in data.items():
        if not (isinstance(v, dict) and isinstance(v.get("vertices"), list)):
            raise InputError(f"AOI '{k}' in {path.name} has no \"vertices\" list. "
                             "Re-define it with --define-aoi.\n" + define_instructions())
    return data


def load_aois(path: Path) -> dict[str, list[list[float]]]:
    data = _read_aoi_file(Path(path))
    return {k: v["vertices"] for k, v in data.items()}


def save_aoi(path: Path, name: str, vertices: list[list[float]]) -> None:
    if not NAME_RE.fullmatch(name):
        raise InputError(f"AOI name '{name}' may only use letters, digits, _ and -.")
    path = Path(path)
    data = _read_aoi_file(path)
    data[name] = {"vertices": vertices}
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def geom_hash(vertices: list[list[float]]) -> str:
    text = json.dumps([[round(a, 6), round(b, 6)] for a, b in vertices])
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def lonlat_polygon(vertices: list[list[float]]) -> Polygon:
    return Polygon([(lon, lat) for lat, lon in vertices])


def ee_geometry(vertices):
    import ee
    return ee.Geometry.Polygon([[[lon, lat] for lat, lon in vertices]],
                               proj="EPSG:4326", geodesic=False)
