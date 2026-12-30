# Cart Diagnoser V2 — Milestone M2.4 Report

**Applicability + identification + evidence safety.** Built
2026-12-23/24 against V2_SPEC.md. Full suite: **89 passed** (76 V1
baseline + 13 new M2.4 tests, 0 regressions).

## Acceptance points

| # | Point | Result | Evidence |
|---|---|---|---|
| 1 | Schema v2 migration: `case_board_applicability` + `claim_authorization` ledgers, `knowledge_applicability` rename via explicit migration, `acquisition.rig_id`, `case_record.current_board_applicability_id` | **PASS** | `schema.migrate()` v1→v2 with a dataset_migration ledger row; verified three ways: unit test on a minimal v1 DB, the full test suite, and a REAL v1 database built by the git-HEAD V1 code (18 KB scope rows preserved across the rename, KB re-seed idempotent afterwards). Fresh DBs are created at v2 directly. |
| 2 | BoardContext sum types; UnresolvedBoardContext has no graph | **PASS** | `cartdiag/applicability.py`: `UnresolvedBoardContext` (family/applicability_id/reason/state only — the negative test asserts `not hasattr(ctx, 'graph_snapshot')`) vs `AuthorizedBoardContext` (dict-shaped graph snapshot + `AuthorizedBoardScope`). `report.diagnose_physical_topology` dispatches on the type. |
| 3 | Claim authorization service; confidence can never authorize (type separation) | **PASS** | `cartdiag/authorize.py` accepts `AuthorizedBoardScope` only; passing an `ApplicabilityAssessment` raises TypeError (tested). `assessment_to_scope` is the single evidence-rule conversion and never reads confidence (tested with a 0.99-confidence candidate assessment → None). One ledger row per candidate claim; `verify_renderable` raises `UnauthorizedClaimError` for unapproved claims (tested both directions). |
| 4 | Rig-tagged control reads; cross-rig control labelled, no discount | **PASS** | `acquisition.rig_id`; seed records the 2026-12-22 laptop session rig on both the Batman target and Sonic control acquisitions. `hypotheses.rank_hypotheses` discounts only on proven same-rig (or the legacy both-unrecorded unit contract); cross-rig → `not_applied_reason='cross_rig'`, report renders the "DIFFERENT rig … NOT applied" label. Unit-tested for same/cross/unknown rigs. Live check: Red Zone diagnosed on this machine correctly shows the cross-rig label and adapter support stays 25.0 (V1 wrongly discounted it to 2.5); Batman keeps its discount (same-rig evidence). |
| 5 | Five-surface negative test `test_red_zone_unresolved_board_emits_zero_pin_claims` | **PASS** | Red Zone through the real service pipeline with 171-5703 present in the dataset: applicability `unassigned`; engine physical status `board_unresolved`; report claims `[]`, cluster None, rendered text has "NOT ESTABLISHED" and never "171-5703" (also absent from the report JSON); probe sheet rows `[]` and board-free text/HTML; schematic export returns None; map view model is `dump_available` with the "GENESIS — BOARD PENDING" placeholder, no geometry, no faulty pins, no board identity; claim_authorization has zero authorized rows for the case. Dump-level findings are NOT suppressed (D8–D15, alias bits, verdict all present). |
| 6 | 171-5703 record integrity preserved | **PASS** | 42 joins document_derived, 7 routes photo_inferred, 4 vias unverified with NULL coordinates — asserted in the new test and by the existing M1/M4 tests + `verify-board` CLI (PASS). |
| 7 | Genesis candidate catalogue populated via the No-Intro DAT importer, provenance recorded | **PASS** | libretro-database "Sega - Mega Drive - Genesis" DAT, version **2026.11.14**, SHA-256 `00498033b0c67ba056861065020c0e6a139d46ef583e32b6d1f0ff949e692510`: 2,800 rom references imported (2,788 game rows; 12 duplicate titles share rows), idempotent. DAT serials now land in `game_variant.product_code`. Provenance recorded as dataset release `no-intro-genesis-2026.11.14` (manifest: source, DAT name/version/SHA-256, "metadata only; no ROM bytes") and in ATTRIBUTION.md. Population is a runtime step from a user-supplied DAT (import-only licensing position preserved — the DAT is never bundled). |
| 8 | Partial-ID acceptance: Red Zone ranks at/near the top from surviving header bits | **PASS** | `cartdiag/identify.py` scores size-matched candidates on surviving header fragments only (positions proven informative by the fault analysis; separator equivalence for header-vs-DAT punctuation). Red Zone: **rank 1 of 563** size-matched candidates, score 0.929 (title agreement 1.000, serial 0.714), state `provisional`, separation 0.447 over the runner-up (0.482). Catalogue-only ID is capped at provisional by construction. |

## Design decisions inside the spec

- The diagnose path (CLI `diagnose`/`probe-sheet`, `_report_for_dump`,
  and the app service) now runs through `cartdiag/service.py`. The
  resolver establishes a board ONLY from case-recorded evidence
  (a board revision recorded on the case from the physical
  cartridge). Game identity — even a byte-exact fingerprint match —
  never establishes a board (the spec prohibits board ID from ROM
  identity alone).
- `report.load_board_context` remains as the explicit caller-named
  library lookup (tests, schematic CLI, verify tooling) and now
  returns an `AuthorizedBoardContext`. What was removed is the
  diagnose path's platform-name default lookup — the actual V1 bug.
- Authorization runs inside the pipeline: candidate claims are built
  only from an authorized graph, each is ledgered, and
  `verify_renderable` re-checks the rendered set (defense in depth).
  With an unresolved board there are no candidates to ledger — the
  absence is itself asserted by the negative test (zero authorized
  rows).
- Engine `analyze_dump` gained an optional progress callback
  (file_validation / header_parsing / bit_activity / aliasing /
  image_integrity with real units); the service adds identification,
  board_applicability, physical_mapping, claim_authorization and
  report_persistence events. Zero-work stages report total=None
  (indeterminate), never an invented denominator. This is the event
  stream the M2.5 GUI consumes.
- `cli.probe-sheet --board` is now advisory only: a value that
  disagrees with the case's established board is ignored with a
  printed note (G9 consequence, deliberate).

## Deviations

- None from the spec. One V1 test assertion was updated
  (`test_schema_creates_cleanly_from_empty` pinned schema version 1;
  it now asserts `schema.SCHEMA_VERSION`), and test_m3's SQL follows
  the `knowledge_applicability` rename — both are the migration
  working as specified, not weakened gates.
- The claims.py 'unknown'-status fix and its regression tests, which
  were uncommitted working-tree changes from the Red Zone live
  session, are folded into this milestone's commit.
