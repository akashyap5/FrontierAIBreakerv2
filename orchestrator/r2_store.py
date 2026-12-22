"""Cloudflare R2 as a content-addressed store for run data: each distinct file once, compressed, plus folder manifests.

Layout in the bucket:
  blobs/<sha256>.zst              one object per distinct file content, zstd-compressed
  manifests/<folder path>.json    {"folder", "pushed_at", "files": {path in the folder: entry}}, where an entry is
                                  {"sha256", "size_bytes", "is_executable"} for a file or {"symlink": target}
  backups/<file name>             whole files kept as they are (a git bundle, a runs.db snapshot)
Credentials come from R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY and R2_BUCKET (set in ~/.zshrc).
"""
import hashlib
import json
import os

import boto3
import zstandard
from botocore.config import Config
from botocore.exceptions import ClientError

from orchestrator.errors import RunStoreSyncError

CREDENTIAL_NAMES = ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET")
ENDPOINT_FORMAT = "https://{account_id}.r2.cloudflarestorage.com"
R2_REGION = "auto"
BLOB_PREFIX = "blobs/"
BLOB_SUFFIX = ".zst"
MANIFEST_PREFIX = "manifests/"
MANIFEST_SUFFIX = ".json"
BACKUP_PREFIX = "backups/"
COMPRESSION_LEVEL = 9           # zstd: about 5x on KiCad boards and 15x on transcripts, still quick to write
MAX_POOL_CONNECTIONS = 32       # at least the most worker threads the sync script runs at once
MAX_ATTEMPTS = 10               # botocore retries a dropped request this many times before giving up
RETRY_MODE = "adaptive"         # backs off when R2 starts refusing requests
NOT_FOUND_CODES = ("404", "NoSuchKey", "NotFound")
HASH_CHUNK_BYTES = 8 * 1024 * 1024


class R2Store:
    """Blob, manifest and backup reads and writes against one R2 bucket."""

    def __init__(self):
        missing_names = [name for name in CREDENTIAL_NAMES if not os.environ.get(name)]
        if missing_names:
            raise RunStoreSyncError("R2 credentials not set: " + ", ".join(missing_names))
        self.bucket = os.environ["R2_BUCKET"]
        self.client = boto3.client(
            "s3", endpoint_url=ENDPOINT_FORMAT.format(account_id=os.environ["R2_ACCOUNT_ID"]),
            aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
            aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"], region_name=R2_REGION,
            config=Config(max_pool_connections=MAX_POOL_CONNECTIONS,
                          retries={"max_attempts": MAX_ATTEMPTS, "mode": RETRY_MODE}))

    # ---- blobs ---------------------------------------------------------------------------------------------
    def list_blob_hashes(self):
        """The hashes of every blob already in the bucket."""
        return {key[len(BLOB_PREFIX):-len(BLOB_SUFFIX)] for key in self.list_keys(BLOB_PREFIX)}

    def put_blob(self, sha256, content):
        """Upload one file's bytes, compressed, under their hash; returns the stored size in bytes."""
        compressed = zstandard.ZstdCompressor(level=COMPRESSION_LEVEL).compress(content)
        self.client.put_object(Bucket=self.bucket, Key=blob_key(sha256), Body=compressed)
        return len(compressed)

    def get_blob(self, sha256):
        """The file bytes stored under a hash, decompressed; raises if they do not hash back to it."""
        compressed = self.client.get_object(Bucket=self.bucket, Key=blob_key(sha256))["Body"].read()
        content = zstandard.ZstdDecompressor().decompress(compressed)
        if hashlib.sha256(content).hexdigest() != sha256:
            raise RunStoreSyncError(f"blob {sha256} came back with different content")
        return content

    # ---- manifests -----------------------------------------------------------------------------------------
    def put_manifest(self, manifest):
        """Upload one folder's manifest."""
        body = json.dumps(manifest, indent=1, sort_keys=True).encode()
        self.client.put_object(Bucket=self.bucket, Key=manifest_key(manifest["folder"]), Body=body)

    def get_manifest(self, folder):
        """The folder's manifest, or None when it was never pushed."""
        try:
            body = self.client.get_object(Bucket=self.bucket, Key=manifest_key(folder))["Body"].read()
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") in NOT_FOUND_CODES:
                return None
            raise
        return json.loads(body)

    def list_manifest_folders(self):
        """Every folder with a manifest in the bucket."""
        return sorted(key[len(MANIFEST_PREFIX):-len(MANIFEST_SUFFIX)] for key in self.list_keys(MANIFEST_PREFIX))

    # ---- backups and listing -------------------------------------------------------------------------------
    def put_backup(self, path, backup_name):
        """Upload one whole file under backups/ (multipart for large files); returns its key."""
        key = BACKUP_PREFIX + backup_name
        self.client.upload_file(path, self.bucket, key)
        return key

    def backup_size_bytes(self, backup_name):
        """The stored size of one backup, in bytes."""
        return self.client.head_object(Bucket=self.bucket, Key=BACKUP_PREFIX + backup_name)["ContentLength"]

    def list_keys(self, prefix):
        """Every object key under a prefix."""
        keys = []
        for page in self.client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=prefix):
            keys.extend(item["Key"] for item in page.get("Contents", []))
        return keys


def blob_key(sha256):
    """The object key of one blob."""
    return BLOB_PREFIX + sha256 + BLOB_SUFFIX


def manifest_key(folder):
    """The object key of one folder's manifest."""
    return MANIFEST_PREFIX + folder + MANIFEST_SUFFIX


def hash_file(path):
    """The SHA-256 of a file's bytes, as hex."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(HASH_CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()
