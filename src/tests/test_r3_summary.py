"""Round 3, item 4: completion-summary truthfulness.

One authoritative summary per run; every statement traces to a
finding/status; the two golden summaries are distinct and accurate;
an acquisition failure is never presented as a diagnosis; a
report failure does not erase a saved analysis; a case-save
failure is prominent and recoverable.
"""

import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DUMPS = ROOT / "reference-dumps"

from cartdiag import casecommit, cli, journey, service  # noqa: E402
from cartdiag import summary as summarymod  # noqa: E402


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    db = tmp_path_factory.mktemp("r3s") / "t.db"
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


def _result(conn, name):
    data = (DUMPS / name).read_bytes()
    return service.diagnose_dump(conn, data, file_name=name,
                                 dumps_dir=DUMPS)


def test_batman_summary_is_accurate(conn):
    result = _result(conn, "BatmanSG.md")
    s = summarymod.build_summary(
        acquisition_status="complete", result=result,
        report_status={"status": "generated", "detail": ""},
        case_save={"status": "committed", "detail": ""})
    assert s["kind"] == "diagnosis"
    assert s["identification"]["status"] == "exact"
    assert s["board"]["state"] == "established"
    assert s["board"]["model_number"] == "171-5703"
    assert s["physical_diagnosis"]["status"] == "complete"
    assert "11 faulty pins" in s["physical_diagnosis"]["detail"]
    assert "7 photo-inferred" in s["physical_diagnosis"]["detail"]
    assert "4 unverified via" in s["physical_diagnosis"]["detail"]
    # The unknowns are exactly the four unverified via paths.
    via_unknowns = [u for u in s["unknowns"] if "via location" in u]
    assert len(via_unknowns) == 4
    assert s["visual"] == {"kind": "physical_map", "available": True}
    text = summarymod.render_summary_text(s)
    assert "Board: 171-5703 (established, exact_revision)" in text


def test_redzone_summary_never_reads_as_physical_diagnosis(conn):
    result = _result(conn, "RedZone.md")
    s = summarymod.build_summary(
        acquisition_status="complete", result=result,
        report_status={"status": "generated", "detail": ""},
        case_save={"status": "committed", "detail": ""})
    assert s["identification"]["status"] == "partial"
    assert s["board"]["state"] == "unassigned"
    assert s["physical_diagnosis"]["status"] == \
        "unavailable_board_unresolved"
    assert "not a confirmed physical diagnosis" in s["headline"]
    assert any("board identity" in u for u in s["unknowns"])
    assert s["visual"]["kind"] == "logical_view"
    text = summarymod.render_summary_text(s).lower()
    assert "board: not established" in text
    assert "171-5703" not in text


def test_summaries_agree_with_reports(conn):
    for name in ("BatmanSG.md", "RedZone.md"):
        result = _result(conn, name)
        rep = result["report"]
        s = summarymod.build_summary(
            acquisition_status="complete", result=result)
        faults = " ".join(s["principal_faults"])
        for bit in rep["constant_zero_data_bits"]:
            assert bit in faults
        assert s["identification"]["status"] == \
            rep["identification_summary"]["status"]
        assert s["board"]["state"] == \
            rep["board_applicability"]["state"]


def test_acquisition_failure_summary_is_not_a_diagnosis():
    s = summarymod.build_summary(
        acquisition_status="failed",
        acquisition_detail="no reader device found",
        result=None)
    assert s["kind"] == "acquisition"
    assert s["identification"] is None
    assert s["principal_faults"] == []
    text = summarymod.render_summary_text(s)
    assert "no diagnosis was run" in text


def test_report_failure_does_not_erase_saved_analysis(conn, home,
                                                      monkeypatch):
    from cartdiag import report as reportmod

    def _boom(rep):
        raise RuntimeError("render exploded")

    monkeypatch.setattr(reportmod, "render_text", _boom)
    out = journey.diagnose_dump_file(
        conn, DUMPS / "BatmanSG.md", home, dumps_dir=DUMPS)
    assert out["result"] is not None
    assert out["report_status"]["status"] == "failed"
    assert out["report_text"] is None
    # The analysis is saved anyway (service persistence ran first).
    n = conn.execute(
        "SELECT COUNT(*) FROM analysis_run WHERE case_id = ?",
        (out["result"]["case_id"],)).fetchone()[0]
    assert n >= 1
    assert any("rendered text report" in u
               for u in out["summary"]["unknowns"])


def test_case_save_failure_is_prominent_and_recoverable(conn, home,
                                                        monkeypatch):
    def _fail(conn_, case_id, store, dumps, fail_at=None):
        raise casecommit.CaseCommitError("index", case_id,
                                         "index write failed")

    monkeypatch.setattr(casecommit, "commit_case", _fail)
    out = journey.diagnose_dump_file(
        conn, DUMPS / "RedZone.md", home, dumps_dir=DUMPS)
    assert out["result"] is not None
    assert out["case_save"]["status"] == "failed"
    text = out["summary_text"]
    assert "Case save: failed" in text
    assert any("case save FAILED" in u
               for u in out["summary"]["unknowns"])
    # The diagnosis itself is intact and unaffected.
    assert out["summary"]["identification"]["status"] == "partial"
