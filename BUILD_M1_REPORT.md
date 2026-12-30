# Cart Diagnoser — Milestone 1 Build Report

Built 2026-12-23. Code: `~/workspace/cart-diagnoser-staging/src/` (package
`cartdiag`, stdlib only, Python 3.11-compatible), synced to the PC at
`C:\Pax\cart-diagnoser\src`. Test suite: **20 passed** (`pytest tests/ -q`,
2.89 s, pytest 9.2.0 in the staging venv — see Notes).

## Acceptance checklist (13 points)

| # | Point | Result | Evidence |
|---|-------|--------|----------|
| 1 | Schema creates from empty | **PASS** | `test_schema_creates_cleanly_from_empty`: schema_version recorded as 1 at creation; all 35 contract tables present (EXPECTED_TABLES ⊆ sqlite_master); dataset_release.signature exists and is NULL (signing reserved, per round 4). |
| 2 | Migrations / integrity pass | **PASS** | Creation writes the dataset_migration ledger row (NULL → 1). `test_foreign_keys_enforced` (PRAGMA foreign_keys = 1; bogus component_pin insert raises IntegrityError) and `test_enum_check_constraints` (bad verification_status rejected). No second schema version exists yet, so the migration path is the append-only ledger itself. |
| 3 | Batman assets import with provenance | **PASS** | `test_reference_dumps_registered`: all three dumps registered with SHA-256 and size matching the files byte-for-byte, roles diagnosis_target / control / reference_fixture. Board edges carry source rows: RetroShock pinout document, the probe sheet, the US-cart PCB photo, and the four-cart photo set. |
| 4 | 42 pins + 42 joins validate | **PASS** | `test_board_record_counts` (42 pins, 64 fingers, 42 join edges, all document_derived, 7 photo_inferred routes, translation offset −1) and `verify-board` printing all-PASS — run locally and on the PC. Note: the 42 join records are 41 pin→finger edges plus pin 42's explicit no-connect edge to a `no_connect` graph node, so the NC is stated positively rather than left absent. |
| 5 | 4 via nodes exist and stay unresolved | **PASS** | `test_via_nodes_open_and_unlocated`: exactly 4 via nodes (D12, D13, D14, D15), all `unverified`, x and y both NULL. `verify-board` re-checks this as "Vias still open (expect 4): got 4". |
| 6 | Batman reproduces 8 constant-zero data bits | **PASS** | `test_batman_constant_zero_data_bits`: engine derives exactly {D4, D5, D6, D7, D12, D13, D14, D15} constant-zero at word level (and byte bits 4–7 constant-zero), no constant-one bits. Derived from the dump bytes; nothing hard-coded in the engine. |
| 7 | Batman reproduces exact A14/A15/A17 alias mask | **PASS** | `test_batman_alias_mask_exact`: per-bit invariance derives bits [14, 15, 17], mask 0x2C000, combined mask verified exhaustively against the whole image, unique content 65,536 bytes — the case file's numbers, re-derived. |
| 8 | Batman produces the pins 23–36 cluster | **PASS** | `test_batman_spatial_cluster`: interval [23, 36], single side (top), 11 faulty pins, and the live control pin 34 correctly reported as non-faulty inside the span (alongside GND pin 31 and BYTE pin 32). |
| 9 | Batman report suppresses unsupported routing claims | **PASS** | `test_batman_report_suppresses_via_routing`: routing claims for D12–D15 are status `unresolved` with location NULL and the UNRESOLVED marker text; D4–D7 routes render as `photo_inferred` and are labelled photo-derived / not continuity-verified; no coordinate or location claim appears in either rendering. `test_claim_layer_rejects_upgrade` is the G8 injection test: an unverified via fed to the claim layer yields only the suppression marker, and `guard_claim` raises ClaimUpgradeError on any upgrade attempt. |
| 10 | Sonic 2 passes clean as control | **PASS** | `test_sonic_control_clean`: checksum stored 0xD951 = computed, VALID; zero constant bits at word and byte level; zero alias bits; report verdict "Dump is clean". |
| 11 | Hexen reference loads and compares | **PASS** | `test_hexen_reference_fixture`: N64 header name reads HEXEN, platform detected as n64, SHA-256 in rom_fingerprint matches the file, role reference_fixture (a fixture, not a diagnosis target, per the round-4 correction). |
| 12 | CLI emits structured + human-readable output | **PASS** | `test_cli_diagnose_batman_json` (JSON parses; alias bits, stuck bits, cluster all present), `test_cli_diagnose_sonic_text` (text report with VALID checksum and clean verdict), `test_cli_verify_board` (exit 0, PASS). Also run live: local CLI produced the full Batman text report; on the PC, `verify-board` passed all 7 checks and `diagnose` against the PC's own BatmanSG.md reproduced the identical signature (JSON written to `C:\Pax\cart-diagnoser\data\batman-report-pc.json`). |
| 13 | Golden / synthetic regression tests pass | **PASS** | Full suite: 20 passed. Synthetics derive rather than recall: `test_synthetic_masked_bit_derived` (Sonic 2 with D9 masked out → engine derives exactly D9), `test_synthetic_alias_derived` (hash-built 16 KB-periodic image → bits [14, 15], verified), `test_synthetic_all_ff_report` (all-FF classification and no-drive verdict). |

**Score: 13 / 13 PASS.**

## What was built

- `cartdiag/schema.py` — schema v1 DDL: the round-4 table inventory across
  hardware / graph / provenance / knowledge / ROM / cases / dataset
  domains (35 tables + schema_info), frozen enums as CHECK constraints
  (edge types, verification statuses, E0–E4 grades, applicability
  scopes), foreign keys on, schema_version recorded at creation, dataset
  manifest with signature reserved NULL.
- `cartdiag/boarddata.py` — the 171-5703 tables extracted verbatim from
  `make_schematic.py` (slots, ROM signals, 42 joins) plus DIP geometry.
- `cartdiag/importer.py` — registers the three reference dumps; builds the
  full 171-5703 record (Genesis platform, board revision
  `partially_verified`, MPR-13932 with all 42 pins, 64 edge fingers, nets
  + endpoints, 42 join edges document_derived, 7 straight routes
  photo_inferred, 4 via nodes unverified with no coordinates, the
  byte→word address translation rule at offset −1); records the Batman
  case and the m1-seed-1 dataset release. Idempotent.
- `cartdiag/engine.py` — pure library: classification, per-bit activity
  (byte + big-endian word lanes), exact-constant detection, per-bit
  alias invariance with combined-mask verification, Genesis header +
  checksum, N64 header, spatial clustering. No CLI/DB imports.
- `cartdiag/claims.py` — the G8 claim layer: routing claims are gated by
  edge verification status; unverified vias produce suppression markers;
  upgrades raise.
- `cartdiag/report.py` — board-context loading, report builder (JSON-able
  dict), plain-text renderer.
- `cartdiag/cli.py` — `diagnose <dump>` (JSON + text, stdout or files)
  and `verify-board` (record validation + capability/readiness summary).
  First run against a fresh DB path bootstraps schema + seed import.

## PC run (DESKTOP-P7692J6, Python 3.11)

src/ synced via the tar-pipe-into-Python route; all 12 files verified by
name and size on the PC. `python -m cartdiag verify-board` → all 7 checks
PASS. `python -m cartdiag diagnose C:\Pax\cart-diagnoser\reference-dumps\BatmanSG.md`
→ identified as Batman (diagnosis_target); Stuck at 0: D4, D5, D6, D7,
D12, D13, D14, D15; Aliasing A14, A15, A17 mask 0x2C000 verified; Cluster
pins 23–36 top side. Identical to the local result.

## Notes and honest gaps

- **pytest location:** the system Python is PEP-668 externally managed,
  so pytest 9.2.0 was installed into `~/workspace/cart-diagnoser-staging/.venv`.
  Run tests as `src/../.venv/bin/python -m pytest tests/` from `src/`.
  The product code itself needs nothing beyond the stdlib.
- Local Python is 3.12.3; the code avoids 3.12-only constructs, and the
  PC run on Python 3.11 is the compatibility proof.
- One build fix worth recording: the first DDL draft used PostgreSQL's
  `num_nonnulls()` in CHECK constraints; replaced with SQLite boolean-sum
  expressions before the first green run.
- `board_revision.completeness_status = 'partially_verified'` is a
  completeness concept, deliberately not one of the frozen per-edge
  verification statuses.
- Batman header fields in reports render the dump's raw nibble-masked
  bytes (they appear as control characters). That is the dump as it is;
  identification comes from the SHA-256 fingerprint match, not from the
  mangled header. A masked-header reconstruction view is M2 territory.
- Provenance locators for the board photos point at the VM path
  `~/workspace/retroblaster/batman/`; the photos are not staged on the
  PC. The locators are records only — nothing reads them at runtime.
- Not in M1 by design: GUI, map renderer generalization, KB fault
  records (schema exists; the toothpick-via knowledge and further boards
  are collection work), dataset signing (reserved NULL), RetroBlaster
  USB protocol. Nothing here ran the vendor executable or wrote to any
  cartridge tooling — reads only throughout.
