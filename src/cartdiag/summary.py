"""Completion summary (Round 3, item 4).

ONE authoritative completion/error summary per run, built only
from recorded findings and statuses -- every statement traces to a
field of the analysis, the acquisition outcome, or a persistence
result, and the summary agrees with the report and the structured
data by construction (it is derived from them, never written
independently).

Shapes:
- A completed diagnosis (Batman shape): analysis complete, board
  established, physical diagnosis present with its evidence scope.
- A completed analysis whose board is unresolved (Red Zone shape):
  analysis complete, provisional candidate, board localization
  UNAVAILABLE. It never reads as a confirmed physical diagnosis.
- An acquisition failure: an ACQUISITION summary, explicitly not a
  diagnosis -- no identification, no faults, no board claims.
- A report-generation failure does not erase a saved analysis; a
  case-save failure is prominent and names its recovery.
"""

from .sanitize import sanitize_text


def _fault_lines(rep):
    out = []
    stuck0 = rep.get("constant_zero_data_bits") or []
    stuck1 = rep.get("constant_one_data_bits") or []
    if stuck0:
        out.append("data lines held at 0: " + ", ".join(stuck0))
    if stuck1:
        out.append("data lines held at 1: " + ", ".join(stuck1))
    alias = rep.get("alias") or {}
    if alias.get("bits"):
        out.append("address aliasing on byte address bit(s) %s "
                   "(mask %s; %s unique bytes)"
                   % (", ".join("A%d" % b for b in alias["bits"]),
                      alias.get("mask_hex"), alias.get("unique_bytes")))
    for p in rep.get("partial_alias") or []:
        out.append("partial aliasing on A%d (%d/%d block pairs)"
                   % (p["bit"], p["pairs_matching"], p["pairs_total"]))
    return out


def build_summary(*, acquisition_status, dump_info=None, result=None,
                  report_status=None, case_save=None,
                  acquisition_detail=None):
    """Assemble the completion summary dict.

    acquisition_status: the acquisition state machine's final state
    ("complete" / "partial" / "invalid_output" / "failed" / ...).
    dump_info: {"file_name", "size_bytes", "sha256", "complete"}.
    result: the service.diagnose_dump result dict, or None when no
    diagnosis ran (acquisition failure / invalid output).
    report_status: {"status": "generated"|"failed"|"not_run",
                    "detail": str}.
    case_save: {"status": "committed"|"failed"|"not_run",
                "detail": str, "package_dir": str|None}.
    """
    report_status = report_status or {"status": "not_run",
                                      "detail": ""}
    case_save = case_save or {"status": "not_run", "detail": ""}
    s = {
        "kind": "diagnosis" if result is not None else "acquisition",
        "acquisition_status": acquisition_status,
        "acquisition_detail": acquisition_detail,
        "dump": dump_info,
        "identification": None,
        "board": None,
        "principal_faults": [],
        "physical_diagnosis": {"status": "not_run", "detail": ""},
        "visual": {"kind": "none", "available": False},
        "report": report_status,
        "case_save": case_save,
        "unknowns": [],
        "headline": "",
    }
    s["electrical_interrogation"] = {
        "status": "unavailable",
        "detail": "Electrical interrogation unavailable with "
                  "current hardware (not run, not passed)"}
    if result is None:
        s["headline"] = (
            "Acquisition %s -- no diagnosis was run, and this is "
            "not a cartridge verdict. %s"
            % (acquisition_status, acquisition_detail or "")).strip()
        s["unknowns"].append(
            "everything about the cartridge: no valid dump was "
            "acquired, so no identification, fault or board "
            "statement exists for this attempt")
        return s

    rep = result["report"]
    ident = rep.get("identification_summary") or {}
    s["identification"] = {
        "status": ident.get("status", "unknown"),
        "best": ident.get("best"),
        "source": ident.get("source"),
        "score": ident.get("score"),
        "score_label": ident.get("score_label"),
    }
    bapp = rep.get("board_applicability") or {}
    established = bapp.get("state") == "established"
    s["board"] = {
        "state": bapp.get("state"),
        "model_number": bapp.get("board_model_number"),
        "established_scope": bapp.get("established_scope"),
    }
    s["principal_faults"] = _fault_lines(rep)
    topo = (rep.get("physical_topology") or {}).get("status")
    cluster = rep.get("spatial_cluster")
    scope = rep.get("evidence_scope") or {}
    if established and cluster:
        s["physical_diagnosis"] = {
            "status": "complete",
            "detail": (
                "%d faulty pins clustered on ROM pins %d-%d (%s "
                "side); %d authorized claims; route evidence: %d "
                "photo-inferred routes, %d unverified via paths"
                % (cluster["faulty_count"],
                   cluster["pin_interval"][0],
                   cluster["pin_interval"][1],
                   cluster["dominant_side"],
                   len(rep.get("claims", [])),
                   len(scope.get("photo_inferred_route_nets", [])),
                   len(scope.get("via_unverified_nets", [])))),
        }
        s["visual"] = {"kind": "physical_map", "available": True}
        for net in scope.get("via_unverified_nets", []):
            s["unknowns"].append(
                "the exact via location for net %s (route crosses "
                "the board at an unverified via; no location "
                "is claimed)" % net)
    elif topo == "board_unresolved":
        s["physical_diagnosis"] = {
            "status": "unavailable_board_unresolved",
            "detail": (
                "analysis complete at dump level; board "
                "localization unavailable -- the cartridge's board "
                "is not established, so no pin, finger or route "
                "statement is made"),
        }
        s["visual"] = {"kind": "logical_view",
                       "available": rep.get("logical_view") is not None}
        s["unknowns"].append(
            "the cartridge's board identity (no board evidence on "
            "this case) -- and therefore every pin, finger and "
            "route location")
    else:
        s["physical_diagnosis"] = {"status": topo or "not_run",
                                   "detail": ""}
        if rep.get("logical_view") is not None:
            s["visual"] = {"kind": "logical_view", "available": True}
    if case_save.get("status") == "failed":
        s["unknowns"].append(
            "a committed case package: the case save FAILED "
            "(%s); the analysis itself is saved in the dataset and "
            "the save can be retried" % case_save.get("detail", ""))
    if report_status.get("status") == "failed":
        s["unknowns"].append(
            "the rendered text report (generation failed: %s); "
            "the saved analysis is unaffected"
            % report_status.get("detail", ""))
    faults = "; ".join(s["principal_faults"]) or "no faults observed"
    if established:
        s["headline"] = (
            "Diagnosis complete: %s. Board %s established; "
            "physical diagnosis complete (%s)."
            % (faults, bapp.get("board_model_number"),
               s["physical_diagnosis"]["detail"]))
    elif topo == "board_unresolved":
        s["headline"] = (
            "Analysis complete: %s. Identification is %s"
            "%s; board NOT established -- this is not a confirmed "
            "physical diagnosis."
            % (faults, s["identification"]["status"],
               (" (best candidate '%s')" % s["identification"]["best"])
               if s["identification"]["best"] else ""))
    else:
        s["headline"] = "Diagnosis complete: %s." % faults
    return s


def render_summary_text(s):
    """The summary as plain text (sanitized: it can carry dump-
    derived names)."""
    lines = ["COMPLETION SUMMARY", "------------------"]
    lines.append(sanitize_text(s["headline"]))
    lines.append("Acquisition: %s%s" % (
        s["acquisition_status"],
        (" -- " + sanitize_text(s["acquisition_detail"]))
        if s.get("acquisition_detail") else ""))
    dump = s.get("dump")
    if dump:
        lines.append(
            "Dump: %s -- %s bytes, sha256 %s (%s)"
            % (sanitize_text(dump.get("file_name") or "?"),
               dump.get("size_bytes"),
               (dump.get("sha256") or "")[:16] + "...",
               "complete" if dump.get("complete") else "PARTIAL"))
    ident = s.get("identification")
    if ident:
        lines.append("Identification: %s%s%s" % (
            ident["status"],
            (" -- '%s'" % sanitize_text(ident["best"]))
            if ident.get("best") else "",
            (" (ranking score %.3f -- similarity, not a probability)"
             % ident["score"]) if ident.get("score") is not None
            else ""))
    board = s.get("board")
    if board:
        if board.get("state") == "established":
            lines.append("Board: %s (established, %s)"
                         % (board.get("model_number"),
                            board.get("established_scope")))
        else:
            lines.append("Board: NOT ESTABLISHED (%s)"
                         % board.get("state"))
    if s["principal_faults"]:
        lines.append("Principal faults: "
                     + "; ".join(s["principal_faults"]))
    phys = s["physical_diagnosis"]
    lines.append("Physical diagnosis: %s%s" % (
        phys["status"],
        (" -- " + phys["detail"]) if phys.get("detail") else ""))
    ei = s.get("electrical_interrogation") or {}
    if ei:
        lines.append("Electrical interrogation: %s -- %s"
                     % (ei.get("status"), ei.get("detail")))
    vis = s["visual"]
    lines.append("Visual: %s (%s)" % (
        vis["kind"], "available" if vis["available"] else "none"))
    lines.append("Report: %s%s" % (
        s["report"]["status"],
        (" -- " + s["report"]["detail"]) if s["report"].get("detail")
        else ""))
    save = s["case_save"]
    lines.append("Case save: %s%s" % (
        save["status"],
        (" -- " + save["detail"]) if save.get("detail") else ""))
    if s["unknowns"]:
        lines.append("Still unknown:")
        for u in s["unknowns"]:
            lines.append("  - " + u)
    return "\n".join(lines) + "\n"
