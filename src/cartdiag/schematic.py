"""Milestone 4: generalized schematic map renderer.

Generalizes the hand-built Batman generator
(~/workspace/retroblaster/batman/make_schematic.py) into the package:
given ANY board record in the database, produce the pin-to-finger
schematic map -- ROM block with numbered/named pins, the edge
connector as countable slots (both faces), faulty nets drawn from
pin to slot, a full pin-to-finger table, and evidence labelling on
every routing statement.

Output is SVG (stdlib only; Pillow is not stdlib). The layout is
computed as data first (build_layout) so tests can verify content
without parsing graphics, and so the M5 GUI can draw the same model
on a Tk canvas.

Round 2: the geometry comes from the SHARED diagram model
(diagram.py) -- the same model the live map renderer consumes.
This module adds only SVG-specific presentation (the correspondence
table, worked examples, tag packing) on top of model objects; it
invents no pin, finger, route or via geometry of its own.

G8 rules, enforced here (and in the model):
- A route that crosses an unlocated via is drawn DASHED and tagged
  UNRESOLVED. No via position is drawn, because none is recorded.
- Photo-inferred routes are labelled photo-derived in the legend.
- Nothing is drawn for a join the record does not contain.
"""

from . import diagram, enums

W = diagram.W
MARGIN_X = diagram.MARGIN_X
ROM_X0, ROM_X1 = diagram.ROM_X0, diagram.ROM_X1

PALETTE = diagram.PALETTE

BG = (18, 18, 22)
WHITE = (255, 255, 255)
GREY = (185, 185, 195)
DIM = (150, 150, 155)
TEXT = (210, 210, 215)
GOLD = (255, 210, 90)


def _rgb(c):
    return f"rgb({c[0]},{c[1]},{c[2]})"


# ------------------------------------------------------------- data loading

def load_board_graph(conn, board_revision_id):
    """Assemble everything the renderer needs for one board revision
    as plain dicts."""
    rev = conn.execute(
        "SELECT br.id, br.revision_label, br.completeness_status,"
        " bm.model_number, bm.name AS model_name, p.name AS"
        " platform_name FROM board_revision br JOIN board_model bm"
        " ON bm.id = br.board_model_id JOIN platform p"
        " ON p.id = bm.platform_id WHERE br.id = ?",
        (board_revision_id,),
    ).fetchone()
    if rev is None:
        raise ValueError(f"no such board revision: {board_revision_id}")
    board = dict(rev)

    comps = conn.execute(
        "SELECT * FROM component WHERE board_revision_id = ?"
        " ORDER BY pin_count DESC", (board_revision_id,),
    ).fetchall()
    board["components"] = [dict(c) for c in comps]
    pins = []
    if comps:
        for row in conn.execute(
                "SELECT * FROM component_pin WHERE component_id = ?"
                " ORDER BY pin_number", (comps[0]["id"],)):
            pins.append(dict(row))
    board["pins"] = pins
    board["pin_by_number"] = {p["pin_number"]: p for p in pins}

    conn_row = conn.execute(
        "SELECT * FROM connector WHERE board_revision_id = ?",
        (board_revision_id,),
    ).fetchone()
    board["connector"] = dict(conn_row) if conn_row else None
    fingers = {}
    if conn_row:
        for row in conn.execute(
                "SELECT * FROM connector_finger WHERE connector_id = ?",
                (conn_row["id"],)):
            fingers[(row["slot_number"], row["face"])] = dict(row)
    board["fingers"] = fingers

    joins = {}
    for row in conn.execute(
            "SELECT ge.*, cp.pin_number FROM graph_edge ge"
            " JOIN component_pin cp"
            " ON cp.id = ge.from_component_pin_id"
            " WHERE ge.board_revision_id = ? AND ge.purpose = 'join'",
            (board_revision_id,)):
        entry = {"status": row["verification_status"]}
        if row["to_connector_finger_id"]:
            f = conn.execute(
                "SELECT slot_number, face, signal_name FROM"
                " connector_finger WHERE id = ?",
                (row["to_connector_finger_id"],),
            ).fetchone()
            entry.update({"slot": f["slot_number"], "face": f["face"],
                          "finger_signal": f["signal_name"]})
        else:
            entry.update({"slot": 0, "face": "-", "finger_signal": "-",
                          "no_connect": True})
        joins[row["pin_number"]] = entry
    board["joins"] = joins

    routes = {}
    vias = {}
    for pin in pins:
        edges = conn.execute(
            "SELECT purpose, edge_type, verification_status FROM"
            " graph_edge WHERE board_revision_id = ? AND purpose IN"
            " ('route', 'via_crossing') AND from_component_pin_id ="
            " (SELECT id FROM component_pin WHERE component_id = ?"
            " AND pin_number = ?)",
            (board_revision_id, comps[0]["id"] if comps else -1,
             pin["pin_number"]),
        ).fetchall()
        if edges:
            routes[pin["pin_number"]] = [dict(e) for e in edges]
        net = conn.execute(
            "SELECT ne.net_id FROM net_endpoint ne WHERE"
            " ne.component_pin_id = (SELECT id FROM component_pin"
            " WHERE component_id = ? AND pin_number = ?)",
            (comps[0]["id"] if comps else -1, pin["pin_number"]),
        ).fetchone()
        if net:
            for node in conn.execute(
                    "SELECT gn.label, gn.verification_status, gn.x,"
                    " gn.y FROM net_endpoint ne JOIN graph_node gn"
                    " ON gn.id = ne.graph_node_id WHERE ne.net_id = ?"
                    " AND gn.node_kind = 'via'", (net[0],)):
                vias[pin["pin_number"]] = dict(node)
    board["routes"] = routes
    board["vias"] = vias

    # Fingers per net, for power-net table descriptions.
    net_fingers = {}
    for row in conn.execute(
            "SELECT en.name AS net_name, cf.slot_number, cf.face,"
            " cf.signal_name FROM electrical_net en JOIN net_endpoint"
            " ne ON ne.net_id = en.id JOIN connector_finger cf"
            " ON cf.id = ne.connector_finger_id WHERE"
            " en.board_revision_id = ?", (board_revision_id,)):
        net_fingers.setdefault(row["net_name"], []).append(
            (row["slot_number"], row["face"], row["signal_name"]))
    board["net_fingers"] = net_fingers
    pin_net = {}
    for row in conn.execute(
            "SELECT cp.pin_number, en.name AS net_name FROM"
            " net_endpoint ne JOIN component_pin cp"
            " ON cp.id = ne.component_pin_id JOIN electrical_net en"
            " ON en.id = ne.net_id WHERE en.board_revision_id = ?",
            (board_revision_id,)):
        pin_net[row["pin_number"]] = row["net_name"]
    board["pin_net"] = pin_net
    from . import boarddata as _bd
    if board.get("model_number") == "171-5703":
        board["profile_correction"] = _bd.PROFILE_CORRECTION
        board["continuity_anchors"] = list(_bd.CONTINUITY_ANCHORS)
    else:
        board["profile_correction"] = None
        board["continuity_anchors"] = []
    return board


def revision_id_for_model(conn, model_number):
    row = conn.execute(
        "SELECT br.id FROM board_revision br JOIN board_model bm"
        " ON bm.id = br.board_model_id WHERE bm.model_number = ?",
        (model_number,),
    ).fetchone()
    return None if row is None else row[0]


# ------------------------------------------------------------------ layout

class _Painter:
    """Collects SVG elements (the layout's element dicts)."""

    def __init__(self):
        self.elements = []

    def text(self, x, y, s, size=21, fill=TEXT, anchor="start",
             bold=False, rotate=None):
        self.elements.append({
            "kind": "text", "x": x, "y": y, "text": s, "size": size,
            "fill": _rgb(fill), "anchor": anchor,
            "weight": "bold" if bold else "normal",
            "rotate": rotate})

    def line(self, points, stroke, width=3, dash=None):
        self.elements.append({"kind": "line", "points": points,
                              "stroke": _rgb(stroke), "width": width,
                              "dash": dash})

    def rect(self, x0, y0, x1, y1, fill=None, stroke=None, width=2):
        self.elements.append({"kind": "rect", "x": x0, "y": y0,
                              "w": x1 - x0, "h": y1 - y0,
                              "fill": _rgb(fill) if fill else None,
                              "stroke": _rgb(stroke) if stroke else None,
                              "width": width})

    def circle(self, cx, cy, r, fill):
        self.elements.append({"kind": "circle", "cx": cx, "cy": cy,
                              "r": r, "fill": _rgb(fill)})


def build_layout(board, faulty_pins=(), title=None):
    """Compute the drawing as data, FROM the shared diagram model.
    Returns a dict with elements (SVG-renderable), the
    correspondence table, and the content the tests verify: joins
    and the faulty (dead) set. The returned dict also carries the
    model itself under 'diagram_model'."""
    model = diagram.build_model_from_board_graph(
        board, faulty_pins=faulty_pins, title=title)
    if model is None:
        return _build_layout_no_component(board, title=title)
    faulty = list(model.faulty_pins)
    colors = {p.pin_number: p.color for p in model.pins if p.color}
    joins = model.joins
    p = _Painter()
    elements = p.elements

    # ---- header + legend: model labels, structured left block.
    label_fills = {"title": (WHITE, True), "subtitle": (GREY, False),
                   "legend": ((255, 170, 150), False)}
    for lab in model.labels:
        if lab.role in label_fills:
            fill, _b = label_fills[lab.role]
            p.text(lab.x, lab.y, lab.text, size=lab.size, fill=fill,
                   anchor="start", bold=lab.bold)

    rom_y0, rom_y1 = diagram.ROM_Y0, diagram.ROM_Y1
    strip_y0, strip_y1 = diagram.STRIP_Y0, diagram.STRIP_Y1

    # ---- faulty routes: model polylines (dashed iff unlocated via).
    for route in model.routes:
        p.line([tuple(pt) for pt in route.points], route.color,
               width=4, dash="8,6" if route.dashed else None)
        pin = model.pin(route.pin_number)
        p.circle(pin.marker_x, pin.marker_y, 6, route.color)

    # ---- ROM body + pins: model component outline and endpoints.
    for comp in model.components:
        x0, y0, x1, y1 = comp.outline
        p.rect(x0, y0, x1, y1, fill=(38, 38, 44),
               stroke=(255, 180, 0), width=4)
    for lab in model.labels:
        if lab.role == "component":
            if lab.id == "label_component_name":
                p.text(lab.x, lab.y, lab.text, size=lab.size,
                       fill=GOLD, anchor="start", bold=True)
            else:
                p.text(lab.x, lab.y, lab.text, size=lab.size,
                       fill=(200, 200, 205), anchor="start")
    # Pin stubs + labels in the V1 drawing order (top row by
    # position, then bottom row by position) -- the element order
    # is part of the frozen golden surface, so it is preserved
    # exactly; every coordinate still comes from the model.
    top_pins = sorted((q for q in model.pins
                       if q.package_side == "top"),
                      key=lambda q: q.position)
    bottom_pins = sorted((q for q in model.pins
                          if q.package_side != "top"),
                         key=lambda q: q.position)

    def _draw_pin(pin):
        col = pin.color or DIM
        tc = pin.color or TEXT
        if pin.package_side == "top":
            p.line([(pin.x, rom_y0 - 44), (pin.x, rom_y0)], col,
                   width=5 if pin.faulty else 3)
        else:
            p.line([(pin.x, rom_y1), (pin.x, rom_y1 + 44)], col,
                   width=5 if pin.faulty else 3)
        p.text(pin.label_x, pin.label_y, str(pin.pin_number),
               size=21, fill=tc, anchor="middle")
        p.text(pin.signal_label_x, pin.signal_label_y,
               pin.signal_name, size=18, fill=tc, anchor="middle")

    for pin in top_pins:
        _draw_pin(pin)
    for pin in bottom_pins:
        _draw_pin(pin)
    if top_pins:
        p.text(60, rom_y0 - 30, "TOP ROW", size=24,
               fill=(255, 170, 150))
        p.text(60, rom_y1 + 140,
               "TOP ROW pins listed above the chip",
               size=21, fill=(255, 170, 150))
    if bottom_pins:
        p.text(60, rom_y1 + 190, "BOTTOM ROW", size=24,
               fill=(170, 220, 170))

    # ---- edge strip: model fingers and slots.
    tag_jobs = []
    table_y = strip_y1 + 120
    if model.slot_count:
        for lab in model.labels:
            if lab.role == "strip_title":
                p.text(lab.x, lab.y, lab.text, size=lab.size,
                       fill=WHITE, anchor="start")
            elif lab.role == "strip_note":
                p.text(lab.x, lab.y, lab.text, size=lab.size,
                       fill=GREY, anchor="start")
        mid = (strip_y0 + strip_y1) / 2
        slot_pitch = (W - 120) / model.slot_count
        dead_at = {}
        for route in model.routes:
            f = next((fg for fg in model.fingers
                      if fg.id == route.finger_id), None)
            if f is not None:
                dead_at[(f.slot, f.face)] = (route.pin_number,
                                             route.color)
        for n in range(1, model.slot_count + 1):
            x0 = 60 + (n - 1) * slot_pitch
            x1 = x0 + slot_pitch
            xc = (x0 + x1) / 2
            p.rect(x0 + 2, strip_y0, x1 - 2, strip_y1,
                   stroke=(120, 120, 130), width=2)
            p.line([(x0 + 2, mid), (x1 - 2, mid)], (120, 120, 130),
                   width=2)
            p.text(xc, strip_y0 - 12, str(n), size=19, fill=WHITE,
                   anchor="middle")
            for face in ("B", "A"):
                f = model.finger(face, n)
                if f is None:
                    continue
                yc = (strip_y0 + mid) / 2 if face == "B" \
                    else (mid + strip_y1) / 2
                if (n, face) in dead_at:
                    pn, col = dead_at[(n, face)]
                    y0h, y1h = ((strip_y0 + 3, mid - 2)
                                if face == "B"
                                else (mid + 2, strip_y1 - 3))
                    p.rect(x0 + 3, y0h, x1 - 3, y1h, fill=col)
                    p.text(xc, yc, f.signal_name, size=19,
                           fill=WHITE, anchor="middle", rotate=-90)
                    tag_jobs.append((xc, "pin %d" % pn, col))
                    if model.route_for_pin(pn) is not None and \
                            model.route_for_pin(pn).via_ids:
                        tag_jobs.append(
                            (xc, "VIA UNRESOLVED", (255, 120, 120)))
                else:
                    p.text(xc, yc, f.signal_name, size=19,
                           fill=GREY, anchor="middle", rotate=-90)
        # pack tags into rows under the strip
        rows_end = []
        tag_y = strip_y1 + 30
        for xc, label, col in sorted(tag_jobs):
            w_est = len(label) * 11 + 10
            placed = False
            for ri, end in enumerate(rows_end):
                if xc - w_est / 2 > end + 6:
                    rows_end[ri] = xc + w_est / 2
                    p.text(xc - w_est / 2, tag_y + ri * 24, label,
                           size=17, fill=col)
                    placed = True
                    break
            if not placed:
                rows_end.append(xc + w_est / 2)
                p.text(xc - w_est / 2,
                       tag_y + (len(rows_end) - 1) * 24,
                       label, size=17, fill=col)
        table_y = tag_y + max(len(rows_end), 1) * 24 + 60

    # ---- worked example (generated from the model data)
    fingers = {(f.slot, f.face): f.signal_name for f in model.fingers}
    example_lines = []
    for pn in sorted(joins):
        j = joins[pn]
        if j.get("no_connect") or j["face"] != "A":
            continue
        other = fingers.get((j["slot"], "B"))
        used = {jj.get("finger_signal") for jj in joins.values()}
        if other and other not in used:
            example_lines.append(
                f"EXAMPLE - slot {j['slot']} from the left: front "
                f"finger B{j['slot']} carries {other} "
                f"(not used by this component); back finger "
                f"A{j['slot']} carries {j['finger_signal']}, which "
                f"wires to pin {pn}.")
            break
    for pn in faulty:
        j = joins.get(pn)
        if j and not j.get("no_connect"):
            example_lines.append(
                f"Faulty example: slot {j['slot']} "
                f"{'front' if j['face'] == 'B' else 'back'} finger "
                f"({j['face']}{j['slot']}) carries "
                f"{j['finger_signal']} -> pin {pn}.")
            break
    for i, s in enumerate(example_lines):
        p.text(60, table_y + i * 32, s, size=24,
               fill=(140, 220, 255))
    table_y += len(example_lines) * 32 + 30

    # ---- correspondence table (data table, from model pins/joins)
    table = []
    for pin in sorted(model.pins, key=lambda q: q.pin_number):
        pn = pin.pin_number
        j = joins.get(pn)
        if j is None:
            dest = "(not in the board record)"
        elif j.get("no_connect"):
            dest = "-  (no connection)"
        else:
            net = board["pin_net"].get(pn)
            net_f = board["net_fingers"].get(net, []) if net else []
            distinct = {(s, f) for s, f, _ in net_f}
            if len(distinct) > 1:
                where = "/".join(f"{s}" for s, _ in
                                 sorted(distinct))
                dest = (f"{j['finger_signal']} fingers (slots "
                        f"{where}, "
                        f"{'front' if j['face'] == 'B' else 'back'}"
                        " face set)")
            else:
                dest = (f"slot {j['slot']} "
                        f"{'front' if j['face'] == 'B' else 'back'}"
                        f"  ({j['finger_signal']})")
        table.append({"pin": pn, "signal": pin.signal_name,
                      "destination": dest,
                      "faulty": pn in colors})
    p.text(60, table_y,
           "FULL TABLE - every pin, where it lands (slot = count "
           "from left; face B = front, A = back)", size=24,
           fill=WHITE)
    table_y += 40
    n_cols = 3
    per_col = (len(table) + n_cols - 1) // n_cols
    col_x = [60, 640, 1220]
    for ci in range(n_cols):
        chunk = table[ci * per_col:(ci + 1) * per_col]
        for ri, row in enumerate(chunk):
            col = colors.get(row["pin"], TEXT)
            p.text(col_x[ci], table_y + ri * 30,
                   f"{row['pin']:>2}  {row['signal']:<5} -> "
                   f"{row['destination']}", size=20, fill=col)
    height = table_y + per_col * 30 + 60

    # Provenance (Round 1, item 3): per faulty net, the join status
    # and route edge statuses exactly as recorded -- from the
    # model where the pin has a route, else the board record.
    provenance = {}
    for pn in faulty:
        net = board.get("pin_net", {}).get(pn)
        join = joins.get(pn) or {}
        route = model.route_for_pin(pn)
        if route is not None:
            statuses = list(route.route_statuses)
        else:
            statuses = [e["verification_status"]
                        for e in board["routes"].get(pn, [])]
        provenance[net or f"pin {pn}"] = {
            "pin": pn,
            "join_status": join.get("status"),
            "route_statuses": statuses,
        }

    return {"width": W, "height": height, "elements": elements,
            "table": table, "joins": joins, "faulty": faulty,
            "provenance": provenance,
            "colors": {pn: _rgb(c) for pn, c in colors.items()},
            "diagram_model": model,
            "board": {k: board[k] for k in
                      ("model_number", "revision_label",
                       "platform_name", "completeness_status")}}


def _build_layout_no_component(board, title=None):
    """Connector-only boards (no component recorded): title block
    and the edge strip from the connector fingers. No pins, no
    joins, no routes are invented -- the table stays empty."""
    p = _Painter()
    elements = p.elements
    connector = board["connector"]
    slot_count = connector["slot_count"] if connector else 0
    comp_name = "no component recorded"
    title = title or (
        f"BOARD {board['model_number']}  -  PIN <-> EDGE FINGER MAP")
    p.text(60, 74, title, size=40, fill=WHITE, bold=True)
    p.text(60, 116,
           f"{board['platform_name']} - {board['model_name']} - "
           f"revision: {board['revision_label']}",
           size=24, fill=GREY)
    if slot_count:
        p.text(60, 184,
               f"Count edge slots from the LEFT, component side up. "
               f"Front-face contact of slot N is \"B{{N}}\"; "
               f"back-face contact is \"A{{N}}\".",
               size=24, fill=GREY)
    strip_y0, strip_y1 = diagram.STRIP_Y0, diagram.STRIP_Y1
    fingers = board["fingers"]
    if connector:
        p.text(60, strip_y0 - 96,
               f"EDGE CONNECTOR - {slot_count} slots, count from "
               "the left (component side up)", size=24, fill=WHITE)
        p.text(60, strip_y0 - 62,
               "upper half of each slot = FRONT face (B contact) - "
               "lower half = BACK face (A contact)", size=21,
               fill=GREY)
        mid = (strip_y0 + strip_y1) / 2
        slot_pitch = (W - 120) / slot_count
        for n in range(1, slot_count + 1):
            x0 = 60 + (n - 1) * slot_pitch
            x1 = x0 + slot_pitch
            xc = (x0 + x1) / 2
            p.rect(x0 + 2, strip_y0, x1 - 2, strip_y1,
                   stroke=(120, 120, 130), width=2)
            p.line([(x0 + 2, mid), (x1 - 2, mid)], (120, 120, 130),
                   width=2)
            p.text(xc, strip_y0 - 12, str(n), size=19, fill=WHITE,
                   anchor="middle")
            for face in ("B", "A"):
                f = fingers.get((n, face))
                if f is None:
                    continue
                yc = (strip_y0 + mid) / 2 if face == "B" \
                    else (mid + strip_y1) / 2
                p.text(xc, yc, f["signal_name"], size=19, fill=GREY,
                       anchor="middle", rotate=-90)
        table_y = strip_y1 + 30 + 24 + 60
    else:
        table_y = strip_y1 + 120
    # No worked examples and an empty table, but the table header
    # line is still drawn (legacy layout flow).
    table_y += 30
    p.text(60, table_y,
           "FULL TABLE - every pin, where it lands (slot = count "
           "from left; face B = front, A = back)", size=24,
           fill=WHITE)
    table_y += 40
    height = table_y + 60
    return {"width": W, "height": height, "elements": elements,
            "table": [], "joins": {}, "faulty": [],
            "provenance": {}, "colors": {}, "diagram_model": None,
            "board": {k: board[k] for k in
                      ("model_number", "revision_label",
                       "platform_name", "completeness_status")}}


def render_svg(layout):
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" '
           f'width="{layout["width"]}" height="{layout["height"]}" '
           f'viewBox="0 0 {layout["width"]} {layout["height"]}">']
    out.append(f'<rect width="100%" height="100%" '
               f'fill="{_rgb(BG)}"/>')
    for el in layout["elements"]:
        if el["kind"] == "rect":
            fill = f' fill="{el["fill"]}"' if el["fill"] else \
                ' fill="none"'
            stroke = f' stroke="{el["stroke"]}"' if el["stroke"] \
                else ""
            out.append(
                f'<rect x="{el["x"]:.0f}" y="{el["y"]:.0f}" '
                f'width="{el["w"]:.0f}" height="{el["h"]:.0f}"'
                f'{fill}{stroke} stroke-width="{el["width"]}"/>')
        elif el["kind"] == "line":
            pts = " ".join(f"{x:.0f},{y:.0f}"
                           for x, y in el["points"])
            dash = f' stroke-dasharray="{el["dash"]}"' if el["dash"] \
                else ""
            out.append(
                f'<polyline points="{pts}" fill="none" '
                f'stroke="{el["stroke"]}" '
                f'stroke-width="{el["width"]}"{dash}/>')
        elif el["kind"] == "circle":
            out.append(
                f'<circle cx="{el["cx"]:.0f}" cy="{el["cy"]:.0f}" '
                f'r="{el["r"]}" fill="{el["fill"]}"/>')
        elif el["kind"] == "text":
            esc = (el["text"].replace("&", "&amp;")
                   .replace("<", "&lt;").replace(">", "&gt;"))
            transform = ""
            if el["rotate"]:
                transform = (f' transform="rotate({el["rotate"]} '
                             f'{el["x"]:.0f} {el["y"]:.0f})"')
            out.append(
                f'<text x="{el["x"]:.0f}" y="{el["y"]:.0f}" '
                f'font-family="DejaVu Sans, sans-serif" '
                f'font-size="{el["size"]}" fill="{el["fill"]}" '
                f'text-anchor="{el["anchor"]}" '
                f'font-weight="{el["weight"]}"{transform}>'
                f'{esc}</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


def render_map_svg(conn, board_revision_id, faulty_pins=(),
                   title=None):
    board = load_board_graph(conn, board_revision_id)
    layout = build_layout(board, faulty_pins, title=title)
    return render_svg(layout), layout
