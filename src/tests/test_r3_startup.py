"""Round 3, items 2+7 (backend): first-run startup preparation."""

import shutil
import sys
from pathlib import Path

from cartdiag import startup

ROOT = Path(__file__).resolve().parents[2]
REPO_DAT_DIR = ROOT / "data" / "dat"

MINI_PORT = {"device": "COM5", "description": "STMicroelectronics"
             " Virtual COM Port", "vid": startup.MINI_VID,
             "pid": startup.MINI_PID}


def _codes(report):
    return [p["code"] for p in report["problems"]]


# ------------------------------------------------------------- reader

def test_reader_detected():
    status = startup.reader_status(ports=[MINI_PORT],
                                   serial_available=True)
    assert status["state"] == "detected"
    assert status["port"] == "COM5"


def test_reader_unavailable_names_what_was_seen():
    other = {"device": "COM3", "description": "USB Serial Device",
             "vid": 0x1234, "pid": 0x5678}
    status = startup.reader_status(ports=[other],
                                   serial_available=True)
    assert status["state"] == "unavailable"
    assert status["port"] is None
    assert "COM3" in status["detail"]
    empty = startup.reader_status(ports=[], serial_available=True)
    assert empty["state"] == "unavailable"
    assert empty["port"] is None


def test_reader_not_configured_without_pyserial():
    status = startup.reader_status(ports=[MINI_PORT],
                                   serial_available=False)
    assert status["state"] == "not_configured"
    assert status["port"] is None


def test_list_serial_ports_returns_list():
    # pyserial is not in the test venv, so this is [] there; the
    # contract is only that it returns a list and never raises.
    assert isinstance(startup.list_serial_ports(), list)


# ---------------------------------------------------------- prepare_home

def test_prepare_home_fresh(tmp_path):
    home = tmp_path / "home"
    report = startup.prepare_home(home)
    assert report["home"] == str(home)
    for rel in ("data", "data/dat", "cases", "logs", "acquired"):
        assert (home / rel).is_dir(), rel
        assert str(home / rel) in report["created_dirs"]
    assert report["writable"] is True
    assert report["dataset"]["db_state"] == "will_seed"
    assert report["dataset"]["dat"] == "missing"
    assert report["dataset"]["dat_path"] is None
    assert "catalogue_dat_missing" in _codes(report)
    message = next(p["message"] for p in report["problems"]
                   if p["code"] == "catalogue_dat_missing")
    assert "Diagnosis still works" in message
    assert report["native_reader"] == "unavailable"
    assert report["reader"]["state"] in (
        "detected", "unavailable", "not_configured")
    # No probe file is left behind.
    assert not list((home / "data").glob(".startup-probe-*"))


def test_prepare_home_with_real_dat(tmp_path):
    dats = sorted(REPO_DAT_DIR.glob("*.dat"))
    assert dats, "repo DAT missing"
    home = tmp_path / "home"
    dat_dir = home / "data" / "dat"
    dat_dir.mkdir(parents=True)
    shutil.copyfile(dats[0], dat_dir / dats[0].name)
    report = startup.prepare_home(home)
    assert report["dataset"]["dat"] == "found"
    assert report["dataset"]["dat_path"] == str(
        dat_dir / dats[0].name)
    assert "catalogue_dat_missing" not in _codes(report)


def test_prepare_home_healthy_db_present(tmp_path):
    import sqlite3
    home = tmp_path / "home"
    data = home / "data"
    data.mkdir(parents=True)
    conn = sqlite3.connect(data / "cartdiag.db")
    conn.execute("CREATE TABLE t (id INTEGER)")
    conn.commit()
    conn.close()
    report = startup.prepare_home(home)
    assert report["dataset"]["db_state"] == "present"
    assert "dataset_corrupt" not in _codes(report)
    assert (data / "cartdiag.db").exists()


def test_prepare_home_corrupt_db_quarantined(tmp_path):
    home = tmp_path / "home"
    data = home / "data"
    data.mkdir(parents=True)
    (data / "cartdiag.db").write_bytes(b"this is not sqlite at all"
                                       b" \x00\x01\x02" * 16)
    report = startup.prepare_home(home)
    assert report["dataset"]["db_state"] == "corrupt_quarantined"
    assert "dataset_corrupt" in _codes(report)
    assert not (data / "cartdiag.db").exists()
    quarantined = list(data.glob("cartdiag.db.corrupt-*"))
    assert len(quarantined) == 1
    message = next(p["message"] for p in report["problems"]
                   if p["code"] == "dataset_corrupt")
    assert str(quarantined[0]) in message
    assert "fresh dataset" in message


def test_prepare_home_inside_meipass_creates_nothing(tmp_path,
                                                     monkeypatch):
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle), raising=False)
    home = bundle / "home"
    report = startup.prepare_home(home)
    assert "home_in_temp_extraction" in _codes(report)
    assert report["created_dirs"] == []
    assert not home.exists()
    assert list(bundle.iterdir()) == []


def test_prepare_home_outside_meipass_still_works(tmp_path,
                                                  monkeypatch):
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle), raising=False)
    home = tmp_path / "elsewhere"
    report = startup.prepare_home(home)
    assert "home_in_temp_extraction" not in _codes(report)
    assert (home / "data").is_dir()


def test_prepare_home_spaces_and_non_ascii(tmp_path):
    home = tmp_path / "my höme ünïcode" / "cart diag home"
    report = startup.prepare_home(home)
    assert report["writable"] is True
    assert (home / "data" / "dat").is_dir()
    assert (home / "cases").is_dir()
    assert report["dataset"]["db_state"] == "will_seed"
