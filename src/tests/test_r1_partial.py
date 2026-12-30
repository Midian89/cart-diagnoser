"""Round 1, Item 4: partial-artifact truthfulness.

A partial artifact must never be padded, never promoted, and never
state a whole-image fact from partial coverage. Section statuses use
exactly: valid_for_received_ranges / provisional_incomplete_coverage /
withheld_insufficient_data.
"""

import hashlib
import json
from pathlib import Path

import pytest

from cartdiag import engine, partial
from cartdiag.partial import (
    STATUS_PROVISIONAL, STATUS_VALID, STATUS_WITHHELD,
    PartialArtifactError, analyze_partial, assert_complete, from_json,
    normalize_segments, to_json, validate_partial)

ROOT = Path(__file__).resolve().parents[2]
DUMPS = ROOT / "reference-dumps"

VOCAB = {STATUS_VALID, STATUS_PROVISIONAL, STATUS_WITHHELD}


@pytest.fixture(scope="module")
def sonic():
    return (DUMPS / "Sonic2SG.md").read_bytes()


@pytest.fixture(scope="module")
def redzone():
    return (DUMPS / "RedZone.md").read_bytes()


# ------------------------------------------------------- normalization

def test_overlapping_agreeing_segments_merge_without_double_count():
    segs = [(0, b"abcdefgh"), (4, b"efghijkl"), (20, b"zz")]
    runs = normalize_segments(segs, 64)
    assert runs == [(0, b"abcdefghijkl"), (20, b"zz")]
    result = analyze_partial(segs, 64)
    art = result["artifact"]
    assert art["received_size"] == 14  # unique bytes only
    assert art["received_ranges"] == [[0, 12], [20, 22]]
    assert art["missing_ranges"] == [[12, 20], [22, 64]]
    expect = hashlib.sha256(b"abcdefghijkl" + b"zz").hexdigest()
    assert art["sha256"] == expect


def test_adjacent_segments_merge():
    runs = normalize_segments([(8, b"ij"), (0, b"abcd"), (4, b"efgh")], 16)
    assert runs == [(0, b"abcdefghij")]


def test_overlapping_disagreement_raises():
    with pytest.raises(ValueError):
        normalize_segments([(0, b"abcd"), (2, b"XY")], 16)
    # the same bytes re-read identically are fine
    assert normalize_segments([(0, b"abcd"), (2, b"cd")], 16) == \
        [(0, b"abcd")]


def test_segment_out_of_bounds_raises():
    with pytest.raises(ValueError):
        normalize_segments([(8, b"toolong!")], 12)
    with pytest.raises(ValueError):
        normalize_segments([(-1, b"x")], 12)


def test_no_zero_padding_anywhere(sonic):
    n = 100_000
    result = analyze_partial([(0, sonic[:n])], len(sonic))
    art = result["artifact"]
    assert art["received_size"] == n
    assert art["sha256"] == hashlib.sha256(sonic[:n]).hexdigest()
    assert art["missing_ranges"] == [[n, len(sonic)]]
    assert art["complete"] is False
    assert validate_partial(result) is True


# ------------------------------------------------------------ sections

def test_all_section_statuses_use_the_fixed_vocabulary(sonic):
    result = analyze_partial([(0, sonic[:1000])], len(sonic))
    assert set(result["sections"]) == {
        "header", "bit_activity", "aliasing", "checksum",
        "exact_identification"}
    for section in result["sections"].values():
        assert section["status"] in VOCAB


def test_header_withheld_when_header_range_incomplete(sonic):
    # data starts at 0x200: the header range was never received
    result = analyze_partial([(0x200, sonic[0x200:0x200 + 4096])],
                             len(sonic))
    assert result["header"] is None
    sec = result["sections"]["header"]
    assert sec["status"] == STATUS_WITHHELD
    assert sec["value"] is None and sec["reason"]
    assert "header" in result["withheld_analyses"]


def test_header_parsed_only_when_fully_received(sonic):
    result = analyze_partial([(0, sonic[:0x200])], len(sonic),
                             termination_reason="unplug")
    sec = result["sections"]["header"]
    assert sec["status"] == STATUS_VALID
    header = result["header"]
    assert header is not None
    full = engine.genesis_header(sonic)
    assert header["domestic_title"] == full["domestic_title"]
    assert header["system_name"] == full["system_name"]
    # checksum fields are NOT computed over an absent body
    assert header["checksum_valid"] is None
    assert header["computed_checksum"] is None
    assert result["artifact"]["termination_reason"] == "unplug"
    # ...and the checksum section itself is withheld
    assert result["sections"]["checksum"]["status"] == STATUS_WITHHELD


def test_bit_activity_is_provisional_and_scoped_to_received(sonic):
    n = 262_144
    result = analyze_partial([(0, sonic[:n])], len(sonic))
    sec = result["sections"]["bit_activity"]
    assert sec["status"] == STATUS_PROVISIONAL
    assert "bit_activity" in result["provisional_analyses"]
    assert sec["coverage_fraction"] == pytest.approx(n / len(sonic))
    assert sec["scope"] == "received_ranges_only"
    for row in sec["byte_bits"] + sec["word_bits"]:
        assert row["samples"] > 0
        assert row["coverage_fraction"] == pytest.approx(n / len(sonic))
        assert row["scope"] == "received_ranges_only"


def test_bit_activity_never_fabricates_transitions_across_a_gap():
    # Two runs: 00 00 ...gap... FF FF. Within-run transitions are 0;
    # a fabricated cross-gap transition would report >= 1.
    result = analyze_partial([(0, b"\x00\x00"), (4, b"\xff\xff")], 8)
    sec = result["sections"]["bit_activity"]
    byte0 = {r["bit"]: r for r in sec["byte_bits"]}[0]
    assert byte0["samples"] == 4
    assert byte0["ones"] == 2
    assert byte0["transitions"] == 0


def test_redzone_partial_constant_bits_are_provisional(redzone):
    result = analyze_partial([(0, redzone[:524_288])], len(redzone))
    sec = result["sections"]["bit_activity"]
    # D8-D15 read constant zero over the received ranges...
    assert sec["constant_zero_data_bits"] == [
        "D%d" % b for b in range(8, 16)]
    # ...but the finding is labelled provisional, never a whole-image
    # fact, and every row carries its sample count + coverage.
    assert sec["status"] == STATUS_PROVISIONAL
    word = {r["bit"]: r for r in sec["word_bits"]}
    for bit in range(8, 16):
        assert word[bit]["class"] == "constant_zero"
        assert word[bit]["samples"] == 262_144
        assert word[bit]["coverage_fraction"] == pytest.approx(0.25)


def test_aliasing_withheld_on_redzone_prefix_negative(redzone):
    """CRITICAL NEGATIVE: Red Zone's first 512 KiB is still rich in
    repeated data -- the prefix ALONE passes a naive invariance test
    (alias bits are detectable in it). The partial analysis must
    still refuse the exhaustive alias claim."""
    prefix = redzone[:524_288]
    naive_bits, _, naive_verified = engine.alias_byte_bits(prefix)
    assert naive_bits and naive_verified is True  # the trap is real

    result = analyze_partial([(0, prefix)], len(redzone))
    sec = result["sections"]["aliasing"]
    assert sec["status"] == STATUS_WITHHELD
    assert sec["bits"] == []
    assert sec["verified"] is False
    assert sec["reason"]
    assert "aliasing" in result["withheld_analyses"]
    assert result["exact_identification"] is None
    assert "exact_identification" in result["withheld_analyses"]
    assert "checksum" in result["withheld_analyses"]


def test_checksum_runs_when_stored_field_and_full_body_received(sonic):
    # Header bytes other than the stored field are missing, yet the
    # checksum's actual inputs (stored field + full body) are present.
    segs = [(0x18E, sonic[0x18E:0x190]), (0x200, sonic[0x200:])]
    result = analyze_partial(segs, len(sonic))
    sec = result["sections"]["checksum"]
    assert sec["status"] == STATUS_VALID
    assert sec["checksum_valid"] is True
    assert sec["stored_checksum"] == 0xD951
    # header as a whole is still withheld: its range is incomplete
    assert result["sections"]["header"]["status"] == STATUS_WITHHELD


def test_checksum_withheld_when_body_truncated(sonic):
    result = analyze_partial([(0, sonic[:600_000])], len(sonic))
    sec = result["sections"]["checksum"]
    assert sec["status"] == STATUS_WITHHELD
    assert sec["checksum_valid"] is None


def test_exact_identification_withheld_for_partial_hash(sonic):
    result = analyze_partial([(0, sonic[:999])], len(sonic))
    sec = result["sections"]["exact_identification"]
    assert sec["status"] == STATUS_WITHHELD
    assert sec["value"] is None
    # the artifact hash exists but is NOT Sonic's hash / identity
    assert result["artifact"]["sha256"] != \
        hashlib.sha256(sonic).hexdigest()


def test_full_coverage_sections_become_valid_but_artifact_stays_partial(
        sonic):
    result = analyze_partial([(0, sonic)], len(sonic))
    assert result["sections"]["aliasing"]["status"] == STATUS_VALID
    assert result["sections"]["aliasing"]["bits"] == []
    assert result["sections"]["checksum"]["checksum_valid"] is True
    assert result["sections"]["exact_identification"]["status"] == \
        STATUS_VALID
    # even at full coverage, a partial artifact is never promoted
    assert result["artifact"]["complete"] is False
    with pytest.raises(PartialArtifactError):
        assert_complete(result)


# ------------------------------------------------------ never promoted

def test_json_round_trip_keeps_complete_false(sonic):
    result = analyze_partial([(0, sonic[:4096])], len(sonic),
                             termination_reason="unplug")
    restored = from_json(to_json(result))
    assert restored["artifact"]["complete"] is False
    assert restored["artifact"]["sha256"] == result["artifact"]["sha256"]
    assert validate_partial(restored) is True
    # serialized form itself carries complete: false
    assert json.loads(to_json(result))["artifact"]["complete"] is False


def test_json_claiming_complete_is_refused(sonic):
    result = analyze_partial([(0, sonic[:4096])], len(sonic))
    forged = json.loads(to_json(result))
    forged["artifact"]["complete"] = True
    with pytest.raises(PartialArtifactError):
        from_json(json.dumps(forged))


def test_assert_complete_refuses_every_partial(sonic):
    result = analyze_partial([(0, sonic[:4096])], len(sonic))
    with pytest.raises(PartialArtifactError):
        assert_complete(result)
    with pytest.raises(PartialArtifactError):
        assert_complete(result["artifact"])
    # a genuinely complete artifact record passes the guard
    assert assert_complete({"complete": True}) is True
