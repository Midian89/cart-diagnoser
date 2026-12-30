"""Round 1, Item 5: dump-mutation regression harness.

Deterministic mutations over the reference dumps (Batman + Red Zone,
with Sonic 2 as the clean base). The engine must derive each planted
signature exactly -- and must NOT derive signatures that were not
planted. Originals stay byte-identical throughout.
"""

import hashlib
import json
from pathlib import Path

import pytest

from cartdiag import engine, mutations, report

ROOT = Path(__file__).resolve().parents[2]
DUMPS = ROOT / "reference-dumps"
FIXTURES = ROOT / "fixtures-mutations"

REDZONE_SHA256 = ("97be04c3e64b1e3e6f62fa889f3a2e907b42cc5b75b713f7e48ae"
                  "45c91dba476")


def _sha(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture(scope="module")
def sonic():
    return (DUMPS / "Sonic2SG.md").read_bytes()


@pytest.fixture(scope="module")
def batman():
    return (DUMPS / "BatmanSG.md").read_bytes()


@pytest.fixture(scope="module")
def redzone():
    return (DUMPS / "RedZone.md").read_bytes()


@pytest.fixture(scope="module")
def original_hashes():
    return {p.name: _sha(p.read_bytes())
            for p in (DUMPS / "BatmanSG.md", DUMPS / "RedZone.md",
                      DUMPS / "Sonic2SG.md")}


# ------------------------------------------------------------- records

def test_record_shape_and_parent_immutability(sonic):
    before = bytes(sonic)
    rec = mutations.single_bit_corruption(sonic, 42, bit=3)
    assert rec["parent_sha256"] == _sha(before)
    assert rec["result_sha256"] == _sha(rec["data"])
    assert rec["recipe"] == {"kind": "single_bit_corruption",
                             "offset": 42, "bit": 3}
    assert sonic == before  # builder worked on a copy


# ------------------------------------------------------ stuck-at-one

@pytest.mark.parametrize("line", [3, 9])
def test_stuck_at_one_exactly_that_line(sonic, line):
    rec = mutations.stuck_at_one_data_line(sonic, line)
    a = engine.analyze_dump(rec["data"])
    assert a["constant_one_data_bits"] == ["D%d" % line]
    assert "D%d" % line not in a["constant_zero_data_bits"]
    assert a["constant_zero_data_bits"] == []


# --------------------------------------------------- single-bit flip

def test_single_bit_corruption_no_stuck_no_alias(sonic):
    rec = mutations.single_bit_corruption(sonic, 500_000, bit=0)
    a = engine.analyze_dump(rec["data"])
    assert a["constant_zero_data_bits"] == []
    assert a["constant_one_data_bits"] == []
    assert a["constant_zero_byte_bits"] == []
    assert a["constant_one_byte_bits"] == []
    assert a["alias"]["bits"] == []
    cmp_result = engine.compare_reads(sonic, rec["data"])
    assert cmp_result["differing_bytes"] == 1
    assert cmp_result["differing_offsets"] == [500_000]


# ------------------------------------------- alternating windows

def test_alternating_window_regional_not_global(sonic):
    rec = mutations.alternating_window_corruption(
        sonic, 4096, {"mask": 0x08, "value": 0x00})
    assert rec["recipe"]["pattern_kind"] == "synthetic_pattern"
    a = engine.analyze_dump(rec["data"])
    # no GLOBAL constant bits anywhere
    assert a["constant_zero_byte_bits"] == []
    assert a["constant_one_byte_bits"] == []
    assert a["constant_zero_data_bits"] == []
    assert a["constant_one_data_bits"] == []
    # windowed stats flag byte bit 3 as regionally constant
    byte_bits = {r["bit"]: r for r in a["windowed"]["byte_bits"]}
    assert byte_bits[3]["regionally_constant"] is True
    assert byte_bits[3]["constant_everywhere"] is False
    assert 0 < byte_bits[3]["windows_constant_zero"] < \
        byte_bits[3]["windows"]
    # the recipe is a synthetic pattern: the analysis contains no
    # validated 'intermittent' class of any kind
    assert "intermittent" not in json.dumps(a)


# ------------------------------------------------------ alias injection

def test_alias_injection_detected_only_where_created(sonic):
    rec = mutations.alias_injection(sonic, 19)
    a = engine.analyze_dump(rec["data"])
    assert a["alias"]["bits"] == [19]
    assert a["alias"]["verified"] is True
    assert a["alias"]["mask"] == 1 << 19


def test_alias_injection_on_redzone_adds_exactly_that_bit(redzone):
    rec = mutations.alias_injection(redzone, 9)
    bits, mask, verified = engine.alias_byte_bits(rec["data"])
    # Red Zone's own bits [9, 10, 18, 19, 20] plus nothing new beyond
    # the planted set: bit 9 was already invariant, injection is exact
    assert set(bits) == {9, 10, 18, 19, 20}
    assert verified is True


# ------------------------------------------------------------ truncate

def test_truncate_sonic(sonic):
    rec = mutations.truncate(sonic, 100_000)
    assert len(rec["data"]) == 100_000
    a = engine.analyze_dump(rec["data"])
    assert a["size_power_of_two"] is False
    assert a["alias"]["bits"] == []


# --------------------------------------------------- metadata corruption

def test_metadata_checksum_corruption_is_not_physical_damage(sonic):
    rec = mutations.metadata_corruption(sonic, "checksum")
    # only the two stored-checksum bytes changed
    cmp_result = engine.compare_reads(sonic, rec["data"])
    assert cmp_result["differing_bytes"] == 2
    assert cmp_result["differing_offsets"] == [0x18E, 0x18F]
    a = engine.analyze_dump(rec["data"])
    assert a["header"]["checksum_valid"] is False
    assert a["constant_zero_data_bits"] == []
    assert a["constant_one_data_bits"] == []
    assert a["constant_zero_byte_bits"] == []
    assert a["constant_one_byte_bits"] == []
    assert a["alias"]["bits"] == []
    # metadata validity is not physical integrity: verdict stays clean
    rep = report.build_report(a)
    assert rep["verdict"].startswith(
        "Dump is clean: no stuck bits, no address aliasing.")
    assert "Header checksum INVALID." in rep["verdict"]


def test_metadata_title_corruption_preserves_body(sonic):
    rec = mutations.metadata_corruption(sonic, "domestic_title")
    cmp_result = engine.compare_reads(sonic, rec["data"])
    assert cmp_result["differing_bytes"] == 1
    assert cmp_result["differing_offsets"] == [0x120]
    a = engine.analyze_dump(rec["data"])
    assert a["header"]["checksum_valid"] is True  # body untouched
    assert a["alias"]["bits"] == []


# ------------------------------------------------------------- fixtures

def test_build_fixtures_manifest_verifies(tmp_path):
    manifest = mutations.build_fixtures(tmp_path)
    assert mutations.verify_manifest(tmp_path) is True
    parents = {e["parent"] for e in manifest["fixtures"].values()}
    assert parents == {"Sonic2SG.md", "BatmanSG.md", "RedZone.md"}
    for name, entry in manifest["fixtures"].items():
        raw = (tmp_path / entry["file"]).read_bytes()
        assert _sha(raw) == entry["result_sha256"], name
        assert len(raw) == entry["size_bytes"], name
        parent = (DUMPS / entry["parent"]).read_bytes()
        assert _sha(parent) == entry["parent_sha256"], name
    # the alternating-window entry is labelled a synthetic pattern,
    # never an intermittent fault
    alt = manifest["fixtures"]["sonic_alternating_window"]
    assert alt["recipe"]["pattern_kind"] == "synthetic_pattern"
    assert "intermittent" not in json.dumps(manifest)


def test_build_fixtures_deterministic(tmp_path):
    dir_a = tmp_path / "a"
    dir_b = tmp_path / "b"
    manifest_a = mutations.build_fixtures(dir_a)
    manifest_b = mutations.build_fixtures(dir_b)
    assert manifest_a == manifest_b
    assert (dir_a / "manifest.json").read_bytes() == \
        (dir_b / "manifest.json").read_bytes()
    for entry in manifest_a["fixtures"].values():
        assert (dir_a / entry["file"]).read_bytes() == \
            (dir_b / entry["file"]).read_bytes()


def test_committed_fixtures_manifest_verifies():
    """The fixtures-mutations/ directory committed with this round."""
    assert FIXTURES.is_dir()
    assert mutations.verify_manifest(FIXTURES) is True


def test_originals_byte_identical_after_harness(tmp_path, original_hashes,
                                                sonic, batman, redzone):
    mutations.build_fixtures(tmp_path)
    for data in (sonic, batman, redzone):
        mutations.single_bit_corruption(data, 7)
        mutations.truncate(data, 1000)
    after = {p.name: _sha(p.read_bytes())
             for p in (DUMPS / "BatmanSG.md", DUMPS / "RedZone.md",
                       DUMPS / "Sonic2SG.md")}
    assert after == original_hashes
    assert after["RedZone.md"] == REDZONE_SHA256
    assert len(batman) == 524_288
    assert len(redzone) == 2_097_152
    assert len(sonic) == 1_048_576
