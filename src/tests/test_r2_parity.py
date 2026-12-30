"""Round 2, item 5: GUI/headless evidence parity.

Known Round 1 defect: the GUI worker passed dumps_dir=home/"dumps"
(nonexistent in dist homes; the real folder is reference-dumps), so
GUI diagnoses silently lacked byte references. The service layer now
resolves the canonical dumps directory for every caller, and the
result carries a complete evidence bundle. These tests prove the
headless service call and the GUI-path-equivalent call (through
guivm.AppViewModel.diagnose_bytes with the GUI's own dumps_dir
argument) produce identical claim IDs, evidence IDs, byte
references, authorization decisions and case fingerprints -- for
Batman and for Red Zone.
"""

import shutil
from pathlib import Path

import pytest

from cartdiag import cli, guivm, importer, schema, service

ROOT = Path(__file__).resolve().parents[2]
DUMPS = ROOT / "reference-dumps"
BATMAN_DIR = Path.home() / "workspace" / "retroblaster" / "batman"
DAT = ROOT / "data" / "dat" / "Sega - Mega Drive - Genesis.dat"

CASES = ["BatmanSG.md", "RedZone.md"]


def build_conn(path):
    conn = schema.connect(path)
    schema.create_schema(conn)
    importer.import_all(conn, DUMPS, BATMAN_DIR)
    cli.populate_catalogue(conn)
    return conn


@pytest.fixture()
def gui_home(tmp_path):
    """A dist-style application home: reference-dumps present, the
    GUI's legacy "dumps" folder absent."""
    home = tmp_path / "home"
    shutil.copytree(DUMPS, home / "reference-dumps")
    assert not (home / "dumps").exists()
    return home


def _parity_fields(result):
    ev = result["evidence"]
    return {
        "claim_ids": sorted(c["claim_id"] for c in ev["claims"]),
        "evidence_ids": sorted(r["evidence_id"]
                               for r in ev["byte_range_refs"]),
        "byte_references": sorted(
            [s["source_file_name"], s["sha256"], s["status"]]
            for s in ev["byte_references"]),
        "byte_reference_status": ev["byte_reference_status"],
        "authorized": ev["authorization"]["authorized_claim_ids"],
        "rejected": ev["authorization"]["rejected_claim_ids"],
        "case_fingerprint": result["case_fingerprint"],
        "identification": ev["identification_summary"],
        "versions": ev["versions"],
    }


@pytest.mark.skipif(not DAT.exists(), reason="No-Intro DAT not present")
@pytest.mark.parametrize("file_name", CASES)
def test_gui_headless_parity(tmp_path, gui_home, file_name):
    data = (DUMPS / file_name).read_bytes()

    headless_conn = build_conn(tmp_path / "headless.db")
    headless = service.diagnose_dump(
        headless_conn, data, file_name=file_name, dumps_dir=DUMPS,
        rig_id="parity-rig")
    headless_conn.close()

    # The GUI path exactly as gui.py drives it: AppViewModel with
    # dumps_dir=home/"dumps" (the folder that does not exist).
    gui_conn = build_conn(tmp_path / "gui.db")
    vm = guivm.AppViewModel(conn=gui_conn, rig_id="parity-rig")
    gui_result = vm.diagnose_bytes(
        data, file_name, dumps_dir=str(gui_home / "dumps"))
    gui_conn.close()

    assert _parity_fields(gui_result) == _parity_fields(headless)
    # The GUI path really did resolve the canonical folder.
    assert gui_result["dumps_dir"] == str(gui_home / "reference-dumps")
    # References registered from other folders (the Batman bench
    # directory) are not in reference-dumps: they are explicitly
    # unavailable WITH a reason, identically on both paths -- the
    # in-folder references are available on both.
    statuses = gui_result["evidence"]["byte_references"]
    assert any(s["status"] == "available" for s in statuses)
    assert all(s["status"] == "available" or s["reason"]
               for s in statuses)


@pytest.mark.skipif(not DAT.exists(), reason="No-Intro DAT not present")
@pytest.mark.parametrize("file_name", CASES)
def test_evidence_bundle_completeness(tmp_path, file_name):
    conn = build_conn(tmp_path / "bundle.db")
    data = (DUMPS / file_name).read_bytes()
    result = service.diagnose_dump(
        conn, data, file_name=file_name, dumps_dir=DUMPS,
        rig_id="parity-rig")
    ev = result["evidence"]
    # Case / acquisition identity + dump reference and hash.
    assert ev["case_id"] == result["case_id"]
    assert ev["acquisition_id"] == result["acquisition_id"]
    assert ev["dump"]["sha256"] == result["report"]["sha256"]
    assert ev["dump"]["size_bytes"] == len(data)
    # Every byte-range reference points at an existing artifact and
    # a valid range within it.
    assert ev["byte_range_refs"]
    for ref in ev["byte_range_refs"]:
        assert ref["status"] == "available"
        lo, hi = ref["range"]
        assert 0 <= lo < hi
        if ref.get("path"):
            artifact = Path(ref["path"])
            assert artifact.exists()
            assert hi <= artifact.stat().st_size
    # Findings + provenance, applicability + authorization, versions.
    for claim in ev["claims"]:
        assert claim["claim_id"] and claim["evidence_refs"]
        assert claim["authorization"]["authorized"] is True
    assert ev["applicability"]["state"] in (
        "established", "unassigned")
    assert ev["versions"]["engine"] == "2.0.0"
    assert ev["versions"]["dataset"]
    assert ev["artifacts"]["case_id"] == result["case_id"]
    conn.close()


def test_missing_references_are_explicit_never_silent(tmp_path):
    """An empty (existing) dumps folder: every registered reference
    is reported unavailable with a reason, and the strict entry
    point raises the typed failure."""
    conn = build_conn(tmp_path / "missing.db")
    data = (DUMPS / "RedZone.md").read_bytes()
    empty = tmp_path / "empty-dumps"
    empty.mkdir()
    result = service.diagnose_dump(
        conn, data, file_name="RedZone.md", dumps_dir=empty,
        rig_id="parity-rig")
    ev = result["evidence"]
    assert ev["byte_references"]
    assert ev["byte_reference_status"] == "unavailable"
    assert all(s["status"] == "unavailable" and s["reason"]
               for s in ev["byte_references"])
    with pytest.raises(service.ByteReferenceUnavailableError):
        service.require_byte_references(conn, empty)
    conn.close()


def test_resolve_dumps_dir_gui_shape(tmp_path):
    home = tmp_path / "home"
    (home / "reference-dumps").mkdir(parents=True)
    assert service.resolve_dumps_dir(home / "dumps") == \
        home / "reference-dumps"
    assert service.resolve_dumps_dir(home / "reference-dumps") == \
        home / "reference-dumps"
    assert service.resolve_dumps_dir(DUMPS) == DUMPS
