"""M2.5 tests: reader layer, wedge monitor, fallback guided flow,
GUI architecture boundaries, headless view models, map renderer.

No display is required anywhere in this file.
"""

import ast
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DUMPS = ROOT / "reference-dumps"
SRC = ROOT / "src"

from cartdiag import cli, guivm, maprender, service  # noqa: E402
from cartdiag.readers import (ReadRequest, registry)  # noqa: E402
from cartdiag.readers.fake import FakeReader  # noqa: E402
from cartdiag.readers.wedgemon import WedgeMonitor, WedgeSample  # noqa: E402
from cartdiag.viewmodels import MapViewModel  # noqa: E402

DEAD_PINS = {22, 23, 24, 25, 26, 27, 28, 29, 32, 34, 35}


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    db = tmp_path_factory.mktemp("m25") / "t.db"
    c = cli.ensure_db(db)
    cli.populate_catalogue(c)
    return c


@pytest.fixture(scope="module")
def redzone():
    return (DUMPS / "RedZone.md").read_bytes()


@pytest.fixture(scope="module")
def batman():
    return (DUMPS / "BatmanSG.md").read_bytes()


# ------------------------------------------------------------------
# Architecture boundaries
# ------------------------------------------------------------------

BANNED_IN_GUI = {"cartdiag.boardlib", "cartdiag.boarddata",
                 "cartdiag.schematic", "cartdiag.probesheet",
                 "cartdiag.report", "sqlite3"}


def _imports(path):
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                mods.add(node.module)
                if node.level:
                    mods.add("cartdiag." + node.module
                             if not node.module.startswith("cartdiag.")
                             else node.module)
    return mods


def test_gui_cannot_import_board_repositories():
    gui_mods = _imports(SRC / "cartdiag" / "gui.py")
    bad = {m for m in gui_mods
           if m in BANNED_IN_GUI or m.startswith("cartdiag.board")}
    assert not bad, f"GUI imports board internals: {bad}"
    for mod in ("guivm.py", "maprender.py"):
        mods = _imports(SRC / "cartdiag" / mod)
        bad = {m for m in mods
               if m.startswith("cartdiag.board")
               or m in ("cartdiag.schematic",)}
        assert not bad, f"{mod} imports board internals: {bad}"


def test_no_platform_to_board_revision_implicit_lookup():
    for name in ("service.py", "gui.py", "guivm.py"):
        src = (SRC / "cartdiag" / name).read_text(encoding="utf-8")
        assert "load_board_context" not in src, name


def test_map_renderer_requires_authorized_map_view_model():
    with pytest.raises(TypeError):
        maprender.render({"state": "board_revision_established",
                          "geometry": {"pins": []}})
    with pytest.raises(TypeError):
        maprender.render(None)
    vm = MapViewModel(state="no_cartridge")
    prims = maprender.render(vm)
    assert prims and prims[0]["kind"] == "rect"


def test_app_builds_with_fallback_removed():
    code = (
        "import sys\n"
        "class Blocker:\n"
        "    def find_spec(self, name, path=None, target=None):\n"
        "        if name == 'cartdiag.readers.fallback':\n"
        "            raise ImportError('blocked: fallback removed')\n"
        "        return None\n"
        "sys.meta_path.insert(0, Blocker())\n"
        "import cartdiag.gui, cartdiag.guivm\n"
        "from cartdiag.readers import registry\n"
        "assert 'vendor-fallback' not in registry.available_readers()\n"
        "assert 'fake' in registry.available_readers()\n"
        "r = registry.create_reader('fake', data=b'\\x00' * 100)\n"
        "evs = list(r.read())\n"
        "assert evs[-1].kind == 'read_completed'\n"
        "print('fallback-removed build OK')\n")
    proc = subprocess.run([sys.executable, "-c", code],
                          cwd=str(SRC), capture_output=True, text=True,
                          timeout=120)
    assert proc.returncode == 0, proc.stderr
    assert "fallback-removed build OK" in proc.stdout


# ------------------------------------------------------------------
# FakeReader
# ------------------------------------------------------------------

def test_fake_reader_complete_read(tmp_path):
    data = bytes(range(256)) * 40
    r = FakeReader(data=data, chunk_size=1024)
    list(r.connect("fake-0"))
    r.configure(ReadRequest(family="genesis", expected_size=len(data),
                            dumps_dir=str(tmp_path),
                            file_stem="game"))
    events = list(r.read())
    kinds = [e.kind for e in events]
    assert kinds[0] == "read_started"
    assert kinds[-1] == "read_completed"
    art = events[-1].artifact
    assert art.complete and art.received_size == len(data)
    assert art.missing_ranges == []
    assert Path(art.path).read_bytes() == data
    assert len(art.sha256) == 64


def test_fake_reader_unplug_partial_artifact(tmp_path):
    data = b"\xAA" * 10000
    r = FakeReader(data=data, chunk_size=1000, fail_after=3500)
    r.configure(ReadRequest(family="genesis", expected_size=len(data),
                            dumps_dir=str(tmp_path), file_stem="g"))
    events = list(r.read())
    last = events[-1]
    assert last.kind == "read_failed"
    art = last.artifact
    assert art is not None and not art.complete and art.partial
    assert art.termination_reason == "unplug"
    assert art.received_size == 3500
    assert art.missing_ranges == [(3500, 10000)]
    # A partial artifact is never renamed to the final dump name.
    assert art.path.endswith(".partial")


# ------------------------------------------------------------------
# Wedge monitor: the corrected ladder
# ------------------------------------------------------------------

def test_wedge_ladder_corrected():
    mon = WedgeMonitor()
    base = dict(file_exists=False, file_size=0, port_occupied=True)
    # 60 s with no file is a STATUS, not a warning: the vendor app
    # writes only at completion (the Red Zone lesson).
    s = mon.evaluate(WedgeSample(elapsed_s=61, **base))
    assert s.level == "status"
    assert "writes only at completion" in s.message
    assert "uncalibrated" in s.message
    s = mon.evaluate(WedgeSample(elapsed_s=181, **base))
    assert s.level == "status" and "Long read" in s.message
    s = mon.evaluate(WedgeSample(elapsed_s=301, **base))
    assert s.level == "review"
    s = mon.evaluate(WedgeSample(elapsed_s=601, **base))
    assert s.level == "dead_cart_pattern"
    assert "power-cycle" in s.message
    assert "nothing has been stopped automatically" in s.message
    # No port occupancy -> no dead-cart pattern call.
    s = mon.evaluate(WedgeSample(elapsed_s=900, file_exists=False,
                                 file_size=0, port_occupied=False))
    assert s.level != "dead_cart_pattern"
    # Output present -> ok regardless of elapsed.
    s = mon.evaluate(WedgeSample(elapsed_s=900, file_exists=True,
                                 file_size=2048, port_occupied=True))
    assert s.level == "ok"
    # Calibrated rigs drop the uncalibrated label.
    s = WedgeMonitor(calibrated=True).evaluate(
        WedgeSample(elapsed_s=61, **base))
    assert "uncalibrated" not in s.message


# ------------------------------------------------------------------
# Vendor fallback: guided flow with a scripted probe
# ------------------------------------------------------------------

class ScriptedProbe:
    """Virtual-clock probe: sleep() advances time; the output file
    'appears' at a scripted moment with a scripted size."""

    def __init__(self, appear_at=None, size=0, occupied=True,
                 running=True, force_com=True, com_name="COM4"):
        self.t = 0.0
        self.appear_at = appear_at
        self.size = size
        self.occupied = occupied
        self._running = running
        self._cfg = {"force_com": force_com, "com_name": com_name,
                     "path": "fake"}
        self.writes = []

    def vendor_app_running(self):
        return self._running

    def vendor_config(self):
        return dict(self._cfg)

    def set_vendor_config(self, force_com, com_name):
        self._cfg = {"force_com": force_com, "com_name": com_name,
                     "path": "fake"}
        return True

    def serial_ports(self):
        return [("COM4", "USB Serial Device")]

    def port_occupied(self, device):
        return self.occupied

    def vendor_cpu_avg(self):
        return None

    def file_state(self, path):
        if self.appear_at is not None and self.t >= self.appear_at:
            return True, self.size, self.t
        return False, 0, 0.0

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


def _fallback(probe, tmp_path):
    from cartdiag.readers.fallback import VendorAppFallbackReader
    return VendorAppFallbackReader(probe=probe, poll_s=1.0,
                                   stable_s=3.0)


def test_fallback_guided_checks_and_config_fix(tmp_path):
    probe = ScriptedProbe(running=True, force_com=False, com_name="")
    r = _fallback(probe, tmp_path)
    checks = dict((s, ok) for s, ok, _m in r.guided_checks())
    assert checks["vendor_session"] is True
    assert checks["vendor_config"] is False
    list(r.connect("COM4"))
    assert r.fix_vendor_config() is True
    checks = dict((s, ok) for s, ok, _m in r.guided_checks())
    assert checks["vendor_config"] is True


def test_fallback_manual_size_default_for_dead_carts(tmp_path):
    r = _fallback(ScriptedProbe(), tmp_path)
    req = ReadRequest(family="genesis", expected_size=2048 * 1024,
                      manual_size=False, known_dead=True,
                      dumps_dir=str(tmp_path), file_stem="dump")
    r.configure(req)
    assert req.manual_size is True  # forced: dead cart default
    req2 = ReadRequest(family="genesis", expected_size=1024,
                       manual_size=False, known_dead=False,
                       dumps_dir=str(tmp_path), file_stem="dump")
    r.configure(req2)
    assert req2.manual_size is False  # live carts keep the choice


def test_fallback_read_happy_path(tmp_path):
    target = tmp_path / "dump.bin"
    target.write_bytes(b"\x5A" * 4096)
    probe = ScriptedProbe(appear_at=2, size=4096)
    r = _fallback(probe, tmp_path)
    list(r.connect("COM4"))
    r.configure(ReadRequest(family="genesis", expected_size=4096,
                            dumps_dir=str(tmp_path),
                            file_stem="dump"))
    events = list(r.read())
    assert events[0].kind == "read_started"
    assert events[-1].kind == "read_completed"
    assert events[-1].artifact.complete
    assert r.steps["validate"] == "done"


def test_fallback_wrong_size_is_invalid_not_a_dump(tmp_path):
    target = tmp_path / "dump.bin"
    target.write_bytes(b"\x5A" * 1000)
    probe = ScriptedProbe(appear_at=1, size=1000)
    r = _fallback(probe, tmp_path)
    list(r.connect("COM4"))
    r.configure(ReadRequest(family="genesis", expected_size=4096,
                            dumps_dir=str(tmp_path),
                            file_stem="dump"))
    events = list(r.read())
    last = events[-1]
    assert last.kind == "read_failed"
    assert "invalid artifact" in last.message
    assert last.artifact.termination_reason == "wrong_size"
    assert not last.artifact.complete


def test_fallback_wedge_warning_ladder_events(tmp_path):
    # File never appears; port stays occupied: the monitor's levels
    # surface as events, escalating to the dead-cart pattern at
    # 600 s of virtual time, and the reader never kills anything.
    probe = ScriptedProbe(appear_at=None, occupied=True)
    r = _fallback(probe, tmp_path)
    list(r.connect("COM4"))
    r.configure(ReadRequest(family="genesis", expected_size=4096,
                            dumps_dir=str(tmp_path),
                            file_stem="dump"))
    gen = r.read()
    warnings = []
    for ev in gen:
        if ev.kind == "read_warning":
            warnings.append(ev)
        if probe.t > 610:
            r.cancel()
    kinds = [w.message for w in warnings]
    assert any("operator review" in m for m in kinds)
    assert any("vendor app appears to have hung" in m for m in kinds)
    assert any("not a cartridge verdict" in m for m in kinds)


# ------------------------------------------------------------------
# Headless view model + map state machine + renderer
# ------------------------------------------------------------------

def test_view_model_state_machine(conn, redzone, batman, tmp_path):
    vm = guivm.AppViewModel(conn=conn, rig_id="vm-test-rig")
    assert vm.map_vm.state == "no_cartridge"
    vm.select_reader("fake", data=redzone)
    assert vm.connect_first_device() is True
    assert vm.map_vm.state == "reader_connected"
    vm.on_family_selected("genesis")
    assert vm.map_vm.state == "family_detected"
    prims = maprender.render(vm.map_vm)
    texts = [p.get("text", "") for p in prims if p["kind"] == "text"]
    assert "GENESIS — BOARD PENDING" in texts
    assert not any("pin" in t for p in prims for t in p.get("tags", ()))

    # Red Zone: dump-level findings, placeholder map, zero geometry.
    vm.diagnose_bytes(redzone, "RedZone.md", dumps_dir=str(tmp_path))
    assert vm.map_vm.state == "dump_available"
    assert vm.map_vm.geometry is None
    assert vm.map_vm.faulty_pins == []
    assert vm.findings.stuck_zero == ["D%d" % i for i in range(8, 16)]
    prims = maprender.render(vm.map_vm)
    assert not any(t.startswith("pin")
                   for p in prims for t in p.get("tags", ()))

    # Batman: established board, geometry, fault cluster on the map.
    vm.diagnose_bytes(batman, "BatmanSG.md", dumps_dir=str(tmp_path))
    assert vm.map_vm.state == "physical_diagnosis_complete"
    assert vm.map_vm.geometry is not None
    assert set(vm.map_vm.faulty_pins) == DEAD_PINS
    prims = maprender.render(vm.map_vm)
    pin_prims = [p for p in prims if "pin" in p.get("tags", ())]
    assert len(pin_prims) == 40
    fault_prims = [p for p in pin_prims
                   if p.get("fill") == maprender.THEME["fault"]]
    assert len(fault_prims) == 11
    vm.on_case_closed()
    assert vm.map_vm.state == "case_closed"


def test_candidate_geometry_never_in_live_map(conn, redzone, tmp_path):
    vm = guivm.AppViewModel(conn=conn, rig_id="vm-test-rig")
    vm.diagnose_bytes(redzone, "RedZone.md", dumps_dir=str(tmp_path))
    # Identification candidates exist (Red Zone ranks first)...
    names = [c["name"] for c in vm.map_vm.identification_candidates]
    assert names and names[0].startswith("Red Zone")
    # ...but the map carries no geometry and no candidate board name.
    prims = maprender.render(vm.map_vm)
    all_text = " ".join(p.get("text", "") for p in prims)
    assert "171-5703" not in all_text
    assert not any(p["kind"] == "oval" for p in prims)


def test_progress_events_flow_to_view_model(conn, redzone, tmp_path):
    vm = guivm.AppViewModel(conn=conn, rig_id="vm-test-rig")
    vm.diagnose_bytes(redzone, "RedZone.md", dumps_dir=str(tmp_path))
    stages = [e.stage for e in vm.progress_events]
    assert "file_validation" in stages
    assert "claim_authorization" in stages
    ev = vm.current_progress
    assert ev is not None and ev.stage == "report_persistence"
