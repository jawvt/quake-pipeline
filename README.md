<img src="app/assets/logo.png" alt="AW logo" width="96">

# Quake buffer PoC: GIS data pipeline

Every hour, this pipeline takes the USGS earthquake feed, keeps the quakes inside
California, draws a 10 km circle around each one, archives the result, and loads it
into a cloud database that a public dashboard reads.

USGS feed → GDAL ingest → GeoPandas 10 km buffers → GeoParquet in Cloudflare R2 →
PostGIS on Neon → Streamlit dashboard (Streamlit Community Cloud) and QGIS

It runs on GitHub Actions. [steps.md](steps.md) explains each part in plain language.

## Setup (once)

```bash
mamba env create -f environment.yml   # installs GDAL, GeoPandas, etc. from conda-forge
conda activate quake-pipeline
cp .env.example .env                   # then set POSTGRES_PASSWORD (any value) and the R2 keys
neon init --no-config                  # link Neon; fills DATABASE_URL(_UNPOOLED) in .env
docker compose up -d                   # local PostGIS for tests (Docker Desktop must be running)
python scripts/check_env.py            # should end with "Environment OK"
python scripts/check_r2.py             # only if LAKE_BACKEND=r2: checks the R2 settings
```

## Run the pipeline

```bash
python -m pipeline     # feed -> California quakes -> 10 km buffers -> lake + PostGIS
pytest                 # tests; database tests skip if the local PostGIS isn't running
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
UTC date (so a run at 7 pm Eastern lands in the next day's folder). `LAKE_BACKEND=local`
uses `data/lake/`; `LAKE_BACKEND=r2` uploads to a Cloudflare R2 bucket and confirms the
upload's size. It then upserts the buffers into PostGIS by USGS `id` in one transaction:
new quakes are inserted, a known quake is updated only when USGS has revised it, and
re-runs never create duplicates. A SQL check that every buffer is valid and about
314 km² must pass, or nothing is saved. The table is defined in
`pipeline/sql/schema.sql` and created on the first run.

**Databases:** the pipeline loads Neon (`DATABASE_URL_UNPOOLED`, Neon's direct
address, else `DATABASE_URL`). The dashboard reads Neon as a separate read-only user
(see [Dashboard](#dashboard)). The local Docker PostGIS holds `quakes_test` for the
tests (`TEST_DATABASE_URL`), and can stand in for Neon: see `.env.example`.

**See the data in QGIS:** Browser panel → PostgreSQL → New Connection. For the local
copy: host `localhost`, port `5432`, database `quakes`, user `postgres`, password from
`.env`. For Neon, use the host, database, user and password in `DATABASE_URL_UNPOOLED`,
with SSL mode `require`.

Settings (feed URL, buffer distance, CRS, folders, lake) come from `.env`; see
`.env.example`. To rebuild the boundary: `python scripts/build_boundary.py`.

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

## Dashboard

```bash
streamlit run app/dashboard.py --server.address localhost   # opens http://localhost:8501
```

`--server.address localhost` keeps it to this Mac; without it, others on your network can open it.

A Streamlit page that reads `quake_buffers` from Neon:

- a map of the 10 km circles, colored by fixed magnitude bands (quakes without a
  magnitude in gray), with details on hover and a legend
- headline numbers: quakes shown, the largest, the most recent, and when the data last changed
- a table with a link to each USGS event page
- filters for time window, smallest magnitude and reviewed-only

Times are shown in California time; the lake and database stay in UTC. Results are
cached for 10 minutes (**Reload data** clears it). If the database can't be reached,
the page says so instead of showing an error. The page is `app/dashboard.py`; the code
that reads and filters the data is `app/data.py`, tested in `tests/test_dashboard.py`.
The logo and browser-tab icon are in `app/assets/`.

**Which database address it uses:** `DATABASE_URL` from `.streamlit/secrets.toml` when
that file exists, else `DATABASE_URL` from `.env` (Neon's pooled address, made for
apps), else `DATABASE_URL_UNPOOLED`.

### Hosting on Streamlit Community Cloud

The dashboard deploys from this repo's `main` branch and redeploys on every merge.
It installs `app/requirements.txt` with pip (it doesn't need GDAL) and connects to Neon
as `dashboard_reader`, a user that can only read `quake_buffers`: every transaction is
read-only and queries stop after 15 seconds.

1. Create the read-only user, or give it a new password:

   ```bash
   python scripts/create_dashboard_role.py   # writes .streamlit/secrets.toml (git-ignored)
   pbcopy < .streamlit/secrets.toml          # copy it; the password is never printed
   ```

2. At [share.streamlit.io](https://share.streamlit.io), signed in with GitHub:
   **Create app** → **Deploy a public app from GitHub** → repository
   `jawvt/quake-pipeline`, branch `main`, main file `app/dashboard.py`.
3. **Advanced settings**: Python 3.12, and paste the copied file into **Secrets**. **Deploy**.

After a new password, paste the new file into the app's **Settings → Secrets**. Never
commit `.streamlit/secrets.toml`. The app is public: anyone with the link can view it,
but it can't change the data. Free apps sleep after a few days without visitors; the
next visitor wakes it in about 30 seconds.

## Layout

| Path | What goes there |
|---|---|
| `pipeline/` | Pipeline steps: `ingest.py` (01), `buffer.py` (02), `lake.py` (03a), `load.py` (03b); `config.py` reads settings; `sql/schema.sql` defines the table |
| `app/` | Streamlit dashboard: `dashboard.py` (the page), `data.py` (reads and filters the data), `requirements.txt` (for hosting), `assets/` (logo and tab icon) |
| `scripts/` | Helpers: `check_env.py`, `check_r2.py`, `build_boundary.py`, `create_dashboard_role.py` |
| `tests/` | pytest tests (`conftest.py` sets up the test database); run in CI on every pull request |
| `.github/workflows/` | CI and the hourly pipeline run |
| `.streamlit/` | `config.toml` (Streamlit settings, committed); `secrets.toml` (dashboard's database address, git-ignored) |
| `infra/initdb/` | Creates the `quakes_test` database the first time the local PostGIS starts |
| `compose.yaml` | Local PostGIS (`docker compose up -d`) |
| `data/` | `raw/`, `processed/`, `lake/`: local run output (git-ignored); `reference/`: the California boundary (committed) |

## What's next

- **pg_featureserv**: a web API over `quake_buffers`, so QGIS and web maps can load
  the circles from a URL without a database password.
- **Hosting for the API**, for example Google Cloud Run, with its setup in Terraform under `infra/`.
