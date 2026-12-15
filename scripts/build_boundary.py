"""Build the California boundary that step 01 uses to keep California quakes.

Source: US Census Bureau TIGER/Line 2025 state boundaries. Unlike the "cartographic"
(cb_) files, TIGER boundaries include each state's coastal waters, so quakes just
off the coast still count as California.

The result is reprojected to EPSG:4326 (the feed's lon/lat) and simplified to about
100 m so the file is small enough to commit. Run once; rerun only to refresh it:

    python scripts/build_boundary.py
"""

import subprocess
from pathlib import Path

TIGER_URL = "https://www2.census.gov/geo/tiger/TIGER2025/STATE/tl_2025_us_state.zip"
OUT = Path(__file__).resolve().parents[1] / "data" / "reference" / "california.geojson"


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.unlink(missing_ok=True)
    subprocess.run(
        [
            "ogr2ogr",
            "-f", "GeoJSON",
            "-where", "STUSPS = 'CA'",
            "-select", "NAME,STUSPS",
            "-t_srs", "EPSG:4326",
            # NAD83 -> WGS84 shifts about 1 m: fine at this scale, so skip GDAL's warning
            "-ct_opt", "WARN_ABOUT_DIFFERENT_COORD_OP=NO",
            "-simplify", "0.001",  # degrees, about 100 m
            "-lco", "COORDINATE_PRECISION=5",
            "-nln", "california",
            str(OUT),
            f"/vsizip//vsicurl/{TIGER_URL}",  # read the shapefile straight out of the zip
        ],
        check=True,
    )
    print(f"Wrote {OUT} ({OUT.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
