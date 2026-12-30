"""Live-map renderer (V2 spec 7; Round 2 viewport/model refactor).

Pure function from a typed MapViewModel to a list of draw
primitives the Canvas adapter executes. The renderer REQUIRES a
MapViewModel produced by the application service; it cannot be fed
a hand-built dict, and it renders geometry only when the view model
carries established geometry -- candidate boards have no geometry
in the view model at all, so candidate pinouts can never reach the
live map.

Round 2: all board geometry comes from the SHARED diagram model
(diagram.py) -- the same model the schematic SVG exporter consumes
-- and all placement goes through the viewport layer
(viewport.py): content is measured with real text metrics, fitted
to the viewport with margins, and every placed item is contained
in the viewport at fit. Callers may pass a ViewTransform (zoom /
pan / reset are pure transforms built by viewport), a Selection
(pin/net highlight, resolved through the model) and an
EvidenceFilter (emphasis only -- never a status change).

Theme (BuyBot spirit, dark): background #1a1a1a, panel #2d2d2d,
text #e0e0e0, fault #ff4444, inferred #ffaa00, confirmed #44ff44,
unresolved #888888. Status colours carry evidence semantics.
"""

from . import diagram, viewport
from .viewmodels import MapViewModel

THEME = {
    "bg": "#1a1a1a",
    "panel": "#2d2d2d",
    "text": "#e0e0e0",
    "fault": "#ff4444",
    "inferred": "#ffaa00",
    "confirmed": "#44ff44",
    "unresolved": "#888888",
    "line": "#555555",
}

ROLE_COLORS = {
    "verified": THEME["confirmed"],
    "fault": THEME["fault"],
    "inferred": THEME["inferred"],
    "unverified": THEME["unresolved"],
    "normal": THEME["text"],
}

# Route evidence class -> badge role (kept from Round 1: the badge
# under a faulty pin encodes the ROUTE evidence class of its net,
# separate from the pin/finger join).
_BADGE_ROLE = {"unverified": "unverified", "photo_inferred": "inferred",
               "continuity_verified": "verified",
               "electrically_verified": "verified",
               "document_derived": "verified"}


def _rgb_hex(c):
    return "#%02x%02x%02x" % c


def model_for(vm):
    """The shared diagram model for this view model, or None."""
    return diagram.model_for_view_model(vm)


def render(vm, width=760, height=520, transform=None, selection=None,
           evidence_filter=None, metrics=None):
    """MapViewModel -> [primitive dicts]. Each primitive:
    {kind: rect|line|text|oval, coords, fill/outline, text, tags}.

    With no transform, the scene is fitted to (width, height) and
    every primitive is contained in the viewport. Passing a
    transform (from viewport.zoom/pan/reset over the fit) draws in
    that view instead; selection and evidence_filter only change
    emphasis/tags, never geometry or statuses."""
    if not isinstance(vm, MapViewModel):
        raise TypeError(
            "the live map renders only MapViewModel objects "
            "produced by the application service (got %s)"
            % type(vm).__name__)
    metrics = metrics or viewport.default_metrics()
    prims = [{"kind": "rect", "coords": (0, 0, width, height),
              "fill": THEME["bg"], "outline": "", "tags": ("bg",)}]
    if vm.state == "no_cartridge":
        prims.append(_text(width / 2, height / 2,
                           "No cartridge yet -- use 'Diagnose a "
                           "dump' (left panel) to analyse a dump "
                           "file", "unresolved"))
        return prims
    if vm.state == "reader_connected":
        prims.append(_text(width / 2, height / 2,
                           "Reader connected -- insert a cartridge "
                           "or open a dump", "normal"))
        return prims
    if vm.geometry is None and vm.logical_view is not None:
        return prims + _render_logical(vm.logical_view, width, height,
                                       metrics)
    if vm.geometry is None:
        # Placeholder states: edge-connector outline + blank board
        # rectangle + family label. NO ROM package, pin numbers,
        # routes or clusters -- by construction.
        prims.append({"kind": "rect",
                      "coords": (60, 60, width - 60, height - 120),
                      "fill": THEME["panel"], "outline": THEME["line"],
                      "tags": ("placeholder_board",)})
        prims.append({"kind": "line",
                      "coords": (60, height - 120, width - 60,
                                 height - 120),
                      "fill": THEME["line"],
                      "tags": ("placeholder_edge",)})
        label = vm.placeholder_label or (
            "%s -- BOARD PENDING" % (vm.family_label or ""))
        prims.append(_text(width / 2, height / 2 - 10, label,
                           "unresolved", tags=("placeholder_label",)))
        if vm.state in ("dump_available", "identification_candidates"):
            prims.append(_text(
                width / 2, height / 2 + 16,
                "Dump acquired -- logical findings are in the "
                "findings panel; nothing is mapped to pins until "
                "the board is established.", "normal",
                tags=("placeholder_note",)))
        return prims

    model = diagram.model_for_view_model(vm)
    if model is None:
        raise ValueError("view model carries geometry but the "
                         "shared diagram model is empty")
    items = _compact_scene(_model_scene(model, vm, selection,
                                        evidence_filter), metrics)
    _t, placed = viewport.layout_scene(
        items, width, height, metrics=metrics, transform=transform)
    prims.extend(_placed_prims(placed))
    return prims


def fit_transform_for(vm, width, height, metrics=None):
    """The fit-to-view transform render() would use -- the base
    for zoom/pan/reset interactions in the GUI."""
    metrics = metrics or viewport.default_metrics()
    if getattr(vm, "geometry", None):
        model = diagram.model_for_view_model(vm)
        items = _compact_scene(_model_scene(model, vm, None, None),
                               metrics)
    elif getattr(vm, "logical_view", None):
        items = _logical_scene(vm.logical_view)
    else:
        return viewport.ViewTransform()
    cb = viewport.content_bbox(items, metrics)
    return viewport.fit_transform(cb, width, height)


def _compact_scene(items, metrics):
    """Embedded-view vertical compaction (Round 3, item 8).

    The schematic design space carries a header band that is empty
    in the embedded scene (nothing draws between the title block
    and the pin lanes), which letterboxed the map with black space
    in landscape viewports. This compresses EMPTY vertical bands
    taller than 110 design units down to 48: every item keeps its
    exact relative geometry within its block, the shared diagram
    model and the SVG exporter are untouched, and only the size of
    an empty gap changes. Returns a new item list."""
    if not items:
        return items
    boxes = [viewport._design_bbox(it, metrics) for it in items]
    intervals = sorted((b[1], b[3]) for b in boxes)
    gaps = []  # (gap_start, gap_end, shift)
    cov_end = None
    for y0, y1 in intervals:
        if cov_end is not None and y0 - cov_end > 110:
            gaps.append((cov_end, y0, (y0 - cov_end) - 48))
        cov_end = y1 if cov_end is None else max(cov_end, y1)
    if not gaps:
        return items

    def shift_for(y):
        return sum(s for (_a, b, s) in gaps if y >= b - 1e-9)

    out = []
    for it, bb in zip(items, boxes):
        shift = shift_for(bb[1])
        if not shift:
            out.append(it)
            continue
        c = it.coords
        if it.kind == "text":
            coords = (c[0], c[1] - shift)
        elif it.kind == "line":
            coords = tuple(v - shift if i % 2 else v
                           for i, v in enumerate(c))
        else:
            coords = (c[0], c[1] - shift, c[2], c[3] - shift)
        out.append(viewport.SceneItem(
            id=it.id, kind=it.kind, coords=coords, text=it.text,
            size=it.size, bold=it.bold, anchor=it.anchor,
            min_screen_size=it.min_screen_size, tags=it.tags,
            target_id=it.target_id, payload=it.payload))
    return out


def _model_scene(model, vm, selection, evidence_filter):
    """SceneItems for the established-board map, ALL geometry from
    the shared model: package outline, pin endpoints + numbers,
    faulty route polylines, route-evidence badges, title, legend."""
    hi = viewport.highlight_ids(model, selection)
    ef = evidence_filter or viewport.EvidenceFilter()
    items = []

    def emphasis(obj):
        return ef.emphasis_for(obj)

    for comp in model.components:
        if emphasis(comp) == "hidden":
            continue
        tags = ("board", comp.id)
        if comp.id in hi:
            tags += ("selected",)
        items.append(viewport.SceneItem(
            id=comp.id, kind="rect", coords=comp.outline,
            tags=tags, target_id=comp.id,
            payload={"fill": THEME["panel"], "outline": THEME["line"]}))

    for route in model.routes:
        if emphasis(route) == "hidden":
            continue
        flat = tuple(c for pt in route.points for c in pt)
        tags = ("route", "pin_%d" % route.pin_number,
                "route_%s" % route.evidence_status)
        if route.id in hi:
            tags += ("selected",)
        if emphasis(route) == "dimmed":
            tags += ("dimmed",)
        # Evidence distinction must work WITHOUT colour alone
        # (Round 3, item 8): unverified via paths are DOTTED,
        # photo-inferred routes are solid mid-weight, verified /
        # document-derived routes are solid heavy. Badges (below)
        # carry the same classes a second way.
        cls = route.evidence_status
        if route.dashed or cls == "unverified":
            dash, width = (2, 4), 2
        elif cls == "photo_inferred":
            dash, width = None, 2
        else:
            dash, width = None, 3
        if route.id in hi:
            width += 1
        items.append(viewport.SceneItem(
            id=route.id, kind="line", coords=flat, tags=tags,
            target_id=route.id,
            payload={"fill": _rgb_hex(route.color or (200, 200, 200)),
                     "dash": dash, "width": width}))

    badge_role = {}
    for route in model.routes:
        badge_role[route.pin_number] = _BADGE_ROLE.get(
            route.evidence_status, "unverified")

    for pin in model.pins:
        if emphasis(pin) == "hidden":
            continue
        role = "fault" if pin.faulty else "normal"
        color = ROLE_COLORS[role]
        tags = ("pin", "pin_%d" % pin.pin_number)
        if pin.id in hi:
            tags += ("selected",)
        if emphasis(pin) == "dimmed":
            tags += ("dimmed",)
        r = 7 if pin.id in hi else 5
        items.append(viewport.SceneItem(
            id=pin.id, kind="oval",
            coords=(pin.marker_x - r, pin.marker_y - r,
                    pin.marker_x + r, pin.marker_y + r),
            tags=tags, target_id=pin.id,
            payload={"fill": color, "outline": color}))
        items.append(viewport.SceneItem(
            id="label_pin_%d" % pin.pin_number, kind="text",
            coords=(pin.label_x, pin.label_y),
            text=str(pin.pin_number), size=21,
            min_screen_size=viewport.PIN_NUMBER_MIN_PX,
            tags=("pin_label", "pin_%d" % pin.pin_number)
            + (("selected",) if pin.id in hi else ()),
            target_id=pin.id, payload={"fill": THEME["text"]}))
        items.append(viewport.SceneItem(
            id="label_sig_%d" % pin.pin_number, kind="text",
            coords=(pin.signal_label_x, pin.signal_label_y),
            text=pin.signal_name, size=18, min_screen_size=9,
            tags=("pin_signal", "pin_%d" % pin.pin_number),
            target_id=pin.id, payload={"fill": THEME["text"]}))
        if pin.pin_number in badge_role:
            cls = badge_role[pin.pin_number]
            badge_tags = ("route_badge", "pin_%d" % pin.pin_number,
                          "route_%s" % cls)
            by = pin.marker_y + (14 if pin.package_side == "top"
                                 else -14)
            items.append(viewport.SceneItem(
                id="badge_pin_%d" % pin.pin_number, kind="rect",
                coords=(pin.marker_x - 6, by - 3,
                        pin.marker_x + 6, by + 3),
                tags=badge_tags, target_id="route_pin_%d"
                % pin.pin_number,
                payload={"fill": ROLE_COLORS[
                    {"inferred": "inferred", "unverified": "unverified",
                     "verified": "verified"}[cls]],
                    "outline": ""}))

    if model.slot_count:
        strip_y0, strip_y1 = diagram.STRIP_Y0, diagram.STRIP_Y1
        mid = (strip_y0 + strip_y1) / 2
        items.append(viewport.SceneItem(
            id="edge_strip", kind="rect",
            coords=(60, strip_y0, diagram.W - 60, strip_y1),
            tags=("edge_strip",),
            payload={"fill": THEME["panel"],
                     "outline": THEME["line"]}))
        items.append(viewport.SceneItem(
            id="edge_strip_mid", kind="line",
            coords=(60, mid, diagram.W - 60, mid),
            tags=("edge_strip",), payload={"fill": THEME["line"]}))
        dead_fingers = {}
        for route in model.routes:
            if route.finger_id:
                dead_fingers[route.finger_id] = route
        for f in model.fingers:
            route = dead_fingers.get(f.id)
            yc = (strip_y0 + mid) / 2 if f.face == "B" \
                else (mid + strip_y1) / 2
            ftags = ("finger", f.id)
            if f.id in hi:
                ftags += ("selected",)
            items.append(viewport.SceneItem(
                id="label_%s" % f.id, kind="text", coords=(f.x, yc),
                text=f.signal_name, size=15, tags=ftags,
                target_id=f.id,
                payload={"fill": _rgb_hex(route.color)
                         if route else THEME["unresolved"]}))
        for n in range(1, model.slot_count + 1):
            x = diagram.slot_x(n, model.slot_count)
            items.append(viewport.SceneItem(
                id="label_slot_%d" % n, kind="text",
                coords=(x, strip_y0 - 14), text=str(n), size=16,
                tags=("slot_label",),
                payload={"fill": THEME["text"]}))

    for lab in model.labels:
        if lab.role == "title":
            items.append(viewport.SceneItem(
                id=lab.id, kind="text", coords=(model.bounds[2] / 2,
                                                30),
                text=("%s -- %s" % (model.board_model_number,
                                    model.established_scope)),
                size=32, bold=True, tags=("board_title",),
                target_id=None,
                payload={"fill": THEME["confirmed"]}))
        elif lab.role == "legend":
            items.append(viewport.SceneItem(
                id=lab.id, kind="text",
                coords=(model.bounds[2] / 2, diagram.DIAGRAM_BOTTOM - 26),
                text=lab.text, size=19, tags=("evidence_legend",),
                payload={"fill": THEME["text"]}))
    return items


def _placed_prims(placed):
    prims = []
    for p in placed:
        it = p.item
        payload = it.payload or {}
        prim = {"kind": it.kind, "coords": p.screen_coords,
                "tags": it.tags}
        if it.kind == "text":
            prim["text"] = it.text
            prim["fill"] = payload.get("fill", THEME["text"])
            prim["size"] = p.effective_size
            if it.bold:
                prim["bold"] = True
        elif it.kind == "line":
            prim["fill"] = payload.get("fill", THEME["line"])
            if payload.get("dash"):
                prim["dash"] = payload["dash"]
            if payload.get("width"):
                prim["width"] = payload["width"]
        else:
            prim["fill"] = payload.get("fill", "")
            prim["outline"] = payload.get("outline", "")
        if it.target_id:
            prim["target_id"] = it.target_id
        prims.append(prim)
    return prims


# ---------------------------------------------------------- logical view

def _logical_scene(lv):
    """SceneItems for the board-independent logical fault view, in
    a 760x520 design space (the historical layout), measured and
    fitted by the viewport layer so long statements wrap instead
    of clipping. Lanes and address bits only: no pins, no fingers,
    no routes, no board outline."""
    W, H = 760, 520
    items = []

    def text(id_, x, y, s, size, role, tags, anchor="center",
             bold=False):
        items.append(viewport.SceneItem(
            id=id_, kind="text", coords=(x, y), text=s, size=size,
            bold=bold, anchor=anchor, tags=tags,
            payload={"fill": ROLE_COLORS[role]}))

    text("logical_title", W / 2, 34, lv["title"], 17, "inferred",
         ("logical_title",), bold=True)
    text("logical_physical_status", W / 2, 60,
         "Board NOT ESTABLISHED -- pin numbers, finger numbers and "
         "routes are unknown", 12, "unverified",
         ("logical_physical_status",))
    affected = {e["bit"]: e for e in lv.get("data_lanes", [])}
    text("logical_section", W / 2, 96, "Data lanes (observed)", 13,
         "normal", ("logical_section",))
    for row_i, base in enumerate((0, 8)):
        y = 128 + row_i * 52
        for i in range(8):
            bit = base + i
            x = 70 + (i + 0.5) * (W - 140) / 8
            entry = affected.get(bit)
            if entry is None:
                fill, tcol = THEME["panel"], THEME["unresolved"]
            elif entry["finding"].startswith("constant"):
                fill, tcol = THEME["fault"], "#ffffff"
            else:
                fill, tcol = THEME["inferred"], "#000000"
            items.append(viewport.SceneItem(
                id="lane_D%d" % bit, kind="rect",
                coords=(x - 24, y - 15, x + 24, y + 15),
                tags=("lane", "lane_D%d" % bit),
                payload={"fill": fill, "outline": THEME["line"]}))
            items.append(viewport.SceneItem(
                id="lane_label_D%d" % bit, kind="text", coords=(x, y),
                text="D%d" % bit, size=13,
                tags=("lane_label", "lane_D%d" % bit),
                payload={"fill": tcol}))
    y = 252
    metrics = viewport.DeterministicMetrics()
    if lv.get("address_bits"):
        bits = ", ".join(str(e["bit"]) for e in lv["address_bits"])
        text("logical_alias_bits", W / 2, y,
             "Address bits with exact aliasing (observed): %s" % bits,
             12, "normal", ("logical_alias_bits",))
        y += 24
        al = lv.get("aliasing") or {}
        text("logical_aliasing", W / 2, y,
             "Alias mask %s -- image holds %s unique bytes "
             "[claim grade: %s]" % (al.get("mask_hex"),
                                    al.get("unique_bytes"),
                                    al.get("claim_grade")),
             12, "normal", ("logical_aliasing",))
        y += 30
    for kind, role in (("observed", "normal"), ("derived", "inferred")):
        for stmt in lv.get(kind, []):
            prefix = "Observed: " if kind == "observed" else "Derived: "
            for line in viewport.wrap_text(
                    prefix + stmt, metrics, 11, W - 60):
                text("logical_text_%d" % len(items), W / 2, y, line,
                     11, role, ("logical_text",))
                y += 17
    return items


def _render_logical(lv, width, height, metrics=None):
    items = _logical_scene(lv)
    _t, placed = viewport.layout_scene(
        items, width, height, metrics=metrics or viewport.default_metrics())
    return _placed_prims(placed)


def _text(x, y, text, role, tags=("label",)):
    return {"kind": "text", "coords": (x, y), "text": text,
            "fill": ROLE_COLORS.get(role, THEME["text"]), "tags": tags}
