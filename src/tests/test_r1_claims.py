"""Round 1 stress-test, item 3: claim provenance completeness.

Every emitted claim on every surface must carry a claim ID, evidence
references, a scope, an authorization decision, and its evidence
status rendered distinctly -- using only the existing provenance
vocabulary. A missing evidence reference is a typed failure
(ClaimUpgradeError), never a silent default.
"""

import shutil
from pathlib import Path

import pytest

from cartdiag import (claims, enums, importer, report, schema,
                      schematic, service)

ROOT = Path(__file__).resolve().parents[2]
DUMPS = ROOT / "reference-dumps"
BATMAN_DIR = Path.home() / "workspace" / "retroblaster" / "batman"
DEAD_PINS = {22, 23, 24, 25, 26, 27, 28, 29, 32, 34, 35}
RANK = enums.VERIFICATION_RANK


@pytest.fixture(scope="module")
def db_path(tmp_path_factory):
    path = tmp_path_factory.mktemp("r1claims") / "cartdiag.db"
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
def batman():
    return (DUMPS / "BatmanSG.md").read_bytes()


@pytest.fixture(scope="module")
def redzone():
    return (DUMPS / "RedZone.md").read_bytes()


def _assert_no_claim_outranks_evidence(claim_list):
    """Machine check: no non-marker claim's status is stronger than
    the weakest status among its own evidence references."""
    for c in claim_list:
        if c["status"] in ("unresolved", "unknown"):
            continue
        assert c.get("evidence_refs"), f"claim without evidence: {c}"
        ranks = [RANK[r["status"]] for r in c["evidence_refs"]
                 if r["status"] in RANK]
        assert ranks, f"evidence outside the vocabulary: {c}"
        assert RANK[c["status"]] <= min(ranks), (
            f"claim {c.get('claim_id')} status {c['status']} "
            f"outranks its evidence {c['evidence_refs']}")


# ------------------------------------------------------- constructors

def test_claim_constructors_carry_provenance():
    join = claims.join_claim(22, "D4", "A28", "D4", "document_derived")
    assert join["claim_id"] == "connectivity:D4"
    assert join["evidence_refs"] == [
        {"kind": "graph_edge", "purpose": "join",
         "status": "document_derived"}]
    assert join["evidence_status"] == "document_derived"
    assert join["scope"] is None
    assert join["authorization"] is None
    # text/status/location semantics unchanged
    assert join["status"] == "document_derived"
    assert join["location"] is None
    assert "ROM pin 22 (D4)" in join["text"]

    route = claims.routing_claim(
        "D4", [{"verification_status": "photo_inferred",
                "purpose": "route"}], [])
    assert route["claim_id"] == "routing:D4"
    assert route["evidence_status"] == "photo_inferred"
    assert route["evidence_refs"] == [
        {"kind": "graph_edge", "purpose": "route",
         "status": "photo_inferred"}]
    assert route["scope"] is None


def test_validate_claim_provenance_passes_and_raises():
    good = claims.join_claim(22, "D4", "A28", "D4", "document_derived")
    assert claims.validate_claim_provenance([good])
    # Markers claim nothing and are exempt.
    marker = claims.routing_claim("D8", [], [])
    assert marker["status"] == "unknown"
    assert claims.validate_claim_provenance([marker])

    stripped = dict(good)
    del stripped["evidence_refs"]
    with pytest.raises(claims.ClaimUpgradeError):
        claims.validate_claim_provenance([stripped])

    emptied = dict(good, evidence_refs=[])
    with pytest.raises(claims.ClaimUpgradeError):
        claims.validate_claim_provenance([emptied])

    no_id = dict(good)
    del no_id["claim_id"]
    with pytest.raises(claims.ClaimUpgradeError):
        claims.validate_claim_provenance([no_id])

    no_status = dict(good)
    del no_status["evidence_status"]
    with pytest.raises(claims.ClaimUpgradeError):
        claims.validate_claim_provenance([no_status])


# ------------------------------------------------------ report surface

def test_batman_report_claims_provenance_complete(conn, batman):
    result = service.diagnose_dump(
        conn, batman, file_name="BatmanSG.md", dumps_dir=DUMPS,
        rig_id="test-rig-pc")
    rep = result["report"]
    assert rep["claims"], "established case must render claims"
    for c in rep["claims"]:
        assert c["claim_id"]
        assert c["evidence_status"] == c["status"]
        assert c["scope"] == "exact_revision"
        if c["status"] not in ("unresolved", "unknown"):
            assert c["evidence_refs"]
        auth = c["authorization"]
        assert auth is not None and auth["authorized"] is True
        assert auth["claim_id"] == c["claim_id"]
        assert auth["reason_code"] == "authorized"
        assert auth["applicability_id"] is not None
    _assert_no_claim_outranks_evidence(rep["claims"])
    assert claims.validate_claim_provenance(rep["claims"])

    # Rendered text: claim id + evidence status shown distinctly.
    text = report.render_text(rep)
    assert ("[document_derived] (claim connectivity:D4; evidence: "
            "graph_edge join document_derived; authorized)") in text
    assert "(claim routing:D4; evidence: graph_edge route " \
           "photo_inferred; authorized)" in text


def test_probe_sheet_rows_carry_provenance(conn, batman):
    result = service.diagnose_dump(
        conn, batman, file_name="BatmanSG.md", dumps_dir=DUMPS,
        rig_id="test-rig-pc")
    sheet = service.probe_sheet_for_case(conn, result)
    by_signal = {r["signal"]: r for r in sheet["rows"]}
    d4 = by_signal["D4"]
    assert d4["claim_id"] == "routing:D4"
    assert d4["evidence_status"] == "photo_inferred"
    assert d4["evidence_refs"] == [
        {"kind": "graph_edge", "purpose": "route",
         "status": "photo_inferred"}]
    _assert_no_claim_outranks_evidence([
        {"status": r["routing_status"],
         "evidence_refs": r["evidence_refs"]}
        for r in sheet["rows"] if r["evidence_refs"] is not None])
    assert "claim routing:D4" in sheet["text"]
    assert "evidence status: photo_inferred" in sheet["text"]
    assert "claim routing:D4" in sheet["html"]


def test_schematic_layout_provenance(conn):
    rev = schematic.revision_id_for_model(conn, "171-5703")
    board = schematic.load_board_graph(conn, rev)
    layout = schematic.build_layout(board, faulty_pins=DEAD_PINS)
    prov = layout["provenance"]
    d4_pin = next(p["pin_number"] for p in board["pins"]
                  if p["signal_name"] == "D4")
    assert d4_pin in DEAD_PINS
    assert prov["D4"]["pin"] == d4_pin
    assert prov["D4"]["join_status"] == "document_derived"
    assert prov["D4"]["route_statuses"] == ["photo_inferred"]
    # Existing layout content is untouched.
    assert len(layout["joins"]) == 40
    assert set(layout["faulty"]) == DEAD_PINS


# ---------------------------------------------------------- injection

def test_injection_unverified_route_edge_downgrades_claim(
        db_path, tmp_path, batman, redzone):
    """Downgrade one Batman route edge (net D4) to 'unverified' in a
    copy of the DB: D4's routing claim must fall to 'unverified',
    and no claim on any surface may outrank its own evidence."""
    copy_path = tmp_path / "injected.db"
    shutil.copyfile(db_path, copy_path)
    conn = schema.connect(copy_path)
    cur = conn.execute(
        "UPDATE graph_edge SET verification_status = 'unverified'"
        " WHERE purpose = 'route' AND from_component_pin_id IN"
        " (SELECT cp.id FROM component_pin cp"
        "  JOIN component c ON c.id = cp.component_id"
        "  JOIN board_revision br ON br.id = c.board_revision_id"
        "  JOIN board_model bm ON bm.id = br.board_model_id"
        "  WHERE bm.model_number = '171-5703'"
        "  AND cp.signal_name = 'D4')")
    assert cur.rowcount >= 1
    conn.commit()

    result = service.diagnose_dump(
        conn, batman, file_name="BatmanSG.md", dumps_dir=DUMPS,
        rig_id="test-rig-pc")
    rep = result["report"]
    routing = {c["net"]: c for c in rep["claims"]
               if c["kind"] == "routing"}
    assert routing["D4"]["status"] == "unverified"
    assert routing["D4"]["evidence_status"] == "unverified"
    assert {"kind": "graph_edge", "purpose": "route",
            "status": "unverified"} in routing["D4"]["evidence_refs"]
    # The join claim is separate evidence and stays document-derived.
    joins = {c["net"]: c for c in rep["claims"]
             if c["kind"] == "connectivity"}
    assert joins["D4"]["status"] == "document_derived"
    _assert_no_claim_outranks_evidence(rep["claims"])
    assert claims.validate_claim_provenance(rep["claims"])

    # Probe-sheet surface: D4's row carries the downgraded status.
    sheet = service.probe_sheet_for_case(conn, result)
    d4_row = next(r for r in sheet["rows"] if r["signal"] == "D4")
    assert d4_row["routing_status"] == "unverified"
    assert d4_row["evidence_status"] == "unverified"
    _assert_no_claim_outranks_evidence([
        {"status": r["routing_status"],
         "evidence_refs": r["evidence_refs"]}
        for r in sheet["rows"] if r["evidence_refs"] is not None])

    # Red Zone (board unresolved) still emits zero claims.
    rz = service.diagnose_dump(
        conn, redzone, file_name="RedZone.md", dumps_dir=DUMPS,
        rig_id="test-rig-pc")
    assert rz["report"]["claims"] == []
    conn.close()
