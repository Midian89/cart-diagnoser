"""Milestone 4: probe-sheet generator.

From a diagnosis (report dict) plus the board record and the
knowledge base, produce the expedited probe sheet the bench session
runs on: fault signature, the faulty-net table with G8-gated
routing statements, the probe order with expected-vs-problem
readings (from the applicable KB procedures), and any predictions
registered before the meter comes out.

Outputs a printable HTML document and a plain-text version. Every
routing statement passes through claims.routing_claim -- the same
gate the report uses (G8).
"""

import html as htmlmod
from datetime import date

from . import claims, report as reportmod
from .sanitize import sanitize_text

GROUND_RULES = [
    "Operator prep is a precondition, not a diagnostic step: "
    "contacts cleaned, orientation verified (label to the "
    "adapter's 'Label Side') before the cart reaches the dumper.",
    "Reads only during diagnosis. Never use the dumper's Write "
    "functions on a cart under diagnosis.",
    "A bit-perfect control read on the same adapter comes before "
    "any result is trusted.",
    "At most one reseat + re-dump + diff as a determinism check. "
    "A pattern that moves is a finding about the cart's own "
    "fingers/joints, not an instruction to reseat repeatedly.",
    "Never convert bit numbers to connector contacts in your "
    "head: ROMs number word addresses from A0, CPUs number byte "
    "addresses. Every join on this sheet comes from the board "
    "record, not from mental arithmetic.",
]


def _faulty_rows(board, analysis_pairs):
    """Rows for the faulty-net table: pin, signal, finger, and the
    G8-gated routing statement for the net."""
    rows = []
    if board is None:
        return rows
    for pin_signal, net_name in analysis_pairs:
        pin = board["pin_by_signal"].get(pin_signal)
        net = board["nets"].get(net_name, {})
        claim = claims.routing_claim(
            net_name, net.get("route_edges", []),
            net.get("via_nodes", []))
        rows.append({
            "pin": pin["pin_number"] if pin else None,
            "signal": pin_signal,
            "net": net_name,
            "finger": net.get("finger_label"),
            "routing_status": claim["status"],
            "routing_text": claim["text"],
            "claim_id": claim.get("claim_id"),
            "evidence_refs": claim.get("evidence_refs"),
            "evidence_status": claim.get("evidence_status"),
        })
    rows.sort(key=lambda r: (r["pin"] is None, r["pin"] or 0))
    return rows


def _applicable_procedures(conn, board_revision_id, platform_id):
    """KB procedures scoped to this board, most specific first:
    exact revision, then board model, then platform."""
    rows = conn.execute(
        "SELECT rp.id, rp.title, rp.evidence_grade, a.scope"
        " FROM repair_procedure rp JOIN knowledge_applicability a"
        " ON a.subject_kind = 'procedure' AND a.subject_id = rp.id"
        " WHERE (a.scope = 'exact_revision'"
        "        AND a.board_revision_id = ?)"
        "    OR (a.scope = 'board_model' AND a.board_model_id ="
        "        (SELECT board_model_id FROM board_revision"
        "         WHERE id = ?))"
        "    OR (a.scope = 'platform' AND a.platform_id = ?)",
        (board_revision_id, board_revision_id, platform_id),
    ).fetchall()
    order = {"exact_revision": 0, "board_model": 1, "platform": 2}
    procs = []
    seen = set()
    for row in sorted(rows, key=lambda r: order[r["scope"]]):
        if row["id"] in seen:
            continue
        seen.add(row["id"])
        steps = conn.execute(
            "SELECT step_order, instruction, expected_reading,"
            " problem_reading FROM procedure_step"
            " WHERE procedure_id = ? ORDER BY step_order",
            (row["id"],),
        ).fetchall()
        procs.append({"title": row["title"],
                      "grade": row["evidence_grade"],
                      "scope": row["scope"],
                      "steps": [dict(s) for s in steps]})
    return procs


def _predictions(conn, board_revision_id):
    rows = conn.execute(
        "SELECT ch.hypothesis_text, ch.notes FROM case_hypothesis ch"
        " JOIN case_record cr ON cr.id = ch.case_id"
        " WHERE cr.board_revision_id = ?"
        " AND ch.support_status = 'open'",
        (board_revision_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def build_probe_sheet(conn, rep, board=None, board_revision_id=None,
                      platform_id=None):
    """Build the probe sheet. Returns {'html': str, 'text': str,
    'rows': [...], 'procedures': [...]}."""
    analysis_like = {
        "constant_zero_data_bits": rep.get(
            "constant_zero_data_bits", []),
        "constant_one_data_bits": rep.get(
            "constant_one_data_bits", []),
        "alias": rep.get("alias", {"bits": []}),
    }
    pairs = reportmod._faulty_signals(analysis_like, board)
    rows = _faulty_rows(board, pairs)
    procedures = []
    predictions = []
    if board_revision_id is not None:
        procedures = _applicable_procedures(
            conn, board_revision_id, platform_id)
        predictions = _predictions(conn, board_revision_id)

    ident = rep.get("identification") or {}
    # Binary-derived text (identified game title, dump file name) is
    # sanitized for both sheet surfaces (Round 2, item 4); the HTML
    # surface additionally HTML-escapes at render time below.
    game = sanitize_text(
        ident.get("game") or rep.get("file") or "Unknown cart")
    verdict = sanitize_text(rep.get("verdict") or "")
    board_label = (f"board {board['model_number']} "
                   f"({board['component_part']})"
                   if board else "board not in the library yet")
    cluster = rep.get("spatial_cluster")
    today = date.today().isoformat()

    # ------------------------------------------------------------ text
    t = []
    t.append(f"PROBE SHEET - {game} - {board_label}")
    t.append(f"Generated {today} by Cart Diagnoser. Dump: "
             f"{sanitize_text(rep.get('file') or '')} "
             f"({rep.get('size')} bytes).")
    corr = rep.get("profile_correction")
    if corr:
        t.append(f"PROFILE CORRECTION: pin count corrected from "
                 f"{corr['previous_value']} to "
                 f"{corr['corrected_value']} ({corr['reason']}; "
                 f"affected case: {corr['affected_case']}). This "
                 f"sheet uses the corrected 40-pin numbering.")
    for anchor in rep.get("continuity_anchors") or []:
        t.append(f"Continuity anchor (continuity-verified): pin "
                 f"{anchor['pin']} ({anchor['signal']}) <-> finger "
                 f"{anchor['finger']}, ~0.5 ohm.")
    t.append("")
    t.append("VERDICT")
    t.append(f"  {verdict}")
    t.append("")
    t.append("FAULT SIGNATURE")
    cz = rep.get("constant_zero_data_bits") or []
    co = rep.get("constant_one_data_bits") or []
    if cz:
        t.append(f"  Data lines constant 0: {', '.join(cz)}")
    if co:
        t.append(f"  Data lines constant 1: {', '.join(co)}")
    alias = rep.get("alias") or {}
    if alias.get("bits"):
        t.append(f"  Address aliasing (byte bits): "
                 f"{', '.join('A%d' % b for b in alias['bits'])}"
                 f" - claim grade: {alias.get('claim_grade', 'n/a')}")
    if cluster:
        t.append(f"  Spatial cluster: pins "
                 f"{cluster['pin_interval'][0]}-"
                 f"{cluster['pin_interval'][1]} "
                 f"({cluster['dominant_side']} side, "
                 f"{cluster['faulty_count']} faulty pins; "
                 f"non-faulty in span: "
                 f"{cluster['non_faulty_pins_in_span']})")
    if not (cz or co or alias.get("bits")):
        t.append("  No dump-visible line faults.")
    t.append("")
    if rows:
        t.append("FAULTY NETS - pin, finger, routing evidence")
        for r in rows:
            t.append(f"  pin {r['pin']} ({r['signal']}) -> finger "
                     f"{r['finger']}")
            t.append(f"    [{r['routing_status']}] "
                     f"(claim {r.get('claim_id')}; evidence status: "
                     f"{r.get('evidence_status')}) "
                     f"{r['routing_text']}")
        t.append("")
    if predictions:
        t.append("PREDICTIONS ON RECORD (registered before "
                 "measurement)")
        for p in predictions:
            t.append(f"  - {p['hypothesis_text']}")
            if p["notes"]:
                t.append(f"    {p['notes']}")
        t.append("")
    t.append("PROBE ORDER (expected vs problem readings)")
    if procedures:
        for proc in procedures:
            t.append(f"  Procedure: {proc['title']} "
                     f"[{proc['grade']}, scope {proc['scope']}]")
            for s in proc["steps"]:
                t.append(f"   {s['step_order']}. {s['instruction']}")
                if s["expected_reading"]:
                    t.append(f"      Expected: {s['expected_reading']}")
                if s["problem_reading"]:
                    t.append(f"      Problem:  {s['problem_reading']}")
    else:
        t.append("  No board-specific procedure in the knowledge "
                 "base yet. Work the generic path: visual inspection"
                 " of the implicated region, continuity pin-to-"
                 "finger per faulty net, resistance to ground per "
                 "net against healthy-line controls.")
    t.append("")
    if rep.get("next_steps"):
        t.append("NEXT STEPS FROM THE DIAGNOSIS")
        for s in rep["next_steps"]:
            t.append(f"  - {s}")
        t.append("")
    t.append("GROUND RULES")
    for g in GROUND_RULES:
        t.append(f"  - {g}")
    text = "\n".join(t) + "\n"

    # ------------------------------------------------------------ html
    e = htmlmod.escape
    h = ["<!DOCTYPE html><html><head><meta charset='utf-8'>",
         f"<title>Probe sheet - {e(str(game))}</title>",
         "<style>body{font-family:sans-serif;max-width:60em;"
         "margin:2em auto;padding:0 1em;color:#111}"
         "table{border-collapse:collapse}td,th{border:1px solid "
         "#999;padding:.3em .6em;text-align:left}"
         ".unresolved{color:#b00;font-weight:bold}"
         "@media print{body{margin:0}}</style></head><body>",
         f"<h1>Probe sheet - {e(str(game))}</h1>",
         f"<p>{e(board_label)} - generated {today} - dump "
         f"{e(sanitize_text(rep.get('file') or ''))} "
         f"({rep.get('size')} bytes)</p>",
         "<h2>Verdict</h2>", f"<p>{e(verdict)}</p>",
         "<h2>Fault signature</h2><ul>"]
    if cz:
        h.append(f"<li>Data lines constant 0: {e(', '.join(cz))}</li>")
    if co:
        h.append(f"<li>Data lines constant 1: {e(', '.join(co))}</li>")
    if alias.get("bits"):
        h.append("<li>Address aliasing (byte bits): "
                 + e(", ".join("A%d" % b for b in alias["bits"]))
                 + "</li>")
    if cluster:
        h.append(f"<li>Spatial cluster: pins "
                 f"{cluster['pin_interval'][0]}-"
                 f"{cluster['pin_interval'][1]} "
                 f"({e(str(cluster['dominant_side']))} side)</li>")
    h.append("</ul>")
    if rows:
        h.append("<h2>Faulty nets</h2><table><tr><th>Pin</th>"
                 "<th>Signal</th><th>Finger</th><th>Routing "
                 "evidence</th></tr>")
        for r in rows:
            cls = (" class='unresolved'"
                   if r["routing_status"] == "unresolved" else "")
            h.append(
                f"<tr><td>{r['pin']}</td><td>{e(r['signal'])}</td>"
                f"<td>{e(str(r['finger']))}</td>"
                f"<td{cls}>[{e(r['routing_status'])}] "
                f"(claim {e(str(r.get('claim_id')))}; evidence "
                f"status: {e(str(r.get('evidence_status')))}) "
                f"{e(r['routing_text'])}</td></tr>")
        h.append("</table>")
    if predictions:
        h.append("<h2>Predictions on record</h2><ul>")
        for p in predictions:
            h.append(f"<li>{e(p['hypothesis_text'])}"
                     f"<br><small>{e(p['notes'] or '')}</small></li>")
        h.append("</ul>")
    h.append("<h2>Probe order</h2>")
    if procedures:
        for proc in procedures:
            h.append(f"<h3>{e(proc['title'])} [{proc['grade']}, "
                     f"scope {e(proc['scope'])}]</h3><ol>")
            for s in proc["steps"]:
                h.append(f"<li>{e(s['instruction'])}")
                if s["expected_reading"]:
                    h.append(f"<br>Expected: {e(s['expected_reading'])}")
                if s["problem_reading"]:
                    h.append(f"<br>Problem: {e(s['problem_reading'])}")
                h.append("</li>")
            h.append("</ol>")
    else:
        h.append("<p>No board-specific procedure in the knowledge "
                 "base yet; work the generic path (visual, "
                 "continuity, resistance-to-ground against "
                 "controls).</p>")
    if rep.get("next_steps"):
        h.append("<h2>Next steps from the diagnosis</h2><ul>")
        for s in rep["next_steps"]:
            h.append(f"<li>{e(str(s))}</li>")
        h.append("</ul>")
    h.append("<h2>Ground rules</h2><ul>")
    for g in GROUND_RULES:
        h.append(f"<li>{e(g)}</li>")
    h.append("</ul></body></html>")

    return {"html": "\n".join(h), "text": text, "rows": rows,
            "procedures": procedures, "predictions": predictions}
