"""Round 3, item 5: transactional case committing.

Wraps casepkg.export_case / import_case_package with a staged,
validated, atomic-ish commit into a case store:

    store/
      index.json            {"format": "cartdiag-case-store", ...}
      case-<id>/            the committed package for a case
      .staging/case-<id>-<uuid8>/   in-flight / failed exports
      .superseded/          previous package, held until the new
                            commit (package + index) is in place
      quarantine/           staging dirs moved aside by
                            quarantine_staging()

On ANY failure the staging dir is left in place under .staging
(never silently deleted), a previous committed package for the
case stays readable, and the index keeps pointing at it.
"""

import hashlib
import json
import os
import shutil
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import casepkg, schema

STAGES = ("export", "validate", "move", "index")
INDEX_FORMAT = "cartdiag-case-store"


class CaseCommitError(RuntimeError):
    """A commit failed at a named stage. Carries .stage and
    .case_id; the original error is chained when there is one."""

    def __init__(self, stage, case_id, message=None):
        self.stage = stage
        self.case_id = case_id
        super().__init__(
            message or f"case commit failed at stage {stage!r}"
            f" for case {case_id}")


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


def _stamp():
    return datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")


def _uuid8():
    return uuid.uuid4().hex[:8]


# ------------------------------------------------------------- validation

def _validate_package(pkg_dir, manifest):
    """Raise ValueError unless the staged package at pkg_dir is
    complete and internally consistent."""
    pkg_dir = Path(pkg_dir)
    for name in ("case.sqlite", "manifest.json"):
        if not (pkg_dir / name).is_file():
            raise ValueError(f"staged package is missing {name}")
    dump_info = manifest.get("dump")
    if dump_info is not None:
        dump_path = pkg_dir / "dump.bin"
        if not dump_path.is_file():
            raise ValueError("manifest names a dump but dump.bin"
                             " is missing from the staged package")
        data = dump_path.read_bytes()
        if len(data) != dump_info.get("size_bytes"):
            raise ValueError("staged dump.bin size does not match"
                             " the manifest")
        if hashlib.sha256(data).hexdigest() != dump_info.get("sha256"):
            raise ValueError("staged dump.bin hash does not match"
                             " the manifest")
    conn = schema.connect(pkg_dir / "case.sqlite")
    try:
        row = conn.execute("PRAGMA integrity_check").fetchone()
        integrity = row[0] if row else None
        if integrity != "ok":
            raise ValueError(
                f"staged case.sqlite integrity_check: {integrity}")
        fk_rows = conn.execute("PRAGMA foreign_key_check").fetchall()
        if fk_rows:
            raise ValueError(
                f"staged case.sqlite has {len(fk_rows)} foreign"
                " key violation(s)")
    finally:
        conn.close()


def verify_package(package_dir):
    """Open a package DB in a fresh connection and report its
    integrity + foreign-key state without modifying anything."""
    package_dir = Path(package_dir)
    files = []
    if package_dir.is_dir():
        files = sorted(p.name for p in package_dir.iterdir()
                       if p.is_file())
    db_path = package_dir / "case.sqlite"
    if not db_path.is_file():
        return {"ok": False, "integrity": "missing",
                "fk_violations": 0, "files": files}
    integrity = "error"
    fk_violations = 0
    try:
        conn = schema.connect(db_path)
        try:
            row = conn.execute("PRAGMA integrity_check").fetchone()
            integrity = row[0] if row else "error"
            fk_violations = len(
                conn.execute("PRAGMA foreign_key_check").fetchall())
        finally:
            conn.close()
    except sqlite3.Error as exc:
        integrity = f"error: {exc}"
    ok = (integrity == "ok" and fk_violations == 0
          and "manifest.json" in files)
    return {"ok": ok, "integrity": integrity,
            "fk_violations": fk_violations, "files": files}


# ------------------------------------------------------------------ index

def _read_index(store_dir):
    """Return the parsed index dict, or None if missing/corrupt."""
    path = Path(store_dir) / "index.json"
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or \
            data.get("format") != INDEX_FORMAT or \
            not isinstance(data.get("cases"), dict):
        return None
    return data


def _rebuild_entries(store_dir):
    """Rebuild index entries from committed package manifests."""
    store_dir = Path(store_dir)
    entries = []
    if not store_dir.is_dir():
        return entries
    for pkg_dir in sorted(store_dir.glob("case-*")):
        if not pkg_dir.is_dir():
            continue
        try:
            manifest = json.loads(
                (pkg_dir / "manifest.json").read_text())
            case_id = int(manifest["case_id"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        dump = manifest.get("dump") or {}
        entries.append({
            "case_id": case_id,
            "title": manifest.get("title"),
            "package": pkg_dir.name,
            "committed_at": manifest.get("exported_at"),
            "dump_sha256": dump.get("sha256"),
            "dump_size": dump.get("size_bytes"),
        })
    entries.sort(key=lambda e: e["case_id"])
    return entries


def _write_index(store_dir, index):
    """Write index.json atomically: temp file + os.replace."""
    store_dir = Path(store_dir)
    tmp = store_dir / f".index-{_uuid8()}.tmp"
    tmp.write_text(json.dumps(index, indent=2) + "\n")
    try:
        os.replace(tmp, store_dir / "index.json")
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def list_committed(store_dir):
    """List committed cases from index.json. A missing/corrupt
    index never raises: entries are rebuilt from the committed
    packages' manifests when possible, else []."""
    index = _read_index(store_dir)
    if index is not None:
        entries = list(index["cases"].values())
        entries.sort(key=lambda e: e.get("case_id", 0))
        return entries
    return _rebuild_entries(store_dir)


def committed_package_dir(store_dir, case_id):
    """The committed package dir for case_id, or None."""
    store_dir = Path(store_dir)
    index = _read_index(store_dir)
    if index is not None:
        entry = index["cases"].get(str(case_id))
        if entry and entry.get("package"):
            candidate = store_dir / entry["package"]
            if candidate.is_dir():
                return candidate
    candidate = store_dir / f"case-{case_id}"
    return candidate if candidate.is_dir() else None


# ----------------------------------------------------------------- commit

def commit_case(conn, case_id, store_dir, dumps_dir, fail_at=None):
    """Transactionally commit one case into the store at store_dir.

    Stages: export -> validate -> move -> index. fail_at (test
    hook) names a stage at which to raise CaseCommitError after
    the earlier stages have run for real.
    """
    if fail_at is not None and fail_at not in STAGES:
        raise ValueError(f"unknown fail_at stage: {fail_at!r}")
    store_dir = Path(store_dir)
    dumps_dir = Path(dumps_dir)
    staging_root = store_dir / ".staging"
    staging_dir = staging_root / f"case-{case_id}-{_uuid8()}"
    committed_dir = store_dir / f"case-{case_id}"
    superseded_dir = None
    moved = False          # new package is sitting at committed_dir
    set_aside = False      # previous package is at superseded_dir
    manifest = None

    def fail(stage, message=None, cause=None):
        err = CaseCommitError(stage, case_id, message)
        if cause is not None:
            raise err from cause
        raise err

    try:
        # ------------------------------------------------ export
        try:
            if fail_at == "export":
                staging_dir.mkdir(parents=True, exist_ok=True)
                fail("export", "injected failure at stage 'export'")
            manifest = casepkg.export_case(
                conn, case_id, staging_dir, dumps_dir)
        except CaseCommitError:
            raise
        except Exception as exc:
            raise CaseCommitError("export", case_id) from exc

        # ------------------------------------------------ validate
        try:
            if fail_at == "validate":
                fail("validate",
                     "injected failure at stage 'validate'")
            _validate_package(staging_dir, manifest)
        except CaseCommitError:
            raise
        except Exception as exc:
            raise CaseCommitError("validate", case_id) from exc

        # --------------------------------------------------- move
        try:
            if fail_at == "move":
                fail("move", "injected failure at stage 'move'")
            store_dir.mkdir(parents=True, exist_ok=True)
            if committed_dir.exists():
                aside_root = store_dir / ".superseded"
                aside_root.mkdir(parents=True, exist_ok=True)
                superseded_dir = aside_root / (
                    f"case-{case_id}-{_stamp()}-{_uuid8()}")
                os.replace(committed_dir, superseded_dir)
                set_aside = True
            os.replace(staging_dir, committed_dir)
            moved = True
        except CaseCommitError:
            raise
        except Exception as exc:
            raise CaseCommitError("move", case_id) from exc

        # -------------------------------------------------- index
        dump_info = manifest.get("dump") or {}
        entry = {
            "case_id": int(case_id),
            "title": manifest.get("title"),
            "package": committed_dir.name,
            "committed_at": _now_iso(),
            "dump_sha256": dump_info.get("sha256"),
            "dump_size": dump_info.get("size_bytes"),
        }
        try:
            if fail_at == "index":
                fail("index", "injected failure at stage 'index'")
            index = _read_index(store_dir) or {
                "format": INDEX_FORMAT, "cases": {}}
            index["cases"][str(case_id)] = entry
            _write_index(store_dir, index)
        except CaseCommitError:
            raise
        except Exception as exc:
            raise CaseCommitError("index", case_id) from exc
    except CaseCommitError:
        # Roll the move back, if it happened: the new package goes
        # back to its staging dir (left in place, quarantinable)
        # and the previous committed package is restored. The
        # index was never replaced, so it still points at the
        # previous package.
        if moved:
            try:
                staging_root.mkdir(parents=True, exist_ok=True)
                if committed_dir.exists() and not staging_dir.exists():
                    os.replace(committed_dir, staging_dir)
            except OSError:
                pass
        if set_aside and superseded_dir is not None \
                and superseded_dir.exists() \
                and not committed_dir.exists():
            try:
                os.replace(superseded_dir, committed_dir)
            except OSError:
                pass
        raise

    # Success: the superseded package is deleted only now, with
    # the new package and the index both in place.
    if set_aside and superseded_dir is not None \
            and superseded_dir.exists():
        shutil.rmtree(superseded_dir, ignore_errors=True)
    return {"status": "committed", "case_id": int(case_id),
            "package_dir": str(committed_dir), "index_entry": entry}


def quarantine_staging(store_dir):
    """Move every entry under .staging/ into store/quarantine/
    (name-clash safe). Returns the names moved (destination
    names). Committed case-*/ dirs and the index are never
    touched."""
    store_dir = Path(store_dir)
    staging_root = store_dir / ".staging"
    if not staging_root.is_dir():
        return []
    moved_names = []
    quarantine_dir = store_dir / "quarantine"
    for entry in sorted(staging_root.iterdir()):
        quarantine_dir.mkdir(parents=True, exist_ok=True)
        dest = quarantine_dir / entry.name
        if dest.exists():
            dest = quarantine_dir / f"{entry.name}-{_uuid8()}"
        shutil.move(str(entry), str(dest))
        moved_names.append(dest.name)
    return moved_names
