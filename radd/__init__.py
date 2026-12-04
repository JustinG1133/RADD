"""RADD: Remote sensing Ancillary Data Downloader."""

__version__ = "0.2.0"

# Goes up by one whenever a code change would change any stored value for the
# same config (spec: Scene File, processing_version). Scenes from an older
# processing_version are never reused or copied from. Scenes written before
# the attribute existed count as 1.
#   2: NDVI_max / NDVI_min from the previous calendar year (was a 16-day
#      window); crop / grass rule; stem term clamped at 0; ERA5 snow depth and
#      era5_provisional; Copernicus GLO-30 fallback DEM.
#   3: NDVI extremes use GEE's exact percentiles (maxRaw 1000); version 2
#      used GEE's default, an approximate histogram (off by ~0.001).
PROCESSING_VERSION = 3
