"""Round 3 tests: the acquisition state machine (item 3).

Every gate scenario is covered against FakeReader and against the
vendor fallback driven by a scripted virtual-clock probe: no
device, unplug mid-read (partial), vendor process absent, bad
vendor config, port owned, zero-byte output (both readers),
wrong-size stable output, still-changing output, valid output,
partial output, operator cancel, and retry-after-failure on one
session (attempt / provenance isolation).

Invariants asserted throughout: every final state is truthful and
invalid_output outcomes never carry a complete=True artifact.
"""

import hashlib

import pytest

from cartdiag.acquisition import (RECOVERY_ACTIONS, STATES,
                                  AcquisitionSession)
from cartdiag.readers import ReadRequest
from cartdiag.readers.fake import FakeReader
from cartdiag.readers.fallback import VendorAppFallbackReader


def states_of(outcome):
    return [s for s, _d in outcome.history]


def action_ids(outcome):
    return [a["id"] for a in outcome.recovery_actions]


def req(tmp_path, **kw):
    kw.setdefault("family", "genesis")
    kw.setdefault("dumps_dir", str(tmp_path))
    kw.setdefault("file_stem", "dump")
    return ReadRequest(**kw)


# ------------------------------------------------------------------
# Scripted probe for the vendor fallback (virtual clock)
# ------------------------------------------------------------------

class ScriptedProbe:
    def __init__(self, running=True, force_com=True, com_name="COM4",
                 occupied=True, file_state_fn=None):
        self.t = 0.0
        self._running = running
        self._cfg = {"force_com": force_com, "com_name": com_name,
                     "path": "fake"}
        self.occupied = occupied
        self._file_state_fn = file_state_fn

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
        if self._file_state_fn is None:
            return False, 0, 0.0
        return self._file_state_fn(self.t)

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


def _fallback(probe):
    return VendorAppFallbackReader(probe=probe, poll_s=1.0,
                                   stable_s=3.0)


def _appearing(size, at=1):
    return lambda t: (True, size, t) if t >= at else (False, 0, 0.0)


# ------------------------------------------------------------------
# Structure
# ------------------------------------------------------------------

def test_states_and_recovery_actions_structure():
    assert STATES == ("not_started", "waiting_for_device",
                      "waiting_for_operator", "reading",
                      "validating_output", "complete", "partial",
                      "failed", "cancelled", "invalid_output")
    for state in STATES:
        assert state in RECOVERY_ACTIONS
        for action in RECOVERY_ACTIONS[state]:
            assert set(action) == {"id", "label"}
            assert action["id"] and action["label"]
    assert RECOVERY_ACTIONS["complete"] == []
    failed = [a["id"] for a in RECOVERY_ACTIONS["failed"]]
    assert "reconnect_power_cycle" in failed
    assert "use_existing_dump" in failed
    assert "retry" in failed
    waiting_dev = [a["id"] for a in
                   RECOVERY_ACTIONS["waiting_for_device"]]
    assert "reconnect_power_cycle" in waiting_dev
    assert "use_existing_dump" in waiting_dev
    operator = [a["id"] for a in
                RECOVERY_ACTIONS["waiting_for_operator"]]
    assert "start_vendor_app" in operator
    assert "fix_vendor_config" in operator
    assert "use_existing_dump" in operator
    invalid = [a["id"] for a in RECOVERY_ACTIONS["invalid_output"]]
    assert "retry_manual_size" in invalid
    assert "use_existing_dump" in invalid
    partial = [a["id"] for a in RECOVERY_ACTIONS["partial"]]
    assert "reconnect_power_cycle" in partial
    assert "retry" in partial
    assert "diagnose_partial" in partial
    assert "Analyse the partial dump (explicitly partial)" in \
        [a["label"] for a in RECOVERY_ACTIONS["partial"]]
    cancelled = [a["id"] for a in RECOVERY_ACTIONS["cancelled"]]
    assert "retry" in cancelled and "use_existing_dump" in cancelled


# ------------------------------------------------------------------
# Gate scenarios: FakeReader
# ------------------------------------------------------------------

def test_no_device(tmp_path):
    out = AcquisitionSession().run_reader(
        FakeReader(data=b"x" * 10, device_count=0), req(tmp_path))
    assert out.status == "failed"
    assert out.failure_reason == "no_device"
    assert out.artifact is None
    assert states_of(out) == ["not_started", "waiting_for_device",
                              "failed"]
    assert "reconnect_power_cycle" in action_ids(out)
    assert out.attempt == 1
    assert out.provenance == {"reader_id": "fake", "attempt": 1,
                              "prior_failures": []}
    assert out.wedge_calibrated is None


def test_device_disappears_mid_read_partial_ranges(tmp_path):
    data = b"\xAA" * 10000
    reader = FakeReader(data=data, chunk_size=1000, fail_after=3500)
    out = AcquisitionSession().run_reader(
        reader, req(tmp_path, expected_size=len(data)))
    assert out.status == "partial"
    assert out.failure_reason == "unplug"
    art = out.artifact
    assert art is not None and not art.complete
    assert art.received_size == 3500
    assert art.received_ranges == [(0, 3500)]
    assert art.missing_ranges == [(3500, 10000)]
    assert art.termination_reason == "unplug"
    assert "diagnose_partial" in action_ids(out)
    assert states_of(out) == ["not_started", "reading", "partial"]


def test_partial_output_is_never_presented_complete(tmp_path):
    data = b"\xBB" * 8000
    reader = FakeReader(data=data, chunk_size=1000, fail_after=2000)
    out = AcquisitionSession().run_reader(
        reader, req(tmp_path, expected_size=len(data)))
    assert out.status == "partial"
    assert out.artifact.received_size == 2000
    assert out.artifact.missing_ranges == [(2000, 8000)]
    assert not out.artifact.complete


def test_port_already_owned(tmp_path):
    out = AcquisitionSession().run_reader(
        FakeReader(data=b"x" * 10, port_owned=True), req(tmp_path))
    assert out.status == "failed"
    assert out.failure_reason == "port_owned"
    assert states_of(out) == ["not_started", "failed"]


def test_zero_byte_output_fake_reader(tmp_path):
    # No expected size: the fake calls its empty read "complete";
    # the state machine must refuse it as a dump.
    out = AcquisitionSession().run_reader(
        FakeReader(data=b""), req(tmp_path))
    assert out.status == "invalid_output"
    assert out.failure_reason == "zero_byte"
    assert out.artifact is not None
    assert out.artifact.received_size == 0
    assert not out.artifact.complete
    assert "retry_manual_size" in action_ids(out)


def test_valid_output_fake_reader(tmp_path):
    data = bytes(range(256)) * 40
    seen = []
    out = AcquisitionSession().run_reader(
        FakeReader(data=data, chunk_size=1024),
        req(tmp_path, expected_size=len(data)),
        on_state=lambda s, d: seen.append((s, d)))
    assert out.status == "complete"
    assert out.failure_reason is None
    assert out.recovery_actions == []
    assert out.artifact.complete
    assert out.artifact.received_size == len(data)
    assert out.artifact.missing_ranges == []
    assert seen == out.history
    assert states_of(out) == ["not_started", "reading", "complete"]


def test_operator_cancel_manual_drive(tmp_path):
    reader = FakeReader(data=b"x" * 10000, chunk_size=1000)
    reader.configure(req(tmp_path, expected_size=10000))
    gen = reader.read()
    first = next(gen)
    assert first.kind == "read_started"
    next(gen)  # one progress event
    reader.cancel()
    events = list(gen)
    cancelled = [e for e in events if e.kind == "read_cancelled"]
    assert cancelled
    art = cancelled[-1].artifact
    assert art is not None and not art.complete
    assert art.termination_reason == "cancelled"


def test_operator_cancel_through_session(tmp_path):
    reader = FakeReader(data=b"x" * 10000, chunk_size=1000)

    def on_state(state, _detail):
        if state == "reading":
            reader.cancel()

    out = AcquisitionSession().run_reader(
        reader, req(tmp_path, expected_size=10000),
        on_state=on_state)
    assert out.status == "cancelled"
    assert out.failure_reason == "cancelled"
    assert out.artifact is not None
    assert not out.artifact.complete
    assert out.artifact.termination_reason == "cancelled"
    assert "retry" in action_ids(out)
    assert "use_existing_dump" in action_ids(out)


def test_retry_succeeds_after_failure_same_session(tmp_path):
    session = AcquisitionSession()
    first = session.run_reader(
        FakeReader(data=b"x" * 10, connect_fails=True), req(tmp_path))
    assert first.status == "failed"
    assert first.failure_reason == "connect_failed"
    assert first.attempt == 1
    assert first.provenance["prior_failures"] == []

    data = b"\x01" * 2048
    second = session.run_reader(
        FakeReader(data=data, chunk_size=512),
        req(tmp_path, expected_size=len(data)))
    assert second.status == "complete"
    assert second.attempt == 2
    assert second.provenance["attempt"] == 2
    assert second.provenance["prior_failures"] == ["connect_failed"]
    # Attempt 2 contains nothing from attempt 1.
    assert states_of(second) == ["not_started", "reading", "complete"]
    assert second.artifact.received_size == len(data)
    assert second.failure_reason is None


# ------------------------------------------------------------------
# Gate scenarios: vendor fallback
# ------------------------------------------------------------------

def test_vendor_process_absent(tmp_path):
    probe = ScriptedProbe(running=False)
    out = AcquisitionSession().run_reader(
        _fallback(probe), req(tmp_path, expected_size=4096))
    assert out.status == "failed"
    assert out.failure_reason == "vendor_app_absent"
    assert out.reader_id == "vendor-fallback"
    assert states_of(out) == ["not_started", "waiting_for_operator",
                              "failed"]
    # Final state is "failed", so recovery actions are failed's;
    # the waiting_for_operator actions live in RECOVERY_ACTIONS
    # for that state (see the structure test).
    assert action_ids(out) == [a["id"] for a in
                               RECOVERY_ACTIONS["failed"]]
    # The wedge monitor exists and is uncalibrated by default.
    assert out.wedge_calibrated is False


def test_vendor_config_missing(tmp_path):
    probe = ScriptedProbe(running=True, force_com=False, com_name="")
    out = AcquisitionSession().run_reader(
        _fallback(probe), req(tmp_path, expected_size=4096))
    assert out.status == "failed"
    assert out.failure_reason == "vendor_config"
    assert states_of(out) == ["not_started", "waiting_for_operator",
                              "failed"]
    assert action_ids(out) == [a["id"] for a in
                               RECOVERY_ACTIONS["failed"]]


def test_fallback_zero_byte_output(tmp_path):
    (tmp_path / "dump.bin").write_bytes(b"")
    probe = ScriptedProbe(occupied=True,
                          file_state_fn=lambda t: (True, 0, t))
    out = AcquisitionSession().run_reader(
        _fallback(probe), req(tmp_path, expected_size=4096))
    assert out.status == "invalid_output"
    assert out.failure_reason == "zero_byte"
    assert out.artifact is not None
    assert not out.artifact.complete
    assert out.artifact.received_size == 0
    assert out.artifact.termination_reason == "zero_byte"
    assert "zero bytes" in out.detail
    assert "not a dump" in out.detail


def test_fallback_zero_byte_reader_event_direct(tmp_path):
    (tmp_path / "dump.bin").write_bytes(b"")
    probe = ScriptedProbe(occupied=True,
                          file_state_fn=lambda t: (True, 0, t))
    reader = _fallback(probe)
    list(reader.connect("COM4"))
    reader.configure(req(tmp_path, expected_size=4096))
    events = list(reader.read())
    last = events[-1]
    assert last.kind == "read_failed"
    assert "zero bytes" in last.message
    assert "not a dump" in last.message
    assert last.artifact.termination_reason == "zero_byte"
    assert last.artifact.received_size == 0
    assert not last.artifact.complete


def test_fallback_wrong_size_stable_output(tmp_path):
    (tmp_path / "dump.bin").write_bytes(b"\x5A" * 1000)
    probe = ScriptedProbe(file_state_fn=_appearing(1000))
    out = AcquisitionSession().run_reader(
        _fallback(probe), req(tmp_path, expected_size=4096))
    assert out.status == "invalid_output"
    assert out.failure_reason == "wrong_size"
    assert out.artifact is not None
    assert not out.artifact.complete
    assert out.artifact.termination_reason == "wrong_size"
    assert out.artifact.received_size == 1000


def test_fallback_output_still_changing_then_complete(tmp_path):
    (tmp_path / "dump.bin").write_bytes(b"\x5A" * 4096)

    def growing(t):
        if t < 2:
            return True, 1000, t
        if t < 4:
            return True, 2000, t
        if t < 6:
            return True, 3000, t
        return True, 4096, t

    probe = ScriptedProbe(file_state_fn=growing)
    out = AcquisitionSession().run_reader(
        _fallback(probe), req(tmp_path, expected_size=4096))
    assert out.status == "complete"
    assert out.artifact.complete
    assert out.artifact.received_size == 4096
    assert "validating_output" in states_of(out)
    assert states_of(out) == ["not_started", "reading",
                              "validating_output", "complete"]


def test_fallback_valid_output(tmp_path):
    (tmp_path / "dump.bin").write_bytes(b"\x5A" * 4096)
    probe = ScriptedProbe(file_state_fn=_appearing(4096, at=2))
    out = AcquisitionSession().run_reader(
        _fallback(probe), req(tmp_path, expected_size=4096))
    assert out.status == "complete"
    assert out.artifact.complete
    assert out.artifact.sha256 == hashlib.sha256(
        b"\x5A" * 4096).hexdigest()
    assert "validating_output" in states_of(out)


# ------------------------------------------------------------------
# File import
# ------------------------------------------------------------------

def test_file_import_valid(tmp_path):
    path = tmp_path / "game.bin"
    data = b"\x7E" * 2048
    path.write_bytes(data)
    out = AcquisitionSession().run_file_import(path)
    assert out.status == "complete"
    assert out.failure_reason is None
    assert out.reader_id is None
    assert out.wedge_calibrated is None
    art = out.artifact
    assert art.complete and art.received_size == 2048
    assert art.expected_size == 2048
    assert art.received_ranges == [(0, 2048)]
    assert art.missing_ranges == []
    assert art.termination_reason == "complete"
    assert art.sha256 == hashlib.sha256(data).hexdigest()
    assert art.path == str(path)
    assert states_of(out) == ["not_started", "validating_output",
                              "complete"]


def test_file_import_md_suffix_allowed(tmp_path):
    path = tmp_path / "RedZone.md"
    path.write_bytes(b"# dump\n" + b"\x00" * 100)
    out = AcquisitionSession().run_file_import(str(path))
    assert out.status == "complete"
    assert out.artifact.complete


def test_file_import_missing(tmp_path):
    out = AcquisitionSession().run_file_import(tmp_path / "nope.bin")
    assert out.status == "failed"
    assert out.failure_reason == "file_missing"
    assert out.artifact is None
    assert states_of(out) == ["not_started", "validating_output",
                              "failed"]


def test_file_import_unreadable_directory(tmp_path):
    out = AcquisitionSession().run_file_import(tmp_path)
    assert out.status == "failed"
    assert out.failure_reason == "file_unreadable"


def test_file_import_empty(tmp_path):
    path = tmp_path / "empty.bin"
    path.write_bytes(b"")
    out = AcquisitionSession().run_file_import(path)
    assert out.status == "invalid_output"
    assert out.failure_reason == "empty_file"
    assert out.artifact is None


def test_file_import_unsupported_format(tmp_path):
    path = tmp_path / "notes.txt"
    path.write_bytes(b"not a dump")
    out = AcquisitionSession().run_file_import(path)
    assert out.status == "invalid_output"
    assert out.failure_reason == "unsupported_format"
    assert out.artifact is None


def test_file_import_attempts_and_provenance(tmp_path):
    session = AcquisitionSession()
    bad = session.run_file_import(tmp_path / "missing.bin")
    path = tmp_path / "ok.z64"
    path.write_bytes(b"\x00" * 64)
    good = session.run_file_import(path)
    assert bad.attempt == 1 and good.attempt == 2
    assert good.provenance["prior_failures"] == ["file_missing"]
    assert states_of(good) == ["not_started", "validating_output",
                               "complete"]


# ------------------------------------------------------------------
# Cross-cutting invariant
# ------------------------------------------------------------------

def test_invalid_output_never_carries_complete_artifact(tmp_path):
    outcomes = []
    outcomes.append(AcquisitionSession().run_reader(
        FakeReader(data=b""), req(tmp_path / "a")))
    (tmp_path / "dump.bin").write_bytes(b"\x5A" * 1000)
    probe = ScriptedProbe(file_state_fn=_appearing(1000))
    outcomes.append(AcquisitionSession().run_reader(
        _fallback(probe), req(tmp_path, expected_size=4096)))
    empty = tmp_path / "e.bin"
    empty.write_bytes(b"")
    outcomes.append(AcquisitionSession().run_file_import(empty))
    for out in outcomes:
        assert out.status == "invalid_output"
        if out.artifact is not None:
            assert not out.artifact.complete


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
