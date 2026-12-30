"""Round 1, item 7a gate (static half): no default light widget
may leak through the dark skin.

The shipped V2 GUI showed the Reader/Family comboboxes (and the
watch-folder entry) as light default widgets against the dark
theme. The fix lives in gui._apply_theme: every widget class the
window uses must be explicitly styled with the theme palette, and
the combobox popdown listbox (which ttk styles cannot reach) must
be covered by option_add. This test pins that coverage so a future
widget added without a style fails loudly. The visual half of the
gate is the PC screenshot harness (scripts/gui_states.ps1).
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GUI_PY = ROOT / "src" / "cartdiag" / "gui.py"

WIDGET_CLASSES_USED = {
    "TFrame", "Panel.TFrame", "TLabel", "Panel.TLabel", "Title.TLabel",
    "TButton", "TCombobox", "TEntry", "TCheckbutton",
    "Horizontal.TProgressbar", "TScrollbar",
}


def _theme_source():
    tree = ast.parse(GUI_PY.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_apply_theme":
            return ast.get_source_segment(
                GUI_PY.read_text(encoding="utf-8"), node)
    raise AssertionError("_apply_theme not found in gui.py")


def test_every_used_widget_class_is_themed():
    src = _theme_source()
    for cls in WIDGET_CLASSES_USED:
        assert ('"%s"' % cls) in src, \
            f"{cls} is used by the window but not styled in _apply_theme"


def test_combobox_popdown_listbox_is_themed():
    src = _theme_source()
    assert "*TCombobox*Listbox.background" in src
    assert "*TCombobox*Listbox.foreground" in src
    assert "*TCombobox*Listbox.selectBackground" in src


def test_field_widgets_use_panel_fieldbackground():
    src = _theme_source()
    # The leak was fieldbackground: combobox and entry must pin it
    # to the panel colour, including the readonly combobox state.
    assert src.count("fieldbackground=panel") >= 2
    assert '("readonly", panel)' in src


def test_tk_safe_neutralizes_nul_and_control_bytes():
    # Round 1 harness finding: the Red Zone verdict quotes ROM
    # header bytes containing NULs; Tcl strings end at the first
    # NUL, so the findings panel silently truncated mid-verdict
    # (364 of ~2,100 chars). tk_safe is the display-layer fix.
    import sys
    sys.path.insert(0, str(ROOT / "src"))
    from cartdiag.gui import tk_safe
    raw = "header 'E\x00A\x07G\x1b' tail\nnext\tline"
    out = tk_safe(raw)
    assert "\x00" not in out and "\x07" not in out and "\x1b" not in out
    # Round 2, item 4 SUPERSEDES the Round 1 '.' rendering: control
    # bytes now render in the central sanitizer's escaped form
    # (\xNN), identical on every surface -- the '.' form made
    # distinct byte strings render identical, which item 4
    # prohibits. Newlines/tabs survive per-line for layout.
    assert out == "header 'E\\x00A\\x07G\\x1B' tail\nnext\\x09line"
    assert tk_safe("") == ""
    assert tk_safe(None) is None
    assert tk_safe("plain text") == "plain text"
