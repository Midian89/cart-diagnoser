"""Partial-artifact truthfulness (Stress-Test Round 1, Item 4).

Builds an analysis from the segments that were ACTUALLY received --
a list of ``(offset, bytes)`` -- against an expected size. Nothing is
zero-padded, nothing is extrapolated across a gap, and every section
carries an explicit status from a fixed vocabulary:

- ``valid_for_received_ranges``: the claim is exact for the ranges it
  was computed from (and those ranges fully cover what it needs).
- ``provisional_incomplete_coverage``: computed over received bytes
  only; true of the received ranges, NOT stated as a whole-image fact.
- ``withheld_insufficient_data``: the analysis was not run / its
  result is not claimed, because the data it requires is missing.

A partial artifact can never be promoted to complete: its artifact
record always says ``complete: False``, the JSON round-trip preserves
that, and :func:`assert_complete` refuses partials outright.
"""

import hashlib
import json

from . import engine

STATUS_VALID = "valid_for_received_ranges"
STATUS_PROVISIONAL = "provisional_incomplete_coverage"
STATUS_WITHHELD = "withheld_insufficient_data"
STATUSES = (STATUS_VALID, STATUS_PROVISIONAL, STATUS_WITHHELD)

HEADER_SIZE = 0x200
CHECKSUM_FIELD = (0x18E, 0x190)
BODY_START = 0x200


class PartialArtifactError(ValueError):
    """Raised when a partial artifact is treated as complete."""


# ------------------------------------------------------------ segments

def normalize_segments(segments, expected_size):
    """Validate and merge segments into contiguous received runs.

    Returns a list of ``(start, bytes)`` runs, sorted by offset, with
    overlapping/adjacent ranges merged. Overlapping bytes that
    DISAGREE raise ValueError (two reads of the same address that
    differ are divergent reads, never silently merged). Bytes outside
    ``[0, expected_size)`` raise ValueError.
    """
    if expected_size is None or expected_size < 0:
        raise ValueError("expected_size must be a non-negative int")
    cleaned = []
    for offset, data in segments:
        data = bytes(data)
        if offset < 0:
            raise ValueError("segment offset %d is negative" % offset)
        if not data:
            continue
        if offset + len(data) > expected_size:
            raise ValueError(
                "segment [%d, %d) exceeds expected_size %d"
                % (offset, offset + len(data), expected_size))
        cleaned.append((offset, data))
    cleaned.sort(key=lambda s: s[0])
    runs = []  # list of [start, bytearray]
    for offset, data in cleaned:
        if runs and offset <= runs[-1][0] + len(runs[-1][1]):
            start, buf = runs[-1]
            overlap = (start + len(buf)) - offset
            if overlap > 0:
                existing = bytes(buf[offset - start:
                                      offset - start + overlap])
                if existing != data[:overlap]:
                    raise ValueError(
                        "overlapping segments disagree at offset %d: "
                        "divergent bytes are never merged"
                        % (offset + next(
                            i for i in range(overlap)
                            if existing[i] != data[i])))
                data = data[overlap:]
                if not data:
                    continue
            buf.extend(data)
        else:
            runs.append([offset, bytearray(data)])
    return [(start, bytes(buf)) for start, buf in runs]


def _ranges(runs):
    return [[start, start + len(data)] for start, data in runs]


def _missing_ranges(runs, expected_size):
    missing = []
    cursor = 0
    for start, data in runs:
        if start > cursor:
            missing.append([cursor, start])
        cursor = max(cursor, start + len(data))
    if cursor < expected_size:
        missing.append([cursor, expected_size])
    return missing


def _range_covered(runs, lo, hi):
    """True iff every byte of [lo, hi) was received."""
    cursor = lo
    for start, data in runs:
        end = start + len(data)
        if end <= cursor:
            continue
        if start > cursor:
            return False
        cursor = end
        if cursor >= hi:
            return True
    return cursor >= hi


def _slice(runs, lo, hi):
    """Received bytes for [lo, hi); caller must have checked coverage."""
    out = bytearray()
    for start, data in runs:
        end = start + len(data)
        if end <= lo or start >= hi:
            continue
        out.extend(data[max(lo, start) - start: hi - start])
    return bytes(out)


def build_artifact(segments, expected_size, termination_reason="truncated"):
    """The artifact record for a set of received segments.

    ``received_size`` counts unique received bytes only (overlaps are
    never double-counted) and ``sha256`` is over the received bytes in
    offset order -- the missing bytes contribute nothing, not even
    padding. ``complete`` is always False for a partial artifact.
    """
    runs = normalize_segments(segments, expected_size)
    received = b"".join(data for _, data in runs)
    artifact = {
        "expected_size": expected_size,
        "received_size": len(received),
        "received_ranges": _ranges(runs),
        "missing_ranges": _missing_ranges(runs, expected_size),
        "sha256": hashlib.sha256(received).hexdigest(),
        "complete": False,
        "termination_reason": termination_reason,
    }
    return artifact, runs


# ---------------------------------------------------------- bit stats

def _aggregate_stats(lane_runs):
    """Aggregate per-bit stats over independent contiguous lane runs.

    lane_runs: list of bytes objects, one per contiguous run of that
    lane. Ones/zeros/samples sum across runs; transitions are counted
    only WITHIN a run, never across a gap (a gap is not a transition).
    """
    ones = [0] * 8
    transitions = [0] * 8
    samples = 0
    for lane in lane_runs:
        n = len(lane)
        if n == 0:
            continue
        samples += n
        from collections import Counter
        counts = Counter(lane)
        for value, c in counts.items():
            for b in range(8):
                if (value >> b) & 1:
                    ones[b] += c
        if n > 1:
            as_int = int.from_bytes(lane, "big")
            xored = (as_int ^ (as_int >> 8)).to_bytes(n, "big")
            tcounts = Counter(xored[1:])
            for value, c in tcounts.items():
                for b in range(8):
                    if (value >> b) & 1:
                        transitions[b] += c
    if samples == 0:
        return []
    return [{
        "bit": b,
        "ones": ones[b],
        "zeros": samples - ones[b],
        "transitions": transitions[b],
        "samples": samples,
        "constant": ("zero" if ones[b] == 0
                     else "one" if ones[b] == samples else None),
    } for b in range(8)]


def _bit_activity(runs, expected_size, received_size):
    coverage = (received_size / expected_size) if expected_size else 0.0
    if received_size == 0:
        return {
            "status": STATUS_WITHHELD,
            "reason": "no bytes were received",
            "coverage_fraction": coverage,
            "received_size": received_size,
            "expected_size": expected_size,
            "scope": "received_ranges_only",
            "byte_bits": [],
            "word_bits": [],
            "constant_zero_byte_bits": [],
            "constant_one_byte_bits": [],
            "constant_zero_data_bits": [],
            "constant_one_data_bits": [],
        }
    byte_stats = _aggregate_stats([data for _, data in runs])
    # Word lanes by absolute parity: high byte (D15-D8) sits at even
    # offsets, low byte (D7-D0) at odd offsets. Lane runs are the
    # per-run subsequences; transitions stay within a run.
    low_runs = []
    high_runs = []
    for start, data in runs:
        # Index i in the run is a high byte iff (start + i) is even.
        if start % 2 == 0:
            high_runs.append(data[0::2])
            low_runs.append(data[1::2])
        else:
            high_runs.append(data[1::2])
            low_runs.append(data[0::2])
    word_stats = []
    low = _aggregate_stats(low_runs)
    high = _aggregate_stats(high_runs)
    for row in low:
        word_stats.append(dict(row, bit=row["bit"]))
    for row in high:
        word_stats.append(dict(row, bit=row["bit"] + 8))
    word_stats.sort(key=lambda r: r["bit"])

    def classified(stats):
        out = engine.classify_bits(stats) if stats else []
        for row in out:
            row["coverage_fraction"] = coverage
            row["scope"] = "received_ranges_only"
        return out

    byte_classified = classified(byte_stats)
    word_classified = classified(word_stats)
    for row in byte_stats + word_stats:
        pass  # raw stats stay internal; classified rows carry samples
    status = (STATUS_PROVISIONAL if coverage < 1.0 else STATUS_VALID)
    return {
        "status": status,
        "reason": (None if status == STATUS_VALID else
                   "computed over received ranges only (%.4f of the "
                   "expected image); constant-bit findings are "
                   "observations about the received ranges, not "
                   "whole-image facts" % coverage),
        "coverage_fraction": coverage,
        "received_size": received_size,
        "expected_size": expected_size,
        "scope": "received_ranges_only",
        "byte_bits": byte_classified,
        "word_bits": word_classified,
        "constant_zero_byte_bits": engine.constant_bits(byte_stats, "zero"),
        "constant_one_byte_bits": engine.constant_bits(byte_stats, "one"),
        "constant_zero_data_bits": [
            "D%d" % s["bit"] for s in word_stats
            if s["constant"] == "zero"],
        "constant_one_data_bits": [
            "D%d" % s["bit"] for s in word_stats
            if s["constant"] == "one"],
    }


# ------------------------------------------------------------- analysis

def analyze_partial(segments, expected_size, termination_reason="truncated"):
    """Analyze a partial acquisition truthfully. See module docstring.

    Returns a JSON-able dict: ``artifact``, per-section dicts under
    ``sections`` (also mirrored at top level), ``withheld_analyses``
    and ``provisional_analyses`` name lists.
    """
    artifact, runs = build_artifact(segments, expected_size,
                                    termination_reason)
    received_size = artifact["received_size"]
    coverage = (received_size / expected_size) if expected_size else 0.0
    complete_coverage = not artifact["missing_ranges"] and expected_size > 0

    # --- header: only if [0, 0x200) is fully received
    if _range_covered(runs, 0, HEADER_SIZE):
        header_value = engine.genesis_header(_slice(runs, 0, HEADER_SIZE))
        # The parsed header's checksum fields describe a computation
        # over the body, which this section does not have: null them
        # rather than present a number computed over nothing.
        header_value = dict(header_value)
        header_value["computed_checksum"] = None
        header_value["checksum_valid"] = None
        header_section = {
            "status": STATUS_VALID,
            "reason": None,
            "value": header_value,
        }
    else:
        header_value = None
        header_section = {
            "status": STATUS_WITHHELD,
            "reason": "Genesis header range [0, 0x200) was not fully "
                      "received; header fields are not parsed from "
                      "partial bytes",
            "value": None,
        }

    # --- bit activity over received bytes only
    bit_section = _bit_activity(runs, expected_size, received_size)

    # --- aliasing: the exhaustive claim requires FULL coverage
    if complete_coverage:
        full = b"".join(data for _, data in runs)
        bits, mask, verified = engine.alias_byte_bits(full)
        alias_section = {
            "status": STATUS_VALID,
            "reason": None,
            "bits": bits,
            "mask": mask,
            "mask_hex": "0x%05X" % mask,
            "verified": verified,
        }
    else:
        alias_section = {
            "status": STATUS_WITHHELD,
            "reason": "exhaustive address-alias invariance requires "
                      "full address-space coverage; %d of %d bytes "
                      "are missing, and invariance over a received "
                      "prefix alone does not establish aliasing"
                      % (expected_size - received_size, expected_size),
            "bits": [],
            "mask": 0,
            "mask_hex": "0x00000",
            "verified": False,
        }

    # --- checksum: stored field + the full body [0x200, expected)
    if (_range_covered(runs, *CHECKSUM_FIELD)
            and _range_covered(runs, BODY_START, expected_size)):
        body = _slice(runs, BODY_START, expected_size)
        stored = int.from_bytes(_slice(runs, *CHECKSUM_FIELD), "big")
        import array
        import sys
        trimmed = body[:-1] if len(body) % 2 else body
        words = array.array("H")
        words.frombytes(trimmed)
        if sys.byteorder == "little":
            words.byteswap()
        computed = sum(words) & 0xFFFF
        checksum_section = {
            "status": STATUS_VALID,
            "reason": None,
            "stored_checksum": stored,
            "computed_checksum": computed,
            "checksum_valid": stored == computed,
        }
    else:
        checksum_section = {
            "status": STATUS_WITHHELD,
            "reason": "Genesis checksum requires the stored field at "
                      "0x18E and the full body [0x200, expected_size); "
                      "part of that range was not received",
            "stored_checksum": None,
            "computed_checksum": None,
            "checksum_valid": None,
        }

    # --- exact identification: a partial hash identifies nothing
    if complete_coverage:
        ident_section = {
            "status": STATUS_VALID,
            "reason": None,
            "value": {"match": "sha256", "sha256": artifact["sha256"]},
        }
    else:
        ident_section = {
            "status": STATUS_WITHHELD,
            "reason": "coverage is incomplete; the hash of the "
                      "received bytes is an artifact hash only and "
                      "identifies nothing",
            "value": None,
        }

    sections = {
        "header": header_section,
        "bit_activity": bit_section,
        "aliasing": alias_section,
        "checksum": checksum_section,
        "exact_identification": ident_section,
    }
    return {
        "artifact": artifact,
        "coverage_fraction": coverage,
        "sections": sections,
        # Convenience mirrors: header / exact_identification expose
        # their VALUE (None when withheld); the other sections are
        # the section dicts themselves.
        "header": header_value,
        "bit_activity": bit_section,
        "aliasing": alias_section,
        "checksum": checksum_section,
        "exact_identification": ident_section["value"],
        "withheld_analyses": [name for name, s in sections.items()
                              if s["status"] == STATUS_WITHHELD],
        "provisional_analyses": [name for name, s in sections.items()
                                 if s["status"] == STATUS_PROVISIONAL],
    }


# ------------------------------------------------------- promotion guard

def to_json(result):
    """Serialize a partial analysis. ``complete`` stays False."""
    return json.dumps(result, sort_keys=True)


def from_json(text):
    """Inverse of :func:`to_json`. Refuses any record claiming to be
    complete, and always returns the artifact with complete False."""
    result = json.loads(text)
    artifact = result.get("artifact") or {}
    if artifact.get("complete"):
        raise PartialArtifactError(
            "a serialized partial artifact claims complete=True; "
            "partials are never promoted")
    artifact["complete"] = False
    result["artifact"] = artifact
    return result


def assert_complete(result):
    """Guard: raise PartialArtifactError unless the given artifact /
    analysis is a genuinely complete artifact. Partial analyses are
    always refused."""
    artifact = result.get("artifact", result) if isinstance(
        result, dict) else {}
    if not artifact.get("complete"):
        raise PartialArtifactError(
            "partial artifact (termination_reason=%r, %s of %s bytes "
            "received) must not be treated as complete"
            % (artifact.get("termination_reason"),
               artifact.get("received_size"),
               artifact.get("expected_size")))
    return True


def validate_partial(result):
    """Check a partial analysis's internal truthfulness invariants:
    complete is False, ranges and counts agree, no section uses a
    status outside the fixed vocabulary, and withheld sections carry
    no claimed result."""
    artifact = result["artifact"]
    if artifact["complete"]:
        return False
    total = sum(end - start for start, end in artifact["received_ranges"])
    if total != artifact["received_size"]:
        return False
    missing = sum(end - start for start, end in artifact["missing_ranges"])
    if total + missing != artifact["expected_size"]:
        return False
    for section in result["sections"].values():
        if section["status"] not in STATUSES:
            return False
    if result["sections"]["aliasing"]["status"] == STATUS_WITHHELD:
        if result["sections"]["aliasing"]["bits"]:
            return False
    return True
