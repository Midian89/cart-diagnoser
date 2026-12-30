"""Milestone 2.4 tests: schema v2 migration, board applicability
resolver, claim authorization (G9), rig-tagged control reads, the
No-Intro catalogue + partial-ID ranking, and the five-surface Red
Zone negative regression (the release gate)."""

import json
from pathlib import Path

import pytest

from cartdiag import (applicability, authorize, cli, engine, hypotheses,
                      importer, report, schema, service)

ROOT = Path(__file__).resolve().parents[2]
DUMPS = ROOT / "reference-dumps"
BATMAN_DIR = Path.home() / "workspace" / "retroblaster" / "batman"
DAT = ROOT / "data" / "dat" / "Sega - Mega Drive - Genesis.dat"

DEAD_PINS = {22, 23, 24, 25, 26, 27, 28, 29, 32, 34, 35}


@pytest.fixture(scope="module")
def db_path(tmp_path_factory):
    path = tmp_path_factory.mktemp("m24") / "cartdiag.db"
    conn = schema.connect(path)
    schema.create_schema(conn)
    importer.import_all(conn, DUMPS, BATMAN_DIR)
    conn.close()
    return path


@pytest.fixture()
def conn(db_path):
    c = schema.connect(db_path)
    yield c
    c.close()


@pytest.fixture(scope="module")
def redzone():
    return (DUMPS / "RedZone.md").read_bytes()


@pytest.fixture(scope="module")
def batman():
    return (DUMPS / "BatmanSG.md").read_bytes()


# ------------------------------------------------------------- schema v2

def test_schema_v2_shape(tmp_path):
    conn = schema.connect(tmp_path / "fresh.db")
    schema.create_schema(conn)
    assert schema.schema_version(conn) == 2
    tables = schema.table_names(conn)
    assert "knowledge_applicability" in tables
    assert "applicability" not in tables
    assert "case_board_applicability" in tables
    assert "claim_authorization" in tables
    acq_cols = {r[1] for r in conn.execute("PRAGMA table_info(acquisition)")}
    assert "rig_id" in acq_cols
    case_cols = {r[1] for r in conn.execute("PRAGMA table_info(case_record)")}
    assert "current_board_applicability_id" in case_cols
    conn.close()


_V1_DDL = """
CREATE TABLE schema_info (id INTEGER PRIMARY KEY CHECK (id = 1),
    schema_version INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')));
INSERT INTO schema_info (id, schema_version) VALUES (1, 1);
CREATE TABLE dataset_migration (id INTEGER PRIMARY KEY,
    from_version INTEGER, to_version INTEGER NOT NULL,
    applied_on TEXT NOT NULL DEFAULT (datetime('now')),
    description TEXT);
CREATE TABLE applicability (id INTEGER PRIMARY KEY,
    subject_kind TEXT NOT NULL, subject_id INTEGER NOT NULL,
    scope TEXT NOT NULL, platform_id INTEGER, board_model_id INTEGER,
    board_revision_id INTEGER, component_id INTEGER,
    game_variant_id INTEGER, notes TEXT);
INSERT INTO applicability (subject_kind, subject_id, scope)
    VALUES ('procedure', 1, 'platform');
CREATE TABLE case_record (id INTEGER PRIMARY KEY, title TEXT NOT NULL,
    platform_id INTEGER, board_revision_id INTEGER,
    game_variant_id INTEGER, status TEXT NOT NULL DEFAULT 'open',
    opened_on TEXT, summary TEXT);
CREATE TABLE acquisition (id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL, method TEXT, file_name TEXT,
    size_bytes INTEGER, sha256 TEXT, notes TEXT);
"""


def test_migration_v1_to_v2(tmp_path):
    conn = schema.connect(tmp_path / "v1.db")
    conn.executescript(_V1_DDL)
    conn.commit()
    assert schema.schema_version(conn) == 1
    assert schema.migrate(conn) == 2
    assert schema.schema_version(conn) == 2
    tables = schema.table_names(conn)
    assert "knowledge_applicability" in tables
    assert "applicability" not in tables
    # The KB scope row survived the rename.
    row = conn.execute(
        "SELECT scope FROM knowledge_applicability"
        " WHERE subject_kind = 'procedure'").fetchone()
    assert row[0] == "platform"
    # Ledger recorded the migration.
    mig = conn.execute(
        "SELECT from_version, to_version FROM dataset_migration"
        " WHERE to_version = 2").fetchone()
    assert mig is not None and mig[0] == 1
    # Migrating again is a no-op.
    assert schema.migrate(conn) == 2
    conn.close()


# ---------------------------------------------------------------- resolver

def _batman_case_id(conn):
    return conn.execute(
        "SELECT id FROM case_record WHERE title LIKE 'Batman%'"
    ).fetchone()[0]


def test_resolver_batman_established_from_case_evidence(conn):
    case_id = _batman_case_id(conn)
    assessment, scope, app_id = applicability.resolve_case(conn, case_id)
    assert assessment.state == "established"
    assert assessment.established_scope == "exact_revision"
    assert scope is not None
    assert isinstance(scope, applicability.AuthorizedBoardScope)
    # Ledger + current pointer.
    row = conn.execute(
        "SELECT state FROM case_board_applicability WHERE id = ?",
        (app_id,)).fetchone()
    assert row[0] == "established"
    current = conn.execute(
        "SELECT current_board_applicability_id FROM case_record"
        " WHERE id = ?", (case_id,)).fetchone()[0]
    assert current == app_id


def test_resolver_no_board_evidence_stays_unassigned(conn):
    cur = conn.execute(
        "INSERT INTO case_record (title, platform_id, status)"
        " VALUES ('Mystery Genesis cart',"
        " (SELECT id FROM platform WHERE name = 'Sega Genesis'),"
        " 'open')")
    conn.commit()
    assessment, scope, _ = applicability.resolve_case(
        conn, cur.lastrowid)
    assert assessment.state == "unassigned"
    assert scope is None


def test_confidence_can_never_authorize(conn):
    # A fabricated assessment dripping with confidence but without an
    # evidence-rule state converts to no scope...
    assessment = applicability.ApplicabilityAssessment(
        state="board_model_candidate", confidence=0.99,
        board_model_id=1, established_scope="board_model")
    assert applicability.assessment_to_scope(assessment) is None
    # ...and the authorization service refuses the assessment type
    # outright.
    with pytest.raises(TypeError):
        authorize.authorize_claims(
            conn, 1, None, assessment, [])


def test_authorize_claims_scope_gate(conn):
    case_id = _batman_case_id(conn)
    _, scope, app_id = applicability.resolve_case(conn, case_id)
    claims_in = [{
        "kind": "connectivity", "status": "document_derived",
        "text": "x", "location": None, "net": "D4",
        "claim_id": "connectivity:D4", "claim_class": "board_specific",
        "required_scope": "exact_revision",
        "board_revision_id": scope.board_revision_id,
    }]
    ok, rejected = authorize.authorize_claims(
        conn, case_id, app_id, scope, claims_in)
    assert len(ok) == 1 and not rejected
    assert authorize.verify_renderable(conn, case_id,
                                       ["connectivity:D4"])
    # Same claim, no scope: withheld, ledgered, not renderable.
    ok2, rejected2 = authorize.authorize_claims(
        conn, case_id, app_id, None, claims_in)
    assert not ok2 and len(rejected2) == 1
    assert rejected2[0]["reason_code"] == "board_unresolved"
    with pytest.raises(authorize.UnauthorizedClaimError):
        authorize.verify_renderable(conn, case_id, ["connectivity:D4"])


# -------------------------------------------------------------------- rigs

def test_control_discount_rig_rules(batman):
    a = engine.analyze_dump(batman)
    base = {"present": True, "clean": True, "comparable": True,
            "name": "Sonic2SG.md"}
    same = dict(base, rig_id="rig-A")
    hyp = hypotheses.rank_hypotheses(a, control=same,
                                     diagnosis_rig_id="rig-A")
    assert hyp["control_discount"]["applied"] is True
    assert hyp["control_discount"]["rig_match"] is True

    cross = dict(base, rig_id="rig-B")
    hyp = hypotheses.rank_hypotheses(a, control=cross,
                                     diagnosis_rig_id="rig-A")
    d = hyp["control_discount"]
    assert d["applied"] is False
    assert d["not_applied_reason"] == "cross_rig"
    assert d["rig_match"] is False

    unknown = dict(base, rig_id=None)
    hyp = hypotheses.rank_hypotheses(a, control=unknown,
                                     diagnosis_rig_id="rig-A")
    assert hyp["control_discount"]["applied"] is False
    assert hyp["control_discount"]["not_applied_reason"] == "rig_unknown"


# --------------------------------------------------------------- catalogue

@pytest.fixture(scope="module")
def cat_conn(db_path):
    c = schema.connect(db_path)
    stats = cli.populate_catalogue(c)
    yield c, stats
    c.close()


@pytest.mark.skipif(not DAT.exists(), reason="No-Intro DAT not present")
def test_catalogue_populated_with_provenance(cat_conn):
    conn, stats = cat_conn
    assert stats is not None and stats["roms"] == 2800
    rel = conn.execute(
        "SELECT manifest_json FROM dataset_release"
        " WHERE version LIKE 'no-intro-genesis-%'").fetchone()
    assert rel is not None
    manifest = json.loads(rel[0])
    assert manifest["dat_version"] == "2026.11.14"
    assert "libretro-database" in manifest["source"]
    assert "no ROM bytes" in manifest["content"]


@pytest.mark.skipif(not DAT.exists(), reason="No-Intro DAT not present")
def test_red_zone_partial_id_ranks_first(cat_conn, redzone):
    conn, _ = cat_conn
    from cartdiag import identify
    analysis = engine.analyze_dump(redzone)
    ranked = identify.rank_catalogue_candidates(conn, redzone, analysis)
    assert ranked["candidates"], "no candidates ranked"
    top = ranked["candidates"][0]
    assert "Red Zone" in top["name"]
    assert top["title_agreement"] == pytest.approx(1.0)
    assert ranked["state"] == "provisional"  # catalogue cap, never more
    assert ranked["separation"] >= 0.05


# ------------------------------------------------- the five-surface gate

@pytest.mark.skipif(not DAT.exists(), reason="No-Intro DAT not present")
def test_red_zone_unresolved_board_emits_zero_pin_claims(cat_conn,
                                                          redzone):
    conn, _ = cat_conn
    result = service.diagnose_dump(
        conn, redzone, file_name="RedZone.md",
        dumps_dir=DUMPS, rig_id="test-rig-pc")
    rep = result["report"]
    case_id = result["case_id"]

    # Applicability: unassigned, unresolved context, no graph to read.
    assert result["assessment"].state == "unassigned"
    assert isinstance(result["context"],
                      applicability.UnresolvedBoardContext)
    assert not hasattr(result["context"], "graph_snapshot")
    assert rep["board_applicability"]["state"] == "unassigned"

    # Surface 1: engine physical diagnosis.
    assert rep["physical_topology"]["status"] == "board_unresolved"

    # Surface 2: the report (dict + rendered text).
    assert rep["claims"] == []
    assert rep["spatial_cluster"] is None
    text = report.render_text(rep)
    assert "NOT ESTABLISHED" in text
    assert "171-5703" not in text
    assert "171-5703" not in json.dumps(rep)

    # Authorization ledger: nothing authorized for this case.
    n_auth = conn.execute(
        "SELECT COUNT(*) FROM claim_authorization"
        " WHERE case_id = ? AND authorized = 1",
        (case_id,)).fetchone()[0]
    assert n_auth == 0

    # Surface 3: probe sheet -- no pin rows, no board identity.
    sheet = service.probe_sheet_for_case(conn, result)
    assert sheet["rows"] == []
    assert "171-5703" not in sheet["text"]
    assert "171-5703" not in sheet["html"]

    # Surface 4: schematic export -- nothing to export.
    assert service.schematic_for_case(conn, result) is None

    # Surface 5: main-map view model -- placeholder only, no geometry,
    # no pins, no board identity.
    vm = result["map_view_model"]
    assert vm["state"] == "dump_available"
    assert vm["geometry"] is None
    assert vm["faulty_pins"] == []
    assert vm["board_identity"] is None
    assert vm["placeholder"]["label"] == "GENESIS — BOARD PENDING"
    assert vm["placeholder"]["shows_pin_numbers"] is False
    assert "171-5703" not in json.dumps(vm)

    # The dump-level diagnosis itself is intact (this is not a
    # suppression of findings, only of board claims).
    assert set(rep["constant_zero_data_bits"]) == {
        "D8", "D9", "D10", "D11", "D12", "D13", "D14", "D15"}
    assert rep["alias"]["bits"] == [9, 10, 18, 19, 20]
    # Cross-rig control: labelled, NOT discounted.
    d = rep["hypotheses"]["control_discount"]
    assert d["applied"] is False
    assert d["not_applied_reason"] == "cross_rig"
    assert "DIFFERENT rig" in text


# ------------------------------------------------- Batman through service

def test_batman_service_pipeline_established(conn, batman):
    result = service.diagnose_dump(
        conn, batman, file_name="BatmanSG.md", dumps_dir=DUMPS,
        rig_id="some-other-rig")
    rep = result["report"]
    assert result["assessment"].state == "established"
    assert isinstance(result["context"],
                      applicability.AuthorizedBoardContext)
    assert rep["spatial_cluster"]["faulty_pins"]
    assert set(rep["spatial_cluster"]["faulty_pins"]) == DEAD_PINS
    assert rep["claims"], "established case must render its claims"
    # Every rendered claim passes the renderability gate (an
    # authorized ledger row exists and is the latest decision).
    ids = [authorize.claim_id_for(c) for c in rep["claims"]]
    assert authorize.verify_renderable(conn, result["case_id"], ids)
    # Same-rig control (seed session rig on both acquisitions): the
    # discount survives the v2 rig rules.
    d = rep["hypotheses"]["control_discount"]
    assert d["applied"] is True and d["rig_match"] is True
    # Map + schematic surfaces carry the established geometry.
    vm = result["map_view_model"]
    assert vm["state"] == "physical_diagnosis_complete"
    assert vm["geometry"] is not None
    assert set(vm["faulty_pins"]) == DEAD_PINS
    svg = service.schematic_for_case(
        conn, result, faulty_pins=sorted(DEAD_PINS))
    assert svg and "<svg" in svg


def test_progress_events_have_real_units(conn, redzone):
    events = []
    service.diagnose_dump(
        conn, redzone, file_name="RedZone.md", dumps_dir=DUMPS,
        rig_id="test-rig-pc",
        progress=lambda *a: events.append(a))
    stages = [e[0] for e in events]
    for expected in ("file_validation", "header_parsing", "bit_activity",
                     "aliasing", "image_integrity", "identification",
                     "board_applicability", "physical_mapping",
                     "claim_authorization", "report_persistence"):
        assert expected in stages, f"missing stage {expected}"
    for stage, done, total, unit in events:
        # Real units: a total is either a positive denominator the
        # done count is measured against, or None (indeterminate --
        # the stage has no meaningful total). Never a fabricated 0.
        assert total is None or total > 0, stage
        if total is not None:
            assert 0 <= done <= total, stage
        assert unit, stage


# ------------------------------------------------------- 171-5703 record

def test_171_5703_integrity_preserved(conn):
    joins = conn.execute(
        "SELECT COUNT(*) FROM graph_edge ge JOIN board_revision br"
        " ON br.id = ge.board_revision_id JOIN board_model bm"
        " ON bm.id = br.board_model_id"
        " WHERE bm.model_number = '171-5703' AND ge.purpose = 'join'"
        " AND ge.verification_status = 'document_derived'"
    ).fetchone()[0]
    assert joins == 40
    routes = conn.execute(
        "SELECT COUNT(*) FROM graph_edge ge JOIN board_revision br"
        " ON br.id = ge.board_revision_id JOIN board_model bm"
        " ON bm.id = br.board_model_id"
        " WHERE bm.model_number = '171-5703' AND ge.purpose = 'route'"
        " AND ge.verification_status = 'photo_inferred'"
    ).fetchone()[0]
    assert routes == 7
    vias = conn.execute(
        "SELECT COUNT(*) FROM graph_node gn JOIN board_revision br"
        " ON br.id = gn.board_revision_id JOIN board_model bm"
        " ON bm.id = br.board_model_id"
        " WHERE bm.model_number = '171-5703' AND gn.node_kind = 'via'"
        " AND gn.verification_status = 'unverified'"
        " AND gn.x IS NULL AND gn.y IS NULL").fetchone()[0]
    assert vias == 4
