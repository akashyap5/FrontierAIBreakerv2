"""Cloudflare R2 as a content-addressed store for run data: each distinct file once, compressed, plus folder manifests.

Layout in the bucket:
  blobs/<sha256>.zst              one object per distinct file content, zstd-compressed
  manifests/<folder path>.json    {"folder", "pushed_at", "files": {path in the folder: entry}}, where an entry is
                                  {"sha256", "size_bytes", "is_executable"} for a file or {"symlink": target}
  verified/<folder path>.json     {"machine", "verified_at", "files_digest"}: the folder was downloaded back and matched
  summaries/<run id>.json         what the run list shows of one run, written last (orchestrator/run_summary.py)
  reviews/...                     the expert review list and requests to add to it (orchestrator/review_sync.py)
  backups/<file name>             whole files kept as they are (a git bundle, a database snapshot)
A manifest also names the "machine" that pushed it, so that two machines cannot replace each other's folder.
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
VERIFIED_PREFIX = "verified/"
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
        return zstandard.ZstdDecompressor().decompress(self.get_compressed_blob(sha256))

    def get_compressed_blob(self, sha256):
        """The stored (zstd) bytes of a file; raises if what they hold does not hash back to it."""
        compressed = self.get_bytes(blob_key(sha256))
        if hashlib.sha256(zstandard.ZstdDecompressor().decompress(compressed)).hexdigest() != sha256:
            raise RunStoreSyncError(f"blob {sha256} came back with different content")
        return compressed

    # ---- manifests -----------------------------------------------------------------------------------------
    def put_manifest(self, manifest):
        """Upload one folder's manifest."""
        self.put_json(manifest_key(manifest["folder"]), manifest)

    def get_manifest(self, folder):
        """The folder's manifest, or None when it was never pushed."""
        return self.get_json(manifest_key(folder))

    def list_manifest_folders(self):
        """Every folder with a manifest in the bucket."""
        return sorted(key[len(MANIFEST_PREFIX):-len(MANIFEST_SUFFIX)] for key in self.list_keys(MANIFEST_PREFIX))

    # ---- verified marks ------------------------------------------------------------------------------------
    def put_verified_mark(self, folder, mark):
        """Note that a folder was downloaded back and matched."""
        self.put_json(verified_key(folder), mark)

    def get_verified_mark(self, folder):
        """The folder's mark, or None when it was not checked since its last push."""
        return self.get_json(verified_key(folder))

    def list_verified_folders(self):
        """Every folder with a verified mark."""
        return sorted(key[len(VERIFIED_PREFIX):-len(MANIFEST_SUFFIX)] for key in self.list_keys(VERIFIED_PREFIX))

    # ---- JSON documents ------------------------------------------------------------------------------------
    def put_json(self, key, value):
        """Store one JSON document."""
        self.client.put_object(Bucket=self.bucket, Key=key, Body=json.dumps(value, indent=1, sort_keys=True).encode())

    def get_json(self, key):
        """One JSON document, or None when there is none under this key."""
        try:
            return json.loads(self.get_bytes(key))
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") in NOT_FOUND_CODES:
                return None
            raise

    def get_bytes(self, key):
        """One object's bytes."""
        return self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def delete_key(self, key):
        """Remove one object (a mark or a request; never a blob)."""
        self.client.delete_object(Bucket=self.bucket, Key=key)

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
        return [item["Key"] for item in self.list_objects(prefix)]

    def list_versions(self, prefix):
        """{object key: a tag that changes whenever the object does} under a prefix."""
        return {item["Key"]: item["ETag"] for item in self.list_objects(prefix)}

    def stored_bytes(self, prefix):
        """How much the objects under a prefix take up."""
        return sum(item["Size"] for item in self.list_objects(prefix))

    def list_objects(self, prefix):
        """R2's listing entry of every object under a prefix."""
        entries = []
        for page in self.client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=prefix):
            entries.extend(page.get("Contents", []))
        return entries


def blob_key(sha256):
    """The object key of one blob."""
    return BLOB_PREFIX + sha256 + BLOB_SUFFIX


def manifest_key(folder):
    """The object key of one folder's manifest."""
    return MANIFEST_PREFIX + folder + MANIFEST_SUFFIX


def verified_key(folder):
    """The object key of one folder's verified mark."""
    return VERIFIED_PREFIX + folder + MANIFEST_SUFFIX


def files_digest(manifest):
    """A hash of a manifest's file list: which version of the folder a verified mark is about."""
    return hashlib.sha256(json.dumps(manifest["files"], sort_keys=True).encode()).hexdigest()


def hash_file(path):
    """The SHA-256 of a file's bytes, as hex."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(HASH_CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()
