# Cart Diagnoser — Milestone 3 Build Report

Built 2026-12-23. Scope: knowledge base + case system + ROM catalogue
import. Code: `~/workspace/cart-diagnoser-staging/src/` (package
`cartdiag`, stdlib only), synced to the PC at `C:\Pax\cart-diagnoser`.
Full suite: **53 passed** (20 M1 + 19 M2 + 14 M3), run independently
by the rollout coordinator.

## Acceptance checklist

| # | Point | Result | Evidence |
|---|-------|--------|----------|
| 1 | KB seeded from our own documented material only | **PASS** | `cartdiag/knowledge.py::seed_knowledge`; sources are REPAIR_PATH.md, the 2026-12-22 Batman case file/probe sheet, and one explicitly-labelled community source. Counts: 7 observations, 8 hypotheses, 3 procedures, 1 counterexample. `test_kb_seed_counts`. |
| 2 | Every record carries applicability scope, source, and grade | **PASS** | `test_every_kb_record_has_source_and_scope`: zero records with NULL source or missing applicability row, across all three record tables. |
| 3 | Batman records honestly graded and scoped | **PASS** | `test_batman_records_grades_and_scope`: observation E3 (instrumented, control-backed), leading hypothesis E2 (argued, unmeasured, falsifiable prediction quoted in the record), bench procedure E2 with all 8 protocol steps (not E4 — the bench session has not happened). All scoped `exact_revision` to the 171-5703 revision. |
| 4 | Counterexamples supported | **PASS** | `test_rom_internal_hypothesis_has_counterexample`: the "internal ROM failure" hypothesis (E1) carries a counterexample recording the elimination argument (address pins are ROM inputs). |
| 5 | Dump-pattern verdict table seeded platform-general | **PASS** | `test_pattern_table_platform_general`: all five REPAIR_PATH.md step-5 patterns (all-FF, all-00, nibble-masked, mirroring, scattered errors) as Genesis platform-scope observation+hypothesis pairs; nibble-masked and mirroring at E3 (Batman-evidenced), the rest E2/E1. |
| 6 | Community via-corrosion graded honestly; toothpick NOT endorsed | **PASS** | `test_toothpick_recorded_not_endorsed`: observation and hypothesis at E1 (community-reported, uncorroborated); the toothpick technique recorded as an E1 procedure whose title and description state it is NOT endorsed; the endorsed procedure is "inspect + continuity-test the net's path" (E2, standard practice) with measurement-first steps. |
| 7 | Case package export + re-import (Batman) | **PASS** | `test_case_package_round_trip`: package = case.sqlite (case rows + referenced platform/board/game context) + byte-identical dump.bin (SHA-256 matches the acquisition record; export refuses if the on-disk dump does not match) + manifest.json + analysis.json. Re-import verifies schema version, case title, per-table row counts against the manifest, and the dump hash. `test_case_package_tamper_detected`: a one-bit flip in dump.bin makes import raise. CLI `export-case`/`import-case` exercised locally and the package round-tripped. |
| 8 | Promotion path enforces anti-circularity | **PASS** | `test_promotion_path_enforces_review` + `test_promotion_rejection_creates_nothing`: the only route from case material to the KB is draft → submitted → reviewed. Reviewing a draft raises; acceptance creates the KB record citing the case as its source at the reviewer-set grade (default E1) with an applicability row; rejection creates nothing. There is no API by which a case writes to the KB directly. |
| 9 | DAT import mechanism (no third-party data shipped) | **PASS** | `test_dat_import_clrmamepro` + `test_dat_import_xml`: ClrMamePro text DATs (the libretro-database mirror format) and Logiqx XML DATs both parse and register games/references/fingerprints; re-import is idempotent (duplicates skipped). `test_shipped_dataset_contains_no_dat_data`: the shipped seed manifest still covers only the three staged dumps. |
| 10 | Full suite green + PC sync/smoke | **PASS** | 53 passed locally (87 s). src/ tar-piped to the PC; on the PC (Python 3.11) `seed-kb` and `kb-summary` reproduce the exact seed counts and grade distribution. |

**Score: 10 / 10 PASS.**

## What was built

- `cartdiag/knowledge.py` — idempotent KB seeding with the grade
  semantics documented in the module (E0 unverified → E4 validated by
  executed procedure). Observation and causal grades kept separate
  throughout: e.g. the Batman observation is E3 while its hypothesis
  is E2.
- `cartdiag/casepkg.py` — case package export/import with hash
  verification both ways, and the promotion path
  (draft_candidate / submit_candidate / review_candidate).
- `cartdiag/datimport.py` — ClrMamePro + XML DAT parser and
  registration. DATs carry CRC32/MD5/SHA1, not SHA256; fingerprints
  store the value with the algorithm explicit ('sha1' etc.).
- `cartdiag/cli.py` — new commands: `seed-kb`, `kb-summary`,
  `export-case`, `import-case`, `import-dat`.

## Notes and honest gaps

- **Schema wart, recorded:** schema v1's fingerprint hash column is
  named `sha256` but, for DAT imports, holds a SHA1/MD5/CRC32 value
  with `algorithm` saying which. The data is honest (the algorithm is
  explicit) but the column name lies; a future append-only migration
  should rename it to `hash_value`. Not silently fixed here because
  M1/M2 code and tests reference the column.
- Case packages copy the case's context rows (platform, board model/
  revision, game/variant) but not the full board graph (pins/edges);
  a package answers "what happened with this cart" standalone, while
  board-level analysis still runs against the dataset DB. Extending
  packages to carry the full board record is a reasonable M6-docs
  follow-up note, not an M3 gap against its acceptance.
- The promotion review is an API + tests in M3; there is no reviewer
  UI (that arrives with the M5 desktop app, if at all). Manual review
  was the round-4 decision for the pre-community phase.
- Grades for the five pattern-table records are judgment calls within
  the documented scale; the two Batman-evidenced patterns sit at E3
  and the rest lower, deliberately.
