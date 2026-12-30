"""Dec 29 rollout, Phase A: the closed five items.

1. 171-5703 corrected 42 -> 40 pins with visible correction
   metadata, continuity anchors, and the corrected cluster.
2. New Scan walkthrough from the home screen, in order.
3. Control labelling: every control says what it does and what
   happens next.
4. Acquisition recovery inside the flow: guided manual-size step
   with re-validation.
5. Honest acquisition failure states + electrical stages shown
   unavailable, never passed.
"""
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from cartdiag import boarddata, controls, newscan  # noqa: E402


# ------------------------------------------------------------- item 1

def test_board_record_is_40_pins():
    assert len(boarddata.ROM_SIG) == 40
    assert len(boarddata.JOIN) == 40
    assert max(boarddata.ROM_SIG) == 40
    # Task-specified corrected pins.
    assert [boarddata.ROM_SIG[p] for p in range(22, 30)] == [
        "D4", "D12", "D5", "D13", "D6", "D14", "D7", "D15"]
    assert boarddata.ROM_SIG[32] == "A16w"   # dead
    assert boarddata.ROM_SIG[33] == "A15w"   # LIVE control
    assert boarddata.ROM_SIG[34] == "A14w"   # dead
    assert boarddata.ROM_SIG[35] == "A13w"   # dead
    assert boarddata.ROM_SIG[30] == "GND"
    assert boarddata.ROM_SIG[31] == "BYTE"
    assert boarddata.ROM_SIG[21] == "Vcc"
    # Geometry: 20 pins per row, pin 40 at the left of the top row.
    assert boarddata.pin_side(20) == "bottom"
    assert boarddata.pin_side(21) == "top"
    assert boarddata.pin_position(40) == 1
    assert boarddata.pin_position(21) == 20


def test_correction_metadata_is_explicit():
    c = boarddata.PROFILE_CORRECTION
    assert c["previous_value"] == 42
    assert c["corrected_value"] == 40
    assert "physical package verification" in c["reason"]
    assert c["date"] == "2026-12-25"
    assert c["affected_case"] == "Batman"


def test_continuity_anchors():
    anchors = {(a["pin"], a["finger"])
               for a in boarddata.CONTINUITY_ANCHORS}
    assert anchors == {(40, "B4"), (30, "B32"), (12, "B16")}
    for a in boarddata.CONTINUITY_ANCHORS:
        assert a["status"] == "continuity_verified"
    # The OE anchor's join agrees with the anchor finger.
    assert boarddata.JOIN[12] == (16, "B", "CAS0")
    assert boarddata.JOIN[40] == (4, "B", "A9")


def test_dead_route_pin_sets_corrected():
    assert boarddata.STRAIGHT_ROUTE_PINS == (22, 24, 26, 28, 32, 34, 35)
    assert boarddata.VIA_ROUTE_PINS == (23, 25, 27, 29)


# ------------------------------------------------------------- item 2

def test_new_scan_walkthrough_in_order():
    model = newscan.new_scan_model()
    assert model["entry_label"] == "New scan"
    ids = [s["id"] for s in model["steps"]]
    assert ids == ["connect_reader", "insert_cart",
                   "start_vendor_app", "check_vendor_config",
                   "power_cycle", "confirm_family_tab",
                   "choose_read_mode", "start_and_watch",
                   "validate_output", "manual_size_recovery",
                   "diagnose"]
    for s in model["steps"]:
        assert s["instruction"] and s["what_happens_next"]


def test_home_model_has_new_scan_entry(tmp_path):
    from cartdiag import guivm
    vm = guivm.AppViewModel(conn=None)
    model = vm.home_model(tmp_path)
    assert model["new_scan_action"] == "New scan"
    assert model["new_scan_steps"][0]["id"] == "connect_reader"
    assert model["electrical_note"] == \
        newscan.ELECTRICAL_UNAVAILABLE_TEXT


# ------------------------------------------------------------- item 3

def test_every_control_labelled():
    for cid, c in controls.CONTROL_LABELS.items():
        assert c["label"], cid
        assert c["does"], cid
        assert c["next"], cid
        tip = controls.control_tooltip(cid)
        assert c["does"] in tip and c["next"] in tip


def test_gui_controls_all_covered():
    gui_src = (SRC / "cartdiag" / "gui.py").read_text()
    for cid in ("new_scan", "diagnose_dump", "connect_reader",
                "watch_toggle", "open_dump", "save_probe_sheet",
                "export_schematic", "fit_view", "zoom_in",
                "zoom_out", "walkthrough_next", "walkthrough_back",
                "manual_size_revalidate"):
        assert cid in controls.CONTROL_LABELS
        assert '"%s"' % cid in gui_src


# ------------------------------------------------------------- item 4

def test_manual_size_recovery_revalidation(tmp_path):
    good = tmp_path / "dump.bin"
    good.write_bytes(b"\xAA" * 524288)
    r = newscan.revalidate_manual_dump(good, 524288)
    assert r["status"] == "complete"
    assert r["artifact"].complete is True
    assert r["category"] == "successful"

    wrong = tmp_path / "wrong.bin"
    wrong.write_bytes(b"\xAA" * 1000)
    r = newscan.revalidate_manual_dump(wrong, 524288)
    assert r["status"] == "invalid_output"
    assert r["failure_reason"] == "wrong_size"
    assert r["artifact"].complete is False

    empty = tmp_path / "empty.bin"
    empty.write_bytes(b"")
    r = newscan.revalidate_manual_dump(empty, 524288)
    assert r["status"] == "invalid_output"
    assert r["failure_reason"] == "zero_byte"

    r = newscan.revalidate_manual_dump(tmp_path / "nope.bin", 524288)
    assert r["status"] == "failed"
    assert r["failure_reason"] == "file_missing"


def test_guided_manual_size_steps():
    g = newscan.guided_manual_size_recovery(524288)
    assert g["expected_size_kb"] == 512
    assert any("512 KB" in s for s in g["steps"])
    assert "re-validate" in g["what_happens_next"]


def test_guivm_manual_size_recovery(tmp_path):
    from cartdiag import guivm
    vm = guivm.AppViewModel(conn=None)
    f = tmp_path / "d.bin"
    f.write_bytes(b"\x00" * 2048)
    r = vm.recover_with_manual_size(f, 2048)
    assert r["status"] == "complete"
    r = vm.recover_with_manual_size(f, 4096)
    assert r["status"] == "invalid_output"
    assert "not a cartridge verdict" in vm.status


# ------------------------------------------------------------- item 5

def test_acquisition_classification_never_a_verdict():
    for status, cat in (("complete", "successful"),
                        ("partial", "incomplete"),
                        ("failed", "failed"),
                        ("invalid_output", "failed"),
                        ("cancelled", "failed")):
        c = newscan.classify_acquisition(status)
        assert c["category"] == cat
        assert c["is_cartridge_verdict"] is False
        assert "not a cartridge verdict" in c["text"]


def test_electrical_stages_unavailable_never_passed():
    stages = {s["id"]: s for s in newscan.workflow_stages()}
    for sid in ("passive_survey", "address_response", "read_cycle"):
        assert stages[sid]["status"] == "unavailable"
        assert stages[sid]["passed"] is False
        assert "unavailable" in stages[sid]["detail"]
    for sid in ("identify", "acquire", "analyse", "diagnosis"):
        assert stages[sid]["status"] == "available"


def test_summary_marks_electrical_unavailable():
    from cartdiag import summary as summarymod
    s = summarymod.build_summary(acquisition_status="failed",
                                 acquisition_detail="vendor hang")
    assert s["electrical_interrogation"]["status"] == "unavailable"
    text = summarymod.render_summary_text(s)
    assert "Electrical interrogation: unavailable" in text
    assert "not a cartridge verdict" in s["headline"]
