"""In-memory scene contents, written by scene.py."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .grid import Grid

# How each kind is stored: (numpy dtype or None for "keep", fill value)
STORAGE = {
    "continuous": ("float32", np.nan),
    "fraction": ("float32", np.nan),
    "coverage": ("float32", np.nan),
    "categorical": ("uint8", 255),
    "flag": ("uint8", 255),
    "bool": ("uint8", None),
    "year": ("int16", -1),
    "bitmask": (None, None),
}


@dataclass
class Var:
    name: str
    dims: tuple
    data: np.ndarray
    kind: str
    attrs: dict = field(default_factory=dict)

    @property
    def is_map(self) -> bool:
        return tuple(self.dims[-2:]) == ("y", "x")


@dataclass
class Group:
    path: str                     # e.g. "native/era5"
    grid: Grid | None
    coords: dict = field(default_factory=dict)   # dim -> (values, attrs)
    vars: list = field(default_factory=list)
    attrs: dict = field(default_factory=dict)

    def var(self, name: str) -> Var:
        for v in self.vars:
            if v.name == name:
                return v
        raise KeyError(name)


@dataclass
class Scene:
    attrs: dict
    vertices: list
    groups: list
