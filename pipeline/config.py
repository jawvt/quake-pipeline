"""Pipeline settings, read from environment variables (or a local .env file).

Locally, values come from .env; in GitHub Actions they come from repository
variables and secrets. Every setting has a default so the pipeline runs out of the box.
"""

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    feed_url: str
    boundary_path: Path
    target_crs: str
    buffer_meters: float
    raw_dir: Path
    processed_dir: Path
    lake_dir: Path
    database_url: str | None
    lake_backend: str = "local"
    r2_account_id: str | None = None
    r2_access_key_id: str | None = None
    r2_secret_access_key: str | None = field(default=None, repr=False)  # never printed
    r2_bucket: str | None = None

    @property
    def raw_feed(self) -> Path:
        return self.raw_dir / "usgs_feed.geojson"

    @property
    def quakes(self) -> Path:
        return self.processed_dir / "quakes.parquet"

    @property
    def buffers(self) -> Path:
        return self.processed_dir / "quake_buffers.parquet"


def database_url(raw: str | None) -> str | None:
    """Make a Postgres address usable by SQLAlchemy with the psycopg driver.

    Neon (and most providers) give `postgresql://...`; SQLAlchemy reads that as
    "use psycopg2", which isn't installed. This keeps everything else as given.
    """
    if not raw:
        return None
    url = make_url(raw)
    if url.drivername in ("postgres", "postgresql"):
        url = url.set(drivername="postgresql+psycopg")
    return url.render_as_string(hide_password=False)


def load_settings() -> Settings:
    return Settings(
        feed_url=os.getenv(
            "USGS_FEED_URL",
            "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/2.5_week.geojson",
        ),
        boundary_path=Path(os.getenv("BOUNDARY_PATH", ROOT / "data/reference/california.geojson")),
        target_crs=os.getenv("TARGET_CRS", "EPSG:3310"),
        buffer_meters=float(os.getenv("BUFFER_METERS", "10000")),
        raw_dir=Path(os.getenv("RAW_DIR", ROOT / "data/raw")),
        processed_dir=Path(os.getenv("PROCESSED_DIR", ROOT / "data/processed")),
        lake_dir=ROOT / os.getenv("LAKE_DIR", "data/lake"),  # absolute paths pass through
        # Neon writes two addresses: DATABASE_URL goes through its connection pooler,
        # DATABASE_URL_UNPOOLED straight to Postgres. The pipeline creates tables, which
        # Neon recommends doing over the direct one, so that wins when both are set.
        database_url=database_url(os.getenv("DATABASE_URL_UNPOOLED") or os.getenv("DATABASE_URL")),
        lake_backend=os.getenv("LAKE_BACKEND", "local").strip().lower(),
        r2_account_id=os.getenv("R2_ACCOUNT_ID") or None,
        r2_access_key_id=os.getenv("R2_ACCESS_KEY_ID") or None,
        r2_secret_access_key=os.getenv("R2_SECRET_ACCESS_KEY") or None,
        r2_bucket=os.getenv("R2_BUCKET") or None,
    )
