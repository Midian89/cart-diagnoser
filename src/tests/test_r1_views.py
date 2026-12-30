"""Round 1, item 2 gates: the board-independent LOGICAL fault view
and Batman's route-evidence differentiation.

Machine-readable inspection of both view models: Red Zone's logical
view is non-empty with exactly the 8 affected data lines and the 5
aliased address bits and ZERO physical claims (no pin numbers, no
finger numbers, no routes, no geometry anywhere in it); Batman's
established map keeps its cluster intact while carrying route
evidence status differentiated from pin/finger mapping status; the
exported artifacts (report text, map primitives) agree with the
view models.
"""

import json
import re
from pathlib import Path

import pytest

from cartdiag import cli, maprender, report, service
from cartdiag.viewmodels import MapViewModel

ROOT = Path(__file__).resolve().parents[2]
DUMPS = ROOT / "reference-dumps"
DAT = ROOT / "data" / "dat" / "Sega - Mega Drive - Genesis.dat"

FORBIDDEN_KEYS = {"pin_number", "finger_label", "geometry",
                  "route_edges", "pins", "faulty_pins", "pin"}


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    db = tmp_path_factory.mktemp("r1views") / "t.db"
    c = cli.ensure_db(db)
    cli.populate_catalogue(c)
    return c


@pytest.fixture(scope="module")
def redzone(conn):
    data = (DUMPS / "RedZone.md").read_bytes()
    return service.diagnose_dump(conn, data, file_name="RedZone.md",
                                 dumps_dir=DUMPS, rig_id="views-rig")


@pytest.fixture(scope="module")
def batman(conn):
    data = (DUMPS / "BatmanSG.md").read_bytes()
    return service.diagnose_dump(conn, data, file_name="BatmanSG.md",
                                 dumps_dir=DUMPS, rig_id="views-rig")


def _walk_keys(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from _walk_keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk_keys(v)


def test_redzone_logical_view_exact_and_physical_free(redzone):
    lv = redzone["report"]["logical_view"]
    assert lv is not None
    assert lv["kind"] == "logical_fault_view"
    assert lv["not_a_board_map"] is True
    # Exactly the 8 data lines + 5 address bits.
    assert [e["line"] for e in lv["data_lanes"]] == [
        "D%d" % i for i in range(8, 16)]
    assert all(e["finding"] == "constant_zero"
               for e in lv["data_lanes"])
    assert all(e["status"] == "observed" for e in lv["data_lanes"])
    assert [e["bit"] for e in lv["address_bits"]] == [9, 10, 18, 19, 20]
    assert lv["aliasing"]["mask_hex"] == "0x1C0600"
    assert lv["aliasing"]["unique_bytes"] == 65536
    # Observed vs derived kept distinct and both present.
    assert lv["observed"] and lv["derived"]
    # Explicit physical status.
    ps = lv["physical_status"]
    assert ps["board_established"] is False
    assert ps["pin_numbers"] == ps["finger_numbers"] == "unknown"
    assert ps["routes"] == "unknown"
    # ZERO physical claims: no pin/finger/route/geometry keys
    # anywhere in the view, and no physical identifiers in its
    # text (no pin numbers, none of the library board's finger
    # labels for the fault nets, no board identity).
    assert not (set(_walk_keys(lv)) & FORBIDDEN_KEYS)
    blob = json.dumps(lv)
    assert not re.search(r"pin\s*\d", blob, re.I)
    # Unambiguous finger labels of the library board's fault nets
    # (B-face labels and A-labels beyond this view's address range;
    # A9-A20 in the view are address-bit labels, a different domain).
    for finger in ("A28", "A25", "B22", "B23", "B24", "B25"):
        assert finger not in blob
    assert "171-5703" not in blob


def test_redzone_map_renders_logical_view_without_geometry(redzone):
    vm = MapViewModel.from_service(redzone["map_view_model"])
    assert vm.geometry is None
    assert vm.logical_view is not None
    prims = maprender.render(vm)
    tags = [t for p in prims for t in p.get("tags", ())]
    assert "logical_title" in tags
    assert not any(t.startswith("pin") for t in tags)
    lane_tags = {t for t in tags if t.startswith("lane_D")}
    assert lane_tags == {"lane_D%d" % i for i in range(16)}
    texts = " ".join(p.get("text", "") for p in prims)
    assert "LOGICAL FAULT VIEW" in texts
    assert "NOT ESTABLISHED" in texts
    assert "171-5703" not in texts


def test_redzone_report_text_agrees_with_logical_view(redzone):
    text = report.render_text(redzone["report"])
    assert "LOGICAL FAULT VIEW" in text
    assert "D8 (constant zero)" in text and "D15 (constant zero)" in text
    assert "A9, A10, A18, A19, A20" in text
    assert "65,536" in text or "65536" in text


def test_batman_map_route_status_differentiated(batman):
    vm = batman["map_view_model"]
    assert vm["geometry"] is not None
    nets = vm["geometry"]["nets"]
    # Pin/finger mapping status is carried apart from route status.
    assert nets["D4"]["join_status"] == "document_derived"
    assert nets["D4"]["route_statuses"] == ["photo_inferred"]
    assert nets["D4"]["via_statuses"] == []
    assert nets["D12"]["join_status"] == "document_derived"
    assert nets["D12"]["via_statuses"] == ["unverified"]
    # Cluster intact.
    assert sorted(vm["faulty_pins"]) == [
        22, 23, 24, 25, 26, 27, 28, 29, 32, 34, 35]
    # Renderer: route badges differentiate the two evidence classes.
    mvm = MapViewModel.from_service(vm)
    prims = maprender.render(mvm)
    badges = [p for p in prims if "route_badge" in p.get("tags", ())]
    assert len(badges) == 11
    classes = {}
    for p in badges:
        pin_tag = [t for t in p["tags"] if t.startswith("pin_")][0]
        cls = [t for t in p["tags"]
               if t.startswith("route_") and t != "route_badge"][0]
        classes[int(pin_tag[4:])] = cls
    assert classes[22] == "route_inferred"    # D4: photo-inferred route
    assert classes[23] == "route_unverified"  # D12: unverified via
    fills = {p["fill"] for p in badges}
    assert len(fills) >= 2
    texts = " ".join(p.get("text", "") for p in prims)
    assert "document-derived" in texts  # the legend separates the two


@pytest.mark.skipif(not DAT.exists(), reason="No-Intro DAT not present")
def test_clean_dump_has_no_logical_view(conn):
    data = (DUMPS / "Sonic2SG.md").read_bytes()
    result = service.diagnose_dump(conn, data, file_name="Sonic2SG.md",
                                   dumps_dir=DUMPS, rig_id="views-rig")
    # Sonic is a clean control: no fault view, no claims, valid sum.
    assert result["report"]["logical_view"] is None
    assert result["report"]["header"]["checksum_valid"] is True
