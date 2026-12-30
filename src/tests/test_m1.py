"""Milestone 1 golden tests.

Batman expectations come from the 2026-12-22 case file (REPAIR_PATH.md):
8 constant-zero data bits, exact alias byte bits {14,15,17}, spatial
cluster pins 23-36. The engine must DERIVE all of these from the dump
bytes; the assertions live here and nowhere else.
"""

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from cartdiag import claims, cli, engine, importer, report, schema

ROOT = Path(__file__).resolve().parents[2]
DUMPS = ROOT / "reference-dumps"
BATMAN_DIR = Path.home() / "workspace" / "retroblaster" / "batman"


@pytest.fixture(scope="module")
def db_path(tmp_path_factory):
    path = tmp_path_factory.mktemp("db") / "cartdiag.db"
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
def sonic():
    return (DUMPS / "Sonic2SG.md").read_bytes()


@pytest.fixture(scope="module")
def hexen():
    return (DUMPS / "MysteryGame.z64").read_bytes()


# --------------------------------------------------------------------- schema

def test_schema_creates_cleanly_from_empty(tmp_path):
    conn = schema.connect(tmp_path / "fresh.db")
    schema.create_schema(conn)
    assert schema.schema_version(conn) == schema.SCHEMA_VERSION
    assert schema.EXPECTED_TABLES <= schema.table_names(conn)
    # dataset manifest concept: signature column exists, reserved NULL
    importer.import_all(conn, DUMPS, BATMAN_DIR)
    row = conn.execute(
        "SELECT signature, manifest_json FROM dataset_release"
        " WHERE version = 'm1-seed-1'").fetchone()
    assert row["signature"] is None
    manifest = json.loads(row["manifest_json"])
    assert {f["path"] for f in manifest["files"]} == {
        "BatmanSG.md", "Sonic2SG.md", "MysteryGame.z64"}
    conn.close()


def test_foreign_keys_enforced(conn):
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO component_pin (component_id, pin_number,"
            " signal_name) VALUES (999999, 1, 'D0')")
    conn.rollback()


def test_enum_check_constraints(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO graph_node (board_revision_id, node_kind,"
            " label, verification_status) VALUES (1, 'via', 'x',"
            " 'totally_made_up')")
    conn.rollback()


# ------------------------------------------------------------------- importer

def test_reference_dumps_registered(conn):
    rows = conn.execute(
        "SELECT source_file_name, size_bytes, role, sha256"
        " FROM rom_fingerprint ORDER BY source_file_name").fetchall()
    assert {r["source_file_name"] for r in rows} == {
        "BatmanSG.md", "Sonic2SG.md", "MysteryGame.z64"}
    roles = {r["source_file_name"]: r["role"] for r in rows}
    assert roles == {
        "BatmanSG.md": "diagnosis_target",
        "Sonic2SG.md": "control",
        "MysteryGame.z64": "reference_fixture",
    }
    for r in rows:
        raw = (DUMPS / r["source_file_name"]).read_bytes()
        assert r["size_bytes"] == len(raw)
        assert r["sha256"] == hashlib.sha256(raw).hexdigest()


def test_board_record_counts(conn):
    pins = conn.execute(
        "SELECT COUNT(*) FROM component_pin cp JOIN component c"
        " ON c.id = cp.component_id WHERE c.part_number = 'MPR-13932'"
    ).fetchone()[0]
    assert pins == 40  # corrected 2026-12-29: 40-pin package (was 42)
    fingers = conn.execute(
        "SELECT COUNT(*) FROM connector_finger").fetchone()[0]
    assert fingers == 64
    joins = conn.execute(
        "SELECT COUNT(*) FROM graph_edge WHERE purpose = 'join'"
    ).fetchone()[0]
    assert joins == 40
    routes = conn.execute(
        "SELECT COUNT(*) FROM graph_edge WHERE purpose = 'route'"
        " AND verification_status = 'photo_inferred'").fetchone()[0]
    assert routes == 7
    trans = conn.execute(
        "SELECT bit_offset FROM address_translation"
        " WHERE rule_name = 'byte_bit_to_rom_word_bit'").fetchone()
    assert trans["bit_offset"] == -1


def test_via_nodes_open_and_unlocated(conn):
    rows = conn.execute(
        "SELECT label, verification_status, x, y FROM graph_node"
        " WHERE node_kind = 'via' ORDER BY label").fetchall()
    assert len(rows) == 4
    assert {r["label"].split()[0] for r in rows} == {
        "D12", "D13", "D14", "D15"}
    for r in rows:
        assert r["verification_status"] == "unverified"
        assert r["x"] is None and r["y"] is None


def test_importer_idempotent(db_path):
    conn = schema.connect(db_path)
    importer.import_all(conn, DUMPS, BATMAN_DIR)
    assert conn.execute(
        "SELECT COUNT(*) FROM rom_fingerprint").fetchone()[0] == 3
    assert conn.execute(
        "SELECT COUNT(*) FROM component_pin").fetchone()[0] == 40
    conn.close()


# --------------------------------------------------------------------- engine

def test_batman_constant_zero_data_bits(batman):
    a = engine.analyze_dump(batman)
    assert set(a["constant_zero_data_bits"]) == {
        "D4", "D5", "D6", "D7", "D12", "D13", "D14", "D15"}
    assert a["constant_one_data_bits"] == []
    # every byte is the low nibble of the true byte: byte bits 4-7 dead
    assert a["constant_zero_byte_bits"] == [4, 5, 6, 7]


def test_batman_alias_mask_exact(batman):
    a = engine.analyze_dump(batman)
    assert a["alias"]["bits"] == [14, 15, 17]
    assert a["alias"]["mask"] == (1 << 14) | (1 << 15) | (1 << 17)
    assert a["alias"]["verified"] is True
    assert a["alias"]["unique_bytes"] == 65536


def test_batman_spatial_cluster(conn, batman):
    a = engine.analyze_dump(batman)
    board = report.load_board_context(conn)
    rep = report.build_report(a, board=board)
    cluster = rep["spatial_cluster"]
    assert cluster is not None
    assert cluster["pin_interval"] == [22, 35]
    assert cluster["single_side"] is True
    assert cluster["dominant_side"] == "top"
    assert cluster["faulty_count"] == 11
    # live control pin 33 (A15w) sits inside the span and is NOT faulty
    assert 33 in cluster["non_faulty_pins_in_span"]
    assert 30 in cluster["non_faulty_pins_in_span"]  # GND
    assert 31 in cluster["non_faulty_pins_in_span"]  # BYTE


def test_batman_report_suppresses_via_routing(conn, batman):
    a = engine.analyze_dump(batman)
    board = report.load_board_context(conn)
    fingerprint = cli._fingerprint_for(conn, a["sha256"])
    rep = report.build_report(a, board=board, fingerprint=fingerprint,
                              file_name="BatmanSG.md")
    routing = {c["net"]: c for c in rep["claims"] if c["kind"] == "routing"}
    for net in ("D12", "D13", "D14", "D15"):
        assert routing[net]["status"] == "unresolved"
        assert routing[net]["location"] is None
    for net in ("D4", "D5", "D6", "D7"):
        assert routing[net]["status"] == "photo_inferred"
    text = report.render_text(rep)
    assert "UNRESOLVED" in text
    # no invented via location anywhere in either rendering
    blob = text + json.dumps(rep)
    assert "coordinate" not in blob.lower()
    assert rep["identification"]["game"] == "Batman"
    assert rep["identification"]["role"] == "diagnosis_target"


def test_claim_layer_rejects_upgrade():
    # G8 injection: an unverified via must never yield a located claim
    claim = claims.routing_claim(
        "D12",
        route_edges=[{"verification_status": "unverified",
                      "purpose": "via_crossing"}],
        via_nodes=[{"verification_status": "unverified",
                    "x": None, "y": None}])
    assert claim["status"] == "unresolved"
    assert claim["location"] is None
    with pytest.raises(claims.ClaimUpgradeError):
        claims.guard_claim("continuity_verified", ["unverified"])
    with pytest.raises(claims.ClaimUpgradeError):
        claims.guard_claim("document_derived", [])


def test_sonic_control_clean(sonic):
    a = engine.analyze_dump(sonic)
    assert a["classification"] == "data_present"
    assert a["header"]["checksum_valid"] is True
    assert a["header"]["stored_checksum"] == 0xD951
    assert a["constant_zero_data_bits"] == []
    assert a["constant_one_data_bits"] == []
    assert a["constant_zero_byte_bits"] == []
    assert a["alias"]["bits"] == []
    rep = report.build_report(a)
    assert "Dump is clean" in rep["verdict"]


def test_hexen_reference_fixture(conn, hexen):
    a = engine.analyze_dump(hexen)
    assert a["platform"] == "n64"
    assert a["header"]["name"] == "HEXEN"
    row = conn.execute(
        "SELECT role, sha256 FROM rom_fingerprint"
        " WHERE source_file_name = 'MysteryGame.z64'").fetchone()
    assert row["role"] == "reference_fixture"
    assert row["sha256"] == hashlib.sha256(hexen).hexdigest()


# ------------------------------------------------------------------ synthetic

def test_synthetic_all_ff_report():
    a = engine.analyze_dump(b"\xff" * 4096, platform="genesis")
    assert a["classification"] == "all_ff"
    rep = report.build_report(a)
    assert "not driving the bus" in rep["verdict"]


def test_synthetic_masked_bit_derived(sonic):
    data = bytearray(sonic)
    for i in range(0, len(data) - 1, 2):
        data[i] &= ~0x02  # kill word bit D9 (high byte, bit 1)
    a = engine.analyze_dump(bytes(data))
    assert a["constant_zero_data_bits"] == ["D9"]


def test_synthetic_alias_derived():
    block = b"".join(
        hashlib.sha256(i.to_bytes(4, "big")).digest() for i in range(512)
    )[:16384]
    image = block * 4  # 64 KB, exact 16 KB period
    bits, mask, verified = engine.alias_byte_bits(image)
    assert bits == [14, 15]
    assert verified is True


# ------------------------------------------------------------------------ CLI

def test_cli_verify_board(db_path, capsys):
    rc = cli.main(["--db", str(db_path), "verify-board"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "Board record validation: PASS" in out
    assert "routing claims:     NOT READY" in out


def test_cli_diagnose_batman_json(db_path, capsys):
    rc = cli.main(["--db", str(db_path), "diagnose",
                   str(DUMPS / "BatmanSG.md"), "--json"])
    out = capsys.readouterr().out
    assert rc == 0
    rep = json.loads(out)
    assert rep["alias"]["bits"] == [14, 15, 17]
    assert set(rep["constant_zero_data_bits"]) == {
        "D4", "D5", "D6", "D7", "D12", "D13", "D14", "D15"}
    assert rep["spatial_cluster"]["pin_interval"] == [22, 35]


def test_cli_diagnose_sonic_text(db_path, capsys):
    rc = cli.main(["--db", str(db_path), "diagnose",
                   str(DUMPS / "Sonic2SG.md")])
    out = capsys.readouterr().out
    assert rc == 0
    assert "Checksum:" in out and "VALID" in out
    assert "Dump is clean" in out
