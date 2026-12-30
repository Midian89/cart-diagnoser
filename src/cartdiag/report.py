"""Report generation: analysis + board context -> JSON-able report dict,
plus a plain-text rendering. Routing statements pass through the claim
layer (claims.py, gate G8) before they are allowed into the report.

V2 (gate G9): physical topology is dispatched on the BoardContext
type. An UnresolvedBoardContext has no graph, so the physical section
structurally produces zero pin claims, zero route claims and zero
clusters; an AuthorizedBoardContext carries the graph snapshot plus
the AuthorizedBoardScope that entitled this diagnosis to it. The
diagnose path never loads a board by platform name -- a board enters
only through the applicability resolver (service layer) or through an
explicit caller-named lookup (load_board_context).
"""

from . import (applicability, claims, engine, hypotheses as hypmod,
               identify)
from .sanitize import sanitize_text


def _dead_byte_mask(analysis):
    mask = 0
    for b in (analysis.get("constant_zero_byte_bits", [])
              + analysis.get("constant_one_byte_bits", [])):
        mask |= 1 << b
    return mask


def _load_board_graph(conn, revision_id, model_number, platform_id):
    """Assemble the board graph snapshot (plain dicts) for one board
    revision."""
    comp = conn.execute(
        "SELECT id, part_number FROM component WHERE board_revision_id = ?",
        (revision_id,),
    ).fetchone()
    pins = []
    pin_by_signal = {}
    if comp is not None:
        for row in conn.execute(
            "SELECT pin_number, signal_name, package_side, position"
            " FROM component_pin WHERE component_id = ?"
            " ORDER BY pin_number",
            (comp["id"],),
        ):
            pin = dict(row)
            pins.append(pin)
            pin_by_signal[pin["signal_name"]] = pin

    trans = conn.execute(
        "SELECT bit_offset FROM address_translation WHERE platform_id = ?"
        " AND rule_name = 'byte_bit_to_rom_word_bit'",
        (platform_id,),
    ).fetchone()
    offset = trans["bit_offset"] if trans else 0

    nets = {}
    for net in conn.execute(
        "SELECT id, name FROM electrical_net WHERE board_revision_id = ?",
        (revision_id,),
    ):
        info = {"pin_number": None, "pin_signal": None,
                "finger_label": None, "route_edges": [], "via_nodes": []}
        pin_ep = conn.execute(
            "SELECT cp.pin_number, cp.signal_name FROM net_endpoint ne"
            " JOIN component_pin cp ON cp.id = ne.component_pin_id"
            " WHERE ne.net_id = ? LIMIT 1",
            (net["id"],),
        ).fetchone()
        if pin_ep is not None:
            info["pin_number"] = pin_ep["pin_number"]
            info["pin_signal"] = pin_ep["signal_name"]
            join = conn.execute(
                "SELECT cf.slot_number, cf.face FROM graph_edge ge"
                " JOIN connector_finger cf"
                " ON cf.id = ge.to_connector_finger_id"
                " JOIN component_pin cp"
                " ON cp.id = ge.from_component_pin_id"
                " WHERE ge.purpose = 'join' AND cp.pin_number = ?"
                " AND ge.board_revision_id = ?",
                (pin_ep["pin_number"], revision_id),
            ).fetchone()
            if join is not None:
                info["finger_label"] = "%s%d" % (join["face"],
                                                 join["slot_number"])
            for edge in conn.execute(
                "SELECT ge.verification_status, ge.purpose FROM graph_edge ge"
                " JOIN component_pin cp"
                " ON cp.id = ge.from_component_pin_id"
                " WHERE cp.pin_number = ? AND ge.board_revision_id = ?"
                " AND ge.purpose IN ('route','via_crossing')",
                (pin_ep["pin_number"], revision_id),
            ):
                info["route_edges"].append(dict(edge))
        for node in conn.execute(
            "SELECT gn.verification_status, gn.x, gn.y FROM net_endpoint ne"
            " JOIN graph_node gn ON gn.id = ne.graph_node_id"
            " WHERE ne.net_id = ? AND gn.node_kind = 'via'",
            (net["id"],),
        ):
            info["via_nodes"].append(dict(node))
            for edge in conn.execute(
                "SELECT verification_status, purpose FROM graph_edge"
                " WHERE from_graph_node_id IN (SELECT graph_node_id FROM"
                " net_endpoint WHERE net_id = ?) AND purpose ="
                " 'via_crossing'",
                (net["id"],),
            ):
                info["route_edges"].append(dict(edge))
        nets[net["name"]] = info

    from . import boarddata as _bd
    correction = (_bd.PROFILE_CORRECTION
                  if model_number == "171-5703" else None)
    anchors = (list(_bd.CONTINUITY_ANCHORS)
               if model_number == "171-5703" else [])
    return {
        "model_number": model_number,
        "revision_id": revision_id,
        "component_part": comp["part_number"] if comp else None,
        "profile_correction": correction,
        "continuity_anchors": anchors,
        "continuity_survey_note": (
            _bd.CONTINUITY_SURVEY_NOTE
            if model_number == "171-5703" else None),
        "pins": pins,
        "pin_by_signal": pin_by_signal,
        "address_bit_offset": offset,
        "nets": nets,
    }


def load_board_graph_by_revision(conn, revision_id):
    """The graph snapshot for one revision id, or None."""
    rev = conn.execute(
        "SELECT br.id AS revision_id, br.board_model_id,"
        " bm.model_number, bm.platform_id FROM board_revision br"
        " JOIN board_model bm ON bm.id = br.board_model_id"
        " WHERE br.id = ?", (revision_id,)).fetchone()
    if rev is None:
        return None
    graph = _load_board_graph(conn, rev["revision_id"],
                              rev["model_number"], rev["platform_id"])
    graph["board_model_id"] = rev["board_model_id"]
    return graph


def load_board_context(conn, model_number="171-5703"):
    """Explicit caller-named board lookup -> AuthorizedBoardContext.

    This is a library function: the caller names the board, which is
    itself the explicit board identity the V2 spec requires. The
    diagnose path does NOT call this by platform; it receives its
    context from the applicability resolver. Returns None when the
    model is not in the library.
    """
    rev = conn.execute(
        "SELECT br.id AS revision_id, br.board_model_id,"
        " bm.platform_id FROM board_revision br"
        " JOIN board_model bm ON bm.id = br.board_model_id"
        " WHERE bm.model_number = ?",
        (model_number,),
    ).fetchone()
    if rev is None:
        return None
    graph = _load_board_graph(conn, rev["revision_id"], model_number,
                              rev["platform_id"])
    graph["board_model_id"] = rev["board_model_id"]
    scope = applicability.AuthorizedBoardScope(
        board_model_id=rev["board_model_id"],
        board_revision_id=rev["revision_id"],
        established_scope="exact_revision")
    return applicability.AuthorizedBoardContext(scope, graph)


def graph_of(context):
    """The graph snapshot of an authorized context (or a legacy plain
    graph dict); None for an unresolved context or no context."""
    if context is None:
        return None
    if isinstance(context, applicability.UnresolvedBoardContext):
        return None
    if isinstance(context, applicability.AuthorizedBoardContext):
        return context.graph_snapshot
    if isinstance(context, dict):
        return context
    return None


def diagnose_physical_topology(context, analysis):
    """Physical diagnosis, dispatched on the BoardContext type (G9).

    Unresolved (or absent) context -> status board_unresolved /
    not_run, with empty claims and no cluster: there is no graph to
    map onto, by construction. Authorized context -> cluster + G8
    claims built from the graph, each claim tagged for the
    authorization service (claim_id, claim_class, required_scope,
    board_revision_id).
    """
    graph = graph_of(context)
    if graph is None:
        status = ("board_unresolved"
                  if isinstance(context,
                                applicability.UnresolvedBoardContext)
                  else "not_run")
        return {"status": status, "cluster": None, "claims": [],
                "evidence_by_net": {}, "evidence_scope": None}
    faulty = _faulty_signals(analysis, graph)
    if not faulty:
        return {"status": "complete", "cluster": None, "claims": [],
                "evidence_by_net": {}, "evidence_scope": None}
    pin_signals = [p[0] for p in faulty]
    cluster = engine.cluster_faults(graph["pins"], pin_signals)
    out_claims = []
    evidence_by_net = {}
    revision_id = graph.get("revision_id")
    for pin_signal, net_name in faulty:
        info = graph["nets"].get(net_name)
        if info is None:
            continue
        if info["finger_label"]:
            claim = claims.join_claim(
                info["pin_number"], pin_signal, info["finger_label"],
                net_name, "document_derived",
                claim_id=f"connectivity:{net_name}",
                evidence_refs=[{"kind": "graph_edge", "purpose": "join",
                                "status": "document_derived"}],
                scope="exact_revision")
            claim.update({
                "net": net_name,
                "claim_id": f"connectivity:{net_name}",
                "claim_class": "board_specific",
                "required_scope": "exact_revision",
                "board_revision_id": revision_id,
            })
            out_claims.append(claim)
        route_refs = (
            [{"kind": "graph_edge",
              "purpose": e.get("purpose", "route"),
              "status": e["verification_status"]}
             for e in info["route_edges"]]
            + [{"kind": "graph_node", "purpose": "via",
                "status": n["verification_status"]}
               for n in info["via_nodes"]])
        route = claims.routing_claim(
            net_name, info["route_edges"], info["via_nodes"],
            claim_id=f"routing:{net_name}", evidence_refs=route_refs,
            scope="exact_revision")
        route.update({
            "claim_id": f"routing:{net_name}",
            "claim_class": "board_specific",
            "required_scope": "exact_revision",
            "board_revision_id": revision_id,
        })
        out_claims.append(route)
        evidence_by_net[net_name] = (
            [e["verification_status"] for e in info["route_edges"]]
            + [n["verification_status"] for n in info["via_nodes"]])
    claims.validate_claims(out_claims, evidence_by_net)
    claims.validate_claim_provenance(out_claims)
    # Evidence scope (Round 3, item 6): which faulty nets rest on
    # which grade of routing evidence, so the report and the
    # completion summary can state the scope exactly -- for the
    # 171-5703 case: 7 nets on photo-inferred routes, 4 crossing
    # through via locations that are unverified (unlocated).
    scope = {"faulty_nets": 0, "photo_inferred_route_nets": [],
             "via_unverified_nets": [], "verified_route_nets": [],
             "document_derived_route_nets": []}
    for _pin_signal, net_name in faulty:
        info = graph["nets"].get(net_name)
        if info is None:
            continue
        scope["faulty_nets"] += 1
        route_statuses = [e["verification_status"]
                          for e in info["route_edges"]]
        via_statuses = [n["verification_status"]
                        for n in info["via_nodes"]]
        if "unverified" in via_statuses:
            scope["via_unverified_nets"].append(net_name)
        elif "photo_inferred" in route_statuses:
            scope["photo_inferred_route_nets"].append(net_name)
        elif any(s in ("continuity_verified", "electrically_verified")
                 for s in route_statuses):
            scope["verified_route_nets"].append(net_name)
        elif "document_derived" in route_statuses:
            scope["document_derived_route_nets"].append(net_name)
    return {"status": "complete", "cluster": cluster,
            "claims": out_claims, "evidence_by_net": evidence_by_net,
            "evidence_scope": scope}


def _faulty_signals(analysis, board):
    """Map analysis findings to (pin_signal, net_name) pairs."""
    pairs = []
    for name in (analysis["constant_zero_data_bits"]
                 + analysis["constant_one_data_bits"]):
        pairs.append((name, name))  # data: pin signal == net name
    if board is not None:
        offset = board["address_bit_offset"]
        for byte_bit in analysis["alias"]["bits"]:
            word_bit = byte_bit + offset
            pairs.append(("A%dw" % word_bit, "A%d" % byte_bit))
    return pairs


def build_report(analysis, board=None, fingerprint=None, file_name=None,
                 data=None, references=None, control=None, context=None,
                 applicability_info=None, diagnosis_rig_id=None):
    """Build the report dict.

    context: a BoardContext (V2). When given it wins over `board`;
    `board` may itself be a BoardContext or a legacy graph dict.
    Without any authorized context the physical section is empty --
    dump-level findings only (G9).
    applicability_info: optional dict describing the case's board
    applicability decision, rendered as the report's board identity
    section. It is a structured field: an unresolved case names NO
    board here.
    """
    if context is None:
        context = board
    graph = graph_of(context)
    report = {
        "file": file_name,
        "size": analysis["size"],
        "sha256": analysis["sha256"],
        "platform": analysis["platform"],
        "classification": analysis["classification"],
        "size_power_of_two": analysis.get("size_power_of_two"),
        "identification": None,
        "identification_summary": None,
        "identification_candidates": None,
        "header": analysis["header"],
        "header_reconstruction": analysis.get("header_reconstruction"),
        "constant_zero_data_bits": analysis["constant_zero_data_bits"],
        "constant_one_data_bits": analysis["constant_one_data_bits"],
        "constant_zero_byte_bits": analysis["constant_zero_byte_bits"],
        "bit_classes": analysis.get("bit_classes"),
        "windowed": analysis.get("windowed"),
        "alias": analysis["alias"],
        "partial_alias": analysis.get("partial_alias", []),
        "spatial_cluster": None,
        "evidence_scope": None,
        "claims": [],
        "claim_rejections": [],
        "board_applicability": applicability_info,
        "profile_correction": (graph or {}).get("profile_correction"),
        "continuity_anchors": (graph or {}).get("continuity_anchors")
        or [],
        "versions": None,
        "logical_view": None,
        "physical_topology": {"status": "not_run"},
        "catalogue_identification": None,
        "candidate_display": None,
        "byte_references": [],
        "hypotheses": None,
        "verdict": None,
        "next_steps": [],
        "claim_layer": "G8 enforced: routing claims are gated by edge "
                       "verification status; G9 enforced: board-"
                       "specific claims require an established board "
                       "and a claim-authorization row",
    }
    if fingerprint is not None:
        report["identification"] = {
            "match": "sha256",
            "game": fingerprint.get("game_title"),
            "role": fingerprint.get("role"),
            "registered_file": fingerprint.get("source_file_name"),
        }

    # Partial identification by surviving-bit agreement (never gates
    # fault analysis; runs alongside it). Also re-runs the masked
    # header reconstruction with registered game titles as
    # known-plaintext candidates.
    if data is not None and references:
        dead_mask = _dead_byte_mask(analysis)
        alias_mask = analysis["alias"]["mask"] if analysis["alias"] else 0
        match = engine.match_references(
            data, references, dead_mask=dead_mask, alias_mask=alias_mask)
        report["identification_candidates"] = match
        if match["candidates"]:
            top = match["candidates"][0]
            if top.get("reference_distinct_in_aliased_regions"):
                report["alias"] = dict(
                    report["alias"], claim_grade="reference_confirmed")
    if data is not None and analysis["platform"] == "genesis":
        # Title candidates: registered reference titles plus the
        # fingerprinted title, if any.
        titles = []
        for ref in references or []:
            t = (ref.get("game_title") or ref.get("name") or "").upper()
            if t and t not in titles:
                titles.append(t)
        if fingerprint and fingerprint.get("game_title"):
            t = fingerprint["game_title"].upper()
            if t not in titles:
                titles.append(t)
        if titles:
            report["header_reconstruction"] = (
                engine.reconstruct_genesis_header(
                    data, _dead_byte_mask(analysis),
                    title_candidates=titles))

    cls = analysis["classification"]
    steps = report["next_steps"]
    if cls == "all_ff":
        report["verdict"] = (
            "No data: every byte reads FF. The ROM is not driving the "
            "bus -- dead ROM, no power to it, or a broken chip-enable.")
        steps += [
            "Confirm the cart is seated label-to-'Label Side' and the "
            "adapter matches the console tab (operator prep, not a "
            "diagnostic step).",
            "At the bench: check Vcc and GND at the ROM pins, then CE "
            "and OE continuity from the edge fingers to the ROM.",
            "If power and enables are present and the ROM still does "
            "not drive the bus, the ROM itself is the suspect.",
        ]
        return report
    if cls == "all_00":
        report["verdict"] = (
            "Every byte reads 00: the data lines are being held low. "
            "Look for a short on the board before suspecting the ROM.")
        steps += [
            "Resistance from each data line to ground at the ROM pins; "
            "near 0 ohm on a group points at a common conductive fault.",
            "Inspect the board for corrosion, residue and damaged "
            "traces before desoldering anything.",
        ]
        return report
    if cls == "empty":
        report["verdict"] = "Empty dump: the read produced no data."
        steps.append("Re-run the read; if it stays empty, treat as a "
                     "no-response cart and follow the all-FF steps.")
        return report

    topology = diagnose_physical_topology(context, analysis)
    report["physical_topology"] = {
        "status": topology["status"],
        "evidence_by_net": topology["evidence_by_net"],
    }
    report["evidence_scope"] = topology.get("evidence_scope")
    report["spatial_cluster"] = topology["cluster"]
    report["claims"] = topology["claims"]

    # Competing hypotheses over everything observed so far. The
    # identification evidence used is the fingerprint match if there
    # is one, else the partial matcher result.
    ident_evidence = report["identification"]
    if ident_evidence is None and report["identification_candidates"]:
        ident_evidence = report["identification_candidates"]
    report["hypotheses"] = hypmod.rank_hypotheses(
        analysis,
        cluster=report["spatial_cluster"],
        claims=report["claims"],
        control=control,
        identification=ident_evidence,
        diagnosis_rig_id=diagnosis_rig_id)

    stuck = analysis["constant_zero_data_bits"] + \
        analysis["constant_one_data_bits"]
    alias_bits = analysis["alias"]["bits"] if analysis["alias"] else []
    header = analysis["header"] or {}
    board_unresolved = topology["status"] == "board_unresolved"

    findings = []
    if stuck:
        findings.append(
            "%d data line(s) held constant: %s"
            % (len(stuck), ", ".join(stuck)))
    if alias_bits:
        findings.append(
            "address aliasing on byte address bit(s) %s (mask %s, "
            "verified against the whole image); the image holds %d "
            "unique bytes"
            % (", ".join("A%d" % b for b in alias_bits),
               analysis["alias"]["mask_hex"],
               analysis["alias"]["unique_bytes"]))

    if stuck:
        if analysis["platform"] == "genesis" and header:
            findings.append(
                "Genesis header present (system '%s', serial '%s'); "
                "checksum %s"
                % (header.get("system_name", "?"),
                   header.get("serial", "?"),
                   "VALID" if header.get("checksum_valid") else "INVALID"))
        report["verdict"] = (
            "The ROM is alive -- structured data is arriving -- but "
            "the dump is faulty: " + "; ".join(findings) + ".")
        if report["spatial_cluster"]:
            c = report["spatial_cluster"]
            report["verdict"] += (
                " The faulty signals cluster on ROM pins %d-%d (%s "
                "side of the package): inspect that stretch first -- "
                "its solder joints, its trace fan-out on both board "
                "faces, and under that edge of the chip."
                % (c["pin_interval"][0], c["pin_interval"][1],
                   c["dominant_side"]))
        if board_unresolved:
            report["verdict"] += (
                " The cartridge's board is NOT established by any "
                "evidence, so no pin mapping is claimed for these "
                "signals: identifying the board from the physical "
                "cartridge comes before any pin-level work.")
        hyp = report["hypotheses"]
        if hyp and hyp.get("leading"):
            lead = next(h for h in hyp["hypotheses"]
                        if h["id"] == hyp["leading"])
            report["verdict"] += (
                " Leading hypothesis: %s (support %s on the "
                "evidence-family ranking; bench measurement is "
                "required to confirm -- physical confirmation status: "
                "required)."
                % (lead["label"], lead["support"]))
        if board_unresolved:
            # Round 3, item 6: with no established board there is no
            # authorized pin map, so the next investigation is the
            # board identification itself -- never a pin measurement
            # against an invented map.
            steps += [
                "Identify the board from the physical cartridge "
                "FIRST: read the silkscreen model number and the ROM "
                "part marking, and photograph both board faces. "
                "Record all three on the case.",
                "Until the board is established from that evidence, "
                "there is no authorized pin map for this cartridge: "
                "do not measure ROM pins against a pin map, and do "
                "not treat the game's identity as board evidence.",
                "Once the board is established, the pin-level path "
                "opens: resistance matrix and diode-mode comparison "
                "on the faulty nets, then continuity from each "
                "faulty ROM pin to its edge finger.",
                "After repair, re-dump at the true size: the header "
                "checksum must validate and the full bit analysis "
                "must come back clean -- the standard a known-good "
                "control meets.",
            ]
        else:
            steps += [
                "Record the ROM part marking and board model; photograph "
                "both sides before any soldering.",
                "Resistance matrix: every faulty net against every other, "
                "and each to GND and Vcc, with healthy lines as controls. "
                "A group reading ~0-2 ohm mutual and to ground confirms a "
                "common conductive fault.",
                "Diode-mode comparison, both polarities, faulty nets vs "
                "controls.",
                "Continuity from each faulty ROM pin to its edge finger "
                "(see the connectivity claims above).",
                "Only if a short needs isolating: lift the ROM and repeat "
                "the matrix on board and package separately.",
                "After repair, re-dump at the true size: the header "
                "checksum must validate and the full bit analysis must "
                "come back clean -- the standard a known-good control "
                "meets.",
            ]
    elif alias_bits:
        # Aliasing with no stuck lines is an OBSERVATION, not a fault
        # verdict: legitimate periodic content produces the identical
        # signature. A reference with distinct content in the aliased
        # regions, or a bench measurement, is what upgrades the claim.
        grade = report["alias"].get("claim_grade", "observation")
        report["verdict"] = (
            "No data lines are held constant. The image shows exact "
            "address aliasing on byte address bit(s) %s (mask %s) -- "
            "claim grade: %s. Aliasing alone is an observation, not a "
            "confirmed fault: legitimately repeated content produces "
            "the same signature. Compare against a known-good "
            "reference (distinct content in the aliased regions would "
            "confirm real address loss) or measure the address lines "
            "at the bench before treating this as a fault."
            % (", ".join("A%d" % b for b in alias_bits),
               analysis["alias"]["mask_hex"], grade))
        steps += [
            "Identify the game and compare this dump against a "
            "reference image of the same title under the alias mask.",
            "If no reference exists, probe the aliased address lines "
            "at the ROM pins during a powered read (see repair path).",
        ]
    elif report["partial_alias"]:
        p = report["partial_alias"][0]
        report["verdict"] = (
            "No exact fault signature. Approximate (partial) "
            "aliasing is present -- strongest on byte address bit "
            "A%d (%d of %d block pairs match; mismatches cluster "
            "around %s). Partial aliasing is its own category: it can "
            "mean a marginal/intermittent address path or mostly-"
            "periodic content, and it is not reported as exact "
            "aliasing."
            % (p["bit"], p["pairs_matching"], p["pairs_total"],
               ", ".join("0x%X-0x%X" % (r[0], r[1])
                         for r in p["mismatch_ranges"][:3]) or "n/a"))
        steps.append(
            "Re-dump and compare the two reads (compare_reads): an "
            "intermittent address path makes the mismatch pattern "
            "move between reads.")
    else:
        checksum_note = ""
        if analysis["platform"] == "genesis" and header:
            checksum_note = (" Header checksum %s."
                             % ("VALID" if header.get("checksum_valid")
                                else "INVALID"))
        report["verdict"] = (
            "Dump is clean: no stuck bits, no address aliasing." +
            checksum_note +
            " If the cart still will not play, the fault is outside "
            "what a dump can see (lockout/CIC, save circuit, or "
            "console-side).")
        steps.append("Run the cart in the console and follow the "
                     "console-side path in the repair path notes.")
    if analysis.get("size_power_of_two") is False:
        steps.append(
            "Size note: the dump is %d bytes, not a power of two -- "
            "a truncated or padded read. Address-alias analysis is "
            "not applicable at this size; re-dump at the game's true "
            "size before drawing address conclusions."
            % analysis["size"])
    return report



# ------------------------------------------------------------ text render
#
# Round 3, item 6 (repairer readiness): the text report is
# answer-first. Section order is fixed and identical for every
# case: diagnosis summary -> primary visual -> observed dump
# findings -> identification + candidate evidence -> board
# applicability -> physical pin/route diagnosis -> evidence and
# confidence qualifications -> suggested next measurement or
# investigation -> acquisition details, hashes, reproducibility.
# Every line format from earlier rounds is preserved verbatim; only
# the order (and the section headers) changed, plus two additions:
# the evidence-scope line (which separates photo-inferred routes
# from unverified via locations) and the reproducibility block.

SECTION_ORDER = (
    "DIAGNOSIS SUMMARY",
    "PRIMARY VISUAL",
    "OBSERVED DUMP FINDINGS",
    "IDENTIFICATION AND CANDIDATE EVIDENCE",
    "BOARD APPLICABILITY",
    "PHYSICAL PIN / ROUTE DIAGNOSIS",
    "EVIDENCE AND CONFIDENCE",
    "SUGGESTED NEXT MEASUREMENT OR INVESTIGATION",
    "ACQUISITION, HASHES AND REPRODUCIBILITY",
)


def _section(lines, title):
    lines.append("")
    lines.append(title)
    lines.append("-" * len(title))


def render_text(report):
    lines = []
    lines.append("=" * 68)
    lines.append("CART DIAGNOSER -- dump report")
    lines.append("=" * 68)

    bapp = report.get("board_applicability") or {}
    established = bapp.get("state") == "established"
    topo_status = (report.get("physical_topology") or {}).get(
        "status", "not_run")
    cluster = report.get("spatial_cluster")
    scope = report.get("evidence_scope") or {}

    # ------------------------------------------ 1. diagnosis summary
    _section(lines, "DIAGNOSIS SUMMARY")
    lines.append(sanitize_text(report["verdict"] or ""))
    ident = report.get("identification")
    if ident:
        lines.append(f"Identified:  {sanitize_text(ident['game'])} "
                     f"(registered "
                     f"{sanitize_text(ident['registered_file'])}, "
                     f"role: {ident['role']})")
    summary = report.get("identification_summary")
    if summary:
        # The one coherent identification story, as the headline
        # (Round 1, item 6). The method sections below are evidence
        # for this verdict, not competing verdicts.
        if summary.get("status") == "exact":
            lines.append(
                f"Identification: exact -- "
                f"'{sanitize_text(summary.get('best'))}' "
                f"({summary.get('source')})")
        elif summary.get("best"):
            lines.append(
                f"Identification: {summary.get('status')} -- best "
                f"candidate '{sanitize_text(summary['best'])}' "
                f"({summary.get('source')}; ranking score "
                f"{summary.get('score'):.3f} -- similarity score, "
                f"not a probability)")
        else:
            lines.append(
                f"Identification: {summary.get('status')} -- no "
                f"candidate identified")
    if bapp:
        if established:
            lines.append(
                f"Board:       {bapp.get('board_model_number')} "
                f"(established from case evidence, scope "
                f"{bapp.get('established_scope')})")
        else:
            lines.append(
                f"Board:       NOT ESTABLISHED (applicability: "
                f"{bapp.get('state')}) -- no board-specific claims "
                f"are made for this case")
    if established and cluster:
        lines.append(
            f"Physical:    board map established -- "
            f"{cluster['faulty_count']} faulty pins in the cluster "
            f"on ROM pins {cluster['pin_interval'][0]}-"
            f"{cluster['pin_interval'][1]}; "
            f"{len(report.get('claims', []))} authorized claims "
            f"(see PHYSICAL PIN / ROUTE DIAGNOSIS)")
    elif topo_status == "board_unresolved":
        lines.append(
            "Physical:    NOT AVAILABLE -- the board is not "
            "established, so the findings below are dump-level "
            "only and no pin claims are made")
    else:
        lines.append(f"Physical:    {topo_status}")
    stuck = (report.get("constant_zero_data_bits", [])
             + report.get("constant_one_data_bits", []))
    alias_bits = (report.get("alias") or {}).get("bits") or []
    fault_bits = []
    if stuck:
        fault_bits.append("%d data line(s) held constant: %s"
                          % (len(stuck), ", ".join(stuck)))
    if alias_bits:
        fault_bits.append("address aliasing on byte address bit(s) "
                          + ", ".join("A%d" % b for b in alias_bits))
    if fault_bits:
        lines.append("Faults:      " + "; ".join(fault_bits))

    # --------------------------------------------- 2. primary visual
    _section(lines, "PRIMARY VISUAL")
    lv = report.get("logical_view")
    if lv:
        lines.append("LOGICAL FAULT VIEW (board-independent; "
                     "NOT a board map)")
        ps = lv["physical_status"]
        lines.append(
            "Physical status: board NOT ESTABLISHED -- pin numbers, "
            "finger numbers and routes are unknown.")
        if lv["data_lanes"]:
            lines.append("Data lanes affected (observed): " + ", ".join(
                "%s (%s)" % (e["line"], e["finding"].replace("_", " "))
                for e in lv["data_lanes"]))
        if lv["address_bits"]:
            lines.append("Address bits aliased (observed): " + ", ".join(
                e["label"] for e in lv["address_bits"]))
            al = lv["aliasing"] or {}
            lines.append(
                "Aliasing: mask %s, verified %s, %s unique bytes "
                "[claim grade: %s]"
                % (al.get("mask_hex"), al.get("verified"),
                   al.get("unique_bytes"), al.get("claim_grade")))
        for e in lv["partial_alias_bits"]:
            lines.append(
                "Partial aliasing (observed, its own category): %s "
                "-- %d/%d block pairs match"
                % (e["label"], e["pairs_matching"], e["pairs_total"]))
        for s in lv["observed"]:
            lines.append(f"  observed: {s}")
        for s in lv["derived"]:
            lines.append(f"  derived:  {s}")
        lines.append(f"  note: {ps['note']}")
    elif established:
        lines.append(
            f"Primary visual: physical pin/finger map of board "
            f"{bapp.get('board_model_number')} -- the embedded live "
            f"map in the app (exportable as an SVG schematic).")
        if cluster:
            lines.append(f"Cluster:     ROM pins "
                         f"{cluster['pin_interval'][0]}-"
                         f"{cluster['pin_interval'][1]} "
                         f"({cluster['dominant_side']} side, "
                         f"{cluster['faulty_count']} faulty pins, "
                         f"non-faulty in span: "
                         f"{cluster['non_faulty_pins_in_span']})")
            lines.append("Faulty pins: " + ", ".join(
                str(p) for p in cluster.get("faulty_pins", [])))
        if scope:
            lines.append(
                f"Route evidence: {len(scope.get('photo_inferred_route_nets', []))} "
                f"of {scope.get('faulty_nets', 0)} faulty nets route "
                f"on photo-inferred paths (solid in the map); "
                f"{len(scope.get('via_unverified_nets', []))} cross "
                f"the board through via locations that are NOT "
                f"verified and carry no location (dotted in the "
                f"map).")
    else:
        lines.append(
            "Primary visual: none -- no board map is established "
            "and no logical fault view applies to this result.")

    # -------------------------------------- 3. observed dump findings
    _section(lines, "OBSERVED DUMP FINDINGS")
    header = report.get("header") or {}
    if report["platform"] == "genesis" and header:
        lines.append(
            f"Header:      system "
            f"'{sanitize_text(header['system_name'])}', "
            f"title '{sanitize_text(header['overseas_title'])}', "
            f"serial '{sanitize_text(header['serial'])}'")
        lines.append(f"Checksum:    stored 0x{header['stored_checksum']:04X}"
                     f" / computed 0x{header['computed_checksum']:04X}"
                     f" -- {'VALID' if header['checksum_valid'] else 'INVALID'}")
    if report["platform"] == "n64" and header:
        lines.append(
            f"Header:      name '{sanitize_text(header['name'])}'")
    if report["constant_zero_data_bits"]:
        lines.append("Stuck at 0:  " + ", ".join(
            report["constant_zero_data_bits"]))
    if report["constant_one_data_bits"]:
        lines.append("Stuck at 1:  " + ", ".join(
            report["constant_one_data_bits"]))
    alias = report.get("alias") or {}
    if alias.get("bits"):
        lines.append(f"Aliasing:    byte address bit(s) "
                     f"{', '.join('A%d' % b for b in alias['bits'])} "
                     f"(mask {alias['mask_hex']}, verified: "
                     f"{alias['verified']}); unique content "
                     f"{alias['unique_bytes']} bytes")
    classes = (report.get("bit_classes") or {}).get("word") or []
    biased = [c for c in classes
              if c["class"] in ("strongly_biased", "suspicious")]
    if biased:
        lines.append("Biased bits: " + "; ".join(
            "D%d %s (minority %.4f, transitions %d)"
            % (c["bit"], c["class"], c["minority_proportion"],
               c["transitions"]) for c in biased))
    for p in report.get("partial_alias") or []:
        lines.append(f"Partial alias: byte address bit A{p['bit']} -- "
                     f"{p['pairs_matching']}/{p['pairs_total']} block "
                     f"pairs match (approximate aliasing, its own "
                     f"category; not exact)")
    if not (header or report["constant_zero_data_bits"]
            or report["constant_one_data_bits"] or alias.get("bits")):
        lines.append("No dump-level fault findings: no stuck bits, "
                     "no address aliasing.")
    recon = report.get("header_reconstruction")
    if recon and recon.get("status") not in (None, "not_required"):
        lines.append("")
        lines.append("HEADER RECONSTRUCTION (derived view; raw dump "
                     "unchanged)")
        for field, f in recon["fields"].items():
            if f["reconstructed"]:
                lines.append(
                    f"{field}: '{sanitize_text(f['reconstructed'])}' "
                    f"[RECONSTRUCTION -- known-plaintext fit "
                    f"on surviving bits]")
            else:
                lines.append(f"{field}: (masked) "
                             f"{sanitize_text(f['raw_masked_render'])}")

    # --------------------------- 4. identification + candidate evidence
    _section(lines, "IDENTIFICATION AND CANDIDATE EVIDENCE")
    match = report.get("identification_candidates")
    # Display candidate policy (Round 2, item 6): both candidate
    # sections render ONLY what the shared state-specific policy
    # allows -- an exact match shows the exact result and same-title
    # variant distinctions, never zero-score unrelated titles.
    display = report.get("candidate_display") or \
        identify.display_for_report(report)
    shown_any = False
    if match and match.get("source") != "no-intro-catalogue":
        shown_any = True
        lines.append(f"REFERENCE MATCHING (registered byte "
                     f"references): state "
                     f"{match['state']}"
                     + (f", best '{sanitize_text(match['best'])}'"
                        if match["best"] else ""))
        byte_shown = [c for c in display["candidates"]
                      if c["origin"] in ("fingerprint",
                                         "byte_reference")]
        for c in byte_shown:
            if c["kind"] == "exact":
                lines.append(f"  exact match {c['name']} "
                             f"(sha256 fingerprint)")
            else:
                lines.append(
                    f"  candidate {c['name']}: surviving-bit "
                    f"agreement {c['score']:.5f} "
                    f"(coverage {(c['coverage'] or 0):.2f})")
        if not byte_shown:
            lines.append(f"  {display['explanation']}")
    cat = report.get("catalogue_identification")
    cat_shown = [c for c in display["candidates"]
                 if c["origin"] == "catalogue"]
    if cat and cat_shown:
        shown_any = True
        lines.append("CATALOGUE IDENTIFICATION (No-Intro metadata; "
                     "partial, provisional at best)")
        lines.append(f"state {cat['state']}"
                     + (f", best '{sanitize_text(cat['best'])}'"
                        if cat.get("best") else "")
                     + f", {cat.get('candidate_count')} size-matched "
                       f"candidates")
        lines.append("  scores below are ranking scores (similarity "
                     "scores, not probabilities)")
        if display["state"] == "ambiguous" and \
                display.get("what_separates"):
            lines.append(f"  what would separate them: "
                         f"{sanitize_text(display['what_separates'])}")
        for c in cat_shown:
            lines.append(
                f"  candidate {c['name']}: ranking score "
                f"{c['score']:.3f}"
                f" (title {(c['title_agreement'] or 0):.3f}"
                + (f", serial {c['serial_agreement']:.3f}"
                   if c["serial_agreement"] is not None else "")
                + f"; evidence used: {', '.join(c['evidence_used'])}"
                + (f"; missing: {', '.join(c['evidence_missing'])}"
                   if c["evidence_missing"] else "")
                + ")")
    if not shown_any:
        lines.append("No candidate evidence beyond the summary "
                     "headline.")

    # ------------------------------------------ 5. board applicability
    _section(lines, "BOARD APPLICABILITY")
    if bapp:
        lines.append(f"State:       {bapp.get('state')}")
        if established:
            lines.append(
                f"Board:       {bapp.get('board_model_number')} "
                f"(scope {bapp.get('established_scope')})")
        if bapp.get("reason"):
            lines.append(f"Basis:       {bapp['reason']}")
        lines.append(
            f"Resolver:    version {bapp.get('resolver_version')} "
            f"(the decision is recorded in the case's "
            f"applicability ledger)")
    else:
        lines.append("Board applicability was not evaluated for "
                     "this report.")
    corr = report.get("profile_correction")
    if corr:
        lines.append(
            f"Profile correction: {corr['field']} corrected from "
            f"{corr['previous_value']} to {corr['corrected_value']} "
            f"({corr['previous_package']} -> "
            f"{corr['corrected_package']}); reason: {corr['reason']}; "
            f"date: {corr['date']}; affected case: "
            f"{corr['affected_case']}. {corr['detail']}")
    for anchor in report.get("continuity_anchors") or []:
        lines.append(
            f"Continuity anchor (continuity-verified): pin "
            f"{anchor['pin']} ({anchor['signal']}) <-> finger "
            f"{anchor['finger']}, ~0.5 ohm (Adam's survey, "
            f"2026-12-25).")

    # ------------------------------ 6. physical pin / route diagnosis
    _section(lines, "PHYSICAL PIN / ROUTE DIAGNOSIS")
    lines.append(f"Status:      {topo_status}")
    if report["claims"]:
        lines.append("PIN / ROUTING CLAIMS (claim layer G8)")
        for claim in report["claims"]:
            refs = "; ".join(
                f"{r.get('kind')} {r.get('purpose')} {r.get('status')}"
                for r in claim.get("evidence_refs") or [])
            auth = claim.get("authorization")
            if auth is None:
                auth_note = "authorization not recorded"
            elif auth.get("authorized"):
                auth_note = "authorized"
            else:
                auth_note = "not authorized"
            lines.append(
                f"[{claim['status']}] (claim "
                f"{claim.get('claim_id')}; evidence: {refs}; "
                f"{auth_note}) {sanitize_text(claim['text'])}")
    if report.get("claim_rejections"):
        lines.append("WITHHELD BOARD CLAIMS (claim authorization, G9)")
        lines.append(
            "Board-specific claims were generated as candidates but "
            "are NOT rendered: the claim authorization service "
            "withheld them for this case.")
        for rej in report["claim_rejections"]:
            lines.append(f"  withheld {rej['claim_id']}: "
                         f"{rej['reason_code']}")
    if scope:
        lines.append(
            f"Evidence scope: {scope.get('faulty_nets', 0)} faulty "
            f"nets -- photo-inferred routes: "
            f"{', '.join(scope.get('photo_inferred_route_nets', [])) or 'none'}; "
            f"unverified via paths: "
            f"{', '.join(scope.get('via_unverified_nets', [])) or 'none'}.")
    if not report["claims"] and not report.get("claim_rejections"):
        if topo_status == "board_unresolved":
            lines.append(
                "No pin or route claims: the board is not "
                "established, so no physical localization is "
                "claimed for this case (gate G9).")
        else:
            lines.append("No pin or route claims for this case.")

    # ------------------------------------- 7. evidence and confidence
    _section(lines, "EVIDENCE AND CONFIDENCE")
    hyp = report.get("hypotheses")
    if hyp and hyp.get("hypotheses"):
        lines.append("HYPOTHESES (ranked; support = evidence-family "
                     "weight, not probability)")
        for h in hyp["hypotheses"]:
            mark = " <==" if h["id"] == hyp.get("leading") else ""
            lines.append(f"  support {h['support']:>5}: "
                         f"{sanitize_text(h['label'])}{mark}")
        d = hyp["control_discount"]
        if d.get("applied"):
            lines.append(f"  control discount: adapter hypothesis "
                         f"{d['before']} -> {d['after']} (x{d['factor']}"
                         f" by control read "
                         f"'{sanitize_text(d['control'])}'); cart-"
                         f"specific contact hypothesis NOT discounted")
        elif d.get("not_applied_reason") == "cross_rig":
            lines.append(
                f"  control note: control read "
                f"'{sanitize_text(d['control'])}' is "
                f"from a DIFFERENT rig ({d.get('control_rig')}) than "
                f"this diagnosis ({d.get('diagnosis_rig')}) -- "
                f"labelled cross-rig; adapter discount NOT applied")
        elif d.get("not_applied_reason") == "rig_unknown":
            lines.append(
                f"  control note: control read "
                f"'{sanitize_text(d['control'])}' has "
                f"incomplete rig identity -- adapter discount NOT "
                f"applied")
        conf = hyp["confidence"]
        lines.append(f"  observation certainty: "
                     f"{conf['observation_certainty']}")
        lines.append(f"  physical confirmation: "
                     f"{conf['physical_confirmation']}")
    else:
        lines.append("No hypothesis ranking applies to this "
                     "classification.")
    lines.append(f"Claim layer: {report.get('claim_layer')}")
    if scope:
        lines.append(
            "Qualification: pin/finger joins are document-derived; "
            "route claims never outrank their evidence -- "
            f"{len(scope.get('photo_inferred_route_nets', []))} "
            f"routes rest on board photographs and "
            f"{len(scope.get('via_unverified_nets', []))} via "
            f"locations are unverified with no location claimed.")

    # --------------------- 8. suggested next measurement / investigation
    _section(lines, "SUGGESTED NEXT MEASUREMENT OR INVESTIGATION")
    if report["next_steps"]:
        for i, step in enumerate(report["next_steps"], 1):
            lines.append(f"{i}. {step}")
    else:
        lines.append("None recorded.")

    # --------------------------- 9. acquisition, hashes, reproducibility
    _section(lines, "ACQUISITION, HASHES AND REPRODUCIBILITY")
    if report.get("file"):
        lines.append(f"File:        {report['file']}")
    lines.append(f"Size:        {report['size']} bytes")
    lines.append(f"SHA-256:     {report['sha256']}")
    lines.append(f"Platform:    {report['platform']}")
    lines.append(f"Class:       {report['classification']}")
    versions = report.get("versions") or {}
    if versions:
        lines.append(
            f"Versions:    engine {versions.get('engine')}, "
            f"dataset {versions.get('dataset')}, "
            f"schema {versions.get('schema')}, "
            f"resolver {versions.get('resolver')}")
    refs = report.get("byte_references") or []
    if refs:
        avail = sum(1 for r in refs if r.get("status") == "available")
        lines.append(
            f"Byte references: {len(refs)} registered, {avail} "
            f"available, {len(refs) - avail} unavailable (statuses "
            f"are recorded per reference in the case evidence).")
    return "\n".join(lines) + "\n"
