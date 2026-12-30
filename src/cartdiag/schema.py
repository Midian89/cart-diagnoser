"""Cart Diagnoser schema (SQLite, stdlib sqlite3 only).

Five independently versioned data domains in one store, per the round-3
design: hardware identity, electrical topology (graph), repair knowledge,
ROM knowledge, diagnostic cases -- plus dataset management.

Schema v2 (V2 spec, gate G9) adds the board-applicability ledger
(case_board_applicability), the claim authorization ledger
(claim_authorization), rig identity on acquisitions, a pointer from
each case to its current applicability decision, and renames the KB
scope table applicability -> knowledge_applicability so the two
'applicability' concepts can never be confused. The v1 -> v2 migration
is explicit (migrate()) and recorded in dataset_migration.

Rules:
- Foreign keys ON for every connection opened through this module.
- schema_version is recorded at creation in schema_info.
- Migrations are append-only; dataset_migration is the ledger.
- The dataset manifest carries a signature field, reserved NULL until
  signing is designed (deferred by the round-4 consult).
"""

import sqlite3

from . import enums

SCHEMA_VERSION = 2

_EDGE_TYPES = enums.sql_in(enums.EDGE_TYPES)
_VERIF = enums.sql_in(enums.VERIFICATION_STATUSES)
_GRADES = enums.sql_in(enums.EVIDENCE_GRADES)
_SCOPES = enums.sql_in(enums.APPLICABILITY_SCOPES)
_ROLES = enums.sql_in(enums.FINGERPRINT_ROLES)
_APP_STATES = enums.sql_in(enums.APPLICABILITY_STATES)

DDL = f"""
CREATE TABLE schema_info (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    schema_version INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ---------------------------------------------------------------- provenance
CREATE TABLE source (
    id INTEGER PRIMARY KEY,
    source_type TEXT NOT NULL CHECK (source_type IN
        ('document','photo','datasheet','measurement','web','case')),
    title TEXT NOT NULL,
    locator TEXT,
    notes TEXT
);

-- ------------------------------------------------------------------ hardware
CREATE TABLE platform (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    manufacturer TEXT,
    notes TEXT
);

CREATE TABLE board_model (
    id INTEGER PRIMARY KEY,
    platform_id INTEGER NOT NULL REFERENCES platform(id),
    model_number TEXT NOT NULL,
    name TEXT,
    notes TEXT,
    UNIQUE (platform_id, model_number)
);

CREATE TABLE board_revision (
    id INTEGER PRIMARY KEY,
    board_model_id INTEGER NOT NULL REFERENCES board_model(id),
    revision_label TEXT NOT NULL,
    -- Completeness of our knowledge of this revision; distinct from the
    -- per-edge verification scale. 'partially_verified' is the honest
    -- state of 171-5703: pinout + joins documented, routing open.
    completeness_status TEXT NOT NULL DEFAULT 'unverified',
    notes TEXT,
    UNIQUE (board_model_id, revision_label)
);

CREATE TABLE component (
    id INTEGER PRIMARY KEY,
    board_revision_id INTEGER REFERENCES board_revision(id),
    part_number TEXT NOT NULL,
    description TEXT,
    manufacturer TEXT,
    package_type TEXT,
    pin_count INTEGER,
    notes TEXT
);

CREATE TABLE component_pin (
    id INTEGER PRIMARY KEY,
    component_id INTEGER NOT NULL REFERENCES component(id),
    pin_number INTEGER NOT NULL,
    signal_name TEXT NOT NULL,
    pin_kind TEXT NOT NULL DEFAULT 'other' CHECK (pin_kind IN
        ('data','address','power','control','mode','nc','other')),
    package_side TEXT,
    position INTEGER,
    notes TEXT,
    UNIQUE (component_id, pin_number)
);

CREATE TABLE connector (
    id INTEGER PRIMARY KEY,
    board_revision_id INTEGER REFERENCES board_revision(id),
    name TEXT NOT NULL,
    description TEXT,
    slot_count INTEGER
);

CREATE TABLE connector_finger (
    id INTEGER PRIMARY KEY,
    connector_id INTEGER NOT NULL REFERENCES connector(id),
    slot_number INTEGER NOT NULL,
    face TEXT NOT NULL CHECK (face IN ('A','B')),
    signal_name TEXT NOT NULL,
    UNIQUE (connector_id, slot_number, face)
);

-- --------------------------------------------------------------------- graph
CREATE TABLE electrical_net (
    id INTEGER PRIMARY KEY,
    board_revision_id INTEGER NOT NULL REFERENCES board_revision(id),
    name TEXT NOT NULL,
    signal_domain TEXT NOT NULL DEFAULT 'other' CHECK (signal_domain IN
        ('data','address','power','control','other')),
    notes TEXT,
    UNIQUE (board_revision_id, name)
);

CREATE TABLE graph_node (
    id INTEGER PRIMARY KEY,
    board_revision_id INTEGER NOT NULL REFERENCES board_revision(id),
    node_kind TEXT NOT NULL CHECK (node_kind IN
        ('via','junction','test_point','no_connect','other')),
    label TEXT NOT NULL,
    verification_status TEXT NOT NULL DEFAULT 'unverified'
        CHECK (verification_status IN {_VERIF}),
    -- Coordinates stay NULL until a bench measurement locates the node.
    -- Nothing in the system may invent them (G8).
    x REAL,
    y REAL,
    notes TEXT
);

CREATE TABLE net_endpoint (
    id INTEGER PRIMARY KEY,
    net_id INTEGER NOT NULL REFERENCES electrical_net(id),
    component_pin_id INTEGER REFERENCES component_pin(id),
    connector_finger_id INTEGER REFERENCES connector_finger(id),
    graph_node_id INTEGER REFERENCES graph_node(id),
    CHECK ((component_pin_id IS NOT NULL) + (connector_finger_id IS NOT NULL)
           + (graph_node_id IS NOT NULL) = 1)
);

CREATE TABLE graph_edge (
    id INTEGER PRIMARY KEY,
    board_revision_id INTEGER NOT NULL REFERENCES board_revision(id),
    purpose TEXT NOT NULL DEFAULT 'join' CHECK (purpose IN
        ('join','route','via_crossing')),
    edge_type TEXT NOT NULL CHECK (edge_type IN {_EDGE_TYPES}),
    verification_status TEXT NOT NULL DEFAULT 'unverified'
        CHECK (verification_status IN {_VERIF}),
    source_id INTEGER REFERENCES source(id),
    from_component_pin_id INTEGER REFERENCES component_pin(id),
    from_connector_finger_id INTEGER REFERENCES connector_finger(id),
    from_graph_node_id INTEGER REFERENCES graph_node(id),
    to_component_pin_id INTEGER REFERENCES component_pin(id),
    to_connector_finger_id INTEGER REFERENCES connector_finger(id),
    to_graph_node_id INTEGER REFERENCES graph_node(id),
    notes TEXT,
    CHECK ((from_component_pin_id IS NOT NULL)
           + (from_connector_finger_id IS NOT NULL)
           + (from_graph_node_id IS NOT NULL) = 1),
    CHECK ((to_component_pin_id IS NOT NULL)
           + (to_connector_finger_id IS NOT NULL)
           + (to_graph_node_id IS NOT NULL) = 1)
);

CREATE TABLE address_translation (
    id INTEGER PRIMARY KEY,
    platform_id INTEGER NOT NULL REFERENCES platform(id),
    rule_name TEXT NOT NULL,
    from_space TEXT NOT NULL,
    to_space TEXT NOT NULL,
    bit_offset INTEGER NOT NULL,
    formula TEXT,
    notes TEXT,
    UNIQUE (platform_id, rule_name)
);

-- ----------------------------------------------------------------- knowledge
CREATE TABLE fault_observation (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT,
    evidence_grade TEXT NOT NULL DEFAULT 'E0'
        CHECK (evidence_grade IN {_GRADES}),
    source_id INTEGER REFERENCES source(id)
);

CREATE TABLE fault_hypothesis (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT,
    evidence_grade TEXT NOT NULL DEFAULT 'E0'
        CHECK (evidence_grade IN {_GRADES}),
    source_id INTEGER REFERENCES source(id)
);

CREATE TABLE repair_procedure (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT,
    evidence_grade TEXT NOT NULL DEFAULT 'E0'
        CHECK (evidence_grade IN {_GRADES}),
    source_id INTEGER REFERENCES source(id)
);

CREATE TABLE procedure_step (
    id INTEGER PRIMARY KEY,
    procedure_id INTEGER NOT NULL REFERENCES repair_procedure(id),
    step_order INTEGER NOT NULL,
    instruction TEXT NOT NULL,
    expected_reading TEXT,
    problem_reading TEXT,
    UNIQUE (procedure_id, step_order)
);

CREATE TABLE knowledge_applicability (
    id INTEGER PRIMARY KEY,
    subject_kind TEXT NOT NULL CHECK (subject_kind IN
        ('observation','hypothesis','procedure')),
    subject_id INTEGER NOT NULL,
    scope TEXT NOT NULL CHECK (scope IN {_SCOPES}),
    platform_id INTEGER REFERENCES platform(id),
    board_model_id INTEGER REFERENCES board_model(id),
    board_revision_id INTEGER REFERENCES board_revision(id),
    component_id INTEGER REFERENCES component(id),
    game_variant_id INTEGER,
    notes TEXT
);

CREATE TABLE counterexample (
    id INTEGER PRIMARY KEY,
    subject_kind TEXT NOT NULL CHECK (subject_kind IN
        ('observation','hypothesis','procedure')),
    subject_id INTEGER NOT NULL,
    description TEXT NOT NULL,
    source_id INTEGER REFERENCES source(id)
);

CREATE TABLE evidence_record (
    id INTEGER PRIMARY KEY,
    subject_kind TEXT NOT NULL CHECK (subject_kind IN
        ('observation','hypothesis','procedure','edge','node')),
    subject_id INTEGER NOT NULL,
    evidence_grade TEXT NOT NULL CHECK (evidence_grade IN {_GRADES}),
    description TEXT,
    source_id INTEGER REFERENCES source(id)
);

-- ----------------------------------------------------------------------- ROM
CREATE TABLE game (
    id INTEGER PRIMARY KEY,
    platform_id INTEGER NOT NULL REFERENCES platform(id),
    title TEXT NOT NULL,
    notes TEXT
);

CREATE TABLE game_variant (
    id INTEGER PRIMARY KEY,
    game_id INTEGER NOT NULL REFERENCES game(id),
    region TEXT,
    product_code TEXT,
    notes TEXT
);

CREATE TABLE rom_reference (
    id INTEGER PRIMARY KEY,
    game_variant_id INTEGER NOT NULL REFERENCES game_variant(id),
    description TEXT,
    expected_size INTEGER,
    notes TEXT
);

CREATE TABLE rom_fingerprint (
    id INTEGER PRIMARY KEY,
    rom_reference_id INTEGER REFERENCES rom_reference(id),
    sha256 TEXT NOT NULL UNIQUE,
    size_bytes INTEGER NOT NULL,
    algorithm TEXT NOT NULL DEFAULT 'sha256',
    role TEXT NOT NULL CHECK (role IN {_ROLES}),
    source_file_name TEXT
);

-- --------------------------------------------------------------------- cases
CREATE TABLE case_record (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    platform_id INTEGER REFERENCES platform(id),
    board_revision_id INTEGER REFERENCES board_revision(id),
    game_variant_id INTEGER REFERENCES game_variant(id),
    status TEXT NOT NULL DEFAULT 'open',
    opened_on TEXT,
    summary TEXT
);

CREATE TABLE acquisition (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES case_record(id),
    method TEXT,
    file_name TEXT,
    size_bytes INTEGER,
    sha256 TEXT,
    -- Rig identity (machine + reader + session) that produced this
    -- read. Control-read discounts compare rig ids (schema v2).
    rig_id TEXT,
    notes TEXT
);

CREATE TABLE analysis_run (
    id INTEGER PRIMARY KEY,
    case_id INTEGER REFERENCES case_record(id),
    acquisition_id INTEGER REFERENCES acquisition(id),
    engine_version TEXT,
    dataset_version TEXT,
    result_json TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE case_observation (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES case_record(id),
    analysis_run_id INTEGER REFERENCES analysis_run(id),
    observation_kind TEXT NOT NULL,
    description TEXT,
    detail_json TEXT
);

CREATE TABLE case_hypothesis (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES case_record(id),
    hypothesis_text TEXT NOT NULL,
    support_status TEXT NOT NULL DEFAULT 'open',
    notes TEXT
);

CREATE TABLE physical_measurement (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES case_record(id),
    measurement_kind TEXT NOT NULL,
    target TEXT,
    value_text TEXT,
    value_numeric REAL,
    unit TEXT,
    notes TEXT
);

CREATE TABLE repair_action (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES case_record(id),
    action_text TEXT NOT NULL,
    performed_on TEXT,
    notes TEXT
);

CREATE TABLE case_outcome (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES case_record(id),
    outcome TEXT NOT NULL,
    description TEXT
);

CREATE TABLE case_evidence_candidate (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES case_record(id),
    candidate_kind TEXT NOT NULL,
    description TEXT,
    -- A closed case never writes to the KB directly; evidence is drafted
    -- here and reviewed before it can become a knowledge record.
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN
        ('draft','submitted','reviewed','accepted','rejected'))
);

-- ------------------------------------------------- applicability (v2)
-- Append-only ledger of board-applicability decisions per case (G9).
-- A decision is never edited; a new decision supersedes the old one.
-- 'confidence' is an assessment aid only: it is a different type from
-- AuthorizedBoardScope and can never authorize a claim.
CREATE TABLE case_board_applicability (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES case_record(id),
    board_model_id INTEGER REFERENCES board_model(id),
    board_revision_id INTEGER REFERENCES board_revision(id),
    state TEXT NOT NULL CHECK (state IN {_APP_STATES}),
    established_scope TEXT,
    confidence REAL,
    evidence_record_ids TEXT,
    contradiction_record_ids TEXT,
    resolver_version TEXT NOT NULL,
    reason TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    supersedes_id INTEGER REFERENCES case_board_applicability(id)
);

-- Append-only ledger of claim authorization decisions (G9). The
-- authorization service writes one row per candidate claim; output
-- surfaces render only claims with an authorized row.
CREATE TABLE claim_authorization (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES case_record(id),
    analysis_run_id INTEGER REFERENCES analysis_run(id),
    claim_id TEXT NOT NULL,
    applicability_id INTEGER REFERENCES case_board_applicability(id),
    required_scope TEXT NOT NULL,
    authorized INTEGER NOT NULL CHECK (authorized IN (0, 1)),
    reason_code TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ------------------------------------------------------------------- dataset
CREATE TABLE dataset_release (
    id INTEGER PRIMARY KEY,
    version TEXT NOT NULL UNIQUE,
    released_on TEXT,
    manifest_json TEXT,
    -- Reserved: dataset signing is deferred by design (round 4). NULL.
    signature TEXT,
    notes TEXT
);

CREATE TABLE dataset_file (
    id INTEGER PRIMARY KEY,
    dataset_release_id INTEGER NOT NULL REFERENCES dataset_release(id),
    path TEXT NOT NULL,
    sha256 TEXT,
    size_bytes INTEGER
);

CREATE TABLE dataset_migration (
    id INTEGER PRIMARY KEY,
    from_version INTEGER,
    to_version INTEGER NOT NULL,
    applied_on TEXT NOT NULL DEFAULT (datetime('now')),
    description TEXT
);
"""

# Every table the v2 contract names. Used by tests and verify tooling.
EXPECTED_TABLES = {
    "schema_info",
    "source",
    "platform", "board_model", "board_revision", "component",
    "component_pin", "connector", "connector_finger",
    "electrical_net", "net_endpoint", "graph_node", "graph_edge",
    "address_translation",
    "fault_observation", "fault_hypothesis", "repair_procedure",
    "procedure_step", "knowledge_applicability", "counterexample",
    "evidence_record",
    "game", "game_variant", "rom_reference", "rom_fingerprint",
    "case_record", "acquisition", "analysis_run", "case_observation",
    "case_hypothesis", "physical_measurement", "repair_action",
    "case_outcome", "case_evidence_candidate",
    "case_board_applicability", "claim_authorization",
    "dataset_release", "dataset_file", "dataset_migration",
}


def connect(path):
    """Open a database with foreign keys enforced and dict-like rows."""
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _column_exists(conn, table, column):
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return any(r[1] == column for r in rows)


def _add_current_applicability_column(conn):
    """case_record.current_board_applicability_id points at the case's
    latest applicability decision. Added by ALTER in both the create
    and migrate paths so the two produce identical schemas."""
    if not _column_exists(conn, "case_record",
                          "current_board_applicability_id"):
        conn.execute(
            "ALTER TABLE case_record ADD COLUMN"
            " current_board_applicability_id INTEGER"
            " REFERENCES case_board_applicability(id)")


def create_schema(conn):
    """Create the current schema in an empty database and record the
    version."""
    conn.executescript(DDL)
    _add_current_applicability_column(conn)
    conn.execute(
        "INSERT INTO schema_info (id, schema_version) VALUES (1, ?)",
        (SCHEMA_VERSION,),
    )
    conn.execute(
        "INSERT INTO dataset_migration (from_version, to_version, description)"
        " VALUES (NULL, ?, 'schema v2 created from empty')",
        (SCHEMA_VERSION,),
    )
    conn.commit()


def migrate(conn):
    """Bring a database up to the current schema version.

    v1 -> v2 (explicit, recorded): rename the KB scope table
    applicability -> knowledge_applicability; create the applicability
    and claim-authorization ledgers; add acquisition.rig_id and
    case_record.current_board_applicability_id. Returns the resulting
    schema version. A current database is returned unchanged.
    """
    version = schema_version(conn)
    if version is None:
        create_schema(conn)
        return SCHEMA_VERSION
    if version >= SCHEMA_VERSION:
        return version
    if version == 1:
        tables = table_names(conn)
        if "applicability" in tables and \
                "knowledge_applicability" not in tables:
            conn.execute(
                "ALTER TABLE applicability"
                " RENAME TO knowledge_applicability")
        # The v2 DDL is the source of the two new tables; create them
        # if absent (fresh v1 databases never had them).
        for stmt in _V2_NEW_TABLE_DDL:
            conn.execute(stmt)
        if not _column_exists(conn, "acquisition", "rig_id"):
            conn.execute(
                "ALTER TABLE acquisition ADD COLUMN rig_id TEXT")
        _add_current_applicability_column(conn)
        conn.execute(
            "UPDATE schema_info SET schema_version = 2 WHERE id = 1")
        conn.execute(
            "INSERT INTO dataset_migration (from_version, to_version,"
            " description) VALUES (1, 2, 'schema v2: KB scope table"
            " renamed to knowledge_applicability; case_board_"
            "applicability + claim_authorization ledgers added;"
            " acquisition.rig_id and case_record.current_board_"
            "applicability_id added (V2 spec G9)')")
        conn.commit()
        return 2
    raise ValueError(f"no migration path from schema version {version}")


# The two v2 ledger tables, verbatim from DDL, for the migration path
# (CREATE TABLE IF NOT EXISTS so a partially migrated DB can resume).
_V2_NEW_TABLE_DDL = [
    """
    CREATE TABLE IF NOT EXISTS case_board_applicability (
        id INTEGER PRIMARY KEY,
        case_id INTEGER NOT NULL REFERENCES case_record(id),
        board_model_id INTEGER REFERENCES board_model(id),
        board_revision_id INTEGER REFERENCES board_revision(id),
        state TEXT NOT NULL CHECK (state IN %s),
        established_scope TEXT,
        confidence REAL,
        evidence_record_ids TEXT,
        contradiction_record_ids TEXT,
        resolver_version TEXT NOT NULL,
        reason TEXT,
        created_at TEXT NOT NULL DEFAULT (datetime('now')),
        supersedes_id INTEGER REFERENCES case_board_applicability(id)
    )""" % _APP_STATES,
    """
    CREATE TABLE IF NOT EXISTS claim_authorization (
        id INTEGER PRIMARY KEY,
        case_id INTEGER NOT NULL REFERENCES case_record(id),
        analysis_run_id INTEGER REFERENCES analysis_run(id),
        claim_id TEXT NOT NULL,
        applicability_id INTEGER REFERENCES case_board_applicability(id),
        required_scope TEXT NOT NULL,
        authorized INTEGER NOT NULL CHECK (authorized IN (0, 1)),
        reason_code TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT (datetime('now'))
    )""",
]


def schema_version(conn):
    row = conn.execute(
        "SELECT schema_version FROM schema_info WHERE id = 1"
    ).fetchone()
    return None if row is None else row[0]


def table_names(conn):
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'"
        " AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    return {r[0] for r in rows}
