"""Step 03a · Data lake snapshot.

Every run's buffers are kept, unchanged, under a folder named for the run's UTC date:

    <lake>/quake_buffers/run_date=2026-12-15/quake_buffers_T170000Z.parquet

The database holds the current state of each quake; the lake holds what every run
saw, so you can look back at any hour or reload the database from history.

For now the lake is a local folder. When the pipeline moves to Cloudflare R2, the
same key becomes the object's key in the bucket.
"""

import logging
import os
import shutil
from datetime import UTC, datetime
from pathlib import Path

log = logging.getLogger(__name__)


def snapshot_key(run_at: datetime) -> str:
    if run_at.utcoffset() is None or run_at.utcoffset().total_seconds() != 0:
        raise ValueError("run_at must be a UTC datetime, e.g. datetime.now(UTC)")
    return f"quake_buffers/run_date={run_at:%Y-%m-%d}/quake_buffers_T{run_at:%H%M%S}Z.parquet"


def write_snapshot(src: Path, lake_dir: Path, run_at: datetime) -> Path:
    """Copy `src` into the lake and return where it landed."""
    dest = lake_dir / snapshot_key(run_at)
    dest.parent.mkdir(parents=True, exist_ok=True)
    # Copy to a temporary name, then rename: a crash mid-copy never leaves a
    # half-written file that looks like a real snapshot.
    tmp = dest.with_suffix(".parquet.tmp")
    shutil.copyfile(src, tmp)
    os.replace(tmp, dest)
    log.info("Step 03: wrote lake file %s", dest.relative_to(lake_dir))
    return dest


def now() -> datetime:
    """The run's timestamp: UTC, to the second."""
    return datetime.now(UTC).replace(microsecond=0)
