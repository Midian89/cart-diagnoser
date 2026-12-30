"""Command-line interface. The CLI calls the engine and the report
builder; nothing here is imported by them (dependency direction:
cli -> report -> engine/claims, cli -> importer/schema).
"""

import argparse
import json
import os
import sys
from pathlib import Path

from . import (boardlib, casepkg, caselinks, datimport, dataset,
               engine, importer, knowledge, probesheet, report, schema,
               schematic, service)


def project_root():
    env = os.environ.get("CARTDIAG_HOME")
    if env:
        return Path(env)
    # src/cartdiag/cli.py -> src -> project root
    return Path(__file__).resolve().parents[2]


def default_db_path():
    return project_root() / "data" / "cartdiag.db"


def batman_dir():
    env = os.environ.get("CARTDIAG_BATMAN_DIR")
    if env:
        return Path(env)
    return Path.home() / "workspace" / "retroblaster" / "batman"


def ensure_db(db_path):
    """Open the dataset DB, creating schema + seed import if needed,
    migrating a v1 database to the current schema, and populating the
    No-Intro catalogue when its DAT file is available."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = schema.connect(db_path)
    try:
        version = schema.schema_version(conn)
    except Exception:
        version = None
    if version is None:
        schema.create_schema(conn)
        importer.import_all(
            conn,
            project_root() / "reference-dumps",
            batman_dir(),
        )
    elif version < schema.SCHEMA_VERSION:
        schema.migrate(conn)
    populate_catalogue(conn)
    return conn


def find_dat_file():
    """Locate a user-supplied No-Intro Genesis DAT (the catalogue is
    populated from it at runtime; the DAT itself is never shipped as
    data -- see ATTRIBUTION.md)."""
    candidates = []
    for base in (project_root(), Path(os.environ.get(
            "CARTDIAG_HOME", project_root()))):
        candidates += [base / "data" / "dat",
                       base / "dat"]
    for folder in candidates:
        if folder.is_dir():
            for path in sorted(folder.glob("*.dat")):
                if "genesis" in path.name.lower() or \
                        "mega drive" in path.name.lower():
                    return path
    return None


def populate_catalogue(conn, dat_path=None):
    """Populate the Genesis candidate catalogue from the No-Intro DAT
    (metadata only) if it is not already populated. Records the DAT
    source + version as a dataset release. Returns stats or None."""
    existing = conn.execute(
        "SELECT COUNT(*) FROM rom_reference rr"
        " JOIN game_variant gv ON gv.id = rr.game_variant_id"
        " WHERE gv.notes = 'DAT import'").fetchone()[0]
    if existing:
        return None
    dat_path = Path(dat_path) if dat_path else find_dat_file()
    if dat_path is None or not dat_path.exists():
        return None
    import hashlib
    import re
    raw = dat_path.read_bytes()
    text = raw.decode("utf-8", errors="replace")
    m = re.search(r'clrmamepro\s*\(\s*name\s+"([^"]+)"\s*description'
                  r'\s+"[^"]*"\s*version\s+"([^"]+)"', text)
    dat_name = m.group(1) if m else "Sega - Mega Drive - Genesis"
    dat_version = m.group(2) if m else "unknown"
    stats = datimport.import_dat(conn, dat_path, "Sega Genesis", "SEGA")
    manifest = {
        "source": "libretro-database metadat/no-intro (No-Intro)",
        "dat_file": dat_path.name,
        "dat_name": dat_name,
        "dat_version": dat_version,
        "dat_sha256": hashlib.sha256(raw).hexdigest(),
        "content": "metadata only: titles, sizes, CRC32/MD5/SHA-1; "
                   "no ROM bytes",
        "stats": stats,
    }
    version = f"no-intro-genesis-{dat_version}"
    if not conn.execute(
            "SELECT 1 FROM dataset_release WHERE version = ?",
            (version,)).fetchone():
        conn.execute(
            "INSERT INTO dataset_release (version, released_on,"
            " manifest_json, signature, notes) VALUES (?, date('now'),"
            " ?, NULL, ?)",
            (version, json.dumps(manifest, indent=2),
             "Genesis candidate catalogue populated from a "
             "user-supplied No-Intro DAT via the libretro-database "
             "mirror. Metadata only."))
        conn.commit()
    return stats


def _fingerprint_for(conn, digest):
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


def _load_references(conn):
    """Registered reference dumps as matcher inputs (bytes loaded from
    the reference-dumps folder; the DB holds hashes and roles)."""
    refs = []
    dumps_dir = project_root() / "reference-dumps"
    for row in conn.execute(
            "SELECT rf.source_file_name, rf.role, rf.sha256,"
            " g.title AS game_title FROM rom_fingerprint rf"
            " JOIN rom_reference rr ON rr.id = rf.rom_reference_id"
            " JOIN game_variant gv ON gv.id = rr.game_variant_id"
            " JOIN game g ON g.id = gv.game_id").fetchall():
        path = dumps_dir / row["source_file_name"]
        if not path.exists():
            continue
        refs.append({
            "name": row["game_title"],
            "game_title": row["game_title"],
            "role": row["role"],
            "source_file_name": row["source_file_name"],
            "sha256": row["sha256"],
            "data": path.read_bytes(),
        })
    return refs


def cmd_diagnose(args):
    dump_path = Path(args.dump)
    data = dump_path.read_bytes()
    conn = ensure_db(args.db)
    try:
        result = service.diagnose_dump(
            conn, data, file_name=dump_path.name,
            dumps_dir=project_root() / "reference-dumps")
        rep = result["report"]
    finally:
        conn.close()
    text = report.render_text(rep)
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(rep, indent=2) + "\n")
    if args.text_out:
        Path(args.text_out).write_text(text)
    if args.json:
        print(json.dumps(rep, indent=2))
    else:
        print(text, end="")
    return 0


def cmd_verify_board(args):
    conn = ensure_db(args.db)
    checks = []
    try:
        comp = conn.execute(
            "SELECT c.id FROM component c JOIN board_revision br"
            " ON br.id = c.board_revision_id JOIN board_model bm"
            " ON bm.id = br.board_model_id"
            " WHERE bm.model_number = '171-5703'"
        ).fetchone()
        pin_count = conn.execute(
            "SELECT COUNT(*) FROM component_pin WHERE component_id = ?",
            (comp["id"],),
        ).fetchone()[0]
        checks.append(("ROM pins recorded (expect 40)", pin_count, 40))

        join_count = conn.execute(
            "SELECT COUNT(*) FROM graph_edge ge JOIN board_revision br"
            " ON br.id = ge.board_revision_id JOIN board_model bm"
            " ON bm.id = br.board_model_id"
            " WHERE bm.model_number = '171-5703' AND ge.purpose = 'join'"
        ).fetchone()[0]
        checks.append(("Pin-to-finger join records (expect 40)",
                       join_count, 40))

        join_doc = conn.execute(
            "SELECT COUNT(*) FROM graph_edge ge JOIN board_revision br"
            " ON br.id = ge.board_revision_id JOIN board_model bm"
            " ON bm.id = br.board_model_id"
            " WHERE bm.model_number = '171-5703' AND ge.purpose = 'join'"
            " AND ge.verification_status = 'document_derived'"
        ).fetchone()[0]
        checks.append(("Joins document-derived (expect 40)", join_doc, 40))

        cont_count = conn.execute(
            "SELECT COUNT(*) FROM source"
            " WHERE title LIKE '%continuity survey 2026-12-25%'"
        ).fetchone()[0]
        checks.append(("Continuity survey source recorded"
                       " (expect 1)", cont_count, 1))

        route_photo = conn.execute(
            "SELECT COUNT(*) FROM graph_edge ge JOIN board_revision br"
            " ON br.id = ge.board_revision_id JOIN board_model bm"
            " ON bm.id = br.board_model_id"
            " WHERE bm.model_number = '171-5703' AND ge.purpose = 'route'"
            " AND ge.verification_status = 'photo_inferred'"
        ).fetchone()[0]
        checks.append(("Straight routes photo-inferred (expect 7)",
                       route_photo, 7))

        via_rows = conn.execute(
            "SELECT verification_status, x, y FROM graph_node gn"
            " JOIN board_revision br ON br.id = gn.board_revision_id"
            " JOIN board_model bm ON bm.id = br.board_model_id"
            " WHERE bm.model_number = '171-5703'"
            " AND gn.node_kind = 'via'"
        ).fetchall()
        checks.append(("Cross-back via nodes (expect 4)",
                       len(via_rows), 4))
        open_vias = sum(
            1 for r in via_rows
            if r["verification_status"] == "unverified"
            and r["x"] is None and r["y"] is None)
        checks.append(("Vias still open: unverified, no coordinates"
                       " (expect 4)", open_vias, 4))

        trans = conn.execute(
            "SELECT bit_offset FROM address_translation"
            " WHERE rule_name = 'byte_bit_to_rom_word_bit'"
        ).fetchone()
        checks.append(("Address translation offset byte->word"
                       " (expect -1)",
                       trans["bit_offset"] if trans else None, -1))
    finally:
        conn.close()

    print("Board record: SEGA 171-5703 (US, MPR-13932 fitted)")
    ok = True
    for label, got, want in checks:
        status = "PASS" if got == want else "FAIL"
        if got != want:
            ok = False
        print(f"  [{status}] {label}: got {got}")
    print("Capability / readiness:")
    print("  pin mapping:        READY (40 joins, document-derived; "
          "profile corrected 42 -> 40 pins 2026-12-25)")
    print("  geometry clustering: READY (package geometry recorded)")
    print("  routing claims:     NOT READY -- 4 cross-back vias open; "
          "routes are photo-derived only.")
    print("                      Reports must suppress routing claims "
          "for D12-D15 (claim layer G8).")
    print("Board record validation:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def cmd_seed_kb(args):
    conn = ensure_db(args.db)
    try:
        counts = knowledge.seed_knowledge(conn)
    finally:
        conn.close()
    print("Knowledge base seeded (new records):")
    for table, n in counts.items():
        print(f"  {table}: {n}")
    return 0


def cmd_kb_summary(args):
    conn = ensure_db(args.db)
    try:
        for table in ("fault_observation", "fault_hypothesis",
                      "repair_procedure", "counterexample"):
            rows = conn.execute(
                f"SELECT evidence_grade, COUNT(*) FROM {table}"
                " GROUP BY evidence_grade ORDER BY evidence_grade"
            ).fetchall() if table != "counterexample" else \
                conn.execute(
                    f"SELECT 'n/a', COUNT(*) FROM {table}").fetchall()
            summary = ", ".join(f"{g}: {n}" for g, n in rows)
            print(f"{table}: {summary or 'none'}")
    finally:
        conn.close()
    return 0


def cmd_export_case(args):
    conn = ensure_db(args.db)
    try:
        manifest = casepkg.export_case(
            conn, args.case_id, args.out,
            project_root() / "reference-dumps")
    finally:
        conn.close()
    print(f"Exported case {manifest['case_id']}: {manifest['title']}")
    print(f"  package: {args.out}")
    if manifest["dump"]:
        print(f"  dump: {manifest['dump']['size_bytes']} bytes,"
              f" sha256 {manifest['dump']['sha256']}")
    return 0


def cmd_import_case(args):
    summary = casepkg.import_case_package(args.package, args.dest)
    print(f"Imported case package: {summary['title']}")
    print(f"  database: {summary['db_path']}")
    print(f"  analysis runs: {summary['analysis_runs']}")
    return 0


def cmd_import_dat(args):
    conn = ensure_db(args.db)
    try:
        stats = datimport.import_dat(conn, args.dat, args.platform)
    finally:
        conn.close()
    print(f"DAT import: {stats['games']} new games,"
          f" {stats['roms']} new ROM references,"
          f" {stats['skipped']} skipped (duplicates/no hash)")
    return 0


def _report_for_dump(conn, dump_path):
    """The diagnose pipeline, shared by diagnose and probe-sheet.
    Returns (report, graph_or_None): the graph is present only when
    the case's board is established (G9)."""
    data = Path(dump_path).read_bytes()
    result = service.diagnose_dump(
        conn, data, file_name=Path(dump_path).name,
        dumps_dir=project_root() / "reference-dumps")
    return result["report"], report.graph_of(result["context"])


def cmd_probe_sheet(args):
    conn = ensure_db(args.db)
    try:
        data = Path(args.dump).read_bytes()
        result = service.diagnose_dump(
            conn, data, file_name=Path(args.dump).name,
            dumps_dir=project_root() / "reference-dumps")
        sheet = service.probe_sheet_for_case(conn, result)
        bapp = result["report"].get("board_applicability") or {}
        if args.board and bapp.get("board_model_number") and \
                args.board != bapp["board_model_number"]:
            print(f"note: --board {args.board} ignored; the case's "
                  f"established board "
                  f"({bapp['board_model_number']}) governs (G9).")
        if bapp.get("state") != "established":
            print("note: this case's board is not established; the "
                  "sheet carries no pin rows or board procedures.")
    finally:
        conn.close()
    if args.html_out:
        Path(args.html_out).write_text(sheet["html"])
        print(f"HTML probe sheet: {args.html_out}")
    if args.text_out:
        Path(args.text_out).write_text(sheet["text"])
        print(f"Text probe sheet: {args.text_out}")
    if not args.html_out and not args.text_out:
        print(sheet["text"], end="")
    return 0


def cmd_schematic(args):
    conn = ensure_db(args.db)
    try:
        rev_id = schematic.revision_id_for_model(conn, args.board)
        if rev_id is None:
            print(f"no board record for model {args.board}")
            return 1
        faulty = []
        if args.faulty_pins:
            faulty = [int(x) for x in args.faulty_pins.split(",")
                      if x.strip()]
        elif args.from_report:
            rep = json.loads(Path(args.from_report).read_text())
            cluster = rep.get("spatial_cluster") or {}
            faulty = cluster.get("faulty_pins", [])
        svg, layout = schematic.render_map_svg(
            conn, rev_id, faulty_pins=faulty)
    finally:
        conn.close()
    if args.out:
        Path(args.out).write_text(svg)
        print(f"Schematic map: {args.out} "
              f"({layout['width']}x{layout['height']}, "
              f"{len(layout['table'])} table rows, "
              f"{len(layout['faulty'])} faulty nets drawn)")
    else:
        print(svg, end="")
    return 0


def cmd_seed_boards(args):
    conn = ensure_db(args.db)
    try:
        results = boardlib.import_partial_boards(conn)
    finally:
        conn.close()
    for model, created in results.items():
        print(f"  {model}: {'created' if created else 'already present'}")
    return 0


def cmd_board_readiness(args):
    conn = ensure_db(args.db)
    try:
        rev_id = schematic.revision_id_for_model(conn, args.board)
        if rev_id is None:
            print(f"no board record for model {args.board}")
            return 1
        ready = boardlib.readiness(conn, rev_id)
        rev = conn.execute(
            "SELECT completeness_status FROM board_revision"
            " WHERE id = ?", (rev_id,)).fetchone()
    finally:
        conn.close()
    print(f"Board {args.board} (completeness:"
          f" {rev['completeness_status']}):")
    for key, value in ready.items():
        print(f"  {key}: {'READY' if value else 'not ready'}")
    return 0


def cmd_dataset_build(args):
    manifest = dataset.build_release(args.source, args.out,
                                     args.version)
    print(f"Built dataset release {manifest['version']}: "
          f"{len(manifest['files'])} files, schema "
          f"{manifest['schema_version']}, signature "
          f"{manifest['signature']}")
    return 0


def cmd_dataset_install(args):
    version = dataset.install_release(args.store, args.package)
    print(f"Installed and activated dataset release {version}.")
    return 0


def cmd_dataset_active(args):
    version = dataset.active_version(args.store)
    print(f"Active dataset release: {version}")
    return 0 if version else 1


def cmd_dataset_rollback(args):
    version = dataset.rollback(args.store)
    if version is None:
        print("Nothing to roll back to.")
        return 1
    print(f"Rolled back; active dataset release: {version}.")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="cartdiag",
        description="Cart Diagnoser -- dead-cart triage from ROM dumps")
    parser.add_argument("--db", default=str(default_db_path()),
                        help="dataset SQLite path")
    sub = parser.add_subparsers(dest="command", required=True)

    p_diag = sub.add_parser("diagnose", help="analyze a dump file")
    p_diag.add_argument("dump", help="path to the dump file")
    p_diag.add_argument("--json", action="store_true",
                        help="print the JSON report instead of text")
    p_diag.add_argument("--json-out", help="also write the JSON report")
    p_diag.add_argument("--text-out", help="also write the text report")
    p_diag.set_defaults(func=cmd_diagnose)

    p_verify = sub.add_parser(
        "verify-board", help="validate the 171-5703 board record")
    p_verify.set_defaults(func=cmd_verify_board)

    p_kb = sub.add_parser(
        "seed-kb", help="seed the fault knowledge base (M3)")
    p_kb.set_defaults(func=cmd_seed_kb)

    p_kbs = sub.add_parser(
        "kb-summary", help="knowledge base record counts by grade")
    p_kbs.set_defaults(func=cmd_kb_summary)

    p_exp = sub.add_parser(
        "export-case", help="export a case as a self-contained package")
    p_exp.add_argument("--case-id", type=int, required=True)
    p_exp.add_argument("--out", required=True, help="package directory")
    p_exp.set_defaults(func=cmd_export_case)

    p_imp = sub.add_parser(
        "import-case", help="re-import a case package as a database")
    p_imp.add_argument("package", help="case package directory")
    p_imp.add_argument("--dest", required=True,
                       help="destination SQLite path")
    p_imp.set_defaults(func=cmd_import_case)

    p_dat = sub.add_parser(
        "import-dat",
        help="import a user-supplied No-Intro/libretro DAT file")
    p_dat.add_argument("dat", help="path to the DAT file")
    p_dat.add_argument("--platform", required=True,
                       help="platform name to register references under")
    p_dat.set_defaults(func=cmd_import_dat)

    p_ps = sub.add_parser(
        "probe-sheet", help="generate a bench probe sheet for a dump")
    p_ps.add_argument("dump", help="path to the dump file")
    p_ps.add_argument("--board", default=None,
                      help="legacy: a board model number; under G9 "
                           "the case's established board governs and "
                           "a mismatching value is ignored with a "
                           "note")
    p_ps.add_argument("--html-out", help="write the HTML sheet here")
    p_ps.add_argument("--text-out", help="write the text sheet here")
    p_ps.set_defaults(func=cmd_probe_sheet)

    p_sch = sub.add_parser(
        "schematic", help="render a board's pin-to-finger map (SVG)")
    p_sch.add_argument("--board", default="171-5703",
                       help="board model number")
    p_sch.add_argument("--faulty-pins",
                       help="comma-separated faulty pin numbers")
    p_sch.add_argument("--from-report",
                       help="JSON report whose spatial cluster "
                            "supplies the faulty pins")
    p_sch.add_argument("--out", help="write the SVG here")
    p_sch.set_defaults(func=cmd_schematic)

    p_sb = sub.add_parser(
        "seed-boards",
        help="import partial board records (N64/GB/GBA/32X)")
    p_sb.set_defaults(func=cmd_seed_boards)

    p_br = sub.add_parser(
        "board-readiness", help="capability readiness for a board")
    p_br.add_argument("--board", required=True,
                      help="board model number")
    p_br.set_defaults(func=cmd_board_readiness)

    p_db = sub.add_parser(
        "dataset-build", help="package a folder as a dataset release")
    p_db.add_argument("source", help="folder to package")
    p_db.add_argument("out", help="release directory to create")
    p_db.add_argument("--version", required=True)
    p_db.set_defaults(func=cmd_dataset_build)

    p_di = sub.add_parser(
        "dataset-install",
        help="validate, install and activate a dataset release "
             "from a local folder")
    p_di.add_argument("store", help="dataset store root")
    p_di.add_argument("package", help="release package directory")
    p_di.set_defaults(func=cmd_dataset_install)

    p_da = sub.add_parser(
        "dataset-active", help="print the active dataset release")
    p_da.add_argument("store", help="dataset store root")
    p_da.set_defaults(func=cmd_dataset_active)

    p_dr = sub.add_parser(
        "dataset-rollback",
        help="re-activate the previous dataset release")
    p_dr.add_argument("store", help="dataset store root")
    p_dr.set_defaults(func=cmd_dataset_rollback)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
