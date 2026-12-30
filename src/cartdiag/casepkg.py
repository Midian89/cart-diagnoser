"""Milestone 3: self-contained case packages + evidence promotion.

A case package is a directory:
  case.sqlite    its own SQLite DB (schema v1) holding the case's
                 rows plus the context rows they reference
  dump.bin       the acquisition dump, byte-identical, immutable
  manifest.json  case identity, dump hash/size, per-table row counts
  analysis.json  the latest analysis run's result, when one exists

Promotion path (anti-circularity, round-3 design): a closed case
never writes to the shipped KB directly. Evidence is drafted as a
case_evidence_candidate, submitted, and only a review can turn it
into a KB record -- and the record it creates cites the case as its
source and starts at a low grade. The physical measurement is the
evidence, never the fact that the software suggested taking it.
"""

import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from . import schema

CASE_TABLES = (
    "acquisition", "analysis_run", "case_observation",
    "case_hypothesis", "physical_measurement", "repair_action",
    "case_outcome", "case_evidence_candidate",
)

_KIND_TO_TABLE = {
    "observation": "fault_observation",
    "hypothesis": "fault_hypothesis",
    "procedure": "repair_procedure",
}


def _sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def export_case(conn, case_id, out_dir, dumps_dir):
    """Export one case as a self-contained package. Returns the
    manifest dict."""
    out_dir = Path(out_dir)
    dumps_dir = Path(dumps_dir)
    rows = conn.execute(
        "SELECT * FROM case_record WHERE id = ?", (case_id,)
    ).fetchall()
    if not rows:
        raise ValueError(f"no such case: {case_id}")
    case = dict(rows[0])

    out_dir.mkdir(parents=True, exist_ok=True)
    pkg_db = out_dir / "case.sqlite"
    if pkg_db.exists():
        pkg_db.unlink()
    pkg = schema.connect(pkg_db)
    schema.create_schema(pkg)

    def columns(table):
        return [r[1] for r in conn.execute(
            f"PRAGMA main.table_info({table})").fetchall()]

    def copy_rows(table, where, args):
        cols = columns(table)
        rows = conn.execute(
            f"SELECT {', '.join(cols)} FROM {table} WHERE {where}",
            args).fetchall()
        if rows:
            marks = ", ".join("?" for _ in cols)
            pkg.executemany(
                f"INSERT OR IGNORE INTO {table}"
                f" ({', '.join(cols)}) VALUES ({marks})",
                [tuple(r) for r in rows])
        return len(rows)

    counts = {}
    try:
        # Context rows first: the case row references them, and the
        # package enforces foreign keys.
        if case["platform_id"]:
            copy_rows("platform", "id = ?", (case["platform_id"],))
        if case["board_revision_id"]:
            copy_rows("board_model",
                      "id = (SELECT board_model_id FROM"
                      " board_revision WHERE id = ?)",
                      (case["board_revision_id"],))
            copy_rows("board_revision", "id = ?",
                      (case["board_revision_id"],))
        if case["game_variant_id"]:
            copy_rows("game",
                      "id = (SELECT game_id FROM game_variant"
                      " WHERE id = ?)", (case["game_variant_id"],))
            copy_rows("game_variant", "id = ?",
                      (case["game_variant_id"],))
        # Board context for the case's applicability decisions,
        # whose revision may differ from the case's own revision.
        for rev_id, in conn.execute(
                "SELECT DISTINCT board_revision_id FROM"
                " case_board_applicability WHERE case_id = ?"
                " AND board_revision_id IS NOT NULL", (case_id,)):
            copy_rows("board_model",
                      "id = (SELECT board_model_id FROM"
                      " board_revision WHERE id = ?)", (rev_id,))
            copy_rows("board_revision", "id = ?", (rev_id,))
        # Schema v2 mutual reference: case_record points at its
        # latest applicability decision, and each decision points
        # back at the case. Neither strict order satisfies both
        # foreign keys, so the case row is copied with the pointer
        # nulled, the decisions are copied, and the pointer is
        # restored. (Round 1 find: before this, exporting any case
        # with a current applicability decision failed outright,
        # and the v2 ledgers were silently absent from packages.)
        case_cols = columns("case_record")
        pointer = case.get("current_board_applicability_id")
        row = dict(case)
        row["current_board_applicability_id"] = None
        marks = ", ".join("?" for _ in case_cols)
        pkg.execute(
            f"INSERT OR IGNORE INTO case_record"
            f" ({', '.join(case_cols)}) VALUES ({marks})",
            tuple(row[c] for c in case_cols))
        counts["case_record"] = 1
        counts["case_board_applicability"] = copy_rows(
            "case_board_applicability", "case_id = ?", (case_id,))
        if pointer is not None:
            pkg.execute(
                "UPDATE case_record SET"
                " current_board_applicability_id = ? WHERE id = ?",
                (pointer, case_id))
        for table in CASE_TABLES:
            counts[table] = copy_rows(
                table, "case_id = ?", (case_id,))
        # The authorization ledger references both the applicability
        # decisions and analysis runs: it copies last.
        counts["claim_authorization"] = copy_rows(
            "claim_authorization", "case_id = ?", (case_id,))
        pkg.commit()
    finally:
        pkg.close()

    # The dump: first acquisition with a file name. Byte-identical
    # copy; the package never modifies it afterwards.
    acq = conn.execute(
        "SELECT * FROM acquisition WHERE case_id = ? AND file_name"
        " IS NOT NULL ORDER BY id LIMIT 1", (case_id,)
    ).fetchone()
    dump_info = None
    if acq is not None:
        src = dumps_dir / acq["file_name"]
        data = src.read_bytes()
        digest = _sha256_bytes(data)
        if acq["sha256"] is not None and digest != acq["sha256"]:
            raise ValueError(
                "dump on disk does not match the acquisition hash; "
                "refusing to package a dump that is not the record")
        (out_dir / "dump.bin").write_bytes(data)
        dump_info = {"file": "dump.bin",
                     "source_file_name": acq["file_name"],
                     "sha256": digest, "size_bytes": len(data)}

    latest = conn.execute(
        "SELECT result_json, engine_version, dataset_version,"
        " created_at FROM analysis_run WHERE case_id = ?"
        " ORDER BY id DESC LIMIT 1", (case_id,)
    ).fetchone()
    if latest is not None and latest["result_json"]:
        (out_dir / "analysis.json").write_text(
            json.dumps(json.loads(latest["result_json"]), indent=2)
            + "\n")

    manifest = {
        "format": "cartdiag-case-package",
        "format_version": 1,
        "case_id": case_id,
        "title": case["title"],
        "status": case["status"],
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "schema_version": schema.SCHEMA_VERSION,
        "dump": dump_info,
        "tables": counts,
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n")
    return manifest


def import_case_package(pkg_dir, dest_db_path):
    """Re-import a case package as a standalone database and verify
    it end to end. Returns a summary dict."""
    pkg_dir = Path(pkg_dir)
    manifest = json.loads((pkg_dir / "manifest.json").read_text())
    if manifest.get("format") != "cartdiag-case-package":
        raise ValueError("not a cartdiag case package")

    pkg_db = pkg_dir / "case.sqlite"
    dest = Path(dest_db_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(pkg_db, dest)

    conn = schema.connect(dest)
    try:
        version = schema.schema_version(conn)
        if version != manifest["schema_version"]:
            raise ValueError(
                f"schema version mismatch: package {manifest['schema_version']}"
                f" vs database {version}")
        case = conn.execute(
            "SELECT * FROM case_record WHERE id = ?",
            (manifest["case_id"],),
        ).fetchone()
        if case is None or case["title"] != manifest["title"]:
            raise ValueError("case row missing or title mismatch")
        counts = {}
        for table in ("case_record", "case_board_applicability",
                      "claim_authorization") + CASE_TABLES:
            counts[table] = conn.execute(
                f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        if counts != manifest["tables"]:
            raise ValueError(
                f"row counts differ from manifest: {counts} vs"
                f" {manifest['tables']}")
        analyses = conn.execute(
            "SELECT COUNT(*) FROM analysis_run WHERE case_id = ?",
            (manifest["case_id"],),
        ).fetchone()[0]
    finally:
        conn.close()

    dump_info = manifest["dump"]
    if dump_info is not None:
        data = (pkg_dir / dump_info["file"]).read_bytes()
        if len(data) != dump_info["size_bytes"] or \
                _sha256_bytes(data) != dump_info["sha256"]:
            raise ValueError("dump.bin fails manifest hash/size check")

    return {"title": manifest["title"], "case_id": manifest["case_id"],
            "tables": counts, "analysis_runs": analyses,
            "dump": dump_info, "db_path": str(dest)}


# ------------------------------------------------------------- promotion

def draft_candidate(conn, case_id, candidate_kind, description):
    """Draft a piece of case evidence for KB promotion. This is the
    ONLY way case material starts toward the KB."""
    if candidate_kind not in _KIND_TO_TABLE:
        raise ValueError(f"unknown candidate kind: {candidate_kind}")
    cur = conn.execute(
        "INSERT INTO case_evidence_candidate (case_id, candidate_kind,"
        " description, status) VALUES (?, ?, ?, 'draft')",
        (case_id, candidate_kind, description),
    )
    conn.commit()
    return cur.lastrowid


def submit_candidate(conn, candidate_id):
    row = conn.execute(
        "SELECT status FROM case_evidence_candidate WHERE id = ?",
        (candidate_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"no such candidate: {candidate_id}")
    if row[0] != "draft":
        raise ValueError(
            f"candidate {candidate_id} is {row[0]}, not draft")
    conn.execute(
        "UPDATE case_evidence_candidate SET status = 'submitted'"
        " WHERE id = ?", (candidate_id,))
    conn.commit()


def review_candidate(conn, candidate_id, *, accept, scope,
                     platform_id=None, board_model_id=None,
                     board_revision_id=None, component_id=None,
                     grade="E1", title=None):
    """Review a submitted candidate. On acceptance, creates the KB
    record (citing the case as its source, at the given grade) and
    its knowledge-applicability row. Returns the new KB record id, or None on
    rejection. Raises unless the candidate is 'submitted': a draft
    cannot be reviewed, and nothing bypasses the candidate table."""
    row = conn.execute(
        "SELECT * FROM case_evidence_candidate WHERE id = ?",
        (candidate_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"no such candidate: {candidate_id}")
    if row["status"] != "submitted":
        raise ValueError(
            f"candidate {candidate_id} is {row['status']}; only a"
            " submitted candidate can be reviewed")
    if not accept:
        conn.execute(
            "UPDATE case_evidence_candidate SET status = 'rejected'"
            " WHERE id = ?", (candidate_id,))
        conn.commit()
        return None

    case = conn.execute(
        "SELECT title FROM case_record WHERE id = ?",
        (row["case_id"],),
    ).fetchone()
    source_title = f"Case evidence: {case['title']}"
    src = conn.execute(
        "SELECT id FROM source WHERE title = ?", (source_title,)
    ).fetchone()
    if src:
        source_id = src[0]
    else:
        cur = conn.execute(
            "INSERT INTO source (source_type, title, locator, notes)"
            " VALUES ('case', ?, NULL, ?)",
            (source_title,
             "Promoted from a diagnostic case through the reviewed"
             " candidate path (case_evidence_candidate)."),
        )
        source_id = cur.lastrowid

    kind = row["candidate_kind"]
    table = _KIND_TO_TABLE[kind]
    rec_title = title or row["description"].split("\n")[0][:120]
    cur = conn.execute(
        f"INSERT INTO {table} (title, description, evidence_grade,"
        " source_id) VALUES (?, ?, ?, ?)",
        (rec_title, row["description"], grade, source_id),
    )
    record_id = cur.lastrowid
    conn.execute(
        "INSERT INTO knowledge_applicability (subject_kind, subject_id, scope,"
        " platform_id, board_model_id, board_revision_id, component_id,"
        " notes) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (kind, record_id, scope, platform_id, board_model_id,
         board_revision_id, component_id,
         f"Promoted from case {row['case_id']} via candidate"
         f" {candidate_id}."),
    )
    conn.execute(
        "UPDATE case_evidence_candidate SET status = 'accepted'"
        " WHERE id = ?", (candidate_id,))
    conn.commit()
    return record_id
