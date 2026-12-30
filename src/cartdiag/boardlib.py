"""Milestone 4: board library support -- capability readiness and
partial board records for the other owned-adapter families.

Partial records are built ONLY from published pinout documents.
Every connector finger is document_derived from the cited source.
Where documentation does not establish per-board pin-to-finger
joins, NO component and NO joins are recorded: the record stays
partial and says so, and the readiness flags reflect that.

Sources:
- N64 Game Pak connector: N64brew wiki, Game Pak page (50-pin
  connector table). Per the prior-art scan, no usable N64 board-code
  catalog exists, so no representative board is recorded.
- Game Boy connector: Gekkio, "Gameboy cartridge types" (Mooneye
  GB) 32-pin table; consistent with the Pan Docs pinout.
- Game Boy Advance connector: jojolebarjos/gba-cartridge (GitHub)
  pin list, corroborated by ConsoleArtisan's Game Boy family
  reference (AD0-AD15 on pins 6-21, A16-A23 on pins 22-29).
- Sega 32X: cartridges use the Genesis/Mega Drive 64-pin edge
  connector (RetroShock table, already the source of the Genesis
  record); the slot table is reused, not re-derived.
"""

from . import boarddata, importer

READINESS_KEYS = ("connector_documented", "pin_mapping",
                  "geometry_clustering", "routing_claims")


def readiness(conn, board_revision_id):
    """Capability-based readiness for one board revision. A board
    can be ready for some operations and not others; nothing here
    upgrades a board beyond its records."""
    conn_fingers = conn.execute(
        "SELECT COUNT(*) FROM connector_finger cf JOIN connector c"
        " ON c.id = cf.connector_id WHERE c.board_revision_id = ?",
        (board_revision_id,),
    ).fetchone()[0]
    joins = conn.execute(
        "SELECT COUNT(*) FROM graph_edge WHERE board_revision_id = ?"
        " AND purpose = 'join'", (board_revision_id,),
    ).fetchone()[0]
    geom = conn.execute(
        "SELECT COUNT(*) FROM component_pin cp JOIN component c"
        " ON c.id = cp.component_id WHERE c.board_revision_id = ?"
        " AND cp.package_side IS NOT NULL AND cp.position IS NOT NULL",
        (board_revision_id,),
    ).fetchone()[0]
    verified_routes = conn.execute(
        "SELECT COUNT(*) FROM graph_edge WHERE board_revision_id = ?"
        " AND purpose IN ('route', 'via_crossing')"
        " AND verification_status IN ('continuity_verified',"
        " 'electrically_verified')", (board_revision_id,),
    ).fetchone()[0]
    return {
        "connector_documented": conn_fingers > 0,
        "pin_mapping": joins > 0,
        "geometry_clustering": geom > 0,
        "routing_claims": verified_routes > 0,
    }


# ------------------------------------------------------- partial records

N64_PINS = {
    1: "GND", 2: "GND", 3: "AD15", 4: "AD14", 5: "AD13", 6: "GND",
    7: "AD12", 8: "/WR", 9: "3.3V", 10: "/RD", 11: "AD11",
    12: "AD10", 13: "12V", 14: "12V", 15: "AD9", 16: "AD8",
    17: "3.3V", 18: "CIC_15", 19: "1.95MHz_CLK", 20: "/ColdReset",
    21: "EEPROM_DAT", 22: "GND", 23: "GND", 24: "LAUDIO", 25: "GND",
    26: "GND", 27: "GND", 28: "AD0", 29: "AD1", 30: "AD2", 31: "GND",
    32: "AD3", 33: "ALE_L", 34: "3.3V", 35: "ALE_H", 36: "AD4",
    37: "AD5", 38: "12V", 39: "12V", 40: "AD6", 41: "AD7",
    42: "3.3V", 43: "CIC_14", 44: "/INT1", 45: "/NMI",
    46: "VIDEO_SYNC", 47: "GND", 48: "GND", 49: "RAUDIO", 50: "GND",
}

GB_PINS = {
    1: "VCC", 2: "CLK", 3: "WR", 4: "RD", 5: "CS",
    **{6 + i: f"A{i}" for i in range(16)},
    **{22 + i: f"D{i}" for i in range(8)},
    30: "RST", 31: "VIN", 32: "GND",
}

GBA_PINS = {
    1: "VCC", 2: "PHI", 3: "/WR", 4: "/RD", 5: "/CS",
    **{6 + i: f"AD{i}" for i in range(16)},
    **{22 + i: f"A{16 + i}" for i in range(8)},
    30: "CS2", 31: "IRQ", 32: "GND",
}


def _partial_record(conn, platform_name, manufacturer, model_number,
                    model_name, connector_name, connector_desc,
                    pin_table, source_title, source_locator,
                    source_notes, record_notes):
    """Create (idempotently) a connector-only partial board record.
    pin_table: {slot_number: signal} for a single-row connector, or
    {slot_number: (A_signal, B_signal)} for a two-face connector."""
    existing = conn.execute(
        "SELECT id FROM board_model WHERE model_number = ?",
        (model_number,),
    ).fetchone()
    if existing:
        return existing[0], False
    platform_id = importer._get_or_create_platform(
        conn, platform_name, manufacturer)
    source_id = importer._add_source(
        conn, "document", source_title, source_locator, source_notes)
    cur = conn.execute(
        "INSERT INTO board_model (platform_id, model_number, name,"
        " notes) VALUES (?, ?, ?, ?)",
        (platform_id, model_number, model_name,
         "PARTIAL RECORD: connector pinout only. No component, no"
         " pin-to-finger joins -- per-board data has not been"
         " collected for this family."),
    )
    model_id = cur.lastrowid
    cur = conn.execute(
        "INSERT INTO board_revision (board_model_id, revision_label,"
        " completeness_status, notes) VALUES (?, ?,"
        " 'connector_documented', ?)",
        (model_id, "generic connector record", record_notes),
    )
    revision_id = cur.lastrowid
    slot_count = max(pin_table)
    cur = conn.execute(
        "INSERT INTO connector (board_revision_id, name, description,"
        " slot_count) VALUES (?, ?, ?, ?)",
        (revision_id, connector_name, connector_desc, slot_count),
    )
    connector_id = cur.lastrowid
    for slot in sorted(pin_table):
        value = pin_table[slot]
        faces = (("A", value),) if isinstance(value, str) else \
            (("A", value[0]), ("B", value[1]))
        for face, sig in faces:
            conn.execute(
                "INSERT INTO connector_finger (connector_id,"
                " slot_number, face, signal_name) VALUES (?, ?, ?, ?)",
                (connector_id, slot, face, sig),
            )
    conn.commit()
    return model_id, True


def import_partial_boards(conn):
    """Import the partial records for N64, GB, GBA, and 32X.
    Returns {model_number: created_bool}."""
    results = {}

    results["NUS-006"] = _partial_record(
        conn, "Nintendo 64", "Nintendo", "NUS-006",
        "Nintendo 64 Game Pak (generic connector record)",
        "N64 Game Pak edge connector",
        "50 contacts, single numbering 1-50 per the N64brew table "
        "(recorded on face A; the connector is a single numbered "
        "row). Pins 14 and 39 are missing contacts on the Game Pak "
        "(EXT connector only) per the same source.",
        N64_PINS,
        "N64brew wiki - Game Pak (connector pinout)",
        "https://n64brew.dev/wiki/Game_Pak",
        "Published connector pinout table, read 2026-12-23.",
        "No usable N64 board-code catalog exists (prior-art scan), "
        "so no representative board is recorded; board identity for "
        "N64 is by save architecture, not board code.",
    )[1]

    results["DMG Game Pak"] = _partial_record(
        conn, "Nintendo Game Boy", "Nintendo", "DMG Game Pak",
        "Game Boy / Game Boy Color Game Pak (generic connector "
        "record)",
        "Game Boy edge connector",
        "32 pins, single row, numbering per Gekkio's table "
        "(recorded on face A). The same slot serves DMG and CGB "
        "Game Paks.",
        GB_PINS,
        "Gekkio - Gameboy cartridge types (Mooneye GB)",
        "https://gekkio.fi/blog/2015/mooneye-gb-gameboy-cartridge"
        "-types/",
        "Published 32-pin cartridge pinout, read 2026-12-23; "
        "consistent with the Pan Docs table.",
        "Board codes exist for this family (DMG-/CGB-...) but no "
        "per-board pin-to-finger join source solid enough to "
        "record was in hand; connector only.",
    )[1]

    results["AGB Game Pak"] = _partial_record(
        conn, "Nintendo Game Boy Advance", "Nintendo", "AGB Game Pak",
        "Game Boy Advance Game Pak (generic connector record)",
        "GBA edge connector",
        "32 pins, single row (recorded on face A). 3.3 V logic; "
        "pins 6-21 are the multiplexed AD0-AD15 bus, pins 22-29 "
        "are A16-A23.",
        GBA_PINS,
        "jojolebarjos/gba-cartridge pin list, corroborated by "
        "ConsoleArtisan",
        "https://github.com/jojolebarjos/gba-cartridge",
        "Pin list read 2026-12-23; AD/A ranges corroborated by "
        "ConsoleArtisan's Game Boy family repair reference.",
        "Multiplexed bus: line-fault analysis for this family "
        "will differ from the parallel-bus families. Connector "
        "only; no board record yet.",
    )[1]

    results["32X cartridge"] = _partial_record(
        conn, "Sega 32X", "SEGA", "32X cartridge",
        "Sega 32X cartridge (generic connector record)",
        "Genesis/Mega Drive 64-pin edge connector (as used by 32X)",
        "32 slots x 2 faces; 32X cartridges use the Genesis/Mega "
        "Drive edge connector. Slot table is the RetroShock table "
        "already used for the Genesis record, reused as-is.",
        boarddata.SLOTS,
        "RetroShock Mega Drive documentation (edge pinout + JEDEC "
        "mask ROM pinouts)",
        "http://retroshock.bplaced.net/mdg.html",
        "Same published table as the 171-5703 record's joins.",
        "Connector only. 32X-specific board data (the 32X cart's "
        "own PCB) has not been collected.",
    )[1]

    return results
