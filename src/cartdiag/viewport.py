"""Viewport / layout layer (Round 2, scope items 1-map and 3).

Pure view mathematics shared by the map renderer and testable
headless:

- Text metrics: a deterministic abstraction for headless use, and
  a tkinter-backed implementation (real Font.measure) when a
  canvas/root exists. Layout NEVER guesses text extents from
  character counts alone when a metrics object is available.
- Scene layout: abstract items in design coordinates are measured
  (real bounding boxes, text included), then a fit transform maps
  the whole content bbox into the viewport with margins. Every
  placed item carries its screen bbox; containment is checkable
  and is guaranteed for fit layouts (see layout_scene).
- View transforms: fit-to-view, zoom in/out, pan and reset are
  pure functions on an immutable transform; selection survives
  them because selection lives outside the transform.
- Selection: selecting a pin or a net resolves, through the shared
  diagram model, to the set of related object IDs to highlight.
- Evidence filtering: changes emphasis/visibility ONLY. It never
  mutates an object's evidence status (a test pins this).

Pin-number legibility: text items may carry min_screen_size; at
fit scale their effective size is clamped UP to that floor so pin
numbers stay ~11px+ at the default fit, and their measured bbox
uses the effective size (so the no-overlap guarantee is honest).
"""

from dataclasses import dataclass, replace

# Pin numbers must remain individually legible at default fit.
PIN_NUMBER_MIN_PX = 11.0


# ------------------------------------------------------------ text metrics

class DeterministicMetrics:
    """Headless text metrics approximating DejaVu Sans: average
    glyph advance ~0.60 em (0.64 bold), line height 1.25 em. Close
    enough to the real font that layout decisions (fit, wrapping,
    overlap) match what tkinter Font.measure reports within a few
    percent; the Tk implementation below is used when available."""

    def __init__(self, family="DejaVu Sans"):
        self.family = family

    def measure(self, text, size, bold=False):
        if not text:
            return (0.0, float(size) * 1.25)
        advance = 0.64 if bold else 0.60
        width = 0.0
        for ch in text:
            if ch in "ilj.,:;'!| ":
                width += 0.32
            elif ch in "mwMW":
                width += 0.92
            elif ch.isupper() or ch.isdigit():
                width += 0.68
            else:
                width += advance
        return (width * size, float(size) * 1.25)

    def width(self, text, size, bold=False):
        return self.measure(text, size, bold)[0]

    def line_height(self, size):
        return float(size) * 1.25


class TkMetrics:
    """Real font metrics via tkinter.font.Font.measure. Construct
    with a root/canvas available: TkMetrics() creates fonts lazily
    per (size, weight)."""

    def __init__(self, family="DejaVu Sans"):
        self.family = family
        self._fonts = {}

    def _font(self, size, bold):
        key = (int(round(size)), bool(bold))
        if key not in self._fonts:
            import tkinter.font as tkfont
            # PIXEL sizes (negative): the layout works in exact
            # pixels, so measurement must not be rescaled by the
            # display's tk scaling factor -- with point sizes the
            # canvas rendered text up to 2x larger than measured at
            # tk scaling 2.0 and pin labels collided (Round 2
            # harness evidence, screenshots/round2 first run).
            self._fonts[key] = tkfont.Font(
                family=self.family, size=-max(1, key[0]),
                weight="bold" if key[1] else "normal")
        return self._fonts[key]

    def measure(self, text, size, bold=False):
        f = self._font(size, bold)
        return (float(f.measure(text)),
                float(f.metrics("linespace")))

    def width(self, text, size, bold=False):
        return self.measure(text, size, bold)[0]

    def line_height(self, size):
        return float(self._font(size, False).metrics("linespace"))


def default_metrics():
    """Tk metrics when a display/root exists, else deterministic.
    Headless test runs always get the deterministic metrics."""
    try:
        import tkinter
        if tkinter._default_root is not None:
            return TkMetrics()
    except Exception:
        pass
    return DeterministicMetrics()


def wrap_text(text, metrics, size, max_width, bold=False):
    """Greedy word wrap using REAL measured widths. Returns the
    list of lines; a single over-wide word stays on its own line
    (callers shrink or accept it -- containment checks will say)."""
    words = text.split()
    if not words:
        return [""]
    lines = []
    cur = words[0]
    for w in words[1:]:
        trial = cur + " " + w
        if metrics.width(trial, size, bold) <= max_width:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return lines


# ------------------------------------------------------------- transforms

@dataclass(frozen=True)
class ViewTransform:
    """design -> screen: screen = design * scale + (tx, ty)."""
    scale: float = 1.0
    tx: float = 0.0
    ty: float = 0.0

    def point(self, x, y):
        return (x * self.scale + self.tx, y * self.scale + self.ty)

    def bbox(self, b):
        x0, y0 = self.point(b[0], b[1])
        x1, y1 = self.point(b[2], b[3])
        return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))

    def inverse_point(self, x, y):
        return ((x - self.tx) / self.scale, (y - self.ty) / self.scale)


def fit_transform(content_bbox, viewport_w, viewport_h, margin=12):
    """The fit-to-view transform: uniform scale so the whole
    content bbox lands inside the viewport with `margin` on every
    side, centred on the slack axis."""
    x0, y0, x1, y1 = content_bbox
    cw = max(1.0, x1 - x0)
    ch = max(1.0, y1 - y0)
    avail_w = max(1.0, viewport_w - 2 * margin)
    avail_h = max(1.0, viewport_h - 2 * margin)
    scale = min(avail_w / cw, avail_h / ch)
    tx = margin + (avail_w - cw * scale) / 2 - x0 * scale
    ty = margin + (avail_h - ch * scale) / 2 - y0 * scale
    return ViewTransform(scale=scale, tx=tx, ty=ty)


def zoom(transform, factor, center=None):
    """Zoom by `factor` about a screen-space centre (default: the
    origin of the transform). Pure: returns a new transform."""
    if center is None:
        return replace(transform, scale=transform.scale * factor)
    cx, cy = center
    s2 = transform.scale * factor
    k = s2 / transform.scale
    return ViewTransform(
        scale=s2,
        tx=cx - (cx - transform.tx) * k,
        ty=cy - (cy - transform.ty) * k)


def pan(transform, dx, dy):
    return replace(transform, tx=transform.tx + dx,
                   ty=transform.ty + dy)


def reset(fit):
    """Reset view = back to the fit transform, exactly."""
    return fit


# ----------------------------------------------------------------- scene

@dataclass
class SceneItem:
    """One drawable in DESIGN coordinates.
    kind: rect|line|oval|text. coords follow the maprender prim
    convention: rect/oval (x0,y0,x1,y1), line flat points, text
    (cx, cy) centre anchor unless anchor says otherwise."""
    id: str
    kind: str
    coords: tuple
    text: str = ""
    size: float = 12.0
    bold: bool = False
    anchor: str = "center"        # center|start|end for text
    min_screen_size: float = 0.0  # text legibility floor (screen px)
    tags: tuple = ()
    target_id: str | None = None  # diagram-model object id
    payload: dict | None = None   # renderer extras (fill, dash, ...)


@dataclass
class PlacedItem:
    item: SceneItem
    bbox: tuple                   # screen-space (x0, y0, x1, y1)
    screen_coords: tuple
    effective_size: float         # text size actually used (screen px)


def _design_bbox(item, metrics):
    if item.kind == "text":
        w, h = metrics.measure(item.text, item.size, item.bold)
        cx, cy = item.coords
        if item.anchor == "start":
            x0 = cx
        elif item.anchor == "end":
            x0 = cx - w
        else:
            x0 = cx - w / 2
        return (x0, cy - h / 2, x0 + w, cy + h / 2)
    if item.kind == "line":
        xs = item.coords[0::2]
        ys = item.coords[1::2]
        pad = 3.0
        return (min(xs) - pad, min(ys) - pad,
                max(xs) + pad, max(ys) + pad)
    return (min(item.coords[0], item.coords[2]),
            min(item.coords[1], item.coords[3]),
            max(item.coords[0], item.coords[2]),
            max(item.coords[1], item.coords[3]))


def content_bbox(items, metrics):
    boxes = [_design_bbox(it, metrics) for it in items]
    if not boxes:
        return (0.0, 0.0, 1.0, 1.0)
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def layout_scene(items, viewport_w, viewport_h, metrics=None,
                 margin=12, transform=None):
    """Measure, fit (unless a transform is given) and place every
    item. Returns (transform_used, [PlacedItem]).

    Containment guarantee: with the FIT transform, every placed
    bbox lies within (0, 0, viewport_w, viewport_h). Text placed
    with a min_screen_size floor is measured at its effective
    (screen) size, centred on its transformed anchor -- a floor
    can in principle push a label past an edge the design-space
    fit did not foresee, so after placement any item that escapes
    is nudged back inside (anchor-preserving clamp on the bbox);
    the clamp is recorded in payload['clamped']."""
    metrics = metrics or default_metrics()
    cb = content_bbox(items, metrics)
    t = transform or fit_transform(cb, viewport_w, viewport_h,
                                   margin)
    placed = []
    for it in items:
        if it.kind == "text":
            eff = max(it.size * t.scale, it.min_screen_size or 0.0)
            w, h = metrics.measure(it.text, eff, it.bold)
            cx, cy = t.point(*it.coords)
            if it.anchor == "start":
                x0 = cx
            elif it.anchor == "end":
                x0 = cx - w
            else:
                x0 = cx - w / 2
            bbox = (x0, cy - h / 2, x0 + w, cy + h / 2)
            coords = (cx, cy)
        elif it.kind == "line":
            pts = []
            for i in range(0, len(it.coords), 2):
                pts.extend(t.point(it.coords[i], it.coords[i + 1]))
            coords = tuple(pts)
            bbox = (min(coords[0::2]), min(coords[1::2]),
                    max(coords[0::2]), max(coords[1::2]))
            eff = it.size
        else:
            x0, y0 = t.point(it.coords[0], it.coords[1])
            x1, y1 = t.point(it.coords[2], it.coords[3])
            coords = (min(x0, x1), min(y0, y1),
                      max(x0, x1), max(y0, y1))
            bbox = coords
            eff = it.size
        placed.append(PlacedItem(item=it, bbox=bbox,
                                 screen_coords=coords,
                                 effective_size=eff))
    if transform is None:
        _clamp_inside(placed, viewport_w, viewport_h)
    return t, placed


def _clamp_inside(placed, viewport_w, viewport_h):
    for p in placed:
        x0, y0, x1, y1 = p.bbox
        dx = dy = 0.0
        if x0 < 0:
            dx = -x0
        elif x1 > viewport_w:
            dx = viewport_w - x1
        if y0 < 0:
            dy = -y0
        elif y1 > viewport_h:
            dy = viewport_h - y1
        if dx or dy:
            p.bbox = (x0 + dx, y0 + dy, x1 + dx, y1 + dy)
            if p.item.kind == "text":
                cx, cy = p.screen_coords
                p.screen_coords = (cx + dx, cy + dy)
            elif p.item.kind == "line":
                c = list(p.screen_coords)
                for i in range(0, len(c), 2):
                    c[i] += dx
                    c[i + 1] += dy
                p.screen_coords = tuple(c)
            else:
                c = p.screen_coords
                p.screen_coords = (c[0] + dx, c[1] + dy,
                                   c[2] + dx, c[3] + dy)
            if p.item.payload is None:
                p.item.payload = {}
            p.item.payload["clamped"] = True


def containment_violations(placed, viewport_w, viewport_h, eps=0.51):
    """Placed items whose bbox escapes the viewport (beyond a
    half-pixel tolerance). Empty list = contained."""
    bad = []
    for p in placed:
        x0, y0, x1, y1 = p.bbox
        if x0 < -eps or y0 < -eps or x1 > viewport_w + eps \
                or y1 > viewport_h + eps:
            bad.append(p)
    return bad


def overlaps(placed, kinds=("text",), ids_prefix=None):
    """Pairwise bbox overlaps among placed text items (optionally
    restricted to ids with a prefix). Used by the legibility gate:
    pin-number labels must never overlap each other."""
    items = [p for p in placed if p.item.kind in kinds
             and (ids_prefix is None
                  or p.item.id.startswith(ids_prefix))]
    bad = []
    for i, a in enumerate(items):
        for b in items[i + 1:]:
            ax0, ay0, ax1, ay1 = a.bbox
            bx0, by0, bx1, by1 = b.bbox
            if ax0 < bx1 and bx0 < ax1 and ay0 < by1 and by0 < ay1:
                bad.append((a.item.id, b.item.id))
    return bad


# -------------------------------------------------------------- selection

@dataclass
class Selection:
    pin_number: int | None = None
    net_name: str | None = None

    def clear(self):
        self.pin_number = None
        self.net_name = None


def select_pin(model, pin_number):
    pin = model.pin(pin_number)
    if pin is None:
        raise ValueError("no pin %d in the diagram model"
                         % pin_number)
    return Selection(pin_number=pin_number, net_name=pin.net_name)


def select_net(model, net_name):
    pin = model.pin_for_net(net_name)
    if pin is None:
        raise ValueError("no net %r in the diagram model" % net_name)
    return Selection(pin_number=pin.pin_number, net_name=net_name)


def highlight_ids(model, selection):
    """The set of model object IDs related to the selection: the
    pin, its number/signal labels, its route, the route's finger,
    the route's via nodes and their tags. Empty set for no
    selection."""
    if selection is None or selection.pin_number is None:
        return set()
    pn = selection.pin_number
    ids = {"pin_%d" % pn, "label_pin_%d" % pn, "label_sig_%d" % pn}
    route = model.route_for_pin(pn)
    if route is not None:
        ids.add(route.id)
        ids.add("label_route_%d" % pn)
        if route.finger_id:
            ids.add(route.finger_id)
        for vid in route.via_ids:
            ids.add(vid)
            ids.add("label_%s" % vid)
    return ids


# ------------------------------------------------------- evidence filter

@dataclass
class EvidenceFilter:
    """Emphasis filter over evidence statuses. Statuses in
    `deemphasize` render dimmed; statuses in `hide` are not drawn.
    Filtering NEVER changes an object's status -- emphasis only."""
    deemphasize: frozenset = frozenset()
    hide: frozenset = frozenset()

    def emphasis_for(self, obj):
        status = getattr(obj, "evidence_status", None)
        if status in self.hide:
            return "hidden"
        if status in self.deemphasize:
            return "dimmed"
        return "normal"
