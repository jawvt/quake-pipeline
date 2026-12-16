# Quake buffer PoC: GIS data pipeline

Hourly pipeline: USGS earthquake feed → GDAL ingest → GeoPandas 10 km buffers →
GeoParquet in Cloudflare R2 → PostGIS on Neon → pg_featureserv + Streamlit on Cloud Run.

## Setup (once)

```bash
mamba env create -f environment.yml   # installs GDAL, GeoPandas, etc. from conda-forge
conda activate quake-pipeline
cp .env.example .env                   # then set POSTGRES_PASSWORD (any value)
neon init --no-config                  # link Neon; fills DATABASE_URL(_UNPOOLED) in .env
docker compose up -d                   # local PostGIS for tests (Docker Desktop must be running)
python scripts/check_env.py            # should end with "Environment OK"
```

## Run the pipeline (steps 01-03)

```bash
python -m pipeline     # feed -> California quakes -> 10 km buffers -> lake + PostGIS
pytest                 # tests; database tests skip if PostGIS isn't running
ruff check .           # style and common-bug checks
```

| Step | Code | Reads | Writes |
|---|---|---|---|
| 01 · GDAL ingest | `pipeline/ingest.py` | USGS feed (saved to `data/raw/usgs_feed.geojson`) | `data/processed/quakes.parquet` |
| 02 · GeoPandas buffer | `pipeline/buffer.py` | `quakes.parquet` | `data/processed/quake_buffers.parquet` |
| 03a · Lake snapshot | `pipeline/lake.py` | `quake_buffers.parquet` | `quake_buffers/run_date=YYYY-MM-DD/quake_buffers_THHMMSSZ.parquet` in `data/lake/` or the R2 bucket |
| 03b · Load PostGIS | `pipeline/load.py` | the lake snapshot | table `quake_buffers` in Neon (or local PostGIS) |

**Step 01** keeps events where `type = 'earthquake'` that fall inside California's
TIGER 2025 boundary (`data/reference/california.geojson`, which includes state
waters about 3 nautical miles offshore), and reprojects them to EPSG:3310 (meters). It fails
the run if the feed can't be downloaded or is empty. A week with no California
quakes is not an error: the run stops cleanly after step 01.

**Step 02** buffers each quake by `BUFFER_METERS` (default 10 km), converts USGS
millisecond times to UTC timestamps, and fails if any circle's area is more than
1% off π·r² (about 314 km²). It refuses data that isn't in meters.

**Step 03** keeps every run's buffers in the data lake, unchanged, in a folder per
UTC date. `LAKE_BACKEND=local` uses `data/lake/`; `LAKE_BACKEND=r2` uploads to a
Cloudflare R2 bucket and confirms the upload's size (check the R2 settings first with
`python scripts/check_r2.py`). It then upserts them into
PostGIS by USGS `id` in one transaction: new quakes are inserted, a known quake is
updated only when USGS has revised it, and re-runs never create duplicates. A SQL
check that every buffer is valid and about 314 km² must pass, or nothing is saved.
The table is defined in `pipeline/sql/schema.sql` and created on the first run.

**Databases:** the pipeline loads Neon (`DATABASE_URL_UNPOOLED`, Neon's direct
address, else `DATABASE_URL`). The local Docker PostGIS holds `quakes_test` for the
tests (`TEST_DATABASE_URL`), and can stand in for Neon: see `.env.example`.

**See the local data in QGIS:** Browser panel → PostgreSQL → New Connection. Host
`localhost`, port `5432`, database `quakes`, user `postgres`, password from `.env`.

Settings (feed URL, buffer distance, CRS, folders) come from `.env`; see `.env.example`.
To rebuild the boundary: `python scripts/build_boundary.py`.

## Dashboard

```bash
streamlit run app/dashboard.py --server.address localhost   # opens http://localhost:8501
```

`--server.address localhost` keeps it to this Mac; without it, others on your network can open it.

A Streamlit page (`app/dashboard.py`) that reads `quake_buffers` from Neon: a map of the
10 km circles coloured by magnitude, headline numbers, a table with links to each
USGS event page, and filters for time window, magnitude and review status. It only
reads the database. It uses `DATABASE_URL` (Neon's pooled address, made for apps),
else `DATABASE_URL_UNPOOLED`, caches results for 10 minutes, and shows times in
California time. The database code is in `app/data.py`, tested in `tests/test_dashboard.py`.

### Hosted on Streamlit Community Cloud

The dashboard is deployed from this repo's `main` branch and redeploys on every merge.
It installs `app/requirements.txt` with pip (no GDAL needed) and connects to Neon as
`dashboard_reader`, a user that can only read `quake_buffers`: every transaction is
read-only and queries stop after 15 seconds.

To set it up, or to change that user's password:

```bash
python scripts/create_dashboard_role.py   # creates/re-keys dashboard_reader, writes .streamlit/secrets.toml
```

Then at [share.streamlit.io](https://share.streamlit.io), signed in with GitHub: **Create app** →
repository `jawvt/quake-pipeline`, branch `main`, main file `app/dashboard.py` →
**Advanced settings**: Python 3.12, and paste the contents of `.streamlit/secrets.toml`
into **Secrets** → **Deploy**. After re-keying, paste the new file into the app's
Settings → Secrets. `.streamlit/secrets.toml` is git-ignored; never commit it.
Locally, the dashboard also uses that file when it exists, else `.env`.

## GitHub Actions

| Workflow | When | What |
|---|---|---|
| `.github/workflows/ci.yml` | every pull request and push to `main` | `ruff` and `pytest`, with the database tests against a throwaway PostGIS container |
| `.github/workflows/pipeline.yml` | every hour at :17 UTC, or **Run workflow** in the Actions tab | `python -m pipeline` with `LAKE_BACKEND=r2`, loading Neon |

The hourly run needs these repository secrets (Settings → Secrets and variables →
Actions): `DATABASE_URL_UNPOOLED`, `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`,
`R2_SECRET_ACCESS_KEY`, `R2_BUCKET`. To copy just those from `.env`:

```bash
for name in DATABASE_URL_UNPOOLED R2_ACCOUNT_ID R2_ACCESS_KEY_ID R2_SECRET_ACCESS_KEY R2_BUCKET; do
  grep "^$name=" .env | cut -d= -f2- | gh secret set "$name"
done
```

Only one run touches Neon at a time; a failed run emails you. GitHub pauses scheduled
workflows in a public repo after 60 days without a commit; re-enable it in the Actions tab.

## Layout

| Folder | What goes there |
|---|---|
| `pipeline/` | Pipeline steps (01 ingest, 02 buffer, 03 load) |
| `scripts/` | One-off helpers, e.g. `check_env.py` |
| `tests/` | pytest tests, run in CI on every pull request |
| `app/` | Streamlit dashboard (`dashboard.py`) and the code that reads its data (`data.py`) |
| `infra/` | Database setup scripts; Terraform later |
| `compose.yaml` | Local PostGIS (`docker compose up -d`) |
| `data/` | `raw/`, `processed/`, `lake/`: local run output (git-ignored); `reference/`: the California boundary (committed) |
