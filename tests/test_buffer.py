"""Step 02 tests."""

import math

import geopandas as gpd
import pytest
from shapely import Point

from pipeline.buffer import make_buffers


def quakes(crs="EPSG:3310"):
    return gpd.GeoDataFrame(
        {"id": ["a", "b"], "time": [1765411200000, 1765414800000]},
        geometry=[Point(0, 0), Point(50_000, 50_000)],
        crs=crs,
    )


def test_buffers_are_10km_circles():
    out = make_buffers(quakes(), 10_000)
    assert (out.geom_type == "Polygon").all()
    assert out["area_km2"].tolist() == pytest.approx([math.pi * 100] * 2, rel=0.01)
    assert out.crs.to_epsg() == 3310


def test_times_become_utc_timestamps():
    out = make_buffers(quakes(), 10_000)
    assert str(out["time"].iloc[0]) == "2025-12-11 00:00:00+00:00"


def test_input_is_not_changed():
    q = quakes()
    make_buffers(q, 10_000)
    assert (q.geom_type == "Point").all()


def test_refuses_degrees():
    with pytest.raises(ValueError, match="degrees"):
        make_buffers(quakes(crs="EPSG:4326"), 10_000)


def test_refuses_missing_crs():
    with pytest.raises(ValueError, match="no CRS"):
        make_buffers(quakes(crs=None), 10_000)
