# Cart Diagnoser — Milestone 2 Build Report

Built 2026-12-23. Scope: diagnostic engine hardening only (no GUI, no
KB fault-record population, no new board families, no vendor-executable
runs, reads only). Code: `~/workspace/cart-diagnoser-staging/src/`
(package `cartdiag`, stdlib only), synced to the PC at
`C:\Pax\cart-diagnoser\src`. Engine version is now **2.0.0**.

## Acceptance checklist (11 points)

| # | Point | Result | Evidence |
|---|-------|--------|----------|
| 1 | All M1 tests still pass | **PASS** | Full suite run: `39 passed` — the 20 M1 tests in `tests/test_m1.py` unchanged and green alongside 19 new M2 tests. Batman/Sonic headline results identical (8 constant-zero bits, mask 0x2C000, checksum 0xD951 VALID, pins 23–36 cluster). |
| 2 | Every synthetic fixture's ground truth derived | **PASS** | `test_corpus_ground_truth_derived` + per-fixture tests; `test_corpus_write_fixtures` verifies the on-disk corpus. 15 fixtures generated from the clean Sonic 2 image (or hash-built content), written to `~/workspace/cart-diagnoser-staging/fixtures/` with `manifest.json` recording size, SHA-256 and ground truth per fixture: **stuck0_single** (D3→0), **stuck1_single** (D10→1), **masked_nibble** (byte bits 4–7 dead → D4–D7/D12–D15), **multiple_data_faults** (D1,D6→0; D14→1), **alias_single** (bit 19), **alias_combined** (bits 17,18,19), **biased_bit** (D6 at 1/128), **data_plus_address** (D5 stuck + bits 18,19), **repeated_legit** (periodic, no fault), **corrupted_header** (0x100–0x1FF XOR FF), **truncated** (700,000 B), **zero_padded** (1,572,864 B), **intermittent_b** (37-byte divergent read), **partial_alias** (512 KiB, one 4 KiB overwrite), **regional_variant** (bits 4–5 of 300 bytes). Every fixture's recorded ground truth is re-derived from the mutated bytes by the engine in tests; nothing is hard-coded in engine code. |
| 3 | Biased bit classified as biased, not stuck | **PASS** | `test_biased_bit_is_biased_not_stuck`: D6 minority proportion 0.0078 (exactly the fixture's 4096/524288 set words), transitions > 0, class `strongly_biased`; `constant_zero_data_bits` and `constant_one_data_bits` both empty. Tiers implemented per the round-2 spec: exact constant (observation) / strongly biased (minority or transition rate ≤ 0.01) / suspicious (≤ 0.10) / normally active, with absolute occupancy plus within-image peer comparison (median/MAD robust z reported per bit). Windowed analysis added: 4 KiB primary windows on byte + word lanes, 256 B secondary on the byte lane (`test_windowed_stats_present`: Batman's dead bits constant in every window; Sonic's in none). |
| 4 | Repeated-data negative: observation-only aliasing | **PASS** | `test_repeated_legit_is_observation_only`: exact alias bits [14, 15] derived, claim grade stays `observation`, no stuck bits, and the report verdict reads "claim grade: observation … Aliasing alone is an observation, not a confirmed fault" — the string "dump is faulty" does not appear. Verdict logic now branches: stuck lines → fault verdict; aliasing alone → observation verdict; partial aliasing alone → its own wording. |
| 5 | Corrupted-header dump still identified via body matching | **PASS** | `test_corrupted_header_identified_by_body`: header checksum INVALID and system string destroyed, yet `match_references` ranks Sonic the Hedgehog 2 first at agreement ≥ 0.999, state `provisional` (99.97% — honestly below the 99.99% high-confidence gate). Matcher: masked surviving-bit agreement via big-int XOR + bit_count, candidate separation reported, states high_confidence / provisional / multiple_candidates / not_identified; size-mismatched references are excluded with a recorded reason, never silently scored. `test_matcher_never_manufactures_certainty`: an unrelated image against the Sonic reference returns `not_identified`. |
| 6 | Near-identical pair separated or honestly dual-candidate | **PASS — both branches** | `test_near_identical_pair_honest_outcomes`: the clean regional-variant dump separates exactly (best = variant, `high_confidence`, agreement 1.0 unique). The same pair under a high-nibble dead mask — where the variant's only differences (bits 4–5) are invisible — returns `multiple_candidates` with both references at agreement 1.0 on surviving bits. The matcher reports the ambiguity instead of picking one. |
| 7 | Batman hypothesis ranking + control discount | **PASS** | `test_batman_hypothesis_ranking`, `test_hypotheses_no_control_no_discount`, `test_sonic_hypotheses_all_zero`, and the live PC run (point 11). Batman ranking: **common local conductive-path fault 85.0 (leading)**, distributed board fault 35.0, cart-specific contact fault 25.0, ROM-internal failure 15.0, adapter/acquisition 20.0 → **2.0 after the ×0.1 control discount** (discount record carries before/after/factor/control name). Contact support equals the raw sum of its evidence families — explicitly NOT discounted, with the reason stated in its notes. Scoring aggregates inside six evidence families (data activity / address invariance / spatial geometry / connectivity / reference agreement / control acquisition) before combining — no double counting. Confidence is the three-part form; physical confirmation stays "required" verbatim. Sonic 2: all supports 0, leading = None. |
| 8 | Masked-header reconstruction (Batman) | **PASS** | `test_batman_header_reconstruction`, `test_reconstruction_not_required_when_clean`, and the PC run's text report: system_name → **'SEGA MEGA DRIVE' [RECONSTRUCTION]**, domestic + overseas titles → **'BATMAN' [RECONSTRUCTION]**, serial stays masked (no candidate fits; rendered with dead nibbles marked '·'). Reconstruction judges uniqueness on the field byte form (candidates truncating to identical field bytes are the same reading), fits are checked on surviving bits only, and the raw dump is never modified — the view is a labelled derived artifact. Sonic (no dead bits): status `not_required`, mask 0. |
| 9 | Partial aliasing as its own category | **PASS** | `test_partial_aliasing_own_category`: exact alias bits = [] on the designed fixture; partial results include bits 16 (3/4 pairs match) and 17 (1/2 pairs match), each with pair counts, match ratio, mismatch byte count and mismatch ranges — bit 16's ranges include the injected overwrite at 0x20000, i.e. the mismatches cluster where the ground truth put them. Category string is `partial_aliasing`, reported separately in analysis, report JSON and text ("Partial alias: … approximate aliasing, its own category; not exact"). |
| 10 | Full suite green locally | **PASS** | `../.venv/bin/python -m pytest tests/ -q` → **39 passed in 185.42 s** (20 M1 + 19 M2). |
| 11 | PC sync + PC CLI run with hypothesis output | **PASS** | src/ + fixtures/ tar-piped to `C:\Pax\cart-diagnoser` (route per TOOLS.md; feeding pipe NOT redirected). PC-side listing verified: all 13 `cartdiag` modules present incl. new `corpus.py` (7,469 B), `hypotheses.py` (10,649 B), `caselinks.py` (6,151 B). On the PC (Python 3.11): `verify-board` → all 7 checks PASS; `diagnose ..\reference-dumps\BatmanSG.md` reproduced the full signature **including the new M2 sections** — reconstruction (SEGA MEGA DRIVE / BATMAN labelled), partial identification `high_confidence` best Batman with unique physical coverage 0.125 (the alias-duplicated regions counted once), hypotheses ranked with common local conductive at 85.0 leading and the adapter discount line printed. JSON written to `C:\Pax\cart-diagnoser\data\batman-report-m2-pc.json`; its `case_linkage` = {case 1, acquisition 1, control_acquisition 2, analysis_run 1} and the PC database holds the `analysis_run` row at engine_version 2.0.0. |

**Score: 11 / 11 PASS.**

## What was built

- `cartdiag/engine.py` (v2.0.0) — additions, all pure functions:
  `classify_bits` (round-2 tiers + median/MAD peer comparison),
  `windowed_bit_stats` (4 KiB primary / 256 B secondary),
  `partial_alias_bits` (per-bit pair match/mismatch counts + clustered
  mismatch ranges), `compare_reads` (intermittent/divergent read
  pairs), `reconstruct_genesis_header` (masked rendering + labelled
  known-plaintext reconstruction), `match_references` (surviving-bit
  partial identification with separation + four honest states).
  `analyze_dump` now also emits `bit_classes`, `windowed`,
  `partial_alias`, `size_power_of_two`, and the alias `claim_grade`
  (starts at `observation`; only a reference with distinct content in
  the aliased regions upgrades it, and only the report layer does).
- `cartdiag/corpus.py` — the 15-fixture synthetic corpus generator
  with per-fixture ground truth; fixtures + manifest written to
  `~/workspace/cart-diagnoser-staging/fixtures/`.
- `cartdiag/hypotheses.py` — the competing-hypothesis layer (five
  hypotheses, six evidence families, family-first aggregation,
  provisional ×0.1 control discount applied to the adapter hypothesis
  only, three-part confidence output). Imports nothing from the
  engine/CLI/DB; the report layer feeds it plain data.
- `cartdiag/caselinks.py` — case linkage: persists an `analysis_run`
  (full report JSON, engine + dataset versions) against the M1-seeded
  Batman case, headline `case_observation` rows, ranked
  `case_hypothesis` rows, and the Sonic 2 control acquisition linked
  to the Batman acquisition it controls. Idempotent per
  (acquisition, engine_version).
- `cartdiag/report.py` — reports now carry bit classes, windowed
  summary, partial aliasing, header reconstruction (re-run with
  registered/fingerprint titles as candidates), partial-identification
  candidates, and the hypothesis ranking; verdict branches separate
  fault / observation-only aliasing / partial aliasing / clean, and a
  size-anomaly next step fires for non-power-of-two dumps. Text
  rendering gained Biased bits, Partial alias, HEADER RECONSTRUCTION,
  PARTIAL IDENTIFICATION and HYPOTHESES sections. G8 claim behaviour
  unchanged (M1 suppression tests still pass).
- `cartdiag/cli.py` — `diagnose` loads registered references, derives
  the control read from the registered clean control (never when the
  target IS the control), passes data/references/control into the
  report builder, and persists the analysis against the Batman case
  for the registered diagnosis target.

## Notes and honest gaps

- **Suite runtime grew to ~3 minutes** (185 s). The windowed and
  partial-alias passes run on every `analyze_dump`; pure-Python over
  1 MiB images is the cost. No M1/M2 assertion depends on timing, but
  if the corpus grows, the windowed pass is the first thing to
  optimize or make opt-in per analysis depth.
- **Control relationship has no schema column.** Schema v1's
  `acquisition` table has no control flag, so the linkage is carried
  in the control acquisition's method/notes text ("CONTROL READ: …
  controls acquisition id N"). A future schema migration should give
  it a real column; the round-3 design already calls for it.
- **Partial-ID coverage display:** the text renderer prints coverage
  rounded to two decimals (Batman shows 0.12); the JSON carries the
  exact 0.125. Cosmetic only.
- **Matcher gates are the round-2 provisional values** (99.99% +
  0.5 pt separation for high confidence, etc.), still uncalibrated
  against a real regional-variant population — the synthetic pair
  exercises the logic, not the thresholds' realism.
- **Hypothesis weights are transparent but uncalibrated** engineering
  values, labelled as such in every output ("prioritization, not
  probabilities"). Batman's ranking matches the case file; that is
  one case, not a validation set.
- The corrupted-header fixture's header XOR also flips the stored
  checksum field, so its INVALID checksum is part of the fixture's
  design, not an engine finding.
- Nothing here ran the vendor executable or wrote to cartridge
  tooling — reads only throughout.
