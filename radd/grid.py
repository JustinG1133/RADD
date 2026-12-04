"""Native windows, AOI pixel masks, tiling and the target grid.

Spec: Processing rules (Native grids, Extent, Tiling) and Image Selection and
Coverage (AOI pixels).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
import shapely
from pyproj import CRS, Transformer
from shapely.geometry import Polygon


@dataclass(frozen=True)
class Grid:
    crs: str                 # code as GEE names it (e.g. "SR-ORG:6974")
    wkt: str                 # WKT for pyproj and the scene's spatial_ref
    transform: tuple         # (a, b, c, d, e, f): x = a*col + b*row + c
    width: int
    height: int

    @property
    def a(self):
        return self.transform[0]

    @property
    def c(self):
        return self.transform[2]

    @property
    def e(self):
        return self.transform[4]

    @property
    def f(self):
        return self.transform[5]

    @property
    def shape(self):
        return (self.height, self.width)

    def x_centers(self) -> np.ndarray:
        return self.c + (np.arange(self.width) + 0.5) * self.a

    def y_centers(self) -> np.ndarray:
        return self.f + (np.arange(self.height) + 0.5) * self.e

    def geotransform(self) -> str:
        a, b, c, d, e, f = self.transform
        return f"{c!r} {a!r} {b!r} {f!r} {d!r} {e!r}"

    def is_geographic(self) -> bool:
        return crs_obj(self.wkt).is_geographic

    def to_dict(self) -> dict:
        return {"crs": self.crs, "wkt": self.wkt,
                "transform": list(self.transform),
                "width": self.width, "height": self.height}

    @classmethod
    def from_dict(cls, d: dict) -> "Grid":
        return cls(d["crs"], d["wkt"], tuple(float(v) for v in d["transform"]),
                   int(d["width"]), int(d["height"]))

    def same_as(self, other: "Grid") -> bool:
        return (self.crs == other.crs and self.shape == other.shape and
                np.allclose(self.transform, other.transform, rtol=0, atol=1e-9))

    def pixel_size_m(self) -> float:
        """Approximate pixel edge in metres (square root of its area)."""
        if self.is_geographic():
            lat = math.radians(float(np.mean(self.y_centers())))
            return math.sqrt(abs(self.a) * 111320 * math.cos(lat) *
                             abs(self.e) * 110574)
        return math.sqrt(abs(self.a * self.e))

    def subgrid(self, r0: int, r1: int, c0: int, c1: int) -> "Grid":
        a, b, c, d, e, f = self.transform
        return Grid(self.crs, self.wkt, (a, b, c + c0 * a, d, e, f + r0 * e),
                    c1 - c0, r1 - r0)


# A tile is on another's pixel grid if it is within this many pixels of it.
LATTICE_TOLERANCE_PX = 0.01
# Pixel-size differences are judged over this many pixels (a 3DEP tile is
# 10,812 pixels wide).
LATTICE_SPAN_PX = 10_000


def lattice_offset_px(crs_a: str, t_a, crs_b: str, t_b) -> float:
    """How far grid b is from grid a's pixel lattice, in pixels: the larger of
    b's origin offset from a's nearest pixel corner and the drift a
    pixel-size difference causes over LATTICE_SPAN_PX pixels. inf if the CRS
    differs or either grid is rotated."""
    a, b, c, d, e, f = (float(v) for v in t_a)
    a2, b2, c2, d2, e2, f2 = (float(v) for v in t_b)
    if crs_a != crs_b or b or d or b2 or d2:
        return math.inf
    drift = max(abs(a2 - a) / abs(a), abs(e2 - e) / abs(e)) * LATTICE_SPAN_PX
    kx, ky = (c2 - c) / a, (f2 - f) / e
    offset = max(abs(kx - round(kx)), abs(ky - round(ky)))
    return max(offset, drift)


_SPHERE_PARAM = re.compile(r'PARAMETER\[\s*"semi_(major|minor)"\s*,\s*([0-9.eE+-]+)\s*\]')


def fix_gee_wkt(wkt: str) -> str:
    """WKT that pyproj reads as GEE means it.

    GEE gives the MODIS sinusoidal grid (SR-ORG:6974) a WGS 84 datum plus
    PARAMETER["semi_major"/"semi_minor", 6371007.181]: a sphere. pyproj drops
    those parameters and projects on the WGS 84 ellipsoid, which puts the AOI
    about 17 km off at 33 N. The projection is rebuilt on the stated sphere
    (spec: Native Grids). WKT without those parameters is returned unchanged."""
    params = {k: float(v) for k, v in _SPHERE_PARAM.findall(wkt)}
    if "major" not in params:
        return wkt
    a = params["major"]
    b = params.get("minor", a)
    d = CRS.from_wkt(wkt).to_dict()
    for k in ("datum", "ellps", "towgs84", "R", "a", "b", "rf", "f"):
        d.pop(k, None)
    d.update({"R": a} if a == b else {"a": a, "b": b})
    return CRS.from_dict(d).to_wkt()


@lru_cache(maxsize=None)
def crs_obj(wkt_or_code: str) -> CRS:
    return CRS.from_user_input(wkt_or_code)


@lru_cache(maxsize=None)
def transformer(src: str, dst: str) -> Transformer:
    return Transformer.from_crs(crs_obj(src), crs_obj(dst), always_xy=True)


def _densified_lonlat(vertices, per_edge: int = 64):
    pts = [(lon, lat) for lat, lon in vertices]
    pts.append(pts[0])
    lons, lats = [], []
    for (x0, y0), (x1, y1) in zip(pts[:-1], pts[1:]):
        t = np.linspace(0, 1, per_edge, endpoint=False)
        lons.append(x0 + (x1 - x0) * t)
        lats.append(y0 + (y1 - y0) * t)
    return np.concatenate(lons), np.concatenate(lats)


def project_polygon(vertices, dst: str) -> Polygon:
    """AOI polygon in the destination CRS, edges densified so curved
    projections (e.g. MODIS sinusoidal) are followed."""
    lon, lat = _densified_lonlat(vertices)
    x, y = transformer("EPSG:4326", dst).transform(lon, lat)
    return Polygon(np.column_stack([x, y]))


def grid_outline(grid: Grid, dst: str, per_edge: int = 32) -> Polygon:
    """Outer edge of `grid`, densified and projected into `dst`."""
    x0, x1 = sorted([grid.c, grid.c + grid.width * grid.a])
    y0, y1 = sorted([grid.f, grid.f + grid.height * grid.e])
    t = np.linspace(0, 1, per_edge, endpoint=False)
    xs = np.concatenate([x0 + (x1 - x0) * t, np.full(per_edge, x1),
                         x1 - (x1 - x0) * t, np.full(per_edge, x0)])
    ys = np.concatenate([np.full(per_edge, y0), y0 + (y1 - y0) * t,
                         np.full(per_edge, y1), y1 - (y1 - y0) * t])
    x, y = transformer(grid.wkt, dst).transform(xs, ys)
    return Polygon(np.column_stack([x, y]))


def native_window(crs: str, wkt: str, base_transform, poly: Polygon) -> Grid:
    """Smallest block of whole native pixels covering the AOI bounding box,
    plus one native pixel on every side."""
    a, b, c, d, e, f = base_transform
    if b or d:
        raise ValueError("sheared native grids are not supported")
    minx, miny, maxx, maxy = poly.bounds
    cols = sorted([(minx - c) / a, (maxx - c) / a])
    rows = sorted([(maxy - f) / e, (miny - f) / e])
    col0 = math.floor(round(cols[0], 9)) - 1
    col1 = max(math.ceil(round(cols[1], 9)), col0 + 2) + 1
    row0 = math.floor(round(rows[0], 9)) - 1
    row1 = max(math.ceil(round(rows[1], 9)), row0 + 2) + 1
    t = (a, 0.0, c + col0 * a, 0.0, e, f + row0 * e)
    return Grid(crs, wkt, t, col1 - col0, row1 - row0)


def aoi_pixel_mask(grid: Grid, poly: Polygon) -> np.ndarray:
    """True for native pixels that overlap the AOI polygon (positive area)."""
    xs = grid.c + np.arange(grid.width + 1) * grid.a
    ys = grid.f + np.arange(grid.height + 1) * grid.e
    x0 = np.minimum(xs[:-1], xs[1:])[None, :]
    x1 = np.maximum(xs[:-1], xs[1:])[None, :]
    y0 = np.minimum(ys[:-1], ys[1:])[:, None]
    y1 = np.maximum(ys[:-1], ys[1:])[:, None]
    shp = grid.shape
    boxes = shapely.box(np.broadcast_to(x0, shp), np.broadcast_to(y0, shp),
                        np.broadcast_to(x1, shp), np.broadcast_to(y1, shp))
    shapely.prepare(poly)
    return shapely.intersects(poly, boxes) & ~shapely.touches(poly, boxes)


def target_grid(tg: dict, vertices) -> Grid:
    """`target_grid` snapped to its origin, AOI bbox expanded outward."""
    crs = tg["crs"]
    wkt = crs_obj(crs).to_wkt()
    r = float(tg["resolution"])
    ox, oy = float(tg["origin_x"]), float(tg["origin_y"])
    minx, miny, maxx, maxy = project_polygon(vertices, crs).bounds
    i0 = math.floor(round((minx - ox) / r, 9))
    i1 = math.ceil(round((maxx - ox) / r, 9))
    j0 = math.floor(round((oy - maxy) / r, 9))
    j1 = math.ceil(round((oy - miny) / r, 9))
    t = (r, 0.0, ox + i0 * r, 0.0, -r, oy - j0 * r)
    return Grid(crs, wkt, t, max(i1 - i0, 1), max(j1 - j0, 1))


def plan_tiles(grid: Grid, bytes_per_pixel: int, max_bytes: int):
    """Split into equal tiles of whole pixels that each fit max_bytes.
    Returns [(row, col, r0, r1, c0, c1)]."""
    total = grid.width * grid.height * bytes_per_pixel
    n = max(1, math.ceil(total / max_bytes))
    while True:
        cols = max(1, min(grid.width, round(math.sqrt(n * grid.width / grid.height))))
        rows = max(1, min(grid.height, math.ceil(n / cols)))
        tw = math.ceil(grid.width / cols)
        th = math.ceil(grid.height / rows)
        if tw * th * bytes_per_pixel <= max_bytes or (tw == 1 and th == 1):
            break
        n += 1
    redges = np.linspace(0, grid.height, rows + 1).round().astype(int)
    cedges = np.linspace(0, grid.width, cols + 1).round().astype(int)
    return [(i, j, int(redges[i]), int(redges[i + 1]),
             int(cedges[j]), int(cedges[j + 1]))
            for i in range(rows) for j in range(cols)]
