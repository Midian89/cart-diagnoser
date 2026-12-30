"""Round 2, scope item 2 gates: ONE shared diagram model.

The schematic SVG exporter and the live map renderer must both
derive from the same diagram model and agree on pin identities,
finger relationships, route polylines and evidence statuses.
Batman board 171-5703: 40 pins, 11 faulty pins, 7 photo-inferred
routes, 4 unverified via routes whose vias have NO location.
Red Zone (unresolved) produces NO geometry model at all.
"""

from pathlib import Path

import pytest

from cartdiag import cli, diagram, maprender, schematic, service
from cartdiag.viewmodels import MapViewModel

ROOT = Path(__file__).resolve().parents[2]
DUMPS = ROOT / "reference-dumps"
FAULTY = [22, 23, 24, 25, 26, 27, 28, 29, 32, 34, 35]
PHOTO = {22, 24, 26, 28, 32, 34, 35}
VIA = {23, 25, 27, 29}


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    db = tmp_path_factory.mktemp("r2model") / "t.db"
    c = cli.ensure_db(db)
    cli.populate_catalogue(c)
    return c


@pytest.fixture(scope="module")
def batman(conn):
    data = (DUMPS / "BatmanSG.md").read_bytes()
    return service.diagnose_dump(conn, data, file_name="BatmanSG.md",
                                 dumps_dir=DUMPS, rig_id="r2-rig")


@pytest.fixture(scope="module")
def redzone(conn):
    data = (DUMPS / "RedZone.md").read_bytes()
    return service.diagnose_dump(conn, data, file_name="RedZone.md",
                                 dumps_dir=DUMPS, rig_id="r2-rig")


@pytest.fixture(scope="module")
def board(conn):
    rev = schematic.revision_id_for_model(conn, "171-5703")
    return schematic.load_board_graph(conn, rev)


@pytest.fixture(scope="module")
def graph_model(board):
    return diagram.build_model_from_board_graph(board,
                                                faulty_pins=FAULTY)


@pytest.fixture(scope="module")
def vm_model(batman):
    vm = MapViewModel.from_service(batman["map_view_model"])
    return diagram.model_for_view_model(vm)


# ------------------------------------------------------------ model shape

def test_model_completeness(graph_model):
    m = graph_model
    assert m is not None
    assert len(m.components) == 1
    assert m.components[0].pin_count == 40
    assert m.components[0].outline == (diagram.ROM_X0, diagram.ROM_Y0,
                                       diagram.ROM_X1, diagram.ROM_Y1)
    assert len(m.pins) == 40
    assert sorted(p.pin_number for p in m.pins) == list(range(1, 41))
    assert len(m.fingers) == 64          # 32 slots x 2 faces
    assert m.slot_count == 32
    assert list(m.faulty_pins) == FAULTY
    assert len(m.routes) == 11
    # Stable, unique IDs for every object.
    ids = m.object_ids()
    assert len(ids) == len(set(ids))
    assert all(isinstance(i, str) and i for i in ids)
    # Every object carries an evidence status.
    for obj in m.objects():
        assert getattr(obj, "evidence_status", None)
    # Bounds cover the whole design.
    x0, y0, x1, y1 = m.bounds
    assert x0 <= 0 and y0 <= 0 and x1 >= diagram.W and \
        y1 >= diagram.STRIP_Y1


def test_model_pin_geometry_matches_v1_standard(graph_model):
    m = graph_model
    # Bottom row pins 1-20 left-to-right; top row pin 40 at left.
    p1, p20 = m.pin(1), m.pin(20)
    p40, p21 = m.pin(40), m.pin(21)
    assert p1.package_side == "bottom" and p1.x < p20.x
    assert p40.package_side == "top" and p40.x < p21.x
    assert p1.x == pytest.approx(diagram.ROM_X0 + 0.5 * (1160 / 20))
    assert p40.x == p1.x  # same leftmost column
    # Numbering: every pin has a number label and a signal label.
    labels = {lab.id: lab for lab in m.labels}
    for pn in range(1, 41):
        assert labels["label_pin_%d" % pn].text == str(pn)
        assert labels["label_pin_%d" % pn].target_id == "pin_%d" % pn
        assert labels["label_sig_%d" % pn].text == \
            m.pin(pn).signal_name


def test_model_routes_evidence_and_vias_unlocated(graph_model):
    m = graph_model
    classes = {r.pin_number: r.evidence_status for r in m.routes}
    assert {pn for pn, c in classes.items()
            if c == "photo_inferred"} == PHOTO
    assert {pn for pn, c in classes.items()
            if c == "unverified"} == VIA
    assert len(m.vias) == 4
    for v in m.vias:
        assert v.pin_number in VIA
        # The cross-back vias are NOT located: no position exists
        # in the model, so nothing can render them as verified
        # locations.
        assert v.x is None and v.y is None and v.located is False
        assert v.evidence_status == "unverified"
    for r in m.routes:
        assert r.dashed is (r.pin_number in VIA)
        assert bool(r.via_ids) is (r.pin_number in VIA)
        # A route polyline never passes through a via position:
        # its points are pin/lane/margin/slot points only.
        assert len(r.points) == 6


def test_model_finger_relationships(graph_model):
    m = graph_model
    # Pin 22 (D4) joins A28; pin 23 (D12) joins B25 (boarddata).
    assert m.pin(22).net_name == "D4"
    f = m.finger("A", 28)
    assert f is not None and f.pin_number == 22
    assert m.route_for_pin(22).finger_id == "finger_A28"
    assert m.route_for_pin(23).finger_id == "finger_B25"
    assert m.pin_for_net("D12").pin_number == 23


# ------------------------------------------------------- renderer agreement

def test_schematic_layout_derives_from_model(board, graph_model):
    layout = schematic.build_layout(board, faulty_pins=FAULTY)
    model = layout["diagram_model"]
    assert model is not None
    # Same pins, same joins, same evidence as the shared model.
    assert [q.pin_number for q in model.pins] == \
        [q.pin_number for q in graph_model.pins]
    assert layout["joins"] == graph_model.joins
    assert layout["faulty"] == list(graph_model.faulty_pins)
    for pn in FAULTY:
        prov = layout["provenance"][graph_model.net_for_pin(pn)]
        route = graph_model.route_for_pin(pn)
        assert prov["route_statuses"] == list(route.route_statuses)
        assert prov["join_status"] == \
            graph_model.pin(pn).evidence_status
    # The SVG draws the model's route polylines: dashed exactly
    # for the 4 via routes, and VIA UNRESOLVED is tagged.
    svg = schematic.render_svg(layout)
    assert svg.count('stroke-dasharray="8,6"') == 4
    assert "VIA UNRESOLVED" in svg


def test_map_and_schematic_agree(batman, board, graph_model, vm_model):
    """The live map (service geometry) and the schematic export
    (board graph) are two sources feeding the SAME model class;
    on Batman they must agree on identities, relationships and
    evidence statuses."""
    assert vm_model is not None
    assert sorted(p.pin_number for p in vm_model.pins) == \
        sorted(p.pin_number for p in graph_model.pins)
    assert [p.signal_name for p in sorted(
        vm_model.pins, key=lambda q: q.pin_number)] == \
        [p.signal_name for p in sorted(
            graph_model.pins, key=lambda q: q.pin_number)]
    assert list(vm_model.faulty_pins) == list(graph_model.faulty_pins)
    for pn in FAULTY:
        gr = graph_model.route_for_pin(pn)
        vr = vm_model.route_for_pin(pn)
        assert vr is not None and gr is not None
        assert vr.evidence_status == gr.evidence_status
        assert vr.finger_id == gr.finger_id
        assert vr.dashed == gr.dashed
        # Route polylines agree point-for-point except the final
        # slot-x: the service geometry carries no connector slot
        # count, so the map model pitches its strip from the
        # joined fingers it knows, while the board-graph model
        # uses the recorded 32 slots. Pin x, lane ys, margin x
        # and the finger RELATIONSHIP are identical.
        assert [pt[1] for pt in vr.points] == \
            [pt[1] for pt in gr.points]
        assert [pt[0] for pt in vr.points[:4]] == \
            [pt[0] for pt in gr.points[:4]]
        assert vr.points[-1][1] == gr.points[-1][1]
    # Pin endpoints identical geometry from both sources.
    for pn in range(1, 41):
        a, b = graph_model.pin(pn), vm_model.pin(pn)
        assert (a.x, a.y, a.marker_x, a.marker_y) == \
            (b.x, b.y, b.marker_x, b.marker_y)
        assert a.evidence_status == b.evidence_status


def test_map_render_consumes_the_model(batman, vm_model):
    vm = MapViewModel.from_service(batman["map_view_model"])
    prims = maprender.render(vm)
    # Every pin prim's target is a model object; route prims carry
    # the model's evidence status in their tags.
    targets = {p.get("target_id") for p in prims if p.get("target_id")}
    assert {"pin_%d" % pn for pn in range(1, 41)} <= targets
    route_prims = [p for p in prims if "route" in p.get("tags", ())]
    assert len(route_prims) == 11
    for p in route_prims:
        pn = int([t for t in p["tags"] if t.startswith("pin_")][0][4:])
        route = vm_model.route_for_pin(pn)
        assert "route_%s" % route.evidence_status in p["tags"]
        assert len(p["coords"]) == 2 * len(route.points)
    # Badges: 7 inferred + 4 unverified, as the model says.
    badges = [p for p in prims if "route_badge" in p.get("tags", ())]
    assert len(badges) == 11
    cls = {}
    for p in badges:
        pn = int([t for t in p["tags"] if t.startswith("pin_")][0][4:])
        cls[pn] = [t for t in p["tags"]
                   if t.startswith("route_") and t != "route_badge"][0]
    assert {pn for pn, c in cls.items()
            if c == "route_inferred"} == PHOTO
    assert {pn for pn, c in cls.items()
            if c == "route_unverified"} == VIA


# --------------------------------------------------------------- Red Zone

def test_redzone_has_no_diagram_model(redzone):
    vm = MapViewModel.from_service(redzone["map_view_model"])
    assert vm.geometry is None
    assert diagram.model_for_view_model(vm) is None
    assert diagram.model_for_view_model(redzone["map_view_model"]) \
        is None
    assert diagram.build_model_from_geometry(None) is None
    assert diagram.build_model_from_geometry({}) is None
    assert diagram.build_model_from_geometry({"pins": []}) is None


def test_partial_board_has_no_model(conn):
    from cartdiag import boardlib
    boardlib.import_partial_boards(conn)
    rev = schematic.revision_id_for_model(conn, "NUS-006")
    board = schematic.load_board_graph(conn, rev)
    assert diagram.build_model_from_board_graph(board) is None
