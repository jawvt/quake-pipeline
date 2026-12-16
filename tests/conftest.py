"""Shared test fixtures."""

import os

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url

from pipeline.config import database_url
from pipeline.load import connect


@pytest.fixture
def engine():
    """An empty quake_buffers in the local test database (docker compose up -d).

    Uses TEST_DATABASE_URL, so your real data (local or Neon) is never touched.
    Without a test database the test is skipped, not failed.
    """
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
