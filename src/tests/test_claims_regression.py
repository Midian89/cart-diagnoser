"""Regression tests for the claims layer.

Found in live use 2026-12-23: the first non-Batman Genesis dump
(Red Zone) produced routing claims with status 'unknown' (a net with
no routing edges recorded), and validate_claims raised
ClaimUpgradeError on it, crashing the whole diagnose run. 'unknown'
is a no-information marker -- it claims nothing -- so the G8 guard
must allow it exactly like the 'unresolved' suppression marker.
"""

import pytest

from cartdiag import claims


def test_guard_allows_unknown_marker():
    claims.guard_claim("unknown", [])
    claims.guard_claim("unknown", ["document_derived"])


def test_routing_claim_without_edges_is_unknown_and_validates():
    claim = claims.routing_claim("D8", [], [])
    assert claim["status"] == "unknown"
    assert claim["location"] is None
    assert claims.validate_claims([claim], {"D8": ["document_derived"]})


def test_guard_still_rejects_upgrades():
    with pytest.raises(claims.ClaimUpgradeError):
        claims.guard_claim("electrically_verified", ["photo_inferred"])
    with pytest.raises(claims.ClaimUpgradeError):
        claims.guard_claim("not_a_status", ["document_derived"])
