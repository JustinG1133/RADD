Specifications for RADD
=======================

## Datasets

Every dataset is read from Google Earth Engine. Bands, pixel sizes and
dataset-specific notes are in [Data Details](data_info.md#data-details).

| Dataset | GEE collection | Kind | Scene group | Used for |
| ------- | -------------- | ---- | ----------- | -------- |
| [MODIS Aqua Surface Reflectance](data_info.md#modis-aqua-surface-reflectance) | `MODIS/061/MYD09GA` | Daily | `/native/myd09ga` | NDVI, VWC |
| [MODIS Land Cover Type](data_info.md#modis-land-cover-type) | `MODIS/061/MCD12Q1` | Annual | `/native/mcd12q1` | Land cover, stem factor |
| [ERA5 Hourly Climate Reanalysis](data_info.md#era5-hourly-climate-reanalysis) | `ECMWF/ERA5/HOURLY` | Hourly | `/native/era5` | Air / soil temperature, precipitation, coarse soil moisture |
| [SMAP Soil Moisture](data_info.md#smap-surface-and-root-zone-soil-moisture) | `NASA/SMAP/SPL4SMGP/008` | 3-hourly | `/native/smap_l4` | Modelled soil moisture |
| [SMAP Enhanced L3 Soil Moisture](data_info.md#smap-enhanced-l3-radiometer-soil-moisture) | `NASA/SMAP/SPL3SMP_E/006` | Daily | `/native/smap_vwc_am`, `/native/smap_vwc_pm` | SMAP VWC, a cross-check for RADD's VWC |
| [USGS 3DEP 10 m DEM](data_info.md#usgs-3dep-10-m-digital-elevation-model) | `USGS/3DEP/10m_collection` | Static | `/native/dem` | Elevation, slope, aspect |
| [SRTM DEM](data_info.md#srtm-digital-elevation-model) | `USGS/SRTMGL1_003` | Static | `/native/dem` | Fallback DEM |
| [OpenLandMap Clay Content](data_info.md#openlandmap-clay-content) | `OpenLandMap/SOL/SOL_CLAY-WFRACTION_USDA-3A1A1A_M/v02` | Static | `/native/soil` | Clay fraction (Mironov) |
| [ESA WorldCover](data_info.md#esa-worldcover) | `ESA/WorldCover/v200` | Static | `/native/worldcover` | 10 m land cover: urban, water, snow / ice, wetland masks |
| [MODIS Vegetation Continuous Fields](data_info.md#modis-terra-vegetation-continuous-fields) (optional) | `MODIS/061/MOD44B` | Annual | `/native/mod44b` | Tree / non-tree cover |

Optional datasets are downloaded only when `--optional` is given (see
[User Inputs](#user-inputs)).

**Why Aqua, not Terra:** RADD used Terra's `MODIS/061/MOD09GA` until NASA's
Terra satellite stopped collecting science data on 2026-12-01 (last image in
GEE: 2026-11-30). It now uses Aqua's `MODIS/061/MYD09GA`: the same product
from the MODIS on Aqua, with the same bands, QA bits and 500 m sinusoidal
grid, so only the collection changed.

* **Overpass time:** Aqua crosses the equator in the early afternoon (about
  1:30 PM local, ascending) instead of Terra's mid-morning (about 10:30 AM),
  and it has been drifting later since its last orbit-keeping maneuver in
  December 2021. Afternoon views have more convective cloud in summer, so
  more days may be masked and gap-filled.
* **Record:** Aqua's record starts on 2002-07-04, so `start_date` must be at
  least `ndvi_window_days` - 1 days later (2002-07-19 with the defaults).
* **Aqua is also ageing:** NASA's 2026 Senior Review recommended Aqua
  continue into FY27 (to September 2027), but it is far past its six-year
  design life and has no fuel for orbit maneuvers.
* **Next: VIIRS.** The long-term successor to MODIS surface reflectance is
  VIIRS (e.g., `NASA/VIIRS/002/VNP09GA` from Suomi NPP, with NOAA-20 and
  NOAA-21 after it). Switching to it means new band names and QA bits, so the
  NDVI masks in [NDVI and VWC](#ndvi-and-vwc) would be rewritten, not just the
  config. Plan for it when Aqua's end date is announced.
* MOD44B is made from Terra only (there is no Aqua version), so it gets no
  new years after 2026; the latest-year rule keeps it working. MCD12Q1
  combines Terra and Aqua.

Details and sources are in
[data\_info](data_info.md#modis-aqua-surface-reflectance).

### Retrieval Inputs

RADD is for any physics-based soil moisture retrieval, not only NISAR's, so
it supplies inputs these retrievals commonly need rather than copying one
mission's list. The table maps each input to its RADD variable. The last
column is what NISAR's retrieval uses ([NISAR ATBD](#nisar-atbd), section 6),
for reference only.

| Retrieval input | RADD variable | Units | RADD source | NISAR's source |
|---|---|---|---|---|
| Vegetation water content | `myd09ga/vwc` | kg m-2 | MODIS NDVI (Chan et al. 2013), that year | SMAP's MODIS NDVI-based VWC climatology, 1 km to 200 m |
| Land cover class | `mcd12q1/LC_Type1`; `worldcover/worldcover` | class | MCD12Q1 (IGBP); ESA WorldCover 2021 | ESA WorldCover 2020 |
| Stem factor (for VWC) | `mcd12q1/stem_factor` | kg m-2 | Chan et al. 2013 by IGBP class | (inside the VWC climatology) |
| Clay fraction (dielectric model) | `soil/clay` | % | OpenLandMap / SoilGrids250m, 0 cm | SoilGrids250m (depth not stated) |
| Soil temperature (frozen ground, < 0 °C) | `era5/soil_temperature_level_1_*` | K | ERA5, 0-7 cm | ECMWF `STL1`, 0-7 cm |
| Air temperature | `era5/temperature_2m_*` | K | ERA5 | n/a |
| Rain at the overpass | `era5/precip_lookback`, `era5/precip_flag` | m; class | ERA5, thresholds 1 / 25.4 mm/h | ECMWF rate, 1 / 25.4 mm/h |
| Coarse soil moisture | `era5/soil_moisture_l1_*`; `smap_l4/sm_*` | m3 m-3 | ERA5 0-7 cm; SMAP L4 | ECMWF ~10 km analysis (multiscale fusion) |
| Urban, water, snow / ice masks | `worldcover/worldcover` (classes 50, 80, 70) | class | ESA WorldCover 2021 | WorldCover classes; JRC water occurrence |
| Elevation, slope, aspect | `dem/*` | m; degree; 1 | 3DEP 10 m / SRTM | Copernicus 30 m (for local incidence angle) |
| VWC cross-check | `smap_vwc_am/vwc`, `smap_vwc_pm/vwc` | kg m-2 | SMAP enhanced L3 | n/a |
| Surface roughness | none (see [Surface Roughness](#surface-roughness)) | | | Retrieved, not an input |

**Not supplied:** inputs only one mission's algorithm uses are left out
unless they are cheap and broadly useful. Not included: NISAR's crop map
(USDA CDL, US only, picks the PMI crop model), ECMWF snow fraction (in
ERA5-Land, not ERA5), JRC water occurrence (WorldCover class 80 covers
permanent water), soil bulk density and the multi-year SMAP soil moisture
bounds used by NISAR's time-series algorithm. Each can be added as a
dataset in `config.toml` (see [Customization](#customization)); bulk density
and sand are the same OpenLandMap product family as clay.

<a id="nisar-atbd"></a>**Source:** NISAR L3 Soil Moisture ATBD (JPL D-107679, Release 3.3, April 2023),
<https://nisar.asf.earthdatacloud.nasa.gov/NISAR-SAMPLE-DATA/DOCS/NISAR_D-107679_L3SM_ATBD_R3.3_20230428_w-sigs.pdf>.

## User Inputs

CLI call:

`python RADD.py AOI YYYY-MM-DD YYYY-MM-DD [--optional]`

A specific example would be:

`python RADD.py Starkville 2023-07-01 2023-07-06 --optional`

* `AOI` is the name of an area of interest saved in `aois.json` (format in
  [AOI File](#aoi-file)). If the AOI is not recognized, RADD prints the known
  AOIs and how to define one, then exits.
* Define an AOI with
  `python RADD.py --define-aoi NAME lat,lon lat,lon lat,lon [lat,lon ...]`.
  * At least 3 vertices; lat/lon accept up to 6 decimal places. An error
    message is shown if a vertex has too many decimals or is out of range.
  * A last vertex that repeats the first is dropped.
  * Self-intersecting polygons are rejected with an error.
  * Vertices are stored counter-clockwise, whatever order they were given in.
  * `NAME` may use letters, digits, `_` and `-`.
  * The AOI is saved to `aois.json`. Redefining a name replaces it.
  * `aois.json` ships with `Starkville`, a 2 km x 2 km test AOI centered on
    Starkville, MS (33.4504, -88.8184).
* `start_date` / `end_date` are YYYY-MM-DD (MM/DD/YYYY is also accepted).
  * Both are **UTC** calendar days, whatever the AOI's local time zone. A day
    runs from 00:00 UTC to 24:00 UTC (00:00 of the next day). For Starkville
    (US Central time) a UTC day starts at 18:00 CST / 19:00 CDT the evening
    before.
  * Both dates are included: the scene has one value per day from
    `start_date` through `end_date`.
  * Some datasets also download a little outside these days (the NDVI window,
    ERA5's 00:00 image of the next day, SMAP's day before). These are listed in
    [Availability Check](#availability-check).
* `--optional` also downloads the optional datasets.

### AOI File

`aois.json`, next to `RADD.py`, is a JSON object keyed by AOI name. Each value
is an object with one key, `vertices`: the polygon's corners as `[lat, lon]`
pairs in decimal degrees (WGS 84, EPSG:4326). The shipped file is:

```json
{
  "Starkville": {
    "vertices": [
      [33.441356, -88.829166],
      [33.441356, -88.807634],
      [33.459444, -88.807634],
      [33.459444, -88.829166]
    ]
  }
}
```

* Pairs are `[lat, lon]`, the same order as on the command line. This is the
  reverse of GeoJSON's `[lon, lat]`.
* Vertices are stored as `--define-aoi` leaves them: counter-clockwise, at most
  6 decimal places, and the ring is not closed (the first vertex is not
  repeated at the end).
* Edges are straight lines in lat/lon (`geodesic=False` in GEE), not great
  circles.
* `--define-aoi` writes the whole file to `aois.json.part` and renames it, so a
  crash never leaves a half-written file. Other AOIs in the file are kept.
* The file may be edited by hand, but hand edits are not re-checked, so they
  must follow the rules above.
* Nothing else is stored. `{geom_hash}` is computed from `vertices` on every
  run (see [File Names](#file-names)).

## File Specifications

Keep all data until the scene file (NetCDF4, see [Scene File](#scene-file)) is
generated, then delete raw files for daily and hourly datasets. Keep data from
static / annual datasets like MODIS' MCD12Q1, which is a yearly Land Cover
classification. The kept datasets are stored in the
[Raw File Cache](#raw-file-cache) under the AOI so they can be easily
referenced.

Every file RADD writes, and its name, is listed in [File Names](#file-names).

When running the script:

1. Check the request before anything is downloaded, in the order given in
   [Availability Check](#availability-check): the dates themselves, then the
   end date against today's UTC date, then each dataset's first and last image
   in GEE.
2. Check whether a matching scene already exists. Look at every scene in
    `ancillary/scene/{AOI}/` with the same start and end dates. A scene matches
    if its `config` attribute and `/aoi` vertices are identical to the current
    ones (see [Scene File](#scene-file)). `config` is compared as parsed JSON,
    not as text. If one matches, do not download anything. Tell the user the
    scene already exists, print its path, and exit. If the scene has
    provisional days (see [Land Cover Year](#land-cover-year)), also print:
    "{N} days use provisional land cover; delete the scene and re-run to
    update." If none match, continue and build a new scene.
3. If other scenes for the same AOI overlap the requested dates and have an
    identical `config` attribute and `/aoi` vertices, copy those days from their
    `/native` group instead of re-downloading. Only copy days whose
    `landcover_year` (and `vcf_year`) match what this run would use. Only the
    remaining days (plus the NDVI window) are downloaded. `/resampled` is always
    rebuilt from the new scene's own `/native`.
4. Before downloading each dataset, check if that specific file exists. This is
    important in the event of an error and it stops mid run, that way it won't
    have to re-download something.
    * Daily and hourly raw files are stored one file per dataset per UTC day
      (path in [File Names](#file-names)).
    * Each file records its band list and native grid. It is reused only if
      both match the current request; otherwise it is downloaded again.
    * Files are downloaded to a temporary name (`.part`) and renamed when the
      download finishes, so a crash never leaves a partial file that looks
      complete.
    * Tiles (see [Tiling](#tiling)) are saved as their own files next to the
      raw file and reused on a re-run, so a failure on one tile of a large DEM
      does not re-download the others. They are deleted once the stitched file
      is written.
    * Static and annual datasets are checked in the
      [Raw File Cache](#raw-file-cache) first.

5. It should not generate the final scene file unless all datasets that were
   requested were downloaded successfully. The scene is also written to a
   temporary name and renamed when complete.

### Availability Check

Run order step 1 makes three checks, in this order. None of them downloads
data.

1. **Dates:** both dates parse, and `start_date` is not after `end_date`.
   Otherwise exit with an input error (exit code 2).
2. **End date against today:** `end_date` must be at least
   `availability_lag_days` (default 8) days before today, where today is the
   current UTC date:
   `end_date <= today_utc - availability_lag_days`. This is plain date
   arithmetic with no GEE call, so a request that is obviously too recent
   fails at once. Otherwise exit with "data not yet available" (exit code 3,
   see [Error Handling](#error-handling)).

   **Why 8 days:** ERA5 is the slowest dataset to reach GEE. Copernicus
   publishes ERA5 (as the preliminary ERA5T release) about 5 days behind real
   time, and GEE adds about a day. RADD also needs ERA5's 00:00 image of the
   day after `end_date` (see the table below), so `end_date` must be about 7
   days old. 8 days adds one day of margin. The other datasets arrive sooner.
   Measured in GEE on 2026-12-03, the newest images were:

   | Dataset | Newest image | Behind real time |
   | ------- | ------------ | ---------------- |
   | ERA5 hourly | 2026-11-27 20:00 UTC | 6.0 days |
   | MYD09GA | 2026-11-30 | 3.9 days |
   | SMAP L4 | 2026-11-30 22:30 UTC | 2.9 days |
   | SMAP enhanced L3 (VWC) | 2026-11-30 (daily) | about 3 days |

   These delays vary from day to day, and a dataset can fall weeks behind
   during an outage. The lag is only meant to catch most too-recent requests
   without a GEE call; check 3 is what guarantees the data exists. Sources:
   [Copernicus ERA5 single levels](https://cds.climate.copernicus.eu/datasets/reanalysis-era5-single-levels)
   ("updated daily with a latency of about 5 days"),
   [ECMWF ERA5T](https://www.ecmwf.int/en/forecasts/dataset/era5t-era5-initial-release-data).
3. **Each dataset's record in GEE:** check 2 is only a quick guess. For each
   daily, hourly and 3-hourly dataset, RADD asks GEE for the time stamp of its
   newest and oldest image over the AOI:

   ```python
   col = ee.ImageCollection(collection_id).filterBounds(aoi)
   newest = col.limit(1, "system:time_start", False).aggregate_array("system:time_start")
   oldest = col.limit(1, "system:time_start", True).aggregate_array("system:time_start")
   ```

   It then works out the first and last image the request needs (table
   below). If the newest image is older than the last one needed, exit with
   "{dataset} is only available through {date}, try again after {date}". If
   the oldest image is newer than the first one needed, exit with "{dataset}
   starts on {date}; this request needs data from {date}". Both use exit
   code 3.

| Dataset | First image needed                                                         | Last image needed                       | Why                                                                                                 |
| ------- | -------------------------------------------------------------------------- | --------------------------------------- | --------------------------------------------------------------------------------------------------- |
| MYD09GA | `start_date` minus max(`ndvi_window_days` - 1, `max_gap_fill_days`) days (15 by default) | `end_date`                              | NDVI window and gap fill (see [NDVI and VWC](#ndvi-and-vwc))                                        |
| ERA5    | 22:00 UTC the day before `start_date`                                      | 00:00 UTC on `end_date` + 1 day         | Hourly accumulations are stamped at the end of their hour, and the 3-hour rain window before the 0 UTC overpass reaches back to 21:00 (see [ERA5 variables](#era5-variables)) |
| SMAP L4 | the step centered at 22:30 UTC the day before `start_date`                | the last step of `end_date`             | The step nearest 0 UTC can be the previous day's (see [SMAP variables](#smap-variables))           |
| SMAP VWC (AM and PM) | `start_date`                                                  | `end_date`                              | One image per UTC day (see [SMAP VWC](#smap-vwc))                                                    |
| Annual and static | not checked here                                                 |                                         | Handled by [Land Cover Year](#land-cover-year) and [Terrain](#terrain)                              |

The table shows the defaults. RADD computes the range from each band's
`aggregation` and `time_stamp` (see [Band Tables](#band-tables)), so a
dataset added in the config is checked the same way.

A day that is in GEE but below `min_aoi_coverage` passes this check. It is a
missing day, not an unavailable one (see
[Image Selection and Coverage](#image-selection-and-coverage)).

### File Names

Every path is relative to the folder holding `RADD.py`. Every file is first
written to its name plus `.part` and renamed when complete, so a file with its
final name is always whole.

| File | Path | Format | Kept |
| ---- | ---- | ------ | ---- |
| AOI list | `aois.json` | JSON (see [AOI File](#aoi-file)) | Always |
| Configuration | `config.toml` | TOML (see [Configuration Keys](#configuration-keys)) | Always |
| Scene | `ancillary/scene/{AOI}/{AOI}_{start}_{end}.nc`, then `_2`, `_3`, ... | NetCDF4 (see [Scene File](#scene-file)) | Always |
| Daily / hourly raw file | `ancillary/raw/{AOI}_{geom_hash}/{dataset}/{day}.npz` | `.npz` (below) | Until the scene is written |
| Tile | the raw, cache or gap mask file's path plus `.tile_{row}_{col}.part`, e.g. `.../era5/20230701.npz.tile_0_1.part` | `.npz` (see [Tiling](#tiling)) | Until that file is written |
| Annual cache file | `ancillary/cache/{dataset}/{AOI}/{version}_{year}_{geom_hash}.npz` | `.npz` (below) | Always (see [Raw File Cache](#raw-file-cache)) |
| Static cache file | `ancillary/cache/{dataset}/{AOI}/{version}_{geom_hash}.npz` | `.npz` (below) | Always |
| Gap mask | `ancillary/cache/{dataset}/{AOI}/{version}_gapmask_{coverage_reference_year}_{geom_hash}.npz` | `.npz` (below) | Always |

Tokens:

* `{AOI}`: the AOI name from `aois.json`.
* `{start}`, `{end}`, `{day}`: dates as `YYYYMMDD` (UTC days).
* `{dataset}`: the dataset's key in `config.toml` (`myd09ga`, `era5`,
  `smap_l4`, `smap_vwc_am`, `smap_vwc_pm`, `mcd12q1`, `mod44b`, `soil`). DEM
  files use the collection instead, lower-cased with `/` replaced by `_` and
  `dem_` in front
  (`dem_usgs_3dep_10m_collection`, `dem_usgs_srtmgl1_003`), so changing the
  DEM source never reuses the old file.
* `{version}`: the pinned collection version from the collection ID (`061`,
  `008`, `006`, `v02`, `003`), or `na` for collections without one (ERA5,
  3DEP).
* `{geom_hash}`: the first 12 hex digits of the SHA-256 of the AOI's
  vertices, written as JSON text exactly as `json.dumps` writes a list of
  `[lat, lon]` pairs rounded to 6 decimals, in stored (counter-clockwise)
  order. For `Starkville`: `json.dumps([[33.441356, -88.829166], ...])`.
  Redefining an AOI changes the hash, so old raw and cache files are never
  reused for the new shape.
* `{row}`, `{col}`: the tile's position, counted from 0 at the top left. A
  tile that is split again after a GEE error adds one `_{r}{c}` (each 0 or 1)
  per split, e.g. `20230701.npz.tile_0_1_10.part` (see [Tiling](#tiling)).
* A day's images are requested from GEE at most 100 bands at a time (each
  image's bands plus its validity mask). When a day needs more than one
  request (ERA5's 25 images, for example), the tiles of the request that
  starts at image `k` are named after `{day}_{k}.npz` instead, e.g.
  `20230701_20.npz.tile_0_0.part`. The raw file itself is always `{day}.npz`.

**Why the AOI name is in both the folder and the file name:** the folder
groups an AOI's scenes so run order steps 2 and 3 only open that AOI's files.
The file name repeats it so a scene copied or e-mailed out of its folder still
says which AOI it is. The AOI name is also stored inside the scene
(`aoi_name` and `/aoi`), but the name is what people see first.

**Raw, cache and gap mask files** are NumPy `.npz` archives (compressed
`np.savez_compressed`). Each holds one array per band, named after the band,
in the band's request data type, plus a `__meta__` entry: a JSON string with
the collection ID, the band list, each band's data type and the native grid
(CRS, WKT, affine transform, width, height). A file is reused only if its band
list, data types and grid match the current request.

* **Daily / hourly raw files** hold every image the request needs from that
  UTC day. Each band is a 3-D array (image, y, x), and `valid` (uint8) marks
  where the source image has data. `__meta__` also lists the image time stamps
  (`stamps`, minutes since 1970-01-01 UTC) in the order of the first axis.
* **Annual and static cache files** hold one 2-D array (y, x) per band, plus
  `valid`. Annual files also record `year`.
* **Gap masks** hold one uint8 array, `has_data`, plus `year`.

## Raw File Cache

Raw files for static and annual datasets are small (MCD12Q1 is under 1 KB per
year for a 10 x 10 km AOI), do not change once published, and are reused by
every scene for the same AOI and year. They are kept instead of deleted.

| Kind           | Datasets                           | Raw files                                                       |
| -------------- | ---------------------------------- | --------------------------------------------------------------- |
| Static         | SRTM, 3DEP, OpenLandMap clay       | Kept in the cache (3DEP: see [Terrain](#terrain))               |
| Annual         | MCD12Q1, MOD44B                    | Kept in the cache                                               |
| Daily / hourly | MYD09GA, ERA5 hourly, SMAP L4, SMAP VWC | Deleted after the scene is written; reused via run order step 3 |
| Gap mask       | Every daily, hourly and annual dataset | Kept in the cache (see [Image Selection and Coverage](#image-selection-and-coverage)) |

Paths and file contents are in [File Names](#file-names).

* Never overwrite a cached year. A newly published year is a new file.
* Scene files still store their variables in `/native`, so each scene is
  self-contained. The cache is only where the data comes from.
* The cache can be deleted at any time. Files are re-downloaded when needed.

## Scene File

The scene file is NetCDF4 (HDF5 underneath) following CF conventions. It opens
in xarray (`xr.open_dataset(file, group="native/myd09ga")`), h5py, MATLAB
(`ncread` / `h5read`), GDAL and QGIS. GDAL and QGIS list each variable as a
subdataset, e.g. `NETCDF:"file.nc":/native/myd09ga/vwc`.

**Path:** see [File Names](#file-names). If the name is already used by a
scene with a different config, a number is added to the end
(`{AOI}_{start}_{end}_2.nc`, `_3`, ...). Existing scenes are never
overwritten. Scenes are matched by their `config` attribute, not by file name.

The file stores derived variables only, at both native and resampled resolution.
Raw downloads are deleted once the scene file is written.

### Layout

```
/                     root attributes (see below)
/aoi                  lat, lon (vertex); attributes bbox, crs
/native               one subgroup per config dataset key, each on its own
                      source grid
    /myd09ga          ndvi, ndvi_max, ndvi_min, vwc            (date, y, x)
                      gapfill_flag, fallback_flag              (date, y, x)
                      aoi_coverage                             (date)
    /mcd12q1          LC_Type1, stem_factor                    (lc_year, y, x)
                      aoi_coverage                             (lc_year)
                      landcover_year, landcover_provisional    (date)
    /dem              elevation, slope, aspect_sin, aspect_cos (y, x)
    /soil             clay                                     (y, x)
    /worldcover       worldcover                               (y, x)
    /era5             see ERA5 variables below
    /smap_l4          see SMAP variables below
    /smap_vwc_am      vwc                                      (date, y, x)
                      aoi_coverage                             (date)
    /smap_vwc_pm      the same, for the evening pass; see SMAP VWC below
    /mod44b           optional, only if requested; same year rule as
                      mcd12q1 (vcf_year; vcf_year_used, vcf_provisional (date))
/resampled            one subgroup per /native subgroup (e.g. /resampled/era5),
                      every map variable on `target_grid`
    /mcd12q1          plus lc_fraction                (lc_year, igbp_class, y, x)
```

The per-day year and provisional variables are named by the dataset's
`year_var` and `provisional_var` keys (see [Band Tables](#band-tables)).

Each `/native` subgroup is self-contained, so it opens on its own:

* its own `date`, `y` and `x` dimensions and coordinate variables (`x` / `y`
  are pixel centers in the dataset's CRS; `date` is days since 1970-01-01),
  plus `lc_year`, `vcf_year` or `overpass` where used
* a `spatial_ref` grid-mapping variable with `crs_wkt`, `spatial_ref` (WKT) and
  a GDAL `GeoTransform`. Every map variable has `grid_mapping = "spatial_ref"`.
  The `GeoTransform` lets GIS tools place grids too small to have coordinate
  spacing (e.g., a single ERA5 pixel).
* group attributes `collection`, `crs`, `transform`, `resolution`
* every variable lists its non-x/y coordinates in a CF `coordinates`
  attribute (e.g., `"date overpass"`)
* 1-D variables such as `aoi_coverage` (date) are listed as auxiliary
  coordinates of the maps that share their dimension (e.g.,
  `"date aoi_coverage"`). Where no map uses the dimension (`landcover_year`
  and `landcover_provisional` (date) in `/native/mcd12q1`), the 1-D variables
  list each other.

There is no separate `/time` group: each `/native` group carries its own
`date` coordinate. GDAL/OGR reads any group whose only extra variable is an
unreferenced 1-D list (such as a bare `date` list, or `aoi_coverage`) as a
vector table, and QGIS opens vector layers for editing. That locks the whole
file and makes every raster layer "unavailable". The `coordinates` attributes
and the missing `/time` group keep the scene raster-only for GDAL/QGIS
(checked with GDAL: 0 vector layers).

**Root attributes:** `radd_version`, `created_utc`, `aoi_name`, `start_date`,
`end_date`, `day_basis = "UTC"`, `config`, `dem_source` (the DEM collection
ID used, or `"none"` when no DEM is requested). The land cover year is
stored per day in `/native/mcd12q1` (see [Land Cover Year](#land-cover-year)).

`config` is a JSON string (sorted keys) recording the configuration the scene
was built with:

* every key in [Configuration Keys](#configuration-keys) except
  `availability_lag_days`, `gee_project`, `max_request_mb` and
  `max_tile_splits`, which do not affect the output
* the requested dataset list (including optional datasets, if requested)
* each dataset's table and band tables (see [Customization](#customization))

It is the record of how the scene was made, and run order step 2 compares it to
find existing scenes. `radd_version` is stored but is not compared. To view it,
use `ncdump -h {file}` or `xr.open_dataset(file).attrs["config"]`.

`/resampled` also stores the `target_grid` definition (crs, resolution, origin)
and the resampling method used for each variable as attributes.

### Variable Encoding

The root attribute `Conventions = "CF-1.8"` declares the CF version. Every
variable is stored as follows.

**Data type and fill value**, set by the variable's kind:

| Kind | Variables | Stored as | `_FillValue` (missing data) |
| ---- | --------- | --------- | --------------------------- |
| continuous | values such as `ndvi`, `vwc`, temperatures, soil moisture, `elevation`, `clay` | float32 | NaN |
| fraction | `lc_fraction`; flags after coarsening (fraction of the pixel flagged) | float32 | NaN |
| coverage | `aoi_coverage` | float32 | NaN |
| categorical | `LC_Type1`, `precip_flag` | uint8 | 255 |
| flag | `gapfill_flag`, `fallback_flag` (0 / 1) | uint8 | 255 |
| bool | `landcover_provisional`, `vcf_provisional` (0 / 1) | uint8 | none (never missing) |
| year | `landcover_year`, `vcf_year_used` | int16 | -1 |
| bitmask | none stored today (`state_1km` and `QC_500m` are inputs only) | the band's own GEE integer type | none |

NaN is the fill value for floats, so a reader that ignores `_FillValue` still
sees missing pixels as NaN.

**Compression and chunking:**

* Every data variable is compressed with zlib (deflate) level 4 and the HDF5
  shuffle filter. Coordinate variables (`x`, `y`, `date`, `overpass`,
  `lc_year`, `vcf_year`) are small and stored uncompressed.
* Map variables are chunked one map at a time: 1 along every dimension except
  `y` and `x` (one date, one overpass hour, one year), and up to 512 x 512
  pixels along `y` and `x`. Reading one day of one variable therefore reads
  only that day's chunks, however long the scene is.
* 1-D variables (`aoi_coverage`, `landcover_year`, ...) are one chunk.

**Coordinates:**

| Variable | Type | Attributes |
| -------- | ---- | ---------- |
| `x`, `y` | float64, pixel centers | `standard_name` `projection_x_coordinate` / `projection_y_coordinate` and `units = "m"` on projected grids; `longitude` / `latitude` and `degrees_east` / `degrees_north` on geographic grids |
| `date` | int32 | `standard_name = "time"`, `units = "days since 1970-01-01"`, `calendar = "standard"`; each value is one UTC day |
| `overpass` | int16 | `units = "hour (UTC)"` |
| `lc_year`, `vcf_year` | int16 | `long_name = "year"` |
| `spatial_ref` | int32 scalar | `crs_wkt`, `spatial_ref` (WKT) and `GeoTransform` (see [Layout](#layout)) |

**Variable attributes:**

* `units` (UDUNITS strings), `long_name` and, where CF defines one,
  `standard_name`. For variables taken from a GEE band these come from the
  band table's `units`, `long_name` and `standard_name` keys (see
  [Band Tables](#band-tables)); derived variables get them from RADD.
* `source_band`: the GEE band a variable came from.
* `cell_methods` for daily statistics (e.g., `"date: mean"`,
  `"date: point (nearest slot)"` for `_overpass` values).
* `grid_mapping = "spatial_ref"` and `coordinates` on every map (see
  [Layout](#layout)).
* `flag_values` / `flag_meanings` on `precip_flag`.
* In `/resampled`, `resampling`: the method used (`area_weighted_mean`,
  `nearest`, `bilinear`, `mode`, `fraction flagged`, `class fraction`).

**Units of each variable:**

| Group | Variable | Units |
| ----- | -------- | ----- |
| `myd09ga` | `ndvi`, `ndvi_max`, `ndvi_min` | 1 |
| | `vwc` | kg m-2 |
| | `gapfill_flag`, `fallback_flag` | flag (0 / 1) |
| `mcd12q1` | `LC_Type1` | IGBP class (1-17) |
| | `stem_factor` | kg m-2 |
| | `lc_fraction` (`/resampled` only) | 1 |
| `era5` | `temperature_2m_*`, `soil_temperature_level_1_*` | K |
| | `precip_sum`, `precip_lookback` | m (water equivalent) |
| | `precip_flag` | class (0, 1, 2; see [ERA5 variables](#era5-variables)) |
| | `soil_moisture_l1_*` | m3 m-3 |
| `smap_l4` | `sm_surface_*`, `sm_rootzone_*`, `sm_profile_*` | m3 m-3 |
| `smap_vwc_am`, `smap_vwc_pm` | `vwc` | kg m-2 |
| `dem` | `elevation` | m |
| | `slope` | degree |
| | `aspect_sin`, `aspect_cos` | 1 |
| `soil` | `clay` | % |
| `worldcover` | `worldcover` | ESA WorldCover class (10-100) |
| `mod44b` | `Percent_Tree_Cover`, `Percent_NonTree_Vegetation`, `Percent_NonVegetated` | % |
| every time-series and annual group | `aoi_coverage` | 1 |

## Processing

How each dataset's variables are derived. The general rules come first, then
one section per dataset.

### Processing rules

* Days are UTC calendar days.
* All derived variables are computed at native resolution, then resampled.
* **Native grids:** every download passes the dataset's own CRS and affine
  transform (`crsTransform`) to GEE (`ee.data.computePixels`), so GEE never
  reprojects the data. Bands of one dataset at a coarser resolution (e.g.,
  MYD09GA `state_1km`) are read onto the dataset's main grid with nearest
  neighbour.
* **MODIS sinusoidal:** GEE describes the MODIS grid (`SR-ORG:6974`, used
  by MYD09GA, MCD12Q1 and MOD44B) with a WGS 84 datum plus
  `PARAMETER["semi_major", 6371007.181]` and `semi_minor`: a sphere. pyproj
  ignores those two parameters and projects on the WGS 84 ellipsoid, which
  puts the AOI about 17 km south-west of where GEE puts it (at Starkville:
  17.6 km in x, 16.8 km in y). RADD rebuilds such a WKT on the stated sphere
  before using it, and writes the rebuilt WKT to `spatial_ref`, so other
  tools place the data correctly too. The other datasets' WKT (EPSG:4326,
  EPSG:4269) match GEE to within 1e-9 m and are used as GEE gives them.
* **Extent:** the native window is the smallest block of whole native pixels
  covering the AOI bounding box and the `target_grid` footprint, plus one
  native pixel on every side, so resampling at the edges has source pixels
  under every output pixel. (`target_grid` snaps outward to its grid lines, so
  for fine grids such as 3DEP the AOI box alone leaves the outer output pixels
  without data.) Pixels outside the AOI polygon are kept (not masked).
* **Tiling:** a download too large for one GEE request is split into tiles
  of whole native pixels and stitched back together (see [Tiling](#tiling)).
  There is no limit on AOI size or date range; large requests just use more
  tiles.
* Resampling to a coarser grid:
  * continuous variables: area-weighted mean
  * aspect: mean of `aspect_sin` and `aspect_cos`
  * categorical (`LC_Type1`): mode, plus `lc_fraction` for land
    cover
  * flags: fraction of the pixel flagged (0 to 1)
  * **NaN:** NaN source pixels are left out of every rule above. If less than
    `min_valid_fraction` (0.5) of the output pixel's area is valid, the output
    pixel is NaN.
* Resampling to a finer grid: `upsample_method` (`nearest` or `bilinear`) for
  continuous variables, nearest for everything else. If any of the four
  neighbours used by `bilinear` is NaN, that output pixel uses `nearest`.
* `target_grid` is snapped to its global origin. The AOI bounding box is
  expanded outward to the nearest grid lines.

### Tiling

GEE's `computePixels` refuses requests over about 48 MB, so RADD keeps each
request under `max_request_mb` (32 MB by default). Tiling changes only how
the native window is downloaded. A file built from tiles is identical to one
downloaded in a single request.

**1. Estimate the size.** Before each request:

`size = width x height x (sum of bytes per value of every band in the request)`

on the dataset's native window. Each band counts in the data type its `kind`
sets (see [Band Tables](#band-tables)), and each image's `valid` mask counts
as one uint8 band. If `size <= max_request_mb`, the window is downloaded in
one request and nothing below applies.

**2. Plan the tiles.** Otherwise the window is split into a grid of `rows` x
`cols` tiles:

* Start with `n = ceil(size / max_request_mb)` tiles.
* `cols = round(sqrt(n x width / height))` and `rows = ceil(n / cols)`, each
  at least 1 and at most the window's width / height in pixels. This keeps
  tiles close to square.
* Tile edges are whole pixels:
  `row_edges = round(linspace(0, height, rows + 1))`, and the same for
  columns. When the window does not divide evenly, tiles differ in size by at
  most one pixel. Every pixel is in exactly one tile; tiles do not overlap.
* If the largest tile is still over `max_request_mb`, add one to `n` and plan
  again.
* Tile `(row, col)` covers window rows `row_edges[row]` to
  `row_edges[row + 1]` and columns `col_edges[col]` to `col_edges[col + 1]`,
  counted from 0 at the top left.

**3. Download each tile.** A tile is requested on the native grid moved by a
whole number of pixels. With the window's affine transform
`(a, b, c, d, e, f)` (pixel width, row rotation, x of the top-left corner,
column rotation, pixel height (negative), y of the top-left corner), the tile
starting at window row `r0` and column `c0` uses:

`(a, b, c + c0 x a, d, e, f + r0 x e)`

and its own width and height. Its pixels are therefore exactly the window's
pixels: nothing is reprojected or resampled, and neighbouring tiles share
edges without gaps or overlap.

**4. Save each tile.** Each tile is written as soon as it arrives, so a
failure part way through does not re-download the tiles already fetched.

* Name: the target file's name plus `.tile_{row}_{col}.part` (see
  [File Names](#file-names)).
* Format: an uncompressed NumPy `.npz`, one 2-D array per requested band
  (named as in the request), in the band's request data type. Tiles carry no
  grid metadata; their place in the window comes from the name and the plan.
* Written to `{name}.tmp` first and renamed, so a tile file is always whole.
* On a re-run, a tile file that exists is read instead of downloaded.

**5. Split again on a GEE error.** If GEE still refuses a tile ("User memory
limit exceeded" or payload too large, see [Error Handling](#error-handling)),
that tile alone is cut into 2 x 2 at its middle row and column
(`floor(height / 2)`, `floor(width / 2)`), and each quarter is downloaded as
in steps 3 and 4. Quarters are named by adding `_{r}{c}` (each 0 or 1) to
the tile's name, e.g. `.tile_0_1_10.part` is the bottom-left quarter of tile
`(0, 1)`. A quarter can be split again, up to `max_tile_splits` (3) times;
after that RADD fails with an error. A tile that is one pixel wide and high
is not split. If the refused request was the whole window (step 1 found it
small enough for one request), it is split the same way, but its quarters
are kept in memory only, not saved as tile files.

**6. Stitch.** For each band, RADD makes an empty array the size of the
window, in the band's data type, and copies each tile's array into it at the
tile's rows and columns:

`window[r0:r1, c0:c1] = tile`

Split quarters are first stitched into their tile the same way. The finished
arrays are saved as the raw, cache or gap mask file, and then every tile file
for it is deleted.

### Image Selection and Coverage

GEE's `filterBounds` keeps every image that touches the AOI, even by one pixel.
Taking the newest match (`sort(...).first()`) can therefore return an image
that covers only a sliver of the AOI. RADD never picks an image that way.

* **Slots:** each dataset is read one time slot at a time: a UTC day
  (MYD09GA, SMAP VWC), an hour (ERA5), a 3-hourly step (SMAP L4), a year
  (MCD12Q1, MOD44B),
  or the whole record (static datasets).
* **Mosaic every image in the slot:** all images in the slot that intersect the
  AOI are sorted by `system:time_start` and mosaicked newest on top
  (`ImageCollection.mosaic()`), then downloaded on the native grid. Each pixel
  comes from the newest image that has data there, so an image that covers
  part of the AOI only fills the part it covers. Most current datasets have one
  image per slot. This matters for tiled or scene-based collections (3DEP, or
  datasets added later).
* **AOI coverage:** `aoi_coverage` is the fraction of the slot's AOI pixels
  that have data. AOI pixels are the native pixels that overlap the AOI polygon
  (the one-pixel margin of the native window is not counted). "Has data" means
  the source image is not masked there in any requested band. RADD's own
  quality masks (e.g., the MYD09GA cloud mask) do not lower coverage, because
  gap fill handles those pixels.
* **Permanent gaps:** some pixels never have data (e.g., ocean in SMAP, which
  is land-only). They are not counted, so a coastal AOI is not penalised.
  * A pixel is a permanent gap if no image in `coverage_reference_year`
    (2020) has data there. This is a fixed reference, not the requested run, so
    a day's `aoi_coverage` is the same in every scene that contains it.
  * The gap mask is computed once per dataset and AOI on the native grid
    (`collection.filterDate(year).filterBounds(aoi)`, a pixel has data if any
    image has data there) and kept in the [Raw File Cache](#raw-file-cache).
    If GEE runs out of memory for the whole year (e.g., SMAP's 2,928 images),
    it is computed one month at a time and the months are combined.
  * If a dataset has no images in `coverage_reference_year`, fail with a config
    error.
  * If every AOI pixel is a permanent gap, coverage is 0.
  * Not used for static datasets, which have only one image.
* A slot with no image in GEE has `aoi_coverage` 0.
* **Below `min_aoi_coverage` (0.9):**

  | Kind                         | What happens                                                                                                          |
  | ---------------------------- | --------------------------------------------------------------------------------------------------------------------- |
  | Daily, hourly, 3-hourly slot | The whole slot is set to NaN and treated as a missing day / hour / step (see each dataset's section). It is never kept as a partial map. |
  | Annual                       | That year is skipped when choosing the latest year (see [Land Cover Year](#land-cover-year)).                          |
  | Static                       | Kept with a warning, since there is nothing to fall back to. 3DEP uses its stricter rule (see [Terrain](#terrain)).   |

* Every slot below the threshold is printed as a warning with its date and
  coverage.
* `aoi_coverage` is stored in each `/native` group, including for dropped slots
  (the real value), so it is clear why a slot is NaN:
  * `/native/myd09ga`, `/native/smap_vwc_am`, `/native/smap_vwc_pm`: (date)
  * `/native/era5`, `/native/smap_l4`: (date), the lowest coverage among the
    slots that day's values use
  * `/native/mcd12q1`, `/native/mod44b`: (lc\_year) / (vcf\_year)
  * `/native/dem`, `/native/soil`: a group attribute

### NDVI and VWC

* Mask MYD09GA pixels flagged in `state_1km` and pixels with bad band quality
  in `QC_500m`. Each `state_1km` flag applies to the 2x2 block of 500 m pixels
  it covers. Masked when:
  * `state_1km` bits 0-1 (cloud state) are 01 (cloudy) or 10 (mixed)
  * bit 2 (cloud shadow) is set
  * bits 6-7 (aerosol quantity) are 11 (high)
  * bit 12 (MOD35 snow/ice) or bit 15 (internal snow mask) is set
  * `QC_500m` bits 2-5 (band 1 quality) or bits 6-9 (band 2 quality) are not
    0000 (highest quality). This removes almost nothing once the cloud tests
    have run: over a 50 x 50 km box around Starkville for June-August 2023
    (92 days, checked in GEE on 2026-12-03), it removed 3 of 463,790 pixels
    that passed every other test (all "correction out of bounds"), so it is
    kept strict.
  * either reflectance is negative, or their sum is not positive
* Gap fill: hold the last valid NDVI for up to `max_gap_fill_days` (8). Longer
  gaps stay NaN. Filled pixels are marked in `gapfill_flag`.
* `ndvi_max` / `ndvi_min` for day d are the `ndvi_percentiles` (95th / 5th) of
  valid, non-gap-filled NDVI in the `ndvi_window_days` (16) days ending on d.
  The window looks backward only, so a day's VWC is identical in every scene
  that contains it (for the same config and `landcover_year`).
* If a pixel has fewer than `ndvi_min_valid_obs` (5) valid days in the window,
  use `ndvi_fallback_table` (NDVI\_min = 0.1, NDVI\_max = that day's NDVI; the
  same for every class) and mark it in `fallback_flag`. Where that day's NDVI
  is NaN, `ndvi_min` and `ndvi_max` are NaN too.
* VWC uses the formula in
  [data\_info](data_info.md#modis-aqua-surface-reflectance) with the stem
  factor from `stem_factor_table` for that pixel's `LC_Type1` in that day's
  `landcover_year` (see [Land Cover Year](#land-cover-year)). The stem factor
  is set only by the land cover class.
* VWC is clamped at 0: the NDVI term of the formula is negative when
  0 < NDVI < 0.168. Pixels whose `LC_Type1` is 15 (snow and ice), 16 (barren)
  or 17 (water) get VWC = 0.
* MODIS download range: start date minus (`ndvi_window_days` - 1) days, through
  the end date. A day with no MYD09GA image in GEE, or with `aoi_coverage`
  below `min_aoi_coverage`, is left empty (NaN). Gap fill and the NDVI window
  then treat it as a missing day (see
  [Image Selection and Coverage](#image-selection-and-coverage)).

### Land Cover Year

MCD12Q1 and MOD44B are annual and are published a year or more late.

* Each day uses `lc_year = min(year of the day, latest year in GEE)`. The
  latest year is queried from the collection at run time, not assumed. It is
  the newest year whose `aoi_coverage` is at least `min_aoi_coverage`, not the
  newest year with any image touching the AOI. If no year meets the threshold,
  use the newest of the years with the highest coverage and warn.
* A scene that crosses Jan 1 stores every year it needs along the `lc_year`
  dimension (usually one, at most two for short scenes). `landcover_year`
  (date) records the year each day used.
* Days whose year is older than the day's own year are marked in
  `landcover_provisional`. Existing scenes are not rebuilt when GEE publishes a
  newer year. To pick up the new year, delete the scene and run it again.
* MOD44B follows the same rule with `vcf_year` and `vcf_provisional`.
* Select a year with `filterDate('{Y}-01-01', '{Y+1}-01-01')`. This works no
  matter which day of the year an image is stamped.
* Expected artifact: MCD12Q1 has some class flipping from year to year that is
  classification noise, not real change. In a scene that crosses Jan 1,
  `stem_factor` and VWC can jump on Jan 1.

### Surface Roughness

RADD does not supply surface roughness. Roughness changes with tillage, rain
and crusting, so no global dataset of it exists, and a value per land cover
class would be a guess. Radar retrievals instead solve for it from the
backscatter:

* NISAR's physical model inversion retrieves the rms height `s` from a time
  series of HH (and VV) backscatter, holding `s` constant over the series
  (soil moisture changes faster than roughness). The correlation length is
  fixed at 10 times `s`: it shifts backscatter by a near-constant amount and
  changes the retrieved soil moisture by less than 0.005 m3/m3. Roughness is
  an output of the product (`algorithmCandidates/PMI/roughness`, metres), not
  an input ([NISAR ATBD](#nisar-atbd), sections 4.1.1-4.1.2).
* NISAR's time-series ratio algorithm cancels roughness out by taking ratios
  of backscatter between passes, and its multiscale fusion algorithm needs no
  ancillary data (sections 4.2 and 4.3).

A retrieval that does need a roughness prior per land cover class can look it
up from `LC_Type1` or `worldcover` itself.

### ERA5 variables

The `overpass` dimension holds the hours in `overpass_hours_utc`, and the
`overpass` coordinate variable is stored in `/native/era5`. If that list is
empty (e.g., CYGNSS), only the daily statistics are written.

* `temperature_2m`, `soil_temperature_level_1`: `_mean`, `_min`, `_max` over
  the 24 hourly values 00:00-23:00 of the UTC day (date, y, x) and `_overpass`,
  the value at each overpass hour (date, overpass, y, x)
* `total_precipitation`: `precip_sum` (date, y, x), the sum of the values
  stamped 01:00 of the day through 00:00 of the next day. Each value is the
  accumulation over the hour ending at its time stamp, so this covers the UTC
  day exactly. Missing hours make `precip_sum` NaN.
* An hour below `min_aoi_coverage` is a missing hour (see
  [Image Selection and Coverage](#image-selection-and-coverage)). A daily
  statistic with a missing hour is NaN, and so is an `_overpass` value at a
  missing hour.
* **Rain before the overpass** follows SMAP's precipitation flag. SMAP flags
  rain by its rate (mm/h) at the overpass: below 1 mm/h the retrieval is
  recommended quality, 1 to 25.4 mm/h it is uncertain, and above 25.4 mm/h
  SMAP does not retrieve soil moisture (SMAP L3 Radiometer Version 9 User
  Guide, NSIDC). RADD applies those thresholds to ERA5, over the
  `rain_lookback_hours` (3) hours ending at each overpass, so rain that has
  just stopped (and may still wet the canopy) is caught too:
  * `precip_lookback` (date, overpass, y, x), metres: the sum of the
    `rain_lookback_hours` hourly values ending at the overpass (the values
    stamped after `overpass - rain_lookback_hours`, through the overpass hour).
    For a 12 UTC overpass that is the values stamped 10:00, 11:00 and 12:00,
    covering 09:00-12:00.
  * `precip_flag` (date, overpass, y, x), uint8: the highest of those hourly
    values, in mm/h, against `precip_flag_mm_per_hour` (`[1.0, 25.4]`):
    0 = below 1, 1 = 1 to 25.4 (uncertain), 2 = above 25.4 (SMAP would not
    retrieve), 255 = unknown. The highest hour is used, not the mean, because
    SMAP's thresholds are for the rate at one moment.
  * If any hour in the window is missing, `precip_lookback` is NaN and
    `precip_flag` is 255.
  * `precip_flag` is categorical: resampled with the mode when coarsening and
    nearest when refining.
  * Both are written only when `rain_lookback_hours` is set and
    `overpass_hours_utc` is not empty.
* There is no dew flag. No published threshold for dew on L-band radar was
  found, and neither NISAR nor SMAP flags dew.
* `volumetric_soil_water_layer_1`: `soil_moisture_l1_mean` (date, y, x) and
  `soil_moisture_l1_overpass` (date, overpass, y, x), m3 m-3, the ERA5 0-7 cm
  layer (about 31 km). A coarse soil moisture that downscaling retrievals
  start from (NISAR's multiscale fusion uses ECMWF's), and a second model
  value to set beside SMAP L4.

The ERA5 download for each day runs from 00:00 of that day through 00:00 of
the next day (25 hourly images). The rain window also reaches back
`rain_lookback_hours` - 1 hours before the first overpass hour: for the 0 UTC
overpass that is the values stamped 22:00 and 23:00 of the previous UTC day.

### SMAP variables

* `sm_surface`, `sm_rootzone`, `sm_profile`: `_mean` (date, y, x), the mean of
  the 3-hourly steps whose centers fall in the UTC day, and `_overpass` (date,
  overpass, y, x), the step whose center is nearest each overpass hour
* Step centers are at :30 (01:30, 04:30, ... UTC). If GEE stamps an image on
  the hour, it is treated as the start of the step and its center is 90 minutes
  later.
* **Ties:** when two steps are equally close (e.g., 10:30 and 13:30 for 12 UTC),
  `_overpass` is the mean of both.
* A step below `min_aoi_coverage` is a missing step. `_mean` with a missing
  step is NaN. If the nearest step is missing, `_overpass` is NaN. It does not
  fall back to the next-nearest step. If two steps tie and one is missing, the
  other is used.
* The SMAP download starts one day before the start date, because the nearest
  step to 0 UTC can be 22:30 of the previous day.

### SMAP VWC

SMAP's own vegetation water content is downloaded on every run as a
cross-check for RADD's VWC (see [Acceptance Checks](#acceptance-checks)). It
is not used to compute anything else.

* **Source:** SMAP Enhanced L3 Radiometer Global Daily 9 km soil moisture
  (`NASA/SMAP/SPL3SMP_E/006`), bands `vegetation_water_content_am` (6 AM local
  descending pass) and `vegetation_water_content_pm` (6 PM ascending pass),
  kg/m². In GEE the product is on a 0.08° EPSG:4326 grid, about 9 km.
* **Two datasets, one per pass:** each pass leaves gaps between swaths, so on
  a given day the AOI may be seen by only one of them (e.g., Starkville on
  2023-07-01: PM 7.2 kg/m², AM no data). RADD drops a day for a dataset when
  any requested band is missing over the AOI (see
  [Image Selection and Coverage](#image-selection-and-coverage)), so putting
  both bands in one dataset would drop every day that only one pass saw. As
  two datasets (`smap_vwc_am`, `smap_vwc_pm`), each pass keeps every day it
  saw.
* **Variables:** `vwc` (date, y, x), kg/m², and `aoi_coverage` (date) in
  `/native/smap_vwc_am` and `/native/smap_vwc_pm`. A day the pass missed has
  `aoi_coverage` below `min_aoi_coverage` and `vwc` NaN, with the usual
  warning. Expect many such days: each pass sees a given place about every 2
  to 3 days.
* **Resolution:** one SMAP pixel covers about 2,000 `target_grid` pixels, and a
  small AOI (Starkville is 2 km) sits inside a single SMAP pixel. The cross
  check therefore compares AOI means, not pixels.
* **What it shows:** SMAP derives VWC from MODIS NDVI and a stem factor by land
  cover (Chan et al. 2013, the source of `stem_factor_table`), so the two
  should broadly agree. Large differences point to a problem in RADD's NDVI
  masking, gap fill or land cover, or to a year that differs from SMAP's NDVI
  inputs.

### Terrain

* If USGS 3DEP 10 m (`USGS/3DEP/10m_collection`) covers the entire AOI
  (`aoi_coverage` of 1, no nodata pixels), use it. Otherwise use SRTM 30 m for
  the entire AOI. Record which one in `dem_source`. If SRTM is below
  `min_aoi_coverage` (e.g., north of 60° N), it is still used, with a warning.
* 3DEP is a tiled collection: the tiles that intersect the AOI are mosaicked on
  the first tile's native grid (EPSG:4269, 1/3 arc-second). If no tile
  intersects the AOI, SRTM is used.
* **The tiles share one pixel grid.** Each tile's origin sits 6 pixels
  outside its whole-degree corner, on the 1/3 arc-second lattice. Checked in
  GEE on 2026-12-03 for all 1,447 tiles: every origin is within 0.0025 pixels
  of that lattice (25 mm at worst, tile `USGS_13_n49w115`), and pixel sizes
  differ by at most 8 x 10^-8, under 0.001 pixels of drift across a tile.
  So reading the mosaic on the first tile's grid resamples nothing.
* RADD still checks this on every run whose AOI spans more than one tile: it
  compares each tile's projection with the first tile's and prints a warning
  naming any tile more than 0.01 pixels off its grid (GEE would resample that
  tile). The scene is still written.
* `slope` (degrees) and aspect come from central differences on the native
  grid. Pixel spacing in metres for geographic grids is
  `111320 * cos(latitude)` per degree east-west and `110574` per degree
  north-south. Aspect is the downslope direction, clockwise from north, stored
  as `aspect_sin` / `aspect_cos` (NaN where the slope is 0).
* Both DEMs are kept in the [Raw File Cache](#raw-file-cache).

### Soil Texture

* The retrieval uses the Mironov dielectric model, which needs clay fraction
  only. Clay comes from OpenLandMap
  (`OpenLandMap/SOL/SOL_CLAY-WFRACTION_USDA-3A1A1A_M/v02`, see
  [data\_info](data_info.md#openlandmap-clay-content)).
* `clay` (%) is the `b0` (0 cm, surface) band by default. The NISAR ATBD
  names SoilGrids250m for clay but no depth. L-band radar senses roughly the
  top 5 cm, and SMAP's soil moisture is for 0-5 cm, so the surface layer is
  the closest of OpenLandMap's depths (0, 10, 30, 60, 100, 200 cm). At
  Starkville `b0` is 29% and `b10` 30%. To use another depth, rename the band
  table (e.g., `[datasets.soil.bands.b10]`) in `config.toml` and keep
  `name = "clay"`.
* Static: kept in the [Raw File Cache](#raw-file-cache). Continuous, so it
  follows the continuous resampling rules.
* ERA5 `soil_type` is not used (about 28 km, and it describes the 30-100 cm
  root zone).

### Land Cover (WorldCover)

* `worldcover` (y, x), uint8, from `ESA/WorldCover/v200`: ESA's 10 m global
  land cover for 2021 (Sentinel-1 and -2), 11 classes: 10 tree cover, 20
  shrubland, 30 grassland, 40 cropland, 50 built-up, 60 bare / sparse
  vegetation, 70 snow and ice, 80 permanent water, 90 herbaceous wetland, 95
  mangroves, 100 moss and lichen. See
  [data\_info](data_info.md#esa-worldcover).
* Why both land covers: MCD12Q1 (500 m, IGBP, yearly) sets the stem factor,
  because Chan et al. (2013) give stem factors per IGBP class. WorldCover is
  50 times finer, so built-up, water, snow / ice and wetland pixels, which
  retrievals usually mask, show up at a 200 m output pixel scale where
  MCD12Q1 would blur them. NISAR's own land cover is WorldCover.
* Static (one map, no year rule), kept in the [Raw File Cache](#raw-file-cache).
  Categorical: resampled with the mode when coarsening.
* `v100` (2020) is the version NISAR uses; `v200` (2021) is the newest
  map. Set `collection = "ESA/WorldCover/v100"` to match
  NISAR exactly.

## Customization

The code should be designed in a way that makes adding additional
Google Earth Engine hosted datasets **very easy**. The configuration is in
`config.toml` (TOML). Each dataset is a `[datasets.{key}]` table, and each band
it requests is a `[datasets.{key}.bands.{band}]` table. The band table says how
the band is aggregated over time and what kind of data it is.

A new dataset whose bands are stored as they are needs no new code: its bands
follow the [processing rules](#processing-rules) and
[Image Selection and Coverage](#image-selection-and-coverage). Only derived
variables need code (NDVI, VWC, `stem_factor`, slope, aspect,
`lc_fraction`, `precip_lookback`, `precip_flag`). They read bands marked
`store = false`.

### Band Tables

```toml
[datasets.era5]
collection = "ECMWF/ERA5/HOURLY"
step_hours = 1

[datasets.era5.bands.temperature_2m]
aggregation = ["daily_mean", "daily_min", "daily_max", "overpass"]
kind = "continuous"

[datasets.era5.bands.total_precipitation]
aggregation = ["daily_sum"]
kind = "continuous"
time_stamp = "end"
name = "precip"

[datasets.mcd12q1]
collection = "MODIS/061/MCD12Q1"
year_dim = "lc_year"

[datasets.mcd12q1.bands.LC_Type1]
aggregation = ["annual"]
kind = "categorical"
```

**Dataset keys:**

| Key                   | Purpose                                                                         |
| --------------------- | ------------------------------------------------------------------------------- |
| `collection`          | Pinned GEE collection or image ID                                               |
| `step_hours`          | Length of one slot: 1 (ERA5), 3 (SMAP), 24 (daily). Left out for annual / static |
| `year_dim`            | Annual datasets only: name of the year dimension (`lc_year`, `vcf_year`)        |
| `year_var`            | Annual only: per-day variable with the year each day used (default `{year_dim}_used`; `landcover_year` for MCD12Q1) |
| `provisional_var`     | Annual only: per-day provisional flag (default `{year_dim}` without `_year`, plus `_provisional`) |
| `optional`            | `true` = downloaded only with `--optional` (default `false`)                    |
| `fallback_collection` | `dem` only: SRTM, used as described in [Terrain](#terrain)                      |

**Band keys:**

| Key           | Values                                                     | Purpose                                                    |
| ------------- | ---------------------------------------------------------- | ---------------------------------------------------------- |
| `aggregation` | list, see below                                            | How the band's slots become stored values                  |
| `kind`        | `continuous`, `categorical`, `flag`, `bitmask`             | Sets the request data type and the resampling rule         |
| `time_stamp`  | `instant` (default), `start`, `end`                        | Whether the GEE time stamp is the value's time, or the start / end of its step |
| `name`        | string (default: the band name)                            | Variable name in the scene                                 |
| `store`       | `true` (default) or `false`                                | `false` = input to a derived variable only, not written    |
| `units`       | UDUNITS string, e.g. `"K"`, `"m3 m-3"`, `"%"` (optional)   | Written as the variable's `units`; every stored continuous band has one |
| `long_name`   | string (optional)                                          | Written as the variable's `long_name`                      |
| `standard_name` | CF standard name, e.g. `"air_temperature"` (optional)    | Written as the variable's `standard_name`                  |

**Aggregations:**

| Aggregation                                            | Stored as                       | Dimensions          | Values                                                                  |
| ------------------------------------------------------ | ------------------------------- | ------------------- | ----------------------------------------------------------------------- |
| `static`                                               | `{name}`                        | (y, x)              | The one image                                                           |
| `annual`                                               | `{name}`                        | (`year_dim`, y, x)  | One per year, chosen by the [Land Cover Year](#land-cover-year) rule    |
| `daily`                                                | `{name}`                        | (date, y, x)        | The day's one slot (`step_hours = 24`)                                  |
| `daily_mean`, `daily_min`, `daily_max`, `daily_sum`    | `{name}_mean`, `_min`, `_max`, `_sum` | (date, y, x)  | Over the slots that fall in the UTC day                                 |
| `overpass`                                             | `{name}_overpass`               | (date, overpass, y, x) | The slot nearest each overpass hour; ties are the mean of both       |

* A slot falls in the UTC day that contains its center. The center is the
  time stamp for `instant`, the stamp + `step_hours` / 2 for `start`, and the
  stamp - `step_hours` / 2 for `end`. This gives the ERA5 and SMAP day rules
  in [ERA5 variables](#era5-variables) and [SMAP variables](#smap-variables).
* A missing slot (no image, or below `min_aoi_coverage`) makes a daily
  statistic NaN, and an `overpass` value NaN when it is the nearest slot.

**Kinds:**

| Kind          | Requested as                                            | Coarser grid                  | Finer grid        |
| ------------- | ------------------------------------------------------- | ----------------------------- | ----------------- |
| `continuous`  | float32                                                 | Area-weighted mean            | `upsample_method` |
| `categorical` | uint8                                                   | Mode                          | Nearest           |
| `flag`        | uint8 (0 / 1)                                           | Fraction flagged (0 to 1)     | Nearest           |
| `bitmask`     | The band's own GEE integer type (e.g., uint16 `state_1km`, uint32 `QC_500m`), so no bits are lost | Nearest | Nearest |

**Current datasets:**

| Dataset (`step_hours` / `year_dim`) | Bands                                                                  | Aggregation                                  | Kind        | Other keys                              |
| ----------------------------------- | ---------------------------------------------------------------------- | -------------------------------------------- | ----------- | --------------------------------------- |
| `myd09ga` (24)                      | `sur_refl_b01`, `sur_refl_b02`                                         | `daily`                                      | continuous  | `store = false` (NDVI input), `time_stamp = "start"` |
|                                     | `QC_500m`, `state_1km`                                                 | `daily`                                      | bitmask     | `store = false` (mask input), `time_stamp = "start"` |
| `mcd12q1` (`lc_year`)               | `LC_Type1`                                                             | `annual`                                     | categorical |                                         |
| `era5` (1)                          | `temperature_2m`, `soil_temperature_level_1`                           | `daily_mean`, `daily_min`, `daily_max`, `overpass` | continuous |                                   |
|                                     | `total_precipitation`                                                  | `daily_sum`                                  | continuous  | `time_stamp = "end"`, `name = "precip"` |
| `smap_l4` (3)                       | `sm_surface`, `sm_rootzone`, `sm_profile`                              | `daily_mean`, `overpass`                     | continuous  | `time_stamp = "instant"` (stamped at :30) |
| `smap_vwc_am` (24)                  | `vegetation_water_content_am`                                          | `daily`                                      | continuous  | `time_stamp = "start"`, `name = "vwc"`  |
| `smap_vwc_pm` (24)                  | `vegetation_water_content_pm`                                          | `daily`                                      | continuous  | `time_stamp = "start"`, `name = "vwc"`  |
| `dem`                               | `elevation`                                                            | `static`                                     | continuous  | `fallback_collection = "USGS/SRTMGL1_003"` |
| `soil`                              | `b0`                                                                   | `static`                                     | continuous  | `name = "clay"`                         |
| `mod44b` (`vcf_year`)               | `Percent_Tree_Cover`, `Percent_NonTree_Vegetation`, `Percent_NonVegetated` | `annual`                                 | continuous  | `optional = true`                       |

* The MCD12Q1 `QC` and MOD44B `Quality` bands are not requested.
* SMAP: GEE stamps steps at their :30 centers (checked: `20230701_0130`,
  `_0430`, ...), so `time_stamp = "instant"`. If that changes to on-the-hour
  stamps, use `"start"`.
* MCD12Q1: `mcd12q1` sets `year_var = "landcover_year"` and
  `provisional_var = "landcover_provisional"`; `mod44b` uses the defaults
  (`vcf_year_used`, `vcf_provisional`).

### Configuration Keys

| Key                     | Example                                             | Purpose                                               |
| ----------------------- | --------------------------------------------------- | ----------------------------------------------------- |
| `gee_project`           | `"my-ee-project"`                                   | Earth Engine Cloud project (or `EE_PROJECT` env var)  |
| `target_grid`           | `crs=EPSG:6933, resolution=200.17900466991, origin_x=-17367530.45, origin_y=7314540.83` | Grid for `/resampled`, snapped to this origin (NISAR's grid; change it for other sensors, see below) |
| `upsample_method`       | `nearest` (or `bilinear`)                           | Method when resampling to a finer grid (global)       |
| `overpass_hours_utc`    | `[12, 0]`                                           | Hours for overpass values; empty = daily stats only   |
| `rain_lookback_hours`   | `3`                                                 | Hours of rain before each overpass for `precip_lookback` and `precip_flag` |
| `precip_flag_mm_per_hour` | `[1.0, 25.4]`                                     | SMAP precipitation-rate thresholds (mm/h) for `precip_flag` |
| `ndvi_window_days`      | `16`                                                | Length of the backward NDVI window                    |
| `ndvi_percentiles`      | `[5, 95]`                                           | Percentiles used as NDVI\_min / NDVI\_max             |
| `ndvi_min_valid_obs`    | `5`                                                 | Valid days needed before using the per-class fallback |
| `max_gap_fill_days`     | `8`                                                 | Longest NDVI gap filled by holding the last value     |
| `min_valid_fraction`    | `0.5`                                               | Valid area an output pixel needs when resampling      |
| `min_aoi_coverage`      | `0.9`                                               | AOI fraction a time slot must cover to be used        |
| `coverage_reference_year` | `2020`                                            | Year whose images define each dataset's permanent gaps |
| `availability_lag_days` | `8`                                                 | Days after a date before it can be requested (set by ERA5, the slowest dataset; see [Availability Check](#availability-check)) |
| `max_request_mb`        | `32`                                                | Largest request sent to GEE before tiling (GEE limit is about 48 MB) |
| `max_tile_splits`       | `3`                                                 | Times a tile can be split after a GEE size or memory error |
| `ndvi_fallback_table`   | `ndvi_min = 0.1`, `ndvi_max = "current"`            | Fallback NDVI\_min / NDVI\_max (Chan et al. 2013)     |
| `stem_factor_table`     | per IGBP class                                      | Stem factor for VWC (Chan et al. 2013, Table 1)       |

* **`target_grid` default: the NISAR soil moisture grid.** NISAR's L3 soil
  moisture product (SME2) is posted on the global EASE-Grid 2.0
  (EPSG:6933) at "200 m", with 73,080 rows and 173,520 columns, and corner
  (-0.5, -0.5) of cell (0, 0) at the grid's northwest corner (NISAR L3\_SME2
  Product Specification, JPL D-107677 Rev C, Nov 2024, sections 3.3 and
  3.7). That makes the default:
  * `crs = "EPSG:6933"`
  * `resolution = 200.17900466991` m. EASE-Grid 2.0 cells are not round
    numbers: the nominal 1 km cell is 1000.89502334956 m, and NISAR's 200 m
    cell is a fifth of it (173,520 columns x 200.179 m spans the globe's
    34,735,060.89 m). A resolution of exactly 200 m would drift off NISAR's
    pixels by about 30 m every 170 km.
  * `origin_x = -17367530.45`, `origin_y = 7314540.83`: the grid's
    northwest corner.
* **Change `target_grid` for other sensors.** The default only matches NISAR.
  To build scenes for a different sensor (e.g., SMAP's 9 km EASE-Grid 2.0, or
  a Sentinel-1 product in UTM), set `crs`, `resolution`, `origin_x` and
  `origin_y` to that sensor's grid in `config.toml`. The origin must be a
  corner of a pixel of that grid, so `/resampled` pixels line up with the
  sensor's pixels. Changing `target_grid` changes `config`, so scenes built on
  another grid are never matched or reused.
* `coverage_reference_year` must be a year that every dataset covers (2020
  fits all current datasets).
* `min_aoi_coverage` is 0 to 1. A value above 1 is allowed only to force every
  slot to be dropped when testing (see [Acceptance Checks](#acceptance-checks)).
* `overpass_hours_utc` is set by the user for the study area. NISAR passes at
  about 6 AM / 6 PM local solar time, so the UTC hours depend on the AOI's
  longitude (`[12, 0]` fits the central US).
* `rain_lookback_hours` (3) and `precip_flag_mm_per_hour` (`[1.0, 25.4]`) are
  explained in [ERA5 variables](#era5-variables). The thresholds are SMAP's,
  and NISAR uses the same ones ([NISAR ATBD](#nisar-atbd), section 6.7). Removing
  `rain_lookback_hours` from `config.toml` stops `precip_lookback` and
  `precip_flag` being written.
* `stem_factor_table` values are listed in
  [data\_info](data_info.md#modis-aqua-surface-reflectance). Class 17 (water)
  is not in the source table and is set to 0.

Dataset collection IDs are pinned to a version (e.g., `MODIS/061/MYD09GA`).

Every key except `availability_lag_days`, `gee_project`, `max_request_mb` and
`max_tile_splits`, plus the dataset list and every dataset and band table, is
saved in the scene's `config` attribute (see [Scene File](#scene-file)).

## Error Handling

If AOI is not recognized, output to user "AOI '{name}' not recognized", the
known AOIs, and the `--define-aoi` instructions, then exit. RADD never prompts
for input, so it can run unattended.

* If lat/lon provided is invalid, warn user, show the proper input format, then
  exit.

If there is a download error, wait 5 seconds and then retry the source that
failed. If it has failed 3 times warn the user with a network error message and
recommend the user try to run it again. Not every GEE error is retried:

| Error                                           | Handling                                         |
| ----------------------------------------------- | ------------------------------------------------ |
| Network / timeout                               | Retry 3 times, 5 seconds apart                   |
| Rate limit / 429 / "Too many concurrent"        | Retry 3 times with backoff (5, 10 seconds)       |
| "User memory limit exceeded", payload too large | Split that tile into 2 x 2 and retry (see [Tiling](#tiling)); fail after `max_tile_splits` splits |
| Authentication / project not set                | Fail immediately with setup instructions         |
| Collection ID or band not found                 | Fail immediately (bad config)                    |

**Note:** since the final scene file shouldn't have been generated because of
the network error, the other data sources files should still exist in the
system and not have to be re-downloaded. If the requested end date is within
`availability_lag_days` of today, or a dataset does not have a requested date
in GEE yet, do **not** use the 5 second retry. Output to user, then exit:

* End date too recent ([Availability Check](#availability-check), check 2):
  "Data (ERA5, the slowest dataset) is usually available only through
  {today - availability_lag_days}, try again after
  {end_date + availability_lag_days}."
* A dataset does not reach the dates needed (check 3): "{dataset} is only
  available through {latest_date}, try again after {date}."

This is not a network error, and no scene file is generated.

Exit codes: 0 success (or the scene already exists), 2 input / config error, 3
data not yet available, 4 network error.

## Acceptance Checks

A test implementation passes when every check below passes on the shipped
`Starkville` AOI. Record any failure, the command that produced it, and what was
seen.

**Base run:** `python RADD.py Starkville 2023-07-01 2023-07-06 --optional`

### Opens in QGIS

* Every variable in every `/native` subgroup and in `/resampled` is listed as a
  raster subdataset (`NETCDF:"file.nc":/native/{group}/{variable}`) and loads
  as a raster layer.
* No group is listed as a vector layer, and no layer shows as "unavailable"
  (see [Layout](#layout)).
* Each layer lies over the AOI. Check this by drawing the `Starkville`
  vertices from `aois.json` on top: the native window extends about one native
  pixel past the AOI bounding box on every side, and `/resampled` lines up with
  `target_grid`.

### Coverage rule works

* Every `/native` group has `aoi_coverage`: a variable for time-series and
  annual groups, a group attribute for `dem` and `soil`.
* For every slot, either `aoi_coverage` is at least `min_aoi_coverage`, or the
  slot is NaN over the whole AOI and a warning naming that slot and its
  coverage was printed. No slot is a partial map.
* **Forced drop:** run the base command again with `min_aoi_coverage = 1.01`.
  This is a different `config`, so a new scene is built. Expected:
  * every daily, hourly and 3-hourly slot is NaN, with a warning for each
  * MCD12Q1 and MOD44B warn that no year meets the threshold and use the year
    with the highest coverage
  * DEM and clay are kept, with a warning
  * NDVI is NaN or gap-filled from earlier days, never a partial map

### Values match GEE

A known-answer check: values in the base-run scene are compared with values
read straight from the GEE collections, without any RADD code (plain
`getRegion` calls on each collection's native grid, and numpy). A bug in
RADD's masks, time slots, units or grid placement shows up as a mismatch.

**Script:** `tests/known_values/known_values.py`

* `python tests/known_values/known_values.py reference` reads GEE and writes
  the expected values to `tests/known_values/starkville_20230701_20230706.json`.
  This only needs re-running if the sample points, dates or rules change; the
  JSON is kept in the repository.
* `python tests/known_values/known_values.py check SCENE.nc` compares a
  scene with that JSON (no GEE needed). Exit code 0 = every value matches,
  1 = a mismatch (each is printed with both values).

**Sample points** (inside the `Starkville` AOI): the center (33.4504,
-88.8184) and four points about 500 m north, south, east and west of it, so
each lands in a different MODIS pixel.

| Variable | Expected value from GEE | Compared at | Tolerance |
|---|---|---|---|
| `temperature_2m_mean`, `_max` | Mean, max of the 24 hourly values 00:00 to 23:00 UTC | ERA5 pixel holding the center | 0.01 K |
| `temperature_2m_overpass` | The 12:00 and 00:00 UTC hourly values | Same | 0.01 K |
| `precip_sum` | Sum of the hours stamped 01:00 to 24:00 UTC (`time_stamp = "end"`) | Same | 1e-6 m |
| `precip_lookback`, `precip_flag` | The 3 hours ending at each overpass; flag from the wettest hour (1 and 25.4 mm/h) | Same | 1e-6 m; flag exact |
| `ndvi` | (b02 − b01) / (b02 + b01) on days the pixel passes the cloud, shadow, high-aerosol, snow and band-quality masks of [NDVI and VWC](#ndvi-and-vwc) | MYD09GA pixel holding each point | 1e-4 |

* On a day where the pixel is clear in GEE, the scene must show it clear too
  (`gapfill_flag` 0) with the same NDVI. On a day where GEE masks it, the
  scene must not show it clear (it is gap-filled or NaN).
* The Starkville reference has rain on every day (07-05 12:00 UTC has
  `precip_flag` 1) and one clear NDVI day (07-05) at all five points: 89
  comparisons in all.
* **Pass:** 0 mismatches.
* This check found that RADD's MODIS grid sat about 17 km from the AOI (see
  [Processing rules](#processing-rules), MODIS sinusoidal): the clear-day
  NDVI did not match. The fix is checked offline by
  `test_modis_sinusoidal_matches_gee`.
* There is no target for time saved per study area; it was dropped.

### VWC agrees with SMAP

RADD's VWC is compared with SMAP's (see [SMAP VWC](#smap-vwc)) over a whole
summer, so both SMAP passes have enough days:

**Run:** `python RADD.py Starkville 2023-06-01 2023-08-31`

* For each day, take the mean of `/native/myd09ga/vwc` over the AOI pixels,
  and the mean of `/native/smap_vwc_am/vwc` and `/native/smap_vwc_pm/vwc`
  over the SMAP pixels that overlap the AOI (the mean of the two passes when
  both have it). The native window's one-pixel margin is left out of both.
  Skip days where either is NaN.
* Record the number of days compared (expect at least 20), the mean
  difference RADD minus SMAP (kg/m²) and the mean of SMAP.
* **Pass:** the mean difference is within ±30% of SMAP's mean. This tolerance
  is a starting point, not a published figure: tune it once the first runs
  show how closely the two agree. RADD uses that year's NDVI while SMAP's
  inputs differ, so day-to-day differences are expected.
* A failure is investigated, not ignored: check the NDVI masks, gap fill
  (`gapfill_flag`, `fallback_flag`) and the land cover class of the AOI.

### Re-run is identical

* **Same request:** run the base command again. It exits 0 without
  downloading anything, says the scene already exists, and prints its path.
* **Rebuild:** delete the scene and run the base command again. Static and
  annual datasets and the gap masks come from the
  [Raw File Cache](#raw-file-cache) and are not downloaded again. Every
  variable and the `config` attribute are identical to the first scene (NaN
  compared equal). Only `created_utc` differs.
* **Overlapping request:**
  `python RADD.py Starkville 2023-07-04 2023-07-09 --optional`. Days 07-04 to
  07-06 are copied from the base scene (run order step 3), not downloaded.
  Those days, including `aoi_coverage`, are identical in both scenes.
