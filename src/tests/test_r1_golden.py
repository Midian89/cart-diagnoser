"""Round 1, item 1: golden-case reproducibility + case-context
isolation.

Batman and Red Zone are frozen golden fixtures (golden/
golden-cases.json: hashes, acquisition metadata, versions, and the
expected content of all five surfaces). These tests prove the
canonical fingerprint does not move with processing order, prior
state, application restart (fresh process), or save/reopen -- and
that Red Zone never acquires Batman's board in any sequence.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from cartdiag import casepkg, cli, golden, importer, schema, service

ROOT = Path(__file__).resolve().parents[2]
DUMPS = ROOT / "reference-dumps"
BATMAN_DIR = Path.home() / "workspace" / "retroblaster" / "batman"
DAT = ROOT / "data" / "dat" / "Sega - Mega Drive - Genesis.dat"
SPEC = golden.load_spec()

CASES = {
    "batman": ("BatmanSG.md", SPEC["cases"]["batman"]),
    "redzone": ("RedZone.md", SPEC["cases"]["redzone"]),
}


def build_conn(path):
    conn = schema.connect(path)
    schema.create_schema(conn)
    importer.import_all(conn, DUMPS, BATMAN_DIR)
    cli.populate_catalogue(conn)
    return conn


def fingerprint(conn, key):
    file_name, _ = CASES[key]
    data = (DUMPS / file_name).read_bytes()
    fp, _result = golden.diagnose_fingerprint(conn, data, file_name,
                                              DUMPS)
    return fp


def expected(key):
    return CASES[key][1]["expected"]


@pytest.fixture()
def fresh_conn(tmp_path):
    conn = build_conn(tmp_path / "fresh.db")
    yield conn
    conn.close()


# ------------------------------------------------------------- fixtures

def test_golden_fixture_files_match_spec():
    for key, (file_name, case) in CASES.items():
        data = (DUMPS / file_name).read_bytes()
        import hashlib
        assert hashlib.sha256(data).hexdigest() == case["sha256"]
        assert len(data) == case["size"]


@pytest.mark.skipif(not DAT.exists(), reason="No-Intro DAT not present")
def test_golden_batman_matches_spec(fresh_conn):
    assert fingerprint(fresh_conn, "batman") == expected("batman")


@pytest.mark.skipif(not DAT.exists(), reason="No-Intro DAT not present")
def test_golden_redzone_matches_spec(fresh_conn):
    assert fingerprint(fresh_conn, "redzone") == expected("redzone")


# ------------------------------------------------------- order in-process

@pytest.mark.skipif(not DAT.exists(), reason="No-Intro DAT not present")
def test_reverse_processing_order_same_fingerprints(fresh_conn):
    # Red Zone FIRST, then Batman: neither fingerprint may move,
    # and Red Zone must not acquire Batman's board from the order.
    rz = fingerprint(fresh_conn, "redzone")
    bt = fingerprint(fresh_conn, "batman")
    assert rz == expected("redzone")
    assert bt == expected("batman")
    assert rz["applicability"]["state"] == "unassigned"
    assert rz["claims"]["authorized"] == []


@pytest.mark.skipif(not DAT.exists(), reason="No-Intro DAT not present")
def test_open_saved_batman_case_then_create_redzone(fresh_conn):
    # Batman's case pre-exists (seeded) and is diagnosed first;
    # creating the Red Zone case afterwards must leave both intact.
    bt = fingerprint(fresh_conn, "batman")
    rz = fingerprint(fresh_conn, "redzone")
    assert bt == expected("batman")
    assert rz == expected("redzone")
    # Batman's case still points at its established applicability.
    row = fresh_conn.execute(
        "SELECT cba.state FROM case_record cr"
        " JOIN case_board_applicability cba"
        " ON cba.id = cr.current_board_applicability_id"
        " WHERE cr.title LIKE 'Batman%'").fetchone()
    assert row[0] == "established"


# ------------------------------------------------------------ fresh process

_DRIVER = r"""
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from cartdiag import cli, golden, importer, schema
root = Path(sys.argv[2])
conn = schema.connect(Path(sys.argv[3]))
schema.create_schema(conn)
importer.import_all(conn, root / "reference-dumps",
                    Path.home() / "workspace" / "retroblaster" / "batman")
cli.populate_catalogue(conn)
data = (root / "reference-dumps" / sys.argv[4]).read_bytes()
fp, _ = golden.diagnose_fingerprint(conn, data, sys.argv[4],
                                    root / "reference-dumps")
print(json.dumps(fp, sort_keys=True))
"""


@pytest.mark.skipif(not DAT.exists(), reason="No-Intro DAT not present")
@pytest.mark.parametrize("key", ["batman", "redzone"])
def test_fresh_process_per_case(tmp_path, key):
    file_name, _ = CASES[key]
    src = ROOT / "src"
    proc = subprocess.run(
        [sys.executable, "-c", _DRIVER, str(src), str(ROOT),
         str(tmp_path / "proc.db"), file_name],
        capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, proc.stderr
    fp = json.loads(proc.stdout.strip().splitlines()[-1])
    assert fp == expected(key)


# --------------------------------------------------------- save / reopen

@pytest.mark.skipif(not DAT.exists(), reason="No-Intro DAT not present")
def test_save_close_reopen_regenerate(tmp_path):
    db = tmp_path / "save.db"
    conn = build_conn(db)
    fp1, result = golden.diagnose_fingerprint(
        conn, (DUMPS / "BatmanSG.md").read_bytes(), "BatmanSG.md",
        DUMPS)
    assert fp1 == expected("batman")
    # Save: export the case as a self-contained package and verify
    # the package end to end (hashes + row counts + stored analysis).
    pkg_dir = tmp_path / "pkg"
    manifest = casepkg.export_case(conn, result["case_id"], pkg_dir,
                                   DUMPS)
    assert manifest["dump"]["sha256"] == SPEC["cases"]["batman"]["sha256"]
    summary = casepkg.import_case_package(pkg_dir, tmp_path / "imp.db")
    assert summary["analysis_runs"] >= 1
    stored = json.loads((pkg_dir / "analysis.json").read_text())
    stored_ids = sorted(c["claim_id"] for c in stored["claims"])
    spec_ids = sorted(k[0] for k in fp1["claims"]["authorized"])
    assert stored_ids == spec_ids
    conn.close()
    # Reopen the same database file and regenerate: same fingerprint.
    conn2 = schema.connect(db)
    try:
        fp2 = fingerprint(conn2, "batman")
    finally:
        conn2.close()
    assert fp2 == fp1


# ------------------------------------------------- failure then new case

@pytest.mark.skipif(not DAT.exists(), reason="No-Intro DAT not present")
def test_failed_analysis_followed_by_new_case(fresh_conn):
    # An empty read is a failed analysis: it classifies 'empty',
    # identifies nothing, and must leave no residue that changes
    # the next case.
    result = service.diagnose_dump(
        fresh_conn, b"", file_name="empty.md", dumps_dir=DUMPS,
        rig_id="golden-rig")
    assert result["report"]["classification"] == "empty"
    assert result["report"]["identification_summary"]["status"] == \
        "unknown"
    assert fingerprint(fresh_conn, "redzone") == expected("redzone")
    assert fingerprint(fresh_conn, "batman") == expected("batman")
