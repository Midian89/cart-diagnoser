"""Seed importer: reference dumps + the 171-5703 board record.

Everything imported here carries provenance (source rows). Verification
statuses are set honestly per the probe sheet: pin-to-finger joins are
document_derived (RetroShock pinout documents), the seven straight
dead-net routes are photo_inferred (171-5703 front photos; no solder-side
photo exists), and the four D12-D15 cross-back vias are unverified nodes
with NO coordinates.
"""

import hashlib
import json
from pathlib import Path

from . import boarddata, rig

DUMP_ROLES = {
    "BatmanSG.md": "diagnosis_target",
    "Sonic2SG.md": "control",
    "MysteryGame.z64": "reference_fixture",
}


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _get_or_create_platform(conn, name, manufacturer=None):
    row = conn.execute(
        "SELECT id FROM platform WHERE name = ?", (name,)
    ).fetchone()
    if row:
        return row[0]
    cur = conn.execute(
        "INSERT INTO platform (name, manufacturer) VALUES (?, ?)",
        (name, manufacturer),
    )
    return cur.lastrowid


def _add_source(conn, source_type, title, locator, notes=None):
    row = conn.execute(
        "SELECT id FROM source WHERE title = ?", (title,)
    ).fetchone()
    if row:
        return row[0]
    cur = conn.execute(
        "INSERT INTO source (source_type, title, locator, notes)"
        " VALUES (?, ?, ?, ?)",
        (source_type, title, locator, notes),
    )
    return cur.lastrowid


def import_reference_dumps(conn, dumps_dir):
    """Register the three reference dumps with hashes, sizes and roles."""
    dumps_dir = Path(dumps_dir)
    genesis_id = _get_or_create_platform(conn, "Sega Genesis", "SEGA")
    n64_id = _get_or_create_platform(conn, "Nintendo 64", "Nintendo")

    catalogue = [
        # file, platform_id, game title, region, product code, notes
        ("BatmanSG.md", genesis_id, "Batman", "US", "15016",
         "Sunsoft. Diagnosis target of the 2026-12-22 case."),
        ("Sonic2SG.md", genesis_id, "Sonic the Hedgehog 2", None, None,
         "Known-good control dump, bit-perfect, checksum verified."),
        ("MysteryGame.z64", n64_id, "Hexen", None, None,
         "N64 reference fixture (blind-dump identification, 2026-12-22)."),
    ]
    fingerprints = {}
    for fname, platform_id, title, region, code, notes in catalogue:
        path = dumps_dir / fname
        if not path.exists():
            raise FileNotFoundError(f"reference dump missing: {path}")
        digest = _sha256(path)
        size = path.stat().st_size

        row = conn.execute(
            "SELECT id FROM rom_fingerprint WHERE sha256 = ?", (digest,)
        ).fetchone()
        if row:
            fingerprints[fname] = row[0]
            continue

        cur = conn.execute(
            "INSERT INTO game (platform_id, title) VALUES (?, ?)",
            (platform_id, title),
        )
        game_id = cur.lastrowid
        cur = conn.execute(
            "INSERT INTO game_variant (game_id, region, product_code, notes)"
            " VALUES (?, ?, ?, ?)",
            (game_id, region, code, notes),
        )
        variant_id = cur.lastrowid
        cur = conn.execute(
            "INSERT INTO rom_reference (game_variant_id, description,"
            " expected_size) VALUES (?, ?, ?)",
            (variant_id, f"Reference dump {fname}", size),
        )
        ref_id = cur.lastrowid
        cur = conn.execute(
            "INSERT INTO rom_fingerprint (rom_reference_id, sha256,"
            " size_bytes, role, source_file_name) VALUES (?, ?, ?, ?, ?)",
            (ref_id, digest, size, DUMP_ROLES[fname], fname),
        )
        fingerprints[fname] = cur.lastrowid
    conn.commit()
    return fingerprints


def import_board_171_5703(conn, batman_dir):
    """Build the complete 171-5703 / MPR-13932 record. Returns a dict of
    the key row ids. Idempotent: a second run returns the existing ids."""
    batman_dir = Path(batman_dir)
    existing = conn.execute(
        "SELECT id FROM board_model WHERE model_number = '171-5703'"
    ).fetchone()
    if existing:
        return {"board_model_id": existing[0], "already_imported": True}

    genesis_id = _get_or_create_platform(conn, "Sega Genesis", "SEGA")

    retroshock = _add_source(
        conn, "document",
        "RetroShock Mega Drive documentation (edge pinout + JEDEC mask ROM pinouts)",
        "http://retroshock.bplaced.net/mdg.html",
        "Primary pinout source for the edge connector. ROM layout "
        "corrected to the 40-pin JEDEC 27C400 layout (see the "
        "profile correction on the component record).",
    )
    bench_survey = _add_source(
        conn, "measurement",
        "Adam bench continuity survey 2026-12-25 (Batman cart)",
        str(batman_dir / "PROBE_SHEET.md"),
        "Physical package verification (40-pin MPR-13932, marking "
        "SEGA MPR-13932 P20 9118WD041) and continuity anchors: "
        "pin 40 <-> B4, pin 30 <-> B32, pin 12 <-> B16; "
        "pin->via->edge paths ~0.5 ohm.",
    )
    probe_sheet = _add_source(
        conn, "document",
        "Batman probe sheet — 171-5703 / MPR-13932",
        str(batman_dir / "PROBE_SHEET.md"),
        "Pin tables, corrected edge contacts, routing status per net.",
    )
    photo_main = _add_source(
        conn, "photo",
        "US Batman cart PCB photo (MPR-13932 on 171-5703)",
        str(batman_dir / "batman-us-pcb.jpg"),
        "eBay listing photo of a US cart; board identity + ROM marking.",
    )
    photo_set = _add_source(
        conn, "photo",
        "171-5703 front board photos, four carts (identical PCB artwork)",
        str(batman_dir),
        "cand-brasil.jpg, cand-guardiana.jpg, cand-nestenius.webp, "
        "cand-ebay57.jpg, cand-ebay960.jpg. Basis of the routing "
        "findings: no solder-side photo of this board was found.",
    )

    cur = conn.execute(
        "INSERT INTO board_model (platform_id, model_number, name, notes)"
        " VALUES (?, '171-5703', ?, ?)",
        (genesis_id, "SEGA Genesis cartridge PCB",
         "Join key per MAME software lists: 171-5703 board, MPR-xxxxx ROM."),
    )
    board_model_id = cur.lastrowid
    cur = conn.execute(
        "INSERT INTO board_revision (board_model_id, revision_label,"
        " completeness_status, notes) VALUES (?, ?, 'partially_verified', ?)",
        (board_model_id, "US, MPR-13932 fitted",
         "Pinout and all 40 pin-to-finger joins document-derived "
         "on the corrected 40-pin layout; routing photo-derived; "
         "four D12-D15 cross-back vias open. PROFILE CORRECTION: "
         "pin_count 42 -> 40, reason: physical package "
         "verification 2026-12-25, affected case: Batman."),
    )
    revision_id = cur.lastrowid

    cur = conn.execute(
        "INSERT INTO component (board_revision_id, part_number,"
        " description, manufacturer, package_type, pin_count, notes)"
        " VALUES (?, 'MPR-13932', ?, 'SEGA', 'DIP-40', 40, ?)",
        (revision_id, "Mask ROM, 4 Mbit (256K x 16), JEDEC 27C400 layout",
         "Marking verified on Adam's cart 2026-12-25: SEGA "
         "MPR-13932 P20 9118WD041. CORRECTION: previous_value=42, "
         "corrected_value=40, reason='physical package "
         "verification 2026-12-25', date='2026-12-25', "
         "affected_case='Batman'."),
    )
    component_id = cur.lastrowid

    pin_ids = {}
    for pin in range(1, 41):
        sig = boarddata.ROM_SIG[pin]
        cur = conn.execute(
            "INSERT INTO component_pin (component_id, pin_number,"
            " signal_name, pin_kind, package_side, position)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (component_id, pin, sig, boarddata.pin_kind(sig),
             boarddata.pin_side(pin), boarddata.pin_position(pin)),
        )
        pin_ids[pin] = cur.lastrowid

    cur = conn.execute(
        "INSERT INTO connector (board_revision_id, name, description,"
        " slot_count) VALUES (?, 'Genesis cartridge edge connector', ?, 32)",
        (revision_id,
         "32 slots; face A = back, face B = front (component side up)."),
    )
    connector_id = cur.lastrowid
    finger_ids = {}
    for slot, (a_sig, b_sig) in boarddata.SLOTS.items():
        for face, sig in (("A", a_sig), ("B", b_sig)):
            cur = conn.execute(
                "INSERT INTO connector_finger (connector_id, slot_number,"
                " face, signal_name) VALUES (?, ?, ?, ?)",
                (connector_id, slot, face, sig),
            )
            finger_ids[(slot, face)] = cur.lastrowid

    # Nets: one per distinct join signal (pin 32's 'GND*' is the GND pour).
    net_ids = {}
    for pin in range(1, 41):
        slot, face, sig = boarddata.JOIN[pin]
        if slot == 0:
            continue
        net_name = sig.rstrip("*")
        if net_name not in net_ids:
            cur = conn.execute(
                "INSERT INTO electrical_net (board_revision_id, name,"
                " signal_domain) VALUES (?, ?, ?)",
                (revision_id, net_name,
                 boarddata.signal_domain(boarddata.ROM_SIG[pin])),
            )
            net_ids[net_name] = cur.lastrowid

    # Net endpoints: joined component pins + every finger carrying the
    # net's signal name (GND and Vcc land on several fingers).
    for pin in range(1, 41):
        slot, face, sig = boarddata.JOIN[pin]
        if slot == 0:
            continue
        net_id = net_ids[sig.rstrip("*")]
        conn.execute(
            "INSERT INTO net_endpoint (net_id, component_pin_id)"
            " VALUES (?, ?)", (net_id, pin_ids[pin]),
        )
    for (slot, face), fid in finger_ids.items():
        sig = boarddata.SLOTS[slot][0 if face == "A" else 1]
        if sig in net_ids:
            conn.execute(
                "INSERT INTO net_endpoint (net_id, connector_finger_id)"
                " VALUES (?, ?)", (net_ids[sig], fid),
            )

    # The corrected 40-pin package has no NC pin: every pin lands
    # on a finger, so there is no no-connect node in this record.

    # Join edges: all 40 pins land on fingers.
    for pin in range(1, 41):
        slot, face, sig = boarddata.JOIN[pin]
        conn.execute(
            "INSERT INTO graph_edge (board_revision_id, purpose,"
            " edge_type, verification_status, source_id,"
            " from_component_pin_id, to_connector_finger_id, notes)"
            " VALUES (?, 'join', 'direct', 'document_derived', ?,"
            " ?, ?, ?)",
            (revision_id, retroshock, pin_ids[pin],
             finger_ids[(slot, face)],
             f"Pin {pin} ({boarddata.ROM_SIG[pin]}) to finger "
             f"{face}{slot} ({sig})."),
        )

    # Continuity anchors (Adam's 2026-12-25 survey) are recorded
    # on this profile through the bench-survey source row above
    # (its notes name pin 40 <-> B4, pin 30 <-> B32 and
    # pin 12 <-> B16 at ~0.5 ohm) and through boarddata's
    # CONTINUITY_ANCHORS, which the report, probe sheet and
    # schematic surfaces render as continuity-verified evidence.
    # They are NOT route edges: the schema's graph-edge purposes
    # are join/route/via_crossing, and an anchor must not upgrade
    # any routing claim.

    # Seven straight dead-net routes: pin barrel to the solder side, then
    # a straight back-side run to an A-face finger. Photo-derived only.
    for pin in boarddata.STRAIGHT_ROUTE_PINS:
        slot, face, sig = boarddata.JOIN[pin]
        conn.execute(
            "INSERT INTO graph_edge (board_revision_id, purpose,"
            " edge_type, verification_status, source_id,"
            " from_component_pin_id, to_connector_finger_id, notes)"
            " VALUES (?, 'route', 'direct', 'photo_inferred', ?, ?, ?, ?)",
            (revision_id, photo_set, pin_ids[pin],
             finger_ids[(slot, face)],
             "Pin barrel is the layer transition; straight run on the "
             "solder side to the A-face finger. Photo-derived from "
             "171-5703 front photos; no solder-side photo exists."),
        )

    # Four cross-back vias: nodes exist, status unverified, NO coords.
    via_node_ids = {}
    for pin in boarddata.VIA_ROUTE_PINS:
        sig = boarddata.ROM_SIG[pin]
        slot, face, fsig = boarddata.JOIN[pin]
        cur = conn.execute(
            "INSERT INTO graph_node (board_revision_id, node_kind, label,"
            " verification_status, notes) VALUES (?, 'via', ?,"
            " 'unverified', ?)",
            (revision_id, f"{sig} cross-back via (unlocated)",
             "This net starts on the solder side but its finger is on "
             "the front face, so exactly one via exists on the back "
             "run. Its location has NOT been measured; it is beeped "
             "out at the bench. No coordinates are recorded."),
        )
        node_id = cur.lastrowid
        via_node_ids[sig] = node_id
        conn.execute(
            "INSERT INTO net_endpoint (net_id, graph_node_id)"
            " VALUES (?, ?)", (net_ids[fsig], node_id),
        )
        for frm, to in (("pin", "node"), ("node", "finger")):
            if frm == "pin":
                conn.execute(
                    "INSERT INTO graph_edge (board_revision_id, purpose,"
                    " edge_type, verification_status, source_id,"
                    " from_component_pin_id, to_graph_node_id, notes)"
                    " VALUES (?, 'via_crossing', 'via', 'unverified', ?,"
                    " ?, ?, 'Route crosses through an unlocated via.')",
                    (revision_id, probe_sheet, pin_ids[pin], node_id),
                )
            else:
                conn.execute(
                    "INSERT INTO graph_edge (board_revision_id, purpose,"
                    " edge_type, verification_status, source_id,"
                    " from_graph_node_id, to_connector_finger_id, notes)"
                    " VALUES (?, 'via_crossing', 'via', 'unverified', ?,"
                    " ?, ?, 'Route crosses through an unlocated via.')",
                    (revision_id, probe_sheet, node_id,
                     finger_ids[(slot, face)]),
                )

    # Address translation contract: ROM Aj (word) wires to CPU A(j+1)
    # (byte). The Batman off-by-one is the permanent regression case.
    conn.execute(
        "INSERT INTO address_translation (platform_id, rule_name,"
        " from_space, to_space, bit_offset, formula, notes)"
        " VALUES (?, 'byte_bit_to_rom_word_bit', 'image_byte_address_bit',"
        " 'rom_word_address_bit', -1,"
        " 'rom_word_bit = byte_bit - 1', ?)",
        (genesis_id,
         "The ROM numbers word addresses from A0; the 68000 numbers "
         "byte addresses, so ROM A0 wires to CPU A1."),
    )
    conn.commit()
    return {
        "board_model_id": board_model_id,
        "board_revision_id": revision_id,
        "component_id": component_id,
        "connector_id": connector_id,
        "via_node_ids": via_node_ids,
        "already_imported": False,
    }


def import_batman_case(conn, dumps_dir):
    """Record the 2026-12-22 Batman case against the imported assets."""
    row = conn.execute(
        "SELECT id FROM case_record WHERE title LIKE 'Batman%'"
    ).fetchone()
    if row:
        return row[0]
    dumps_dir = Path(dumps_dir)
    path = dumps_dir / "BatmanSG.md"
    digest = _sha256(path)
    size = path.stat().st_size

    genesis_id = _get_or_create_platform(conn, "Sega Genesis", "SEGA")
    variant = conn.execute(
        "SELECT gv.id FROM game_variant gv JOIN game g"
        " ON g.id = gv.game_id WHERE g.title = 'Batman'"
    ).fetchone()
    revision = conn.execute(
        "SELECT br.id FROM board_revision br JOIN board_model bm"
        " ON bm.id = br.board_model_id WHERE bm.model_number = '171-5703'"
    ).fetchone()
    cur = conn.execute(
        "INSERT INTO case_record (title, platform_id, board_revision_id,"
        " game_variant_id, status, opened_on, summary) VALUES (?, ?, ?,"
        " ?, 'diagnosed', '2026-12-22', ?)",
        ("Batman (Sunsoft, Genesis) — eleven-line held-low fault",
         genesis_id,
         revision[0] if revision else None,
         variant[0] if variant else None,
         "ROM alive; eleven lines held at 0 (D4-D7, D12-D15, byte "
         "A14/A15/A17), all on ROM pins 22-35. Lead hypothesis: common "
         "conductive fault; bench protocol in REPAIR_PATH.md."),
    )
    case_id = cur.lastrowid
    cur = conn.execute(
        "INSERT INTO acquisition (case_id, method, file_name, size_bytes,"
        " sha256, rig_id, notes) VALUES (?, ?, 'BatmanSG.md', ?, ?, ?, ?)",
        (case_id,
         "RetroBlaster Mini, Genesis adapter, forced manual dump at "
         "512 KB", size, digest, rig.SEED_SESSION_RIG,
         "Auto dump failed (mangled header, invented 451 KB size); "
         "manual dump at the true size completed."),
    )
    target_acquisition_id = cur.lastrowid
    # The Sonic 2 control was read in the same session on the same
    # rig; record its control acquisition at seed time so its rig
    # identity exists before any diagnosis runs (schema v2).
    sonic = dumps_dir / "Sonic2SG.md"
    if sonic.exists():
        from . import caselinks
        caselinks.ensure_control_acquisition(
            conn, case_id, target_acquisition_id, "Sonic2SG.md",
            _sha256(sonic), sonic.stat().st_size,
            rig_id=rig.SEED_SESSION_RIG)
    conn.execute(
        "INSERT INTO case_hypothesis (case_id, hypothesis_text,"
        " support_status, notes) VALUES (?, ?, 'open', ?)",
        (case_id,
         "A common conductive fault holds the eleven nets low (hard "
         "bridge or conductive contamination).",
         "Falsifiable prediction on record (2026-12-22, before any "
         "measurement): the eleven nets measure ~0-2 ohm to each other "
         "and to ground, controls clean. Bench measurement pending."),
    )
    conn.commit()
    return case_id


def import_dataset_seed(conn, dumps_dir):
    """Seed dataset release v1 with a hash manifest; signature NULL."""
    row = conn.execute(
        "SELECT id FROM dataset_release WHERE version = 'm1-seed-1'"
    ).fetchone()
    if row:
        return row[0]
    dumps_dir = Path(dumps_dir)
    manifest = {"release": "m1-seed-1", "files": []}
    for fname in ("BatmanSG.md", "Sonic2SG.md", "MysteryGame.z64"):
        path = dumps_dir / fname
        manifest["files"].append({
            "path": fname,
            "sha256": _sha256(path),
            "size_bytes": path.stat().st_size,
            "role": DUMP_ROLES[fname],
        })
    manifest["board_records"] = ["171-5703 (US, MPR-13932 fitted)"]
    cur = conn.execute(
        "INSERT INTO dataset_release (version, released_on, manifest_json,"
        " signature, notes) VALUES ('m1-seed-1', '2026-12-23', ?, NULL, ?)",
        (json.dumps(manifest, indent=2),
         "M1 seed dataset. Signature reserved NULL: signing deferred "
         "by design (round-4 consult)."),
    )
    release_id = cur.lastrowid
    for entry in manifest["files"]:
        conn.execute(
            "INSERT INTO dataset_file (dataset_release_id, path, sha256,"
            " size_bytes) VALUES (?, ?, ?, ?)",
            (release_id, entry["path"], entry["sha256"],
             entry["size_bytes"]),
        )
    conn.commit()
    return release_id


def import_all(conn, dumps_dir, batman_dir):
    result = {}
    result["fingerprints"] = import_reference_dumps(conn, dumps_dir)
    result["board"] = import_board_171_5703(conn, batman_dir)
    result["case_id"] = import_batman_case(conn, dumps_dir)
    result["dataset_release_id"] = import_dataset_seed(conn, dumps_dir)
    return result
