"""Step 03a tests: lake snapshot layout, local folder and R2.

The R2 tests use botocore's Stubber, which plays R2's side of the conversation,
so they run offline with no Cloudflare account.
"""

import dataclasses
from datetime import UTC, datetime, timedelta, timezone

import pytest
from botocore.stub import ANY, Stubber

from pipeline.config import load_settings
from pipeline.lake import LakeError, LocalLake, R2Lake, make_lake, r2_client, snapshot_key

RUN_AT = datetime(2026, 12, 15, 17, 0, 5, tzinfo=UTC)
KEY = "quake_buffers/run_date=2026-12-15/quake_buffers_T170005Z.parquet"


def test_key_is_partitioned_by_run_date():
    assert snapshot_key(RUN_AT) == KEY


def test_refuses_non_utc_times():
    with pytest.raises(ValueError, match="UTC"):
        snapshot_key(datetime(2026, 12, 15, 9, 0))  # no timezone
    with pytest.raises(ValueError, match="UTC"):
        snapshot_key(RUN_AT.astimezone(timezone(timedelta(hours=-8))))  # Pacific


@pytest.fixture
def src(tmp_path):
    path = tmp_path / "buffers.parquet"
    path.write_bytes(b"parquet bytes")
    return path


def test_local_snapshot_is_an_exact_copy(tmp_path, src):
    snap = LocalLake(tmp_path / "lake").write(src, RUN_AT)
    assert snap.local_path == tmp_path / "lake" / KEY
    assert snap.local_path.read_bytes() == b"parquet bytes"
    assert not list(snap.local_path.parent.glob("*.tmp"))


@pytest.fixture
def r2():
    client = r2_client("acct123", "key-id", "secret")
    with Stubber(client) as stub:
        yield client, stub
        stub.assert_no_pending_responses()


def test_r2_client_points_at_the_account():
    client = r2_client("acct123", "key-id", "secret")
    assert client.meta.endpoint_url == "https://acct123.r2.cloudflarestorage.com"
    assert client.meta.region_name == "auto"


def test_r2_uploads_to_the_dated_key(r2, src):
    client, stub = r2
    stub.add_response("put_object", {}, {"Bucket": "lake", "Key": KEY,
                                         "Body": b"parquet bytes", "ContentType": ANY})
    stub.add_response("head_object", {"ContentLength": 13}, {"Bucket": "lake", "Key": KEY})
    snap = R2Lake(client, "lake").write(src, RUN_AT)
    assert snap.uri == f"r2://lake/{KEY}"
    assert snap.local_path == src  # 03b loads the uploaded bytes from disk


def test_r2_size_mismatch_fails_the_run(r2, src):
    client, stub = r2
    stub.add_response("put_object", {})
    stub.add_response("head_object", {"ContentLength": 5})
    with pytest.raises(LakeError, match="holds 5 bytes, expected 13"):
        R2Lake(client, "lake").write(src, RUN_AT)


def test_r2_refusal_fails_the_run(r2, src):
    client, stub = r2
    stub.add_client_error("put_object", "AccessDenied", http_status_code=403)
    with pytest.raises(LakeError, match="AccessDenied"):
        R2Lake(client, "lake").write(src, RUN_AT)


def settings(**changes):
    return dataclasses.replace(load_settings(), **changes)


def test_r2_backend_names_missing_settings():
    with pytest.raises(RuntimeError, match="R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY"):
        make_lake(settings(lake_backend="r2", r2_account_id="acct", r2_access_key_id=None,
                           r2_secret_access_key=None, r2_bucket="lake"))


def test_unknown_backend_is_refused():
    with pytest.raises(RuntimeError, match="'local' or 'r2'"):
        make_lake(settings(lake_backend="s3"))


def test_secret_is_never_printed():
    assert "hunter2" not in repr(settings(r2_secret_access_key="hunter2"))

