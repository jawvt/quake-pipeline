"""Pipeline settings, read from environment variables (or a local .env file).

Locally, values come from .env; in GitHub Actions they come from repository
variables and secrets. Every setting has a default so the pipeline runs out of the box.
"""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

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

    @property
    def raw_feed(self) -> Path:
        return self.raw_dir / "usgs_feed.geojson"

    @property
    def quakes(self) -> Path:
        return self.processed_dir / "quakes.parquet"

    @property
    def buffers(self) -> Path:
        return self.processed_dir / "quake_buffers.parquet"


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
        database_url=os.getenv("DATABASE_URL"),
    )
