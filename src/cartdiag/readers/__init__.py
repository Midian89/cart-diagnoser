"""CartridgeReader interface (V2 spec section 6).

Every acquisition source -- the future native RetroBlaster reader,
the guided vendor-app fallback, and test fakes -- implements this
one protocol, so the engine and GUI never change when a reader is
swapped. Bytes stream to a temp artifact, are hashed incrementally,
and are committed atomically; partial artifacts are first-class
(expected length, received/missing ranges, termination reason,
hash) and are never padded and never presented as complete.
"""

from dataclasses import dataclass, field


# Event kinds emitted by readers.
DEVICE_CONNECTED = "device_connected"
DEVICE_DISCONNECTED = "device_disconnected"
READ_CONFIGURED = "read_configured"
READ_STARTED = "read_started"
READ_PROGRESS = "read_progress"
READ_COMPLETED = "read_completed"
READ_FAILED = "read_failed"
READ_WARNING = "read_warning"
READ_CANCELLED = "read_cancelled"


@dataclass
class ReaderDevice:
    device_id: str
    label: str
    detail: str = ""


@dataclass
class ReaderEvent:
    kind: str
    message: str = ""
    # Acquisition progress with real units; total=None is an honest
    # indeterminate state (the vendor app gives no byte counts).
    done: float = 0
    total: float | None = None
    unit: str = ""
    artifact: object = None


@dataclass
class ReadRequest:
    family: str                       # 'genesis', 'n64', ...
    expected_size: int | None = None  # bytes, when known
    manual_size: bool = False         # operator-forced size
    known_dead: bool = False          # dead-cart handling applies
    dumps_dir: str | None = None
    file_stem: str = "dump"


@dataclass
class AcquisitionArtifact:
    """A committed (or partial) acquisition artifact."""
    path: str
    expected_size: int | None = None
    received_size: int = 0
    received_ranges: list = field(default_factory=list)  # [(start, end)]
    missing_ranges: list = field(default_factory=list)   # [(start, end)]
    termination_reason: str = "complete"  # complete|unplug|error|cancelled
    sha256: str = ""
    complete: bool = False

    @property
    def partial(self):
        return not self.complete


class CartridgeReader:
    """Protocol base. Implementations override every method."""

    reader_id = "abstract"
    label = "Abstract reader"

    def enumerate_devices(self):
        raise NotImplementedError

    def connect(self, device_id):
        """Yield ReaderEvents; ends with DEVICE_CONNECTED or
        READ_FAILED."""
        raise NotImplementedError

    def configure(self, request):
        raise NotImplementedError

    def read(self):
        """Yield ReaderEvents (progress, then READ_COMPLETED with an
        AcquisitionArtifact, or READ_FAILED / READ_CANCELLED)."""
        raise NotImplementedError

    def cancel(self):
        raise NotImplementedError

    def disconnect(self):
        raise NotImplementedError
