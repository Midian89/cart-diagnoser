"""Milestone 5 tests: desktop app shell.

The GUI itself needs a display, so tests cover the parts that do
not: module import without side effects, the folder-scan pure
function, the layout->canvas drawing against a fake canvas, app
home resolution, and the headless-diagnose path the packaged
executable is verified with. Visual verification of the real
window happens on the PC via the scheduled-task smoke route and
is reported in BUILD_M5_REPORT.md, not faked here.
"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DUMPS = ROOT / "reference-dumps"

tk = pytest.importorskip("tkinter")
from cartdiag import gui  # noqa: E402


def test_gui_imports_without_opening_a_window():
    assert hasattr(gui, "DiagnoserApp")
    assert hasattr(gui, "launch")


def test_app_home_env_wins(monkeypatch, tmp_path):
    monkeypatch.setenv("CARTDIAG_HOME", str(tmp_path))
    assert gui.app_home() == tmp_path


def test_scan_folder_detects_new_and_changed(tmp_path):
    (tmp_path / "a.md").write_bytes(b"x" * 10)
    (tmp_path / "b.txt").write_bytes(b"ignored - not a dump suffix")
    seen = {}
    found = gui.scan_folder(tmp_path, seen)
    assert [p.name for p in found] == ["a.md"]
    # Nothing new on a second scan.
    assert gui.scan_folder(tmp_path, seen) == []
    # A size change is a new event.
    (tmp_path / "a.md").write_bytes(b"y" * 20)
    found = gui.scan_folder(tmp_path, seen)
    assert [p.name for p in found] == ["a.md"]


class FakeCanvas:
    def __init__(self):
        self.calls = []
        self.config = {}

    def configure(self, **kw):
        self.config.update(kw)

    def create_rectangle(self, *a, **kw):
        self.calls.append(("rect", a, kw))

    def create_line(self, *a, **kw):
        self.calls.append(("line", a, kw))

    def create_oval(self, *a, **kw):
        self.calls.append(("oval", a, kw))

    def create_text(self, *a, **kw):
        self.calls.append(("text", a, kw))


def test_draw_layout_issues_canvas_items():
    from cartdiag import schematic
    layout = {
        "width": 1760, "height": 900,
        "elements": [
            {"kind": "rect", "x": 0, "y": 0, "w": 10, "h": 10,
             "fill": "rgb(1,2,3)", "stroke": None, "width": 2},
            {"kind": "line", "points": [(0, 0), (5, 5)],
             "stroke": "rgb(9,9,9)", "width": 3, "dash": "8,6"},
            {"kind": "circle", "cx": 5, "cy": 5, "r": 3,
             "fill": "rgb(1,1,1)"},
            {"kind": "text", "x": 1, "y": 2, "text": "D4",
             "size": 18, "fill": "rgb(2,2,2)", "anchor": "middle",
             "weight": "normal", "rotate": -90},
            {"kind": "text", "x": 1, "y": 2, "text": "plain",
             "size": 18, "fill": "rgb(2,2,2)", "anchor": "start",
             "weight": "bold", "rotate": None},
        ],
    }
    canvas = FakeCanvas()
    gui.draw_layout(canvas, layout)
    kinds = [c[0] for c in canvas.calls]
    assert kinds == ["rect", "line", "oval", "text", "text"]
    # The dashed (unresolved) line keeps its dash on canvas.
    assert canvas.calls[1][2]["dash"] == (8, 6)
    assert canvas.config["scrollregion"] == (0, 0, 1760, 900)
    assert schematic is not None


def test_headless_diagnose_end_to_end(monkeypatch, tmp_path):
    monkeypatch.setenv("CARTDIAG_HOME", str(ROOT))
    sys.path.insert(0, str(ROOT / "src"))
    import cartdiag_app
    out = tmp_path / "headless.txt"
    rc = cartdiag_app.headless_diagnose(
        str(DUMPS / "BatmanSG.md"), str(out))
    assert rc == 0
    text = out.read_text()
    assert "D4" in text and "HYPOTHESES" in text
    assert "Common local conductive" in text
