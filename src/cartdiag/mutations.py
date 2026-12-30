"""Deterministic mutation harness (Stress-Test Round 1, Item 5).

Every builder takes a parent image and returns a record::

    {"name": str, "parent_sha256": str, "recipe": dict,
     "result_sha256": str, "data": bytes}

The recipe describes exactly what was done, so any fixture can be
rebuilt and re-verified from its parent alone. Parents are never
modified (builders work on copies) and generation is deterministic:
re-running :func:`build_fixtures` produces identical files and an
identical manifest.

The alternating-window builder creates a SYNTHETIC PATTERN: regional
constancy in alternating windows. It is labelled ``synthetic_pattern``
in every recipe/manifest entry -- it is a constructed pattern, never
an observed intermittent fault, and no record here claims otherwise.
"""

import hashlib
import json
from pathlib import Path

from . import engine

REFERENCE_DUMPS = Path(__file__).resolve().parents[2] / "reference-dumps"

# Field name -> (offset, length) for header/checksum metadata fields.
METADATA_FIELDS = {
    "checksum": (0x18E, 2),
    "stored_checksum": (0x18E, 2),
    "system_name": (0x100, 16),
    "domestic_title": (0x120, 0x30),
    "overseas_title": (0x150, 0x30),
    "serial": (0x180, 0x0E),
}


def _record(name, parent, recipe, data):
    return {
        "name": name,
        "parent_sha256": engine.sha256_hex(parent),
        "recipe": recipe,
        "result_sha256": engine.sha256_hex(data),
        "data": data,
    }


def stuck_at_one_data_line(data, line):
    """Force one Genesis data line to 1 across the whole image.

    Lines 0-7 are the low byte (odd offsets), bit = line; lines 8-15
    are the high byte (even offsets), bit = line - 8.
    """
    if not 0 <= line <= 15:
        raise ValueError("data line must be in 0..15")
    out = bytearray(data)
    if line < 8:
        bit, first = line, 1
    else:
        bit, first = line - 8, 0
    mask = 1 << bit
    for i in range(first, len(out), 2):
        out[i] |= mask
    return _record(
        "stuck_at_one_d%d" % line, data,
        {"kind": "stuck_at_one_data_line", "line": line,
         "bit_in_byte": bit,
         "lane": "low" if line < 8 else "high",
         "lane_offsets": "odd" if line < 8 else "even"},
        bytes(out))


def stuck_at_zero_data_line(data, line):
    """Force one Genesis data line to 0 (companion to stuck-at-one)."""
    if not 0 <= line <= 15:
        raise ValueError("data line must be in 0..15")
    out = bytearray(data)
    if line < 8:
        bit, first = line, 1
    else:
        bit, first = line - 8, 0
    mask = ~(1 << bit) & 0xFF
    for i in range(first, len(out), 2):
        out[i] &= mask
    return _record(
        "stuck_at_zero_d%d" % line, data,
        {"kind": "stuck_at_zero_data_line", "line": line,
         "bit_in_byte": bit,
         "lane": "low" if line < 8 else "high",
         "lane_offsets": "odd" if line < 8 else "even"},
        bytes(out))


def single_bit_corruption(data, offset, bit=0):
    """Flip exactly one bit at exactly one offset."""
    if not 0 <= offset < len(data):
        raise ValueError("offset out of range")
    if not 0 <= bit <= 7:
        raise ValueError("bit must be in 0..7")
    out = bytearray(data)
    out[offset] ^= 1 << bit
    return _record(
        "single_bit_corruption", data,
        {"kind": "single_bit_corruption", "offset": offset, "bit": bit},
        bytes(out))


def alternating_window_corruption(data, window, pattern):
    """Apply a byte pattern to alternating windows (0, 2, 4, ...).

    pattern: {"mask": int, "value": int} -- in each affected window,
    every byte becomes ``(byte & ~mask) | (value & mask)``. This
    creates REGIONAL constancy for the masked bits in the affected
    windows while leaving the other windows untouched. The recipe is
    labelled a synthetic pattern.
    """
    if window <= 0:
        raise ValueError("window must be positive")
    mask = int(pattern["mask"]) & 0xFF
    value = int(pattern["value"]) & 0xFF
    out = bytearray(data)
    affected = []
    for w, start in enumerate(range(0, len(out), window)):
        if w % 2:
            continue
        affected.append([start, min(start + window, len(out))])
        for i in range(start, min(start + window, len(out))):
            out[i] = (out[i] & ~mask & 0xFF) | (value & mask)
    return _record(
        "alternating_window_corruption", data,
        {"kind": "alternating_window_corruption",
         "pattern_kind": "synthetic_pattern",
         "window": window, "mask": mask, "value": value,
         "affected_windows": affected},
        bytes(out))


def alias_injection(data, bit):
    """Inject exact address aliasing on one address bit: for every
    address with the bit set, copy the byte from the address with the
    bit cleared."""
    size = len(data)
    if size < 2 or (size & (size - 1)) != 0:
        raise ValueError("alias injection requires a power-of-two size")
    if not 0 <= bit < size.bit_length() - 1:
        raise ValueError("alias bit out of range for this size")
    out = bytearray(data)
    stride = 1 << bit
    for off in range(0, size, stride * 2):
        out[off + stride:off + stride * 2] = out[off:off + stride]
    return _record(
        "alias_injection_a%d" % bit, data,
        {"kind": "alias_injection", "bit": bit, "stride": stride},
        bytes(out))


def truncate(data, n):
    """Keep only the first n bytes."""
    if not 0 <= n <= len(data):
        raise ValueError("truncate length out of range")
    return _record(
        "truncate_%d" % n, data,
        {"kind": "truncate", "length": n,
         "parent_size": len(data)},
        bytes(data[:n]))


def metadata_corruption(data, field):
    """Alter ONLY a header/checksum metadata field.

    The data pattern (body bytes, bit activity, aliasing structure)
    is preserved: only the field's bytes change. For ``checksum`` the
    stored checksum at 0x18E is XORed with 0xFFFF, which guarantees it
    no longer matches a previously valid computed checksum. For text
    fields the first byte is XORed with 0xFF.
    """
    if field not in METADATA_FIELDS:
        raise ValueError("unknown metadata field %r" % (field,))
    offset, length = METADATA_FIELDS[field]
    if len(data) < offset + length:
        raise ValueError("image too small for field %r" % (field,))
    out = bytearray(data)
    if field in ("checksum", "stored_checksum"):
        out[offset] ^= 0xFF
        out[offset + 1] ^= 0xFF
        operation = "xor_stored_checksum_0xffff"
    else:
        out[offset] ^= 0xFF
        operation = "xor_first_byte_0xff"
    return _record(
        "metadata_corruption_%s" % field, data,
        {"kind": "metadata_corruption", "field": field,
         "offset": offset, "length": length, "operation": operation},
        bytes(out))


# ------------------------------------------------------------ fixtures

def fixture_specs():
    """(fixture_name, parent_file, builder_callable) -- deterministic."""
    return [
        ("sonic_stuck_at_one_d9", "Sonic2SG.md",
         lambda d: stuck_at_one_data_line(d, 9)),
        ("sonic_stuck_at_one_d3", "Sonic2SG.md",
         lambda d: stuck_at_one_data_line(d, 3)),
        ("sonic_single_bit_corruption", "Sonic2SG.md",
         lambda d: single_bit_corruption(d, 500_000, bit=0)),
        ("sonic_alternating_window", "Sonic2SG.md",
         lambda d: alternating_window_corruption(
             d, 4096, {"mask": 0x08, "value": 0x00})),
        ("sonic_alias_injection_a19", "Sonic2SG.md",
         lambda d: alias_injection(d, 19)),
        ("sonic_truncate_100000", "Sonic2SG.md",
         lambda d: truncate(d, 100_000)),
        ("sonic_metadata_checksum", "Sonic2SG.md",
         lambda d: metadata_corruption(d, "checksum")),
        ("batman_single_bit_corruption", "BatmanSG.md",
         lambda d: single_bit_corruption(d, 123_457, bit=5)),
        ("batman_metadata_title", "BatmanSG.md",
         lambda d: metadata_corruption(d, "domestic_title")),
        ("redzone_truncate_524288", "RedZone.md",
         lambda d: truncate(d, 524_288)),
        ("redzone_alias_injection_a9", "RedZone.md",
         lambda d: alias_injection(d, 9)),
    ]


def build_fixtures(out_dir, dumps_dir=None):
    """Write derived .bin files + manifest.json into out_dir.

    Deterministic: the manifest carries no timestamps, entries are
    sorted by fixture name, and every hash is recomputed from the
    actual bytes written. Parent dumps are read, never written.
    Returns the manifest dict.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    dumps_dir = Path(dumps_dir) if dumps_dir else REFERENCE_DUMPS
    parents = {}
    entries = {}
    for name, parent_file, build in fixture_specs():
        if parent_file not in parents:
            parents[parent_file] = (dumps_dir / parent_file).read_bytes()
        parent = parents[parent_file]
        record = build(parent)
        file_name = name + ".bin"
        (out_dir / file_name).write_bytes(record["data"])
        entries[name] = {
            "file": file_name,
            "parent": parent_file,
            "parent_sha256": record["parent_sha256"],
            "recipe": record["recipe"],
            "result_sha256": record["result_sha256"],
            "size_bytes": len(record["data"]),
        }
    manifest = {
        "schema": "cartdiag-mutations-manifest-1",
        "fixtures": {name: entries[name] for name in sorted(entries)},
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return manifest


def verify_manifest(out_dir, dumps_dir=None):
    """Recompute every manifest hash from disk; True iff all verify."""
    out_dir = Path(out_dir)
    dumps_dir = Path(dumps_dir) if dumps_dir else REFERENCE_DUMPS
    manifest = json.loads((out_dir / "manifest.json").read_text())
    for entry in manifest["fixtures"].values():
        raw = (out_dir / entry["file"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != entry["result_sha256"]:
            return False
        if len(raw) != entry["size_bytes"]:
            return False
        parent = (dumps_dir / entry["parent"]).read_bytes()
        if hashlib.sha256(parent).hexdigest() != entry["parent_sha256"]:
            return False
    return True
