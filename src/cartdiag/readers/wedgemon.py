"""Wedge monitor for the vendor-app fallback reader (V2 spec 6.2).

Pure decision logic, driven by samples; the reader feeds it real
observations and tests drive it with scripted ones. The ladder is
the CORRECTED one, learned from the 2026-12-23 Red Zone session:

- The vendor app writes its output file only at completion, so a
  missing file during a healthy long read is NORMAL. 60 s with no
  file is a status line, never a warning.
- 180 s: 'long read' status.
- 300 s with the port occupied: recommend operator review.
- 600 s with a 0-byte target file and the port occupied: the
  prolonged no-output pattern observed on dead cartridges;
  recommend stop / power-cycle / manual-size retry.

The monitor NEVER acts: it never kills the vendor process and never
power-cycles the reader. Recovery is the operator's decision.

Ladder points are UNCALIBRATED until the rig has a measured
baseline (five successful reads per size class); every status the
monitor emits says so while uncalibrated.
"""

from dataclasses import dataclass


@dataclass
class WedgeSample:
    elapsed_s: float
    file_exists: bool
    file_size: int
    port_occupied: bool
    vendor_cpu_avg: float | None = None  # supporting evidence only


@dataclass
class WedgeStatus:
    level: str          # ok | status | review | dead_cart_pattern
    message: str
    calibrated: bool


class WedgeMonitor:
    def __init__(self, calibrated=False):
        self.calibrated = calibrated

    def _suffix(self):
        return ("" if self.calibrated else
                " (thresholds uncalibrated: no measured baseline "
                "for this rig yet)")

    def evaluate(self, s):
        if s.file_exists and s.file_size > 0:
            return WedgeStatus(
                "ok",
                "Output file present (%d bytes); the vendor app "
                "writes at completion, so growth is not expected "
                "mid-read." % s.file_size, self.calibrated)
        if s.elapsed_s >= 600 and s.port_occupied:
            return WedgeStatus(
                "dead_cart_pattern",
                "Ten minutes with no output and the port still "
                "occupied: the vendor app appears to have hung. "
                "This is an acquisition failure, not a cartridge "
                "verdict. Recommended recovery: "
                "stop the dump in the vendor app, power-cycle the "
                "reader, and retry with a manual size. The decision "
                "is yours; nothing has been stopped automatically."
                + self._suffix(), self.calibrated)
        if s.elapsed_s >= 300 and s.port_occupied:
            return WedgeStatus(
                "review",
                "Five minutes with no output file and the port "
                "occupied: worth an operator review. The vendor app "
                "may still be working; it writes only at completion."
                + self._suffix(), self.calibrated)
        if s.elapsed_s >= 180:
            return WedgeStatus(
                "status",
                "Long read in progress (over three minutes). No "
                "output file yet is expected: the vendor app writes "
                "only at completion." + self._suffix(),
                self.calibrated)
        if s.elapsed_s >= 60:
            return WedgeStatus(
                "status",
                "Read in progress. No output file yet is normal: "
                "the vendor app writes only at completion."
                + self._suffix(), self.calibrated)
        return WedgeStatus("ok", "Read in progress.", self.calibrated)
