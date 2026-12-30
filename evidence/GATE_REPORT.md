# Cart Diagnoser Round 3 — Gate Report

Authoritative FOR: the pass/fail state of every round-3 gate and
the standing gates, as verified 2026-12-23/24. Outranked by: the
test suite and the PC verification logs themselves.

Suite: **305 passed, 1 skipped** (226 round-2 baseline + 79 new;
the skip is the pre-existing live-Tk metrics test, which needs a
real display). No test deleted; one test modified with the reason
recorded in its own comment (see Deviations in
BUILD_V3_R3_REPORT.md).

## Round-3 gates

| # | Gate | Result | Evidence |
|---|---|---|---|
| 1 | Dump-to-diagnosis one action, scripted GUI-level journey, both dumps | PASS | test_r3_journey (7) incl. GUI view-model journey; harness states batman / redzone / reopened_case on the final exe; reopening reproduces the golden fingerprint + visual; no prior-case influence (golden order-independence tests) |
| 2 | First-run operator clarity + clean profile (spaces + non-ASCII path) | PASS | PC verify-v5: 25/25 checks on a fresh home at `clean-r3-tést home`; first-run-home.png (primary action, reader status, native-reader note, fallback label); dirs created persistently; no writes into the PyInstaller temp dir (guard-tested) |
| 3 | Acquisition recovery state machine — all 11 scenarios | PASS | test_r3_acquisition (25): no device, mid-read unplug (partial with exact ranges), vendor absent, vendor config, port owned, zero-byte (FakeReader + fallback), wrong-size stable, still-changing output, valid output, partial output, operator cancel, retry-after-failure with provenance and no stale data |
| 4 | Completion-summary truthfulness | PASS | test_r3_summary (6) + journey tests; Batman summary states the 7 photo-inferred / 4 unverified-via scope and names all 4 via unknowns; Red Zone summary reads "provisional identification -- NOT a confirmed physical diagnosis"; acquisition failure summarized as acquisition, never diagnosis (acquisition-failure.png); report-failure and case-save-failure paths tested |
| 5 | Case commit and recovery | PASS | test_r3_casecommit (13): failure injected at export / validate / move / index; previous valid case + index byte-identical after every failure; committed package passes SQLite integrity + FK checks and reopens in a fresh process; abandoned staging quarantined without touching valid cases |
| 6 | Report repairer-readiness (answer-first order) | PASS | test_r3_report (6): fixed section order in report.SECTION_ORDER; Red Zone's first next step is the board-identification investigation; Batman distinguishes 7 photo-inferred routes from 4 unverified via locations; sanitization and all pre-existing line formats preserved |
| 7 | Final portable release (clean profile on the final exe) | PASS | PC verify-v5 25/25 against the shipped binary: single file, no Python, offline, both dumps diagnosable, cases committed + reopenable, corrupt dataset quarantined + reported explicitly in the startup log with diagnosis recovering, missing DAT reported explicitly with no crash and no silent wrong answer, startup log free of raw control characters, no driver installed, native reader explicitly unavailable |
| 8 | Map final presentation | PASS | 42 pin labels countable at fit at all three scales, zero pin-label collisions (screenshots/round3 audits); board title enlarged + bold; unverified-via routes dotted vs solid photo/document routes (line style, not colour alone); empty-band compaction reduced horizontal black space (content width 560 → 610 px at 800×622; the scene is wide-aspect, so at taller viewports the fit is height-bound); exported SVG still from the same model (round-2 SVG tests green); zoomed view legitimately overflows the viewport (pannable) with zero label collisions |

## Standing gates (regression)

| Gate | Result |
|---|---|
| Golden-case fingerprints (5 surfaces × 2 cases, order-independent) | PASS — engine / identification / applicability / claims / schematic / map digests byte-identical to the round-2 freeze; only the two report-text digests and Red Zone's probe-sheet text digest moved, for the mandated item-6 reasons, verified field-by-field and re-frozen with the reason recorded in golden-cases.json |
| GUI/headless parity | PASS (test_r2_parity) |
| Board applicability discipline (no borrowed board for Red Zone) | PASS — zero physical claims, zero `171-5703` strings anywhere in Red Zone outputs |
| Text sanitization (single boundary) | PASS (test_r2_sanitize + report tests) |
| Partial-artifact truthfulness | PASS (test_r1_partial + acquisition partial states) |
| Dump-mutation regression corpus | PASS (test_r1_mutations) |
| Case persistence / reopen | PASS (golden save-reopen tests + casecommit fresh-process reopen) |
| Screenshot regression (21 captures, final exe) | PASS — 42/42 captures across the three passes, zero FAILED; all audits within-window with exact counts |
| Clean profile | PASS (see gate 7) |

## Found and fixed during this round (beyond the scoped items)

- **Pin-selection crash (real shipped defect):** the round-3
  zoomed-selection harness state exposed that GUI pin selection
  (`_select_pin`) iterated the map geometry's nets mapping with
  the wrong shape and raised AttributeError on every pin click.
  Fixed via a single unit-tested reader (`gui.pin_net_details`),
  regression tests in test_r3_pinsel.py, and verified live in the
  final exe: "Pin 27 (top side): D6 (document_derived) -- IN
  FAULT CLUSTER" (batman-zoomed-selection.png).
- **Report determinism:** the new BOARD APPLICABILITY section
  initially printed the applicability ledger row id, making the
  report text depend on processing order. Caught by the golden
  order-independence tests; the rendered line no longer carries
  it, and both texts were verified identical across alone /
  after-empty / after-other-case scenarios before re-freezing.
