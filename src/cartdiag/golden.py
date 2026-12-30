"""Golden-case fixtures (Round 1, item 1).

Batman and Red Zone are frozen as immutable golden cases: the
original dumps (hash-pinned), their acquisition metadata, and the
expected content of ALL FIVE surfaces (engine claims, report, probe
sheet, schematic, map view model). This module extracts a canonical
surface fingerprint from one live pipeline run; the frozen spec
(golden/golden-cases.json) stores the expected fingerprint, and the
round-1 tests prove the fingerprint does not move with processing
order, prior state, application restart, or save/reopen.

Canonicalization rules: volatile values are excluded or normalized
(case/acquisition ids, the probe sheet's generated date); everything
that carries diagnostic meaning is kept verbatim -- observations,
identification state, applicability decision, the authorized and
withheld claim sets, and the versions every artifact names.
"""

import hashlib
import json
import re
from pathlib import Path

from . import report as reportmod
from . import service

SPEC_PATH = (Path(__file__).resolve().parents[2]
             / "golden" / "golden-cases.json")

_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def load_spec():
    return json.loads(SPEC_PATH.read_text(encoding="utf-8"))


def _text_digest(text):
    normalized = _DATE_RE.sub("<date>", text or "")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _claim_key(claim):
    return [claim.get("claim_id"), claim.get("status")]


def canonical_fingerprint(conn, result):
    """The canonical five-surface fingerprint of one diagnosis."""
    rep = result["report"]
    sheet = service.probe_sheet_for_case(conn, result)
    cluster = rep.get("spatial_cluster") or {}
    svg = service.schematic_for_case(
        conn, result,
        faulty_pins=sorted(cluster.get("faulty_pins", [])))
    vm = result["map_view_model"]
    cat = rep.get("catalogue_identification") or {}
    top = (cat.get("candidates") or [{}])[0]
    lv = rep.get("logical_view") or {}
    return {
        "versions": rep.get("versions"),
        "engine": {
            "size": rep["size"],
            "sha256": rep["sha256"],
            "classification": rep["classification"],
            "platform": rep["platform"],
            "constant_zero_data_bits": rep["constant_zero_data_bits"],
            "constant_one_data_bits":
                rep["constant_one_data_bits"],
            "constant_zero_byte_bits":
                rep["constant_zero_byte_bits"],
            "alias_bits": (rep.get("alias") or {}).get("bits"),
            "alias_mask_hex": (rep.get("alias") or {}).get("mask_hex"),
            "alias_unique_bytes":
                (rep.get("alias") or {}).get("unique_bytes"),
            "header_checksum_valid":
                (rep.get("header") or {}).get("checksum_valid"),
        },
        "identification": {
            "fingerprint_game":
                (rep.get("identification") or {}).get("game"),
            "summary": rep.get("identification_summary"),
            "catalogue": {
                "state": cat.get("state"),
                "result_status": cat.get("result_status"),
                "best": cat.get("best"),
                "candidate_count": cat.get("candidate_count"),
                "top_score": (round(top["agreement"], 3)
                              if "agreement" in top else None),
            },
        },
        "applicability": {
            "state": (rep.get("board_applicability") or {}).get("state"),
            "established_scope": (rep.get("board_applicability")
                                  or {}).get("established_scope"),
            "board_model_number": (rep.get("board_applicability")
                                   or {}).get("board_model_number"),
        },
        "claims": {
            "authorized": sorted(
                _claim_key(c) for c in rep.get("claims", [])),
            "rejections": sorted(
                [r.get("claim_id"), r.get("reason_code")]
                for r in rep.get("claim_rejections", [])),
        },
        "report_text_sha256": _text_digest(reportmod.render_text(rep)),
        "probe_sheet": {
            "rows": [[r["pin"], r["signal"], r["finger"],
                      r["routing_status"]] for r in sheet["rows"]],
            "text_sha256": _text_digest(sheet["text"]),
        },
        "schematic": (None if svg is None else {
            "sha256": hashlib.sha256(svg.encode("utf-8")).hexdigest(),
            "bytes": len(svg.encode("utf-8")),
        }),
        "map_view_model": {
            "state": vm["state"],
            "board_identity": vm["board_identity"],
            "faulty_pins": sorted(vm["faulty_pins"]),
            "geometry_present": vm["geometry"] is not None,
            "logical_view": (None if not lv else {
                "data_lanes": [e["line"] for e in lv["data_lanes"]],
                "address_bits": [e["bit"] for e in lv["address_bits"]],
                "unique_bytes": (lv.get("aliasing") or {}).get(
                    "unique_bytes"),
                "physical_status": lv["physical_status"],
            }),
        },
    }


def diagnose_fingerprint(conn, data, file_name, dumps_dir,
                         rig_id="golden-rig"):
    """Run the pipeline for one dump and fingerprint the result."""
    result = service.diagnose_dump(
        conn, data, file_name=file_name, dumps_dir=dumps_dir,
        rig_id=rig_id)
    return canonical_fingerprint(conn, result), result
