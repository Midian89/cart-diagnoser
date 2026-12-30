"""Round 3, item 7 (locally testable parts): release identity.

The release manifest is generated from cartdiag.releaseinfo, so
what the manifest states is what the code is: app version, engine
version, schema version, dataset release + DAT hash. The exe
fingerprint helper is exact.
"""

import hashlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DUMPS = ROOT / "reference-dumps"

import cartdiag  # noqa: E402
from cartdiag import cli, engine, releaseinfo, schema  # noqa: E402


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    db = tmp_path_factory.mktemp("r3rel") / "t.db"
    c = cli.ensure_db(db)
    cli.populate_catalogue(c)
    return c


def test_build_info_matches_code(conn):
    info = releaseinfo.build_info(conn)
    assert info["app_version"] == cartdiag.__version__ == "3.4.0"  # Phase A release, 2026-12-29
    assert info["engine_version"] == engine.ENGINE_VERSION
    assert info["schema_version"] == schema.SCHEMA_VERSION
    assert info["dataset_release"] == "no-intro-genesis-2026.11.14"
    assert info["dataset_dat_sha256"]
    assert len(info["dataset_dat_sha256"]) == 64


def test_build_info_without_dataset():
    info = releaseinfo.build_info(None)
    assert info["dataset_release"] is None
    assert info["app_version"] == "3.4.0"  # Phase A release, 2026-12-29


def test_exe_fingerprint(tmp_path):
    blob = tmp_path / "fake.exe"
    blob.write_bytes(b"MZ" + b"\x00" * 100)
    fp = releaseinfo.exe_fingerprint(blob)
    assert fp["size_bytes"] == 102
    assert fp["sha256"] == hashlib.sha256(b"MZ" + b"\x00" * 100).hexdigest()
