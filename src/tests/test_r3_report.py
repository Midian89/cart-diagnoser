"""Round 3, item 6: report repairer-readiness.

Both golden reports follow the fixed answer-first section order,
match the structured analysis, keep sanitization, and contain no
unsupported repair instruction: Red Zone's next step is the board
identification investigation (never an invented pin measurement);
Batman's distinguishes the 7 photo-inferred routes from the 4
unverified via locations.
"""

import re
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DUMPS = ROOT / "reference-dumps"

from cartdiag import cli, report as reportmod, service  # noqa: E402

SECTIONS = list(reportmod.SECTION_ORDER)


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    db = tmp_path_factory.mktemp("r3r") / "t.db"
    c = cli.ensure_db(db)
    cli.populate_catalogue(c)
    return c


@pytest.fixture(scope="module")
def texts(conn):
    out = {}
    for name in ("BatmanSG.md", "RedZone.md"):
        data = (DUMPS / name).read_bytes()
        result = service.diagnose_dump(conn, data, file_name=name,
                                       dumps_dir=DUMPS)
        out[name] = (result, reportmod.render_text(result["report"]))
    return out


def _positions(text):
    return [text.index("\n" + s + "\n") for s in SECTIONS]


def test_section_order_both_reports(texts):
    for name, (_result, text) in texts.items():
        pos = _positions(text)
        assert pos == sorted(pos), name
        # The verdict (diagnosis summary) precedes everything else.
        assert text.index("DIAGNOSIS SUMMARY") < \
            text.index("OBSERVED DUMP FINDINGS")


def test_redzone_next_step_is_board_identification(texts):
    result, text = texts["RedZone.md"]
    steps = result["report"]["next_steps"]
    assert steps[0].startswith("Identify the board")
    # No pin measurement is prescribed against an unestablished map.
    assert "Resistance matrix: every faulty net" not in text
    assert "Continuity from each faulty ROM pin" not in text
    assert "do not measure ROM pins against a pin map" in text
    nxt = text.split("SUGGESTED NEXT MEASUREMENT OR INVESTIGATION")[1]
    assert "Identify the board from the physical cartridge FIRST" \
        in nxt


def test_batman_report_distinguishes_route_evidence(texts):
    result, text = texts["BatmanSG.md"]
    assert "7 of 11 faulty nets route on photo-inferred paths" in text
    assert "4 cross the board through via locations that are NOT " \
           "verified" in text
    scope_line = next(l for l in text.splitlines()
                      if l.startswith("Evidence scope:"))
    for net in ("D12", "D13", "D14", "D15"):
        assert net in scope_line.split("unverified via paths:")[1]
    for net in ("D4", "D5", "D6", "D7"):
        assert net in scope_line.split("unverified via paths:")[0]
    # The established-board bench path is intact.
    assert "Resistance matrix: every faulty net" in text
    assert "Continuity from each faulty ROM pin" in text


def test_reports_match_structured_analysis(texts):
    for name, (result, text) in texts.items():
        rep = result["report"]
        for bit in rep["constant_zero_data_bits"]:
            assert bit in text
        ident = rep["identification_summary"]
        if ident["status"] == "exact":
            assert "Identification: exact" in text
        else:
            assert ("Identification: %s" % ident["status"]) in text
        assert rep["sha256"] in text
        assert ("engine %s" % rep["versions"]["engine"]) in text


def test_reports_keep_sanitization(texts):
    for name, (_result, text) in texts.items():
        bad = [ch for ch in text
               if ord(ch) < 0x20 and ch not in "\n\t"]
        assert not bad, (name, bad[:5])
        assert "\x00" not in text


def test_report_carries_versions_and_reproducibility(texts):
    for name, (_result, text) in texts.items():
        tail = text.split("ACQUISITION, HASHES AND REPRODUCIBILITY")[1]
        assert "SHA-256:" in tail
        assert "dataset no-intro-genesis-2026.11.14" in tail
        assert re.search(r"schema 2", tail)
