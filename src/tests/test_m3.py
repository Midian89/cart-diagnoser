"""Milestone 3 tests: knowledge base seeding, case packages,
promotion path, DAT import.

Grades asserted here are the honest grades of the seed material:
the Batman observation is E3 (instrumented, control-backed), its
hypothesis E2 (argued, unmeasured), the bench procedure E2 (not yet
executed), community via-corrosion E1, and the toothpick technique
E1 and explicitly NOT endorsed.
"""

import hashlib
import json
from pathlib import Path

import pytest

from cartdiag import casepkg, datimport, importer, knowledge, schema

ROOT = Path(__file__).resolve().parents[2]
DUMPS = ROOT / "reference-dumps"
BATMAN_DIR = Path.home() / "workspace" / "retroblaster" / "batman"


@pytest.fixture(scope="module")
def db_path(tmp_path_factory):
    path = tmp_path_factory.mktemp("db3") / "cartdiag.db"
    conn = schema.connect(path)
    schema.create_schema(conn)
    importer.import_all(conn, DUMPS, BATMAN_DIR)
    knowledge.seed_knowledge(conn)
    conn.close()
    return path


@pytest.fixture()
def conn(db_path):
    c = schema.connect(db_path)
    yield c
    c.close()


def _one(conn, sql, args=()):
    return conn.execute(sql, args).fetchone()


# ------------------------------------------------------------------- KB seed

def test_kb_seed_counts(conn):
    assert _one(conn, "SELECT COUNT(*) FROM fault_observation")[0] == 7
    assert _one(conn, "SELECT COUNT(*) FROM fault_hypothesis")[0] == 8
    # Batman bench protocol + via inspection procedure + toothpick
    assert _one(conn, "SELECT COUNT(*) FROM repair_procedure")[0] == 3
    assert _one(conn, "SELECT COUNT(*) FROM counterexample")[0] >= 1


def test_kb_seed_idempotent(conn):
    counts = knowledge.seed_knowledge(conn)
    assert all(v == 0 for v in counts.values())
    assert _one(conn, "SELECT COUNT(*) FROM fault_observation")[0] == 7


def test_every_kb_record_has_source_and_scope(conn):
    for table, kind in (("fault_observation", "observation"),
                        ("fault_hypothesis", "hypothesis"),
                        ("repair_procedure", "procedure")):
        orphans = _one(
            conn,
            f"SELECT COUNT(*) FROM {table} t WHERE t.source_id IS NULL"
            f" OR NOT EXISTS (SELECT 1 FROM knowledge_applicability a"
            f" WHERE a.subject_kind = ? AND a.subject_id = t.id)",
            (kind,))[0]
        assert orphans == 0, table


def test_batman_records_grades_and_scope(conn):
    obs = conn.execute(
        "SELECT * FROM fault_observation WHERE title LIKE"
        " 'Eleven lines held%'").fetchone()
    assert obs["evidence_grade"] == "E3"
    hyp = conn.execute(
        "SELECT * FROM fault_hypothesis WHERE title LIKE"
        " 'Common conductive fault%'").fetchone()
    assert hyp["evidence_grade"] == "E2"
    proc = conn.execute(
        "SELECT * FROM repair_procedure WHERE title LIKE"
        " 'Bench protocol: eleven-line%'").fetchone()
    assert proc["evidence_grade"] == "E2"
    steps = _one(conn,
                 "SELECT COUNT(*) FROM procedure_step"
                 " WHERE procedure_id = ?", (proc["id"],))[0]
    assert steps == 8
    for rec_id, kind in ((obs["id"], "observation"),
                         (hyp["id"], "hypothesis"),
                         (proc["id"], "procedure")):
        scope = conn.execute(
            "SELECT scope, board_revision_id FROM knowledge_applicability"
            " WHERE subject_kind = ? AND subject_id = ?",
            (kind, rec_id)).fetchone()
        assert scope["scope"] == "exact_revision"
        assert scope["board_revision_id"] is not None


def test_rom_internal_hypothesis_has_counterexample(conn):
    hyp = conn.execute(
        "SELECT * FROM fault_hypothesis WHERE title LIKE"
        " 'Internal ROM failure%'").fetchone()
    assert hyp["evidence_grade"] == "E1"
    cx = conn.execute(
        "SELECT * FROM counterexample WHERE subject_kind ="
        " 'hypothesis' AND subject_id = ?", (hyp["id"],)).fetchall()
    assert len(cx) == 1
    assert "inputs to the ROM" in cx[0]["description"]


def test_pattern_table_platform_general(conn):
    rows = conn.execute(
        "SELECT title, evidence_grade FROM fault_observation"
        " WHERE title LIKE 'Dump pattern:%'").fetchall()
    assert len(rows) == 5
    grades = {r["title"]: r["evidence_grade"] for r in rows}
    assert grades["Dump pattern: every byte is the low nibble of"
                  " the true byte (all values <= 0x0F)"] == "E3"
    assert grades["Dump pattern: all bytes FF"] == "E2"
    for r in rows:
        scope = conn.execute(
            "SELECT scope FROM knowledge_applicability WHERE subject_kind ="
            " 'observation' AND subject_id = (SELECT id FROM"
            " fault_observation WHERE title = ?)",
            (r["title"],)).fetchone()
        assert scope["scope"] == "platform"


def test_toothpick_recorded_not_endorsed(conn):
    tp = conn.execute(
        "SELECT * FROM repair_procedure WHERE title LIKE"
        " 'Toothpick%'").fetchone()
    assert tp is not None
    assert tp["evidence_grade"] == "E1"
    assert "NOT endorsed" in tp["title"]
    assert "NOT an endorsed procedure" in tp["description"]
    # The endorsed via procedure is inspection + continuity, E2.
    via = conn.execute(
        "SELECT * FROM repair_procedure WHERE title LIKE"
        " 'Suspect via:%'").fetchone()
    assert via["evidence_grade"] == "E2"
    steps = conn.execute(
        "SELECT instruction FROM procedure_step WHERE procedure_id"
        " = ? ORDER BY step_order", (via["id"],)).fetchall()
    assert any("Continuity" in s["instruction"] for s in steps)
    via_obs = conn.execute(
        "SELECT * FROM fault_observation WHERE title LIKE"
        " 'Via corrosion reported%'").fetchone()
    assert via_obs["evidence_grade"] == "E1"


# ------------------------------------------------------------ case packages

def test_case_package_round_trip(conn, tmp_path):
    case_id = _one(
        conn, "SELECT id FROM case_record WHERE title LIKE"
        " 'Batman%'")[0]
    conn.execute(
        "INSERT INTO analysis_run (case_id, acquisition_id,"
        " engine_version, dataset_version, result_json) VALUES"
        " (?, NULL, 'test', 'm3', ?)",
        (case_id, json.dumps({"verdict": "test"})))
    conn.commit()
    pkg_dir = tmp_path / "batman-case"
    manifest = casepkg.export_case(conn, case_id, pkg_dir, DUMPS)
    assert manifest["dump"]["size_bytes"] == 524288
    raw = (DUMPS / "BatmanSG.md").read_bytes()
    assert manifest["dump"]["sha256"] == hashlib.sha256(raw).hexdigest()
    assert (pkg_dir / "dump.bin").read_bytes() == raw
    assert (pkg_dir / "analysis.json").exists()

    dest = tmp_path / "reimported.db"
    summary = casepkg.import_case_package(pkg_dir, dest)
    assert summary["title"] == manifest["title"]
    assert summary["analysis_runs"] >= 1
    assert summary["tables"]["case_record"] == 1


def test_case_package_tamper_detected(conn, tmp_path):
    case_id = _one(
        conn, "SELECT id FROM case_record WHERE title LIKE"
        " 'Batman%'")[0]
    pkg_dir = tmp_path / "tampered"
    casepkg.export_case(conn, case_id, pkg_dir, DUMPS)
    dump = pkg_dir / "dump.bin"
    data = bytearray(dump.read_bytes())
    data[0] ^= 0xFF
    dump.write_bytes(bytes(data))
    with pytest.raises(ValueError):
        casepkg.import_case_package(pkg_dir, tmp_path / "x.db")


# --------------------------------------------------------------- promotion

def test_promotion_path_enforces_review(conn):
    case_id = _one(
        conn, "SELECT id FROM case_record WHERE title LIKE"
        " 'Batman%'")[0]
    cand = casepkg.draft_candidate(
        conn, case_id, "observation",
        "Bench finding placeholder for the promotion test.")
    # A draft cannot be reviewed directly.
    with pytest.raises(ValueError):
        casepkg.review_candidate(
            conn, cand, accept=True, scope="platform")
    casepkg.submit_candidate(conn, cand)
    genesis_id = _one(
        conn, "SELECT id FROM platform WHERE name ="
        " 'Sega Genesis'")[0]
    before = _one(conn, "SELECT COUNT(*) FROM fault_observation")[0]
    rec_id = casepkg.review_candidate(
        conn, cand, accept=True, scope="platform",
        platform_id=genesis_id, grade="E1")
    assert rec_id is not None
    assert _one(conn, "SELECT COUNT(*) FROM fault_observation")[0] \
        == before + 1
    rec = conn.execute(
        "SELECT * FROM fault_observation WHERE id = ?",
        (rec_id,)).fetchone()
    assert rec["evidence_grade"] == "E1"
    src = conn.execute(
        "SELECT source_type, title FROM source WHERE id = ?",
        (rec["source_id"],)).fetchone()
    assert src["source_type"] == "case"
    status = _one(
        conn, "SELECT status FROM case_evidence_candidate"
        " WHERE id = ?", (cand,))[0]
    assert status == "accepted"


def test_promotion_rejection_creates_nothing(conn):
    case_id = _one(
        conn, "SELECT id FROM case_record WHERE title LIKE"
        " 'Batman%'")[0]
    cand = casepkg.draft_candidate(
        conn, case_id, "hypothesis", "A claim that will be rejected.")
    casepkg.submit_candidate(conn, cand)
    before = _one(conn, "SELECT COUNT(*) FROM fault_hypothesis")[0]
    result = casepkg.review_candidate(
        conn, cand, accept=False, scope="platform")
    assert result is None
    assert _one(conn, "SELECT COUNT(*) FROM fault_hypothesis")[0] \
        == before


# --------------------------------------------------------------- DAT import

CLR_DAT = """clrmamepro (
    name "Test DAT"
    description "Test DAT"
)
game (
    name "Example Game (USA)"
    description "Example Game (USA)"
    rom ( name "Example Game (USA).md" size 524288 crc deadbeef md5 0123456789abcdef0123456789abcdef sha1 0123456789abcdef0123456789abcdef01234567 )
)
game (
    name "Second Game (Europe)"
    description "Second Game (Europe)"
    rom ( name "Second Game (Europe).md" size 262144 crc 1234abcd sha1 89abcdef0123456789abcdef0123456789abcdef )
)
"""

XML_DAT = """<?xml version="1.0"?>
<datafile>
  <game name="XML Game (Japan)">
    <description>XML Game (Japan)</description>
    <rom name="XML Game (Japan).md" size="131072" crc="cafebabe" sha1="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"/>
  </game>
</datafile>
"""


def test_dat_import_clrmamepro(conn, tmp_path):
    dat = tmp_path / "test.dat"
    dat.write_text(CLR_DAT)
    stats = datimport.import_dat(conn, dat, "Sega Genesis")
    assert stats == {"games": 2, "roms": 2, "skipped": 0}
    fp = conn.execute(
        "SELECT * FROM rom_fingerprint WHERE sha256 ="
        " '0123456789abcdef0123456789abcdef01234567'").fetchone()
    assert fp["algorithm"] == "sha1"
    assert fp["size_bytes"] == 524288
    assert fp["role"] == "reference_fixture"
    # Idempotent re-import.
    stats2 = datimport.import_dat(conn, dat, "Sega Genesis")
    assert stats2["roms"] == 0 and stats2["skipped"] == 2


def test_dat_import_xml(conn, tmp_path):
    dat = tmp_path / "test.xml"
    dat.write_text(XML_DAT)
    stats = datimport.import_dat(conn, dat, "Sega Genesis")
    assert stats["games"] == 1 and stats["roms"] == 1
    fp = conn.execute(
        "SELECT * FROM rom_fingerprint WHERE sha256 ="
        " 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'").fetchone()
    assert fp is not None and fp["size_bytes"] == 131072


def test_shipped_dataset_contains_no_dat_data(conn):
    # The seed dataset manifest still covers only the three staged
    # dumps; DAT references are user-imported, never shipped.
    row = conn.execute(
        "SELECT manifest_json FROM dataset_release WHERE version ="
        " 'm1-seed-1'").fetchone()
    manifest = json.loads(row["manifest_json"])
    assert {f["path"] for f in manifest["files"]} == {
        "BatmanSG.md", "Sonic2SG.md", "MysteryGame.z64"}
