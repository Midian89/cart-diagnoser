"""Milestone 3: fault knowledge-base seeding.

Seeds the KB from our own documented material only (REPAIR_PATH.md and
the 2026-12-22 Batman case file) plus one piece of community knowledge
(the Genesis via-corrosion reports) graded honestly as what it is.

Evidence grade scale (frozen vocabulary E0-E4, semantics ours):
  E0  unverified report
  E1  single or community report, uncorroborated
  E2  documented and corroborated (our own written material, argued
      consult, standard practice) but not yet instrument-confirmed
  E3  instrumented evidence on record (dump-derived, control-backed)
  E4  validated by an executed procedure with a measured outcome

Observation confidence and causal confidence are graded separately:
an observation can be E3 while its hypothesis is only E2. Nothing in
this module writes a record without a source and a knowledge-applicability
scope.
"""

from . import importer

REPAIR_PATH = "CatAlien Repair Path (REPAIR_PATH.md)"
CASE_FILE = "Batman (Sunsoft, Genesis) case file, 2026-12-22"
COMMUNITY = "Community reports of Genesis via corrosion"


def _genesis_id(conn):
    return importer._get_or_create_platform(conn, "Sega Genesis", "SEGA")


def _revision_id_171_5703(conn):
    row = conn.execute(
        "SELECT br.id FROM board_revision br JOIN board_model bm"
        " ON bm.id = br.board_model_id WHERE bm.model_number = '171-5703'"
    ).fetchone()
    return None if row is None else row[0]


def _board_model_id_171_5703(conn):
    row = conn.execute(
        "SELECT id FROM board_model WHERE model_number = '171-5703'"
    ).fetchone()
    return None if row is None else row[0]


def _add_record(conn, table, title, description, grade, source_id):
    row = conn.execute(
        f"SELECT id FROM {table} WHERE title = ?", (title,)
    ).fetchone()
    if row:
        return row[0], False
    cur = conn.execute(
        f"INSERT INTO {table} (title, description, evidence_grade,"
        " source_id) VALUES (?, ?, ?, ?)",
        (title, description, grade, source_id),
    )
    return cur.lastrowid, True


def _scope(conn, kind, subject_id, scope, platform_id=None,
           board_model_id=None, board_revision_id=None, notes=None):
    row = conn.execute(
        "SELECT id FROM knowledge_applicability WHERE subject_kind = ?"
        " AND subject_id = ? AND scope = ?",
        (kind, subject_id, scope),
    ).fetchone()
    if row:
        return row[0]
    cur = conn.execute(
        "INSERT INTO knowledge_applicability (subject_kind, subject_id, scope,"
        " platform_id, board_model_id, board_revision_id, notes)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (kind, subject_id, scope, platform_id, board_model_id,
         board_revision_id, notes),
    )
    return cur.lastrowid


def _evidence(conn, kind, subject_id, grade, description, source_id):
    row = conn.execute(
        "SELECT id FROM evidence_record WHERE subject_kind = ?"
        " AND subject_id = ? AND description = ?",
        (kind, subject_id, description),
    ).fetchone()
    if row:
        return row[0]
    cur = conn.execute(
        "INSERT INTO evidence_record (subject_kind, subject_id,"
        " evidence_grade, description, source_id) VALUES (?, ?, ?, ?, ?)",
        (kind, subject_id, grade, description, source_id),
    )
    return cur.lastrowid


def _counterexample(conn, kind, subject_id, description, source_id):
    row = conn.execute(
        "SELECT id FROM counterexample WHERE subject_kind = ?"
        " AND subject_id = ? AND description = ?",
        (kind, subject_id, description),
    ).fetchone()
    if row:
        return row[0], False
    cur = conn.execute(
        "INSERT INTO counterexample (subject_kind, subject_id,"
        " description, source_id) VALUES (?, ?, ?, ?)",
        (kind, subject_id, description, source_id),
    )
    return cur.lastrowid, True


def _procedure_with_steps(conn, title, description, grade, source_id,
                          steps):
    pid, created = _add_record(
        conn, "repair_procedure", title, description, grade, source_id)
    if created:
        for i, (instruction, expected, problem) in enumerate(steps, 1):
            conn.execute(
                "INSERT INTO procedure_step (procedure_id, step_order,"
                " instruction, expected_reading, problem_reading)"
                " VALUES (?, ?, ?, ?, ?)",
                (pid, i, instruction, expected, problem),
            )
    return pid, created


def seed_knowledge(conn):
    """Seed all M3 knowledge records. Idempotent. Returns counts of
    newly created records by table."""
    counts = {"fault_observation": 0, "fault_hypothesis": 0,
              "repair_procedure": 0, "counterexample": 0}
    genesis_id = _genesis_id(conn)
    revision_id = _revision_id_171_5703(conn)
    model_id = _board_model_id_171_5703(conn)

    src_repair = importer._add_source(
        conn, "document", REPAIR_PATH,
        "~/workspace/retroblaster/REPAIR_PATH.md",
        "The standing dead-cart triage method; proven end-to-end on "
        "the Batman case 2026-12-22.")
    src_case = importer._add_source(
        conn, "case", CASE_FILE,
        "~/workspace/retroblaster/REPAIR_PATH.md (case file) + "
        "~/workspace/retroblaster/batman/PROBE_SHEET.md",
        "Dump analysis, GPT consult record, and bench protocol for "
        "the eleven-line held-low fault. Bench session still pending.")
    src_community = importer._add_source(
        conn, "web", COMMUNITY,
        None,
        "Unstructured community repair knowledge (forum/repair "
        "community reports), relayed by the owner 2026-12-23. No "
        "single canonical document; graded as reported, not verified.")

    def obs(title, desc, grade, source, scope, **kw):
        rid, created = _add_record(
            conn, "fault_observation", title, desc, grade, source)
        _scope(conn, "observation", rid, scope, **kw)
        counts["fault_observation"] += int(created)
        return rid

    def hyp(title, desc, grade, source, scope, **kw):
        rid, created = _add_record(
            conn, "fault_hypothesis", title, desc, grade, source)
        _scope(conn, "hypothesis", rid, scope, **kw)
        counts["fault_hypothesis"] += int(created)
        return rid

    # ------------------------------------------------------ Batman case
    batman_obs = obs(
        "Eleven lines held at constant 0 (D4-D7, D12-D15, byte "
        "A14/A15/A17), all on ROM pins 22-35",
        "Forced manual 512 KB dump of Batman (Sunsoft): every byte is "
        "the low nibble of the true byte (upper data lines absent), "
        "and the image mirrors with only 64 KB unique -- clearing "
        "byte address bits A14/A15/A17 maps every byte onto identical "
        "content, exhaustively verified. The eleven dead signals are "
        "one stretch of one side of the MPR-13932 (pins 22-35). A "
        "bit-perfect Sonic 2 control through the same adapter "
        "excludes the reader chain.",
        "E3", src_case, "exact_revision",
        board_revision_id=revision_id, board_model_id=model_id,
        platform_id=genesis_id,
        notes="Scoped to the 171-5703 revision with MPR-13932 fitted.")
    _evidence(
        conn, "observation", batman_obs, "E3",
        "Dump-derived: per-bit stats, exhaustive alias-mask proof, "
        "nibble-masked known-plaintext checks at 0x100/0x120/0x150/"
        "0x180/0x1A4, bit-perfect control read on record.",
        src_case)

    batman_hyp = hyp(
        "Common conductive fault holds the eleven nets low (hard "
        "bridge or conductive contamination)",
        "Leading hypothesis from the case consult: one common "
        "conductive path (hard bridge or conductive contamination) "
        "in the pins 22-35 region holds all eleven nets at 0. "
        "Mechanical opens are demoted (floating inputs cannot "
        "produce bit-perfect address aliasing against actively "
        "driven lines). Falsifiable prediction on record before any "
        "measurement: the eleven nets measure ~0-2 ohm to each other "
        "and to ground, controls clean; if not, this hypothesis is "
        "abandoned. NOT yet confirmed by any bench measurement.",
        "E2", src_case, "exact_revision",
        board_revision_id=revision_id, board_model_id=model_id,
        platform_id=genesis_id)
    _evidence(
        conn, "hypothesis", batman_hyp, "E2",
        "Elimination argument from dump evidence plus a four-round "
        "argued consult (2026-12-22). Physical confirmation still "
        "required: resistance matrix + diode mode at the bench.",
        src_case)

    rom_internal = hyp(
        "Internal ROM failure (dead output drivers) as the unified "
        "cause",
        "Considered and effectively excluded as a unified cause: "
        "address lines are ROM inputs, so an internal ROM failure "
        "cannot hold them low. Retained at E1 as a considered "
        "alternative for the data lines only, pending the ROM-lift "
        "bisection at the bench.",
        "E1", src_case, "exact_revision",
        board_revision_id=revision_id, board_model_id=model_id,
        platform_id=genesis_id)
    cx_id, cx_created = _counterexample(
        conn, "hypothesis", rom_internal,
        "Address bits A14/A15/A17 are held low, but address pins are "
        "inputs to the ROM; no internal ROM failure can drive its "
        "own input pins. The unified cause must be external to the "
        "die (case analysis, 2026-12-22).",
        src_case)
    counts["counterexample"] += int(cx_created)

    bench_steps = [
        ("Optional determinism check: at most one reseat, re-dump at "
         "512 KB, diff against the first dump.",
         "Identical surviving data and identical dead set.",
         "A pattern that moves between reads points at the cart's "
         "own fingers/joints, not the adapter (already cleared)."),
        ("Record the ROM part marking and PCB revision; photograph "
         "both sides before any soldering. Do not assume ROM pin "
         "numbering matches bus numbering.",
         "Marking and revision recorded; photos on file.",
         "Missing marking/revision blocks board identification."),
        ("Resistance matrix: all 55 pairwise combinations of the "
         "eleven nets, each net to GND and to +5 V, with unaffected "
         "lines (byte A13/A16/A18, D0/D1/D8/D9) as controls.",
         "Controls open/high; suspects show their true state.",
         "Suspects ~0-2 ohm to each other and to ground confirms "
         "the common conductive fault (the on-record prediction)."),
        ("Diode-mode comparison, both polarities, eleven nets "
         "against the control lines.",
         "Suspects match controls' diode signature.",
         "A suspect group sharing one abnormal signature localizes "
         "the common path."),
        ("ROM-lift bisection: lift the affected pins (or remove the "
         "ROM) and repeat the matrix on the PCB side and the "
         "package side separately.",
         "Fault stays on one side only.",
         "Shorts persisting on the PCB side = PCB/connector; "
         "following the package = under-chip contamination or "
         "package damage, not proof of die failure."),
        ("Inspect routing and contamination in the pins 23-36 "
         "region: that side's joints, its trace fan-out on both "
         "board faces, and under that edge of the package. Beep out "
         "the four D12-D15 cross-back vias and record locations.",
         "A visible bridge, contamination, or broken via found.",
         "Nothing visible: proceed to powered probing."),
        ("Powered probing during a RetroBlaster dump (ROM pin vs "
         "edge finger) -- only if passive tests stay inconclusive.",
         "Signal present at the ROM pin and at the finger.",
         "Present at pin, absent at finger = open in between; "
         "absent at pin = the ROM is not being driven or not "
         "driving."),
        ("Repair the established cause, then verify: fresh 512 KB "
         "dump, header checksum validates, full bit analysis clean, "
         "mirroring gone -- the standard the Sonic 2 control met.",
         "Dump bit-perfect; game plays.",
         "Any residual anomaly re-enters diagnosis at step 1."),
    ]
    bench_proc, created = _procedure_with_steps(
        conn,
        "Bench protocol: eleven-line held-low fault on 171-5703",
        "The agreed bench protocol from the Batman case file, in "
        "order. Designed and consult-reviewed; bench execution is "
        "still pending, so this is E2, not a validated procedure.",
        "E2", src_case, bench_steps)
    _scope(conn, "procedure", bench_proc, "exact_revision",
           board_revision_id=revision_id, board_model_id=model_id,
           platform_id=genesis_id)
    counts["repair_procedure"] += int(created)

    # --------------------------------------- Genesis dump-pattern table
    # From REPAIR_PATH.md step 5: the forced-dump pattern IS the
    # diagnosis. Platform-general for Sega Genesis.
    patterns = [
        ("Dump pattern: all bytes FF",
         "A forced full-size dump reads back uniformly FF.",
         "Data lines floating; the ROM is not driving the bus "
         "(dead ROM, no power to it, or broken chip-enable).",
         "E2", "E2"),
        ("Dump pattern: all bytes 00",
         "A forced full-size dump reads back uniformly 00.",
         "Lines held low; a short on the board pulls the bus down.",
         "E2", "E2"),
        ("Dump pattern: every byte is the low nibble of the true "
         "byte (all values <= 0x0F)",
         "Header, title fields, serial and ROM-end all match "
         "nibble-masked known plaintext exactly; the upper nibble "
         "of every byte is zero. Directly evidenced by the Batman "
         "case (2026-12-22).",
         "Upper data lines (D4-D7, D12-D15) are not arriving; the "
         "ROM itself is alive.",
         "E3", "E3"),
        ("Dump pattern: address mirroring (repeating blocks, "
         "reduced unique content)",
         "The image contains far less unique content than its "
         "size; clearing one or more address bits maps every byte "
         "onto identical content. Directly evidenced by the "
         "Batman case (bits A14/A15/A17, 64 KB unique in 512 KB); "
         "the Sonic 2 control fails the same test, as it should.",
         "The implicated address line(s) are held at a constant "
         "value; the aliasing boundary localizes which line.",
         "E3", "E3"),
        ("Dump pattern: mostly good data with scattered errors",
         "A forced dump is largely correct with scattered wrong "
         "bytes; a re-dump's error pattern may move.",
         "Marginal contact at the cart's own fingers or joints "
         "(the adapter is excluded by a bit-perfect control read).",
         "E2", "E1"),
    ]
    for o_title, o_desc, h_desc, o_grade, h_grade in patterns:
        oid = obs(o_title, o_desc, o_grade, src_repair, "platform",
                  platform_id=genesis_id)
        hid = hyp("Cause: " + o_title.split(": ", 1)[1], h_desc,
                  h_grade, src_repair, "platform",
                  platform_id=genesis_id)
        _evidence(conn, "observation", oid, o_grade,
                  "Pattern table from the standing repair path "
                  "(REPAIR_PATH.md step 5).", src_repair)

    # ------------------------------------------- community via corrosion
    via_obs = obs(
        "Via corrosion reported on some Sega Genesis cartridges",
        "Community repair reports describe Genesis cartridges whose "
        "plated vias corrode, opening or making intermittent the "
        "nets that cross layers at those vias. Reported knowledge "
        "only: not measured on any board in our own records.",
        "E1", src_community, "platform", platform_id=genesis_id)
    via_hyp = hyp(
        "Corroded via interrupts the net at its layer transition",
        "Where a net changes layers through a via, corrosion of "
        "that via can open the net or make it intermittent while "
        "the rest of the path stays intact.",
        "E1", src_community, "platform", platform_id=genesis_id)
    via_proc, created = _procedure_with_steps(
        conn,
        "Suspect via: inspect and continuity-test the net's path",
        "The endorsed response to a suspected corroded via: "
        "inspect the vias on the affected net's path and prove "
        "continuity pin-to-finger with a meter before any repair. "
        "Standard bench practice.",
        "E2", src_repair,
        [("Identify the net's path from the board record, "
          "including every via it crosses.",
          "Path and via list known from documentation.",
          "Path not documented: beep the net out pin-to-finger "
          "first and record what is found."),
         ("Visual inspection of each via on the path under "
          "magnification.",
          "Bright, intact plating.",
          "Darkened, green, or eaten plating = suspect via."),
         ("Continuity-test pin to finger across each via, flexing "
          "the board gently.",
          "Stable near-0 ohm end to end.",
          "Open or intermittent across one via localizes the "
          "fault to that via."),
         ("Repair only after the measurement localizes it: clean, "
          "reflow, or bridge the via with a fine wire, then "
          "re-verify continuity and re-dump.",
          "Continuity restored; dump analysis clean.",
          "Still open after bridging: the fault is elsewhere on "
          "the net.")])
    _scope(conn, "procedure", via_proc, "platform",
           platform_id=genesis_id)
    counts["repair_procedure"] += int(created)

    toothpick, created = _add_record(
        conn, "repair_procedure",
        "Toothpick contact-restoration in a corroded via "
        "(community-reported, NOT endorsed)",
        "Community reports describe restoring contact in a "
        "corroded via by poking a wooden toothpick into it. This "
        "record exists so the practice is findable in the KB, "
        "graded E1 as an uncorroborated community report. It is "
        "NOT an endorsed procedure: the endorsed response is "
        "inspection plus continuity testing (see 'Suspect via: "
        "inspect and continuity-test the net's path'), and any "
        "repair follows a measurement, not a poke.",
        "E1", src_community)
    _scope(conn, "procedure", toothpick, "platform",
           platform_id=genesis_id)
    counts["repair_procedure"] += int(created)
    _evidence(
        conn, "procedure", toothpick, "E1",
        "Recorded as an observation of community practice, not as "
        "a recommendation. Observation and hypothesis graded E1; "
        "the endorsed diagnostic procedure is graded separately.",
        src_community)

    conn.commit()
    return counts
