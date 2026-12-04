"""Command line (spec: User Inputs, Error Handling)."""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

from .aoi import define_instructions, normalize, parse_vertex, save_aoi
from .errors import InputError, RaddError

USAGE = ("usage: python RADD.py AOI YYYY-MM-DD YYYY-MM-DD [--optional]\n"
         "       python RADD.py --define-aoi NAME lat,lon lat,lon lat,lon [lat,lon ...]")


def parse_date(text: str) -> dt.date:
    for f in ("%Y-%m-%d", "%m/%d/%Y"):
        try:
            return dt.datetime.strptime(text, f).date()
        except ValueError:
            pass
    raise InputError(f"date '{text}' is not YYYY-MM-DD (or MM/DD/YYYY).")


def main(argv=None, root: Path | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    root = Path(root or Path(__file__).resolve().parents[1])
    try:
        if argv and argv[0] == "--define-aoi":
            if len(argv) < 2:
                raise InputError("--define-aoi needs a NAME and vertices.\n"
                                 + define_instructions())
            name, verts = argv[1], argv[2:]
            vertices = normalize([parse_vertex(v) for v in verts])
            save_aoi(root / "aois.json", name, vertices)
            print(f"AOI '{name}' saved to aois.json with {len(vertices)} vertices.")
            return 0
        if argv and argv[0] in ("-h", "--help"):
            print(USAGE)
            return 0
        optional = "--optional" in argv
        rest = [a for a in argv if a != "--optional"]
        unknown = [a for a in rest if a.startswith("--")]
        if unknown or len(rest) != 3:
            raise InputError(USAGE)
        aoi, start, end = rest[0], parse_date(rest[1]), parse_date(rest[2])
        from .pipeline import run   # imports Earth Engine only when needed
        return run(root, aoi, start, end, optional)
    except RaddError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return e.exit_code
    except KeyboardInterrupt:
        print("Interrupted. Files downloaded so far are kept.", file=sys.stderr)
        return 130
