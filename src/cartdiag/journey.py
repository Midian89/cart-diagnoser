"""The one-action dump-to-diagnosis journey (Round 3, item 1).

From a selected dump file, ONE call runs the whole sequence with
no further intervention:

  validate (existence / readability / format / size, through the
  acquisition state machine's file-import path)
  -> preserve the original bytes + hash under the app home
  -> create/select the case (service layer)
  -> shared analysis service (identification and board
     applicability resolve independently inside it)
  -> claim authorization (inside the service)
  -> the correct visual is generated (physical map view model when
     the board is established, logical view when it is not)
  -> report generated
  -> case saved (analysis persisted by the service, then a
     transactional case-package commit)
  -> completion summary presented (cartdiag.summary)

A validation failure produces an acquisition summary, never a
diagnosis. A report-render failure never erases the saved
analysis. A case-commit failure is reported in the summary as
prominent and recoverable; the analysis remains in the dataset.
"""

import hashlib
import shutil
from pathlib import Path

from . import report as reportmod
from . import service, summary as summarymod
from .acquisition import AcquisitionSession


def preserve_dump(src_path, acquired_dir):
    """Copy the original dump into the app home's acquired store,
    byte-identical, and return the preserved path. A name collision
    with different bytes goes into a hash-named subfolder; the
    original file is never modified."""
    src = Path(src_path)
    acquired_dir = Path(acquired_dir)
    acquired_dir.mkdir(parents=True, exist_ok=True)
    data = src.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    target = acquired_dir / src.name
    if target.exists():
        if hashlib.sha256(target.read_bytes()).hexdigest() == digest:
            return target
        target = acquired_dir / digest[:8] / src.name
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists() and \
                hashlib.sha256(target.read_bytes()).hexdigest() == digest:
            return target
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(target)
    return target


def diagnose_dump_file(conn, path, home, rig_id=None, progress=None,
                       dumps_dir=None, commit=True):
    """Run the one-action journey for one dump file.

    Returns a dict: {outcome, preserved_path, result, report_text,
    report_status, case_save, summary, summary_text}. `result` is
    the service result (None when validation failed)."""
    home = Path(home)
    path = Path(path)
    session = AcquisitionSession()
    outcome = session.run_file_import(path)
    if outcome.status != "complete":
        summ = summarymod.build_summary(
            acquisition_status=outcome.status,
            acquisition_detail=outcome.detail,
            result=None)
        return {"outcome": outcome, "preserved_path": None,
                "result": None, "report_text": None,
                "report_status": {"status": "not_run",
                                  "detail": "no diagnosis ran"},
                "case_save": {"status": "not_run",
                              "detail": "no diagnosis ran"},
                "summary": summ,
                "summary_text": summarymod.render_summary_text(summ)}

    preserved = preserve_dump(path, home / "acquired")
    data = preserved.read_bytes()
    result = service.diagnose_dump(
        conn, data, file_name=path.name, dumps_dir=dumps_dir,
        rig_id=rig_id, progress=progress)

    # Report generation happens AFTER the service persisted the
    # analysis: a render failure cannot erase the saved analysis.
    try:
        text = reportmod.render_text(result["report"])
        report_status = {"status": "generated",
                         "detail": "text report rendered"}
    except Exception as exc:  # noqa: BLE001 -- reported, not hidden
        text = None
        report_status = {"status": "failed",
                         "detail": "%s: %s" % (type(exc).__name__, exc)}

    case_save = {"status": "not_run", "detail": "commit disabled"}
    if commit:
        from . import casecommit
        try:
            committed = casecommit.commit_case(
                conn, result["case_id"], home / "cases",
                preserved.parent)
            case_save = {"status": "committed",
                         "detail": "case package committed",
                         "package_dir": committed["package_dir"]}
        except Exception as exc:  # noqa: BLE001 -- surfaced in summary
            stage = getattr(exc, "stage", None)
            case_save = {
                "status": "failed",
                "detail": ("stage %s: %s" % (stage, exc)) if stage
                          else str(exc),
                "package_dir": None,
            }

    dump_info = {"file_name": path.name,
                 "size_bytes": len(data),
                 "sha256": hashlib.sha256(data).hexdigest(),
                 "complete": True}
    summ = summarymod.build_summary(
        acquisition_status="complete",
        acquisition_detail=(
            "file import: validated and preserved at %s" % preserved),
        dump_info=dump_info, result=result,
        report_status=report_status, case_save=case_save)
    return {"outcome": outcome, "preserved_path": preserved,
            "result": result, "report_text": text,
            "report_status": report_status, "case_save": case_save,
            "summary": summ,
            "summary_text": summarymod.render_summary_text(summ)}
