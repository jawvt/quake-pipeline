"""Step 03a tests: lake snapshot layout."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from pipeline.lake import snapshot_key, write_snapshot

RUN_AT = datetime(2026, 12, 15, 17, 0, 5, tzinfo=UTC)


def test_key_is_partitioned_by_run_date():
    assert snapshot_key(RUN_AT) == (
        "quake_buffers/run_date=2026-12-15/quake_buffers_T170005Z.parquet"
    )


def test_refuses_non_utc_times():
    with pytest.raises(ValueError, match="UTC"):
        snapshot_key(datetime(2026, 12, 15, 9, 0))  # no timezone
    with pytest.raises(ValueError, match="UTC"):
        snapshot_key(RUN_AT.astimezone(timezone(timedelta(hours=-8))))  # Pacific


def test_snapshot_is_an_exact_copy(tmp_path):
    src = tmp_path / "buffers.parquet"
    src.write_bytes(b"parquet bytes")
    dest = write_snapshot(src, tmp_path / "lake", RUN_AT)
    assert dest.read_bytes() == b"parquet bytes"
    assert not list(dest.parent.glob("*.tmp"))
