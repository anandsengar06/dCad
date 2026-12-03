"""Artifact store: local disk (default) or S3-compatible (AWS S3, MinIO).

Jobs and the API work on a local directory (state_dir). The store keeps that directory in sync with durable storage so
the API and workers can run on different hosts:  sync_up(dir, prefix) after a job writes files,  sync_down(prefix, dir)
before something needs files it does not have. With the local backend both are no-ops (same directory).
Credentials come from the environment and are never logged.
"""
from __future__ import annotations

import os
from pathlib import Path


class LocalStore:
    kind = "local"

    def sync_up(self, local_dir: Path, prefix: str) -> int:
        return 0

    def sync_down(self, prefix: str, local_dir: Path) -> int:
        return 0

    def keys(self, prefix: str) -> list[str]:
        return []

    def delete_prefix(self, prefix: str) -> int:
        return 0                                 # the local store IS the state directory: the caller removes the folder


class S3Store:
    kind = "s3"

    def __init__(self, bucket: str, endpoint_url: str | None = None, access_key: str | None = None,
                 secret_key: str | None = None, region: str = "us-east-1", create_bucket: bool = True):
        import boto3
        from botocore.config import Config
        self.bucket = bucket
        self.client = boto3.client("s3", endpoint_url=endpoint_url or None, aws_access_key_id=access_key or None,
                                   aws_secret_access_key=secret_key or None, region_name=region,
                                   config=Config(s3={"addressing_style": "path"}, retries={"max_attempts": 4}))
        if create_bucket:
            self.ensure_bucket()

    def ensure_bucket(self) -> None:
        from botocore.exceptions import ClientError
        try:
            self.client.head_bucket(Bucket=self.bucket)
        except ClientError:
            self.client.create_bucket(Bucket=self.bucket)

    def keys(self, prefix: str) -> list[str]:
        out, token = [], None
        while True:
            kw = {"Bucket": self.bucket, "Prefix": prefix.rstrip("/") + "/"}
            if token:
                kw["ContinuationToken"] = token
            r = self.client.list_objects_v2(**kw)
            out += [o["Key"] for o in r.get("Contents", [])]
            if not r.get("IsTruncated"):
                return sorted(out)
            token = r["NextContinuationToken"]

    def delete_prefix(self, prefix: str) -> int:
        """Delete every object under `prefix/` (callers pass 'uploads/<id>' or 'designs/<id>' built from database ids only)."""
        keys = self.keys(prefix)
        for i in range(0, len(keys), 1000):
            self.client.delete_objects(Bucket=self.bucket, Delete={"Objects": [{"Key": k} for k in keys[i:i + 1000]]})
        return len(keys)

    def sync_up(self, local_dir: Path, prefix: str) -> int:
        n = 0
        for p in sorted(Path(local_dir).rglob("*")):
            if p.is_file():
                self.client.upload_file(str(p), self.bucket, f"{prefix.rstrip('/')}/{p.relative_to(local_dir).as_posix()}")
                n += 1
        return n

    def sync_down(self, prefix: str, local_dir: Path) -> int:
        n = 0
        base = prefix.rstrip("/") + "/"
        for key in self.keys(prefix):
            dest = Path(local_dir) / key[len(base):]
            size = self.client.head_object(Bucket=self.bucket, Key=key)["ContentLength"]
            if dest.exists() and dest.stat().st_size == size:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            self.client.download_file(self.bucket, key, str(dest))
            n += 1
        return n


_STORE = None


def set_store(store) -> None:
    global _STORE
    _STORE = store


def get_store():
    """Store configured from the environment: STORE_BACKEND=local|s3, S3_BUCKET, S3_ENDPOINT_URL, S3_ACCESS_KEY, S3_SECRET_KEY, S3_REGION."""
    global _STORE
    if _STORE is None:
        if os.environ.get("STORE_BACKEND", "local") == "s3":
            _STORE = S3Store(os.environ.get("S3_BUCKET", "dronecad"), os.environ.get("S3_ENDPOINT_URL"), os.environ.get("S3_ACCESS_KEY"),
                             os.environ.get("S3_SECRET_KEY"), os.environ.get("S3_REGION", "us-east-1"))
        else:
            _STORE = LocalStore()
    return _STORE
