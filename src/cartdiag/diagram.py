"""Shared diagram model (Round 2, scope item 2).

ONE geometry/evidence model for a board map, consumed by BOTH
renderers:

- the embedded GUI map renderer (maprender.py), and
- the schematic SVG exporter (schematic.py).

Neither renderer invents geometry: pin endpoints, package outline,
finger positions, route polylines, lanes and label placements are
all computed HERE, once, from the board record (the schematic
board-graph dict from schematic.load_board_graph, or the service
map view model's geometry dict). Every object carries a stable ID
and an evidence status taken from the board record -- renderers
may change emphasis, never the status and never the geometry.

Geometry follows the V1 legibility standard
(~/workspace/retroblaster/batman/make_schematic.py): a 1760-wide
design space, ROM body x 300..1460 / y 640..880, pins 1-20 on the
bottom row left-to-right, pins 21-40 on the top row with pin 40 at
the left end, edge strip of 32 slots below, harness lanes routing
faulty nets around the right margin to their fingers.

Via rule (G8): a via whose location is not recorded is a ViaNode
with x/y = None and located=False. It has NO position in the
model, so no renderer can draw it as a located point; routes that
cross one are dashed and carry evidence status 'unverified'.

Red Zone rule: an unresolved board produces NO model.
model_for_view_model() returns None whenever the view model has
no established geometry, and build_model_from_geometry() refuses
empty pin sets -- the logical view (logicalview.py) is the only
surface for unresolved boards.
"""

from dataclasses import dataclass, field

# ---- design space (V1 legibility standard) ---------------------------
W = 1760
MARGIN_X = 1696
ROM_X0, ROM_X1 = 300, 1460
ROM_Y0, ROM_Y1 = 640, 880
STRIP_Y0 = ROM_Y1 + 540          # 1420
STRIP_Y1 = STRIP_Y0 + 270        # 1690
HEADER_BOTTOM = 250              # title/legend block ends above lanes
DIAGRAM_BOTTOM = STRIP_Y1 + 90   # strip + under-strip tags

PALETTE = [
    (230, 25, 75), (245, 130, 48), (190, 160, 0), (60, 180, 75),
    (0, 160, 170), (70, 130, 230), (145, 30, 180), (220, 40, 200),
    (130, 90, 20), (0, 110, 60), (165, 0, 60), (90, 90, 200),
]

# Evidence classes a route can carry, strongest last. 'unverified'
# is what a route gets when it crosses an unlocated via.
ROUTE_CLASSES = ("unverified", "photo_inferred", "document_derived",
                 "continuity_verified", "electrically_verified")


def route_class(route_statuses, via_statuses):
    """Collapse a net's route/via evidence into ONE class for the
    route object. An unverified via caps the class at 'unverified'
    no matter how strong the rest of the route evidence is."""
    if "unverified" in (via_statuses or []):
        return "unverified"
    statuses = list(route_statuses or [])
    if "photo_inferred" in statuses:
        return "photo_inferred"
    for s in ("electrically_verified", "continuity_verified",
              "document_derived"):
        if s in statuses:
            return s
    return statuses[0] if statuses else "unknown"


# ---------------------------------------------------------------- model

@dataclass
class Component:
    id: str
    part_number: str
    pin_count: int
    outline: tuple            # (x0, y0, x1, y1) package body
    evidence_status: str = "document_derived"


@dataclass
class PinEndpoint:
    id: str                   # "pin_23"
    pin_number: int
    signal_name: str
    package_side: str         # "top" | "bottom"
    position: int             # 1-based index from the left end of its row
    x: float                  # endpoint centre, design space
    y: float                  # package-edge y (stub root)
    marker_x: float           # stub tip / dot centre
    marker_y: float
    label_x: float            # pin-number label centre
    label_y: float
    signal_label_x: float
    signal_label_y: float
    evidence_status: str = "document_derived"   # the pin/finger JOIN status
    faulty: bool = False
    net_name: str | None = None
    color: tuple | None = None                  # faulty-net colour


@dataclass
class Finger:
    id: str                   # "finger_B25"
    slot: int
    face: str                 # "A" (back) | "B" (front)
    signal_name: str
    x: float                  # slot centre
    evidence_status: str = "document_derived"
    pin_number: int | None = None               # joined pin, if any

    @property
    def label(self):
        return "%s%d" % (self.face, self.slot)


@dataclass
class RouteSegment:
    id: str                   # "route_pin_23"
    net_name: str | None
    pin_number: int
    points: tuple             # polyline, design space
    evidence_status: str      # collapsed route class (route_class)
    route_statuses: tuple = ()
    via_statuses: tuple = ()
    via_ids: tuple = ()       # ViaNode ids this route crosses
    dashed: bool = False      # True iff it crosses an unlocated via
    color: tuple | None = None
    finger_id: str | None = None


@dataclass
class ViaNode:
    id: str                   # "via_pin_24"
    net_name: str | None
    pin_number: int
    evidence_status: str = "unverified"
    x: float | None = None    # None: location NOT recorded (G8)
    y: float | None = None

    @property
    def located(self):
        return self.x is not None and self.y is not None


@dataclass
class Label:
    id: str
    text: str
    x: float
    y: float
    size: int = 21
    role: str = "normal"      # title|subtitle|legend|pin_number|...
    anchor: str = "middle"    # middle|start|end (design-space anchor)
    target_id: str | None = None   # object this label belongs to
    bold: bool = False
    rotate: int | None = None
    evidence_status: str = "document_derived"


@dataclass
class DiagramModel:
    board_model_number: str = ""
    board_name: str = ""
    platform_name: str = ""
    revision_label: str = ""
    established_scope: str = ""
    components: list = field(default_factory=list)
    pins: list = field(default_factory=list)          # PinEndpoint
    fingers: list = field(default_factory=list)       # Finger
    routes: list = field(default_factory=list)        # RouteSegment
    vias: list = field(default_factory=list)          # ViaNode
    labels: list = field(default_factory=list)        # Label
    joins: dict = field(default_factory=dict)         # pin -> join dict
    faulty_pins: tuple = ()
    slot_count: int = 0
    bounds: tuple = (0, 0, W, DIAGRAM_BOTTOM)         # design-space bbox

    # -- lookups --------------------------------------------------------
    def pin(self, pin_number):
        for p in self.pins:
            if p.pin_number == pin_number:
                return p
        return None

    def route_for_pin(self, pin_number):
        for r in self.routes:
            if r.pin_number == pin_number:
                return r
        return None

    def finger(self, face, slot):
        for f in self.fingers:
            if f.face == face and f.slot == slot:
                return f
        return None

    def net_for_pin(self, pin_number):
        p = self.pin(pin_number)
        return p.net_name if p else None

    def pin_for_net(self, net_name):
        for p in self.pins:
            if p.net_name == net_name:
                return p
        return None

    def objects(self):
        """Every model object, for evidence/status audits."""
        return (list(self.components) + list(self.pins)
                + list(self.fingers) + list(self.routes)
                + list(self.vias) + list(self.labels))

    def object_ids(self):
        return [o.id for o in self.objects()]


# ------------------------------------------------------------- geometry

def _row_layout(pins):
    """Split pin dicts into (top, bottom) rows sorted by position,
    and the x for each pin number. Position semantics come from the
    board record (boarddata.pin_position): position 1 is the LEFT
    end of the row on both rows."""
    by_side = {}
    for p in pins:
        by_side.setdefault(p.get("package_side") or "bottom",
                           []).append(p)
    top = sorted(by_side.get("top", []),
                 key=lambda p: (p.get("position") or p["pin_number"]))
    bottom = sorted(by_side.get("bottom", []),
                    key=lambda p: (p.get("position") or p["pin_number"]))
    rows_n = max(len(top), len(bottom), 1)
    pitch = (ROM_X1 - ROM_X0) / rows_n
    xs = {}
    for row in (top, bottom):
        for p in row:
            pos = p.get("position") or 1
            xs[p["pin_number"]] = ROM_X0 + (pos - 0.5) * pitch
    return top, bottom, xs, pitch


def slot_x(n, slot_count):
    return 60 + (n - 0.5) * ((W - 120) / max(slot_count, 1))


def _route_points(pin, join, xs, lanes):
    """The harness polyline for one faulty pin: pin stub tip ->
    its side lane -> right margin -> slot lane -> finger. Points
    come from the shared lane assignment; a via on the route adds
    NO point (its location is not recorded)."""
    x0 = xs[pin["pin_number"]]
    xs_slot = slot_x(join["slot"], lanes["slot_count"])
    above, below_rom, slot_lane = (lanes["above"], lanes["below_rom"],
                                   lanes["slot_lane"])
    pn = pin["pin_number"]
    if pin.get("package_side") == "top":
        return ((x0, ROM_Y0 - 44), (x0, above[pn]),
                (MARGIN_X, above[pn]), (MARGIN_X, slot_lane[pn]),
                (xs_slot, slot_lane[pn]), (xs_slot, STRIP_Y0 - 46))
    return ((x0, ROM_Y1 + 44), (x0, below_rom[pn]),
            (MARGIN_X, below_rom[pn]), (MARGIN_X, slot_lane[pn]),
            (xs_slot, slot_lane[pn]), (xs_slot, STRIP_Y0 - 46))


def _lanes(faulty, top, bottom, joins, xs):
    """Harness lane assignment (V1 standard): top-row faulty pins
    get lanes above the ROM ordered left-to-right; every faulty pin
    gets a slot lane ordered by descending slot number."""
    faulty_top = [p for p in top if p["pin_number"] in faulty]
    faulty_bottom = [p for p in bottom if p["pin_number"] in faulty]
    above = {p["pin_number"]: 250 + i * 27
             for i, p in enumerate(
                 sorted(faulty_top, key=lambda p: xs[p["pin_number"]]))}
    below_rom = {p["pin_number"]: ROM_Y1 + 70 + i * 27
                 for i, p in enumerate(
                     sorted(faulty_bottom,
                            key=lambda p: xs[p["pin_number"]]))}
    slot_lane = {}
    ordered = sorted(
        (pn for pn in faulty
         if joins.get(pn) and not joins[pn].get("no_connect")),
        key=lambda pn: -joins[pn].get("slot", 0))
    for i, pn in enumerate(ordered):
        slot_lane[pn] = (ROM_Y1 + 200 + i * 27) if pn in below_rom \
            else (950 + i * 27)
    return {"above": above, "below_rom": below_rom,
            "slot_lane": slot_lane}


# -------------------------------------------------------------- builders

def _assemble(*, board_model_number, board_name, platform_name,
              revision_label, established_scope, component_part,
              pin_dicts, joins, fingers_by_key, slot_count,
              net_by_pin, route_info_by_pin, faulty_pins, title,
              subtitle_lines, legend_lines):
    """Shared assembly. route_info_by_pin: pin -> (route_statuses,
    via_statuses, via_present). fingers_by_key: (slot, face) ->
    signal_name."""
    faulty = sorted(set(faulty_pins))
    colors = {p: PALETTE[i % len(PALETTE)]
              for i, p in enumerate(faulty)}
    top, bottom, xs, _pitch = _row_layout(pin_dicts)
    lanes = _lanes(set(faulty), top, bottom, joins, xs)
    lanes["slot_count"] = slot_count

    model = DiagramModel(
        board_model_number=board_model_number,
        board_name=board_name, platform_name=platform_name,
        revision_label=revision_label,
        established_scope=established_scope,
        joins=dict(joins), faulty_pins=tuple(faulty),
        slot_count=slot_count)

    if component_part:
        model.components.append(Component(
            id="component_0", part_number=component_part,
            pin_count=len(pin_dicts),
            outline=(ROM_X0, ROM_Y0, ROM_X1, ROM_Y1)))
        model.labels.append(Label(
            id="label_component_name", text=component_part,
            x=ROM_X0 + 26, y=ROM_Y0 + 128, size=34, role="component",
            anchor="start", bold=True, target_id="component_0"))
        model.labels.append(Label(
            id="label_component_note",
            text="notch / pin-1 end at LEFT (verify on your cart)",
            x=ROM_X0 + 26, y=ROM_Y0 + 176, size=24, role="component",
            anchor="start", target_id="component_0"))

    for p in pin_dicts:
        pn = p["pin_number"]
        side = p.get("package_side") or "bottom"
        x = xs[pn]
        join = joins.get(pn) or {}
        if side == "top":
            y, my = ROM_Y0, ROM_Y0 - 50
            ly, sly = ROM_Y0 - 66, ROM_Y0 - 96
        else:
            y, my = ROM_Y1, ROM_Y1 + 50
            ly, sly = ROM_Y1 + 74, ROM_Y1 + 104
        model.pins.append(PinEndpoint(
            id="pin_%d" % pn, pin_number=pn,
            signal_name=p.get("signal_name", ""),
            package_side=side,
            position=p.get("position") or 0,
            x=x, y=y, marker_x=x, marker_y=my,
            label_x=x, label_y=ly, signal_label_x=x,
            signal_label_y=sly,
            evidence_status=join.get("status") or "document_derived",
            faulty=pn in colors, net_name=net_by_pin.get(pn),
            color=colors.get(pn)))
        model.labels.append(Label(
            id="label_pin_%d" % pn, text=str(pn), x=x, y=ly, size=21,
            role="pin_number", target_id="pin_%d" % pn))
        model.labels.append(Label(
            id="label_sig_%d" % pn, text=p.get("signal_name", ""),
            x=x, y=sly, size=18, role="pin_signal",
            target_id="pin_%d" % pn))

    pin_by_number = {p.pin_number: p for p in model.pins}
    for (slot, face), sig in sorted(fingers_by_key.items()):
        joined_pin = None
        for pn, j in joins.items():
            if j.get("slot") == slot and j.get("face") == face:
                joined_pin = pn
                break
        model.fingers.append(Finger(
            id="finger_%s%d" % (face, slot), slot=slot, face=face,
            signal_name=sig, x=slot_x(slot, slot_count),
            pin_number=joined_pin))

    for pn in faulty:
        join = joins.get(pn)
        if not join or join.get("no_connect"):
            continue
        r_statuses, v_statuses, via_present = route_info_by_pin.get(
            pn, ((), (), False))
        cls = route_class(r_statuses, v_statuses)
        via_ids = ()
        if via_present:
            vid = "via_pin_%d" % pn
            model.vias.append(ViaNode(
                id=vid, net_name=net_by_pin.get(pn), pin_number=pn,
                evidence_status=("unverified" if "unverified"
                                 in v_statuses else
                                 (v_statuses[0] if v_statuses
                                  else "unverified"))))
            via_ids = (vid,)
            model.labels.append(Label(
                id="label_via_%d" % pn, text="VIA UNRESOLVED",
                x=slot_x(join["slot"], slot_count),
                y=STRIP_Y1 + 64, size=17, role="via_tag",
                target_id=vid))
        pin_dict = next(p for p in pin_dicts
                        if p["pin_number"] == pn)
        model.routes.append(RouteSegment(
            id="route_pin_%d" % pn, net_name=net_by_pin.get(pn),
            pin_number=pn,
            points=_route_points(pin_dict, join, xs, lanes),
            evidence_status=cls, route_statuses=tuple(r_statuses),
            via_statuses=tuple(v_statuses), via_ids=via_ids,
            dashed=bool(via_ids), color=colors.get(pn),
            finger_id="finger_%s%d" % (join["face"], join["slot"])))
        model.labels.append(Label(
            id="label_route_%d" % pn, text="pin %d" % pn,
            x=slot_x(join["slot"], slot_count), y=STRIP_Y1 + 40,
            size=17, role="route_tag", target_id="route_pin_%d" % pn))

    # Header / legend labels (structured, left-aligned block).
    model.labels.append(Label(
        id="label_title", text=title, x=60, y=74, size=40,
        role="title", anchor="start", bold=True))
    for i, s in enumerate(subtitle_lines):
        model.labels.append(Label(
            id="label_subtitle_%d" % i, text=s, x=60, y=116 + i * 34,
            size=24, role="subtitle", anchor="start"))
    for i, s in enumerate(legend_lines):
        model.labels.append(Label(
            id="label_legend_%d" % i, text=s, x=60,
            y=218 + i * 30, size=21, role="legend", anchor="start"))
    if slot_count:
        model.labels.append(Label(
            id="label_strip_title",
            text=("EDGE CONNECTOR - %d slots, count from the left "
                  "(component side up)" % slot_count),
            x=60, y=STRIP_Y0 - 96, size=24, role="strip_title",
            anchor="start"))
        model.labels.append(Label(
            id="label_strip_note",
            text=("upper half of each slot = FRONT face (B contact) "
                  "- lower half = BACK face (A contact)"),
            x=60, y=STRIP_Y0 - 62, size=21, role="strip_note",
            anchor="start"))
    if top:
        model.labels.append(Label(
            id="label_top_row", text="TOP ROW", x=60, y=ROM_Y0 - 30,
            size=24, role="row_tag", anchor="start"))
    if bottom:
        model.labels.append(Label(
            id="label_bottom_row", text="BOTTOM ROW", x=60,
            y=ROM_Y1 + 190, size=24, role="row_tag", anchor="start"))

    model.bounds = _compute_bounds(model)
    return model


def _compute_bounds(model):
    xs = [0, W]
    ys = [0]
    for c in model.components:
        xs += [c.outline[0], c.outline[2]]
        ys += [c.outline[1], c.outline[3]]
    for p in model.pins:
        xs += [p.x, p.marker_x, p.label_x, p.signal_label_x]
        ys += [p.y, p.marker_y, p.label_y, p.signal_label_y]
    for r in model.routes:
        for x, y in r.points:
            xs.append(x)
            ys.append(y)
    for f in model.fingers:
        xs.append(f.x)
    ys.append(DIAGRAM_BOTTOM)
    return (min(xs), 0, max(xs), max(ys))


def build_model_from_board_graph(board, faulty_pins=(), title=None):
    """Model from the schematic board-graph dict
    (schematic.load_board_graph). Returns None when the board has
    no component pins -- a connector-only record has no package
    geometry to model."""
    pins = board.get("pins") or []
    if not pins:
        return None
    joins = board.get("joins") or {}
    fingers_by_key = {}
    for (slot, face), f in (board.get("fingers") or {}).items():
        fingers_by_key[(slot, face)] = f["signal_name"]
    connector = board.get("connector") or {}
    route_info = {}
    for pn, edges in (board.get("routes") or {}).items():
        route_info[pn] = (
            tuple(e["verification_status"] for e in edges), (), False)
    for pn, node in (board.get("vias") or {}).items():
        rs, _vs, _vp = route_info.get(pn, ((), (), False))
        route_info[pn] = (rs, (node["verification_status"],), True)
    comp = (board.get("components") or [{}])[0]
    legend = _legend_lines(board, joins, faulty_pins)
    title = title or ("BOARD %s  -  PIN <-> EDGE FINGER MAP"
                      % board.get("model_number", ""))
    subtitles = []
    if board.get("platform_name"):
        subtitles.append("%s - %s - revision: %s" % (
            board["platform_name"], board.get("model_name", ""),
            board.get("revision_label", "")))
    if comp.get("part_number"):
        subtitles.append(
            "Component: %s, %d pins. Pin data from the board "
            "record; verify pin 1 on your cart."
            % (comp["part_number"], len(pins)))
    corr = board.get("profile_correction")
    if corr:
        subtitles.append(
            "Profile corrected %s: %s pins -> %s pins (%s; "
            "affected case: %s)."
            % (corr["date"], corr["previous_value"],
               corr["corrected_value"], corr["reason"],
               corr["affected_case"]))
    if connector.get("slot_count"):
        subtitles.append(
            'Count edge slots from the LEFT, component side up. '
            'Front-face contact of slot N is "B{N}"; back-face '
            'contact is "A{N}".')
    return _assemble(
        board_model_number=board.get("model_number", ""),
        board_name=board.get("model_name", ""),
        platform_name=board.get("platform_name", ""),
        revision_label=board.get("revision_label", ""),
        established_scope=board.get("completeness_status", ""),
        component_part=comp.get("part_number"),
        pin_dicts=pins, joins=joins,
        fingers_by_key=fingers_by_key,
        slot_count=connector.get("slot_count", 0),
        net_by_pin=dict(board.get("pin_net") or {}),
        route_info_by_pin=route_info,
        faulty_pins=faulty_pins, title=title,
        subtitle_lines=subtitles, legend_lines=legend)


def _legend_lines(board, joins, faulty_pins):
    legend = []
    join_statuses = {j["status"] for j in joins.values()
                     if j.get("status")}
    if join_statuses:
        legend.append(
            "Joins: " + ", ".join(sorted(join_statuses)).replace(
                "_", " ") + " (see board record sources).")
    route_statuses = {e["verification_status"]
                      for edges in (board.get("routes") or {}).values()
                      for e in edges}
    if "photo_inferred" in route_statuses:
        legend.append(
            "Routes labelled photo-derived are inferred from board "
            "photographs; they are NOT continuity-verified.")
    if board.get("vias"):
        legend.append(
            "Dashed line + UNRESOLVED tag: the route crosses a via "
            "whose location is NOT recorded. No via position is "
            "drawn or implied; it is beeped out at the bench.")
    faulty = sorted(set(faulty_pins))
    if faulty:
        legend.append(
            "Coloured lines = the %d faulty nets from the "
            "diagnosis. Everything else is in the table below."
            % len(faulty))
    return legend


def build_model_from_geometry(geometry, faulty_pins=(),
                              board_identity=None):
    """Model from the service map view model's geometry dict
    ({pins, nets}). Returns None when there is no established
    geometry (no pins) -- unresolved boards have NO model."""
    if not geometry:
        return None
    pins = geometry.get("pins") or []
    if not pins:
        return None
    nets = geometry.get("nets") or {}
    joins = {}
    net_by_pin = {}
    route_info = {}
    fingers_by_key = {}
    for name, info in nets.items():
        pn = info.get("pin_number")
        if pn is None:
            continue
        net_by_pin[pn] = name
        fl = info.get("finger_label")
        if fl:
            face, slot = fl[0], int(fl[1:])
            joins[pn] = {"status": info.get("join_status"),
                         "slot": slot, "face": face,
                         "finger_signal": name}
            fingers_by_key[(slot, face)] = name
        else:
            joins[pn] = {"status": info.get("join_status"),
                         "slot": 0, "face": "-", "finger_signal": "-",
                         "no_connect": True}
        via_statuses = tuple(info.get("via_statuses") or ())
        route_info[pn] = (tuple(info.get("route_statuses") or ()),
                          via_statuses, bool(via_statuses))
    ident = board_identity or {}
    scope = ident.get("established_scope") or ident.get("scope", "")
    slot_count = max((s for s, _f in fingers_by_key), default=0)
    # The Genesis edge connector has 32 slots; when joins only
    # name some of them the strip still spans the recorded joins.
    # (Full finger tables arrive via the board-graph builder.)
    title = "%s -- %s" % (ident.get("model_number", ""), scope)
    legend = [
        "Pin/finger joins: document-derived. Route badges under "
        "faulty pins: amber = photo-inferred route, grey = route "
        "crosses an unverified via, green = verified route."]
    return _assemble(
        board_model_number=ident.get("model_number", ""),
        board_name=ident.get("component_part", ""),
        platform_name="", revision_label="",
        established_scope=scope,
        component_part=ident.get("component_part"),
        pin_dicts=pins, joins=joins,
        fingers_by_key=fingers_by_key, slot_count=slot_count,
        net_by_pin=net_by_pin, route_info_by_pin=route_info,
        faulty_pins=faulty_pins, title=title,
        subtitle_lines=[], legend_lines=legend)


def model_for_view_model(vm):
    """The diagram model for a MapViewModel (or the service's map
    dict). None when the board is not established -- Red Zone and
    every other unresolved case get NO geometry model, by
    construction."""
    if vm is None:
        return None
    if isinstance(vm, dict):
        geometry = vm.get("geometry")
        faulty = vm.get("faulty_pins") or []
        ident = vm.get("board_identity")
    else:
        geometry = getattr(vm, "geometry", None)
        faulty = getattr(vm, "faulty_pins", None) or []
        ident = getattr(vm, "board_identity", None)
    if not geometry:
        return None
    return build_model_from_geometry(geometry, faulty_pins=faulty,
                                     board_identity=ident)
