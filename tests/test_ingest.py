"""Step 01 tests. They use a local fixture, so they run offline and always agree."""

import json
from pathlib import Path

import geopandas as gpd
import pytest

from pipeline import ingest
from pipeline.config import ROOT

FIXTURE = Path(__file__).parent / "fixtures" / "sample_feed.geojson"
BOUNDARY = ROOT / "data" / "reference" / "california.geojson"


def test_keeps_only_california_earthquakes(tmp_path):
    out = tmp_path / "quakes.parquet"
    kept = ingest.filter_and_reproject(FIXTURE, BOUNDARY, out, "EPSG:3310")

    gdf = gpd.read_parquet(out)
    assert kept == 1
    assert list(gdf["id"]) == ["ca_quake"]  # not the blast, Nevada or far offshore
    assert gdf.crs.to_epsg() == 3310
    assert not gdf.has_z.any()
    assert list(gdf.columns) == [*ingest.KEEP_FIELDS, "geometry"]


def test_no_california_quakes_is_not_an_error(tmp_path):
    feed = json.loads(FIXTURE.read_text())
    feed["features"] = [f for f in feed["features"] if f["id"] == "nv_quake"]
    nevada_only = tmp_path / "feed.geojson"
    nevada_only.write_text(json.dumps(feed))

    out = tmp_path / "quakes.parquet"
    assert ingest.filter_and_reproject(nevada_only, BOUNDARY, out, "EPSG:3310") == 0


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


@pytest.mark.parametrize(
    "payload, message",
    [
        ({"type": "FeatureCollection", "features": []}, "empty"),
        ({"error": "maintenance"}, "FeatureCollection"),
    ],
)
def test_bad_feed_fails_the_run(monkeypatch, tmp_path, payload, message):
    monkeypatch.setattr("requests.Session.get", lambda *a, **k: FakeResponse(payload))
    with pytest.raises(ingest.FeedError, match=message):
        ingest.download_feed("https://example.test/feed", tmp_path / "feed.geojson")
