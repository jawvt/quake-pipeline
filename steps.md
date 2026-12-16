# Steps

I wanted to design a basic, end-to-end geospatial data pipeline, using open-source and
free cloud tools, that takes data from a public API all the way to a polished dashboard.
As my use case, I chose the live USGS earthquake feed, keeping only earthquakes of
magnitude 2.5 or greater in California.

Each component of the Quake buffer pipeline.

**The flow:** USGS feed → GDAL → GeoPandas → data lake (Cloudflare R2) → PostGIS (Neon) → Streamlit dashboard and QGIS / RustGIS

GitHub Actions runs this whole flow every hour, at 17 minutes past (UTC).

## The pipeline, in order

| Component | What it does | Why |
| --- | --- | --- |
| **USGS earthquake feed** | Lists every magnitude 2.5+ quake worldwide from the past week, as points on a map. | It's the official, free, live source of earthquake data. |
| **California boundary** (US Census) | An outline of California, including its coastal waters. | Decides which quakes are "in California" by where they are, not by how USGS words the place name. |
| **GDAL** (step 01) | Keeps only earthquakes inside California and converts their coordinates from degrees to meters. | Distances need to be in meters so "10 km" really means 10 km. |
| **EPSG:3310** | California's coordinate system, measured in meters. | Lets distances and areas in California be measured accurately. |
| **GeoParquet** | The file format each step saves its result in. | Small, fast, and keeps the map shapes and their coordinate system together. Every tool here can read it. |
| **GeoPandas** (step 02) | Draws a 10 km circle around each quake and checks every circle is about 314 km². | This is the core result: the area around each quake. The check catches mistakes, like the wrong units. |
| **Data lake on Cloudflare R2** (step 03a) | Uploads a copy of every run's circles to cloud storage, in a folder for that date, and never changes them. | Keeps history: you can see what was known at any hour, or rebuild the database from it. R2's free tier covers files this size, and it has no download fees. |
| **PostGIS on Neon** (step 03b) | A cloud database holding one row per quake, always up to date. | Maps and apps can query it quickly, from anywhere. Re-runs update quakes USGS has revised instead of adding duplicates. Neon pauses when idle, so it uses no computing time between runs. |
| **QGIS / RustGIS** | Show the circles on a map. | To see the result and check it looks right. |
| **Streamlit dashboard** (Streamlit Community Cloud) | A public web page with a map of the circles colored by magnitude, a table of the quakes, and filters. Times are shown in California time. It is hosted free by Streamlit and updates itself whenever a change is merged on GitHub. | Anyone can see the latest quakes from a link, without installing GIS software. It logs in to Neon as a read-only user, so even if its password leaked, nobody could change the data. |

## Behind the scenes

| Component | What it does | Why |
| --- | --- | --- |
| **Conda** | Installs Python, GDAL and the other libraries in one separate environment. | GDAL is hard to install any other way, and a separate environment keeps this project from breaking others. The hosted dashboard doesn't need GDAL, so it installs its few libraries with pip instead (`app/requirements.txt`). |
| **Docker** | Runs a local copy of PostGIS on the Mac. | The tests run against it, so they never touch the real data in Neon. GitHub Actions starts its own temporary copy for the tests it runs. |
| **Git and GitHub** | Save every change to the code. | You can see what changed, undo mistakes, and review changes before they go in. |
| **GitHub Actions** | Runs the tests on every change, and runs the whole pipeline every hour on GitHub's computers. | The data stays current without a laptop switched on, and a broken change is caught before it is merged. A failed run sends you an email. |
| **Tests** (pytest) | Run each step on small sample data and check the result. | They catch a broken step before it reaches real data. They run on the Mac and on every pull request. |
| **Neon CLI** | Links this folder to the Neon project and writes its connection details into `.env`. | No copying database addresses or passwords by hand. |
| **`.env` file** | Holds settings, the Neon connection and the R2 keys. | Keeps passwords out of the code and out of GitHub, which is public. |
| **GitHub secrets** | Hold the Neon connection and the R2 keys for the hourly run. | The hourly run needs them, but `.env` never leaves the Mac. GitHub keeps them hidden, even in a public repo. |
| **Read-only database user** (`dashboard_reader`) | The Neon login the dashboard uses. It can read the quake table and nothing else. | The dashboard's password is stored on Streamlit's servers. If it ever leaked, nobody could use it to change or delete data. |
| **Streamlit secrets** (`.streamlit/secrets.toml`) | Holds the read-only user's database address, written by `scripts/create_dashboard_role.py` and pasted into the hosted app's settings. | Keeps that password out of GitHub. The file is never committed. |
