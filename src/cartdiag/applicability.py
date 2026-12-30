"""Board applicability (V2 spec, gate G9).

The Red Zone failure class, designed out: in V1 the diagnose path
loaded the one board in the library (171-5703) for ANY Genesis dump,
so a different cartridge silently inherited Batman's pin map. G9 makes
board applicability a decision with evidence, recorded in an
append-only ledger, and makes the enforcement structural:

- An ApplicabilityAssessment is an opinion (state + confidence +
  evidence ids). It is a different TYPE from AuthorizedBoardScope.
- Only an evidence rule in the resolver converts an assessment into an
  AuthorizedBoardScope. Confidence values never authorize anything:
  the authorization service accepts AuthorizedBoardScope only.
- A BoardContext is one of two types. UnresolvedBoardContext carries
  NO graph (there is no attribute to accidentally read); the physical
  diagnosis dispatches on the type, so an unresolved case structurally
  cannot produce pin claims, route claims or clusters.
- The diagnose path never loads a board by platform name. A board
  graph enters a diagnosis only through an AuthorizedBoardContext.

Resolver rules (v2.0): a board revision recorded on the case itself --
board identity established from the physical cartridge at intake
(silkscreen / part marking / documented case evidence) -- establishes
the case at exact_revision scope. Anything less (family known, game
candidates, operator suspicion) stays a candidate state or unassigned;
candidates never carry a graph.
"""

import json
from dataclasses import dataclass, field

from . import enums

RESOLVER_VERSION = "2.0.0"

STATES = enums.APPLICABILITY_STATES


# ------------------------------------------------------------------ types

@dataclass
class ApplicabilityAssessment:
    """An opinion about a case's board. NOT an authorization."""
    state: str
    family: str | None = None
    confidence: float | None = None
    evidence_record_ids: list = field(default_factory=list)
    contradiction_record_ids: list = field(default_factory=list)
    candidate_board_model_ids: list = field(default_factory=list)
    board_model_id: int | None = None
    board_revision_id: int | None = None
    established_scope: str | None = None
    reason: str = ""


@dataclass(frozen=True)
class AuthorizedBoardScope:
    """The ONLY input the claim authorization service accepts.

    Produced exclusively by resolver evidence rules
    (assessment_to_scope). There is no constructor path from a
    confidence value to this type in the resolver: an assessment whose
    state is not 'established' converts to None.
    """
    board_model_id: int
    board_revision_id: int | None
    established_scope: str  # 'exact_revision' | 'board_model'


@dataclass
class UnresolvedBoardContext:
    """Board context for a case whose board is not established.

    Deliberately has no graph, pins or nets attributes: physical
    diagnosis code that receives this type has nothing to map onto.
    """
    family: str | None
    applicability_id: int | None
    reason: str
    state: str = "unassigned"


class AuthorizedBoardContext(dict):
    """Board context for an established case: the board graph snapshot
    (as a plain dict, for the existing report/schematic consumers)
    plus the AuthorizedBoardScope that entitles this diagnosis to it.
    """
    def __init__(self, scope, graph_snapshot, applicability_id=None):
        super().__init__(graph_snapshot or {})
        self.scope = scope
        self.board_model_id = scope.board_model_id
        self.board_revision_id = scope.board_revision_id
        self.applicability_id = applicability_id

    @property
    def graph_snapshot(self):
        return self


BoardContext = (UnresolvedBoardContext, AuthorizedBoardContext)


# ---------------------------------------------------------------- resolver

def assess_case(conn, case_id):
    """Assess one case's board applicability from its recorded
    evidence. Pure read: returns an ApplicabilityAssessment."""
    case = conn.execute(
        "SELECT cr.id, cr.platform_id, cr.board_revision_id,"
        " p.name AS platform_name FROM case_record cr"
        " LEFT JOIN platform p ON p.id = cr.platform_id"
        " WHERE cr.id = ?", (case_id,)).fetchone()
    if case is None:
        raise ValueError(f"no case_record with id {case_id}")
    family = case["platform_name"]

    if case["board_revision_id"] is not None:
        rev = conn.execute(
            "SELECT br.id, br.board_model_id, bm.model_number,"
            " br.completeness_status FROM board_revision br"
            " JOIN board_model bm ON bm.id = br.board_model_id"
            " WHERE br.id = ?", (case["board_revision_id"],)).fetchone()
        if rev is not None:
            return ApplicabilityAssessment(
                state="established",
                family=family,
                confidence=None,
                evidence_record_ids=[
                    f"case_record:{case_id}:board_revision_id"],
                board_model_id=rev["board_model_id"],
                board_revision_id=rev["id"],
                established_scope="exact_revision",
                reason=(
                    "Board revision %s is recorded on the case itself "
                    "from the physical cartridge's documented identity; "
                    "the case's own evidence establishes the board at "
                    "exact-revision scope."
                    % rev["model_number"]),
            )
        return ApplicabilityAssessment(
            state="rejected",
            family=family,
            evidence_record_ids=[
                f"case_record:{case_id}:board_revision_id"],
            contradiction_record_ids=[
                f"case_record:{case_id}:board_revision_id"],
            reason=(
                "The case names a board revision id that does not "
                "exist in the library; the recorded identity is "
                "contradicted by the dataset."),
        )

    return ApplicabilityAssessment(
        state="unassigned",
        family=family,
        evidence_record_ids=[],
        reason=(
            "No board evidence is recorded for this case: family is "
            "known from the dump, but no board model or revision is "
            "established by any evidence rule. Board-specific claims "
            "are not authorized."),
    )


def assessment_to_scope(assessment):
    """The single evidence-rule conversion from assessment to scope.

    Returns an AuthorizedBoardScope iff the assessment state is
    'established' with an established scope and a board identity.
    Confidence is never consulted -- it is not an input to this
    function, by construction.
    """
    if assessment.state != "established":
        return None
    if assessment.established_scope not in enums.ESTABLISHED_SCOPES:
        return None
    if assessment.board_model_id is None:
        return None
    if assessment.established_scope == "exact_revision" and \
            assessment.board_revision_id is None:
        return None
    return AuthorizedBoardScope(
        board_model_id=assessment.board_model_id,
        board_revision_id=assessment.board_revision_id,
        established_scope=assessment.established_scope)


def persist_assessment(conn, case_id, assessment):
    """Append the assessment to the ledger and point the case at it.
    Returns the new applicability row id."""
    prev = conn.execute(
        "SELECT current_board_applicability_id FROM case_record"
        " WHERE id = ?", (case_id,)).fetchone()
    supersedes = prev[0] if prev else None
    cur = conn.execute(
        "INSERT INTO case_board_applicability (case_id,"
        " board_model_id, board_revision_id, state, established_scope,"
        " confidence, evidence_record_ids, contradiction_record_ids,"
        " resolver_version, reason, supersedes_id)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (case_id, assessment.board_model_id,
         assessment.board_revision_id, assessment.state,
         assessment.established_scope, assessment.confidence,
         json.dumps(assessment.evidence_record_ids),
         json.dumps(assessment.contradiction_record_ids),
         RESOLVER_VERSION, assessment.reason, supersedes))
    applicability_id = cur.lastrowid
    conn.execute(
        "UPDATE case_record SET current_board_applicability_id = ?"
        " WHERE id = ?", (applicability_id, case_id))
    conn.commit()
    return applicability_id


def resolve_case(conn, case_id):
    """Assess + persist. Returns (assessment, scope_or_None,
    applicability_id)."""
    assessment = assess_case(conn, case_id)
    applicability_id = persist_assessment(conn, case_id, assessment)
    return assessment, assessment_to_scope(assessment), applicability_id


def current_assessment(conn, case_id):
    """The case's latest recorded decision, if any, as an
    ApplicabilityAssessment (read-only; does not re-resolve)."""
    row = conn.execute(
        "SELECT a.* FROM case_board_applicability a"
        " JOIN case_record cr"
        " ON cr.current_board_applicability_id = a.id"
        " WHERE cr.id = ?", (case_id,)).fetchone()
    if row is None:
        return None
    return ApplicabilityAssessment(
        state=row["state"],
        confidence=row["confidence"],
        evidence_record_ids=json.loads(row["evidence_record_ids"] or "[]"),
        contradiction_record_ids=json.loads(
            row["contradiction_record_ids"] or "[]"),
        board_model_id=row["board_model_id"],
        board_revision_id=row["board_revision_id"],
        established_scope=row["established_scope"],
        reason=row["reason"] or "")
