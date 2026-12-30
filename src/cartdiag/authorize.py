"""Claim authorization service (V2 spec, gate G9).

The claim layer (claims.py, G8) gates a claim against its evidence.
This service gates a claim against the CASE: a board-specific claim
(pin connectivity, routing, cluster membership) may be rendered for a
case only when that case's board applicability is established and an
AuthorizedBoardScope covers the claim. One authorization row is
written to claim_authorization per candidate claim -- authorized or
not -- so a withheld claim is as auditable as a rendered one.

Type separation is the enforcement: authorize_claims accepts an
AuthorizedBoardScope (or None). Passing an ApplicabilityAssessment --
the type that carries confidence -- raises TypeError. Confidence can
never authorize, by construction.

Production behaviour: unauthorized board claims are suppressed and
reported as explicit rejections (the report renders an
unresolved-evidence note). Dev/test behaviour: verify_renderable()
raises UnauthorizedClaimError for any claim id without an authorized
row, so a surface that tries to render an unauthorized claim fails
loudly in tests.
"""

from . import claims as claimmod
from .applicability import ApplicabilityAssessment, AuthorizedBoardScope


class UnauthorizedClaimError(ValueError):
    """A surface tried to render a claim with no authorization row."""


def claim_id_for(claim):
    """Stable id for a candidate claim within a case diagnosis."""
    existing = claim.get("claim_id")
    if existing:
        return existing
    kind = claim.get("kind", "claim")
    net = claim.get("net") or claim.get("signal") or "?"
    return f"{kind}:{net}"


def authorize_claims(conn, case_id, applicability_id, scope,
                     candidate_claims, evidence_by_net=None,
                     analysis_run_id=None):
    """Decide every candidate claim for a case and ledger the
    decisions. Returns (authorized_claims, rejections) where each
    rejection is {'claim_id', 'claim', 'reason_code'}.

    scope: AuthorizedBoardScope or None. Anything else (notably an
    ApplicabilityAssessment) raises TypeError.
    """
    if scope is not None and not isinstance(scope, AuthorizedBoardScope):
        raise TypeError(
            "authorize_claims accepts AuthorizedBoardScope only; "
            f"got {type(scope).__name__}. An assessment (which carries "
            "confidence) can never authorize claims -- convert it "
            "through the resolver's evidence rule "
            "(applicability.assessment_to_scope).")
    if isinstance(scope, ApplicabilityAssessment):  # unreachable, explicit
        raise TypeError("an assessment can never authorize claims")

    evidence_by_net = evidence_by_net or {}
    authorized, rejections = [], []
    for claim in candidate_claims:
        cid = claim_id_for(claim)
        required = claim.get("required_scope", "board_specific")
        ok, reason = _decide(scope, claim, required, evidence_by_net)
        conn.execute(
            "INSERT INTO claim_authorization (case_id,"
            " analysis_run_id, claim_id, applicability_id,"
            " required_scope, authorized, reason_code)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (case_id, analysis_run_id, cid, applicability_id,
             required, 1 if ok else 0, reason))
        if ok:
            authorized.append(claim)
        else:
            rejections.append({"claim_id": cid, "claim": claim,
                               "reason_code": reason})
    conn.commit()
    return authorized, rejections


def _decide(scope, claim, required, evidence_by_net):
    if scope is None:
        return False, "board_unresolved"
    if claim.get("board_revision_id") is not None and \
            scope.board_revision_id is not None and \
            claim["board_revision_id"] != scope.board_revision_id:
        return False, "board_mismatch"
    if required == "exact_revision" and \
            scope.established_scope != "exact_revision":
        return False, "revision_not_established"
    if required == "exact_revision" and scope.board_revision_id is None:
        return False, "revision_not_established"
    # G8 still applies underneath G9: a claim may not outrank its
    # evidence even when the board is established.
    if claim.get("kind") == "routing":
        net = claim.get("net")
        evidence = evidence_by_net.get(net)
        if evidence:
            try:
                claimmod.guard_claim(claim["status"], evidence)
            except claimmod.ClaimUpgradeError:
                return False, "g8_evidence_insufficient"
    return True, "authorized"


def verify_renderable(conn, case_id, claim_ids):
    """Dev/test gate: every claim id must have an authorized row for
    this case. Raises UnauthorizedClaimError otherwise."""
    for cid in claim_ids:
        row = conn.execute(
            "SELECT authorized FROM claim_authorization"
            " WHERE case_id = ? AND claim_id = ?"
            " ORDER BY id DESC LIMIT 1", (case_id, cid)).fetchone()
        if row is None:
            raise UnauthorizedClaimError(
                f"claim {cid!r} has no authorization row for case "
                f"{case_id}: not renderable")
        if not row[0]:
            raise UnauthorizedClaimError(
                f"claim {cid!r} is not authorized for case {case_id}")
    return True


def authorization_summary(conn, case_id):
    """Counts of the case's authorization decisions, latest row per
    claim id."""
    rows = conn.execute(
        "SELECT claim_id, authorized, reason_code FROM"
        " claim_authorization WHERE case_id = ? ORDER BY id",
        (case_id,)).fetchall()
    latest = {}
    for r in rows:
        latest[r["claim_id"]] = (r["authorized"], r["reason_code"])
    return {
        "authorized": sum(1 for a, _ in latest.values() if a),
        "rejected": sum(1 for a, _ in latest.values() if not a),
        "rejections": [
            {"claim_id": cid, "reason_code": reason}
            for cid, (a, reason) in sorted(latest.items()) if not a],
    }
