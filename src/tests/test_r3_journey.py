"""Round 3, item 1: the one-action dump-to-diagnosis journey.

The gate is a GUI-LEVEL journey (through the view model the window
drives, and through cartdiag.journey which it calls) for BOTH
golden dumps: one action runs validate -> preserve -> case ->
analysis -> authorization -> visual -> report -> case save ->
summary, with no further intervention.
"""

import hashlib
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DUMPS = ROOT / "reference-dumps"

from cartdiag import cli, guivm, journey  # noqa: E402

DEAD_PINS = {22, 23, 24, 25, 26, 27, 28, 29, 32, 34, 35}
REDZONE_SHA = ("97be04c3e64b1e3e6f62fa889f3a2e907b42cc5b75b713f7"
               "e48ae45c91dba476")


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    db = tmp_path_factory.mktemp("r3j") / "t.db"
    c = cli.ensure_db(db)
    cli.populate_catalogue(c)
    return c


@pytest.fixture()
def home(tmp_path):
    h = tmp_path / "home"
    (h / "reference-dumps").mkdir(parents=True)
    for name in ("BatmanSG.md", "RedZone.md", "Sonic2SG.md"):
        shutil.copy(DUMPS / name, h / "reference-dumps" / name)
    return h


def _journey(conn, home, name):
    return journey.diagnose_dump_file(
        conn, DUMPS / name, home, dumps_dir=DUMPS)


def test_batman_journey_end_to_end(conn, home):
    out = _journey(conn, home, "BatmanSG.md")
    assert out["outcome"].status == "complete"
    result = out["result"]
    assert result is not None
    rep = result["report"]
    # Board established, 11-line cluster, 22 authorized claims,
    # evidence statuses preserved.
    bapp = rep["board_applicability"]
    assert bapp["state"] == "established"
    assert bapp["board_model_number"] == "171-5703"
    cluster = rep["spatial_cluster"]
    assert set(cluster["faulty_pins"]) == DEAD_PINS
    assert len(rep["claims"]) == 22
    scope = rep["evidence_scope"]
    assert len(scope["photo_inferred_route_nets"]) == 7
    assert len(scope["via_unverified_nets"]) == 4
    # Visual: physical map.
    vm = result["map_view_model"]
    assert vm["state"] == "physical_diagnosis_complete"
    assert vm["geometry"] is not None
    # Report generated; case saved (analysis + committed package).
    assert out["report_status"]["status"] == "generated"
    assert out["report_text"]
    assert out["case_save"]["status"] == "committed"
    pkg = Path(out["case_save"]["package_dir"])
    assert (pkg / "case.sqlite").exists()
    assert (pkg / "dump.bin").exists()
    # Original preserved byte-identically under the home.
    preserved = out["preserved_path"]
    assert preserved.exists()
    assert hashlib.sha256(preserved.read_bytes()).hexdigest() == \
        hashlib.sha256((DUMPS / "BatmanSG.md").read_bytes()).hexdigest()
    # Summary agrees.
    s = out["summary"]
    assert s["kind"] == "diagnosis"
    assert s["physical_diagnosis"]["status"] == "complete"
    assert s["visual"] == {"kind": "physical_map", "available": True}
    assert s["case_save"]["status"] == "committed"


def test_redzone_journey_end_to_end(conn, home):
    out = _journey(conn, home, "RedZone.md")
    assert out["outcome"].status == "complete"
    result = out["result"]
    rep = result["report"]
    assert rep["constant_zero_data_bits"] == \
        ["D%d" % i for i in range(8, 16)]
    assert set(rep["alias"]["bits"]) == {9, 10, 18, 19, 20}
    assert rep["sha256"] == REDZONE_SHA
    ident = rep["identification_summary"]
    assert ident["status"] == "partial"
    assert ident["best"].startswith("Red Zone")
    # Board unresolved: zero physical claims, logical view instead.
    assert rep["board_applicability"]["state"] == "unassigned"
    assert rep["claims"] == []
    assert rep["spatial_cluster"] is None
    assert rep["logical_view"] is not None
    vm = result["map_view_model"]
    assert vm["geometry"] is None
    assert vm["state"] == "dump_available"
    s = out["summary"]
    assert s["physical_diagnosis"]["status"] == \
        "unavailable_board_unresolved"
    assert "not a confirmed physical diagnosis" in s["headline"]
    assert out["case_save"]["status"] == "committed"


def test_journey_reopen_reproduces_fingerprint_and_visual(conn, home):
    vm = guivm.AppViewModel(conn=conn)
    first = vm.diagnose_file(DUMPS / "BatmanSG.md", home=home)
    fp1 = first["result"]["case_fingerprint"]
    map1 = vm.map_vm
    dump = vm.recent_case_dump(home, first["result"]["case_id"])
    assert dump is not None
    second = vm.diagnose_file(dump, home=home)
    assert second["result"]["case_fingerprint"] == fp1
    assert vm.map_vm.state == map1.state
    assert vm.map_vm.faulty_pins == map1.faulty_pins
    assert vm.map_vm.geometry is not None


def test_journey_no_prior_case_influence(conn, home):
    _journey(conn, home, "BatmanSG.md")
    out = _journey(conn, home, "RedZone.md")
    rep = out["result"]["report"]
    assert rep["claims"] == []
    assert "171-5703" not in out["report_text"]


def test_journey_validation_failures(conn, home, tmp_path):
    missing = journey.diagnose_dump_file(
        conn, tmp_path / "nope.md", home, dumps_dir=DUMPS)
    assert missing["result"] is None
    assert missing["summary"]["kind"] == "acquisition"
    assert missing["outcome"].failure_reason == "file_missing"

    empty = tmp_path / "empty.md"
    empty.write_bytes(b"")
    out = journey.diagnose_dump_file(conn, empty, home,
                                     dumps_dir=DUMPS)
    assert out["result"] is None
    assert out["outcome"].status == "invalid_output"
    assert out["outcome"].failure_reason == "empty_file"

    txt = tmp_path / "notes.txt"
    txt.write_bytes(b"hello")
    out = journey.diagnose_dump_file(conn, txt, home, dumps_dir=DUMPS)
    assert out["result"] is None
    assert out["outcome"].status == "invalid_output"
    assert out["outcome"].failure_reason == "unsupported_format"


def test_gui_level_journey_via_viewmodel(conn, home):
    vm = guivm.AppViewModel(conn=conn)
    out = vm.diagnose_file(DUMPS / "BatmanSG.md", home=home)
    assert out["result"] is not None
    assert vm.completion_summary is not None
    assert vm.map_vm.state == "physical_diagnosis_complete"
    assert "171-5703" in vm.findings.board_line
    assert vm.summary_text.startswith("COMPLETION SUMMARY")
    # And the Red Zone journey through the same view model:
    out2 = vm.diagnose_file(DUMPS / "RedZone.md", home=home)
    assert out2["result"] is not None
    assert vm.map_vm.geometry is None
    assert vm.completion_summary["physical_diagnosis"]["status"] == \
        "unavailable_board_unresolved"


def test_home_model_answers_the_three_questions(conn, home):
    vm = guivm.AppViewModel(conn=conn)
    model = vm.home_model(home)
    assert model["primary_action"] == "Diagnose a dump"
    assert "guided fallback" in model["fallback_label"]
    assert "not yet available" in model["native_note"]
    assert model["reader_status"]["state"] in (
        "detected", "unavailable", "not_configured")
    assert model["recent_cases"] == []
    # After a journey commits a case, it appears as a recent case.
    vm.diagnose_file(DUMPS / "BatmanSG.md", home=home)
    model = vm.home_model(home)
    assert len(model["recent_cases"]) == 1
    assert "Batman" in model["recent_cases"][0]["title"]
