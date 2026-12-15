# Steps

Each component of the Quake buffer pipeline: what it does, and why.

**The flow:** USGS feed → GDAL → GeoPandas → data lake → PostGIS → QGIS / RustGIS

## The pipeline, in order

| Component | What it does | Why |
| --- | --- | --- |
| **USGS earthquake feed** | Lists every magnitude 2.5+ quake worldwide from the past week, as points on a map. | It's the official, free, live source of earthquake data. |
| **California boundary** (US Census) | An outline of California, including its coastal waters. | Decides which quakes are "in California" by where they are, not by how USGS words the place name. |
| **GDAL** (step 01) | Keeps only earthquakes inside California and converts their coordinates from degrees to meters. | Distances need to be in meters so "10 km" really means 10 km. |
| **EPSG:3310** | California's coordinate system, measured in meters. | Lets distances and areas in California be measured accurately. |
| **GeoParquet** | The file format each step saves its result in. | Small, fast, and keeps the map shapes and their coordinate system together. Every tool here can read it. |
| **GeoPandas** (step 02) | Draws a 10 km circle around each quake and checks every circle is about 314 km². | This is the core result: the area around each quake. The check catches mistakes, like the wrong units. |
| **Data lake** (step 03a) | Saves a copy of every run's circles in a folder for that date, and never changes them. | Keeps history: you can see what was known at any hour, or rebuild the database from it. |
| **PostGIS** (step 03b) | A database holding one row per quake, always up to date. | Maps and apps can query it quickly. Re-runs update quakes USGS has revised instead of adding duplicates. |
| **QGIS / RustGIS** | Show the circles on a map. | To see the result and check it looks right. |

## Behind the scenes

| Component | What it does | Why |
| --- | --- | --- |
| **Conda** | Installs Python, GDAL and the other libraries in one separate environment. | GDAL is hard to install any other way, and a separate environment keeps this project from breaking others. |
| **Docker** | Runs the PostGIS database in a container. | No database to install on the Mac, and it works the same way the cloud version will. |
| **Git and GitHub** | Save every change to the code. | You can see what changed, undo mistakes, and review changes before they go in. |
| **Tests** (pytest) | Run each step on small sample data and check the result. | They catch a broken step before it reaches real data. |
| **`.env` file** | Holds settings and the database password. | Keeps passwords out of the code and out of GitHub. |
