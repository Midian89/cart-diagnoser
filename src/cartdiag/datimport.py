"""Milestone 3: user-import of No-Intro / libretro-database DAT files.

Licensing decision (round 3/4): third-party DAT data is NOT bundled
into the shipped dataset. This module is the import mechanism: the
user supplies a DAT file (ClrMamePro text format, as mirrored by
libretro-database under metadat/no-intro/, or Logiqx XML) and its
references are registered locally.

DATs carry CRC32/MD5/SHA1, not SHA256. The v1 schema's fingerprint
column is named sha256 but stores the hash value with the algorithm
recorded alongside; DAT imports therefore carry algorithm 'sha1'
(or 'md5' / 'crc32' when that is all a DAT provides). A future
schema migration should rename the column to hash_value; the data
is honest either way because the algorithm is explicit.
"""

import xml.etree.ElementTree as ET
from pathlib import Path

from . import importer


# ------------------------------------------------------- ClrMamePro text

def _tokenize(text):
    tokens = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch.isspace():
            i += 1
        elif ch in "()":
            tokens.append(ch)
            i += 1
        elif ch == '"':
            j = text.index('"', i + 1)
            tokens.append(text[i + 1:j])
            i = j + 1
        else:
            j = i
            while j < n and not text[j].isspace() and text[j] not in "()":
                j += 1
            tokens.append(text[i:j])
            i = j
    return tokens


def _parse_block(tokens, pos):
    """Parse `key ( ... )` or `key value` sequences into a dict.
    Repeated keys collect into lists. Returns (dict, next_pos)."""
    out = {}
    while pos < len(tokens) and tokens[pos] != ")":
        key = tokens[pos]
        pos += 1
        if pos < len(tokens) and tokens[pos] == "(":
            value, pos = _parse_block(tokens, pos + 1)
            if pos < len(tokens) and tokens[pos] == ")":
                pos += 1
        else:
            value = tokens[pos]
            pos += 1
        if key in out:
            if not isinstance(out[key], list):
                out[key] = [out[key]]
            out[key].append(value)
        else:
            out[key] = value
    return out, pos


def _as_list(value):
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _games_from_clrmamepro(text):
    tokens = _tokenize(text)
    root, _ = _parse_block(tokens, 0)
    games = []
    for block in _as_list(root.get("game")):
        if not isinstance(block, dict):
            continue
        roms = []
        for rom in _as_list(block.get("rom")):
            if isinstance(rom, dict):
                roms.append(rom)
        games.append({"name": block.get("name"), "roms": roms})
    return games


def _games_from_xml(text):
    root = ET.fromstring(text)
    games = []
    for game_el in root.iter("game"):
        roms = []
        for rom_el in game_el.iter("rom"):
            roms.append(dict(rom_el.attrib))
        games.append({"name": game_el.get("name"), "roms": roms})
    return games


def parse_dat(path):
    """Parse a DAT file (either format) into
    [{'name': str, 'roms': [{'name','size','crc','md5','sha1'}]}]."""
    text = Path(path).read_text(errors="replace")
    if text.lstrip().startswith("<"):
        return _games_from_xml(text)
    return _games_from_clrmamepro(text)


# ---------------------------------------------------------------- import

def import_dat(conn, path, platform_name, manufacturer=None):
    """Register a DAT file's references under a platform.
    Idempotent: a fingerprint hash already registered is skipped.
    Returns {'games': n_new_games, 'roms': n_new_fingerprints,
    'skipped': n_duplicates}."""
    games = parse_dat(path)
    platform_id = importer._get_or_create_platform(
        conn, platform_name, manufacturer)
    stats = {"games": 0, "roms": 0, "skipped": 0}

    for entry in games:
        title = entry["name"]
        if not title:
            continue
        row = conn.execute(
            "SELECT id FROM game WHERE platform_id = ? AND title = ?",
            (platform_id, title),
        ).fetchone()
        if row:
            game_id = row[0]
        else:
            cur = conn.execute(
                "INSERT INTO game (platform_id, title, notes)"
                " VALUES (?, ?, 'Imported from a user-supplied DAT"
                " file; not part of the shipped dataset.')",
                (platform_id, title),
            )
            game_id = cur.lastrowid
            stats["games"] += 1
        variant = conn.execute(
            "SELECT id, product_code FROM game_variant WHERE game_id = ?"
            " AND notes = 'DAT import'", (game_id,),
        ).fetchone()
        serials = [r.get("serial") for r in entry["roms"]
                   if r.get("serial")]
        serial = serials[0] if serials else None
        if variant:
            variant_id = variant[0]
            if serial and not variant[1]:
                conn.execute(
                    "UPDATE game_variant SET product_code = ?"
                    " WHERE id = ?", (serial, variant_id))
        else:
            cur = conn.execute(
                "INSERT INTO game_variant (game_id, product_code, notes)"
                " VALUES (?, ?, 'DAT import')", (game_id, serial),
            )
            variant_id = cur.lastrowid

        for rom in entry["roms"]:
            digest = rom.get("sha1") or rom.get("md5") or rom.get("crc")
            if not digest:
                stats["skipped"] += 1
                continue
            algorithm = ("sha1" if rom.get("sha1") else
                         "md5" if rom.get("md5") else "crc32")
            digest = digest.lower()
            existing = conn.execute(
                "SELECT id FROM rom_fingerprint WHERE sha256 = ?",
                (digest,),
            ).fetchone()
            if existing:
                stats["skipped"] += 1
                continue
            size = rom.get("size")
            size = int(size) if size is not None else None
            cur = conn.execute(
                "INSERT INTO rom_reference (game_variant_id,"
                " description, expected_size) VALUES (?, ?, ?)",
                (variant_id,
                 f"DAT reference {rom.get('name')}", size),
            )
            ref_id = cur.lastrowid
            conn.execute(
                "INSERT INTO rom_fingerprint (rom_reference_id,"
                " sha256, size_bytes, algorithm, role,"
                " source_file_name) VALUES (?, ?, ?, ?,"
                " 'reference_fixture', ?)",
                (ref_id, digest, size if size is not None else 0,
                 algorithm, rom.get("name")),
            )
            stats["roms"] += 1
    conn.commit()
    return stats
