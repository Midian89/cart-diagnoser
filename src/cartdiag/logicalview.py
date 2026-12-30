"""Logical fault view (Round 1, item 2).

A board-independent visualization of a dump's fault signature. When
no board is established for a case there is no physical map to draw
-- but the dump itself still says a great deal, in LOGICAL terms:
which data lanes are affected, which address bits alias, how much
unique content the image holds. This module renders exactly that,
and nothing more:

- NO package pin numbers, NO finger numbers, NO physical routes,
  NO board geometry of any kind. The view is labelled as a logical
  view so it can never be mistaken for a physical board map.
- Observed facts (exact-constant lanes, verified alias invariance)
  are kept distinct from derived statements (lane groupings, what
  the aliasing means), and the physical status is stated explicitly:
  board not established; pins, fingers and routes unknown.

The view is a plain dict (JSON-able) produced from the engine
analysis; the report renders it as a text section and the GUI map
renderer draws it in the map area in place of the family
placeholder. It carries no field whose name or value encodes
physical geometry.
"""

# Bit classes that count as "affected" for a lane. 'normally_active'
# is the only healthy class; everything else is a finding, graded by
# the engine's own class name (never upgraded here).
_AFFECTED = ("constant_zero", "constant_one", "strongly_biased",
             "suspicious")


def _lane_entries(analysis):
    """Affected data lanes from the word-lane bit classes (Genesis:
    D0-D15). Falls back to byte bits (D0-D7 naming is NOT used for
    non-Genesis platforms -- the byte lanes are reported as byte
    bits) when no word classes exist."""
    entries = []
    word = (analysis.get("bit_classes") or {}).get("word") or []
    if word:
        for row in word:
            if row["class"] in _AFFECTED:
                entries.append({
                    "line": "D%d" % row["bit"],
                    "bit": row["bit"],
                    "finding": row["class"],
                    "status": "observed",
                    "samples": row["samples"],
                    "ones": row["ones"],
                    "transitions": row["transitions"],
                })
        return entries
    for row in (analysis.get("bit_classes") or {}).get("byte") or []:
        if row["class"] in _AFFECTED:
            entries.append({
                "line": "bit %d" % row["bit"],
                "bit": row["bit"],
                "finding": row["class"],
                "status": "observed",
                "samples": row["samples"],
                "ones": row["ones"],
                "transitions": row["transitions"],
            })
    return entries


def _lane_grouping(entries):
    """A derived statement grouping affected lanes, or None. Purely
    arithmetic on the observed set -- labelled derived, never
    observed."""
    bits = sorted(e["bit"] for e in entries
                  if e["finding"].startswith("constant"))
    if not bits:
        return None
    if len(bits) >= 2 and bits == list(range(bits[0], bits[-1] + 1)):
        span = "D%d-D%d" % (bits[0], bits[-1])
        if bits[0] == 8 and bits[-1] == 15:
            return ("The constant data lines form one contiguous "
                    "group, %s: the upper byte lane of each 16-bit "
                    "word." % span)
        if bits[0] == 0 and bits[-1] == 7:
            return ("The constant data lines form one contiguous "
                    "group, %s: the lower byte lane of each 16-bit "
                    "word." % span)
        return ("The constant data lines form one contiguous group, "
                "%s." % span)
    return ("The constant data lines do not form a single contiguous "
            "group: %s." % ", ".join("D%d" % b for b in bits))


def build_logical_view(analysis):
    """Build the logical fault view for one engine analysis.

    Returns None when the dump shows no logical faults at all (a
    clean dump has no fault view to draw)."""
    lanes = _lane_entries(analysis)
    alias = analysis.get("alias") or {}
    alias_bits = list(alias.get("bits") or [])
    partial = analysis.get("partial_alias") or []
    if not lanes and not alias_bits and not partial:
        return None

    observed = []
    for e in lanes:
        if e["finding"] == "constant_zero":
            observed.append(
                "%s reads as constant 0 across all %d samples "
                "examined." % (e["line"], e["samples"]))
        elif e["finding"] == "constant_one":
            observed.append(
                "%s reads as constant 1 across all %d samples "
                "examined." % (e["line"], e["samples"]))
        else:
            observed.append(
                "%s is %s (minority activity far below its peers "
                "across %d samples) -- biased, NOT constant."
                % (e["line"], e["finding"].replace("_", " "),
                   e["samples"]))
    address_bits = []
    if alias_bits:
        address_bits = [{
            "bit": b, "label": "A%d" % b,
            "finding": "exact_aliasing", "status": "observed",
        } for b in alias_bits]
        observed.append(
            "Address aliasing is exact on byte address bit(s) %s "
            "(mask %s, verified against the whole image): the image "
            "holds %d unique bytes."
            % (", ".join("A%d" % b for b in alias_bits),
               alias.get("mask_hex"), alias.get("unique_bytes")))
    partial_bits = [{
        "bit": p["bit"], "label": "A%d" % p["bit"],
        "finding": "partial_aliasing", "status": "observed",
        "pairs_matching": p["pairs_matching"],
        "pairs_total": p["pairs_total"],
    } for p in partial]
    for p in partial_bits:
        observed.append(
            "Approximate (partial) aliasing on byte address bit %s: "
            "%d of %d block pairs match. Partial aliasing is its own "
            "category, not exact aliasing."
            % (p["label"], p["pairs_matching"], p["pairs_total"]))

    derived = []
    grouping = _lane_grouping(lanes)
    if grouping:
        derived.append(grouping)
    if alias_bits:
        derived.append(
            "Aliasing at these address bits means whole regions of "
            "the image repeat. Which physical address lines are "
            "responsible cannot be determined from the dump alone: "
            "that requires the cartridge's board record.")
    if lanes and alias_bits:
        derived.append(
            "Data-lane and address findings together explain a "
            "mangled header and an invalid checksum: those are "
            "downstream consequences of the missing data, not "
            "independent faults.")

    return {
        "kind": "logical_fault_view",
        "label": "LOGICAL FAULT VIEW",
        "not_a_board_map": True,
        "title": "LOGICAL FAULT VIEW -- NOT A BOARD MAP",
        "physical_status": {
            "board_established": False,
            "board_identity": None,
            "pin_numbers": "unknown",
            "finger_numbers": "unknown",
            "routes": "unknown",
            "note": ("No board is established for this case, so no "
                     "pin numbers, finger numbers or routes are "
                     "known. This view shows the dump's logical "
                     "fault signature only."),
        },
        "data_lanes": lanes,
        "address_bits": address_bits,
        "partial_alias_bits": partial_bits,
        "aliasing": ({
            "mask": alias.get("mask"),
            "mask_hex": alias.get("mask_hex"),
            "verified": alias.get("verified"),
            "unique_bytes": alias.get("unique_bytes"),
            "claim_grade": alias.get("claim_grade", "observation"),
            "status": "observed",
        } if alias_bits else None),
        "observed": observed,
        "derived": derived,
    }
