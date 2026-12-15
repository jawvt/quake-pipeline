"""Step 02 · GeoPandas buffer (the core step).

Reads step 01's GeoParquet, draws a circle of `distance_m` around each quake and
writes the circles as GeoParquet. Two guards make a wrong answer fail loudly
instead of quietly:

- The data must be in a projected CRS measured in meters. In lon/lat degrees,
  .buffer(10000) would draw a circle 10,000 degrees wide.
- Every circle's area must be within 1% of pi * r**2 (about 314 km² for 10 km).
  GeoPandas draws a circle as a 64-sided polygon, about 0.2% smaller than a true one.
"""

import logging
import math
from pathlib import Path

import geopandas as gpd
import pandas as pd

log = logging.getLogger(__name__)

AREA_TOLERANCE = 0.01


def require_meters(gdf: gpd.GeoDataFrame) -> None:
    crs = gdf.crs
    if crs is None:
        raise ValueError("Input has no CRS; cannot tell what units a buffer distance is in")
    if not crs.is_projected:
        raise ValueError(f"Input CRS {crs.to_string()} is in degrees; reproject to meters first")
    units = {axis.unit_name for axis in crs.axis_info}
    if units != {"metre"}:
        raise ValueError(f"Input CRS {crs.to_string()} uses {units}, not meters")


def make_buffers(quakes: gpd.GeoDataFrame, distance_m: float) -> gpd.GeoDataFrame:
    """Return a copy of `quakes` with each point replaced by a circle of `distance_m`."""
    require_meters(quakes)
    out = quakes.copy()

    # USGS times are milliseconds since 1970; turn them into real UTC timestamps
    # so they load into PostGIS (step 04) as timestamptz.
    for col in ("time", "updated"):
        if col in out and pd.api.types.is_integer_dtype(out[col]):
            out[col] = pd.to_datetime(out[col], unit="ms", utc=True)

    out["geometry"] = quakes.buffer(distance_m)
    out["buffer_m"] = distance_m
    out["area_km2"] = (out.area / 1e6).round(2)

    expected_km2 = math.pi * distance_m**2 / 1e6
    off = (out["area_km2"] - expected_km2).abs() > expected_km2 * AREA_TOLERANCE
    if off.any():
        bad = out.loc[off, ["id", "area_km2"]].to_dict("records") if "id" in out else off.sum()
        raise ValueError(f"Buffers not within 1% of {expected_km2:.1f} km²: {bad}")
    return out


def run(src: Path, out: Path, distance_m: float) -> int:
    quakes = gpd.read_parquet(src)
    buffers = make_buffers(quakes, distance_m)
    out.parent.mkdir(parents=True, exist_ok=True)
    buffers.to_parquet(out, index=False)
    log.info("Step 02: wrote %d buffers of %.0f m -> %s", len(buffers), distance_m, out)
    return len(buffers)
