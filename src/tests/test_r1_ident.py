"""Round 1 stress-test, item 6: identification explanation + status.

The catalogue ranking must explain itself: candidate-set sizes, the
filter basis, evidence used and excluded (hashes are never scored),
what would distinguish the top two candidates, and score semantics
(ranking/similarity scores -- NOT probabilities). The report carries
one coherent identification story as its headline.
"""

from pathlib import Path

import pytest

from cartdiag import (datimport, engine, identify, importer, report,
                      schema, service)
from cartdiag.viewmodels import FindingsViewModel

ROOT = Path(__file__).resolve().parents[2]
DUMPS = ROOT / "reference-dumps"
BATMAN_DIR = Path.home() / "workspace" / "retroblaster" / "batman"
DAT = ROOT / "data" / "dat" / "Sega - Mega Drive - Genesis.dat"


@pytest.fixture(scope="module")
def db_path(tmp_path_factory):
    path = tmp_path_factory.mktemp("r1ident") / "cartdiag.db"
    conn = schema.connect(path)
    schema.create_schema(conn)
    importer.import_all(conn, DUMPS, BATMAN_DIR)
    datimport.import_dat(conn, DAT, "Sega Genesis", "SEGA")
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


# ------------------------------------------------------- explanation

@pytest.mark.skipif(not DAT.exists(), reason="No-Intro DAT not present")
def test_red_zone_explanation_completeness(conn, redzone):
    analysis = engine.analyze_dump(redzone)
    ranked = identify.rank_catalogue_candidates(conn, redzone, analysis)
    # Existing fields/values are unchanged.
    assert ranked["state"] == "provisional"
    assert ranked["best"].startswith("Red Zone")
    assert ranked["candidates"][0]["agreement"] == pytest.approx(0.929,
                                                                 abs=0.001)
    # New status mapping.
    assert ranked["result_status"] == "partial"

    expl = ranked["explanation"]
    cs = expl["candidate_set"]
    assert cs["catalogue_total"] == 2800
    assert cs["size_matched"] == 563
    assert "size" in cs["filter_basis"]
    assert "filter" in cs["filter_basis"]

    assert "header_title" in expl["evidence_used"]
    excluded_items = [e["item"] for e in expl["evidence_excluded"]]
    assert any("hash" in item.lower() and "CRC32" in item
               for item in excluded_items)
    assert all(e["reason"] for e in expl["evidence_excluded"])

    dist = expl["distinguishing"]
    assert dist["top"].startswith("Red Zone")
    assert dist["runner_up"] is not None
    assert not dist["runner_up"].startswith("Red Zone")
    assert dist["score_gap"] == ranked["separation"]
    assert dist["fields_compared"] == ["header_title", "header_serial"]
    sentence = dist["what_would_distinguish"]
    assert "title" in sentence and "serial" in sentence
    assert "alive" in sentence

    assert "NOT probabilities" in expl["score_semantics"]


# ------------------------------------------------- headline coherence

@pytest.mark.skipif(not DAT.exists(), reason="No-Intro DAT not present")
def test_red_zone_report_headline_is_the_catalogue_story(conn, redzone):
    result = service.diagnose_dump(
        conn, redzone, file_name="RedZone.md", dumps_dir=DUMPS,
        rig_id="test-rig-pc")
    rep = result["report"]
    summary = rep["identification_summary"]
    assert summary["status"] == "partial"
    assert summary["best"].startswith("Red Zone")
    assert summary["source"] == "No-Intro catalogue ranking"
    assert summary["score"] == pytest.approx(0.929, abs=0.001)
    assert summary["score_label"] == \
        "ranking score (similarity, not a probability)"

    text = report.render_text(rep)
    headline = next(l for l in text.splitlines()
                    if l.startswith("Identification:"))
    assert "partial" in headline
    assert "Red Zone" in headline
    assert "ranking score" in headline
    assert "not a probability" in headline
    # The byte-matcher section carries its method label and no longer
    # reads as the report's identification verdict.
    assert "REFERENCE MATCHING (registered byte references)" in text
    assert "PARTIAL IDENTIFICATION" not in text
    # Catalogue scores are labelled as ranking scores.
    assert "ranking score 0.929" in text

    # The findings view model takes its state from the summary.
    vm = FindingsViewModel.from_report(rep)
    assert vm.identification_state == "partial"


def test_batman_report_headline_is_exact(conn, batman):
    result = service.diagnose_dump(
        conn, batman, file_name="BatmanSG.md", dumps_dir=DUMPS,
        rig_id="test-rig-pc")
    rep = result["report"]
    summary = rep["identification_summary"]
    assert summary["status"] == "exact"
    assert summary["best"] == "Batman"
    assert summary["source"] == \
        "sha256 fingerprint of a registered reference"
    assert summary["score"] is None
    text = report.render_text(rep)
    headline = next(l for l in text.splitlines()
                    if l.startswith("Identification:"))
    assert "exact" in headline and "Batman" in headline
    assert "sha256 fingerprint" in headline
    vm = FindingsViewModel.from_report(rep)
    assert vm.identification_state == "exact"


# ------------------------------------------------------ DAT handling

@pytest.mark.skipif(not DAT.exists(), reason="No-Intro DAT not present")
def test_dat_import_is_idempotent(tmp_path):
    conn = schema.connect(tmp_path / "dat.db")
    schema.create_schema(conn)
    stats1 = datimport.import_dat(conn, DAT, "Sega Genesis", "SEGA")
    assert stats1["roms"] == 2800
    refs_before = conn.execute(
        "SELECT COUNT(*) FROM rom_reference").fetchone()[0]
    prints_before = {(r[0], r[1]) for r in conn.execute(
        "SELECT id, sha256 FROM rom_fingerprint")}
    assert prints_before

    stats2 = datimport.import_dat(conn, DAT, "Sega Genesis", "SEGA")
    assert stats2["games"] == 0
    assert stats2["roms"] == 0
    refs_after = conn.execute(
        "SELECT COUNT(*) FROM rom_reference").fetchone()[0]
    prints_after = {(r[0], r[1]) for r in conn.execute(
        "SELECT id, sha256 FROM rom_fingerprint")}
    assert refs_after == refs_before
    assert prints_after == prints_before
    conn.close()


# -------------------------------------------------- damaged fixture

@pytest.mark.skipif(not DAT.exists(), reason="No-Intro DAT not present")
def test_damaged_red_zone_is_not_identified(conn, redzone):
    """Scramble the surviving evidence: zero the odd-offset bytes in
    the header span 0x120:0x18E -- the low-lane positions Red Zone's
    fault left informative. With the surviving title/serial
    characters gone, no candidate may be identified."""
    damaged = bytearray(redzone)
    for i in range(0x120, 0x18E):
        if i % 2 == 1:
            damaged[i] = 0
    damaged = bytes(damaged)
    analysis = engine.analyze_dump(damaged)
    ranked = identify.rank_catalogue_candidates(conn, damaged, analysis)
    assert ranked["state"] == "not_identified"
    assert ranked["result_status"] == "unknown"
    assert ranked["best"] is None
