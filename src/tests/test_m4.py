"""Milestone 4 tests: generalized schematic renderer, probe-sheet
generator, partial board records.

The content-match test is the heart of (a): the map regenerated
from the database record must carry the same 40 joins and the same
11-pin dead set as the hand-built original (boarddata tables,
extracted verbatim from make_schematic.py).
"""

from pathlib import Path

import pytest

from cartdiag import (boarddata, boardlib, engine, importer,
                      knowledge, probesheet, report, schema, schematic)

ROOT = Path(__file__).resolve().parents[2]
DUMPS = ROOT / "reference-dumps"
BATMAN_DIR = Path.home() / "workspace" / "retroblaster" / "batman"
DEAD_PINS = {22, 23, 24, 25, 26, 27, 28, 29, 32, 34, 35}


@pytest.fixture(scope="module")
def db_path(tmp_path_factory):
    path = tmp_path_factory.mktemp("db4") / "cartdiag.db"
    conn = schema.connect(path)
    schema.create_schema(conn)
    importer.import_all(conn, DUMPS, BATMAN_DIR)
    knowledge.seed_knowledge(conn)
    boardlib.import_partial_boards(conn)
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


def _rev(conn, model):
    return schematic.revision_id_for_model(conn, model)


# ------------------------------------------------------------- schematic

def test_schematic_content_matches_handbuilt(conn):
    board = schematic.load_board_graph(conn, _rev(conn, "171-5703"))
    layout = schematic.build_layout(board, faulty_pins=DEAD_PINS)
    # Same 40 joins as the corrected (40-pin) record.
    assert len(layout["joins"]) == 40
    for pin in range(1, 41):
        slot, face, sig = boarddata.JOIN[pin]
        j = layout["joins"][pin]
        if slot == 0:
            assert j.get("no_connect")
        else:
            assert j["slot"] == slot and j["face"] == face
            # Pin 32's finger is 'GND*' in the hand-built table:
            # the asterisk is the original's annotation ("tied to
            # the GND pour or NC"), not part of the finger's signal
            # name. The DB stores the finger as GND; same join.
            assert j["finger_signal"] == sig.rstrip("*")
        assert j["status"] == "document_derived"
    # Same dead set.
    assert set(layout["faulty"]) == DEAD_PINS
    # Same table size.
    assert len(layout["table"]) == 40


def test_schematic_dead_set_from_diagnosis(conn, batman):
    analysis = engine.analyze_dump(batman)
    ctx = report.load_board_context(conn)
    rep = report.build_report(analysis, board=ctx, data=batman)
    cluster = rep["spatial_cluster"]
    assert set(cluster["faulty_pins"]) == DEAD_PINS
    board = schematic.load_board_graph(conn, _rev(conn, "171-5703"))
    layout = schematic.build_layout(
        board, faulty_pins=cluster["faulty_pins"])
    assert set(layout["faulty"]) == DEAD_PINS


def test_schematic_vias_unresolved_never_located(conn):
    board = schematic.load_board_graph(conn, _rev(conn, "171-5703"))
    assert set(board["vias"]) == {23, 25, 27, 29}
    for node in board["vias"].values():
        assert node["verification_status"] == "unverified"
        assert node["x"] is None and node["y"] is None
    svg, layout = schematic.render_map_svg(
        conn, _rev(conn, "171-5703"), faulty_pins=DEAD_PINS)
    assert "VIA UNRESOLVED" in svg
    assert "UNRESOLVED" in svg
    assert 'stroke-dasharray="8,6"' in svg  # dashed = unresolved
    # All 32 slots are drawn and countable.
    for n in range(1, 33):
        assert f">{n}</text>" in svg


def test_schematic_partial_board_renders_honestly(conn):
    svg, layout = schematic.render_map_svg(
        conn, _rev(conn, "NUS-006"))
    assert layout["table"] == []  # no component, no joins invented
    assert "AD15" in svg and "AD0" in svg  # connector fingers drawn
    assert "50 slots" in svg


# ------------------------------------------------------------ probe sheet

def test_probe_sheet_batman(conn, batman):
    analysis = engine.analyze_dump(batman)
    ctx = report.load_board_context(conn)
    rep = report.build_report(analysis, board=ctx, data=batman,
                              file_name="BatmanSG.md")
    rev = conn.execute(
        "SELECT br.id, bm.platform_id FROM board_revision br"
        " JOIN board_model bm ON bm.id = br.board_model_id"
        " WHERE bm.model_number = '171-5703'").fetchone()
    sheet = probesheet.build_probe_sheet(
        conn, rep, board=ctx, board_revision_id=rev["id"],
        platform_id=rev["platform_id"])
    text = sheet["text"]
    # The seeded bench protocol is the probe order.
    titles = [p["title"] for p in sheet["procedures"]]
    assert any("Bench protocol" in t for t in titles)
    bench = next(p for p in sheet["procedures"]
                 if "Bench protocol" in p["title"])
    assert len(bench["steps"]) == 8
    assert bench["steps"][2]["expected_reading"]  # resistance matrix
    # The pre-registered prediction rides along.
    assert "0-2" in text
    # G8 in the faulty-net table: D12 unresolved, D4 photo-derived.
    by_signal = {r["signal"]: r for r in sheet["rows"]}
    assert by_signal["D12"]["routing_status"] == "unresolved"
    assert "UNRESOLVED" in by_signal["D12"]["routing_text"]
    assert by_signal["D4"]["routing_status"] == "photo_inferred"
    assert "NOT continuity-verified" in by_signal["D4"]["routing_text"]
    assert "<table" in sheet["html"]
    assert "UNRESOLVED" in sheet["html"]


# --------------------------------------------------------- partial boards

def test_partial_boards_connector_data(conn):
    def fingers(model):
        rows = conn.execute(
            "SELECT cf.slot_number, cf.signal_name FROM"
            " connector_finger cf JOIN connector c"
            " ON c.id = cf.connector_id JOIN board_revision br"
            " ON br.id = c.board_revision_id JOIN board_model bm"
            " ON bm.id = br.board_model_id"
            " WHERE bm.model_number = ?", (model,)).fetchall()
        return {r["slot_number"]: r["signal_name"] for r in rows}

    n64 = fingers("NUS-006")
    assert len(n64) == 50
    assert n64[3] == "AD15" and n64[28] == "AD0" and n64[50] == "GND"

    gb = fingers("DMG Game Pak")
    assert len(gb) == 32
    assert gb[1] == "VCC" and gb[22] == "D0" and gb[30] == "RST"
    assert gb[6] == "A0" and gb[21] == "A15"

    gba = fingers("AGB Game Pak")
    assert len(gba) == 32
    assert gba[6] == "AD0" and gba[21] == "AD15"
    assert gba[22] == "A16" and gba[30] == "CS2"

    x32 = conn.execute(
        "SELECT COUNT(*) FROM connector_finger cf JOIN connector c"
        " ON c.id = cf.connector_id JOIN board_revision br"
        " ON br.id = c.board_revision_id JOIN board_model bm"
        " ON bm.id = br.board_model_id"
        " WHERE bm.model_number = '32X cartridge'").fetchone()[0]
    assert x32 == 64  # 32 slots x 2 faces, Genesis table reused


def test_partial_boards_have_no_invented_joins(conn):
    for model in ("NUS-006", "DMG Game Pak", "AGB Game Pak",
                  "32X cartridge"):
        rev = _rev(conn, model)
        joins = conn.execute(
            "SELECT COUNT(*) FROM graph_edge WHERE"
            " board_revision_id = ? AND purpose = 'join'",
            (rev,)).fetchone()[0]
        comps = conn.execute(
            "SELECT COUNT(*) FROM component WHERE"
            " board_revision_id = ?", (rev,)).fetchone()[0]
        assert joins == 0 and comps == 0
        status = conn.execute(
            "SELECT completeness_status FROM board_revision"
            " WHERE id = ?", (rev,)).fetchone()[0]
        assert status == "connector_documented"


def test_readiness_flags_honest(conn):
    ready = boardlib.readiness(conn, _rev(conn, "171-5703"))
    assert ready == {"connector_documented": True,
                     "pin_mapping": True,
                     "geometry_clustering": True,
                     "routing_claims": False}  # photo-derived only
    for model in ("NUS-006", "DMG Game Pak", "AGB Game Pak"):
        ready = boardlib.readiness(conn, _rev(conn, model))
        assert ready["connector_documented"] is True
        assert ready["pin_mapping"] is False
        assert ready["geometry_clustering"] is False
        assert ready["routing_claims"] is False


def test_partial_import_idempotent(conn):
    results = boardlib.import_partial_boards(conn)
    assert all(v is False for v in results.values())
