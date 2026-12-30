"""Application service (V2).

The one diagnose pipeline every surface (CLI, GUI, headless) goes
through. It composes: engine analysis (with progress events) ->
fingerprint + reference identification -> No-Intro catalogue partial
identification -> rig-tagged control read -> board applicability
resolution (G9) -> report -> claim authorization (G9) -> case
persistence. Surfaces receive the report plus view models; they never
touch the board library or the dataset directly.

Progress events are (stage, done, total, unit) with real units:
file_validation / header_parsing / bit_activity / aliasing /
image_integrity (from the engine), then identification (candidates
compared), board_applicability (case evaluated), physical_mapping
(joins resolved), claim_authorization (claims evaluated),
report_persistence (artifacts stored). A stage whose work has no
meaningful denominator reports total=None (indeterminate) -- never
an invented percentage.
"""

import hashlib
import json
import os
from pathlib import Path

from . import (applicability, authorize, caselinks, engine, identify,
               importer, logicalview, probesheet, report as reportmod,
               rig as rigmod, schema, schematic)

PLATFORM_NAMES = {"genesis": "Sega Genesis", "n64": "Nintendo 64"}
FAMILY_LABELS = {"genesis": "GENESIS", "n64": "N64", "gb": "GAME BOY",
                 "gba": "GAME BOY ADVANCE", "snes": "SNES"}


# ------------------------------------------------------------ references

class ByteReferenceUnavailableError(RuntimeError):
    """Typed failure: registered byte references cannot be resolved
    to files on disk. Raised by require_byte_references(); the
    diagnose pipeline itself records per-reference unavailable
    statuses instead (see load_references_with_status)."""


def _home_root():
    """The application home: CARTDIAG_HOME when set, else the project
    root (the folder that holds reference-dumps/). Mirrors
    cli.project_root without importing the CLI (dependency direction:
    cli -> service, never the reverse)."""
    env = os.environ.get("CARTDIAG_HOME")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[2]


def resolve_dumps_dir(dumps_dir=None):
    """Resolve the folder holding the registered reference dumps.

    Round 2, item 5: entry points disagreed about this folder -- the
    GUI worker passed ``home/"dumps"`` (nonexistent in dist homes;
    the real folder is ``reference-dumps``), so GUI diagnoses silently
    ran with NO byte references while headless diagnoses had them.
    Resolution is now the service layer's job, identical for every
    caller:

    1. the caller's folder, when it exists;
    2. a ``reference-dumps`` sibling of the caller's folder (the GUI
       case: ``home/"dumps"`` -> ``home/"reference-dumps"``);
    3. the application home's ``reference-dumps``;
    4. a ``reference-dumps`` in the working directory.

    Returns the resolved Path, or None when no candidate exists.
    """
    candidates = []
    if dumps_dir is not None:
        given = Path(dumps_dir)
        candidates.append(given)
        candidates.append(given.parent / "reference-dumps")
    candidates.append(_home_root() / "reference-dumps")
    candidates.append(Path.cwd() / "reference-dumps")
    for cand in candidates:
        if cand.is_dir():
            return cand
    return None


def load_references_with_status(conn, dumps_dir):
    """Registered reference dumps + a per-reference status list.

    Returns (refs, statuses). refs is what load_references always
    returned (only references whose bytes could be loaded).
    statuses has one entry per REGISTERED reference -- available or
    explicitly unavailable with a reason -- so a missing byte
    reference is visible in the result, never silently skipped
    (Round 2, item 5).
    """
    refs = []
    statuses = []
    resolved = Path(dumps_dir) if dumps_dir is not None else None
    for row in conn.execute(
            "SELECT rf.source_file_name, rf.role, rf.sha256,"
            " g.title AS game_title FROM rom_fingerprint rf"
            " JOIN rom_reference rr ON rr.id = rf.rom_reference_id"
            " JOIN game_variant gv ON gv.id = rr.game_variant_id"
            " JOIN game g ON g.id = gv.game_id").fetchall():
        entry = {
            "name": row["game_title"],
            "role": row["role"],
            "source_file_name": row["source_file_name"],
            "sha256": row["sha256"],
            "evidence_id": "byte-ref:%s" % row["sha256"],
            "path": None,
            "status": "unavailable",
            "reason": None,
        }
        if resolved is None:
            entry["reason"] = ("no reference-dumps directory could "
                               "be resolved")
        else:
            path = resolved / row["source_file_name"]
            entry["path"] = str(path)
            if not path.exists():
                entry["reason"] = "reference file not found in the " \
                                  "resolved dumps directory"
            else:
                data = path.read_bytes()
                if hashlib.sha256(data).hexdigest() != row["sha256"]:
                    entry["reason"] = ("reference file hash does not "
                                        "match the registered sha256")
                else:
                    entry["status"] = "available"
                    entry["size_bytes"] = len(data)
                    refs.append({
                        "name": row["game_title"],
                        "game_title": row["game_title"],
                        "role": row["role"],
                        "source_file_name": row["source_file_name"],
                        "sha256": row["sha256"],
                        "data": data,
                    })
        statuses.append(entry)
    return refs, statuses


def load_references(conn, dumps_dir):
    """Registered reference dumps as matcher inputs (bytes loaded from
    the dumps folder; the DB holds hashes and roles)."""
    refs, _statuses = load_references_with_status(conn, dumps_dir)
    return refs


def require_byte_references(conn, dumps_dir=None):
    """Strict variant for callers that cannot proceed without byte
    references: raises ByteReferenceUnavailableError (a typed
    failure) when the dumps directory cannot be resolved or any
    registered reference is unavailable. Returns the resolved
    dumps directory Path on success."""
    resolved = resolve_dumps_dir(dumps_dir)
    if resolved is None:
        raise ByteReferenceUnavailableError(
            "no reference-dumps directory could be resolved from "
            "dumps_dir=%r" % (dumps_dir,))
    _refs, statuses = load_references_with_status(conn, resolved)
    missing = [s for s in statuses if s["status"] != "available"]
    if missing:
        raise ByteReferenceUnavailableError(
            "%d registered byte reference(s) unavailable in %s: %s"
            % (len(missing), resolved,
               ", ".join(s["source_file_name"] for s in missing)))
    return resolved


def fingerprint_for(conn, digest):
    row = conn.execute(
        "SELECT rf.role, rf.source_file_name, g.title AS game_title"
        " FROM rom_fingerprint rf"
        " JOIN rom_reference rr ON rr.id = rf.rom_reference_id"
        " JOIN game_variant gv ON gv.id = rr.game_variant_id"
        " JOIN game g ON g.id = gv.game_id"
        " WHERE rf.sha256 = ?",
        (digest,),
    ).fetchone()
    return dict(row) if row else None


# ------------------------------------------------------------------ cases

def find_or_create_case(conn, analysis, file_name, rig_id,
                        fingerprint=None):
    """The case that owns this dump: the existing case whose
    acquisition matches the dump's hash, else a new case + acquisition
    recorded under the diagnosis rig. Returns (case_id,
    acquisition_id, target_rig_id)."""
    digest = analysis["sha256"]
    row = conn.execute(
        "SELECT id, case_id, rig_id FROM acquisition WHERE sha256 = ?"
        " ORDER BY id LIMIT 1", (digest,)).fetchone()
    if row:
        return row["case_id"], row["id"], row["rig_id"] or rig_id
    platform_name = PLATFORM_NAMES.get(analysis["platform"])
    platform_id = None
    if platform_name:
        platform_id = importer._get_or_create_platform(
            conn, platform_name)
    title = None
    if fingerprint and fingerprint.get("game_title"):
        title = fingerprint["game_title"]
    elif file_name:
        title = Path(file_name).stem
    cur = conn.execute(
        "INSERT INTO case_record (title, platform_id, status,"
        " opened_on, summary) VALUES (?, ?, 'open', date('now'), ?)",
        (title or "Untitled case", platform_id,
         "Case opened by diagnosis of %s." % (file_name or "a dump")))
    case_id = cur.lastrowid
    cur = conn.execute(
        "INSERT INTO acquisition (case_id, method, file_name,"
        " size_bytes, sha256, rig_id, notes) VALUES (?, ?, ?, ?, ?,"
        " ?, ?)",
        (case_id, "dump file diagnosis (V2 service)", file_name,
         analysis["size"], digest, rig_id,
         "Acquisition recorded by the V2 diagnose pipeline."))
    conn.commit()
    return case_id, cur.lastrowid, rig_id


def _control_rig(conn, control_sha):
    row = conn.execute(
        "SELECT rig_id FROM acquisition WHERE sha256 = ?"
        " AND rig_id IS NOT NULL ORDER BY id LIMIT 1",
        (control_sha,)).fetchone()
    return row[0] if row else None


def build_control(conn, references, analysis):
    """The registered clean control, rig-tagged. Returns (control
    dict or None, control_analysis or None). A control counts only if
    its own analysis is clean."""
    control_ref = next(
        (r for r in references if r["role"] == "control"), None)
    if control_ref is None or \
            control_ref["sha256"] == analysis["sha256"]:
        return None, None
    ca = engine.analyze_dump(control_ref["data"])
    clean = (ca["classification"] == "data_present"
             and not ca["constant_zero_data_bits"]
             and not ca["constant_one_data_bits"]
             and not ca["alias"]["bits"])
    control = {"present": True, "clean": clean,
               "comparable": ca["platform"] == analysis["platform"],
               "name": control_ref["source_file_name"],
               "rig_id": _control_rig(conn, control_ref["sha256"])}
    return control, ca


def dataset_version(conn):
    """The dataset version this database represents: the latest
    recorded dataset release (the No-Intro catalogue population
    records one), else the seed dataset's version."""
    try:
        row = conn.execute(
            "SELECT version FROM dataset_release ORDER BY id DESC"
            " LIMIT 1").fetchone()
    except Exception:
        row = None
    return row[0] if row else "m1-seed-1"


# --------------------------------------------------------------- pipeline

def diagnose_dump(conn, data, file_name=None, dumps_dir=None,
                  rig_id=None, progress=None, case_id=None):
    """Run the full V2 diagnosis for one dump.

    Returns a dict: {report, case_id, acquisition_id, context,
    assessment, map_view_model, analysis}.
    """
    def emit(stage, done, total, unit):
        if progress is not None:
            progress(stage, done, total, unit)

    rig_id = rig_id or rigmod.current_rig_id()
    analysis = engine.analyze_dump(data, progress=progress)
    fingerprint = fingerprint_for(conn, analysis["sha256"])
    # Byte references resolve through the service, identically for
    # every entry point (Round 2, item 5): a caller-supplied folder
    # that does not exist (the GUI's home/"dumps") falls back to the
    # canonical reference-dumps folder instead of silently yielding
    # zero references.
    resolved_dumps_dir = resolve_dumps_dir(dumps_dir)
    references, byte_ref_statuses = load_references_with_status(
        conn, resolved_dumps_dir)

    if case_id is None:
        case_id, acquisition_id, target_rig = find_or_create_case(
            conn, analysis, file_name, rig_id, fingerprint)
    else:
        row = conn.execute(
            "SELECT id, rig_id FROM acquisition WHERE case_id = ?"
            " AND sha256 = ?", (case_id, analysis["sha256"])).fetchone()
        if row:
            acquisition_id, target_rig = row["id"], row["rig_id"] or rig_id
        else:
            cur = conn.execute(
                "INSERT INTO acquisition (case_id, method, file_name,"
                " size_bytes, sha256, rig_id) VALUES (?, ?, ?, ?, ?, ?)",
                (case_id, "dump file diagnosis (V2 service)",
                 file_name, analysis["size"], analysis["sha256"],
                 rig_id))
            conn.commit()
            acquisition_id, target_rig = cur.lastrowid, rig_id

    control, control_analysis = build_control(conn, references, analysis)

    # Identification: reference matcher (inside build_report) plus the
    # catalogue ranking here.
    catalogue = identify.rank_catalogue_candidates(conn, data, analysis)
    compared = len(references) + catalogue.get("candidate_count", 0)
    emit("identification", compared, compared, "candidates compared")

    # Board applicability: the resolver decides from case evidence.
    assessment, scope, applicability_id = applicability.resolve_case(
        conn, case_id)
    emit("board_applicability", 1, 1, "case evaluated")
    family = PLATFORM_NAMES.get(analysis["platform"],
                                analysis["platform"])
    if scope is not None:
        graph = reportmod.load_board_graph_by_revision(
            conn, scope.board_revision_id)
        context = applicability.AuthorizedBoardContext(
            scope, graph, applicability_id=applicability_id)
        model_number = graph["model_number"] if graph else None
    else:
        context = applicability.UnresolvedBoardContext(
            family=analysis["platform"],
            applicability_id=applicability_id,
            reason=assessment.reason, state=assessment.state)
        model_number = None
    applicability_info = {
        "state": assessment.state,
        "established_scope": assessment.established_scope,
        "board_model_id": assessment.board_model_id,
        "board_revision_id": assessment.board_revision_id,
        "board_model_number": model_number,
        "applicability_id": applicability_id,
        "reason": assessment.reason,
        "resolver_version": applicability.RESOLVER_VERSION,
    }

    rep = reportmod.build_report(
        analysis, context=context, fingerprint=fingerprint,
        file_name=file_name, data=data, references=references,
        control=control, applicability_info=applicability_info,
        diagnosis_rig_id=target_rig)
    # Every artifact names the versions that produced it (Round 1,
    # item 1): engine, dataset, schema, resolver.
    rep["versions"] = {
        "engine": engine.ENGINE_VERSION,
        "dataset": dataset_version(conn),
        "schema": schema.SCHEMA_VERSION,
        "resolver": applicability.RESOLVER_VERSION,
    }
    # The board-independent logical fault view rides the report when
    # no board is established (Round 1, item 2). With an established
    # board the physical map governs and this stays None.
    rep["logical_view"] = (
        logicalview.build_logical_view(analysis)
        if isinstance(context, applicability.UnresolvedBoardContext)
        else None)
    rep["catalogue_identification"] = catalogue
    # One coherent identification story (Round 1, item 6): the
    # fingerprint path is the only 'exact'; the catalogue path is a
    # ranking, labelled as such; otherwise the identity is unknown.
    if fingerprint is not None:
        rep["identification_summary"] = {
            "status": "exact",
            "best": fingerprint.get("game_title"),
            "source": "sha256 fingerprint of a registered reference",
            "score": None,
        }
    elif catalogue.get("candidates"):
        rep["identification_summary"] = {
            "status": catalogue.get("result_status", "unknown"),
            "best": catalogue.get("best"),
            "source": "No-Intro catalogue ranking",
            "score": catalogue["candidates"][0]["agreement"],
            "score_label": "ranking score (similarity, not a "
                           "probability)",
        }
    else:
        rep["identification_summary"] = {
            "status": "unknown", "best": None, "source": None,
            "score": None,
        }
    byte_match = rep["identification_candidates"]
    if rep["identification_candidates"] is None and \
            catalogue.get("candidates"):
        # The catalogue ranking is the identification surface when no
        # byte-reference candidates exist; states stay honest
        # (catalogue-only is capped at provisional).
        rep["identification_candidates"] = catalogue
    # Display candidate policy (Round 2, item 6): the state-specific
    # candidate list every surface shows, computed once here so the
    # report and the GUI can never diverge. Presentation-only.
    rep["candidate_display"] = identify.candidate_display(
        summary=rep["identification_summary"], fingerprint=fingerprint,
        byte_match=byte_match, catalogue=catalogue)
    rep["byte_references"] = byte_ref_statuses

    # Physical mapping + claim authorization (G9). Candidate claims
    # exist only when an authorized graph produced them; each one is
    # decided by the authorization service and ledgered. A stage with
    # zero work items reports total=None (indeterminate) rather than
    # a fabricated denominator.
    candidates = rep["claims"]
    emit("physical_mapping", len(candidates), len(candidates) or None,
         "candidate claims built")
    if candidates:
        authorized, rejections = authorize.authorize_claims(
            conn, case_id, applicability_id, scope, candidates,
            evidence_by_net=rep["physical_topology"]["evidence_by_net"])
        # Provenance completeness (Round 1, item 3): stamp every
        # claim dict with its authorization decision, read back from
        # the ledger row authorize_claims just wrote.
        for claim in authorized:
            cid = authorize.claim_id_for(claim)
            row = conn.execute(
                "SELECT reason_code, applicability_id FROM"
                " claim_authorization WHERE case_id = ?"
                " AND claim_id = ? ORDER BY id DESC LIMIT 1",
                (case_id, cid)).fetchone()
            claim["authorization"] = {
                "authorized": True,
                "claim_id": cid,
                "reason_code": row[0] if row else "authorized",
                "applicability_id": (row[1] if row
                                     else applicability_id),
            }
        for rej in rejections:
            stamp = {"authorized": False,
                     "reason_code": rej["reason_code"]}
            rej["authorization"] = stamp
            if isinstance(rej.get("claim"), dict):
                rej["claim"]["authorization"] = stamp
        rep["claims"] = authorized
        rep["claim_rejections"] = rejections
        # Defense in depth: nothing rendered may lack an authorized
        # row for this case.
        authorize.verify_renderable(
            conn, case_id, [authorize.claim_id_for(c)
                            for c in authorized])
    emit("claim_authorization",
         len(candidates), len(candidates) or None, "claims evaluated")

    # Persistence: the Batman case keeps its V1 control linkage; every
    # case gets its analysis stored.
    case_title = conn.execute(
        "SELECT title FROM case_record WHERE id = ?",
        (case_id,)).fetchone()[0]
    if case_title.startswith("Batman") and control_analysis is not None:
        linkage = caselinks.persist_batman_analysis(
            conn, analysis, rep, control_analysis)
        if linkage is not None:
            rep["case_linkage"] = linkage
    else:
        caselinks.persist_analysis(conn, case_id, acquisition_id, rep)
    emit("report_persistence", 1, 1, "report stored")

    map_vm = build_map_view_model(context, analysis, rep)
    evidence = _evidence_bundle(
        case_id, acquisition_id, file_name, analysis, rep,
        byte_ref_statuses, resolved_dumps_dir)
    case_fingerprint = _case_fingerprint(evidence, rep)
    evidence["case_fingerprint"] = case_fingerprint
    return {"report": rep, "case_id": case_id,
            "acquisition_id": acquisition_id, "context": context,
            "assessment": assessment, "map_view_model": map_vm,
            "analysis": analysis, "evidence": evidence,
            "case_fingerprint": case_fingerprint,
            "dumps_dir": (str(resolved_dumps_dir)
                          if resolved_dumps_dir is not None else None)}


# ------------------------------------------------- evidence bundle (R2)

def _evidence_bundle(case_id, acquisition_id, file_name, analysis,
                     rep, byte_ref_statuses, resolved_dumps_dir):
    """The canonical complete result payload (Round 2, item 5).

    Every diagnosis -- headless or GUI -- carries: case/acquisition
    identity, the dump reference + hash, byte-range evidence
    references (each pointing at an existing artifact and a valid
    range within it), findings + provenance (claims with their
    evidence refs and authorization stamps), applicability +
    authorization decisions, engine/dataset versions, and artifact
    references. A byte reference that could not be loaded appears
    with status "unavailable" and a reason -- never silently absent.
    """
    byte_range_refs = []
    for st in byte_ref_statuses:
        if st["status"] != "available":
            continue
        size = st["size_bytes"]
        byte_range_refs.append({
            "evidence_id": st["evidence_id"] + ":full",
            "kind": "byte_range",
            "artifact": st["source_file_name"],
            "path": st["path"],
            "range": [0, size],
            "sha256": st["sha256"],
            "status": "available",
        })
        byte_range_refs.append({
            "evidence_id": st["evidence_id"] + ":header",
            "kind": "byte_range",
            "artifact": st["source_file_name"],
            "path": st["path"],
            "range": [0, min(0x200, size)],
            "sha256": st["sha256"],
            "status": "available",
        })
    header_span = min(0x200, analysis["size"])
    byte_range_refs.append({
        "evidence_id": "dump:%s:header" % analysis["sha256"],
        "kind": "byte_range",
        "artifact": file_name,
        "acquisition_id": acquisition_id,
        "range": [0, header_span],
        "sha256": analysis["sha256"],
        "status": "available",
    })
    available = sum(1 for s in byte_ref_statuses
                    if s["status"] == "available")
    if not byte_ref_statuses:
        ref_status = "unavailable"
    elif available == len(byte_ref_statuses):
        ref_status = "available"
    elif available:
        ref_status = "partially_unavailable"
    else:
        ref_status = "unavailable"
    return {
        "case_id": case_id,
        "acquisition_id": acquisition_id,
        "dump": {
            "file_name": file_name,
            "sha256": analysis["sha256"],
            "size_bytes": analysis["size"],
            "artifact": file_name,
        },
        "dumps_dir": (str(resolved_dumps_dir)
                      if resolved_dumps_dir is not None else None),
        "byte_reference_status": ref_status,
        "byte_references": byte_ref_statuses,
        "byte_range_refs": byte_range_refs,
        "findings": {
            "classification": rep.get("classification"),
            "constant_zero_data_bits":
                rep.get("constant_zero_data_bits"),
            "constant_one_data_bits":
                rep.get("constant_one_data_bits"),
            "alias": rep.get("alias"),
            "verdict": rep.get("verdict"),
        },
        "claims": [{
            "claim_id": c.get("claim_id"),
            "kind": c.get("kind"),
            "status": c.get("status"),
            "evidence_status": c.get("evidence_status"),
            "evidence_refs": c.get("evidence_refs"),
            "scope": c.get("scope"),
            "authorization": c.get("authorization"),
        } for c in rep.get("claims", [])],
        "claim_rejections": [{
            "claim_id": r.get("claim_id"),
            "reason_code": r.get("reason_code"),
        } for r in rep.get("claim_rejections", [])],
        "applicability": rep.get("board_applicability"),
        "authorization": {
            "authorized_claim_ids": sorted(
                (c.get("authorization") or {}).get("claim_id")
                for c in rep.get("claims", [])
                if (c.get("authorization") or {}).get("authorized")),
            "rejected_claim_ids": sorted(
                r.get("claim_id")
                for r in rep.get("claim_rejections", [])),
        },
        "identification_summary": rep.get("identification_summary"),
        "candidate_display": rep.get("candidate_display"),
        "versions": rep.get("versions"),
        "artifacts": {
            "case_id": case_id,
            "acquisition_id": acquisition_id,
            "analysis": "analysis_run stored for acquisition %s"
                        % acquisition_id,
            "report": "report dict of this result",
            "probe_sheet": "service.probe_sheet_for_case",
            "schematic": "service.schematic_for_case",
        },
    }


def _case_fingerprint(evidence, rep):
    """A path-independent fingerprint of the canonical result.

    Covers exactly what headless/GUI parity is judged on: dump hash,
    claim IDs + statuses + authorization decisions, evidence IDs,
    byte references (identity + hash + status, never paths),
    identification, applicability and versions. Two entry points
    producing the same diagnosis produce the same fingerprint.
    """
    canonical = {
        "dump_sha256": evidence["dump"]["sha256"],
        "dump_size": evidence["dump"]["size_bytes"],
        "byte_reference_status": evidence["byte_reference_status"],
        "byte_references": sorted(
            [s["source_file_name"], s["sha256"], s["status"]]
            for s in evidence["byte_references"]),
        "evidence_ids": sorted(
            r["evidence_id"] for r in evidence["byte_range_refs"]),
        "claims": sorted(
            [c["claim_id"], c["status"],
             (c["authorization"] or {}).get("authorized"),
             (c["authorization"] or {}).get("reason_code")]
            for c in evidence["claims"]),
        "claim_rejections": sorted(
            [r["claim_id"], r["reason_code"]]
            for r in evidence["claim_rejections"]),
        "identification_summary": rep.get("identification_summary"),
        "applicability": {
            k: (rep.get("board_applicability") or {}).get(k)
            for k in ("state", "established_scope", "board_model_id",
                      "board_revision_id", "resolver_version")
        },
        "versions": rep.get("versions"),
    }
    blob = json.dumps(canonical, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


# ------------------------------------------------------------- view model

def build_map_view_model(context, analysis, rep):
    """The main-map view model. Geometry appears ONLY when the board
    is established at revision scope; candidate identification lives
    in the side-panel fields and never carries geometry (V2 spec:
    candidate geometry never in the live map)."""
    platform = analysis["platform"]
    family_label = FAMILY_LABELS.get(platform, (platform or "?").upper())
    logical_faults = {
        "stuck_zero": rep.get("constant_zero_data_bits", []),
        "stuck_one": rep.get("constant_one_data_bits", []),
        "alias_bits": (rep.get("alias") or {}).get("bits", []),
    }
    candidates = []
    cat = rep.get("catalogue_identification") or {}
    display = rep.get("candidate_display") or {}
    shown = [c for c in display.get("candidates", [])
             if c.get("origin") == "catalogue"]
    if display:
        # Display policy (Round 2, item 6): the map's side panel
        # shows exactly what the shared policy allows for the state.
        for c in shown:
            candidates.append({
                "name": c["name"], "score": c["score"],
                "evidence_used": c["evidence_used"],
                "evidence_missing": c["evidence_missing"]})
    else:
        for c in cat.get("candidates", [])[:5]:
            candidates.append({"name": c["name"], "score": c["agreement"],
                               "evidence_used": c["evidence_used"],
                               "evidence_missing": c["evidence_missing"]})
    vm = {
        "family": platform,
        "family_label": family_label,
        "logical_faults": logical_faults,
        "logical_view": rep.get("logical_view"),
        "versions": rep.get("versions"),
        "identification_candidates": candidates,
        "identification_state": cat.get("state"),
        "board_identity": None,
        "geometry": None,
        "faulty_pins": [],
        "placeholder": {
            "kind": "family_placeholder",
            "label": f"{family_label} — BOARD PENDING",
            "board_rectangle": "blank",
            "shows_pin_numbers": False,
            "shows_routes": False,
            "shows_clusters": False,
        },
        "state": "dump_available",
    }
    if isinstance(context, applicability.AuthorizedBoardContext):
        graph = context.graph_snapshot
        cluster = rep.get("spatial_cluster") or {}
        vm["board_identity"] = {
            "model_number": graph.get("model_number"),
            "component_part": graph.get("component_part"),
            "scope": context.scope.established_scope,
            "profile_correction": graph.get("profile_correction"),
            "continuity_anchors": graph.get("continuity_anchors"),
        }
        vm["placeholder"] = None
        vm["geometry"] = {
            "pins": graph.get("pins", []),
            "nets": {name: {
                "pin_number": info.get("pin_number"),
                "finger_label": info.get("finger_label"),
                # Evidence differentiation (Round 1, item 2): the
                # pin/finger JOIN status is carried separately from
                # the ROUTE evidence statuses, so the map can show
                # the two apart instead of blending them.
                "join_status": ("document_derived"
                                if info.get("finger_label") else None),
                "route_statuses": sorted({
                    e["verification_status"]
                    for e in info.get("route_edges", [])}),
                "via_statuses": sorted({
                    n["verification_status"]
                    for n in info.get("via_nodes", [])}),
            } for name, info in graph.get("nets", {}).items()},
        }
        vm["faulty_pins"] = cluster.get("faulty_pins", [])
        vm["state"] = ("physical_diagnosis_complete"
                       if rep.get("verdict") else
                       "board_revision_established")
    return vm


# ------------------------------------------------------- other surfaces

def probe_sheet_for_case(conn, result):
    """Probe sheet for a diagnosed case. An unresolved board yields a
    sheet with no pin rows and no board procedures -- the generic
    path only (the G9 gate applied to this surface)."""
    rep = result["report"]
    context = result["context"]
    if isinstance(context, applicability.AuthorizedBoardContext):
        graph = context.graph_snapshot
        platform_id = None
        row = conn.execute(
            "SELECT platform_id FROM board_model WHERE id = ?",
            (context.board_model_id,)).fetchone()
        platform_id = row[0] if row else None
        return probesheet.build_probe_sheet(
            conn, rep, board=graph,
            board_revision_id=context.board_revision_id,
            platform_id=platform_id)
    return probesheet.build_probe_sheet(conn, rep, board=None)


def schematic_for_case(conn, result, faulty_pins=()):
    """Schematic SVG export for a diagnosed case, or None when the
    board is unresolved (no map exists to export)."""
    context = result["context"]
    if not isinstance(context, applicability.AuthorizedBoardContext):
        return None
    if context.board_revision_id is None:
        return None
    svg, _layout = schematic.render_map_svg(
        conn, context.board_revision_id, faulty_pins=faulty_pins)
    return svg
