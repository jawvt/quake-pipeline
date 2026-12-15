"""Step 03a · Data lake snapshot.

Every run's buffers are kept, unchanged, under a folder named for the run's UTC date:

    quake_buffers/run_date=2026-12-15/quake_buffers_T170000Z.parquet

The database holds the current state of each quake; the lake holds what every run
saw, so you can look back at any hour or reload the database from history.

Two places the lake can live, chosen by LAKE_BACKEND in .env:
- local: a folder on this machine (LAKE_DIR). For development.
- r2:    a Cloudflare R2 bucket (S3-compatible object storage). The key above
         becomes the object's name in the bucket.
"""

import logging
import os
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from botocore.exceptions import BotoCoreError, ClientError

log = logging.getLogger(__name__)

PARQUET_TYPE = "application/vnd.apache.parquet"


class LakeError(RuntimeError):
    """The snapshot could not be saved to the lake."""


@dataclass(frozen=True)
class Snapshot:
    uri: str  # where the snapshot lives in the lake, for logs
    local_path: Path  # a file on this machine with the same bytes, for step 03b to load


def snapshot_key(run_at: datetime) -> str:
    if run_at.utcoffset() is None or run_at.utcoffset().total_seconds() != 0:
        raise ValueError("run_at must be a UTC datetime, e.g. datetime.now(UTC)")
    return f"quake_buffers/run_date={run_at:%Y-%m-%d}/quake_buffers_T{run_at:%H%M%S}Z.parquet"


def now() -> datetime:
    """The run's timestamp: UTC, to the second."""
    return datetime.now(UTC).replace(microsecond=0)


class LocalLake:
    def __init__(self, root: Path):
        self.root = root

    def write(self, src: Path, run_at: datetime) -> Snapshot:
        dest = self.root / snapshot_key(run_at)
        dest.parent.mkdir(parents=True, exist_ok=True)
        # Copy to a temporary name, then rename: a crash mid-copy never leaves a
        # half-written file that looks like a real snapshot.
        tmp = dest.with_suffix(".parquet.tmp")
        shutil.copyfile(src, tmp)
        os.replace(tmp, dest)
        log.info("Step 03: wrote lake file %s", dest.relative_to(self.root))
        return Snapshot(uri=str(dest), local_path=dest)


class R2Lake:
    def __init__(self, client, bucket: str):
        self.client = client  # a boto3 S3 client pointed at R2 (see r2_client)
        self.bucket = bucket

    def write(self, src: Path, run_at: datetime) -> Snapshot:
        key = snapshot_key(run_at)
        uri = f"r2://{self.bucket}/{key}"
        body = src.read_bytes()
        try:
            # One request uploads the whole file; an object never appears half-written.
            self.client.put_object(Bucket=self.bucket, Key=key, Body=body,
                                   ContentType=PARQUET_TYPE)
            # Ask R2 what it stored, so a silent problem fails the run here.
            stored = self.client.head_object(Bucket=self.bucket, Key=key)["ContentLength"]
        except (BotoCoreError, ClientError) as exc:
            raise LakeError(f"Upload to {uri} failed: {exc}") from exc
        if stored != len(body):
            raise LakeError(f"{uri} holds {stored} bytes, expected {len(body)}")
        log.info("Step 03: uploaded lake file %s (%d bytes)", uri, stored)
        # The uploaded bytes are still on disk, so step 03b loads them from here
        # instead of downloading the same file back.
        return Snapshot(uri=uri, local_path=src)


def r2_client(account_id: str, access_key_id: str, secret_access_key: str):
    """A boto3 S3 client for Cloudflare R2."""
    import boto3
    from botocore.config import Config

    return boto3.client(
        "s3",
        endpoint_url=f"https://{account_id}.r2.cloudflarestorage.com",
        aws_access_key_id=access_key_id,
        aws_secret_access_key=secret_access_key,
        region_name="auto",  # R2 has no AWS regions
        config=Config(
            # Recent boto3 adds checksums R2 doesn't always accept; Cloudflare
            # recommends sending them only when an operation requires one.
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
            retries={"max_attempts": 5, "mode": "standard"},
        ),
    )


def make_lake(settings) -> LocalLake | R2Lake:
    backend = settings.lake_backend
    if backend == "local":
        return LocalLake(settings.lake_dir)
    if backend == "r2":
        needed = {
            "R2_ACCOUNT_ID": settings.r2_account_id,
            "R2_ACCESS_KEY_ID": settings.r2_access_key_id,
            "R2_SECRET_ACCESS_KEY": settings.r2_secret_access_key,
            "R2_BUCKET": settings.r2_bucket,
        }
        missing = [name for name, value in needed.items() if not value]
        if missing:
            raise RuntimeError(f"LAKE_BACKEND=r2 needs {', '.join(missing)} set in .env")
        client = r2_client(settings.r2_account_id, settings.r2_access_key_id,
                           settings.r2_secret_access_key)
        return R2Lake(client, settings.r2_bucket)
    raise RuntimeError(f"LAKE_BACKEND must be 'local' or 'r2', not {backend!r}")
