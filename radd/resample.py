"""Resampling native variables onto target_grid (spec: Processing rules).

Coarser output pixels are built from an n x n lattice of sample points per
output pixel, each taking the source pixel it falls in, so a source pixel's
weight is the share of the output pixel it covers (area-weighted). Finer
output pixels use the source pixel under their center (nearest) or bilinear.

Work is done in blocks of target rows, and in groups of maps within a block,
so no more than SAMPLE_BUDGET sample values are held at once (spec:
Processing rules, Memory). The result is the same as in one piece.
"""

from __future__ import annotations

import math

import numpy as np

from .grid import Grid, transformer
from .model import Var

NCLASS = 17   # IGBP classes 1..17
SAMPLE_BUDGET = 1 << 24   # sample values held at once (64 MB as float32)


class Sampler:
    def __init__(self, src: Grid, dst: Grid, n: int):
        self.src, self.dst, self.n = src, dst, n
        offs = (np.arange(n) + 0.5) / n
        xs = dst.c + (np.arange(dst.width)[:, None] + offs[None, :]) * dst.a   # (W, n)
        ys = dst.f + (np.arange(dst.height)[:, None] + offs[None, :]) * dst.e  # (H, n)
        X = np.broadcast_to(xs[None, :, None, :], (dst.height, dst.width, n, n))
        Y = np.broadcast_to(ys[:, None, :, None], (dst.height, dst.width, n, n))
        sx, sy = transformer(dst.wkt, src.wkt).transform(X.ravel(), Y.ravel())
        fc = (np.asarray(sx) - src.c) / src.a
        fr = (np.asarray(sy) - src.f) / src.e
        col, row = np.floor(fc), np.floor(fr)
        ok = (np.isfinite(col) & np.isfinite(row) & (col >= 0) & (row >= 0) &
              (col < src.width) & (row < src.height))
        idx = np.where(ok, row * src.width + col, -1).astype(np.int64)
        self.idx = idx.reshape(dst.height, dst.width, n * n)
        if n == 1:
            self.fc = fc.reshape(dst.height, dst.width) - 0.5
            self.fr = fr.reshape(dst.height, dst.width) - 0.5

    def gather(self, flat: np.ndarray, fill):
        """flat: (L, Hs*Ws) -> (L, Hd, Wd, n*n), `fill` outside the source."""
        out = flat[:, np.clip(self.idx, 0, None)]
        out[:, self.idx < 0] = fill
        return out


def choose_n(src: Grid, dst: Grid) -> int:
    # Both in metres, so a geographic (degree) target_grid is compared fairly.
    s = src.pixel_size_m()
    r = dst.pixel_size_m()
    if s >= r:
        return 1
    return int(min(max(math.ceil(2 * r / s), 2), 64))


def _flat(v: Var):
    lead = v.data.shape[:-2]
    return v.data.reshape((-1,) + (v.data.shape[-2] * v.data.shape[-1],)), lead


def row_blocks(dst: Grid, n: int, budget: int | None = None) -> list[tuple[int, int]]:
    """Target row ranges holding at most `budget` sample points each."""
    budget = SAMPLE_BUDGET if budget is None else budget
    rows = max(1, budget // max(1, dst.width * n * n))
    return [(r, min(r + rows, dst.height)) for r in range(0, dst.height, rows)]


def resample_maps(maps: list[Var], src: Grid, dst: Grid, settings, n: int | None = None,
                  with_fraction: str | None = None, budget: int | None = None) -> list[Var]:
    """Resample every map of one /native group onto `dst`, block by block.
    `with_fraction`: name of a categorical IGBP map that also gets lc_fraction."""
    n = choose_n(src, dst) if n is None else n
    budget = SAMPLE_BUDGET if budget is None else budget
    pieces: dict[str, list[Var]] = {}
    for r0, r1 in row_blocks(dst, n, budget):
        s = Sampler(src, dst.subgrid(r0, r1, 0, dst.width), n)
        for v in maps:
            pieces.setdefault(v.name, []).append(resample_var(v, s, settings, budget))
            if v.name == with_fraction:
                pieces.setdefault("lc_fraction", []).append(class_fraction(v, s, settings))
    out = []
    for parts in pieces.values():
        first = parts[0]
        data = parts[0].data if len(parts) == 1 else             np.concatenate([q.data for q in parts], axis=-2)
        out.append(Var(first.name, first.dims, data, first.kind, first.attrs))
    return out


def resample_var(v: Var, sampler: Sampler, settings, budget: int | None = None) -> Var:
    """Resample one map, in groups of its leading layers (dates, overpass
    hours, years) so at most `budget` sample values are held at once."""
    budget = SAMPLE_BUDGET if budget is None else budget
    flat, lead = _flat(v)
    per_layer = sampler.idx.size
    step = max(1, budget // max(1, per_layer))
    if flat.shape[0] <= step:
        return _resample_flat(v, flat, lead, sampler, settings)
    parts = [_resample_flat(v, flat[k:k + step], (min(step, flat.shape[0] - k),),
                            sampler, settings)
             for k in range(0, flat.shape[0], step)]
    first = parts[0]
    data = np.concatenate([q.data.reshape((-1,) + q.data.shape[-2:]) for q in parts])
    return Var(first.name, first.dims, data.reshape(lead + data.shape[-2:]),
               first.kind, first.attrs)


def _resample_flat(v: Var, flat: np.ndarray, lead: tuple, sampler: Sampler, settings) -> Var:
    dst = sampler.dst
    shape = lead + (dst.height, dst.width)
    coarser = sampler.n > 1
    min_frac = settings["min_valid_fraction"]
    if v.kind in ("continuous", "fraction"):
        if not coarser:
            if settings["upsample_method"] == "bilinear":
                data = _bilinear(flat.astype(np.float32), sampler)
                method = "bilinear (nearest where a neighbour is NaN)"
            else:
                data = sampler.gather(flat.astype(np.float32), np.nan)[..., 0]
                method = "nearest"
        else:
            g = sampler.gather(flat.astype(np.float32), np.nan)
            valid = ~np.isnan(g)
            cnt = valid.sum(-1)
            with np.errstate(invalid="ignore", divide="ignore"):
                # float64 sums, so the result does not depend on how the work
                # was split into blocks (spec: Processing rules, Memory)
                data = np.where(valid, g, 0).sum(-1, dtype=np.float64) / cnt
            data[cnt / g.shape[-1] < min_frac] = np.nan
            method = "area_weighted_mean"
        return Var(v.name, v.dims, data.reshape(shape).astype(np.float32),
                   "continuous" if v.kind == "continuous" else "fraction",
                   {**v.attrs, "resampling": method})
    if v.kind == "flag":
        g = sampler.gather(flat, 255)
        if not coarser:
            return Var(v.name, v.dims, g[..., 0].reshape(shape), "flag",
                       {**v.attrs, "resampling": "nearest"})
        valid = g != 255
        cnt = valid.sum(-1)
        with np.errstate(invalid="ignore", divide="ignore"):
            data = ((g == 1) & valid).sum(-1) / cnt
        data[cnt / g.shape[-1] < min_frac] = np.nan
        return Var(v.name, v.dims, data.reshape(shape).astype(np.float32), "fraction",
                   {**v.attrs, "resampling": "fraction flagged"})
    if v.kind == "categorical":
        g = sampler.gather(flat, 255)
        if not coarser:
            return Var(v.name, v.dims, g[..., 0].reshape(shape), "categorical",
                       {**v.attrs, "resampling": "nearest"})
        return Var(v.name, v.dims, _mode(g, min_frac).reshape(shape), "categorical",
                   {**v.attrs, "resampling": "mode"})
    # bitmask and anything else: nearest only
    g = sampler.gather(flat, 0)
    return Var(v.name, v.dims, g[..., 0 if not coarser else g.shape[-1] // 2].reshape(shape),
               v.kind, {**v.attrs, "resampling": "nearest"})


def _mode(g: np.ndarray, min_frac: float) -> np.ndarray:
    valid = g != 255
    classes = np.unique(g[valid])
    if classes.size == 0:
        return np.full(g.shape[:-1], 255, np.uint8)
    counts = np.stack([((g == c) & valid).sum(-1) for c in classes])
    out = classes[np.argmax(counts, axis=0)].astype(np.uint8)   # ties: lower class
    out[valid.sum(-1) / g.shape[-1] < min_frac] = 255
    return out


def class_fraction(v: Var, sampler: Sampler, settings) -> Var:
    """lc_fraction (lc_year, igbp_class, y, x) from LC_Type1."""
    flat, lead = _flat(v)
    g = sampler.gather(flat, 255)
    valid = (g != 255) & (g >= 1) & (g <= NCLASS)
    cnt = valid.sum(-1)
    fr = np.stack([((g == c) & valid).sum(-1) for c in range(1, NCLASS + 1)], axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        fr = fr / cnt[:, None]
    bad = cnt / g.shape[-1] < settings["min_valid_fraction"]
    fr = np.where(bad[:, None], np.nan, fr).astype(np.float32)
    dst = sampler.dst
    dims = (v.dims[0], "igbp_class", "y", "x")
    return Var("lc_fraction", dims, fr.reshape(lead + (NCLASS, dst.height, dst.width)),
               "fraction", {"long_name": "fraction of the pixel in each IGBP class", "units": "1",
                            "resampling": "class fraction"})


def _bilinear(flat: np.ndarray, s: Sampler) -> np.ndarray:
    src = s.src
    fc, fr = s.fc, s.fr
    c0, r0 = np.floor(fc).astype(int), np.floor(fr).astype(int)
    wc, wr = fc - c0, fr - r0
    near = s.gather(flat, np.nan)[..., 0]
    okall = np.ones(near.shape[1:], bool)
    acc = np.zeros_like(near)
    for dr, dc, w in ((0, 0, (1 - wr) * (1 - wc)), (0, 1, (1 - wr) * wc),
                      (1, 0, wr * (1 - wc)), (1, 1, wr * wc)):
        rr, cc = r0 + dr, c0 + dc
        inside = (rr >= 0) & (cc >= 0) & (rr < src.height) & (cc < src.width)
        okall &= inside
        idx = np.where(inside, rr * src.width + cc, 0)
        vals = flat[:, idx]
        acc += vals * w
    return np.where(okall[None] & ~np.isnan(acc), acc, near)


def sample_nearest(src: Grid, data: np.ndarray, dst: Grid, fill) -> np.ndarray:
    """Values of `data` (on src) at dst pixel centers."""
    if src.same_as(dst):
        return data
    s = Sampler(src, dst, 1)
    flat = data.reshape(-1, src.height * src.width)
    return s.gather(flat, fill)[..., 0].reshape(data.shape[:-2] + dst.shape)
