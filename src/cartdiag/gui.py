"""Cart Diagnoser V2 single-window application (tkinter).

Thin adapter over cartdiag.guivm: ALL logic (state machine,
readers, diagnosis, progress) lives in the headless view-model
layer; this module only builds widgets, draws the map primitives
the renderer produces, and shuttles worker-thread results back to
the UI thread. The GUI imports no board repositories, board graph
modules or raw dataset connections (architecture rule, enforced by
tests): it receives view models from the application service via
the view-model layer.

Layout: left case/acquisition panel, centre embedded live map,
right findings panel, bottom progress + status bar. The map is
live in the main window; there is no separate schematic window in
normal operation.
"""

import os
import queue
import shutil
import sys
import threading
from pathlib import Path

from . import cli, guivm, viewport
from .maprender import (THEME, fit_transform_for, model_for,
                        render as render_map)

WATCH_INTERVAL_MS = 1500
DUMP_SUFFIXES = {".md", ".bin", ".z64", ".n64", ".v64", ".gb",
                 ".gbc", ".gba", ".smd", ".gen", ".rom"}


def tk_safe(text):
    """Make text safe to hand to a Tk widget.

    Round 2, item 4: this now delegates to the ONE central
    sanitization boundary (cartdiag.sanitize), applied per line so
    the findings panel keeps its real line breaks for layout while
    every binary-derived control byte renders in the same escaped
    form (\\xNN) as the report, the probe sheet and every other
    surface. Tk/Tcl strings end at the first raw NUL, which is why
    raw control bytes must never reach a widget (Round 1: Red Zone
    findings silently truncated at 364 of ~2,100 chars). Display
    layer only: stored artifacts keep the exact bytes.
    """
    if not text:
        return text
    from .sanitize import sanitize_text
    return "\n".join(sanitize_text(line)
                     for line in str(text).split("\n"))


def app_home():
    env = os.environ.get("CARTDIAG_HOME")
    if env:
        return Path(env)
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return cli.project_root()


def ensure_runtime_files():
    """When frozen, extract the bundled reference dumps next to the
    executable (first run only) and pin CARTDIAG_HOME so the CLI
    layer resolves the same home."""
    home = app_home()
    os.environ.setdefault("CARTDIAG_HOME", str(home))
    if getattr(sys, "frozen", False):
        meipass = Path(getattr(sys, "_MEIPASS", home))
        bundled = meipass / "reference-dumps"
        target = home / "reference-dumps"
        if bundled.is_dir() and not target.exists():
            shutil.copytree(bundled, target)
    return home


def pin_net_details(geometry, number):
    """Net detail lines for one pin from a map geometry dict.

    The geometry's "nets" is a mapping of net name -> info dict
    (pin_number / join_status / route_statuses ...). Round 3 found
    _select_pin iterating it as a list of dicts with a "pins" key,
    which raised AttributeError on every pin selection in the GUI
    (the round-2 harness never selected a pin); this helper is the
    single, unit-tested reader of that shape."""
    out = []
    if not geometry:
        return out
    nets_map = geometry.get("nets") or {}
    if isinstance(nets_map, dict):
        entries = nets_map.items()
    else:
        entries = ((n.get("net_name", "?"), n) for n in nets_map)
    for name, net in entries:
        if not isinstance(net, dict):
            continue
        pins = net.get("pins")
        if pins is None:
            pn = net.get("pin_number")
            pins = [pn] if pn is not None else []
        if number in pins:
            out.append("%s (%s)" % (
                name, net.get("status") or net.get("join_status")
                or "?"))
    return out


def scan_folder(folder, seen):
    """Return dump files in folder that are new or changed since
    the `seen` snapshot {name: (size, mtime)}. Pure function."""
    folder = Path(folder)
    found = []
    if not folder.is_dir():
        return found
    for path in sorted(folder.iterdir()):
        if not path.is_file():
            continue
        if path.suffix.lower() not in DUMP_SUFFIXES:
            continue
        stat = path.stat()
        key = (stat.st_size, int(stat.st_mtime))
        if seen.get(path.name) != key:
            seen[path.name] = key
            found.append(path)
    return found


def draw_layout(canvas, layout):
    """Draw an M4 schematic layout model on a Tk canvas. Kept free
    of widget construction so it can be tested against a fake
    canvas. Rotated text falls back to horizontal if the Tk build
    rejects the angle option."""
    canvas.configure(bg="#121216")
    for el in layout["elements"]:
        kind = el["kind"]
        if kind == "rect":
            canvas.create_rectangle(
                el["x"], el["y"], el["x"] + el["w"],
                el["y"] + el["h"],
                fill=el["fill"] or "", outline=el["stroke"] or "",
                width=el["width"])
        elif kind == "line":
            flat = [c for pt in el["points"] for c in pt]
            kwargs = {"fill": el["stroke"], "width": el["width"]}
            if el["dash"]:
                kwargs["dash"] = tuple(
                    int(v) for v in el["dash"].split(","))
            canvas.create_line(*flat, **kwargs)
        elif kind == "circle":
            r = el["r"]
            canvas.create_oval(el["cx"] - r, el["cy"] - r,
                               el["cx"] + r, el["cy"] + r,
                               fill=el["fill"], outline="")
        elif kind == "text":
            kwargs = {"text": el["text"], "fill": el["fill"],
                      "anchor": "w" if el["anchor"] == "start"
                      else "center",
                      "font": ("DejaVu Sans", max(7, el["size"] // 2),
                               "bold" if el["weight"] == "bold"
                               else "normal")}
            if el["rotate"]:
                try:
                    canvas.create_text(el["x"], el["y"],
                                       angle=el["rotate"], **kwargs)
                    continue
                except Exception:
                    pass
            canvas.create_text(el["x"], el["y"], **kwargs)
    canvas.configure(scrollregion=(0, 0, layout["width"],
                                   layout["height"]))


def _apply_theme(root):
    import tkinter.ttk as ttk
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:
        pass
    bg, panel = THEME["bg"], THEME["panel"]
    text = THEME["text"]
    style.configure(".", background=bg, foreground=text)
    style.configure("TFrame", background=bg)
    style.configure("Panel.TFrame", background=panel)
    style.configure("TLabel", background=bg, foreground=text)
    style.configure("Panel.TLabel", background=panel, foreground=text)
    style.configure("Title.TLabel", background=bg, foreground=text,
                    font=("Segoe UI", 13, "bold"))
    style.configure("TButton", background=panel, foreground=text,
                    bordercolor=THEME["line"])
    style.map("TButton", background=[("active", "#3d3d3d")])
    style.configure("Horizontal.TProgressbar",
                    troughcolor=panel, background=THEME["inferred"],
                    bordercolor=THEME["line"])
    # Round 1, item 7a: the field widgets. Without explicit styles
    # the comboboxes, the entry and the checkbutton fell back to the
    # clam theme's light defaults and leaked white boxes into the
    # dark skin (owner screenshot, 2026-12-23). Every widget class
    # the window uses is now themed, including the combobox popdown
    # listbox (a separate Tk window the ttk style cannot reach --
    # option_add covers it).
    style.configure("TCombobox", fieldbackground=panel,
                    background=panel, foreground=text,
                    arrowcolor=text, bordercolor=THEME["line"],
                    lightcolor=THEME["line"],
                    darkcolor=THEME["line"])
    style.map("TCombobox",
              fieldbackground=[("readonly", panel),
                               ("disabled", panel)],
              foreground=[("readonly", text), ("disabled", "#777777")],
              background=[("active", "#3d3d3d")],
              arrowcolor=[("disabled", "#777777")])
    style.configure("TEntry", fieldbackground=panel, foreground=text,
                    insertcolor=text, bordercolor=THEME["line"],
                    lightcolor=THEME["line"],
                    darkcolor=THEME["line"])
    style.map("TEntry", fieldbackground=[("focus", panel),
                                         ("disabled", panel)],
              foreground=[("disabled", "#777777")])
    style.configure("TCheckbutton", background=panel, foreground=text,
                    indicatorbackground=panel,
                    indicatorforeground=text)
    style.map("TCheckbutton",
              background=[("active", panel)],
              foreground=[("disabled", "#777777")],
              indicatorbackground=[("selected", THEME["inferred"]),
                                   ("active", panel)],
              indicatorforeground=[("selected", "#000000")])
    style.configure("TScrollbar", background=panel, troughcolor=bg,
                    bordercolor=THEME["line"], arrowcolor=text)
    style.map("TScrollbar", background=[("active", "#3d3d3d")])
    style.configure("TSpinbox", fieldbackground=panel,
                    background=panel, foreground=text,
                    arrowcolor=text, bordercolor=THEME["line"])
    root.option_add("*TCombobox*Listbox.background", panel)
    root.option_add("*TCombobox*Listbox.foreground", text)
    root.option_add("*TCombobox*Listbox.selectBackground", "#3d3d3d")
    root.option_add("*TCombobox*Listbox.selectForeground", text)
    root.configure(bg=bg)


class _ToolTip:
    """Plain tooltip: shows a control's does/next text on hover
    (Dec 29 item 3)."""

    def __init__(self, widget, text):
        self.widget = widget
        self.text = text
        self.tip = None
        widget.bind("<Enter>", self._show, add="+")
        widget.bind("<Leave>", self._hide, add="+")

    def _show(self, _event=None):
        if self.tip is not None or not self.text:
            return
        import tkinter as tk
        x = self.widget.winfo_rootx() + 12
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 4
        self.tip = tk.Toplevel(self.widget)
        self.tip.wm_overrideredirect(True)
        self.tip.wm_geometry("+%d+%d" % (x, y))
        tk.Label(self.tip, text=self.text, justify="left",
                 wraplength=340, bg="#2a2a30", fg="#e8e8ec",
                 relief="solid", borderwidth=1, padx=6, pady=4).pack()

    def _hide(self, _event=None):
        if self.tip is not None:
            self.tip.destroy()
            self.tip = None


def attach_tooltip(widget, control_id):
    from . import controls as _controls
    try:
        text = _controls.control_tooltip(control_id)
    except KeyError:
        return widget
    _ToolTip(widget, text)
    return widget


class DiagnoserApp:
    def __init__(self, root):
        import tkinter as tk
        import tkinter.ttk as ttk
        from tkinter import filedialog, messagebox
        self.tk, self.ttk = tk, ttk
        self.filedialog, self.messagebox = filedialog, messagebox
        self.root = root
        self.home = ensure_runtime_files()
        # Round 3, item 2: first-run preparation happens BEFORE the
        # dataset is opened -- persistent dirs are created, storage
        # writability is validated, a corrupt dataset DB is
        # quarantined (never silently used, never a crash), and any
        # missing prerequisite is reported to the operator in the
        # home panel.
        from . import startup
        self.startup_report = startup.prepare_home(self.home)
        startup.write_startup_log(self.home, self.startup_report)
        try:
            self.conn = cli.ensure_db(self.home / "data" / "cartdiag.db")
            self.startup_error = None
        except Exception as exc:  # noqa: BLE001 -- shown, not hidden
            self.conn = None
            self.startup_error = "%s: %s" % (type(exc).__name__, exc)
        self.vm = guivm.AppViewModel(conn=self.conn)
        self.vm.startup_report = self.startup_report
        self.results = queue.Queue()
        self.watch_seen = {}
        self.watching = False
        # Round 2, items 1+3: the map view is a viewport transform
        # over the shared diagram model (fit is None = fit-to-view;
        # zoom/pan produce explicit transforms; selection and the
        # evidence filter are view state only, never model state).
        self._view_t = None
        self._selection = None
        self._efilter = viewport.EvidenceFilter()
        self._metrics = None
        self._drag = None
        self._drag_moved = False
        self._redraw_pending = False
        root.title("Cart Diagnoser")
        root.geometry("1360x800")
        root.minsize(1024, 640)
        _apply_theme(root)
        self._build()
        self._redraw_map()
        self.root.after(120, self._drain)

    def _ctl_button(self, parent, control_id, command, **pack_kw):
        from . import controls as _controls
        btn = self.ttk.Button(
            parent, text=_controls.control_label(control_id),
            command=command)
        btn.pack(**pack_kw)
        attach_tooltip(btn, control_id)
        return btn

    # -- layout ---------------------------------------------------------
    def _build(self):
        tk, ttk = self.tk, self.ttk
        root = self.root
        left = ttk.Frame(root, style="Panel.TFrame", width=240)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        # Round 3, item 2: the opening panel answers three questions
        # -- what can I do now, what needs connecting/selecting,
        # what happens next -- before anything else.
        home_model = self.vm.home_model(self.home)
        ttk.Label(left, text="Cart Diagnoser",
                  style="Panel.TLabel",
                  font=("Segoe UI", 12, "bold")).pack(
                      anchor="w", padx=10, pady=(10, 2))
        self._ctl_button(left, "new_scan", self._open_new_scan,
                         fill="x", padx=10, pady=(2, 2))
        ttk.Label(left, text=home_model["new_scan_hint"],
                  style="Panel.TLabel", wraplength=218,
                  justify="left").pack(anchor="w", padx=10)
        ttk.Label(left, text=home_model["electrical_note"],
                  style="Panel.TLabel", wraplength=218,
                  justify="left").pack(anchor="w", padx=10,
                                       pady=(4, 0))
        self._ctl_button(left, "diagnose_dump", self._open_file,
                         fill="x", padx=10, pady=(6, 2))
        ttk.Label(left, text=home_model["primary_hint"],
                  style="Panel.TLabel", wraplength=218,
                  justify="left").pack(anchor="w", padx=10)
        rs = home_model["reader_status"]
        ttk.Label(left, text="Reader: %s" % rs["detail"],
                  style="Panel.TLabel", wraplength=218,
                  justify="left").pack(anchor="w", padx=10,
                                       pady=(6, 0))
        ttk.Label(left, text=home_model["native_note"],
                  style="Panel.TLabel", wraplength=218,
                  justify="left").pack(anchor="w", padx=10,
                                       pady=(4, 0))
        problems = list(home_model["problems"])
        if self.startup_error:
            problems.append({"code": "dataset_open_failed",
                             "message": self.startup_error})
        for prob in problems:
            ttk.Label(left, text="Setup: %s" % prob["message"],
                      style="Panel.TLabel", wraplength=218,
                      justify="left").pack(anchor="w", padx=10,
                                           pady=(4, 0))
        if home_model["recent_cases"]:
            ttk.Label(left, text="Recent cases (double-click to "
                                 "reopen)",
                      style="Panel.TLabel").pack(anchor="w", padx=10,
                                                  pady=(8, 0))
            self.recent_list = tk.Listbox(
                left, bg=THEME["panel"], fg=THEME["text"],
                selectbackground="#3d3d3d", height=4, borderwidth=0)
            self.recent_list.pack(fill="x", padx=10, pady=2)
            self._recent_ids = []
            for entry in home_model["recent_cases"]:
                self.recent_list.insert(
                    "end", "#%s %s" % (entry["case_id"],
                                        entry["title"]))
                self._recent_ids.append(entry["case_id"])
            self.recent_list.bind("<Double-Button-1>",
                                  self._reopen_recent)
        ttk.Label(left, text="Case / Acquisition",
                  style="Panel.TLabel",
                  font=("Segoe UI", 11, "bold")).pack(
                      anchor="w", padx=10, pady=(10, 4))
        ttk.Label(left, text="Vendor acquisition (guided fallback)",
                  style="Panel.TLabel").pack(
                      anchor="w", padx=10)
        self.reader_var = tk.StringVar(
            value=(self.vm.available_readers() or ["fake"])[0])
        _reader_cb = ttk.Combobox(
            left, textvariable=self.reader_var,
            values=self.vm.available_readers(), state="readonly")
        _reader_cb.pack(fill="x", padx=10)
        attach_tooltip(_reader_cb, "reader_select")
        self._ctl_button(left, "connect_reader", self._connect,
                         fill="x", padx=10, pady=4)
        ttk.Label(left, text="Family", style="Panel.TLabel").pack(
            anchor="w", padx=10, pady=(8, 0))
        self.family_var = tk.StringVar(value="genesis")
        _family_cb = ttk.Combobox(
            left, textvariable=self.family_var,
            values=sorted(guivm.FAMILY_LABELS), state="readonly")
        _family_cb.pack(fill="x", padx=10)
        attach_tooltip(_family_cb, "family_select")
        self.family_var.trace_add(
            "write", lambda *_: self.vm.on_family_selected(
                self.family_var.get()))
        self.dead_var = tk.BooleanVar(value=True)
        _dead_cb = ttk.Checkbutton(
            left, text="Known-dead cart (manual size default)",
            variable=self.dead_var)
        _dead_cb.pack(anchor="w", padx=10, pady=6)
        attach_tooltip(_dead_cb, "known_dead")
        ttk.Label(left, text="Watch folder (vendor dumps)",
                  style="Panel.TLabel").pack(anchor="w", padx=10,
                                             pady=(8, 0))
        self.folder_var = tk.StringVar(
            value=str(Path.home() / "Downloads"))
        ttk.Entry(left, textvariable=self.folder_var).pack(
            fill="x", padx=10)
        self._ctl_button(left, "watch_toggle",
                         self._toggle_watch, fill="x", padx=10,
                         pady=4)
        self._ctl_button(left, "open_dump", self._open_file,
                         fill="x", padx=10, pady=4)
        ttk.Label(left, text="Dumps seen", style="Panel.TLabel").pack(
            anchor="w", padx=10, pady=(8, 0))
        self.dump_list = tk.Listbox(
            left, bg=THEME["panel"], fg=THEME["text"],
            selectbackground="#3d3d3d", height=9, borderwidth=0)
        self.dump_list.pack(fill="both", expand=True, padx=10, pady=4)
        self.dump_list.bind("<<ListboxSelect>>", self._on_dump_select)
        self._ctl_button(left, "save_probe_sheet",
                         self._save_probe_sheet, fill="x", padx=10,
                         pady=4)
        self._ctl_button(left, "export_schematic",
                         self._export_svg, fill="x", padx=10,
                         pady=(0, 10))

        right = ttk.Frame(root, style="Panel.TFrame", width=320)
        right.pack(side="right", fill="y")
        right.pack_propagate(False)
        ttk.Label(right, text="Findings", style="Panel.TLabel",
                  font=("Segoe UI", 11, "bold")).pack(
                      anchor="w", padx=10, pady=(10, 4))
        self.findings_text = tk.Text(
            right, bg=THEME["panel"], fg=THEME["text"], wrap="word",
            borderwidth=0, font=("Consolas", 9))
        self.findings_text.pack(fill="both", expand=True, padx=10,
                                pady=(0, 10))

        bottom = ttk.Frame(root)
        bottom.pack(side="bottom", fill="x")
        self.progress = ttk.Progressbar(bottom, mode="indeterminate")
        self.progress.pack(fill="x", padx=8, pady=(6, 0))
        self.status_var = tk.StringVar(value="Ready.")
        # Round 2, item 1: the status line is a proper wrapping
        # status REGION, not a single-line label -- long verdicts
        # (pin selections, partial-acquisition summaries) used to
        # run off the window edge. wraplength tracks the live
        # window width via the frame's Configure event.
        self.status_label = ttk.Label(
            bottom, textvariable=self.status_var, justify="left",
            anchor="nw", wraplength=1100)
        self.status_label.pack(fill="x", padx=8, pady=(2, 6))

        def _status_wrap(event):
            if event.width > 40:
                self.status_label.configure(
                    wraplength=max(200, event.width - 16))

        bottom.bind("<Configure>", _status_wrap)

        centre = ttk.Frame(root)
        centre.pack(side="left", fill="both", expand=True)
        toolbar = ttk.Frame(centre, style="Panel.TFrame")
        toolbar.pack(side="top", fill="x")
        self._ctl_button(toolbar, "fit_view", self._reset_view,
                         side="left", padx=4, pady=3)
        self._ctl_button(toolbar, "zoom_in",
                         lambda: self._zoom_step(1.25),
                         side="left", padx=2, pady=3)
        self._ctl_button(toolbar, "zoom_out",
                         lambda: self._zoom_step(0.8),
                         side="left", padx=2, pady=3)
        self.hide_unverified_var = tk.BooleanVar(value=False)
        _hide_cb = ttk.Checkbutton(
            toolbar, text="Hide unverified routes",
            variable=self.hide_unverified_var,
            command=self._apply_evidence_filter)
        _hide_cb.pack(side="left", padx=6, pady=3)
        attach_tooltip(_hide_cb, "hide_unverified")
        self.dim_inferred_var = tk.BooleanVar(value=False)
        _dim_cb = ttk.Checkbutton(
            toolbar, text="Dim photo-inferred",
            variable=self.dim_inferred_var,
            command=self._apply_evidence_filter)
        _dim_cb.pack(side="left", padx=2, pady=3)
        attach_tooltip(_dim_cb, "dim_inferred")
        self.canvas = tk.Canvas(centre, bg=THEME["bg"],
                                highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<MouseWheel>", self._on_wheel)
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.canvas.bind("<Configure>", self._on_canvas_configure)

    # -- map ------------------------------------------------------------
    def _live_metrics(self):
        if self._metrics is None:
            try:
                self._metrics = viewport.TkMetrics()
            except Exception:
                self._metrics = viewport.default_metrics()
        return self._metrics

    def _redraw_map(self):
        w = max(400, self.canvas.winfo_width())
        h = max(300, self.canvas.winfo_height())
        prims = render_map(self.vm.map_vm, width=w, height=h,
                           transform=self._view_t,
                           selection=self._selection,
                           evidence_filter=self._efilter,
                           metrics=self._live_metrics())
        c = self.canvas
        c.delete("all")
        for p in prims:
            tags = tuple(p.get("tags", ()))
            if p["kind"] == "rect":
                c.create_rectangle(*p["coords"], fill=p.get("fill", ""),
                                   outline=p.get("outline", ""),
                                   tags=tags)
            elif p["kind"] == "line":
                kwargs = {"fill": p.get("fill", ""), "tags": tags}
                if p.get("width"):
                    kwargs["width"] = p["width"]
                if p.get("dash"):
                    kwargs["dash"] = tuple(p["dash"])
                c.create_line(*p["coords"], **kwargs)
            elif p["kind"] == "oval":
                c.create_oval(*p["coords"], fill=p.get("fill", ""),
                              outline=p.get("outline", ""), tags=tags)
            elif p["kind"] == "text":
                size = p.get("size") or 10
                # Negative size = exact pixels, matching the
                # renderer's layout math at any tk scaling.
                font=("Segoe UI", -max(8, int(round(size))))
                if p.get("bold"):
                    font = font + ("bold",)
                c.create_text(
                    p["coords"][0], p["coords"][1],
                    text=p.get("text", ""), fill=p.get("fill", ""),
                    font=font, tags=tags)

    def _on_canvas_configure(self, _event):
        # Containment is recomputed on every resize: the renderer
        # re-fits (or re-applies the view transform) to the new
        # viewport. Debounced through after_idle.
        if self._redraw_pending:
            return
        self._redraw_pending = True

        def _go():
            self._redraw_pending = False
            self._redraw_map()

        self.root.after_idle(_go)

    def _base_transform(self):
        w = max(400, self.canvas.winfo_width())
        h = max(300, self.canvas.winfo_height())
        return fit_transform_for(self.vm.map_vm, w, h,
                                 metrics=self._live_metrics())

    def _zoom_step(self, factor):
        if self._view_t is None:
            self._view_t = self._base_transform()
        w = max(400, self.canvas.winfo_width())
        h = max(300, self.canvas.winfo_height())
        self._view_t = viewport.zoom(self._view_t, factor,
                                     center=(w / 2, h / 2))
        self._redraw_map()

    def _reset_view(self):
        # Fit-to-view; selection and evidence context are preserved
        # (reset is a view transform only).
        self._view_t = None
        self._redraw_map()

    def _apply_evidence_filter(self):
        hide = (frozenset({"unverified"})
                if self.hide_unverified_var.get() else frozenset())
        dim = (frozenset({"photo_inferred"})
               if self.dim_inferred_var.get() else frozenset())
        self._efilter = viewport.EvidenceFilter(deemphasize=dim,
                                                hide=hide)
        self._redraw_map()

    def _on_wheel(self, event):
        self._zoom_step(1.1 if event.delta > 0 else 0.9)

    def _on_press(self, event):
        self._drag = (event.x, event.y)
        self._drag_moved = False

    def _on_drag(self, event):
        if self._drag:
            dx = event.x - self._drag[0]
            dy = event.y - self._drag[1]
            if dx or dy:
                self._drag_moved = True
                if self._view_t is None:
                    self._view_t = self._base_transform()
                self._view_t = viewport.pan(self._view_t, dx, dy)
                self._redraw_map()
            self._drag = (event.x, event.y)

    def _on_release(self, event):
        was_drag = self._drag_moved
        self._drag = None
        self._drag_moved = False
        if was_drag:
            return
        item = self.canvas.find_withtag("current")
        if item:
            tags = self.canvas.gettags(item[0])
            pin = [t for t in tags
                   if t.startswith("pin_") and t[4:].isdigit()]
            if pin:
                self._select_pin(int(pin[0][4:]))

    def _select_pin(self, number):
        vm = self.vm.map_vm
        model = model_for(vm)
        if model is None:
            return
        try:
            self._selection = viewport.select_pin(model, number)
        except ValueError:
            return
        pin = model.pin(number)
        nets = pin_net_details(vm.geometry, number)
        detail = ", ".join(nets) or (
            pin.signal_name if pin is not None else "no recorded nets")
        faulty = number in vm.faulty_pins
        self.status_var.set(
            "Pin %d (%s side): %s%s" % (
                number,
                pin.package_side if pin is not None else "?",
                detail,
                " -- IN FAULT CLUSTER" if faulty else ""))
        self._redraw_map()

    # -- New Scan walkthrough (Dec 29 item 2) ----------------------
    def _open_new_scan(self):
        tk, ttk = self.tk, self.ttk
        model = self.vm.new_scan_model()
        steps = model["steps"]
        win = tk.Toplevel(self.root)
        win.title("New scan -- vendor-app walkthrough")
        win.geometry("560x460")
        idx = {"i": 0}
        title_var = tk.StringVar()
        body_var = tk.StringVar()
        next_var = tk.StringVar()
        prog_var = tk.StringVar()
        title_lbl = ttk.Label(win, textvariable=title_var,
                              font=("Segoe UI", 12, "bold"))
        title_lbl.pack(anchor="w", padx=14, pady=(12, 4))
        ttk.Label(win, textvariable=prog_var).pack(
            anchor="w", padx=14)
        ttk.Label(win, textvariable=body_var, wraplength=520,
                  justify="left").pack(anchor="w", padx=14,
                                       pady=(8, 4))
        ttk.Label(win, textvariable=next_var, wraplength=520,
                  justify="left").pack(anchor="w", padx=14, pady=4)
        # Manual-size recovery controls (item 4): shown on the
        # recovery step; re-validates the picked file.
        rec = ttk.Frame(win)
        rec.pack(fill="x", padx=14, pady=(10, 0))
        ttk.Label(rec, text="Manual size (KB):").pack(side="left")
        size_var = tk.StringVar(value="512")
        ttk.Entry(rec, textvariable=size_var, width=8).pack(
            side="left", padx=6)
        rec_status = tk.StringVar(
            value="Recovery: pick the file the vendor app made "
                  "with that manual size, then re-validate it.")
        ttk.Label(win, textvariable=rec_status, wraplength=520,
                  justify="left").pack(anchor="w", padx=14, pady=4)

        def _revalidate():
            path = self.filedialog.askopenfilename(
                title="Pick the manual-size dump to re-validate",
                filetypes=[("ROM dumps",
                            "*.md *.bin *.z64 *.rom"),
                           ("All files", "*.*")])
            if not path:
                return
            try:
                expected = int(size_var.get()) * 1024
            except ValueError:
                rec_status.set("Type the manual size in KB first.")
                return
            result = self.vm.recover_with_manual_size(
                path, expected)
            rec_status.set(self.vm.status)
            self.status_var.set(tk_safe(self.vm.status))

        btn_row = ttk.Frame(win)
        btn_row.pack(side="bottom", fill="x", padx=14, pady=12)

        def _show():
            step = steps[idx["i"]]
            title_var.set(step["title"])
            body_var.set(step["instruction"])
            next_var.set("What happens next: "
                         + step["what_happens_next"])
            prog_var.set("Step %d of %d" % (idx["i"] + 1,
                                            len(steps)))

        def _next():
            if idx["i"] < len(steps) - 1:
                idx["i"] += 1
                _show()

        def _back():
            if idx["i"] > 0:
                idx["i"] -= 1
                _show()

        self._ctl_button(btn_row, "walkthrough_back", _back,
                         side="left", padx=2)
        self._ctl_button(btn_row, "walkthrough_next", _next,
                         side="left", padx=2)
        self._ctl_button(btn_row, "manual_size_revalidate",
                         _revalidate, side="left", padx=8)
        _show()

    # -- acquisition / diagnosis -----------------------------------------
    def _connect(self):
        rid = self.reader_var.get()
        try:
            self.vm.select_reader(rid)
        except Exception as exc:
            self.messagebox.showerror("Reader", str(exc))
            return
        if self.vm.connect_first_device():
            self.vm.on_family_selected(self.family_var.get())
        self.status_var.set(tk_safe(self.vm.status))
        self._redraw_map()

    def _toggle_watch(self):
        self.watching = not self.watching
        if self.watching:
            self.status_var.set("Watching %s" % self.folder_var.get())
            self.root.after(WATCH_INTERVAL_MS, self._poll_watch)

    def _poll_watch(self):
        if not self.watching:
            return
        for path in scan_folder(self.folder_var.get(),
                                self.watch_seen):
            self.dump_list.insert("end", path.name)
            self._paths = getattr(self, "_paths", {})
            self._paths[path.name] = str(path)
        self.root.after(WATCH_INTERVAL_MS, self._poll_watch)

    def _open_file(self):
        path = self.filedialog.askopenfilename(
            title="Open a ROM dump",
            filetypes=[("ROM dumps", "*.md *.bin *.z64 *.rom"),
                       ("All files", "*.*")])
        if path:
            self._start_diagnosis(Path(path))

    def _on_dump_select(self, _event):
        sel = self.dump_list.curselection()
        if not sel:
            return
        name = self.dump_list.get(sel[0])
        path = getattr(self, "_paths", {}).get(name)
        if path:
            self._start_diagnosis(Path(path))

    def _start_diagnosis(self, path):
        self._view_t = None
        self._selection = None
        self.progress.configure(mode="indeterminate")
        self.progress.start(12)
        self.status_var.set("Diagnosing %s..." % path.name)
        worker = threading.Thread(target=self._diagnose_worker,
                                  args=(path,), daemon=True)
        worker.start()

    def _reopen_recent(self, _event):
        sel = self.recent_list.curselection()
        if not sel:
            return
        case_id = self._recent_ids[sel[0]]
        dump = self.vm.recent_case_dump(self.home, case_id)
        if dump is not None:
            self._start_diagnosis(dump)

    def _diagnose_worker(self, path):
        # Round 3, item 1: the worker runs the ONE-ACTION journey
        # (validate -> preserve -> case -> analysis -> visual ->
        # report -> case save -> summary), not a bare byte read.
        try:
            if self.conn is None:
                raise RuntimeError(
                    "dataset unavailable: %s" % self.startup_error)
            result = self.vm.diagnose_file(path, home=self.home)
            self.results.put(("ok", result))
        except Exception as exc:
            self.results.put(("error", str(exc)))

    def _drain(self):
        try:
            kind, payload = self.results.get_nowait()
        except queue.Empty:
            self.root.after(120, self._drain)
            return
        self.progress.stop()
        if kind == "error":
            self.messagebox.showerror("Diagnosis failed", payload)
            self.status_var.set("Diagnosis failed.")
        else:
            ev = self.vm.current_progress
            if ev is not None and ev.total:
                self.progress.configure(mode="determinate",
                                        maximum=ev.total, value=ev.done)
            self.status_var.set(tk_safe(self.vm.status))
            self._show_findings()
            self._redraw_map()
        self.root.after(120, self._drain)

    def _show_findings(self):
        f = self.vm.findings
        lines = []
        if self.vm.summary_text:
            # Round 3, item 4: the ONE completion summary heads the
            # findings panel; the detailed findings follow it.
            lines.append(self.vm.summary_text.rstrip())
            lines.append("")
            lines.append("FINDINGS DETAIL")
            lines.append("---------------")
        if f.board_line:
            lines.append(f.board_line)
        if f.profile_correction:
            c = f.profile_correction
            lines.append(
                "Profile correction: pin count %s -> %s (%s; "
                "affected case: %s)"
                % (c["previous_value"], c["corrected_value"],
                   c["reason"], c["affected_case"]))
        for a in f.continuity_anchors:
            lines.append(
                "Continuity anchor: pin %s (%s) <-> finger %s, "
                "~0.5 ohm (continuity-verified)"
                % (a["pin"], a["signal"], a["finger"]))
        if f.verdict:
            lines.append("")
            lines.append(f.verdict)
        if f.stuck_zero:
            lines.append("")
            lines.append("Stuck at 0: " + ", ".join(f.stuck_zero))
        if f.stuck_one:
            lines.append("Stuck at 1: " + ", ".join(f.stuck_one))
        if f.alias_bits:
            lines.append("Aliased address bits: " + ", ".join(
                "A%d" % b for b in f.alias_bits))
        if f.checksum_line:
            lines.append(f.checksum_line)
        if f.candidates:
            lines.append("")
            lines.append("Catalogue candidates (%s) (ranking scores "
                         "-- similarity, not probabilities):"
                         % (f.identification_state or ""))
            for c in f.candidates[:5]:
                if c.get("agreement") is None:
                    lines.append("  %s -- exact (registered "
                                 "fingerprint)" % c["name"])
                else:
                    lines.append("  %s -- %.3f" % (c["name"],
                                                   c["agreement"]))
        if f.claims:
            lines.append("")
            lines.append("Board claims (authorized):")
            lines.extend("  " + t for t in f.claims)
        if f.claim_rejections:
            lines.append("")
            lines.append("Withheld claims:")
            for r in f.claim_rejections:
                lines.append("  %s: %s" % (r["claim_id"],
                                           r["reason_code"]))
        if f.next_steps:
            lines.append("")
            lines.append("Next steps:")
            lines.extend("  - " + s for s in f.next_steps)
        self.findings_text.delete("1.0", "end")
        self.findings_text.insert("1.0", tk_safe("\n".join(lines)))

    # -- exports ----------------------------------------------------------
    def _save_probe_sheet(self):
        if self.vm.probe_sheet() is None:
            self.messagebox.showinfo(
                "Probe sheet", "Diagnose a dump first.")
            return
        path = self.filedialog.asksaveasfilename(
            title="Save probe sheet", defaultextension=".md",
            filetypes=[("Markdown", "*.md"), ("HTML", "*.html")])
        if path:
            if path.endswith(".html"):
                Path(path).write_text(self.vm.probe_sheet_html(),
                                      encoding="utf-8")
            else:
                Path(path).write_text(self.vm.probe_sheet_text(),
                                      encoding="utf-8")

    def _export_svg(self):
        svg = self.vm.schematic_svg()
        if svg is None:
            self.messagebox.showinfo(
                "Schematic",
                "No established board for this case: nothing to "
                "export. Candidate pinouts are never exported from "
                "the live map.")
            return
        path = self.filedialog.asksaveasfilename(
            title="Save schematic SVG", defaultextension=".svg",
            filetypes=[("SVG", "*.svg")])
        if path:
            Path(path).write_text(svg, encoding="utf-8")


def launch(smoke=False):
    import tkinter as tk
    home = ensure_runtime_files()
    root = tk.Tk()
    app = DiagnoserApp(root)
    if smoke:
        marker = home / "gui-smoke-ok.txt"

        def _finish():
            marker.write_text("gui ok\n", encoding="utf-8")
            root.destroy()

        root.after(4000, _finish)
    root.mainloop()
    return app


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    launch(smoke="--gui-smoke" in argv)
