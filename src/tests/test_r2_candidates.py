"""Round 2, item 6: exact-match candidate hygiene fixtures.

State-specific DISPLAY policy (identify.candidate_display), shared
by report and GUI, presentation-only: exact -> exact result +
variant/region distinctions only; partial -> ranked alternatives +
evidence; ambiguous -> competing candidates + what separates them;
no match -> unknown with explanation. The catalogue and stored
evidence are never filtered.
"""

from pathlib import Path

import pytest

from cartdiag import cli, identify, importer, report, schema, service

ROOT = Path(__file__).resolve().parents[2]
DUMPS = ROOT / "reference-dumps"
BATMAN_DIR = Path.home() / "workspace" / "retroblaster" / "batman"
DAT = ROOT / "data" / "dat" / "Sega - Mega Drive - Genesis.dat"


def _cand(name, agreement, **kw):
    d = {"name": name, "agreement": agreement,
         "title_agreement": agreement, "serial_agreement": None,
         "evidence_used": ["size", "header_title"],
         "evidence_missing": ["header_serial"]}
    d.update(kw)
    return d


# ------------------------------------------------------- pure fixtures

def test_exact_shows_only_exact_and_variants():
    catalogue = {
        "state": "not_identified", "result_status": "unknown",
        "best": None, "source": "no-intro-catalogue",
        "candidates": [
            _cand("Batman (USA)", 0.42),          # variant, evidence
            _cand("Batman (Europe)", 0.0),        # variant, no evidence
            _cand("Unrelated Game (USA)", 0.0),   # zero-score unrelated
            _cand("Another Title (Japan)", 0.87),  # unrelated, scored
        ],
    }
    disp = identify.candidate_display(
        summary={"status": "exact", "best": "Batman"},
        fingerprint={"game_title": "Batman"}, catalogue=catalogue)
    assert disp["state"] == "exact"
    names = [c["name"] for c in disp["candidates"]]
    assert names[0] == "Batman"
    assert disp["candidates"][0]["kind"] == "exact"
    assert "Batman (USA)" in names
    assert "Batman (Europe)" not in names      # no evidence of its own
    assert "Unrelated Game (USA)" not in names  # zero-score unrelated
    assert "Another Title (Japan)" not in names  # unrelated at exact


def test_partial_shows_ranked_alternatives_with_evidence():
    catalogue = {
        "state": "provisional", "result_status": "partial",
        "best": "Red Zone (USA, Europe)", "source": "no-intro-catalogue",
        "candidates": [
            _cand("Red Zone (USA, Europe)", 0.929),
            _cand("Some Other Game (USA)", 0.31),
            _cand("Zero Evidence (USA)", 0.0),
        ],
    }
    disp = identify.candidate_display(
        summary={"status": "partial"}, catalogue=catalogue)
    assert disp["state"] == "partial"
    names = [c["name"] for c in disp["candidates"]]
    assert names == ["Red Zone (USA, Europe)", "Some Other Game (USA)"]
    for c in disp["candidates"]:
        assert c["kind"] == "ranked"
        assert "header_title" in c["evidence_used"]
        assert c["score_label"].startswith("ranking score")


def test_ambiguous_shows_competing_and_separator():
    catalogue = {
        "state": "multiple_candidates", "result_status": "ambiguous",
        "best": "Game A (USA)", "source": "no-intro-catalogue",
        "candidates": [
            _cand("Game A (USA)", 0.95),
            _cand("Game B (USA)", 0.93),
            _cand("Game C (USA)", 0.40),
        ],
        "explanation": {"distinguishing": {
            "what_would_distinguish": "a read with D8-D15 alive "
            "would expose the full title and serial characters"}},
    }
    disp = identify.candidate_display(
        summary={"status": "ambiguous"}, catalogue=catalogue)
    assert disp["state"] == "ambiguous"
    names = [c["name"] for c in disp["candidates"]]
    assert names == ["Game A (USA)", "Game B (USA)"]
    assert all(c["kind"] == "competing" for c in disp["candidates"])
    assert "alive" in disp["what_separates"]


def test_unknown_shows_no_candidates_with_explanation():
    catalogue = {
        "state": "not_identified", "result_status": "unknown",
        "best": None, "source": "no-intro-catalogue",
        "reason": "best catalogue candidate scores 0.123 (< 0.9)",
        "candidates": [_cand("Weak (USA)", 0.123)],
    }
    disp = identify.candidate_display(
        summary={"status": "unknown"}, catalogue=catalogue)
    assert disp["state"] == "unknown"
    assert disp["candidates"] == []
    assert "0.123" in disp["explanation"]


# --------------------------------------------------- service integration

@pytest.fixture()
def conn(tmp_path):
    c = schema.connect(tmp_path / "r2cand.db")
    schema.create_schema(c)
    importer.import_all(c, DUMPS, BATMAN_DIR)
    cli.populate_catalogue(c)
    yield c
    c.close()


@pytest.mark.skipif(not DAT.exists(), reason="No-Intro DAT not present")
def test_batman_exact_display_and_report_hygiene(conn):
    data = (DUMPS / "BatmanSG.md").read_bytes()
    result = service.diagnose_dump(
        conn, data, file_name="BatmanSG.md", dumps_dir=DUMPS,
        rig_id="r2-rig")
    rep = result["report"]
    disp = rep["candidate_display"]
    assert disp["state"] == "exact"
    assert disp["candidates"][0]["name"] == "Batman"
    # No zero-score candidate is displayed, from either source.
    assert all((c["score"] or 0) > 0 or c["kind"] == "exact"
               for c in disp["candidates"])
    # Presentation-only: the stored catalogue ranking is untouched
    # (it still holds its full candidate list, zero scores included).
    stored = rep["catalogue_identification"]["candidates"]
    assert len(stored) > len(disp["candidates"])
    assert any(c["agreement"] == 0 for c in stored)
    # The rendered report has no catalogue section full of unrelated
    # zero-score titles for an exact match.
    text = report.render_text(rep)
    if "CATALOGUE IDENTIFICATION" in text:
        section = text.split("CATALOGUE IDENTIFICATION")[1]
        assert "ranking score 0.000" not in section


@pytest.mark.skipif(not DAT.exists(), reason="No-Intro DAT not present")
def test_redzone_partial_display_and_report(conn):
    data = (DUMPS / "RedZone.md").read_bytes()
    result = service.diagnose_dump(
        conn, data, file_name="RedZone.md", dumps_dir=DUMPS,
        rig_id="r2-rig")
    rep = result["report"]
    disp = rep["candidate_display"]
    assert disp["state"] == "partial"
    cat_entries = [c for c in disp["candidates"]
                   if c["origin"] == "catalogue"]
    assert cat_entries[0]["name"].startswith("Red Zone")
    assert all(c["score"] > 0 for c in cat_entries)
    text = report.render_text(rep)
    assert "ranking score 0.929" in text
    # Map view model shows the same policy-filtered catalogue list.
    vm_names = [c["name"] for c in
                result["map_view_model"]["identification_candidates"]]
    assert vm_names == [c["name"] for c in cat_entries]
