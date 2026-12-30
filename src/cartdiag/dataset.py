"""Milestone 6: dataset update machinery.

Dataset releases are immutable directories with a hash manifest.
A dataset store looks like:

    <store>/
      releases/<version>/manifest.json + payload files
      active.json          {"version": ..., "previous": ...}

Rules (round-3 design):
- A release is validated completely (manifest parses, every file's
  hash and size match, schema version is compatible) BEFORE
  anything changes.
- Activation is an atomic pointer switch (write temp file, then
  os.replace): a failed or interrupted update leaves the previous
  release active. Never update an active dataset in place.
- Rollback re-points at the previous release, which is retained.
- Import is from a local folder (offline-first); there is no
  network requirement anywhere in this module.
- The manifest reserves a signature field, NULL: cryptographic
  signing is deferred by design until public distribution.
"""

import hashlib
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

from . import schema

SUPPORTED_SCHEMA_VERSIONS = {schema.SCHEMA_VERSION}


class DatasetError(ValueError):
    pass


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def build_release(source_dir, out_dir, version, schema_version=None):
    """Package the files under source_dir as a release directory
    with a hash manifest. Returns the manifest dict."""
    source_dir = Path(source_dir)
    out_dir = Path(out_dir)
    if out_dir.exists():
        raise DatasetError(f"release directory already exists: "
                           f"{out_dir}")
    files = []
    for path in sorted(source_dir.rglob("*")):
        if path.is_file():
            files.append({
                "path": str(path.relative_to(source_dir)),
                "sha256": _sha256(path),
                "size_bytes": path.stat().st_size,
            })
    manifest = {
        "format": "cartdiag-dataset-release",
        "version": version,
        "schema_version": schema_version
        if schema_version is not None else schema.SCHEMA_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "files": files,
        "signature": None,  # deferred by design (round 4)
    }
    out_dir.mkdir(parents=True)
    for entry in files:
        dest = out_dir / entry["path"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source_dir / entry["path"], dest)
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n")
    return manifest


def validate_release(package_dir):
    """Validate a release package end to end. Returns the manifest
    or raises DatasetError. Changes nothing."""
    package_dir = Path(package_dir)
    manifest_path = package_dir / "manifest.json"
    if not manifest_path.exists():
        raise DatasetError("package has no manifest.json")
    try:
        manifest = json.loads(manifest_path.read_text())
    except json.JSONDecodeError as exc:
        raise DatasetError(f"manifest is not valid JSON: {exc}")
    if manifest.get("format") != "cartdiag-dataset-release":
        raise DatasetError("not a cartdiag dataset release package")
    if manifest.get("schema_version") not in \
            SUPPORTED_SCHEMA_VERSIONS:
        raise DatasetError(
            f"schema version {manifest.get('schema_version')} is "
            f"not supported by this build "
            f"({sorted(SUPPORTED_SCHEMA_VERSIONS)})")
    for entry in manifest.get("files", []):
        path = package_dir / entry["path"]
        if not path.exists():
            raise DatasetError(f"missing file: {entry['path']}")
        if path.stat().st_size != entry["size_bytes"]:
            raise DatasetError(
                f"size mismatch for {entry['path']}: manifest "
                f"{entry['size_bytes']}, actual "
                f"{path.stat().st_size}")
        if _sha256(path) != entry["sha256"]:
            raise DatasetError(f"hash mismatch for {entry['path']}")
    return manifest


def _pointer_path(store_root):
    return Path(store_root) / "active.json"


def active_version(store_root):
    pointer = _pointer_path(store_root)
    if not pointer.exists():
        return None
    return json.loads(pointer.read_text()).get("version")


def _switch_pointer(store_root, version, previous):
    pointer = _pointer_path(store_root)
    tmp = pointer.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(
        {"version": version, "previous": previous}, indent=2) + "\n")
    os.replace(tmp, pointer)  # atomic on the same filesystem


def install_release(store_root, package_dir):
    """Validate a release package (e.g. imported from a local
    folder/USB), copy it into the store, and atomically activate
    it. On ANY failure the previously active release stays active.
    Returns the installed version."""
    store_root = Path(store_root)
    manifest = validate_release(package_dir)  # raises before changes
    version = manifest["version"]
    dest = store_root / "releases" / version
    if dest.exists():
        raise DatasetError(f"release {version} already installed")
    staging = store_root / "releases" / f".staging-{version}"
    if staging.exists():
        shutil.rmtree(staging)
    staging.parent.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copytree(package_dir, staging)
        validate_release(staging)  # re-validate the copy itself
        os.replace(staging, dest)
    except Exception:
        if staging.exists():
            shutil.rmtree(staging)
        raise
    previous = active_version(store_root)
    _switch_pointer(store_root, version, previous)
    return version


def rollback(store_root):
    """Re-activate the previous release. Returns the version now
    active, or None when there is nothing to roll back to."""
    pointer = _pointer_path(store_root)
    if not pointer.exists():
        return None
    data = json.loads(pointer.read_text())
    previous = data.get("previous")
    if previous is None:
        return None
    if not (Path(store_root) / "releases" / previous).exists():
        raise DatasetError(
            f"previous release {previous} is missing from the store")
    _switch_pointer(store_root, previous, data.get("version"))
    return previous
