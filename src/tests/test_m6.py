"""Milestone 6 tests: dataset update machinery, attribution
coverage, documentation presence, reference-dump hash honesty.
"""

import hashlib
import json
from pathlib import Path

import pytest

from cartdiag import dataset

ROOT = Path(__file__).resolve().parents[2]


def _make_source(tmp_path, name, files):
    src = tmp_path / name
    src.mkdir()
    for fname, content in files.items():
        p = src / fname
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content)
    return src


# ------------------------------------------------------------- lifecycle

def test_dataset_lifecycle_and_rollback(tmp_path):
    store = tmp_path / "store"
    src1 = _make_source(tmp_path, "s1", {"kb.txt": b"v1 knowledge"})
    pkg1 = tmp_path / "pkg1"
    dataset.build_release(src1, pkg1, "1.0.0")
    assert dataset.install_release(store, pkg1) == "1.0.0"
    assert dataset.active_version(store) == "1.0.0"

    src2 = _make_source(tmp_path, "s2", {"kb.txt": b"v2 knowledge",
                                         "extra.txt": b"new"})
    pkg2 = tmp_path / "pkg2"
    dataset.build_release(src2, pkg2, "1.1.0")
    assert dataset.install_release(store, pkg2) == "1.1.0"
    assert dataset.active_version(store) == "1.1.0"
    active_file = store / "releases" / "1.1.0" / "kb.txt"
    assert active_file.read_bytes() == b"v2 knowledge"

    assert dataset.rollback(store) == "1.0.0"
    assert dataset.active_version(store) == "1.0.0"
    # And forward again.
    assert dataset.rollback(store) == "1.1.0"


def test_failed_update_leaves_previous_active(tmp_path):
    store = tmp_path / "store"
    src1 = _make_source(tmp_path, "s1", {"kb.txt": b"good"})
    pkg1 = tmp_path / "pkg1"
    dataset.build_release(src1, pkg1, "1.0.0")
    dataset.install_release(store, pkg1)

    # A package whose payload was tampered with after building.
    src2 = _make_source(tmp_path, "s2", {"kb.txt": b"v2"})
    pkg2 = tmp_path / "pkg2"
    dataset.build_release(src2, pkg2, "2.0.0")
    (pkg2 / "kb.txt").write_bytes(b"tampered!")
    with pytest.raises(dataset.DatasetError):
        dataset.install_release(store, pkg2)
    assert dataset.active_version(store) == "1.0.0"
    assert not (store / "releases" / "2.0.0").exists()
    assert not (store / "releases" / ".staging-2.0.0").exists()

    # A package with an unsupported schema version.
    src3 = _make_source(tmp_path, "s3", {"kb.txt": b"v3"})
    pkg3 = tmp_path / "pkg3"
    dataset.build_release(src3, pkg3, "3.0.0", schema_version=999)
    with pytest.raises(dataset.DatasetError):
        dataset.install_release(store, pkg3)
    assert dataset.active_version(store) == "1.0.0"


def test_release_manifest_shape(tmp_path):
    src = _make_source(tmp_path, "s", {"a.txt": b"abc"})
    pkg = tmp_path / "pkg"
    manifest = dataset.build_release(src, pkg, "0.1.0")
    assert manifest["signature"] is None  # deferred by design
    assert manifest["files"][0]["sha256"] == \
        hashlib.sha256(b"abc").hexdigest()
    on_disk = json.loads((pkg / "manifest.json").read_text())
    assert on_disk["version"] == "0.1.0"


# ------------------------------------------------------- docs + honesty

def test_docs_exist():
    for name in ("README.md", "USER_GUIDE.md", "CONTRIBUTOR_GUIDE.md",
                 "ATTRIBUTION.md", "FINISH_LINE_REPORT.md"):
        assert (ROOT / name).exists(), name


def test_attribution_covers_every_source():
    text = (ROOT / "ATTRIBUTION.md").read_text()
    for needle in ("RetroShock", "N64brew", "Gekkio",
                   "jojolebarjos", "ConsoleArtisan", "No-Intro",
                   "MAME", "RetroStage", "Community repair knowledge",
                   "Import-only"):
        assert needle in text, needle


def test_reference_dump_hashes_in_readme_are_true():
    readme = (ROOT / "reference-dumps" / "README.md").read_text()
    for fname in ("BatmanSG.md", "Sonic2SG.md", "MysteryGame.z64"):
        raw = (ROOT / "reference-dumps" / fname).read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        assert digest in readme, fname
        assert str(len(raw)) in readme.replace(",", "")
