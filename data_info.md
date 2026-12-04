Data Details
============

Example python code for pulling from a dataset that is stored as an **Image**
is:

```python
import ee
import geemap

ee.Initialize(project='your-gee-project')

dataset = ee.Image('OpenLandMap/SOL/SOL_CLAY-WFRACTION_USDA-3A1A1A_M/v02')
clay = dataset.select('b0')        # clay content (%) at 0 cm

m = geemap.Map()
m.set_center(-88.8, 33.45, 8)
m.add_layer(clay, {'min': 0, 'max': 60, 'palette': ['ffffa0', 'c08040', '602000']},
            'clay content, 0 cm (%)')
```

Example python code when the dataset is stored as an **Image Collection** is:

```python
import ee
import geemap

ee.Initialize(project='your-gee-project')

# Load the collection, filter by date and region, select a band
collection = (
    ee.ImageCollection('NASA/SMAP/SPL4SMGP/008')
    .filterDate('2023-06-01', '2023-08-31')
    .filterBounds(ee.Geometry.Point(-88.8, 33.45))
    .select('sm_surface')
)

# Reduce the collection to a single image (temporal mean)
sm_mean = collection.mean()

m = geemap.Map()
m.set_center(-88.8, 33.45, 6)
m.add_layer(
    sm_mean,
    {'min': 0.0, 'max': 0.5, 'palette': ['brown', 'yellow', 'green', 'blue']},
    'SMAP mean surface soil moisture',
)
m
```

These snippets are for exploring a dataset. RADD itself downloads pixels with
`ee.data.computePixels` on each dataset's own grid (see
[Processing rules](spec_design.md#processing-rules)).

Needed
------

### [MODIS Aqua Surface Reflectance](https://developers.google.com/earth-engine/datasets/catalog/MODIS_061_MYD09GA)

`MODIS/061/MYD09GA`: daily surface reflectance from the MODIS on **Aqua**.
Record from 2002-07-04, updated daily (newest image 2026-12-01 when checked on
2026-12-03). Same bands, QA bits and 500 m sinusoidal grid (`SR-ORG:6974`) as
Terra's `MOD09GA` (checked in GEE).

> <strong>Why Aqua:</strong> RADD used Terra's `MOD09GA` until NASA's Terra
> satellite stopped collecting science data on 2026-12-01; it will be powered
> off in January 2027
> ([NASA, "NASA's Terra Mission to End", 2026-11-17](https://science.nasa.gov/blogs/science-news/2026/11/17/nasas-terra-mission-to-end/)).
> The last MOD09GA image in GEE is 2026-11-30.
>
> * Aqua passes about 1:30 PM local time (Terra about 10:30 AM), and has drifted
>   later since its last orbit maneuver in December 2021.
> * NASA's 2026 Senior Review recommended Aqua continue into FY27 (to September
>   2027), but Aqua is also far past its design life and in free drift
>   ([NASA Aqua mission page](https://science.nasa.gov/mission/aqua/)).
> * <strong>VIIRS is the likely next switch.</strong> VIIRS surface reflectance
>   (`NASA/VIIRS/002/VNP09GA`, Suomi NPP; NOAA-20 and NOAA-21 carry VIIRS too)
>   continues the MODIS record. Its band names and QA bits differ, so the NDVI
>   masks would be rewritten. In GEE its newest image was 2026-11-02 when
>   checked (about a month behind).

**NDVI** = $\frac{NIR - RED}{NIR + RED}$ ; RED = sur\_refl\_b01, NIR =
sur\_refl\_b02

**VWC** =
$(1.9134* NDVI^2 -0.3215*NDVI) + stemfactor *\frac{NDVI_{max}-NDVI_{min}}{1- NDVI_{min}}$

The formula and the stem factors are from the SMAP Ancillary Data Report:
Vegetation Water Content (Chan et al., 2013, JPL D-53061), Equation 1 and
Table 1. Its inputs, as the report defines them (section 2.2):

* **NDVI:** the current NDVI. It carries the day-to-day change in VWC.
* **NDVI\_max:** "the annual maximum NDVI at a given location ... For croplands
  and grasslands, the current NDVI is used in place of NDVI max."
* **NDVI\_min:** "the annual minimum NDVI at a given location. Note that this
  parameter applies only to snow-free condition. A global constant value of
  0.1 was suggested."
* **Stem factor:** "an estimate of the peak amount of water residing in the
  stems", by land cover class (Table 1, below).

The report computes NDVI\_max and NDVI\_min from a multi-year (2000-2010)
Terra MODIS NDVI climatology. RADD uses the previous calendar year's 5th and
95th NDVI percentiles from MYD09GA instead, uses the current NDVI as
NDVI\_max for croplands and grasslands (classes 10 and 12), and falls back to
NDVI\_min = 0.1 and NDVI\_max = current NDVI where a pixel has fewer than 20
clear days that year (see [NDVI and VWC](spec_design.md#ndvi-and-vwc)). It
clamps the stem term and the whole VWC at 0, and sets VWC to 0 for classes
15-17.

The stem factor is a look-up value set only by the land cover class (MCD12Q1
`LC_Type1`):

| IGBP class | Land cover                           | Stem factor |
| ---------- | ------------------------------------ | ----------- |
| 1          | Evergreen needleleaf forest          | 15.96       |
| 2          | Evergreen broadleaf forest           | 19.15       |
| 3          | Deciduous needleleaf forest          | 7.98        |
| 4          | Deciduous broadleaf forest           | 12.77       |
| 5          | Mixed forest                         | 12.77       |
| 6          | Closed shrublands                    | 3.00        |
| 7          | Open shrublands                      | 1.50        |
| 8          | Woody savannas                       | 4.00        |
| 9          | Savannas                             | 3.00        |
| 10         | Grasslands                           | 1.50        |
| 11         | Permanent wetlands                   | 4.00        |
| 12         | Croplands                            | 3.50        |
| 13         | Urban and built-up                   | 6.49        |
| 14         | Cropland / natural vegetation mosaic | 3.25        |
| 15         | Snow and ice                         | 0.00        |
| 16         | Barren or sparsely vegetated         | 0.00        |
| 17         | Water bodies (not in Table 1)        | 0.00        |

| Band name      | Pixel Size | Min-Max Value  | Description                                                     |
| -------------- | ---------- | -------------- | --------------------------------------------------------------- |
| sur\_refl\_b01 | 500m       | -100 to 16,000 | Surface Reflectance for band 1                                  |
| sur\_refl\_b02 | 500m       | -100 to 16,000 | Surface Reflectance for band 2                                  |
| QC\_500m       | 500m       | N/A            | Surface Reflectance quality assurance                           |
| state\_1km     | 1000m      | N/A            | Reflectance state QA flags (cloud, cloud shadow, aerosol, snow) |

### [MODIS Land Cover Type](https://developers.google.com/earth-engine/datasets/catalog/MODIS_061_MCD12Q1)

Annual product: one image per year from 2001, dated Jan 1. Published a year or
more late, so recent dates use the latest available year (see
[Land Cover Year](spec_design.md#land-cover-year)). Raw files are cached. Its
500 m grid is the same as MYD09GA's, so each MYD09GA pixel has one class.
`LC_Type1` also sets the stem factor (above). RADD does not supply surface
roughness (see [Surface Roughness](spec_design.md#surface-roughness)).

| Band name | Pixel Size | Min-Max Value | Description                                                                                                           |
| --------- | ---------- | ------------- | --------------------------------------------------------------------------------------------------------------------- |
| LC\_Type1 | 500m       | N/A           | Land Cover Type 1: Annual International Geosphere-Biosphere Programme (IGBP) classification (used to get STEM factor) |
| QC        | 500m       | N/A           | Product Quality Flags                                                                                                 |

### [ERA5 Hourly Climate Reanalysis](https://developers.google.com/earth-engine/datasets/catalog/ECMWF_ERA5_HOURLY)

Each `total_precipitation` value is the accumulation over the hour ending at the
image's time stamp ("accumulated over the 1 hour ending at the validity date and
time", GEE catalog). The values are metres of water per hour, so 1 mm/h (the
lower `precip_flag` threshold) is 0.001.

| Band name                         | Pixel Size | Min-Max Value | Description                                                                                                                                                                                                  |
| --------------------------------- | ---------- | ------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| temperature\_2m                   | 27830m     | N/A (K)       | Temperature of Air 2m above the surface of land, sea or inland water.                                                                                                                                        |
| total\_precipitation              | 27830m     | N/A (m)       | Accumulated liquid and frozen water (rain and snow) reaching the surface, from both large-scale and convective precipitation. Used instead of large\_scale\_precipitation, which leaves out convective rain. |
| soil\_temperature\_level\_1       | 27830m     | N/A (K)       | The temperature of the soil at level 1 (in the middle of layer 1). The ECMWF Integrated Forecasting System (IFS) has a four-layer representation of soil, where the surface is at 0cm: Layer 1: 0 - 7cm      |
| volumetric\_soil\_water\_layer\_1 | 27830m     | N/A (m3 m-3)  | Volume of water in soil layer 1 (0 - 7cm). Stored as `soil_moisture_l1` (see [ERA5 variables](spec_design.md#era5-variables)).                                                                               |
| snow\_depth                       | 27830m     | N/A (m)       | Snow depth in metres of water equivalent (the depth of water the snow would melt to). RADD's seasonal snow input (see [ERA5 variables](spec_design.md#era5-variables)).                                      |

The newest ERA5 is the preliminary ERA5T release, replaced by final ERA5
about 2 to 3 months later; RADD flags those days (see
[ERA5T](spec_design.md#era5t-preliminary-data)). In GEE the newest image was
2026-11-27 23:00 UTC when checked on 2026-12-03.

### [SMAP Surface and Root Zone Soil Moisture](https://developers.google.com/earth-engine/datasets/catalog/NASA_SMAP_SPL4SMGP_008)

3-hourly steps. In GEE the native grid is geographic (EPSG:4326, about 0.095
degrees).

| Band name    | Pixel Size | Min-Max Value | Description                                        |
| ------------ | ---------- | ------------- | -------------------------------------------------- |
| sm\_surface  | 11km       | 0 to 0.9      | Top layer soil moisture (0-5 cm)                   |
| sm\_rootzone | 11km       | 0 to 0.9      | Root zone soil moisture (0 - 100 cm)               |
| sm\_profile  | 11km       | 0 to 0.9      | Total profile soil moisture (0cm to bedrock depth) |

### [SMAP Enhanced L3 Radiometer Soil Moisture](https://developers.google.com/earth-engine/datasets/catalog/NASA_SMAP_SPL3SMP_E_006)

`NASA/SMAP/SPL3SMP_E/006`: SMAP Enhanced L3 Radiometer Global Daily 9 km soil
moisture, used only for its vegetation water content (VWC), as a cross-check for
RADD's VWC (see [SMAP VWC](spec_design.md#smap-vwc)).

* One image per UTC day, stamped 00:00 (e.g., `20230701`), from 2015-03-31.
* In GEE every band is on a geographic grid (EPSG:4326, 0.08°, about 9 km).
  NSIDC distributes it on the 9 km EASE-Grid 2.0.
* Each image holds two passes: AM (6 AM local, descending) and PM (6 PM local,
  ascending). Each pass leaves gaps between swaths, so a given place is seen by
  each pass about every 2 to 3 days. Where a pass did not see a place, its bands
  are masked.
* SMAP computes VWC from MODIS NDVI and a stem factor per land cover class (Chan
  et al. 2013), the same method RADD uses with this year's NDVI.
* About 3 days behind real time in GEE (checked 2026-12-03).

| Band name                      | Pixel Size | Min-Max Value | Description                                       |
| ------------------------------ | ---------- | ------------- | ------------------------------------------------- |
| vegetation\_water\_content\_am | 9km        | N/A (kg/m²)   | Vegetation water content used by the AM retrieval |
| vegetation\_water\_content\_pm | 9km        | N/A (kg/m²)   | Vegetation water content used by the PM retrieval |

The other bands (soil moisture, brightness temperatures and quality flags, for
each pass) are not requested.

### [USGS 3DEP 10 m Digital Elevation Model](https://developers.google.com/earth-engine/datasets/catalog/USGS_3DEP_10m_collection)

`USGS/3DEP/10m_collection` (1/3 arc-second, EPSG:4269). It replaces the
deprecated single-image asset `USGS/3DEP/10m`. The collection is tiled, so RADD
mosaics the tiles that touch the AOI on the first tile's grid. It covers CONUS,
Hawaii and the U.S. territories, over land only; outside that, where it has
gaps, or where the AOI includes sea, RADD uses Copernicus GLO-30 (see
[Terrain](spec_design.md#terrain)).

| Band name | Pixel Size | Min-Max Value | Description |
| --------- | ---------- | ------------- | ----------- |
| elevation | 10.2m      | N/A (m)       | Elevation   |

### [Copernicus GLO-30 Digital Elevation Model](https://developers.google.com/earth-engine/datasets/catalog/COPERNICUS_DEM_GLO30_2024_1)

`COPERNICUS/DEM/GLO30_2024_1`: the 2024 release of the Copernicus 30 m global
DEM. Fallback DEM, used when 3DEP 10 m does not cover the whole AOI. It
replaces the older GEE asset `COPERNICUS/DEM/GLO30` and SRTM
(`USGS/SRTMGL1_003`), which has no data north of 60° N. NISAR uses the
Copernicus 30 m DEM for its local incidence angle.

* A collection of 1° x 1° tiles in EPSG:4326 (e.g.
  `N33_00_W089_00`), checked in GEE on 2026-12-03. Pixels are 1 arc-second
  north-south everywhere; east-west they widen north of 50° (1.5" to 50-60°,
  2" to 60-70°, and more further north).
* The elevation band is `DEM` (float). RADD stores it as `elevation` (the `dem`
  table's `fallback_bands`). The other bands (`EDM`, `FLM`, `HEM`, `WBM`:
  editing, filling, height error and water body masks) are not requested.
* At the Starkville center `DEM` is 101.7 m.

| Band name | Pixel Size | Min-Max Value | Description |
| --------- | ---------- | ------------- | ----------- |
| DEM       | 30m        | N/A (m)       | Elevation   |

### [OpenLandMap Clay Content](https://developers.google.com/earth-engine/datasets/catalog/OpenLandMap_SOL_SOL_CLAY-WFRACTION_USDA-3A1A1A_M_v02)

`OpenLandMap/SOL/SOL_CLAY-WFRACTION_USDA-3A1A1A_M/v02`. Static, global, about
250 m (EPSG:4326). Clay fraction for the Mironov dielectric model (see
[Soil Texture](spec_design.md#soil-texture)). Each band is one depth (`b0`,
`b10`, `b30`, `b60`, `b100`, `b200`, stored as integers 0-255); RADD requests
`b0` (surface) by default. Raw files are cached.

| Band name | Pixel Size | Min-Max Value | Description                         |
| --------- | ---------- | ------------- | ----------------------------------- |
| b0        | 250m       | 0 - 100 (%)   | Clay content (mass fraction), 0 cm  |
| b10       | 250m       | 0 - 100 (%)   | Clay content (mass fraction), 10 cm |

### [ESA WorldCover](https://developers.google.com/earth-engine/datasets/catalog/ESA_WorldCover_v200)

`ESA/WorldCover/v200`. Static, global, 10 m (EPSG:4326, 1/12000 degree), one map
for 2021 made from Sentinel-1 and Sentinel-2. `ESA/WorldCover/v100` is the 2020
map, the one NISAR uses for its land cover and urban flag (NISAR L3 Soil
Moisture ATBD, JPL D-107679, section 6.2). ESA puts the global accuracy of v100
at 74.4%. Stored as `worldcover` (see
[Land Cover (WorldCover)](spec_design.md#land-cover-worldcover)). Raw files are
cached. At the Starkville center the 2020 map says grassland (30) and the 2021
map built-up (50).

| Band name | Pixel Size | Min-Max Value    | Description                                                                                                                                                                                            |
| --------- | ---------- | ---------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Map       | 10m        | 10 - 100 (class) | 10 tree cover, 20 shrubland, 30 grassland, 40 cropland, 50 built-up, 60 bare / sparse vegetation, 70 snow and ice, 80 permanent water bodies, 90 herbaceous wetland, 95 mangroves, 100 moss and lichen |

Optional
--------

### [MODIS Terra Vegetation Continuous Fields](https://developers.google.com/earth-engine/datasets/catalog/MODIS_061_MOD44B#bands)

Annual product, published a year or more late. Uses the same year rule as
MCD12Q1 (see [Land Cover Year](spec_design.md#land-cover-year)). Raw files are
cached.

MOD44B is made from Terra only, so no years after 2026 are expected (Terra
stopped collecting on 2026-12-01; see
[MODIS Aqua Surface Reflectance](#modis-aqua-surface-reflectance)). The
latest-year rule keeps working: later dates use the last published year and are
marked provisional. MCD12Q1 is a combined Terra and Aqua product, so its future
years depend on Aqua.

| Band name                    | Pixel Size | Min-Max Value | Description                                                                                                                                                                                       |
| ---------------------------- | ---------- | ------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Percent\_Tree\_Cover         | 250m       | 0 - 100 (%)   | Percent of a pixel which is covered by tree canopy                                                                                                                                                |
| Percent\_NonTree\_Vegetation | 250m       | 0 - 100 (%)   | Percent of a pixel which is covered by non-tree vegetation                                                                                                                                        |
| Percent\_NonVegetated        | 250m       | 0 - 100 (%)   | Percent of a pixel which is not vegetated                                                                                                                                                         |
| Quality                      | 250m       | N/A           | Describes those inputs that had poor quality (cloudy, high aerosol, cloud shadow, or view zenith >45°). Each bit in the field represents 1 out of 8 input surface reflectance files to the model. |
