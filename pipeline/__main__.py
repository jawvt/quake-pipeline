"""Run the pipeline:  python -m pipeline

Exit codes: 0 = success (including a quiet week with no California quakes),
1 = failure. A non-zero exit fails the GitHub Actions job, which emails you.
"""

import logging
import sys

from pipeline import buffer, ingest, lake, load
from pipeline.config import load_settings

log = logging.getLogger("pipeline")


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    s = load_settings()
    run_at = lake.now()
    try:
        if not s.database_url:
            raise RuntimeError("DATABASE_URL is not set; see .env.example")
        store = lake.make_lake(s)  # checks lake settings before any work is done
        kept = ingest.run(s.feed_url, s.raw_feed, s.boundary_path, s.quakes, s.target_crs)
        if kept == 0:
            log.info("No California earthquakes in the feed; nothing more to do this run")
            return 0
        buffer.run(s.quakes, s.buffers, s.buffer_meters)
        snapshot = store.write(s.buffers, run_at)
        load.run(snapshot.local_path, s.database_url)
    except Exception:
        log.exception("Pipeline failed")
        return 1
    log.info("Pipeline finished")
    return 0


if __name__ == "__main__":
    sys.exit(main())
