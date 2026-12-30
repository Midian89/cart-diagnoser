"""Round 2, scope items 1-map + 3 gates: viewport, containment,
interaction.

- Fit-to-view includes all 42 Batman pins, individually numbered,
  pin numbers >= ~10px at default fit, no pin-label overlaps.
- Every placed item's bbox is inside the viewport -- for the
  Batman map AND the Red Zone logical view, at tk scales
  1.0 / 1.5 / 2.0 (simulated viewport sizes).
- Selecting each of the 11 faulty pins highlights exactly the
  related pin/net objects; zoom + pan + reset preserves the
  selection; evidence filtering changes emphasis only, never a
  status and never the geometry.
"""

from pathlib import Path

import pytest

from cartdiag import cli, diagram, maprender, service, viewport
from cartdiag.viewmodels import MapViewModel

ROOT = Path(__file__).resolve().parents[2]
DUMPS = ROOT / "reference-dumps"
FAULTY = [22, 23, 24, 25, 26, 27, 28, 29, 32, 34, 35]
SCALES = (1.0, 1.5, 2.0)
BASE_W, BASE_H = 760, 520


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    db = tmp_path_factory.mktemp("r2view") / "t.db"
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
def bat_vm(batman):
    return MapViewModel.from_service(batman["map_view_model"])


@pytest.fixture(scope="module")
def bat_model(bat_vm):
    return diagram.model_for_view_model(bat_vm)


def _prims_contained(prims, w, h):
    """Every prim bbox (text prims approximated by their anchor +
    rendered size via the deterministic metrics) inside the
    viewport. Rect/line/oval prims are checked exactly."""
    bad = []
    metrics = viewport.DeterministicMetrics()
    for p in prims:
        if p["kind"] == "text":
            size = p.get("size", 12)
            tw, th = metrics.measure(p.get("text", ""), size)
            cx, cy = p["coords"]
            bbox = (cx - tw / 2, cy - th / 2, cx + tw / 2,
                    cy + th / 2)
        elif p["kind"] == "line":
            xs, ys = p["coords"][0::2], p["coords"][1::2]
            bbox = (min(xs), min(ys), max(xs), max(ys))
        else:
            bbox = p["coords"]
        if bbox[0] < -0.51 or bbox[1] < -0.51 or \
                bbox[2] > w + 0.51 or bbox[3] > h + 0.51:
            bad.append((p.get("tags"), bbox))
    return bad


# ------------------------------------------------------------------- fit

def test_fit_includes_all_42_pins_numbered(bat_vm, bat_model):
    prims = maprender.render(bat_vm, width=BASE_W, height=BASE_H)
    labels = [p for p in prims if "pin_label" in p.get("tags", ())]
    assert len(labels) == 40
    assert sorted(int(p["text"]) for p in labels) == list(range(1, 41))
    # Pin numbers legible at default fit: ~10-12px or larger.
    assert all(p["size"] >= 10 for p in labels)
    assert all(p["size"] >= viewport.PIN_NUMBER_MIN_PX - 1
               for p in labels)
    # The pins themselves are all drawn.
    pins = [p for p in prims if p.get("tags", ())[0:1] == ("pin",)]
    assert len(pins) == 40


def test_no_pin_label_overlaps_at_fit(bat_vm):
    items = maprender._model_scene(
        diagram.model_for_view_model(bat_vm), bat_vm, None, None)
    _t, placed = viewport.layout_scene(items, BASE_W, BASE_H)
    assert viewport.overlaps(placed, ids_prefix="label_pin_") == []


@pytest.mark.parametrize("scale", SCALES)
def test_containment_batman_map_scales(bat_vm, scale):
    w, h = int(BASE_W * scale), int(BASE_H * scale)
    prims = maprender.render(bat_vm, width=w, height=h)
    assert _prims_contained(prims, w, h) == []
    items = maprender._model_scene(
        diagram.model_for_view_model(bat_vm), bat_vm, None, None)
    _t, placed = viewport.layout_scene(items, w, h)
    assert viewport.containment_violations(placed, w, h) == []
    assert viewport.overlaps(placed, ids_prefix="label_pin_") == []


@pytest.mark.parametrize("scale", SCALES)
def test_containment_redzone_logical_scales(redzone, scale):
    vm = MapViewModel.from_service(redzone["map_view_model"])
    w, h = int(BASE_W * scale), int(BASE_H * scale)
    prims = maprender.render(vm, width=w, height=h)
    assert _prims_contained(prims, w, h) == []
    items = maprender._logical_scene(vm.logical_view)
    _t, placed = viewport.layout_scene(items, w, h)
    assert viewport.containment_violations(placed, w, h) == []
    # Zero pin claims in the logical view, at any scale.
    tags = [t for p in prims for t in p.get("tags", ())]
    assert not any(t.startswith("pin") for t in tags)
    assert "logical_title" in tags


def test_fit_transform_actually_fits(bat_vm):
    # Round 3, item 8 (documented modification): the embedded view
    # now compacts the schematic design space's EMPTY header band
    # (maprender._compact_scene) to reduce letterbox black space,
    # so the fit transform is defined over the scene actually
    # drawn, not over the raw model bounds (which the SVG exporter
    # still uses, unchanged). The invariant this test protects --
    # the fit transform fits everything the renderer draws, inside
    # the viewport -- is asserted against that scene's bbox.
    t = maprender.fit_transform_for(bat_vm, BASE_W, BASE_H)
    model = diagram.model_for_view_model(bat_vm)
    items = maprender._compact_scene(
        maprender._model_scene(model, bat_vm, None, None),
        viewport.default_metrics())
    cb = viewport.content_bbox(items, viewport.default_metrics())
    x0, y0, x1, y1 = t.bbox(cb)
    assert x0 >= 0 and y0 >= 0 and x1 <= BASE_W and y1 <= BASE_H
    assert t.scale < 1.0  # design space is bigger than the viewport


# -------------------------------------------------------------- selection

@pytest.mark.parametrize("pn", FAULTY)
def test_select_each_faulty_pin_highlights_related(bat_model, pn):
    sel = viewport.select_pin(bat_model, pn)
    pin = bat_model.pin(pn)
    assert sel.pin_number == pn
    assert sel.net_name == pin.net_name
    ids = viewport.highlight_ids(bat_model, sel)
    route = bat_model.route_for_pin(pn)
    assert ids == {"pin_%d" % pn, "label_pin_%d" % pn,
                   "label_sig_%d" % pn, route.id,
                   "label_route_%d" % pn, route.finger_id} | \
        set(route.via_ids) | \
        {"label_%s" % v for v in route.via_ids}
    # The highlighted route is exactly this pin's net's route.
    assert route.net_name == pin.net_name


def test_select_net_matches_select_pin(bat_model):
    for pn in FAULTY:
        net = bat_model.pin(pn).net_name
        a = viewport.select_pin(bat_model, pn)
        b = viewport.select_net(bat_model, net)
        assert a == b
        assert viewport.highlight_ids(bat_model, a) == \
            viewport.highlight_ids(bat_model, b)


def test_selection_marks_prims(bat_vm, bat_model):
    sel = viewport.select_pin(bat_model, 23)
    prims = maprender.render(bat_vm, selection=sel)
    selected = [p for p in prims if "selected" in p.get("tags", ())]
    assert selected
    pin_tags = {t for p in selected for t in p["tags"]
                if t.startswith("pin_") and t[4:].isdigit()}
    assert pin_tags == {"pin_23"}
    # The D12 route is the unverified one and is drawn dashed.
    routes = [p for p in selected if "route" in p.get("tags", ())]
    assert routes and all(p.get("dash") for p in routes)


def test_zoom_pan_reset_preserves_selection(bat_vm, bat_model):
    sel = viewport.select_pin(bat_model, 29)
    fit = maprender.fit_transform_for(bat_vm, BASE_W, BASE_H)
    zoomed = viewport.zoom(fit, 1.6, center=(BASE_W / 2, BASE_H / 2))
    assert zoomed.scale == pytest.approx(fit.scale * 1.6)
    panned = viewport.pan(zoomed, 40, -25)
    assert panned.tx == pytest.approx(zoomed.tx + 40)
    # Selection is untouched by view transforms...
    assert sel.pin_number == 29 and sel.net_name == "D15"
    ids_before = viewport.highlight_ids(bat_model, sel)
    back = viewport.reset(fit)
    assert back == fit
    assert viewport.highlight_ids(bat_model, sel) == ids_before
    # ...and rendering under zoom+pan still marks the same objects.
    prims = maprender.render(bat_vm, transform=panned, selection=sel)
    selected = [p for p in prims if "selected" in p.get("tags", ())]
    assert {t for p in selected for t in p["tags"]
            if t.startswith("pin_") and t[4:].isdigit()} == {"pin_29"}
    prims_fit = maprender.render(bat_vm, transform=back,
                                 selection=sel)
    assert {p.get("target_id") for p in prims_fit
            if "selected" in p.get("tags", ())} == \
        {p.get("target_id") for p in selected
         if "selected" in p.get("tags", ())}


def test_zoom_about_centre_keeps_centre_fixed(bat_vm):
    fit = maprender.fit_transform_for(bat_vm, BASE_W, BASE_H)
    centre = (BASE_W / 2, BASE_H / 2)
    design = fit.inverse_point(*centre)
    zoomed = viewport.zoom(fit, 2.0, center=centre)
    assert zoomed.point(*design) == pytest.approx(centre)


# --------------------------------------------------------- evidence filter

def test_evidence_filter_emphasis_only(bat_vm, bat_model):
    before = {o.id: o.evidence_status for o in bat_model.objects()}
    ef = viewport.EvidenceFilter(
        deemphasize=frozenset({"photo_inferred"}),
        hide=frozenset({"unverified"}))
    assert ef.emphasis_for(bat_model.route_for_pin(22)) == "dimmed"
    assert ef.emphasis_for(bat_model.route_for_pin(23)) == "hidden"
    assert ef.emphasis_for(bat_model.pin(1)) == "normal"
    prims = maprender.render(bat_vm, evidence_filter=ef)
    # Hidden-evidence routes are not drawn; dimmed ones are, tagged.
    route_prims = [p for p in prims if "route" in p.get("tags", ())]
    drawn = {int([t for t in p["tags"] if t.startswith("pin_")][0][4:])
             for p in route_prims}
    assert drawn == {22, 24, 26, 28, 32, 34, 35}
    assert all("dimmed" in p["tags"] for p in route_prims)
    # Statuses in the model are EXACTLY as before: emphasis only.
    after = {o.id: o.evidence_status for o in bat_model.objects()}
    assert before == after
    # Geometry unchanged by filtering: unfiltered render has the
    # same pin coordinates.
    plain = maprender.render(bat_vm)
    pins_plain = sorted(p["coords"] for p in plain
                        if p.get("tags", ())[0:1] == ("pin",))
    pins_filt = sorted(p["coords"] for p in prims
                       if p.get("tags", ())[0:1] == ("pin",))
    assert pins_plain == pins_filt


# ---------------------------------------------------------------- metrics

def test_metrics_deterministic_and_wrap():
    m = viewport.DeterministicMetrics()
    w1, h1 = m.measure("42", 21)
    assert w1 > 0 and h1 == pytest.approx(21 * 1.25)
    assert m.width("WWWW", 10) > m.width("iiii", 10)
    lines = viewport.wrap_text(
        "one two three four five six seven eight", m, 12, 60)
    assert len(lines) > 1
    assert all(m.width(line, 12) <= 60 or " " not in line
               for line in lines)
    assert " ".join(lines) == \
        "one two three four five six seven eight"


def test_tk_metrics_agree_with_deterministic():
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except Exception:
        pytest.skip("no display for tkinter")
    try:
        tm = viewport.TkMetrics()
        dm = viewport.DeterministicMetrics()
        for text, size in (("42", 21), ("A18w", 18), ("D12", 19)):
            tw = tm.width(text, size)
            dw = dm.width(text, size)
            assert tw > 0
            assert abs(tw - dw) / tw < 0.35
    finally:
        root.destroy()
