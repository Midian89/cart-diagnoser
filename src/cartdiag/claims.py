"""Claim layer (design gate G8).

Every statement the system makes about physical routing passes through
here. The rule: a claim may never carry a stronger verification status
than the evidence underneath it, and an unresolved via produces an
explicit UNRESOLVED marker -- never a route, never a location.

- document_derived joins may be stated as connectivity, labelled as
  document-derived.
- photo_inferred routes may be described, labelled photo-derived and
  explicitly not continuity-verified.
- unverified vias suppress routing claims for their net entirely.
- Coordinates are never emitted for a node that has none recorded.
"""

from . import enums

RANK = enums.VERIFICATION_RANK


class ClaimUpgradeError(ValueError):
    """Raised when a claim would outrank its evidence (G8 violation)."""


def guard_claim(claim_status, evidence_statuses):
    """Enforce G8 for a single claim.

    claim_status: the verification status the claim wants to carry, or
    'unresolved' for a suppression marker (always allowed), or
    'unknown' for a no-information marker (claims nothing, always
    allowed).
    evidence_statuses: verification statuses of the underlying records.
    """
    if claim_status in ("unresolved", "unknown"):
        return
    if claim_status not in RANK:
        raise ClaimUpgradeError(f"unknown claim status: {claim_status!r}")
    if not evidence_statuses:
        raise ClaimUpgradeError(
            f"claim with status {claim_status!r} has no evidence")
    weakest = min(RANK[s] for s in evidence_statuses)
    if RANK[claim_status] > weakest:
        raise ClaimUpgradeError(
            f"claim status {claim_status!r} outranks weakest evidence "
            f"({min(evidence_statuses, key=lambda s: RANK[s])!r})")


def join_claim(pin_number, pin_signal, finger_label, finger_signal, status,
               claim_id=None, evidence_refs=None, scope=None):
    """A pin-to-finger connectivity claim, labelled with its basis.

    Provenance (Round 1, item 3): every claim carries a claim_id,
    evidence_refs (the graph records underneath it, in the frozen
    verification vocabulary), a scope (set by the caller; None until
    then), an evidence_status (== the claim's status) and an
    authorization slot (None until the authorization service stamps
    it in service.diagnose_dump).
    """
    guard_claim(status, [status])
    if evidence_refs is None:
        evidence_refs = [{"kind": "graph_edge", "purpose": "join",
                          "status": status}]
    return {
        "kind": "connectivity",
        "status": status,
        "text": (
            f"ROM pin {pin_number} ({pin_signal}) connects to edge "
            f"finger {finger_label} ({finger_signal}) "
            f"[{status.replace('_', ' ')}]."
        ),
        "location": None,
        "claim_id": claim_id or f"connectivity:{finger_signal}",
        "evidence_refs": evidence_refs,
        "scope": scope,
        "evidence_status": status,
        "authorization": None,
    }


def _route_evidence_refs(route_edges, via_nodes):
    """Evidence references for a routing claim, built from the graph
    records themselves (edges with their purposes, via nodes)."""
    refs = [{"kind": "graph_edge",
             "purpose": e.get("purpose", "route"),
             "status": e["verification_status"]}
            for e in route_edges]
    refs += [{"kind": "graph_node", "purpose": "via",
              "status": n["verification_status"]}
             for n in via_nodes]
    return refs


def routing_claim(net_name, route_edges, via_nodes, claim_id=None,
                  evidence_refs=None, scope=None):
    """Build the routing claim for one net from its graph records.

    route_edges: dicts with verification_status.
    via_nodes: dicts with verification_status, x, y.
    Returns a claim dict; for nets crossing an unverified via the claim
    is a suppression marker with status 'unresolved' and no location.
    Provenance fields (claim_id / evidence_refs / scope /
    evidence_status / authorization) follow the same contract as
    join_claim.
    """
    if evidence_refs is None:
        evidence_refs = _route_evidence_refs(route_edges, via_nodes)
    provenance = {
        "claim_id": claim_id or f"routing:{net_name}",
        "evidence_refs": evidence_refs,
        "scope": scope,
        "authorization": None,
    }
    open_vias = [n for n in via_nodes
                 if n["verification_status"] == "unverified"]
    if open_vias:
        return {
            "kind": "routing",
            "net": net_name,
            "status": "unresolved",
            "text": (
                f"Route of net {net_name} is UNRESOLVED: the net "
                f"crosses board faces through a via whose location "
                f"has not been verified. No route or location is "
                f"claimed for this net."
            ),
            "location": None,
            "evidence_status": "unresolved",
            **provenance,
        }
    if route_edges:
        weakest = min(
            (e["verification_status"] for e in route_edges),
            key=lambda s: RANK[s],
        )
        guard_claim(weakest, [e["verification_status"] for e in route_edges])
        if weakest == "photo_inferred":
            text = (
                f"Photo-derived route for net {net_name}: recorded "
                f"from board photographs; NOT continuity-verified. "
                f"Treat as a guide for probing, not as fact."
            )
        else:
            text = (
                f"Route for net {net_name} is recorded with status "
                f"{weakest.replace('_', ' ')}."
            )
        return {
            "kind": "routing",
            "net": net_name,
            "status": weakest,
            "text": text,
            "location": None,
            "evidence_status": weakest,
            **provenance,
        }
    return {
        "kind": "routing",
        "net": net_name,
        "status": "unknown",
        "text": f"No routing information recorded for net {net_name}.",
        "location": None,
        "evidence_status": "unknown",
        **provenance,
    }


def validate_claim_provenance(claim_list):
    """Provenance completeness gate (Round 1, item 3).

    Every non-marker claim must carry a claim_id, a non-empty
    evidence_refs list and an evidence_status. Marker claims
    ('unresolved' suppression / 'unknown' no-information) claim
    nothing and are exempt. A missing evidence reference is a typed
    failure (ClaimUpgradeError) -- never a silent default. This is a
    separate gate from validate_claims, whose behaviour is unchanged.
    Returns True or raises ClaimUpgradeError.
    """
    for claim in claim_list:
        status = claim.get("status")
        if status in ("unresolved", "unknown"):
            continue
        if not claim.get("claim_id"):
            raise ClaimUpgradeError(
                f"claim with status {status!r} has no claim_id: "
                "provenance is incomplete")
        if not claim.get("evidence_refs"):
            raise ClaimUpgradeError(
                f"claim {claim.get('claim_id')!r} has no evidence "
                "references: provenance is incomplete")
        if not claim.get("evidence_status"):
            raise ClaimUpgradeError(
                f"claim {claim.get('claim_id')!r} has no "
                "evidence_status: provenance is incomplete")
    return True


def validate_claims(claims, evidence_by_net):
    """Walk a report's claims and verify none outranks its evidence.

    evidence_by_net: {net_name: [verification_status, ...]}.
    Returns True or raises ClaimUpgradeError.
    """
    for claim in claims:
        if claim.get("kind") != "routing":
            continue
        net = claim.get("net")
        if net in evidence_by_net:
            guard_claim(claim["status"], evidence_by_net[net])
        if claim.get("location") is not None and claim["status"] in (
                "unresolved", "unknown", "unverified"):
            raise ClaimUpgradeError(
                f"claim for net {net} carries a location while "
                f"unresolved")
    return True
