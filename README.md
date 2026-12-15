# Quake buffer PoC: GIS data pipeline

Hourly pipeline: USGS earthquake feed → GDAL ingest → GeoPandas 10 km buffers →
GeoParquet in Cloudflare R2 → PostGIS on Neon → pg_featureserv + Streamlit on Cloud Run.

## Setup (once)

```bash
mamba env create -f environment.yml   # installs GDAL, GeoPandas, etc. from conda-forge
conda activate quake-pipeline
cp .env.example .env                   # then fill in values as you reach each step
python scripts/check_env.py            # should end with "Environment OK"
```

## Run steps 01-02

```bash
python -m pipeline     # download feed -> California quakes -> 10 km buffers
pytest                 # offline tests for both steps
ruff check .           # style and common-bug checks
```

| Step | Code | Reads | Writes |
|---|---|---|---|
| 01 · GDAL ingest | `pipeline/ingest.py` | USGS feed (saved to `data/raw/usgs_feed.geojson`) | `data/processed/quakes.parquet` |
| 02 · GeoPandas buffer | `pipeline/buffer.py` | `quakes.parquet` | `data/processed/quake_buffers.parquet` |

**Step 01** keeps events where `type = 'earthquake'` that fall inside California's
TIGER 2025 boundary (`data/reference/california.geojson`, which includes state
waters about 3 nautical miles offshore), and reprojects them to EPSG:3310 (meters). It fails
the run if the feed can't be downloaded or is empty. A week with no California
quakes is not an error: the run stops cleanly after step 01.

**Step 02** buffers each quake by `BUFFER_METERS` (default 10 km), converts USGS
millisecond times to UTC timestamps, and fails if any circle's area is more than
1% off π·r² (about 314 km²). It refuses data that isn't in meters.

Settings (feed URL, buffer distance, CRS, folders) come from `.env`; see `.env.example`.
To rebuild the boundary: `python scripts/build_boundary.py`.

## Layout

| Folder | What goes there |
|---|---|
| `pipeline/` | Pipeline steps (01 ingest, 02 buffer, 03 load) |
| `scripts/` | One-off helpers, e.g. `check_env.py` |
| `tests/` | pytest tests, run in CI on every pull request |
| `app/` | Streamlit dashboard |
| `infra/` | Terraform, docker compose |
| `data/` | `raw/`, `processed/`: local run output (git-ignored); `reference/`: the California boundary (committed) |
