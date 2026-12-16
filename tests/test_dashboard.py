"""Dashboard data tests: colors, map rows, and reading the table back from PostGIS."""

from datetime import UTC, datetime, timedelta

import geopandas as gpd
import pandas as pd
import pytest
from shapely import Point

from app.data import (
    MAG_CLASSES,
    NO_MAG,
    connect,
    filter_quakes,
    load_quakes,
    local_time,
    mag_class,
    map_rows,
)
from pipeline.buffer import make_buffers
from pipeline.load import load_buffers

T0 = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("mag", "label"),
    [(2.5, "below 3.0"), (2.99, "below 3.0"), (3.0, "3.0 – 3.9"), (4.95, "4.0 – 4.9"),
     (5.0, "5.0 and up"), (7.1, "5.0 and up")],
)
def test_magnitude_bands(mag, label):
    assert mag_class(mag)[0] == label


@pytest.mark.parametrize("mag", [None, float("nan")])
def test_missing_magnitude_is_gray_not_the_lowest_band(mag):
    assert mag_class(mag) == NO_MAG
    assert NO_MAG[1] not in [color for _, _, color in MAG_CLASSES]


def sample_quakes():
    return gpd.GeoDataFrame(
        {
            "id": ["big", "small", "nomag", "old"],
            "mag": [4.5, 2.6, None, 3.0],
            "status": ["reviewed", "automatic", "automatic", "reviewed"],
            "time": [T0, T0, T0, T0 - timedelta(days=10)],
        },
        geometry=[Point(0, 0)] * 4,
        crs="EPSG:4326",
    )


def test_default_filters_keep_everything_including_missing_magnitude():
    assert list(filter_quakes(sample_quakes())["id"]) == ["big", "small", "nomag", "old"]


def test_raising_the_magnitude_drops_small_and_unknown_quakes():
    assert list(filter_quakes(sample_quakes(), min_mag=3.0)["id"]) == ["big", "old"]


def test_time_window_and_reviewed_only():
    since = T0 - timedelta(days=7)
    assert list(filter_quakes(sample_quakes(), since=since)["id"]) == ["big", "small", "nomag"]
    assert list(filter_quakes(sample_quakes(), since=since, reviewed_only=True)["id"]) == ["big"]


def test_local_time_is_california_time():
    ts = pd.Series(pd.to_datetime(["2026-12-16T00:05:49Z", "2026-07-04T19:30:00Z"]))
    assert list(local_time(ts)) == ["Dec 15, 4:05 PM PST", "Jul 4, 12:30 PM PDT"]


def test_map_rows_refuses_projected_data():
    gdf = gpd.GeoDataFrame({"mag": [3.0]}, geometry=[Point(0, 0).buffer(10)], crs="EPSG:3310")
    with pytest.raises(ValueError, match="4326"):
        map_rows(gdf)


def test_reads_the_table_back_as_longitude_latitude(engine):
    quakes = gpd.GeoDataFrame(
        {
            "id": ["new", "old"], "ids": [",new,", ",old,"], "mag": [4.2, None],
            "magType": ["ml", "ml"], "place": ["A, CA", None],
            "time": [T0, T0.replace(hour=1)], "updated": [T0, T0],
            "status": ["reviewed", "automatic"], "net": ["nc", "ci"],
            "url": ["https://example.test/1", "https://example.test/2"],
        },
        geometry=[Point(0, 0), Point(50_000, 0)],
        crs="EPSG:3310",
    )
    load_buffers(make_buffers(quakes, 10_000), engine)

    loaded = load_quakes(connect(engine.url.render_as_string(hide_password=False)))
    assert list(loaded["id"]) == ["new", "old"]  # newest first
    assert loaded.crs.to_epsg() == 4326
    assert loaded["time"].iloc[0] == T0
    # EPSG:3310's origin (0, 0) is at 120°W, 38°N: right in California.
    lon, lat = loaded.geometry.iloc[0].centroid.coords[0]
    assert -120.01 < lon < -119.99 and 37.9 < lat < 38.1

    rows = map_rows(loaded)
    ring = rows["polygon"].iloc[0]
    assert ring[0] == ring[-1]  # a closed outline
    assert rows["mag_text"].tolist() == ["4.2", "?"]
    assert rows["fill"].iloc[1] == NO_MAG[1]
    assert rows["place"].tolist() == ["A, CA", "Unknown place"]
    assert rows["time_text"].iloc[0] == "Dec 15, 4:00 AM PST"
