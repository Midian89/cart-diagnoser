"""Round 2 harness-evidence regression: pixel-exact text.

The first round-2 screenshot run (tk scaling 1.5 / 2.0) showed pin
labels colliding and items out of bounds even though the headless
viewport gates passed: the layout measures and places text in
exact pixels, but Tk point-size fonts are rescaled by the tk
scaling factor at render time, so the canvas drew text up to 2x
larger than the layout measured. The fix is pixel units
(negative font sizes) in BOTH the measuring metrics and the GUI's
canvas text creation. These static gates pin that convention
(the live behaviour is proven by the round-2 harness audits).
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_tk_metrics_measures_in_pixel_units():
    src = (ROOT / "src" / "cartdiag" / "viewport.py").read_text()
    assert "size=-max(1, key[0])" in src


def test_gui_draws_canvas_text_in_pixel_units():
    src = (ROOT / "src" / "cartdiag" / "gui.py").read_text()
    assert 'font=("Segoe UI", -max(8, int(round(size))))' in src
