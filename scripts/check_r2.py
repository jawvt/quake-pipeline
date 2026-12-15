"""Check that the R2 settings in .env work, before switching the pipeline to R2.

Run:  python scripts/check_r2.py

It writes a tiny test object, reads it back, deletes it, and lists how many lake
snapshots the bucket already holds. It never touches the snapshots themselves.
"""

import dataclasses
import sys
from pathlib import Path

from botocore.exceptions import BotoCoreError, ClientError

# Let this script import the pipeline package from the project folder.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pipeline.config import load_settings  # noqa: E402
from pipeline.lake import make_lake  # noqa: E402

TEST_KEY = "_healthcheck/check_r2.txt"


def main() -> int:
    s = load_settings()
    try:
        lake = make_lake(dataclasses.replace(s, lake_backend="r2"))
    except RuntimeError as exc:
        print(f"Not ready: {exc}")
        return 1
    client, bucket = lake.client, lake.bucket
    print(f"Bucket {bucket!r} at {client.meta.endpoint_url}")
    try:
        client.put_object(Bucket=bucket, Key=TEST_KEY, Body=b"ok")
        print("  write   ok")
        assert client.get_object(Bucket=bucket, Key=TEST_KEY)["Body"].read() == b"ok"
        print("  read    ok")
        client.delete_object(Bucket=bucket, Key=TEST_KEY)
        print("  delete  ok")
        listing = client.list_objects_v2(Bucket=bucket, Prefix="quake_buffers/")
        print(f"  lake snapshots in bucket: {listing.get('KeyCount', 0)}")
    except (BotoCoreError, ClientError) as exc:
        print(f"Failed: {exc}")
        if "HANDSHAKE_FAILURE" in str(exc):
            print("Hint: R2 refused the secure connection. Right after R2 is enabled or a "
                  "bucket is created this is normal for a few minutes; wait and retry. If "
                  "it persists, check R2_ACCOUNT_ID (Cloudflare dashboard > R2 overview).")
        return 1
    print("R2 is ready. Set LAKE_BACKEND=r2 in .env to use it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
