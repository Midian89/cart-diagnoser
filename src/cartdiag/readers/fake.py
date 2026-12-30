"""FakeReader: a deterministic in-memory CartridgeReader for tests
and headless development. Serves a fixed byte string in chunks,
can simulate an unplug mid-read (partial artifact with real
received/missing ranges), and never touches hardware.
"""

import hashlib
import os

from . import (AcquisitionArtifact, CartridgeReader, ReadRequest,
               ReaderDevice, ReaderEvent, DEVICE_CONNECTED,
               DEVICE_DISCONNECTED, READ_CANCELLED, READ_COMPLETED,
               READ_CONFIGURED, READ_FAILED, READ_PROGRESS,
               READ_STARTED)


class FakeReader(CartridgeReader):
    reader_id = "fake"
    label = "Fake reader (test double)"

    def __init__(self, data=b"", chunk_size=65536, fail_after=None,
                 connect_fails=False, device_count=1, port_owned=False):
        self._data = data
        self._chunk = chunk_size
        self._fail_after = fail_after  # bytes after which an unplug hits
        self._connect_fails = connect_fails
        self._device_count = device_count
        self._port_owned = port_owned
        self._request = None
        self._cancelled = False
        self.connected = False

    def enumerate_devices(self):
        return [ReaderDevice("fake-%d" % i, "Fake RetroBlaster Mini",
                             "in-memory test device")
                for i in range(self._device_count)]

    def connect(self, device_id):
        if self._port_owned:
            yield ReaderEvent(
                READ_FAILED,
                "port already owned by another process (port_owned)")
            return
        if self._connect_fails:
            yield ReaderEvent(READ_FAILED,
                              "fake reader: simulated connect failure")
            return
        self.connected = True
        yield ReaderEvent(DEVICE_CONNECTED,
                          "Fake reader connected (%s)" % device_id)

    def configure(self, request):
        self._request = request
        return ReaderEvent(READ_CONFIGURED,
                           "configured: %s" % request.family)

    def read(self):
        req = self._request or ReadRequest(family="genesis")
        expected = req.expected_size or len(self._data)
        yield ReaderEvent(READ_STARTED, "read started",
                          total=expected, unit="bytes")
        hasher = hashlib.sha256()
        received = 0
        out_path = None
        tmp_path = None
        if req.dumps_dir:
            os.makedirs(req.dumps_dir, exist_ok=True)
            tmp_path = os.path.join(
                req.dumps_dir, req.file_stem + ".partial")
            out_path = os.path.join(req.dumps_dir, req.file_stem + ".bin")
        sink = open(tmp_path, "wb") if tmp_path else None
        try:
            pos = 0
            while pos < len(self._data):
                if self._cancelled:
                    yield ReaderEvent(READ_CANCELLED, "read cancelled")
                    artifact = self._artifact(
                        tmp_path, out_path, expected, received, hasher,
                        "cancelled")
                    yield ReaderEvent(READ_CANCELLED,
                                      "read cancelled by operator",
                                      artifact=artifact)
                    return
                chunk = self._data[pos:pos + self._chunk]
                if (self._fail_after is not None
                        and received + len(chunk) > self._fail_after):
                    chunk = chunk[:self._fail_after - received]
                    if sink:
                        sink.write(chunk)
                    hasher.update(chunk)
                    received += len(chunk)
                    yield ReaderEvent(
                        READ_PROGRESS, "reading", done=received,
                        total=expected, unit="bytes")
                    artifact = self._artifact(
                        tmp_path, out_path, expected, received, hasher,
                        "unplug")
                    yield ReaderEvent(
                        READ_FAILED,
                        "device unplugged mid-read; partial artifact "
                        "kept (%d of %d bytes)" % (received, expected),
                        artifact=artifact)
                    return
                if sink:
                    sink.write(chunk)
                hasher.update(chunk)
                received += len(chunk)
                pos += len(chunk)
                yield ReaderEvent(READ_PROGRESS, "reading",
                                  done=received, total=expected,
                                  unit="bytes")
        finally:
            if sink:
                sink.close()
        complete = received >= expected
        artifact = self._artifact(tmp_path, out_path, expected,
                                  received, hasher,
                                  "complete" if complete else "error")
        yield ReaderEvent(READ_COMPLETED, "read complete",
                          done=received, total=expected, unit="bytes",
                          artifact=artifact)

    def _artifact(self, tmp_path, out_path, expected, received, hasher,
                  reason):
        complete = reason == "complete" and received >= expected
        path = tmp_path or ""
        if complete and tmp_path and out_path:
            os.replace(tmp_path, out_path)  # atomic commit
            path = out_path
        ranges = [(0, received)] if received else []
        missing = ([(received, expected)] if received < expected
                   else [])
        return AcquisitionArtifact(
            path=path, expected_size=expected, received_size=received,
            received_ranges=ranges, missing_ranges=missing,
            termination_reason=reason, sha256=hasher.hexdigest(),
            complete=complete)

    def cancel(self):
        self._cancelled = True

    def disconnect(self):
        self.connected = False
        yield ReaderEvent(DEVICE_DISCONNECTED, "fake reader removed")
