"""Data for the dashboard: read the quake buffers from PostGIS, ready for a web map.

Kept apart from the Streamlit page so it can be tested without a browser.
"""

import os
from datetime import datetime

import geopandas as gpd
import pandas as pd
from sqlalchemy import Engine, create_engine, text

from pipeline.config import database_url

# California quakes are shown in California time; the lake and database stay in UTC.
DISPLAY_TZ = "America/Los_Angeles"

# Fixed magnitude bands, so a color means the same thing on every refresh.
# ColorBrewer YlOrRd (sequential, color-blind safe), RGBA with some transparency
# so overlapping circles stay visible.
MAG_CLASSES = [  # (lowest magnitude in the band, legend label, fill color)
    (5.0, "5.0 and up", [189, 0, 38, 170]),
    (4.0, "4.0 – 4.9", [240, 59, 32, 160]),
    (3.0, "3.0 – 3.9", [253, 141, 60, 150]),
    (float("-inf"), "below 3.0", [254, 204, 92, 140]),
]
NO_MAG = ("unknown", [189, 189, 189, 140])  # USGS gave no magnitude: gray, not the low end
FEED_MIN_MAG = 2.5  # the USGS feed only lists quakes of magnitude 2.5 and up

QUERY = """
SELECT id, mag, mag_type, place, time, updated, status, net, url,
       buffer_m, area_km2, first_seen, last_changed,
       ST_Transform(geom, 4326) AS geom        -- web maps need longitude/latitude
FROM quake_buffers
ORDER BY time DESC
"""


def dashboard_database_url() -> str | None:
    """Neon's pooled address suits an app with many short reads; fall back to direct."""
    return database_url(os.getenv("DATABASE_URL") or os.getenv("DATABASE_URL_UNPOOLED"))


def connect(url: str) -> Engine:
    return create_engine(
        url,
        pool_pre_ping=True,  # Neon closes idle connections when it pauses
        # Neon's pooler hands each transaction to any server connection, so don't
        # rely on prepared statements staying put.
        connect_args={"connect_timeout": 20, "prepare_threshold": None},
    )


def load_quakes(engine: Engine) -> gpd.GeoDataFrame:
    """Every quake in the table, newest first, in EPSG:4326."""
    with engine.connect() as conn:
        return gpd.read_postgis(text(QUERY), conn, geom_col="geom")


def filter_quakes(
    quakes: gpd.GeoDataFrame,
    *,
    since: datetime | None = None,
    min_mag: float = FEED_MIN_MAG,
    reviewed_only: bool = False,
) -> gpd.GeoDataFrame:
    """The quakes the dashboard's filters ask for, still newest first.

    Quakes USGS gave no magnitude stay in (drawn gray) until min_mag is raised
    above the feed's minimum, so they are never silently dropped.
    """
    keep = (quakes["mag"] >= min_mag) | (quakes["mag"].isna() & (min_mag <= FEED_MIN_MAG))
    if since is not None:
        keep &= quakes["time"] >= since
    if reviewed_only:
        keep &= quakes["status"] == "reviewed"
    return quakes[keep]


def mag_class(mag: float | None) -> tuple[str, list[int]]:
    """The legend label and fill color for a magnitude."""
    if mag is None or pd.isna(mag):
        return NO_MAG
    for low, label, color in MAG_CLASSES:
        if mag >= low:
            return label, color
    raise AssertionError("unreachable: the last band has no lower limit")


def local_time(ts: pd.Series) -> pd.Series:
    """UTC timestamps as readable California times, e.g. 'Dec 15, 4:07 PM PST'."""
    return ts.dt.tz_convert(DISPLAY_TZ).map(
        lambda t: f"{t:%b} {t.day}, {t.hour % 12 or 12}:{t:%M %p %Z}"
    )


def map_rows(quakes: gpd.GeoDataFrame) -> pd.DataFrame:
    """One row per quake for a pydeck PolygonLayer: outline coordinates, color, tooltip text."""
    if quakes.crs is None or quakes.crs.to_epsg() != 4326:
        raise ValueError("map_rows needs longitude/latitude (EPSG:4326)")
    classes = [mag_class(m) for m in quakes["mag"]]
    return pd.DataFrame(
        {
            "polygon": [
                [[round(x, 5), round(y, 5)] for x, y in geom.exterior.coords]
                for geom in quakes.geometry
            ],
            "fill": [color for _, color in classes],
            "mag_text": [f"{m:.1f}" if pd.notna(m) else "?" for m in quakes["mag"]],
            "place": quakes["place"].fillna("Unknown place").to_numpy(),
            "time_text": local_time(quakes["time"]).to_numpy(),
            "status": quakes["status"].fillna("unknown").to_numpy(),
        }
    )
