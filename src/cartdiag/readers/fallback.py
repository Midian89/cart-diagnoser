"""VendorAppFallbackReader (V2 spec 6.2).

The interim acquisition adapter: the RetroStage vendor app performs
the dump while this reader walks the operator through the guided
sequence and watches the output. It is a TEMPORARY adapter behind
the CartridgeReader interface, never an architectural dependency:
nothing outside this module imports it directly (the reader
registry loads it lazily and tolerates its absence).

Guided sequence: reader select -> vendor-app session check ->
vendor config check (forceCOM / comName, the fix that unblocked
the 2026-12-23 PC session) -> power-cycle step (waits on DEVICE
IDENTITY, not a COM number) -> family/adapter + vendor tab
confirmation -> read mode (manual size is the DEFAULT for
known-dead carts; auto requires an explicit operator override) ->
start + wedge-monitored wait -> validation (file stable >= 5 s;
size must match the request; a wrong size is an invalid artifact,
never a dump).

All environment contact goes through a SystemProbe so the whole
flow is testable headlessly; WindowsProbe is the real one.
"""

import glob
import os
import time
import xml.etree.ElementTree as ET

from . import (AcquisitionArtifact, CartridgeReader, ReaderDevice,
               ReaderEvent, DEVICE_CONNECTED, READ_CONFIGURED,
               READ_FAILED, READ_COMPLETED, READ_PROGRESS,
               READ_STARTED, READ_WARNING)
from .wedgemon import WedgeMonitor, WedgeSample
import hashlib


class SystemProbe:
    """Environment observations the fallback needs. Tests fake it."""

    def vendor_app_running(self):
        raise NotImplementedError

    def vendor_config(self):
        """-> dict with force_com (bool|None), com_name (str|None),
        path (str|None)."""
        raise NotImplementedError

    def set_vendor_config(self, force_com, com_name):
        raise NotImplementedError

    def serial_ports(self):
        """-> list of (device, description)."""
        raise NotImplementedError

    def port_occupied(self, device):
        raise NotImplementedError

    def vendor_cpu_avg(self):
        return None

    def file_state(self, path):
        """-> (exists, size, mtime)"""
        raise NotImplementedError

    def now(self):
        return time.monotonic()

    def sleep(self, seconds):
        time.sleep(seconds)


class WindowsProbe(SystemProbe):
    def __init__(self):
        self._config_path = None

    def _find_config(self):
        if self._config_path:
            return self._config_path
        base = os.environ.get("LOCALAPPDATA", "")
        hits = glob.glob(os.path.join(
            base, "RetroStage", "RetroBlaster*.exe_Url_*", "*", "*",
            "user.config"))
        self._config_path = hits[0] if hits else None
        return self._config_path

    def vendor_app_running(self):
        try:
            import subprocess
            out = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq RetroBlaster*"],
                capture_output=True, text=True, timeout=15).stdout
            return "RetroBlaster" in out
        except Exception:
            return False

    def vendor_config(self):
        path = self._find_config()
        result = {"force_com": None, "com_name": None, "path": path}
        if not path:
            return result
        try:
            root = ET.parse(path).getroot()
            for setting in root.iter("setting"):
                vals = [v.text for v in setting.iter("value")]
                if setting.get("name") == "forceCOM" and vals:
                    result["force_com"] = vals[0].strip().lower() == "true"
                if setting.get("name") == "comName" and vals:
                    result["com_name"] = vals[0]
        except Exception:
            pass
        return result

    def set_vendor_config(self, force_com, com_name):
        path = self._find_config()
        if not path:
            return False
        try:
            tree = ET.parse(path)
            root = tree.getroot()
            for setting in root.iter("setting"):
                for v in setting.iter("value"):
                    if setting.get("name") == "forceCOM":
                        v.text = "True" if force_com else "False"
                    if setting.get("name") == "comName":
                        v.text = com_name
            tree.write(path, xml_declaration=True, encoding="utf-8")
            return True
        except Exception:
            return False

    def serial_ports(self):
        try:
            from serial.tools import list_ports
            return [(p.device, p.description or "")
                    for p in list_ports.comports()]
        except Exception:
            return []

    def port_occupied(self, device):
        try:
            import serial
            s = serial.Serial()
            s.port = device
            s.timeout = 0.2
            s.open()
            s.close()
            return False  # opened fine -> not occupied
        except Exception:
            return True

    def vendor_cpu_avg(self):
        return None  # supporting evidence only; not sampled on Win

    def file_state(self, path):
        try:
            st = os.stat(path)
            return True, st.st_size, st.st_mtime
        except OSError:
            return False, 0, 0.0


GUIDED_STEPS = (
    "reader_select",
    "vendor_session",
    "vendor_config",
    "power_cycle",
    "family_tab",
    "read_mode",
    "start_and_monitor",
    "validate",
)


class VendorAppFallbackReader(CartridgeReader):
    reader_id = "vendor-fallback"
    label = "RetroBlaster vendor app (guided fallback)"

    def __init__(self, probe=None, monitor=None, poll_s=1.0,
                 stable_s=5.0):
        self.probe = probe or WindowsProbe()
        self.monitor = monitor or WedgeMonitor()
        self.poll_s = poll_s
        self.stable_s = stable_s
        self._request = None
        self._device = None
        self._cancelled = False
        self.steps = {name: "pending" for name in GUIDED_STEPS}

    # -- device / session ------------------------------------------------
    def enumerate_devices(self):
        return [ReaderDevice(d, d, desc)
                for d, desc in self.probe.serial_ports()]

    def connect(self, device_id):
        self._device = device_id
        self.steps["reader_select"] = "done"
        yield ReaderEvent(DEVICE_CONNECTED,
                          "Reader port selected: %s" % device_id)

    # -- guided preparation ----------------------------------------------
    def guided_checks(self):
        """Run the checks that do not need the operator. Returns a
        list of (step, ok, message). Steps needing hands
        (power_cycle, family_tab, read_mode) stay pending for the
        operator to confirm."""
        out = []
        running = self.probe.vendor_app_running()
        self.steps["vendor_session"] = "done" if running else "action"
        out.append(("vendor_session", running,
                    "Vendor app is running in your session."
                    if running else
                    "Start the RetroBlaster vendor app yourself "
                    "(remote launches render black), then re-check."))
        cfg = self.probe.vendor_config()
        ok = bool(cfg["force_com"]) and bool(cfg["com_name"])
        self.steps["vendor_config"] = "done" if ok else "action"
        out.append(("vendor_config", ok,
                    "Vendor config OK: forceCOM on, port %s."
                    % cfg["com_name"] if ok else
                    "Vendor config needs forceCOM=True and the "
                    "reader's COM name (currently forceCOM=%s, "
                    "comName=%s). This exact setting unblocked the "
                    "2026-12-23 session." % (cfg["force_com"],
                                             cfg["com_name"])))
        return out

    def fix_vendor_config(self):
        cfg = self.probe.vendor_config()
        if self.probe.set_vendor_config(True, self._device):
            self.steps["vendor_config"] = "done"
            return True
        return False

    def confirm_step(self, step):
        if step in self.steps:
            self.steps[step] = "done"

    def choose_read_mode(self, request):
        """Manual size is the DEFAULT for known-dead carts; auto
        needs an explicit operator override (spec 6.2)."""
        if request.known_dead and not request.manual_size:
            request.manual_size = True
        self.steps["read_mode"] = "done"
        return request

    # -- read --------------------------------------------------------------
    def configure(self, request):
        self._request = self.choose_read_mode(request)
        return ReaderEvent(
            READ_CONFIGURED,
            "configured: %s, %s size"
            % (request.family,
               "manual" if request.manual_size else "auto"))

    def read(self):
        req = self._request
        if req is None or not req.dumps_dir:
            yield ReaderEvent(READ_FAILED,
                              "fallback reader is not configured "
                              "with a watch folder")
            return
        target = self._expected_output(req)
        self.steps["start_and_monitor"] = "active"
        yield ReaderEvent(
            READ_STARTED,
            "In the vendor app: confirm the %s tab and adapter, "
            "then start the dump%s. Watching for the output file."
            % (req.family,
               " at the manual size %d KB" % (req.expected_size // 1024)
               if req.manual_size and req.expected_size else ""),
            total=None, unit="seconds elapsed")
        start = self.probe.now()
        last_level = "ok"
        stable_since = None
        last_size = -1
        while True:
            if self._cancelled:
                yield ReaderEvent("read_cancelled",
                                  "monitoring cancelled by operator")
                return
            self.probe.sleep(self.poll_s)
            elapsed = self.probe.now() - start
            exists, size, _mtime = self.probe.file_state(target)
            if exists and size > 0:
                if size == last_size:
                    if stable_since is None:
                        stable_since = elapsed
                else:
                    stable_since = None
                    last_size = size
                yield ReaderEvent("validating_output",
                                  "output present, validating stability",
                                  done=elapsed, total=None,
                                  unit="seconds elapsed")
                if (stable_since is not None
                        and elapsed - stable_since >= self.stable_s):
                    break
                continue
            occupied = (self.probe.port_occupied(self._device)
                        if self._device else False)
            status = self.monitor.evaluate(WedgeSample(
                elapsed_s=elapsed, file_exists=exists,
                file_size=size, port_occupied=occupied,
                vendor_cpu_avg=self.probe.vendor_cpu_avg()))
            if exists and size == 0 \
                    and status.level == "dead_cart_pattern":
                # A zero-byte target file that has sat in the
                # dead-cart pattern is not a slow read: stop
                # monitoring and let validation reject it as a
                # zero-byte (invalid) output. A file that never
                # exists at all keeps the unchanged ladder above.
                break
            if status.level != last_level:
                last_level = status.level
                kind = (READ_WARNING if status.level in
                        ("review", "dead_cart_pattern") else READ_PROGRESS)
                yield ReaderEvent(kind, status.message, done=elapsed,
                                  total=None, unit="seconds elapsed")
            else:
                yield ReaderEvent(READ_PROGRESS, status.message,
                                  done=elapsed, total=None,
                                  unit="seconds elapsed")
        # Validation: stable file; size must match when known.
        self.steps["start_and_monitor"] = "done"
        self.steps["validate"] = "active"
        exists, size, _ = self.probe.file_state(target)
        data_hash = self._hash_file(target)
        if exists and size == 0:
            artifact = AcquisitionArtifact(
                path=target, expected_size=req.expected_size,
                received_size=0, received_ranges=[],
                missing_ranges=([(0, req.expected_size)]
                                if req.expected_size else []),
                termination_reason="zero_byte",
                sha256=data_hash, complete=False)
            yield ReaderEvent(
                READ_FAILED,
                "Output was zero bytes (0 bytes): the output file "
                "is empty and is not a dump. The file is kept for "
                "inspection.",
                artifact=artifact)
            return
        if req.expected_size is not None and size != req.expected_size:
            artifact = AcquisitionArtifact(
                path=target, expected_size=req.expected_size,
                received_size=size, received_ranges=[(0, size)],
                missing_ranges=[], termination_reason="wrong_size",
                sha256=data_hash, complete=False)
            yield ReaderEvent(
                READ_FAILED,
                "Output size %d does not match the requested %d: "
                "invalid artifact, NOT treated as a dump. The file "
                "is kept for inspection." % (size, req.expected_size),
                artifact=artifact)
            return
        self.steps["validate"] = "done"
        artifact = AcquisitionArtifact(
            path=target, expected_size=req.expected_size,
            received_size=size, received_ranges=[(0, size)],
            missing_ranges=[], termination_reason="complete",
            sha256=data_hash, complete=True)
        yield ReaderEvent(READ_COMPLETED,
                          "Vendor dump validated (%d bytes, stable)."
                          % size, artifact=artifact)

    def _expected_output(self, req):
        return os.path.join(req.dumps_dir, req.file_stem + ".bin")

    @staticmethod
    def _hash_file(path):
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                h.update(block)
        return h.hexdigest()

    def cancel(self):
        self._cancelled = True

    def disconnect(self):
        self._device = None
        yield ReaderEvent("device_disconnected",
                          "fallback reader detached")
