"""Acquisition state machine (Round 3, item 3).

ONE explicit acquisition state machine for every acquisition path:
reader-driven reads (native readers, the vendor-app fallback, test
fakes) and plain file import. Callers integrate against
:class:`AcquisitionSession` and :class:`AcquisitionOutcome` only;
they never interpret raw reader events themselves.

States (``STATES``) are entered in order and recorded in the
outcome's ``history`` as ``(state, detail)`` pairs; an optional
``on_state(state, detail)`` callback fires on every state entry.
Final states are truthful: a zero-byte output is never a complete
dump, a wrong-size output is ``invalid_output`` (never a dump), and
a partial artifact is reported as ``partial`` -- never upgraded.

Recovery is the operator's decision: every non-complete final state
carries the ``RECOVERY_ACTIONS`` for that state, and the machine
itself never retries, power-cycles, or fixes configuration.
"""

import hashlib
import os
from dataclasses import dataclass, field, replace

from .readers import (AcquisitionArtifact, ReadRequest, READ_CANCELLED,
                      READ_COMPLETED, READ_FAILED, READ_STARTED)
from .sanitize import sanitize_text

STATES = ("not_started", "waiting_for_device", "waiting_for_operator",
          "reading", "validating_output", "complete", "partial",
          "failed", "cancelled", "invalid_output")


def _actions(*pairs):
    return [{"id": action_id, "label": label}
            for action_id, label in pairs]


_RECONNECT = ("reconnect_power_cycle",
              "Reconnect / power-cycle the reader")
_USE_EXISTING = ("use_existing_dump",
                 "Diagnose an existing dump file instead")
_RETRY = ("retry", "Retry the read")

def classify_outcome(outcome):
    """Honest classification of a finished attempt (Dec 29 item 5):
    successful / incomplete / failed, never a cartridge verdict.
    A vendor-app hang is an acquisition failure (failure_reason
    'vendor_hang'), not evidence about the cartridge."""
    from .newscan import classify_acquisition
    return classify_acquisition(outcome.status,
                                outcome.failure_reason)


RECOVERY_ACTIONS = {
    "not_started": _actions(_RETRY, _USE_EXISTING),
    "waiting_for_device": _actions(_RECONNECT, _RETRY, _USE_EXISTING),
    "waiting_for_operator": _actions(
        ("start_vendor_app", "Start the vendor app yourself"),
        ("fix_vendor_config", "Fix the vendor app configuration"),
        _USE_EXISTING),
    "reading": _actions(_RECONNECT, _RETRY, _USE_EXISTING),
    "validating_output": _actions(
        ("retry_manual_size", "Retry with a manual size"),
        _USE_EXISTING),
    "complete": [],
    "partial": _actions(
        _RECONNECT, _RETRY,
        ("retry_manual_size",
         "Retry with a manual size (guided recovery, with "
         "re-validation)"),
        ("diagnose_partial",
         "Analyse the partial dump (explicitly partial)")),
    "failed": _actions(_RECONNECT, _USE_EXISTING, _RETRY),
    "cancelled": _actions(_RETRY, _USE_EXISTING),
    "invalid_output": _actions(
        ("retry_manual_size", "Retry with a manual size"),
        _USE_EXISTING),
}

# Failure reasons (machine codes) -- see AcquisitionOutcome.
FAILURE_REASONS = ("no_device", "connect_failed", "port_owned",
                   "vendor_app_absent", "vendor_config", "unplug",
                   "zero_byte", "wrong_size", "cancelled",
                   "reader_error", "file_missing", "file_unreadable",
                   "empty_file", "unsupported_format",
                   "vendor_hang")

_ALLOWED_SUFFIXES = {".md", ".bin", ".z64", ".n64", ".v64", ".gb",
                     ".gbc", ".gba", ".smd", ".gen", ".rom"}


@dataclass
class AcquisitionOutcome:
    status: str                      # final state, one of STATES
    reader_id: str | None = None
    attempt: int = 1                 # 1-based, within the session
    artifact: object | None = None   # AcquisitionArtifact or None
    failure_reason: str | None = None
    detail: str = ""
    history: list = field(default_factory=list)
    recovery_actions: list = field(default_factory=list)
    provenance: dict = field(default_factory=dict)
    wedge_calibrated: bool | None = None


def _clean(text):
    return sanitize_text(str(text)) if text else ""


def _not_complete(artifact, reason):
    """Return an artifact that cannot be mistaken for a complete
    dump. Used when a reader calls a zero-byte output 'complete':
    the outcome is invalid_output, so its artifact must not carry
    complete=True either."""
    if artifact is None or not getattr(artifact, "complete", False):
        return artifact
    try:
        return replace(artifact, complete=False,
                       termination_reason=reason)
    except Exception:
        try:
            artifact.complete = False
            artifact.termination_reason = reason
        except Exception:
            pass
        return artifact


def _reason_from_termination(termination):
    return {"wrong_size": "wrong_size",
            "zero_byte": "zero_byte"}.get(termination, "reader_error")


class _Attempt:
    """Book-keeping for one attempt: state entries + callback."""

    def __init__(self, on_state):
        self.history = []
        self.current = None
        self.detail = ""
        self._on_state = on_state

    def enter(self, state, detail=""):
        detail = _clean(detail)
        if state == self.current:
            if detail:
                self.detail = detail
            return
        self.current = state
        self.detail = detail
        self.history.append((state, detail))
        if self._on_state is not None:
            self._on_state(state, detail)


class AcquisitionSession:
    """Reusable acquisition session. Each run_* call is one clean
    attempt: the attempt counter increments, previous attempts'
    failure reasons are carried in provenance["prior_failures"],
    and the outcome's artifact/history reflect ONLY that attempt."""

    def __init__(self):
        self._attempt = 0
        self._prior_failures = []

    # -- shared outcome assembly -------------------------------------
    def _outcome(self, attempt_state, status, reader_id, artifact,
                 failure_reason, wedge_calibrated):
        attempt_state.enter(status, attempt_state.detail)
        if failure_reason is not None:
            self._prior_failures.append(failure_reason)
        return AcquisitionOutcome(
            status=status,
            reader_id=reader_id,
            attempt=self._attempt,
            artifact=artifact,
            failure_reason=failure_reason,
            detail=attempt_state.detail,
            history=list(attempt_state.history),
            recovery_actions=[dict(a) for a in
                              RECOVERY_ACTIONS.get(status, [])],
            provenance={"reader_id": reader_id,
                        "attempt": self._attempt,
                        "prior_failures": list(self._prior_snapshot)},
            wedge_calibrated=wedge_calibrated)

    def _begin(self, on_state):
        self._attempt += 1
        self._prior_snapshot = list(self._prior_failures)
        return _Attempt(on_state)

    # -- reader-driven acquisition -----------------------------------
    def run_reader(self, reader, request, on_state=None):
        st = self._begin(on_state)
        reader_id = getattr(reader, "reader_id", None)
        if request is None:
            request = ReadRequest(family="genesis")
        wedge = None
        monitor = getattr(reader, "monitor", None)
        if monitor is not None and hasattr(monitor, "calibrated"):
            wedge = bool(monitor.calibrated)
        artifact = None
        status = None
        reason = None
        st.enter("not_started",
                 "acquisition started via %s" % (reader_id or "reader"))
        try:
            status, reason, artifact = self._drive_reader(
                reader, request, st)
        except Exception as exc:  # a broken reader is a failed read
            status, reason = "failed", "reader_error"
            st.detail = _clean("reader error: %s" % exc)
        finally:
            self._disconnect_quietly(reader)
        if status is None:  # reader ended without a terminal event
            status, reason = "failed", "reader_error"
            st.detail = _clean(
                "reader ended without completing the read")
        return self._outcome(st, status, reader_id, artifact, reason,
                             wedge)

    @staticmethod
    def _disconnect_quietly(reader):
        try:
            result = reader.disconnect()
            if result is not None:
                list(result)
        except Exception:
            pass

    def _drive_reader(self, reader, request, st):
        """Drive the CartridgeReader protocol. Returns
        (status, failure_reason, artifact); status None means the
        caller should report a reader that never terminated."""
        devices = list(reader.enumerate_devices() or [])
        if not devices:
            st.enter("waiting_for_device",
                     "no reader device found; reconnect the reader")
            st.detail = _clean(
                "no device enumerated; check the reader connection")
            return "failed", "no_device", None
        device_id = getattr(devices[0], "device_id", None) \
            or str(devices[0])

        # connect()
        for ev in reader.connect(device_id) or []:
            if ev.kind == READ_FAILED:
                message = _clean(ev.message)
                low = message.lower()
                if "port" in low and any(
                        w in low for w in ("owned", "in use", "busy")):
                    st.detail = message
                    return "failed", "port_owned", ev.artifact
                st.detail = message or _clean("connect failed")
                return "failed", "connect_failed", ev.artifact

        # Guided vendor checks (vendor fallback only).
        guided = getattr(reader, "guided_checks", None)
        if callable(guided):
            checks = {}
            for step, ok, message in guided() or []:
                checks[step] = (ok, message)
            for step, code in (("vendor_session", "vendor_app_absent"),
                               ("vendor_config", "vendor_config")):
                if step in checks and not checks[step][0]:
                    st.enter("waiting_for_operator",
                             checks[step][1])
                    st.detail = _clean(checks[step][1])
                    return "failed", code, None

        configured = reader.configure(request)
        if configured is not None \
                and getattr(configured, "kind", None) == READ_FAILED:
            st.detail = _clean(configured.message
                               or "reader configuration failed")
            return "failed", "reader_error", configured.artifact

        pending_cancel = None
        for ev in reader.read() or []:
            kind = ev.kind
            if kind == READ_STARTED:
                st.enter("reading", ev.message or "read started")
            elif kind == "validating_output":
                st.enter("validating_output",
                         ev.message or "validating output")
            elif kind == READ_COMPLETED:
                return self._classify_completed(ev, st)
            elif kind == READ_FAILED:
                return self._classify_failed(ev, st)
            elif kind == READ_CANCELLED:
                # Some readers yield a bare cancelled event followed
                # by one carrying the artifact; keep the artifact.
                if pending_cancel is None or ev.artifact is not None:
                    pending_cancel = ev
                if ev.artifact is not None:
                    st.detail = _clean(ev.message or "read cancelled")
                    return "cancelled", "cancelled", ev.artifact
                st.detail = _clean(ev.message or "read cancelled")
                continue
            # read_progress / read_warning / anything else: the
            # current state stands.
        if pending_cancel is not None:
            return "cancelled", "cancelled", pending_cancel.artifact
        return None, None, None

    @staticmethod
    def _classify_completed(ev, st):
        artifact = ev.artifact
        st.detail = _clean(ev.message or "read completed")
        if artifact is not None and getattr(artifact, "complete",
                                            False):
            if getattr(artifact, "received_size", 0) == 0:
                # A zero-byte output never reaches diagnosis as a
                # complete dump.
                return ("invalid_output", "zero_byte",
                        _not_complete(artifact, "zero_byte"))
            return "complete", None, artifact
        if artifact is None:
            return "invalid_output", "reader_error", None
        reason = _reason_from_termination(
            getattr(artifact, "termination_reason", ""))
        if getattr(artifact, "received_size", 0) == 0 \
                and reason == "reader_error":
            reason = "zero_byte"
        return "invalid_output", reason, artifact

    @staticmethod
    def _classify_failed(ev, st):
        artifact = ev.artifact
        st.detail = _clean(ev.message or "read failed")
        if artifact is not None:
            term = getattr(artifact, "termination_reason", "")
            received = getattr(artifact, "received_size", 0) or 0
            if term == "wrong_size":
                return "invalid_output", "wrong_size", artifact
            if term == "zero_byte" or received == 0:
                return ("invalid_output", "zero_byte",
                        _not_complete(artifact, "zero_byte"))
            if not getattr(artifact, "complete", False) \
                    and received > 0:
                reason = "unplug" if term == "unplug" \
                    else "reader_error"
                return "partial", reason, artifact
        return "failed", "reader_error", artifact

    # -- file import ---------------------------------------------------
    def run_file_import(self, path, on_state=None):
        st = self._begin(on_state)
        path_str = str(path)
        st.enter("not_started", "file import started: %s" % path_str)
        st.enter("validating_output",
                 "validating imported file: %s" % path_str)
        status, reason, artifact = self._validate_import(path_str, st)
        return self._outcome(st, status, None, artifact, reason, None)

    @staticmethod
    def _validate_import(path_str, st):
        if not os.path.exists(path_str):
            st.detail = _clean("file does not exist: %s" % path_str)
            return "failed", "file_missing", None
        if not os.path.isfile(path_str):
            st.detail = _clean("not a readable file: %s" % path_str)
            return "failed", "file_unreadable", None
        try:
            size = os.path.getsize(path_str)
            hasher = hashlib.sha256()
            with open(path_str, "rb") as fh:
                for block in iter(lambda: fh.read(1 << 20), b""):
                    hasher.update(block)
        except OSError as exc:
            st.detail = _clean("file could not be read: %s" % exc)
            return "failed", "file_unreadable", None
        if size == 0:
            st.detail = _clean(
                "file is empty (zero bytes); it is not a dump")
            return "invalid_output", "empty_file", None
        suffix = os.path.splitext(path_str)[1].lower()
        if suffix not in _ALLOWED_SUFFIXES:
            st.detail = _clean(
                "unsupported file format %r; expected a dump file"
                % suffix)
            return "invalid_output", "unsupported_format", None
        artifact = AcquisitionArtifact(
            path=path_str, expected_size=size, received_size=size,
            received_ranges=[(0, size)], missing_ranges=[],
            termination_reason="complete", sha256=hasher.hexdigest(),
            complete=True)
        st.detail = _clean("file validated (%d bytes)" % size)
        return "complete", None, artifact
