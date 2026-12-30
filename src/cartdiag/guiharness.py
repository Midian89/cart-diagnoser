"""GUI visual-state harness (Round 1, item 7b).

Drives the REAL application window into each visual state the
release must render, at a chosen display scaling, so a capture
script on the PC can screenshot every state and retain the shots
as release artifacts. This module is a test harness, not part of
the product surface: it is reached only via the executable's
--gui-state mode and never from the normal GUI path.

States: no_cartridge, family_detected, redzone (board unresolved,
logical view), batman (board established, mapped cluster),
analysis_in_progress, partial_acquisition, error_recovery.

For each state the harness writes an audit JSON next to the ready
marker: window size, tk scaling factor, every widget's bounding
box with an inside-the-window check (the harness's own clipping /
overlap-geometry check), the map state, the progress mode, and the
status text. The capture script (scripts/gui_states.ps1) reads the
ready marker, screenshots the window, then drops a done file the
harness is polling for.
"""

import json
import time
from pathlib import Path

STATES = (
    "no_cartridge", "family_detected", "redzone", "batman",
    "analysis_in_progress", "partial_acquisition", "error_recovery",
)

# Round 3 curated-evidence states (captured at scale 1.0 into the
# release evidence package; the 21-capture regression set above is
# unchanged).
EXTRA_STATES = (
    "batman_zoomed", "acquisition_failure", "reopened_case",
)


class _RecordingMessageBox:
    """Stands in for tkinter.messagebox inside the harness: error
    states must render, not block on a modal dialog."""

    def __init__(self):
        self.calls = []

    def showerror(self, title, message):
        self.calls.append(("error", title, str(message)))

    def showinfo(self, title, message):
        self.calls.append(("info", title, str(message)))


def _widget_audit(app):
    root = app.root
    root.update_idletasks()
    rx, ry = root.winfo_rootx(), root.winfo_rooty()
    rw, rh = root.winfo_width(), root.winfo_height()
    rows = []
    stack = list(root.winfo_children())
    while stack:
        w = stack.pop()
        stack.extend(w.winfo_children())
        try:
            x = w.winfo_rootx() - rx
            y = w.winfo_rooty() - ry
            ww, hh = w.winfo_width(), w.winfo_height()
        except Exception:
            continue
        if ww <= 1 and hh <= 1:
            continue
        rows.append({
            "class": w.winfo_class(),
            "x": x, "y": y, "w": ww, "h": hh,
            "within_window": bool(
                x >= -2 and y >= -2
                and x + ww <= rw + 2 and y + hh <= rh + 2),
        })
    return {
        "window": {"width": rw, "height": rh},
        "widgets": rows,
        "all_within_window": all(r["within_window"] for r in rows),
        "widget_count": len(rows),
    }


def _canvas_audit(app, state):
    """Round 2, item 7: scene-level checks the widget audit cannot
    see -- every canvas item's bbox against the visible viewport,
    text-item bounds and rendered sizes, pin-label collisions, and
    required object counts per state. The harness produces this
    evidence; it does not certify beauty."""
    canvas = app.canvas
    canvas.update_idletasks()
    vw, vh = canvas.winfo_width(), canvas.winfo_height()
    items = []
    out_of_bounds = []
    text_items = []
    pin_labels = []
    for item in canvas.find_all():
        try:
            bb = canvas.bbox(item)
        except Exception:
            bb = None
        if bb is None:
            continue
        x0, y0, x1, y1 = bb
        within = x0 >= -1 and y0 >= -1 and x1 <= vw + 1 and y1 <= vh + 1
        row = {"id": item, "type": canvas.type(item),
               "bbox": [x0, y0, x1, y1], "within_viewport": within}
        items.append(row)
        # The full-bleed background rectangle is intentionally
        # viewport-sized; its 1px pen bleed is not a violation.
        try:
            is_bg = "bg" in canvas.gettags(item)
        except Exception:
            is_bg = False
        if not within and not is_bg:
            out_of_bounds.append(row)
        if canvas.type(item) == "text":
            text = ""
            size = None
            try:
                text = canvas.itemcget(item, "text")
                font = canvas.itemcget(item, "font")
                # font spec like "{Segoe UI} 9" or "Consolas 10 bold"
                for tok in str(font).replace("{", " ").replace(
                        "}", " ").split():
                    if tok.lstrip("-").isdigit():
                        size = abs(int(tok))
                        break
            except Exception:
                pass
            trow = {"id": item, "text": text[:60], "size": size,
                    "bbox": [x0, y0, x1, y1]}
            text_items.append(trow)
            # Pin labels are the items the renderer tags pin_label;
            # digit-only text also matches edge-slot numbers, which
            # are a different object class (first harness run
            # counted 70 = 40 pins + 30 slots).
            try:
                tags = canvas.gettags(item)
            except Exception:
                tags = ()
            if "pin_label" in tags:
                pin_labels.append(trow)
    collisions = []
    for i in range(len(pin_labels)):
        for j in range(i + 1, len(pin_labels)):
            a, b = pin_labels[i]["bbox"], pin_labels[j]["bbox"]
            if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                collisions.append([pin_labels[i]["text"],
                                   pin_labels[j]["text"]])
    sizes = [t["size"] for t in text_items if t["size"]]
    required = {}
    if state == "batman":
        required = {"pin_labels": 40}
    elif state == "redzone":
        required = {"pin_labels": 0}
    counts = {"canvas_items": len(items), "text_items": len(text_items),
              "pin_labels": len(pin_labels)}
    counts_ok = all(counts[k] == v for k, v in required.items())
    return {
        "viewport": {"width": vw, "height": vh},
        "item_count": len(items),
        "out_of_bounds": out_of_bounds,
        "all_items_within_viewport": not out_of_bounds,
        "text_item_count": len(text_items),
        "min_text_size": min(sizes) if sizes else None,
        "pin_label_count": len(pin_labels),
        "pin_label_collisions": collisions,
        "required_counts": required,
        "counts_ok": counts_ok,
        "counts": counts,
    }


def _diagnose(app, path):
    from . import gui as guimod
    data = Path(path).read_bytes()
    app.vm.diagnose_bytes(data, Path(path).name,
                          dumps_dir=str(app.home / "dumps"))
    app._show_findings()
    app._redraw_map()
    app.status_var.set(guimod.tk_safe(app.vm.status))


def apply_state(app, state):
    """Drive the app into `state`. Returns a small summary dict."""
    from . import gui as guimod
    home = app.home
    dumps = home / "reference-dumps"
    if state == "no_cartridge":
        pass
    elif state == "family_detected":
        app.vm.on_family_selected("genesis")
        app.status_var.set(app.vm.status)
        app._redraw_map()
    elif state == "redzone":
        _diagnose(app, dumps / "RedZone.md")
    elif state == "batman":
        _diagnose(app, dumps / "BatmanSG.md")
    elif state == "analysis_in_progress":
        app.vm.on_family_selected("genesis")
        app.vm.on_dump_acquired("genesis")
        app._redraw_map()
        app.progress.configure(mode="indeterminate")
        app.progress.start(12)
        app.status_var.set("Diagnosing RedZone.md...")
    elif state == "partial_acquisition":
        full = (dumps / "RedZone.md").read_bytes()
        part = full[:524288]
        app.vm.diagnose_bytes(part, "RedZone-partial.md",
                              dumps_dir=str(home / "dumps"))
        app._show_findings()
        app._redraw_map()
        app.status_var.set(guimod.tk_safe(
            "Partial acquisition: 524,288 of 2,097,152 bytes "
            "received (25%); missing ranges are never padded. "
            + app.vm.status))
    elif state == "error_recovery":
        app.messagebox = _RecordingMessageBox()
        app._diagnose_worker(Path(home) / "no-such-dump.md")
        app._drain()
        # _drain reschedules itself; the stub recorded the error.
    elif state == "batman_zoomed":
        _diagnose(app, dumps / "BatmanSG.md")
        app._select_pin(27)
        app._zoom_step(1.6)
        app._redraw_map()
    elif state == "acquisition_failure":
        # Round 3: an acquisition FAILURE state with its recovery
        # actions -- visibly an acquisition outcome, not a diagnosis.
        from cartdiag.readers import ReadRequest
        from cartdiag.readers.fake import FakeReader
        app.vm.reader = FakeReader(connect_fails=True)
        app.vm.reader_id = "fake"
        app.vm.acquire(ReadRequest(family="genesis"))
        app._show_findings()
        app._redraw_map()
        app.status_var.set(guimod.tk_safe(app.vm.status))
    elif state == "reopened_case":
        # Round 3: diagnose (which commits the case package), then
        # reopen the committed case's preserved dump and diagnose
        # it again -- the reopened diagnosis must reproduce.
        first = app.vm.diagnose_file(dumps / "BatmanSG.md", home=home)
        case_id = first["result"]["case_id"]
        dump = app.vm.recent_case_dump(home, case_id)
        app.vm.diagnose_file(dump, home=home)
        app._show_findings()
        app._redraw_map()
        app.status_var.set(guimod.tk_safe(
            "Reopened committed case #%d from the case store. %s"
            % (case_id, app.vm.status)))
    else:
        raise ValueError("unknown harness state: %r" % state)
    return {"state": state, "map_state": app.vm.map_vm.state}


def main(argv=None):
    import sys
    argv = list(sys.argv[1:] if argv is None else argv)

    def _arg(name, default=None):
        return argv[argv.index(name) + 1] if name in argv else default

    state = _arg("--gui-state", "no_cartridge")
    scale = float(_arg("--gui-scale", "1.0"))
    outdir = Path(_arg("--gui-harness-dir", "."))
    outdir.mkdir(parents=True, exist_ok=True)

    import tkinter as tk
    from . import gui as guimod

    home = guimod.ensure_runtime_files()
    root = tk.Tk()
    base_scaling = root.tk.call("tk", "scaling")
    if scale != 1.0:
        root.tk.call("tk", "scaling", base_scaling * scale)
    app = guimod.DiagnoserApp(root)
    if scale != 1.0:
        # Applied AFTER app construction: DiagnoserApp sets its
        # own default geometry, which used to stomp the harness's
        # scaled window back to 1360x800 and squeeze the canvas
        # to 800x262 at scaling 2.0 (round-2 harness evidence).
        root.geometry("%dx%d" % (min(1900, int(1360 * scale)),
                                 min(1150, int(800 * scale))))
        root.update_idletasks()
        root.update()
    summary = apply_state(app, state)
    tag = "%s_%s" % (state, str(scale).replace(".", "p"))
    # A unique title lets the capture script find THIS window even
    # when other Cart Diagnoser windows are open on the desktop.
    root.title("Cart Diagnoser [harness %s]" % tag)
    root.update_idletasks()
    root.update()

    audit = _widget_audit(app)
    audit.update(summary)
    audit["canvas"] = _canvas_audit(app, state)
    audit["scale_factor"] = scale
    audit["tk_scaling"] = root.tk.call("tk", "scaling")
    audit["status_text"] = app.status_var.get()
    try:
        audit["progress_mode"] = str(app.progress.cget("mode"))
    except Exception:
        audit["progress_mode"] = None
    findings_text = app.findings_text.get("1.0", "end")
    audit["findings_chars"] = len(findings_text)
    (outdir / ("findings-%s.txt" % tag)).write_text(
        findings_text, encoding="utf-8")
    (outdir / ("audit-%s.json" % tag)).write_text(
        json.dumps(audit, indent=2), encoding="utf-8")
    (outdir / ("ready-%s.txt" % tag)).write_text(
        "ready\n", encoding="utf-8")

    done = outdir / ("done-%s.txt" % tag)
    deadline = time.time() + 90

    def _poll():
        if done.exists() or time.time() > deadline:
            root.destroy()
            return
        root.after(400, _poll)

    root.after(400, _poll)
    root.mainloop()
    return 0
