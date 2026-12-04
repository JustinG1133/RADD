"""RADD: download NISAR ancillary data from Google Earth Engine.

    python RADD.py AOI YYYY-MM-DD YYYY-MM-DD [--optional]
    python RADD.py --define-aoi NAME lat,lon lat,lon lat,lon [lat,lon ...]
"""

import sys

from radd.cli import main

if __name__ == "__main__":
    sys.exit(main())
