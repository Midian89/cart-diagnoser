"""Round 2, item 4: binary-text sanitization injection suite.

One central policy (cartdiag.sanitize) for ALL binary-derived text:
no raw control characters on any report surface, no field truncated
at an embedded NUL, distinct byte strings render distinctly, and
case export/reopen preserves the RAW evidence while displays stay
sanitized.
"""

import json
from pathlib import Path

import pytest

from cartdiag import casepkg, engine, importer, report, sanitize, schema

ROOT = Path(__file__).resolve().parents[2]
DUMPS = ROOT / "reference-dumps"
BATMAN_DIR = Path.home() / "workspace" / "retroblaster" / "batman"

ALL_CONTROLS = bytes(range(0x00, 0x20)) + b"\x7f" + \
    bytes(range(0x80, 0xA0))


def _no_raw_controls(text):
    return not sanitize.contains_raw_controls(
        text.replace("\n", "").replace("\t", ""))


# ------------------------------------------------------------ unit policy

def test_all_c0_del_c1_controls_render_escaped():
    out = sanitize.sanitize_bytes(ALL_CONTROLS)
    assert _no_raw_controls(out)
    for b in range(0x00, 0x20):
        assert "\\x%02X" % b in out
    assert "\\x7F" in out
    for b in range(0x80, 0xA0):
        assert "\\x%02X" % b in out


def test_embedded_nul_does_not_truncate():
    out = sanitize.sanitize_text("AB\x00CD\x00EF")
    assert out == "AB\\x00CD\\x00EF"
    assert "CD" in out and "EF" in out


def test_printable_text_preserved():
    s = "SEGA GENESIS -- Red Zone (USA, Europe) 1234 !@#%"
    assert sanitize.sanitize_text(s) == s


def test_distinct_byte_strings_render_distinctly():
    samples = [
        b"\x1b", b"\\x1B", b"\\x1b", b"A\x00B", b"A\x00C", b"A B",
        b"\xff", b"\\xFF", b"\x00", b"", b"\\", b"\\\\", b"\x7f",
        b"~\x7f", b"AB", b"A\x08B", b"A\\x08B",
    ]
    rendered = [sanitize.sanitize_bytes(s) for s in samples]
    assert len(set(rendered)) == len(samples)


def test_invalid_utf8_and_mixed_content():
    raw = b"OK \xff\xfe\x80abc\x00\x1b[31m"
    out = sanitize.sanitize_bytes(raw)
    assert _no_raw_controls(out)
    assert out.startswith("OK ")
    assert "\\xFF" in out and "\\xFE" in out and "\\x00" in out
    assert "\\x1B" in out and "[31m" in out


def test_str_input_controls_and_surrogates():
    out = sanitize.sanitize_text("a\rb\nc\td\x7fe")
    assert out == "a\\x0Db\\x0Ac\\x09d\\x7Fe"
    assert _no_raw_controls(out)


def test_hex_dump_is_exact_raw_view():
    dump = sanitize.hex_dump(b"A\x00\xffZ")
    assert "41 00 FF 5A" in dump
    assert _no_raw_controls(dump)


def test_sanitize_value_recurses():
    obj = {"title\x00x": ["a\x1bb", {"k": b"\x02"}]}
    out = sanitize.sanitize_value(obj)
    assert out == {"title\\x00x": ["a\\x1Bb", {"k": "\\x02"}]}


# ------------------------------------------------------- report surface

def _poisoned_dump():
    data = bytearray(b"\x55\xaa" * 0x200)
    # Poison every Genesis header text field with controls, NULs in
    # the middle (not just the edges the engine strips), and an ESC.
    data[0x100:0x110] = b"SE\x00GA\x1bGEN\x7fSIS\x03\x04"
    data[0x120:0x150] = b"AB\x00CD" + b"\x01" * 42
    data[0x150:0x180] = b"XY\x00Z\x1bW" + b"\x02" * 41
    data[0x180:0x18E] = b"GM\x00\x1b12345678"
    return bytes(data)


def test_report_surface_has_no_raw_controls_and_no_truncation():
    data = _poisoned_dump()
    analysis = engine.analyze_dump(data)
    rep = report.build_report(analysis, data=data)
    text = report.render_text(rep)
    assert _no_raw_controls(text)
    # The overseas title field renders past its embedded NUL, with
    # the ESC shown escaped -- the Round 1 Tcl truncation bug class.
    assert "XY\\x00Z\\x1BW" in text
    assert "SE\\x00GA\\x1BGEN\\x7FSIS\\x03\\x04" in text


def test_engine_and_stored_report_keep_raw_bytes():
    """Sanitization is display-only: the analysis and the report
    dict (the stored evidence) keep the exact header bytes."""
    data = _poisoned_dump()
    analysis = engine.analyze_dump(data)
    assert "\x00" in analysis["header"]["overseas_title"] or \
        "\x1b" in analysis["header"]["overseas_title"]
    rep = report.build_report(analysis, data=data)
    assert "\x1b" in rep["header"]["system_name"]


# ------------------------------------------- case export / reopen

@pytest.fixture()
def conn(tmp_path):
    c = schema.connect(tmp_path / "r2san.db")
    schema.create_schema(c)
    importer.import_all(c, DUMPS, BATMAN_DIR)
    yield c
    c.close()


def test_case_export_preserves_raw_and_display_sanitized(conn, tmp_path):
    from cartdiag import service
    data = (DUMPS / "BatmanSG.md").read_bytes()
    result = service.diagnose_dump(
        conn, data, file_name="BatmanSG.md", dumps_dir=DUMPS,
        rig_id="r2-rig")
    rep = result["report"]
    # Batman's header is mangled by its fault: raw controls exist in
    # the stored report, none in the rendered text.
    assert sanitize.contains_raw_controls(rep["verdict"])
    assert _no_raw_controls(report.render_text(rep))

    pkg_dir = tmp_path / "pkg"
    manifest = casepkg.export_case(conn, result["case_id"], pkg_dir,
                                   DUMPS)
    assert manifest["dump"]["sha256"] == rep["sha256"]
    # The package dump is byte-identical raw evidence.
    assert (pkg_dir / "dump.bin").read_bytes() == data
    # The stored analysis in the package keeps the raw verdict.
    stored = json.loads((pkg_dir / "analysis.json").read_text())
    assert sanitize.contains_raw_controls(stored["verdict"])
    # Reopen: importing the package succeeds and keeps the raw text.
    summary = casepkg.import_case_package(pkg_dir, tmp_path / "imp.db")
    assert summary["analysis_runs"] >= 1
    conn2 = schema.connect(tmp_path / "imp.db")
    row = conn2.execute(
        "SELECT result_json FROM analysis_run ORDER BY id DESC"
        " LIMIT 1").fetchone()
    reopened = json.loads(row[0])
    assert reopened["verdict"] == stored["verdict"]
    assert _no_raw_controls(report.render_text(reopened))
    conn2.close()
