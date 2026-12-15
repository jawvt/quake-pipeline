"""Step 03b · Load buffers into PostGIS.

Everything happens in one transaction, so a failure leaves the table as it was:

1. Create the table and spatial index if they don't exist (pipeline/sql/schema.sql).
2. GeoPandas writes this run's buffers to a staging table (.to_postgis).
3. Count what is new, revised or unchanged compared with the main table.
4. Upsert: insert new quakes; update a known quake only if USGS revised it
   (`updated` is newer) or the buffer distance changed. Re-running never duplicates.
5. Check in SQL that every loaded buffer is valid and within 1% of pi * r**2.
   If not, raise, and the whole transaction rolls back.
"""

import logging
from dataclasses import dataclass
from pathlib import Path

import geopandas as gpd
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import OperationalError

log = logging.getLogger(__name__)

TABLE = "quake_buffers"
STAGING = "quake_buffers_staging"
COLUMNS = ["id", "ids", "mag", "mag_type", "place", "time", "updated", "status", "net",
           "url", "buffer_m", "area_km2", "geom"]
SCHEMA_SQL = (Path(__file__).parent / "sql" / "schema.sql").read_text()

_cols = ", ".join(COLUMNS)
_changed = "s.updated > t.updated OR s.buffer_m <> t.buffer_m"

COUNT_SQL = f"""
SELECT count(*) FILTER (WHERE t.id IS NULL)                            AS new,
       count(*) FILTER (WHERE t.id IS NOT NULL AND ({_changed}))       AS revised,
       count(*) FILTER (WHERE t.id IS NOT NULL AND NOT ({_changed}))   AS unchanged
FROM {STAGING} s LEFT JOIN {TABLE} t USING (id)
"""

UPSERT_SQL = f"""
INSERT INTO {TABLE} ({_cols})
SELECT {_cols} FROM {STAGING}
ON CONFLICT (id) DO UPDATE SET
    {", ".join(f"{c} = EXCLUDED.{c}" for c in COLUMNS if c != "id")},
    last_changed = now()
WHERE EXCLUDED.updated > {TABLE}.updated OR EXCLUDED.buffer_m <> {TABLE}.buffer_m
"""

CHECK_SQL = f"""
SELECT t.id, round((ST_Area(t.geom) / 1e6)::numeric, 2) AS area_km2
FROM {TABLE} t JOIN {STAGING} s USING (id)
WHERE NOT ST_IsValid(t.geom)
   OR abs(ST_Area(t.geom) - pi() * t.buffer_m ^ 2) > 0.01 * pi() * t.buffer_m ^ 2
"""


class AreaCheckError(RuntimeError):
    """Buffers in the database failed the area check; nothing was loaded."""


@dataclass(frozen=True)
class LoadResult:
    new: int
    revised: int
    unchanged: int


def connect(database_url: str) -> Engine:
    # Neon pauses when idle; the first connection can take a few seconds to wake it.
    engine = create_engine(database_url, connect_args={"connect_timeout": 20})
    try:
        with engine.connect():
            pass
    except OperationalError as exc:
        raise RuntimeError(
            f"Cannot reach the database at {engine.url.host}. Local: is Docker running "
            "(docker compose up -d)? Neon: check DATABASE_URL in .env and your network."
        ) from exc
    return engine


def load_buffers(buffers: gpd.GeoDataFrame, engine: Engine) -> LoadResult:
    staged = buffers.rename(columns={"magType": "mag_type"}).rename_geometry("geom")[COLUMNS]
    with engine.begin() as conn:  # commits at the end, rolls back on any exception
        conn.execute(text(SCHEMA_SQL))
        staged.to_postgis(STAGING, conn, if_exists="replace", index=False)
        new, revised, unchanged = conn.execute(text(COUNT_SQL)).one()
        conn.execute(text(UPSERT_SQL))
        bad = conn.execute(text(CHECK_SQL)).all()
        if bad:
            raise AreaCheckError(f"Area check failed, nothing loaded: {[tuple(r) for r in bad]}")
        conn.execute(text(f"DROP TABLE {STAGING}"))
    return LoadResult(new, revised, unchanged)


def run(snapshot: Path, database_url: str) -> LoadResult:
    engine = connect(database_url)
    try:
        result = load_buffers(gpd.read_parquet(snapshot), engine)
    finally:
        engine.dispose()
    log.info(
        "Step 03: upserted into %s (%d new, %d revised, %d unchanged); area check passed",
        TABLE, result.new, result.revised, result.unchanged,
    )
    return result
