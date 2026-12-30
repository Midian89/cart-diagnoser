"""Diagnostic engine: pure functions over dump bytes.

No CLI imports, no database imports, no I/O beyond hashing the bytes it
is handed. Everything here is deterministic and independently testable.

The analyses are the Batman battery, generalized:
- whole-image classification (all-FF / all-00 / data present)
- per-bit activity (byte lanes and big-endian 16-bit word lanes)
- exact-constant bit detection (a bit that never changes value is an
  observation, not a statistic -- round-2 consult)
- address alias detection: per-bit invariance tests, unioned, then the
  combined mask verified against the whole image
- platform header parsing (Genesis, N64) and the Genesis checksum
- spatial clustering of faulty signals onto component pins, given board
  geometry as plain data
"""

import hashlib
from collections import Counter

ENGINE_VERSION = "2.0.0"


def sha256_hex(data):
    return hashlib.sha256(data).hexdigest()


def classify_image(data):
    """Whole-image class: 'empty', 'all_ff', 'all_00' or 'data_present'."""
    if len(data) == 0:
        return "empty"
    distinct = set(data)
    if distinct == {0xFF}:
        return "all_ff"
    if distinct == {0x00}:
        return "all_00"
    return "data_present"


def _lane_bit_stats(lanes):
    """Per-bit ones/transitions for a list of byte lanes.

    lanes: list of (bytes_object, bit_offset). Returns 16 entries max,
    indexed by absolute bit number, each a dict with ones, transitions,
    samples and constant ('zero' / 'one' / None).
    """
    stats = {}
    for lane, offset in lanes:
        n = len(lane)
        if n == 0:
            continue
        counts = Counter(lane)
        ones = [0] * 8
        for value, c in counts.items():
            for b in range(8):
                if (value >> b) & 1:
                    ones[b] += c
        transitions = [0] * 8
        if n > 1:
            as_int = int.from_bytes(lane, "big")
            xored = (as_int ^ (as_int >> 8)).to_bytes(n, "big")
            # xored[0] is lane[0] ^ 0, not a transition; skip it.
            tcounts = Counter(xored[1:])
            for value, c in tcounts.items():
                for b in range(8):
                    if (value >> b) & 1:
                        transitions[b] += c
        for b in range(8):
            bit = offset + b
            o = ones[b]
            stats[bit] = {
                "bit": bit,
                "ones": o,
                "zeros": n - o,
                "transitions": transitions[b],
                "samples": n,
                "constant": "zero" if o == 0 else ("one" if o == n else None),
            }
    return [stats[b] for b in sorted(stats)]


def byte_bit_stats(data):
    """Per-bit stats treating the image as a byte stream (bits 0-7)."""
    return _lane_bit_stats([(data, 0)])


def word_bit_stats(data):
    """Per-bit stats treating the image as big-endian 16-bit words.

    Bit numbering is the data-line numbering: the high byte of each word
    carries D15-D8, the low byte D7-D0. A trailing odd byte is ignored.
    """
    if len(data) < 2:
        return []
    even = len(data) - (len(data) % 2)
    data = data[:even]
    return _lane_bit_stats([(data[1::2], 0), (data[0::2], 8)])


def constant_bits(stats, value="zero"):
    """Bit numbers whose value is constant across the whole image."""
    return [s["bit"] for s in stats if s["constant"] == value]


def alias_byte_bits(data):
    """Detect address aliasing in byte-address space.

    For each address bit b, test exact invariance: X[a] == X[a with b
    cleared] for every a. Invariance under a set of bits composes, but
    the combined mask is still verified exhaustively against the image,
    the same standard the Batman hand analysis used.

    Returns (bits, mask, verified). Non-power-of-two images cannot be
    tested this way and return ([], 0, False).
    """
    size = len(data)
    if size < 2 or (size & (size - 1)) != 0:
        return [], 0, False
    bits = []
    for b in range(size.bit_length() - 1):
        stride = 1 << b
        invariant = True
        for off in range(0, size, stride * 2):
            if data[off:off + stride] != data[off + stride:off + stride * 2]:
                invariant = False
                break
        if invariant:
            bits.append(b)
    mask = 0
    for b in bits:
        mask |= 1 << b
    verified = True
    if mask:
        keep = ~mask
        verified = all(data[a] == data[a & keep] for a in range(size))
    return bits, mask, verified


def _ascii(raw):
    return raw.decode("ascii", errors="replace").strip("\x00").strip()


def genesis_header(data):
    """Parse the Genesis/Mega Drive header at 0x100. None if too small.

    Fields are reported as they appear in the image -- on a faulty cart
    they may be mangled, and the mangling itself is evidence.
    """
    if len(data) < 0x200:
        return None
    import array
    import sys
    body = data[0x200:]
    if len(body) % 2:
        body = body[:-1]
    words = array.array("H")
    words.frombytes(body)
    if sys.byteorder == "little":
        words.byteswap()
    computed = sum(words) & 0xFFFF
    stored = int.from_bytes(data[0x18E:0x190], "big")
    return {
        "system_name": _ascii(data[0x100:0x110]),
        "domestic_title": _ascii(data[0x120:0x150]),
        "overseas_title": _ascii(data[0x150:0x180]),
        "serial": _ascii(data[0x180:0x18E]),
        "stored_checksum": stored,
        "computed_checksum": computed,
        "checksum_valid": stored == computed,
        "rom_start": int.from_bytes(data[0x1A0:0x1A4], "big"),
        "rom_end": int.from_bytes(data[0x1A4:0x1A8], "big"),
    }


def n64_header(data):
    """Parse an N64 .z64 (big-endian) header. None if the magic is absent."""
    if len(data) < 0x40 or data[0:4] != b"\x80\x37\x12\x40":
        return None
    return {
        "format": "z64",
        "name": _ascii(data[0x20:0x34]),
        "cartridge_code": _ascii(data[0x3B:0x3F]),
    }


def detect_platform(data):
    if n64_header(data) is not None:
        return "n64"
    if len(data) >= 0x200:
        return "genesis"
    return None


def _median(values):
    s = sorted(values)
    n = len(s)
    if n == 0:
        return 0.0
    mid = n // 2
    if n % 2:
        return float(s[mid])
    return (s[mid - 1] + s[mid]) / 2.0


def classify_bits(stats):
    """Classify each bit's activity (round-2 diagnostic mathematics).

    Tiers, kept as distinct claim grades:
    - 'constant_zero' / 'constant_one': exact observation, no statistics.
    - 'strongly_biased': minority proportion or transition rate <= 0.01.
    - 'suspicious': minority proportion or transition rate <= 0.10.
    - 'normally_active': everything else.
    A biased bit is NEVER reported as exactly stuck: the constant tiers
    require an exact count. Peer comparison (median / MAD of minority
    proportions across the image's own bits) is reported alongside as a
    robust z-score; it supplements, never replaces, the absolute tiers.
    Population and transitions are one evidence family, not two.
    """
    if not stats:
        return []
    minorities = []
    for s in stats:
        n = s["samples"] or 1
        minorities.append(min(s["ones"], s["zeros"]) / n)
    med = _median(minorities)
    mad = _median([abs(m - med) for m in minorities])
    out = []
    for s, minority in zip(stats, minorities):
        n = s["samples"] or 1
        trans_rate = s["transitions"] / (n - 1) if n > 1 else 0.0
        if s["constant"] == "zero":
            cls = "constant_zero"
        elif s["constant"] == "one":
            cls = "constant_one"
        elif minority <= 0.01 or trans_rate <= 0.01:
            cls = "strongly_biased"
        elif minority <= 0.10 or trans_rate <= 0.10:
            cls = "suspicious"
        else:
            cls = "normally_active"
        z = None
        if mad > 0:
            z = (minority - med) / (1.4826 * mad)
        out.append({
            "bit": s["bit"],
            "ones": s["ones"],
            "zeros": s["zeros"],
            "transitions": s["transitions"],
            "samples": s["samples"],
            "minority_proportion": minority,
            "transition_rate": trans_rate,
            "class": cls,
            "peer_median_minority": med,
            "peer_mad": mad,
            "peer_z": z,
            "peer_outlier_low": (z is not None and z <= -5.0),
        })
    return out


def _window_lane_summary(lane, window):
    """Per-bit windowed summary for one byte lane.

    For each of the lane's 8 bits: how many windows see the bit constant
    at 0 / constant at 1, and the min/max per-window ones fraction. This
    is what catches a fault that only affects one region of the image.
    """
    n = len(lane)
    if n == 0 or window <= 0:
        return []
    nwin = (n + window - 1) // window
    wz = [0] * 8
    wo = [0] * 8
    min_frac = [1.0] * 8
    max_frac = [0.0] * 8
    for w in range(nwin):
        chunk = lane[w * window:(w + 1) * window]
        m = len(chunk)
        if m == 0:
            continue
        counts = Counter(chunk)
        ones = [0] * 8
        for value, c in counts.items():
            for b in range(8):
                if (value >> b) & 1:
                    ones[b] += c
        for b in range(8):
            frac = ones[b] / m
            if ones[b] == 0:
                wz[b] += 1
            elif ones[b] == m:
                wo[b] += 1
            if frac < min_frac[b]:
                min_frac[b] = frac
            if frac > max_frac[b]:
                max_frac[b] = frac
    return [{
        "bit": b,
        "windows": nwin,
        "windows_constant_zero": wz[b],
        "windows_constant_one": wo[b],
        "min_window_ones_frac": min_frac[b],
        "max_window_ones_frac": max_frac[b],
        "constant_everywhere": (wz[b] == nwin or wo[b] == nwin),
        "regionally_constant": (0 < wz[b] < nwin) or (0 < wo[b] < nwin),
    } for b in range(8)]


def windowed_bit_stats(data, primary=4096, secondary=256):
    """Windowed per-bit analysis: 4 KiB primary windows on the byte lane
    and both word lanes; 256 B secondary windows on the byte lane.

    Returns a dict keyed by lane view. Word-lane bit numbers are the
    data-line numbers (high byte of each word = D15-D8).
    """
    out = {"primary_window": primary, "secondary_window": secondary}
    byte_primary = _window_lane_summary(data, primary)
    out["byte_bits"] = [
        dict(row, bit=row["bit"]) for row in byte_primary]
    out["byte_bits_secondary"] = _window_lane_summary(data, secondary)
    word = []
    if len(data) >= 2:
        even = len(data) - (len(data) % 2)
        low = _window_lane_summary(data[1:even:2], primary)
        high = _window_lane_summary(data[0:even:2], primary)
        for row in low:
            word.append(dict(row, bit=row["bit"]))
        for row in high:
            word.append(dict(row, bit=row["bit"] + 8))
    out["word_bits"] = sorted(word, key=lambda r: r["bit"])
    return out


def partial_alias_bits(data, min_match_ratio=0.5, max_ranges=8):
    """Approximate (partial) address aliasing, per address bit.

    Used when the exact test does not explain the whole image. For each
    address bit, block pairs across that bit are compared: a pair
    matches when the two halves are byte-identical. Bits whose pairs
    mostly match but not exactly are reported with match/mismatch
    counts and the byte ranges where mismatches cluster. This is its
    own category, distinct from exact aliasing: it is reported as an
    approximate observation, never upgraded to the exact claim.
    """
    size = len(data)
    if size < 2 or (size & (size - 1)) != 0:
        return []
    exact_bits, _, _ = alias_byte_bits(data)
    out = []
    for b in range(size.bit_length() - 1):
        if b in exact_bits:
            continue
        stride = 1 << b
        pairs_total = 0
        pairs_matching = 0
        for off in range(0, size, stride * 2):
            pairs_total += 1
            if data[off:off + stride] == data[off + stride:off + stride * 2]:
                pairs_matching += 1
        if pairs_total == 0:
            continue
        ratio = pairs_matching / pairs_total
        if ratio < min_match_ratio:
            continue
        # Mismatch detail for candidate bits only: XOR each block
        # pair across this bit and coalesce differing image offsets
        # into ranges.
        mismatch_bytes = 0
        ranges = []
        start = None
        last = None

        def flush():
            nonlocal start, last
            if start is not None and len(ranges) < max_ranges:
                ranges.append([start, last])
            start = None
            last = None

        for off in range(0, size, stride * 2):
            lo = data[off:off + stride]
            hi = data[off + stride:off + stride * 2]
            if lo == hi:
                continue
            xored = (int.from_bytes(lo, "big")
                     ^ int.from_bytes(hi, "big")).to_bytes(stride, "big")
            for i, v in enumerate(xored):
                if v == 0:
                    continue
                mismatch_bytes += 1
                for base in (off, off + stride):
                    pos = base + i
                    if start is None:
                        start = last = pos
                    elif pos == last + 1:
                        last = pos
                    else:
                        flush()
                        start = last = pos
        flush()
        out.append({
            "bit": b,
            "pairs_total": pairs_total,
            "pairs_matching": pairs_matching,
            "pairs_mismatching": pairs_total - pairs_matching,
            "match_ratio": ratio,
            "mismatch_bytes": mismatch_bytes,
            "mismatch_ranges": ranges,
            "category": "partial_aliasing",
        })
    return out


def compare_reads(a, b):
    """Compare two reads of (allegedly) the same cartridge.

    Returns the differing-byte count and where the differences sit. A
    pair of reads that disagree in a handful of bytes is the
    intermittent-read signature: each read is stored separately and
    never silently merged.
    """
    n = min(len(a), len(b))
    offsets = [i for i in range(n) if a[i] != b[i]]
    ranges = []
    for off in offsets:
        if ranges and off == ranges[-1][1] + 1:
            ranges[-1][1] = off
        else:
            ranges.append([off, off])
    return {
        "size_a": len(a),
        "size_b": len(b),
        "size_equal": len(a) == len(b),
        "differing_bytes": len(offsets) + abs(len(a) - len(b)),
        "differing_offsets": offsets[:1024],
        "differing_ranges": ranges[:64],
        "identical": len(a) == len(b) and not offsets,
        "category": ("identical" if len(a) == len(b) and not offsets
                     else "divergent_reads"),
    }


# Known Genesis/Mega Drive system strings (header field 0x100, 16
# bytes). Known-plaintext candidates for masked reconstruction.
GENESIS_SYSTEM_STRINGS = [
    "SEGA MEGA DRIVE",
    "SEGA GENESIS",
    "SEGA SSF",
    "SEGA MEGA DRIVE 2",
    "SEGA MEGA DRIVE 32X",
    "SEGA MEGA-CD",
    "SEGA SG",
]


def _nibble_render(byte, dead_mask):
    out = []
    for shift in (4, 0):
        nib_dead = (dead_mask >> shift) & 0xF
        digit = (byte >> shift) & 0xF
        if nib_dead == 0:
            out.append("%X" % digit)
        elif nib_dead == 0xF:
            out.append("·")
        else:
            out.append("?")
    return "".join(out)


def _field_reconstruction(observed, candidates, dead_mask):
    """One header field under a per-byte dead-bit mask.

    A candidate is a known-plaintext fit when it agrees with the
    observed bytes on every surviving (not known-dead) bit. The raw
    rendering shows known nibbles as hex digits and dead nibbles as
    '·', so the reconstruction is always visibly a reconstruction.
    """
    surv = (~dead_mask) & 0xFF
    fits = []
    fit_forms = []
    for cand in candidates:
        cb = cand.encode("ascii", errors="ignore")
        cb = cb.ljust(len(observed), b" ")[:len(observed)]
        if all((cb[i] & surv) == (observed[i] & surv)
               for i in range(len(observed))):
            fits.append(cand)
            if cb not in fit_forms:
                fit_forms.append(cb)
    # Candidates that truncate/pad to the same field bytes are the
    # same field reading (e.g. 'SEGA MEGA DRIVE', '...DRIVE 2',
    # '...DRIVE 32X' in a 16-byte field): uniqueness is judged on the
    # field form, and the reconstruction IS the field reading.
    reconstructed = None
    if len(fit_forms) == 1:
        reconstructed = fit_forms[0].decode(
            "ascii", errors="replace").strip("\x00").strip()
    return {
        "raw_masked_render": " ".join(
            _nibble_render(b, dead_mask) for b in observed),
        "candidate_fits": fits,
        "reconstructed": reconstructed,
        "status": ("reconstructed" if reconstructed is not None
                   else "ambiguous" if fits else "no_candidate_fit"),
    }


def reconstruct_genesis_header(data, dead_mask=0, title_candidates=()):
    """Masked-header reconstruction view for a Genesis dump.

    dead_mask: per-byte bit mask of bits treated as unreliable (the
    detected stuck/masked byte bits). Fields whose bits survive are
    rendered raw; fields under the mask get a masked rendering plus,
    where a known-plaintext candidate fits the surviving bits, an
    explicitly labelled reconstruction. Nothing here overwrites or
    'corrects' the raw dump -- this is a derived view.
    """
    if len(data) < 0x200:
        return None
    fields = {
        "system_name": _field_reconstruction(
            data[0x100:0x110], GENESIS_SYSTEM_STRINGS, dead_mask),
        "domestic_title": _field_reconstruction(
            data[0x120:0x150], list(title_candidates), dead_mask),
        "overseas_title": _field_reconstruction(
            data[0x150:0x180], list(title_candidates), dead_mask),
        "serial": _field_reconstruction(
            data[0x180:0x18E], [], dead_mask),
    }
    if dead_mask == 0:
        status = "not_required"
    elif any(f["reconstructed"] for f in fields.values()):
        status = "partially_reconstructed"
    else:
        status = "masked_no_reconstruction"
    return {
        "dead_byte_mask": dead_mask,
        "dead_byte_mask_hex": "0x%02X" % dead_mask,
        "status": status,
        "fields": fields,
        "note": "Derived view only: the raw dump is immutable. "
                "Reconstructed readings are known-plaintext candidate "
                "fits on surviving bits, labelled as reconstructions.",
    }


def match_references(data, references, dead_mask=0, alias_mask=0):
    """Partial identification by surviving-bit agreement.

    references: iterable of {'name': str, 'data': bytes}. Scoring is
    masked bitwise agreement over the surviving-bit mask (round 2):
    bits under dead_mask do not count for or against any candidate.
    Under an alias mask, duplicated regions count once -- comparison
    runs over the unique physical source positions only.

    States (never manufactured certainty): 'high_confidence',
    'provisional', 'multiple_candidates', 'not_identified'. Gates are
    the round-2 provisional values, pending corpus calibration.
    """
    n = len(data)
    surv_byte = (~dead_mask) & 0xFF
    bits_per_byte = 8 - bin(dead_mask & 0xFF).count("1")
    if alias_mask:
        positions = [a for a in range(n) if a & alias_mask == 0]
    else:
        positions = None
    if positions is not None:
        dump_red = bytes(data[a] for a in positions)
    else:
        dump_red = data
    mask_int = int.from_bytes(
        bytes([surv_byte]) * len(dump_red), "big") if dump_red else 0
    total_bits = len(dump_red) * bits_per_byte
    candidates = []
    excluded = []
    for ref in references:
        rdata = ref["data"]
        if len(rdata) != n:
            excluded.append({"name": ref["name"],
                             "reason": "size_mismatch"})
            continue
        if positions is not None:
            ref_red = bytes(rdata[a] for a in positions)
        else:
            ref_red = rdata
        xor = (int.from_bytes(dump_red, "big")
               ^ int.from_bytes(ref_red, "big"))
        mismatched = (xor & mask_int).bit_count() if total_bits else 0
        agreement = (1.0 - mismatched / total_bits) if total_bits else 0.0
        distinct = None
        if alias_mask:
            distinct = any(
                rdata[a] != rdata[a & ~alias_mask] for a in range(n))
        candidates.append({
            "name": ref["name"],
            "agreement": agreement,
            "mismatched_surviving_bits": mismatched,
            "compared_positions": len(dump_red),
            "coverage": (len(dump_red) / n) if n else 0.0,
            "reference_distinct_in_aliased_regions": distinct,
        })
    candidates.sort(key=lambda c: -c["agreement"])
    best = candidates[0] if candidates else None
    second = candidates[1] if len(candidates) > 1 else None
    separation = None
    if best is not None:
        separation = (best["agreement"]
                      - (second["agreement"] if second else 0.0))
    exact = [c for c in candidates if c["agreement"] == 1.0]
    if len(exact) == 1:
        state = "high_confidence"
    elif len(exact) > 1:
        state = "multiple_candidates"
    elif best is None or best["agreement"] < 0.99:
        state = "not_identified"
    elif (best["agreement"] >= 0.999 and second is not None
          and second["agreement"] >= 0.999 and separation < 0.001):
        state = "multiple_candidates"
    elif best["agreement"] >= 0.9999 and separation >= 0.005:
        state = "high_confidence"
    elif best["agreement"] >= 0.999:
        state = "provisional"
    else:
        state = "provisional"  # weak tier, 99.0-99.9%
    return {
        "state": state,
        "best": best["name"] if best else None,
        "separation": separation,
        "candidates": candidates,
        "excluded": excluded,
        "dead_byte_mask": dead_mask,
        "alias_mask": alias_mask,
        "unique_physical_coverage": (len(dump_red) / n) if n else 0.0,
    }


def cluster_faults(pin_rows, faulty_signals):
    """Spatially cluster faulty signals onto component pins.

    pin_rows: iterable of dicts with pin_number, signal_name,
    package_side, position (board geometry as plain data).
    faulty_signals: iterable of signal names as they appear on pins
    (e.g. 'D4', 'A13w').

    Returns None when no faulty signal lands on a known pin.
    """
    wanted = set(faulty_signals)
    hits = [r for r in pin_rows if r["signal_name"] in wanted]
    if not hits:
        return None
    pins = sorted(r["pin_number"] for r in hits)
    sides = Counter(r["package_side"] for r in hits)
    lo, hi = pins[0], pins[-1]
    in_span = [r for r in pin_rows if lo <= r["pin_number"] <= hi]
    not_faulty = [r["pin_number"] for r in in_span
                  if r["signal_name"] not in wanted]
    return {
        "faulty_pins": pins,
        "pin_interval": [lo, hi],
        "span_length": hi - lo + 1,
        "faulty_count": len(pins),
        "side_counts": dict(sides),
        "dominant_side": sides.most_common(1)[0][0],
        "single_side": len(sides) == 1,
        "non_faulty_pins_in_span": not_faulty,
    }


def analyze_dump(data, platform=None, progress=None):
    """Run the full dump-side battery. Returns a JSON-able dict.

    progress: optional callable (stage, done, total, unit) invoked at
    stage boundaries with real units (V2 spec: diagnosis progress
    events). Stages emitted: file_validation, header_parsing,
    bit_activity, aliasing, image_integrity. None (the default) keeps
    the V1 behaviour exactly.
    """
    def _emit(stage, done, total, unit):
        if progress is not None:
            progress(stage, done, total, unit)

    if platform is None:
        platform = detect_platform(data)
    result = {
        "engine_version": ENGINE_VERSION,
        "size": len(data),
        "sha256": sha256_hex(data),
        "classification": classify_image(data),
        "platform": platform,
        "byte_bits": byte_bit_stats(data),
        "word_bits": [],
        "constant_zero_byte_bits": [],
        "constant_one_byte_bits": [],
        "constant_zero_data_bits": [],
        "constant_one_data_bits": [],
        "alias": None,
        "header": None,
    }
    _emit("file_validation", len(data), len(data), "bytes hashed")
    result["constant_zero_byte_bits"] = constant_bits(result["byte_bits"], "zero")
    result["constant_one_byte_bits"] = constant_bits(result["byte_bits"], "one")
    if platform == "genesis":
        result["word_bits"] = word_bit_stats(data)
        result["constant_zero_data_bits"] = [
            "D%d" % b for b in constant_bits(result["word_bits"], "zero")
        ]
        result["constant_one_data_bits"] = [
            "D%d" % b for b in constant_bits(result["word_bits"], "one")
        ]
        result["header"] = genesis_header(data)
    elif platform == "n64":
        result["header"] = n64_header(data)
    _emit("header_parsing", 1, 1, "header parsed")
    bits, mask, verified = alias_byte_bits(data)
    result["alias"] = {
        "bits": bits,
        "mask": mask,
        "mask_hex": "0x%05X" % mask,
        "verified": verified,
        "unique_bytes": (len(data) >> len(bits)) if bits else len(data),
        # The dump alone can only ever grade aliasing as an
        # observation. 'reference_confirmed' requires a reference with
        # distinct content in the aliased regions (report layer);
        # 'physically_confirmed' requires a bench measurement.
        "claim_grade": "observation",
    }
    result["size_power_of_two"] = (
        len(data) >= 2 and (len(data) & (len(data) - 1)) == 0)
    _addr_bits = max(1, (len(data) - 1).bit_length()) if data else 1
    _emit("aliasing", _addr_bits, _addr_bits, "address bits tested")
    result["bit_classes"] = {
        "byte": classify_bits(result["byte_bits"]),
        "word": (classify_bits(result["word_bits"])
                 if platform == "genesis" else []),
    }
    result["windowed"] = windowed_bit_stats(data)
    result["partial_alias"] = partial_alias_bits(data)
    _emit("bit_activity", len(data), len(data), "bytes examined")
    _checks = 2 + (1 if platform == "genesis" else 0)
    _emit("image_integrity", _checks, _checks, "checks run")
    # Masked-header reconstruction: byte bits observed constant are
    # treated as unreliable for header purposes. System-string
    # candidates are built in; title candidates arrive via the report
    # layer (registered game titles) when it re-runs this view.
    dead_mask = 0
    for b in (result["constant_zero_byte_bits"]
              + result["constant_one_byte_bits"]):
        dead_mask |= 1 << b
    result["header_reconstruction"] = (
        reconstruct_genesis_header(data, dead_mask)
        if platform == "genesis" else None)
    return result
