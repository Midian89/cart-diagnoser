"""Case linkage (data layer): persist analyses against cases.

Records an analysis_run for a diagnosed case, the headline
case_observation rows, the ranked case_hypothesis rows, and the
control-read relationship: a control acquisition is stored on the
same case with its controlling relationship stated in its method and
notes (schema v1 has no dedicated control column; the round-3 design's
explicit control_read relationship is carried in the record text
until a schema migration gives it a column).

Idempotent: re-running with the same engine version against the same
acquisition returns the existing analysis_run instead of duplicating.
"""

import json

from . import engine as _engine  # only for ENGINE_VERSION
from . import rig


def _find_case(conn, title_like):
    return conn.execute(
        "SELECT id FROM case_record WHERE title LIKE ?",
        (title_like,),
    ).fetchone()


def _find_acquisition(conn, case_id, sha256):
    return conn.execute(
        "SELECT id FROM acquisition WHERE case_id = ? AND sha256 = ?",
        (case_id, sha256),
    ).fetchone()


def ensure_control_acquisition(conn, case_id, target_acquisition_id,
                               control_file, control_sha256,
                               control_size, rig_id=None):
    """Record the control read on the case, linked to the acquisition
    it controls. Returns the control acquisition id."""
    row = _find_acquisition(conn, case_id, control_sha256)
    if row:
        if rig_id:
            conn.execute(
                "UPDATE acquisition SET rig_id = ? WHERE id = ?"
                " AND rig_id IS NULL", (rig_id, row[0]))
            conn.commit()
        return row[0]
    cur = conn.execute(
        "INSERT INTO acquisition (case_id, method, file_name,"
        " size_bytes, sha256, rig_id, notes)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (case_id,
         "RetroBlaster Mini, Genesis adapter (control read)",
         control_file, control_size, control_sha256, rig_id,
         "CONTROL READ: bit-perfect known-good control through the "
         f"same device/adapter configuration; controls acquisition "
         f"id {target_acquisition_id} on this case. Discounts the "
         "adapter/acquisition hypothesis (x0.1) only when the rig "
         "matches the diagnosis rig (schema v2); does NOT discount "
         "cart-specific contact faults."),
    )
    conn.commit()
    return cur.lastrowid


def persist_analysis(conn, case_id, acquisition_id, report,
                     dataset_version="m1-seed-1"):
    """Store one analysis_run + observations + ranked hypotheses.

    Returns the analysis_run id (existing id if this engine version
    already ran against this acquisition).
    """
    existing = conn.execute(
        "SELECT id FROM analysis_run WHERE acquisition_id = ?"
        " AND engine_version = ?",
        (acquisition_id, _engine.ENGINE_VERSION),
    ).fetchone()
    if existing:
        return existing[0]
    cur = conn.execute(
        "INSERT INTO analysis_run (case_id, acquisition_id,"
        " engine_version, dataset_version, result_json)"
        " VALUES (?, ?, ?, ?, ?)",
        (case_id, acquisition_id, _engine.ENGINE_VERSION,
         dataset_version, json.dumps(report)),
    )
    run_id = cur.lastrowid

    observations = []
    stuck = (report.get("constant_zero_data_bits", [])
             + report.get("constant_one_data_bits", []))
    if stuck:
        observations.append((
            "stuck_data_bits",
            "Data lines held constant: " + ", ".join(stuck),
            {"constant_zero": report.get("constant_zero_data_bits"),
             "constant_one": report.get("constant_one_data_bits")}))
    alias = report.get("alias") or {}
    if alias.get("bits"):
        observations.append((
            "address_aliasing",
            "Exact aliasing on byte address bit(s) %s (mask %s, "
            "claim grade: %s)"
            % (", ".join("A%d" % b for b in alias["bits"]),
               alias.get("mask_hex"), alias.get("claim_grade")),
            {"bits": alias["bits"], "mask": alias.get("mask"),
             "verified": alias.get("verified"),
             "unique_bytes": alias.get("unique_bytes")}))
    cluster = report.get("spatial_cluster")
    if cluster:
        observations.append((
            "spatial_cluster",
            "Faulty signals cluster on ROM pins %d-%d (%s side)"
            % (cluster["pin_interval"][0], cluster["pin_interval"][1],
               cluster["dominant_side"]),
            cluster))
    for kind, text, detail in observations:
        conn.execute(
            "INSERT INTO case_observation (case_id, analysis_run_id,"
            " observation_kind, description, detail_json)"
            " VALUES (?, ?, ?, ?, ?)",
            (case_id, run_id, kind, text, json.dumps(detail)))

    hyp = report.get("hypotheses") or {}
    for rank, h in enumerate(hyp.get("hypotheses", []), 1):
        conn.execute(
            "INSERT INTO case_hypothesis (case_id, hypothesis_text,"
            " support_status, notes) VALUES (?, ?, ?, ?)",
            (case_id,
             h["label"],
             "rank_%d_support_%s" % (rank, h["support"]),
             json.dumps({"hypothesis_id": h["id"],
                         "families": h["families"],
                         "notes": h["notes"],
                         "analysis_run_id": run_id})))
    conn.commit()
    return run_id


def persist_batman_analysis(conn, analysis, report, control_analysis,
                            control_file="Sonic2SG.md"):
    """Persist the Batman analysis against the M1-seeded Batman case,
    with the Sonic 2 acquisition linked as its control read.

    Returns {'case_id', 'acquisition_id', 'control_acquisition_id',
    'analysis_run_id'} or None if the case/acquisition is missing.
    """
    case = _find_case(conn, "Batman%")
    if case is None:
        return None
    case_id = case[0]
    acq = _find_acquisition(conn, case_id, analysis["sha256"])
    if acq is None:
        return None
    acquisition_id = acq[0]
    control_acq_id = ensure_control_acquisition(
        conn, case_id, acquisition_id, control_file,
        control_analysis["sha256"], control_analysis["size"],
        rig_id=rig.SEED_SESSION_RIG)
    run_id = persist_analysis(conn, case_id, acquisition_id, report)
    return {
        "case_id": case_id,
        "acquisition_id": acquisition_id,
        "control_acquisition_id": control_acq_id,
        "analysis_run_id": run_id,
    }
