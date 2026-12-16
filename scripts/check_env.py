"""Check that the conda environment has every tool the pipeline needs.

Run:  conda activate quake-pipeline && python scripts/check_env.py
The pipeline itself (steps 01-03) runs with:  python -m pipeline
"""

import shutil

import geopandas as gpd
import pyproj
import shapely
from osgeo import gdal

print(f"GDAL {gdal.__version__} | GeoPandas {gpd.__version__} | "
      f"Shapely {shapely.__version__} | PROJ {pyproj.proj_version_str}")
assert gdal.GetDriverByName("Parquet"), "GDAL is missing its Parquet driver"
assert shutil.which("ogr2ogr"), "ogr2ogr is not on PATH"
print("Environment OK")
