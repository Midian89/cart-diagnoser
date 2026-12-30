"""Release identity (Round 3, item 7).

One place that answers "what is this build": the application
version, the diagnostic engine version, the schema version, and
the active dataset release + its DAT hash. The portable release
manifest (evidence/RELEASE_MANIFEST.md) is generated from these
values plus the built exe's size and SHA-256, so the manifest can
never drift from the code it describes.
"""

import hashlib
import json
from pathlib import Path

from . import __version__ as APP_VERSION
from . import engine, schema


def build_info(conn=None):
    """Release identity dict. With a dataset connection, includes
    the active dataset release and the SHA-256 of the DAT it was
    populated from (recorded in the release manifest at import)."""
    info = {
        "app_version": APP_VERSION,
        "engine_version": engine.ENGINE_VERSION,
        "schema_version": schema.SCHEMA_VERSION,
        "dataset_release": None,
        "dataset_dat_sha256": None,
    }
    if conn is not None:
        try:
            row = conn.execute(
                "SELECT version, manifest_json FROM dataset_release"
                " ORDER BY id DESC LIMIT 1").fetchone()
        except Exception:
            row = None
        if row is not None:
            info["dataset_release"] = row[0]
            try:
                manifest = json.loads(row[1] or "{}")
                info["dataset_dat_sha256"] = manifest.get("dat_sha256")
            except Exception:
                pass
    return info


def exe_fingerprint(path):
    """Size + SHA-256 of a built executable, for the manifest."""
    data = Path(path).read_bytes()
    return {"size_bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest()}
