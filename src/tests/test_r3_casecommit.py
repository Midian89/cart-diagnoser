"""Round 3, item 5: transactional case commit + recovery.

Builds one real diagnosed case (Batman, via cli.ensure_db +
service.diagnose_dump on reference-dumps/BatmanSG.md, following
test_r1_golden.py / test_m3.py) and exercises commit_case against
per-test stores: happy path, failure injection at every stage,
staging quarantine, re-commit replacement, and reopening the
committed package fresh (in-process and in a subprocess).
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from cartdiag import casecommit, casepkg, cli, schema, service

ROOT = Path(__file__).resolve().parents[2]
DUMPS = ROOT / "reference-dumps"
SRC = ROOT / "src"


@pytest.fixture(scope="module")
def diagnosed(tmp_path_factory):
    db_path = tmp_path_factory.mktemp("r3db") / "cartdiag.db"
    conn = cli.ensure_db(db_path)
    data = (DUMPS / "BatmanSG.md").read_bytes()
    result = service.diagnose_dump(
        conn, data, file_name="BatmanSG.md", dumps_dir=DUMPS)
    yield conn, result["case_id"]
    conn.close()


def _commit(diagnosed, store, **kwargs):
    conn, case_id = diagnosed
    return casecommit.commit_case(conn, case_id, store, DUMPS,
                                  **kwargs)


def _index_bytes(store):
    path = Path(store) / "index.json"
    return path.read_bytes() if path.exists() else None


def _staging_entries(store):
    staging = Path(store) / ".staging"
    if not staging.is_dir():
        return []
    return sorted(p.name for p in staging.iterdir())


# ------------------------------------------------------------ happy path

def test_commit_happy_path(diagnosed, tmp_path):
    _conn, case_id = diagnosed
    store = tmp_path / "store"
    result = _commit(diagnosed, store)
    assert result["status"] == "committed"
    assert result["case_id"] == case_id

    pkg_dir = Path(result["package_dir"])
    assert pkg_dir == store / f"case-{case_id}"
    assert casecommit.committed_package_dir(store, case_id) == pkg_dir

    check = casecommit.verify_package(pkg_dir)
    assert check["ok"] is True
    assert check["integrity"] == "ok"
    assert check["fk_violations"] == 0
    for name in ("case.sqlite", "manifest.json", "dump.bin"):
        assert name in check["files"]

    entry = result["index_entry"]
    assert entry["case_id"] == case_id
    assert entry["package"] == f"case-{case_id}"
    assert entry["title"]
    assert entry["committed_at"]
    raw = (DUMPS / "BatmanSG.md").read_bytes()
    import hashlib
    assert entry["dump_sha256"] == hashlib.sha256(raw).hexdigest()
    assert entry["dump_size"] == len(raw)

    index = json.loads((store / "index.json").read_text())
    assert index["format"] == "cartdiag-case-store"
    assert index["cases"][str(case_id)] == entry

    committed = casecommit.list_committed(store)
    assert [e["case_id"] for e in committed] == [case_id]
    assert committed[0]["package"] == f"case-{case_id}"
    # A clean commit leaves no staging behind.
    assert _staging_entries(store) == []


def test_list_committed_missing_and_corrupt_index(tmp_path):
    assert casecommit.list_committed(tmp_path / "nope") == []
    store = tmp_path / "store"
    store.mkdir()
    (store / "index.json").write_text("{not json")
    assert casecommit.list_committed(store) == []
    assert casecommit.committed_package_dir(store, 99) is None


# ------------------------------------------------------ failure injection

@pytest.mark.parametrize("stage", ["export", "validate", "move",
                                   "index"])
def test_failure_at_each_stage_preserves_previous(diagnosed,
                                                  tmp_path, stage):
    _conn, case_id = diagnosed
    store = tmp_path / "store"
    first = _commit(diagnosed, store)
    pkg_dir = Path(first["package_dir"])
    before_index = _index_bytes(store)
    before_manifest = (pkg_dir / "manifest.json").read_bytes()

    with pytest.raises(casecommit.CaseCommitError) as excinfo:
        _commit(diagnosed, store, fail_at=stage)
    assert excinfo.value.stage == stage
    assert excinfo.value.case_id == case_id

    # Previous committed package still readable, index unchanged.
    assert _index_bytes(store) == before_index
    assert (pkg_dir / "manifest.json").read_bytes() == before_manifest
    check = casecommit.verify_package(pkg_dir)
    assert check["ok"] is True and check["fk_violations"] == 0
    assert [e["case_id"] for e in casecommit.list_committed(store)] \
        == [case_id]
    # The failed attempt's staging dir is left behind.
    assert _staging_entries(store), stage


def test_failure_with_no_previous_commit(diagnosed, tmp_path):
    _conn, case_id = diagnosed
    store = tmp_path / "store"
    with pytest.raises(casecommit.CaseCommitError) as excinfo:
        _commit(diagnosed, store, fail_at="validate")
    assert excinfo.value.stage == "validate"
    assert casecommit.list_committed(store) == []
    assert casecommit.committed_package_dir(store, case_id) is None
    assert _staging_entries(store)


def test_validate_stage_catches_corrupted_staged_dump(diagnosed,
                                                      tmp_path,
                                                      monkeypatch):
    # Corrupt dump.bin after a real export: validation (not the
    # fail_at hook) must refuse the commit at the validate stage.
    real_export = casepkg.export_case

    def corrupting_export(conn, case_id, out_dir, dumps_dir):
        manifest = real_export(conn, case_id, out_dir, dumps_dir)
        dump = Path(out_dir) / "dump.bin"
        data = bytearray(dump.read_bytes())
        data[0] ^= 0xFF
        dump.write_bytes(bytes(data))
        return manifest

    monkeypatch.setattr(casepkg, "export_case", corrupting_export)
    store = tmp_path / "store"
    with pytest.raises(casecommit.CaseCommitError) as excinfo:
        _commit(diagnosed, store)
    assert excinfo.value.stage == "validate"
    assert casecommit.list_committed(store) == []
    assert _staging_entries(store)


def test_unknown_case_fails_at_export(diagnosed, tmp_path):
    conn, _case_id = diagnosed
    with pytest.raises(casecommit.CaseCommitError) as excinfo:
        casecommit.commit_case(conn, 999999, tmp_path / "store",
                               DUMPS)
    assert excinfo.value.stage == "export"
    assert excinfo.value.case_id == 999999


# ------------------------------------------------------------- quarantine

def test_quarantine_staging_spares_committed(diagnosed, tmp_path):
    _conn, case_id = diagnosed
    store = tmp_path / "store"
    result = _commit(diagnosed, store)
    pkg_dir = Path(result["package_dir"])
    before_index = _index_bytes(store)
    with pytest.raises(casecommit.CaseCommitError):
        _commit(diagnosed, store, fail_at="export")
    left = _staging_entries(store)
    assert left

    moved = casecommit.quarantine_staging(store)
    assert sorted(moved) == left
    assert _staging_entries(store) == []
    for name in moved:
        assert (store / "quarantine" / name).is_dir()
    # Committed package + index untouched.
    assert _index_bytes(store) == before_index
    assert casecommit.verify_package(pkg_dir)["ok"] is True
    # Quarantining again is a no-op.
    assert casecommit.quarantine_staging(store) == []


# --------------------------------------------------------------- re-commit

def test_recommit_replaces_old_package(diagnosed, tmp_path):
    _conn, case_id = diagnosed
    store = tmp_path / "store"
    first = _commit(diagnosed, store)
    marker = Path(first["package_dir"]) / "STALE_MARKER.txt"
    marker.write_text("from the first commit")
    second = _commit(diagnosed, store)
    pkg_dir = Path(second["package_dir"])
    assert pkg_dir == Path(first["package_dir"])
    assert not marker.exists()  # old package fully replaced
    assert casecommit.verify_package(pkg_dir)["ok"] is True
    assert [e["case_id"] for e in casecommit.list_committed(store)] \
        == [case_id]
    # No superseded leftovers once the new commit is in place.
    superseded = store / ".superseded"
    if superseded.is_dir():
        assert list(superseded.iterdir()) == []


# ----------------------------------------------------------------- reopen

def test_committed_package_reopens_via_import(diagnosed, tmp_path):
    _conn, case_id = diagnosed
    store = tmp_path / "store"
    _commit(diagnosed, store)
    pkg_dir = casecommit.committed_package_dir(store, case_id)
    assert pkg_dir is not None
    summary = casepkg.import_case_package(
        pkg_dir, tmp_path / "fresh" / "reimported.db")
    assert summary["case_id"] == case_id
    assert summary["tables"]["case_record"] == 1
    assert summary["dump"]["size_bytes"] == 524288


_SUBPROCESS_CHECK = r"""
import json, sqlite3, sys
conn = sqlite3.connect(sys.argv[1])
integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
fk = conn.execute("PRAGMA foreign_key_check").fetchall()
print(json.dumps({"integrity": integrity, "fk_violations": len(fk)}))
"""


def test_committed_package_fresh_subprocess(diagnosed, tmp_path):
    _conn, case_id = diagnosed
    store = tmp_path / "store"
    _commit(diagnosed, store)
    pkg_dir = casecommit.committed_package_dir(store, case_id)
    proc = subprocess.run(
        [sys.executable, "-c", _SUBPROCESS_CHECK,
         str(pkg_dir / "case.sqlite")],
        capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout.strip().splitlines()[-1])
    assert result == {"integrity": "ok", "fk_violations": 0}
    # And the package DB opens cleanly through schema.connect here.
    conn = schema.connect(pkg_dir / "case.sqlite")
    try:
        assert conn.execute(
            "PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        conn.close()
