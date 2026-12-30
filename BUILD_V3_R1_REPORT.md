# Cart Diagnoser — Stress-Test Round 1 (V3 R1) Report

Date: 2026-12-23. Baseline: V2, git `bb855c4`, 104 tests green.
Scope: the 7 ranked items from the ChatGPT audit of V2. All 7
implemented and gated. No existing test was weakened or deleted.

**Full suite: 166 passed** (104 baseline + 62 new: partial 19,
mutations 14, claims 6, ident 5, golden 9, views 5, theme 4).

## Per-item results

### 1. GOLDEN-CASE-REPRODUCIBILITY + CASE-CONTEXT-ISOLATION — PASS
`src/cartdiag/golden.py` freezes a canonical five-surface
fingerprint (engine claims, report, probe sheet, schematic, map
view model) per case; frozen spec `golden/golden-cases.json`.
Tests (`test_r1_golden.py`, 9): spec match per case, reverse
processing order in one process, fresh subprocess per case,
save/close/reopen/regenerate (case-package export/import + DB
reopen), open-saved-Batman-then-create-Red-Zone, failed (empty)
analysis then new case. Determinism was proven across two
independently built DBs before freezing. Frozen facts include:
Batman — D4–D7 + D12–D15 constant 0, alias {14,15,17} mask
0x2C000, board 171-5703 established (exact_revision), 22
authorized claims, faulty pins {23–30, 33, 35, 36}; Red Zone —
D8–D15 constant 0, alias {9,10,18,19,20} mask 0x1C0600, ID
partial (best "Red Zone (USA, Europe)", ranking score 0.929,
#1 of 563 size-matched), board unassigned, 0 claims. Every
artifact names engine 2.0.0 / dataset
no-intro-genesis-2026.11.14 / schema 2 / resolver 2.0.0.

### 2. LOGICAL-VISUAL-NO-BOARD-LEAK — PASS
New `src/cartdiag/logicalview.py`, wired into the report text
section and the GUI map area. Red Zone logical view: exactly 8
data lanes (D8–D15, constant_zero, observed) + 5 alias address
bits, aliasing summary, observed-vs-derived statements kept
separate, `physical_status` explicitly unknown — zero pin /
finger / route / geometry keys (gate in `test_r1_views.py`, 5
tests). Batman's established map now carries `join_status`
separately from route/via statuses; the renderer draws 11 route
badges (7 amber photo_inferred, 4 grey unverified-via) plus an
evidence legend. Screenshot `shot-redzone_1p0.png` shows the
view labelled "LOGICAL FAULT VIEW -- NOT A BOARD MAP".

### 3. CLAIM-PROVENANCE-COMPLETENESS — PASS
Claims carry claim_id, evidence_refs, scope, evidence_status
(existing provenance vocabulary only) and authorization;
`claims.validate_claim_provenance` raises a typed
`ClaimUpgradeError` on missing evidence (existing
`validate_claims` untouched); the service stamps authorization
from the claim_authorization ledger; probe-sheet rows and the
schematic layout carry provenance. Injection test: forcing a
route edge to 'unverified' in a DB copy — no claim outranks its
evidence on any surface; Red Zone still zero claims
(`test_r1_claims.py`, 6 tests).

### 4. PARTIAL-ARTIFACT-TRUTHFULNESS — PASS
New `src/cartdiag/partial.py`: segment-based analysis, section
statuses exactly {valid_for_received_ranges,
provisional_incomplete_coverage, withheld_insufficient_data};
no zero-padding ever; header withheld when [0,0x200) is
incomplete; aliasing withheld without full coverage — negative
test passes: Red Zone's 512 KiB prefix alone yields naive alias
bits [9,10,18], and `analyze_partial` still withholds the alias
claim; checksum only when its exact inputs are present;
partials can never promote to complete (JSON round-trip keeps
complete=False; a forged complete:true raises)
(`test_r1_partial.py`, 19 tests).

### 5. DUMP-MUTATION-REGRESSION — PASS
New `src/cartdiag/mutations.py` + `fixtures-mutations/` (11
derived .bin files + manifest with parent/recipe/result
hashes; originals verified byte-identical afterwards). Gates:
stuck-at-1 lands exactly that line in constant_one; a
single-bit flip produces no stuck finding and
compare_reads differing_bytes == 1; an alternating-window
pattern is labelled regionally_constant, never "intermittent";
alias injection on Sonic bit 19 yields alias bits == [19]
exactly; metadata-only checksum corruption → checksum invalid
but verdict still "Dump is clean" (`test_r1_mutations.py`,
14 tests).

### 6. IDENTIFICATION-EXPLANATION-AND-STATUS — PASS
`identify.py` results gain `explanation` (candidate_set
{catalogue_total 2800, size_matched 563, filter basis = exact
size}, evidence_used / evidence_excluded including ROM hashes,
a distinguishing note with a what-would-distinguish sentence,
score_semantics) and `result_status` (exact / partial /
ambiguous / unknown). The service sets
`identification_summary`; the report headline is now coherent —
Red Zone renders "Identification: partial -- best candidate
'Red Zone (USA, Europe)' (No-Intro catalogue ranking; ranking
score 0.929 -- similarity score, not a probability)". The
byte-matcher section is relabelled "REFERENCE MATCHING
(registered byte references)"; scores are labelled
ranking/similarity in the report and the GUI findings header.
DAT import idempotence and damaged-fixture tests pass
(`test_r1_ident.py`, 5 tests).

### 7. GUI-VISUAL-STATE-COVERAGE + theme leak — PASS
(a) Theme fix in `gui._apply_theme`: TCombobox / TEntry /
TCheckbutton / TScrollbar styled dark, including the readonly
combobox fieldbackground and `option_add` coverage for the
combobox popdown listbox (static gate `test_r1_theme.py`).
Screenshot `shot-no_cartridge_1p0.png` confirms the Reader /
Family comboboxes and the watch-folder entry now render dark —
the V2 light-widget leak is gone.
(b) Screenshot harness: `src/cartdiag/guiharness.py` +
`--gui-state` mode in `cartdiag_app.py` + `scripts/gui_states.ps1`.
**21 captures (7 states × tk scaling 1.0 / 1.5 / 2.0), all
"captured", every audit `all_within_window=True`, map states
correct** (redzone → dump_available with logical view,
batman → physical_diagnosis_complete, error_recovery →
no_cartridge). Artifacts in `screenshots/round1/` (21 PNG +
21 audit JSON + 21 findings texts + manifest.json), verified
locally against the manifest: 21 ok, 0 bad (SHA-256, status,
within-window). Findings text is now complete in the GUI:
Red Zone 2,171 chars, Batman 4,462, partial 2,253.

## Bugs found and fixed during Round 1

1. **Case-package export was broken for any case with a board
   applicability pointer** (V2-era; caught by the golden
   save/reopen test). Schema v2 has mutual FKs
   (case_record ↔ case_board_applicability) and `CASE_TABLES`
   omitted `case_board_applicability` and `claim_authorization`,
   so export failed with an FK error and the v2 ledgers were
   silently absent from packages. Fixed in `casepkg.py`
   (ordered copy with the pointer nulled, then restored;
   claim_authorization copied last). test_m3 still passes.
2. **GUI findings silently truncated mid-verdict** (caught by
   the screenshot harness: Red Zone findings stopped at 364 of
   2,171 chars). The engine verdict quotes ROM header bytes
   verbatim; damaged dumps put NUL/control bytes there, and Tcl
   strings end at the first NUL. Fix: `gui.tk_safe` display-layer
   sanitization (control chars render as '.'), applied to the
   findings panel and verdict status sets. Engine, report and
   stored artifacts keep the exact bytes. Regression test in
   `test_r1_theme.py`.
3. Harness-only: a `NameError` in `guiharness._diagnose` from
   the tk_safe edit (lazy `guimod` import out of scope) made the
   two full-diagnosis states fail to reach ready. Fixed with
   function-local imports; proven by a source-level run
   (findings 2,171 chars) before the final rebuild.

## Release (PC, DESKTOP-P7692J6)

- Exe: `C:\Pax\cart-diagnoser\dist-v3\CartDiagnoser.exe` —
  **21,192,497 bytes, SHA-256
  cd4552f9412ad846732693ac53179b38b40dfadd61b2ec1937444997d4cbad26**
  (Python 3.11.9 + PyInstaller 6.13.0, build-v3 spec).
- Clean-profile verification (fresh home, exe alone +
  user-placed DAT): **13/13 PASS** — Batman board / cluster /
  provenance-stamped claims / exact ID / versions; Red Zone
  NOT ESTABLISHED + logical view + partial headline +
  ranking-score label + zero pin claims + no "171-5703"
  anywhere in its artifacts.
- GUI smoke via scheduled task on the clean home: marker
  written, LastTaskResult 0.
- **Swap NOT performed.** Two CartDiagnoser processes (PIDs
  15068, 28704, started 2026-12-23 21:46 EST) were still
  running in the user's session at last check, so per the hard
  rule the new exe stays in `dist-v3\`;
  `C:\Pax\cart-diagnoser\dist\CartDiagnoser.exe` remains V2
  (21,167,853 B; V1 preserved as `CartDiagnoserV1.exe`). Swap
  (preserving V2 as `CartDiagnoserV2.exe`) happens once no
  CartDiagnoser process is running.

## Deviations and judgment calls

- `catalogue_total` in the identification explanation counts
  DAT-import variants only (= 2,800); a platform-wide count
  returns 2,802 because the importer also seeds the Batman /
  Sonic references under the same platform.
- Screenshot scaling is a per-launch Tk scaling factor
  (recorded in each audit JSON), not OS display scaling —
  Windows/Tk cannot switch DPI scaling per-process from a
  script reliably. Observed cosmetic effects: map canvas
  content is drawn at a fixed design width, so the longest
  centred lines clip at the panel edges, and at tk scaling
  2.0 the fixed-width panel text truncates and map pin labels
  crowd. The harness geometry gates pass; a scale-to-fit map
  canvas is a follow-up, not a Round 1 gate.
- Capture method: windows are located by enumeration + exact
  harness title and captured with PrintWindow
  (PW_RENDERFULLCONTENT). FindWindow returns 0 in that session
  even for windows enumeration proves exist, and an earlier
  process-scan approach captured the wrong (user's) window
  when two Cart Diagnoser windows overlapped.
- Pre-existing quirk observed, not fixed (out of Round 1
  scope): the GUI's `_diagnose_worker` passes
  `dumps_dir=home/"dumps"`, which doesn't exist in dist homes
  (the real folder is `reference-dumps`), so GUI-path diagnoses
  run without byte references; the headless path is unaffected.
  Shipped V2 behaviour.

## Still open (out of Round 1 scope)

- Exe swap into `dist\` (blocked on the user's running
  processes — see above).
- Native reader / protocol work (M2.1–M2.3; needs a staged
  USBPcap capture session with Adam at the PC).
- Wedge-ladder calibration (needs ≥5 good reads per size class
  on the PC rig).
- Human walkthrough of the vendor app.
- Batman via-location verification (4 D12–D15 cross-back vias).
- Red Zone board identification (photo of Adam's cart).
- PySide6 verdict (Adam's, at first look at the V2/V3 GUI).
- GitHub push (Adam's tap only; no remotes exist).
