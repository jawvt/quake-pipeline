"""Step 01 · GDAL ingest.

1. Download the USGS GeoJSON feed into the raw folder (kept as-is for debugging).
2. Fail the run if the download fails or the feed has no features at all:
   that means something upstream is broken.
3. ogr2ogr keeps earthquakes (not explosions or quarry blasts) inside California,
   reprojects them to EPSG:3310 (meters) and writes GeoParquet.

Zero California quakes is not an error: it is a quiet week, so this step returns 0
and the runner stops cleanly.
"""

import json
import logging
import subprocess
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter, Retry

log = logging.getLogger(__name__)

# Columns carried forward. `id` (e.g. "ci40123456") is the key step 03 upserts on;
# `ids` lists every id USGS links to the same event.
KEEP_FIELDS = ["id", "ids", "mag", "magType", "place", "time", "updated", "status", "net", "url"]


class FeedError(RuntimeError):
    """The feed could not be downloaded or held no data."""


def download_feed(url: str, dest: Path, timeout: float = 30) -> int:
    """Save the feed to `dest` and return how many features it holds."""
    session = requests.Session()
    # Retry brief USGS hiccups (3 tries, 1 s then 2 s apart) before failing the run.
    retries = Retry(total=3, backoff_factor=1, status_forcelist=[429, 500, 502, 503, 504])
    session.mount("https://", HTTPAdapter(max_retries=retries))
    try:
        response = session.get(url, timeout=timeout)
        response.raise_for_status()
        data = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise FeedError(f"Could not download the feed from {url}: {exc}") from exc

    features = data.get("features")
    if data.get("type") != "FeatureCollection" or not isinstance(features, list):
        raise FeedError(f"{url} did not return a GeoJSON FeatureCollection")
    if not features:
        raise FeedError(f"The feed at {url} is empty")

    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(data))
    return len(features)


def filter_and_reproject(src: Path, boundary: Path, out: Path, target_crs: str) -> int:
    """Keep earthquakes inside `boundary`, reproject and write GeoParquet.

    Returns the number of quakes written.
    """
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)  # ogr2ogr will not overwrite a file by default
    cmd = [
        "ogr2ogr",
        "-f", "Parquet",
        "-where", "type = 'earthquake'",   # drop explosions, quarry blasts, etc.
        "-clipsrc", str(boundary),         # keep points inside California (lon/lat)
        "-select", ",".join(KEEP_FIELDS),
        "-dim", "XY",                      # drop depth from the geometry (it stays in the
                                           # USGS record); buffers are 2D
        "-t_srs", target_crs,              # to meters, so a 10000 buffer means 10 km
        "-nln", "quakes",
        str(out),
        str(src),
    ]
    log.debug("Running %s", " ".join(cmd))
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"ogr2ogr failed:\n{result.stderr.strip()}")
    return _count_features(out)


def _count_features(path: Path) -> int:
    from osgeo import ogr

    ogr.UseExceptions()
    with ogr.Open(str(path)) as ds:
        return ds.GetLayer(0).GetFeatureCount()


def run(feed_url: str, raw_path: Path, boundary: Path, out: Path, target_crs: str) -> int:
    total = download_feed(feed_url, raw_path)
    log.info("Step 01: downloaded %d events from the USGS feed", total)
    kept = filter_and_reproject(raw_path, boundary, out, target_crs)
    log.info("Step 01: kept %d California earthquakes -> %s", kept, out)
    return kept
