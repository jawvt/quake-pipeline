"""Step 03b tests. They need the local PostGIS (docker compose up -d) and its
quakes_test database, named in TEST_DATABASE_URL in .env, so your real data (local
or Neon) is never touched. Without a test database they are skipped, not failed."""

import os
from datetime import UTC, datetime, timedelta

import geopandas as gpd
import pytest
from shapely import Point
from sqlalchemy import text
from sqlalchemy.engine import make_url

from pipeline.buffer import make_buffers
from pipeline.config import database_url
from pipeline.load import AreaCheckError, connect, load_buffers

T0 = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)


@pytest.fixture
def engine():
    url = database_url(os.getenv("TEST_DATABASE_URL"))
    if not url:
        pytest.skip("TEST_DATABASE_URL not set; see .env.example")
    # These tests drop the table before each run: never let them near real data.
    if not make_url(url).database.endswith("_test"):
        pytest.fail("TEST_DATABASE_URL must name a database ending in _test")
    try:
        eng = connect(url)
    except RuntimeError:
        pytest.skip("test database not reachable; start it with docker compose up -d")
    with eng.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS quake_buffers, quake_buffers_staging"))
    yield eng
    eng.dispose()


def buffers(updated=T0, mag=3.0, distance_m=10_000):
    quakes = gpd.GeoDataFrame(
        {
            "id": ["q1", "q2"], "ids": [",q1,", ",q2,"], "mag": [mag, 2.5],
            "magType": ["ml", "ml"], "place": ["A, CA", "B, CA"],
            "time": [T0, T0], "updated": [updated, T0], "status": ["reviewed"] * 2,
            "net": ["nc", "ci"], "url": ["https://example.test/1", "https://example.test/2"],
        },
        geometry=[Point(0, 0), Point(50_000, 0)],
        crs="EPSG:3310",
    )
    return make_buffers(quakes, distance_m)


def rows(engine):
    with engine.connect() as conn:
        result = conn.execute(text("SELECT id, mag, first_seen FROM quake_buffers ORDER BY id"))
        return {r.id: r for r in result}


def test_first_load_inserts_everything(engine):
    result = load_buffers(buffers(), engine)
    assert (result.new, result.revised, result.unchanged) == (2, 0, 0)
    assert set(rows(engine)) == {"q1", "q2"}


def test_reloading_the_same_data_changes_nothing(engine):
    load_buffers(buffers(), engine)
    result = load_buffers(buffers(), engine)
    assert (result.new, result.revised, result.unchanged) == (0, 0, 2)
    assert len(rows(engine)) == 2


def test_usgs_revision_updates_the_row(engine):
    load_buffers(buffers(), engine)
    first_seen = rows(engine)["q1"].first_seen
    result = load_buffers(buffers(updated=T0 + timedelta(hours=1), mag=3.4), engine)
    assert (result.new, result.revised, result.unchanged) == (0, 1, 1)
    q1 = rows(engine)["q1"]
    assert q1.mag == 3.4
    assert q1.first_seen == first_seen


def test_older_version_never_overwrites_newer(engine):
    load_buffers(buffers(updated=T0 + timedelta(hours=1), mag=3.4), engine)
    load_buffers(buffers(updated=T0, mag=3.0), engine)
    assert rows(engine)["q1"].mag == 3.4


def test_failed_area_check_rolls_everything_back(engine):
    load_buffers(buffers(), engine)
    bad = buffers(updated=T0 + timedelta(hours=1), mag=9.9)
    bad["buffer_m"] = 20_000  # says 20 km, but the circles are 10 km
    with pytest.raises(AreaCheckError):
        load_buffers(bad, engine)
    assert rows(engine)["q1"].mag == 3.0  # the earlier load is untouched
    with engine.connect() as conn:
        assert conn.execute(text("SELECT to_regclass('quake_buffers_staging')")).scalar() is None
