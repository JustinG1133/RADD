RADD
====

R - Remote Sensing

A - Ancillary

D - Data

D - Downloader

RADD downloads the ancillary datasets that NISAR soil moisture retrieval needs
from Google Earth Engine and writes them, co-registered, to one NetCDF scene
file per area of interest and date range.

## Setup

```
conda create -n radd -c conda-forge python=3.12 earthengine-api numpy scipy netcdf4 pyproj shapely pytest
conda activate radd
earthengine authenticate
```

Set `gee_project` in [config.toml](config.toml) (or the `EE_PROJECT`
environment variable) to your Earth Engine Cloud project, or leave it empty to
use the default project saved by `earthengine authenticate`.

## Running

```
python RADD.py Starkville 2023-07-01 2023-07-06 --optional
python RADD.py --define-aoi NAME lat,lon lat,lon lat,lon [lat,lon ...]
python -m pytest tests          # offline tests, no Earth Engine needed
```

Scenes are written to `ancillary/scene/{AOI}/`. Exit codes: 0 success (or the
scene already exists), 2 input / config error, 3 data not yet available,
4 network error.

See the [Table of Contents](toc.md) for the
[Problem Statement](Problem_Statement_LP_.md#problem-statement),
[Specifications](spec_design.md#specifications-for-radd) and
[Data Details](data_info.md#data-details).
