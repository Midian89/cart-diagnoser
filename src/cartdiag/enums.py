"""Frozen enumeration vocabularies for Cart Diagnoser schema v1.

These vocabularies were frozen in the round-3/round-4 design consult
(DIAGNOSER_APP.md). Do not extend them casually: migrations must be
append-only and recorded in dataset_migration.
"""

EDGE_TYPES = (
    "direct",
    "via",
    "through_component",
    "junction",
    "connector",
)

VERIFICATION_STATUSES = (
    "unverified",
    "photo_inferred",
    "document_derived",
    "continuity_verified",
    "electrically_verified",
    "contradicted",
    "superseded",
)

# Strength ordering used by the claim layer (G8): a claim may never carry a
# stronger verification status than the evidence underneath it. The two
# terminal flags (contradicted / superseded) are not on the strength ladder.
VERIFICATION_RANK = {
    "unverified": 0,
    "photo_inferred": 1,
    "document_derived": 2,
    "continuity_verified": 3,
    "electrically_verified": 4,
}

EVIDENCE_GRADES = ("E0", "E1", "E2", "E3", "E4")

APPLICABILITY_SCOPES = (
    "exact_revision",
    "board_model",
    "platform",
    "component_part",
    "component_package",
    "game_variant",
)

# Roles a registered reference dump can play in a diagnosis.
FINGERPRINT_ROLES = (
    "diagnosis_target",
    "control",
    "reference_fixture",
)

# Board applicability states (schema v2, spec G9). A case's board is in
# exactly one of these states at any time; only 'established' can yield
# an AuthorizedBoardScope, and only through an evidence rule in the
# resolver -- never from a confidence value.
APPLICABILITY_STATES = (
    "unassigned",
    "family_candidate",
    "board_model_candidate",
    "revision_candidate",
    "established",
    "ambiguous",
    "rejected",
)

# Scopes at which a board applicability decision can be established.
ESTABLISHED_SCOPES = (
    "exact_revision",
    "board_model",
)


def sql_in(values):
    """Render a tuple of strings as a SQL IN-list literal for CHECK clauses."""
    return "(" + ",".join("'%s'" % v for v in values) + ")"
