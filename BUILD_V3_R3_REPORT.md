# Cart Diagnoser — Build Report V3 Round 3 (release-completion)

Authoritative FOR: what round 3 changed, how each scoped item was
verified, and what remains open. Outranked by: the live test
suite, the golden file, and the shipped binary's own build-info.

Date: 2026-12-23/24. Base: commit 3a0e301 (round 2). Suite:
**305 passed, 1 skipped** (226 baseline + 79 new; the skip is the
pre-existing live-Tk metrics test). Shipped exe:
`C:\Pax\cart-diagnoser\dist\CartDiagnoser.exe`, 21,350,416 B,
SHA-256 5b6a2d1c595e6f09839402f2eeed5358625b7de5daca08d82575c31eef3b8c68;
round-2 exe preserved as CartDiagnoserV3R2.exe. Evidence package
in `evidence/`; full capture set in `screenshots/round3/`.

## Per-item results

1. **DUMP-TO-DIAGNOSIS-ONE-ACTION — PASS.** New `journey.py`:
   one call runs file validation (via the acquisition state
   machine) → byte-identical preservation with SHA-256 →
   analysis service → report render → transactional case commit
   → completion summary. The GUI's Diagnose button, the recent-
   cases reopen, and the headless CLI all run this same journey.
   Scripted GUI-level journeys for both dumps assert the full
   Batman contract (board established, 11-line cluster, 22
   authorized claims, evidence statuses) and the full Red Zone
   contract (D8–D15 + alias bits {9,10,18,19,20}, provisional ID,
   board unresolved, zero physical claims), reopen-reproduction
   of the golden fingerprint, and no prior-case influence.
2. **FIRST-RUN-OPERATOR-CLARITY — PASS.** The opening window
   leads with "Diagnose a dump", explains the one-action flow,
   shows live reader status (Mini detected / unavailable / not
   configured), labels vendor acquisition as the guided fallback,
   states plainly that native reading is not yet available (no
   dead button), and lists recent cases for reopening. First run
   creates the persistent data dirs, probes writability, checks
   the dataset, and explains missing prerequisites in the panel
   and the startup log. Clean-profile gate passed on the PC in a
   fresh home whose path contains spaces and a non-ASCII
   character (`clean-r3-tést home`): 25/25 checks.
3. **ACQUISITION-RECOVERY-STATE-MACHINE — PASS.** New
   `acquisition.py`: one state machine (not started / waiting
   for device / waiting for operator / reading / validating
   output / complete / partial / failed / cancelled / invalid
   output) over file import, the vendor fallback, and reader
   paths, with per-state recovery actions and attempt
   provenance. All 11 gate scenarios pass, including the two
   fallback changes (stability validation is its own state; a
   zero-byte output in the dead-cart pattern is rejected as
   invalid output, never diagnosed). Vendor failure is an
   acquisition failure, never a diagnosis. UNCALIBRATED wedge
   semantics untouched.
4. **COMPLETION-SUMMARY-TRUTHFULNESS — PASS.** New `summary.py`:
   one authoritative summary per run (acquisition, dump
   integrity + size, identification + status, board
   applicability, principal faults, physical-diagnosis status,
   visual, report status, case-save status, unknowns), rendered
   at the head of the findings pane and returned by the journey.
   Red Zone's summary states it is NOT a confirmed physical
   diagnosis; Batman's states its evidence scope and names the
   four unverified via nets as unknowns. Report-render failure
   leaves the saved analysis intact; case-save failure is
   reported with its stage and a recovery path.
5. **CASE-COMMIT-AND-RECOVERY — PASS.** New `casecommit.py`:
   staged export → validation (expected files, dump hash/size,
   SQLite integrity + foreign keys) → atomic move → atomic index
   update → reopen verification. Failure injection at every
   stage leaves the previous valid case and the index untouched
   (byte-identical in tests); abandoned staging is
   quarantinable without touching valid cases.
6. **REPORT-REPAIRER-READINESS — PASS.** `report.render_text`
   reordered answer-first under a fixed section order
   (DIAGNOSIS SUMMARY → PRIMARY VISUAL → OBSERVED DUMP FINDINGS
   → IDENTIFICATION AND CANDIDATE EVIDENCE → BOARD APPLICABILITY
   → PHYSICAL PIN / ROUTE DIAGNOSIS → EVIDENCE AND CONFIDENCE →
   SUGGESTED NEXT MEASUREMENT OR INVESTIGATION → ACQUISITION,
   HASHES AND REPRODUCIBILITY), with all pre-existing line
   formats preserved. Red Zone's first next step is now the
   board-identification investigation; Batman's text and summary
   distinguish the 7 photo-inferred routes from the 4 unverified
   via locations. The physical topology result now carries a
   structured evidence_scope.
7. **FINAL-PORTABLE-RELEASE — PASS.** App version 3.3.0;
   `--build-info` emits (and persists) app/engine/schema
   versions, dataset release and DAT SHA-256. Clean-profile
   verification on the shipped binary: 25/25 checks — single
   file, no Python, offline, no dev paths, persistent data
   outside the temp extraction dir (with a hard guard), both
   dumps diagnosable, cases committed and reopenable, corrupt
   dataset quarantined + explicitly reported + recovered,
   missing DAT explicitly reported, startup log free of raw
   control characters, no driver installed, native reader
   explicitly unavailable. Release manifest in `evidence/`.
8. **MAP-FINAL-PRESENTATION — PASS.** Empty-band compaction of
   the drawn scene (model and SVG untouched) widened the Batman
   content from 560 to 610 px at the default canvas; unverified-
   via routes are dotted (2,4) against solid photo/document
   routes, with badges retained; board title enlarged and bold;
   signal micro-labels given a legibility floor that the
   audits show costs nothing (42 pin labels, zero collisions,
   at all three scales, on the final exe).

## Found and fixed beyond scope

- **Pin-selection crash (shipped defect, rounds 1–2 latent):**
  GUI pin selection iterated the geometry nets mapping with the
  wrong shape and raised AttributeError on every pin click. The
  new zoomed-selection harness state exposed it; fixed with a
  unit-tested reader (`gui.pin_net_details`, test_r3_pinsel.py)
  and verified live in the final exe.
- **Report determinism:** the new applicability section briefly
  printed a ledger row id, making report text depend on
  processing order; the golden order-independence tests caught
  it, the line was corrected, and invariance was verified across
  scenarios before re-freezing.

## Deviations

- One existing test modified, reason recorded in its comment:
  `test_r2_viewport::test_fit_transform_actually_fits` asserted
  the fit transform against the raw model bounds; round 3's
  compaction defines the fit over the drawn scene, so the test
  now builds the compacted scene the same way the renderer does
  and asserts the same property (fits, scale < 1). No assertion
  was weakened; no test was deleted.
- Golden re-freeze: only the two report-text digests and Red
  Zone's probe-sheet text digest moved — the mandated item-6
  reorder (and Red Zone next-steps text) — verified field-by-
  field against the round-2 freeze; every other digest is
  byte-identical. The reason is recorded in golden-cases.json.
- The headless `--headless-diagnose` path now runs the same
  one-action journey as the GUI (it previously bypassed case
  commit); its report file keeps its established meaning.
- Capture-pass note: an early curated-capture attempt failed on
  a scale-tag string mismatch introduced by my own wrapper
  script (PowerShell stringified 1.0 to "1" across a call
  layer); the final captures were produced with the round-2
  invocation pattern, 42/42 captured, zero failures.

## Still open (unchanged, see evidence/OUTSTANDING_GATES.md)

Native reader (needs the staged PC capture session with the
owner present), wedge calibration baseline, vendor-app human
walkthrough, Batman via verification (bench), Red Zone board
identification (owner's cartridge photos/markings), physical
repair confirmation, PySide6.

## Suggested follow-up for the owner

The desktop shortcut to `C:\Pax\cart-diagnoser\dist\CartDiagnoser.exe`
was outside this round's tasking and has NOT been created here;
it remains as the one owner-facing step after this report.
