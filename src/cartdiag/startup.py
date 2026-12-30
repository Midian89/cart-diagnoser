"""Round 3, items 2+7 (backend): first-run startup preparation.

prepare_home() makes a Cart Diagnoser home directory safe to run
from -- directories created, writability probed, a corrupt dataset
DB quarantined (never deleted), and the No-Intro catalogue DAT
located -- and reports everything it found as a StartupReport
dict. It never writes into a PyInstaller temp extraction dir.
"""

import sqlite3
import sys
import uuid
from datetime import datetime
from pathlib import Path

MINI_VID = 0x0483
MINI_PID = 0x5740   # RetroBlaster Mini: STMicroelectronics VCP

_HOME_SUBDIRS = ("data", "data/dat", "cases", "logs", "acquired")


def list_serial_ports():
    """Serial ports via pyserial; [] if pyserial is unavailable."""
    try:
        from serial.tools import list_ports
    except Exception:
        return []
    ports = []
    try:
        for port in list_ports.comports():
            ports.append({
                "device": getattr(port, "device", None),
                "description": getattr(port, "description", None),
                "vid": getattr(port, "vid", None),
                "pid": getattr(port, "pid", None),
            })
    except Exception:
        return []
    return ports


def _serial_available():
    try:
        import serial.tools.list_ports  # noqa: F401
        return True
    except Exception:
        return False


def _describe_port(port):
    vid, pid = port.get("vid"), port.get("pid")
    id_text = (f"{vid:04X}:{pid:04X}"
               if isinstance(vid, int) and isinstance(pid, int)
               else "unknown VID:PID")
    return (f"{port.get('device')} ({port.get('description')},"
            f" {id_text})")


def reader_status(ports=None, serial_available=None):
    """Classify RetroBlaster Mini availability.

    serial_available False (pyserial unimportable) -> the reader
    is not_configured; a port with the Mini's VID/PID -> detected;
    anything else -> unavailable, with a detail naming what was
    seen.
    """
    if serial_available is None:
        serial_available = _serial_available()
    if not serial_available:
        return {
            "state": "not_configured",
            "detail": "pyserial is not available, so serial reader"
                      " support is not configured; file-based"
                      " diagnosis is unaffected.",
            "port": None,
        }
    if ports is None:
        ports = list_serial_ports()
    for port in ports:
        if port.get("vid") == MINI_VID and port.get("pid") == MINI_PID:
            return {
                "state": "detected",
                "detail": "RetroBlaster Mini detected at"
                          f" {port.get('device')}"
                          f" ({port.get('description')}).",
                "port": port.get("device"),
            }
    if ports:
        seen = "; ".join(_describe_port(p) for p in ports)
        detail = ("No RetroBlaster Mini (0483:5740) found."
                  f" Serial ports seen: {seen}.")
    else:
        detail = ("No RetroBlaster Mini (0483:5740) found;"
                  " no serial ports were seen.")
    return {"state": "unavailable", "detail": detail, "port": None}


def _stamp(now):
    if now is None:
        now = datetime.now()
    if isinstance(now, datetime):
        return now.strftime("%Y%m%d%H%M%S")
    return str(now)


def write_startup_log(home, report):
    """Persist the startup report as the app's startup log
    (Round 3, item 7: logs exist and contain no raw binary control
    characters -- every line passes the sanitize boundary)."""
    from pathlib import Path

    from .sanitize import sanitize_text
    home = Path(home)
    try:
        (home / "logs").mkdir(parents=True, exist_ok=True)
        lines = [
            "home: %s" % report.get("home"),
            "writable: %s" % report.get("writable"),
            "dataset: %s" % report.get("dataset"),
            "native_reader: %s" % report.get("native_reader"),
            "reader: %s" % (report.get("reader") or {}).get("state"),
        ]
        for prob in report.get("problems", []):
            lines.append("problem[%s]: %s" % (
                prob.get("code"), prob.get("message")))
        if not report.get("problems"):
            lines.append("problems: none")
        (home / "logs" / "startup.log").write_text(
            sanitize_text("\n".join(lines)) + "\n", encoding="utf-8")
    except OSError:
        pass


def prepare_home(home, now=None):
    """Prepare a Cart Diagnoser home directory; return the
    StartupReport dict described in the module docstring/spec."""
    home = Path(home)
    problems = []
    report = {
        "home": str(home),
        "created_dirs": [],
        "writable": False,
        "problems": problems,
        "dataset": {"db_state": "will_seed", "dat": "missing",
                    "dat_path": None},
        "native_reader": "unavailable",
        "reader": reader_status(),
    }

    # Never write into the PyInstaller temp extraction dir: it is
    # read-only in spirit and wiped when the app exits.
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        try:
            inside = home.resolve().is_relative_to(
                Path(meipass).resolve())
        except (OSError, ValueError):
            inside = False
        if inside:
            problems.append({
                "code": "home_in_temp_extraction",
                "message": "The application home resolves inside"
                           " the installer's temporary extraction"
                           f" directory ({meipass}); nothing was"
                           " created there. Choose a permanent home"
                           " directory instead.",
            })
            return report

    # ------------------------------------------------------ directories
    try:
        home.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        problems.append({
            "code": "storage_not_writable",
            "message": f"Could not create the home directory"
                       f" {home}: {exc}",
        })
        return report
    for rel in _HOME_SUBDIRS:
        target = home / rel
        existed = target.is_dir()
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            problems.append({
                "code": "storage_not_writable",
                "message": f"Could not create directory {target}:"
                           f" {exc}",
            })
            continue
        if not existed:
            report["created_dirs"].append(str(target))

    # ------------------------------------------------------ writability
    data_dir = home / "data"
    probe = data_dir / f".startup-probe-{uuid.uuid4().hex[:8]}"
    try:
        probe.write_text("cartdiag startup probe\n")
        probe.unlink()
        report["writable"] = True
    except OSError as exc:
        report["writable"] = False
        problems.append({
            "code": "storage_not_writable",
            "message": f"The data directory {data_dir} is not"
                       f" writable: {exc}",
        })

    # ------------------------------------------------------- dataset DB
    db_path = data_dir / "cartdiag.db"
    if db_path.exists():
        integrity = None
        error = None
        try:
            conn = sqlite3.connect(f"{db_path.as_uri()}?mode=ro",
                                   uri=True)
            try:
                row = conn.execute(
                    "PRAGMA integrity_check").fetchone()
                integrity = row[0] if row else None
            finally:
                conn.close()
        except Exception as exc:  # sqlite3.Error and friends
            error = exc
        if error is not None or integrity != "ok":
            quarantined = data_dir / (
                f"cartdiag.db.corrupt-{_stamp(now)}")
            try:
                db_path.rename(quarantined)
            except OSError:
                quarantined = db_path
            detail = (f"integrity_check returned {integrity!r}"
                      if error is None else str(error))
            report["dataset"]["db_state"] = "corrupt_quarantined"
            problems.append({
                "code": "dataset_corrupt",
                "message": "The existing dataset database at"
                           f" {db_path} failed its integrity"
                           f" check ({detail}) and was quarantined"
                           f" to {quarantined}; a fresh dataset"
                           " will be created in its place.",
            })
        else:
            report["dataset"]["db_state"] = "present"
    else:
        report["dataset"]["db_state"] = "will_seed"

    # -------------------------------------------------------------- DAT
    dat_dir = data_dir / "dat"
    dat_path = None
    if dat_dir.is_dir():
        for candidate in sorted(dat_dir.glob("*.dat")):
            name = candidate.name.lower()
            if "genesis" in name or "mega drive" in name:
                dat_path = candidate
                break
    if dat_path is not None:
        report["dataset"]["dat"] = "found"
        report["dataset"]["dat_path"] = str(dat_path)
    else:
        report["dataset"]["dat"] = "missing"
        report["dataset"]["dat_path"] = None
        problems.append({
            "code": "catalogue_dat_missing",
            "message": "The No-Intro catalogue DAT is not present"
                       f" in {dat_dir}. Diagnosis still works,"
                       " but catalogue identification is"
                       " unavailable until the DAT is placed in"
                       " data/dat.",
        })
    return report
