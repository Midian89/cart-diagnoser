# Cart Diagnoser — Stress-Test Round 2 (V3 R2) Report

Date: 2026-12-23. Baseline: Round 1, git `9fbced9`, 166 tests green.
Scope: the 7 items from the ChatGPT audit of the round-1 build plus
the owner's visual inspection. All 7 implemented and gated.

**Full suite: 226 passed, 1 skipped** (166 baseline + 60 new; the
skip is the live-Tk metrics test, headless-only). One existing test
was MODIFIED, none weakened or deleted: see Deviations.

## Per-item results

### 1. CANVAS-CONTENT-CONTAINMENT — PASS
The renderer now measures the real bounding box of all drawn
content (deterministic metrics headless; `TkMetrics` = real
`tkinter.font.Font.measure` on the live canvas), lays out/scales
the scene to the viewport with margins, wraps prose, and uses
structured alignment for diagram content. The bottom status line
is a wrapping status REGION whose wraplength tracks the live
window width; the window has a 1024x640 minimum and the layout was
rebalanced (left 240 / right 320) so the map holds the centre.
Containment recalculates on resize (canvas Configure -> debounced
redraw) and on view-transform changes. Gate evidence: headless
containment tests at 3 scales for the Batman map and the Red Zone
logical view (`test_r2_viewport.py`), plus the live harness audit
below: **21/21 states x scales with zero out-of-bounds canvas
items, zero clipped required text**; Red Zone's "Board NOT
ESTABLISHED" line and every alias/inference line render in full.

### 2. SHARED DIAGRAM MODEL + EMBEDDED-MAP READABILITY — PASS
New `src/cartdiag/diagram.py`: ONE model (components, package
outline, pin endpoints + numbering, fingers, net/route segments,
via/junction nodes, labels, per-object evidence status, geometry
bounds, stable IDs) consumed by BOTH the embedded renderer
(`maprender.py`) and the schematic SVG exporter (`schematic.py`);
neither invents geometry. The Batman SVG output is byte-identical
to the pre-refactor exporter (golden schematic surface intact).
Unlocated vias exist in the model with x/y = None, so no renderer
can draw them as verified locations. Batman at fit-to-view in the
main window: **42 pins individually numbered at exactly 11.0 px**
(measured on the live render at the default 800x622 canvas),
fault cluster = the correct 11 pins {23-30, 33, 35, 36}, 7
photo-inferred routes visually distinct (amber badges) from the 4
unverified-via paths (grey, dashed). Red Zone produces NO diagram
model (None from every builder) — logical view only. Gate:
model-agreement test (schematic model == map model on pin
identities, relationships, evidence statuses; the one documented
coordinate difference is the edge-strip pitch — the service
geometry carries no slot count, so the map model pitches from the
joined fingers, max slot 30, vs the board-graph model's recorded
32 slots) + screenshot inspection (below).

### 3. MAP-VIEWPORT-INTERACTION — PASS
Fit-to-view, zoom +/- (toolbar buttons + mouse wheel), pan
(drag), reset view (Fit button) — all pure view transforms in
`viewport.py`; pin/net selection highlights the related pin, net,
route and finger (click a pin in the GUI; status line names it);
evidence filtering (toolbar: "Hide unverified routes", "Dim
photo-inferred") changes emphasis/visibility only and provably
leaves every model status and pin geometry byte-identical. Gate:
scripted interaction tests — fit includes all 42 pins; selecting
each of the 11 faulty pins highlights exactly its object set;
select_net == select_pin; zoom+pan+reset preserves selection and
the selected prim set; all at scales 1.0/1.5/2.0; map stays
embedded (single window, no schematic window in normal operation).

### 4. BINARY-TEXT-SANITIZATION — PASS
New `src/cartdiag/sanitize.py` is the ONE boundary for all
binary-derived text, wired into the plain-text report, the probe
sheet (text + HTML), and the GUI (`tk_safe` now delegates to it,
per line so layout line-breaks survive). Policy: bytes take a
byte-exact path (invalid UTF-8 can never lose data); C0/DEL/C1
controls render as `\xNN`, backslash is doubled so the mapping is
injective (distinct byte strings never render identical); nothing
is truncated at NUL; printable text preserved; `hex_dump()` keeps
a raw/hex view available; stored artifacts and hashes keep the
exact bytes. Gate: injection suite (`test_r2_sanitize.py`, 10
tests) — all C0 controls, DEL, embedded NULs, invalid UTF-8,
mixed content; no raw controls on any surface; GUI and report
render the same representation; case export/reopen preserves raw
evidence + sanitized display.

### 5. GUI-HEADLESS-EVIDENCE-PARITY — PASS
The known defect is fixed at the service layer:
`service.resolve_dumps_dir` resolves the caller's folder ->
`reference-dumps` sibling (the GUI's `home/"dumps"` case) -> app
home -> CWD, for every caller including None. Registered byte
references now load WITH status (available / unavailable + reason;
hash mismatch flagged — previously a missing file was silently
skipped and a changed file loaded blindly);
`require_byte_references()` raises the typed
`ByteReferenceUnavailableError` for strict callers. The result
carries an evidence bundle + a path-independent `case_fingerprint`
(claim IDs/statuses/authorization, evidence IDs, byte-reference
identity+hash+status, identification, applicability, versions).
Gate (`test_r2_parity.py`, 6 tests): for both real cases the
headless call and the GUI-path-equivalent call (via
`guivm.AppViewModel.diagnose_bytes` with the old broken dumps_dir)
produce identical claim IDs, evidence IDs, byte references (each
validated against an existing artifact + in-range span),
authorization decisions and case fingerprints. Newly visible fact,
now explicit instead of silent: some registered references live in
the Batman bench directory rather than `reference-dumps/` and
report `unavailable` with reason on both paths (overall status
`partially_unavailable`) — pre-existing data layout, not a
regression.

### 6. EXACT-MATCH-CANDIDATE-HYGIENE — PASS
`identify.candidate_display` is the shared display policy, computed
once in the service and consumed by the report AND the GUI findings
(`FindingsViewModel` prefers it; exact-fingerprint candidates
render without a fake numeric score): exact -> exact result +
evidence-carrying variant/region distinctions only (zero-score
and unrelated titles excluded); strong partial -> ranked
alternatives + evidence; ambiguous -> only candidates within 0.05
of the top score + what separates them; no match -> unknown with
explanation. Presentation-only — a test asserts the stored
catalogue still contains its zero-score candidates while the
display list is filtered. Gate: `test_r2_candidates.py`, 7 tests
covering all four states.

### 7. VISUAL HARNESS UPGRADE — PASS
`guiharness.py` audits now include a canvas audit per capture:
every canvas item's bbox vs the visible viewport, text-item
bounds and rendered sizes, pin-label collision detection
(pin labels identified by their `pin_label` tag — the first run's
digit-text heuristic counted 72 = 42 pins + 30 slot numbers),
minimum rendered text size, and required object counts per state
(batman: exactly 42 pin labels; redzone: 0). **21 captures
regenerated into `screenshots/round2/`** (7 states x scales
1.0/1.5/2.0), all "captured", every audit green: all widgets
within window, all canvas items within viewport, zero pin-label
collisions, counts exact. Human visual approval remains the
owner's; the harness produces evidence, not a beauty verdict.

## Bugs found and fixed during Round 2 (harness evidence)

1. **Tk point-size fonts broke the layout at display scaling.**
   First round-2 harness run: at tk scaling 1.5/2.0, Batman had
   61/156 pin-label collision pairs and up to 32 out-of-bounds
   items despite green headless gates — the layout measures text
   in exact pixels, but Tk rescaled point-size fonts at render
   time (up to 2x measured). Fix: pixel units (negative font
   sizes) in BOTH `viewport.TkMetrics` and the GUI's canvas text
   creation; regression gates in `test_r2_pixel_fonts.py`.
   Re-run: zero collisions / zero out-of-bounds at every scale.
2. **The app stomped the harness's scaled window geometry.**
   `DiagnoserApp` set 1360x800 after the harness had set its
   scaled geometry, squeezing the 2.0 canvas to 800x262. Fix:
   the harness applies its geometry after app construction.
   (Product behaviour unchanged for normal launches.)

## Golden re-freeze (documented, verified)

`golden/golden-cases.json` re-frozen for the four rendered-text
digests only (report + probe-sheet text SHA-256, both cases),
with a `refrozen_round2` note in the file. Verified field-by-field
by the coordinator before re-freezing: engine, identification,
applicability, claims, schematic and map fingerprints are
byte-identical to the Round 1 freeze; the text digests moved
solely because item 4 renders control bytes escaped and item 6
changes which candidates render. Golden suite 9/9 green.

## Modified test (1, documented)

`test_r1_theme.py::test_tk_safe_neutralizes_nul_and_control_bytes`
— its expected output was updated from the Round 1 '.' rendering
to the Round 2 escaped form (`\x00` etc.). The Round 2 item-4
policy explicitly supersedes the '.' convention (which made
distinct byte strings render identical). The test's protective
assertions (no raw NUL/control bytes reach Tk; empty/None/plain
passthrough) are unchanged and still enforced.

## Release (PC, DESKTOP-P7692J6)

- Exe: `C:\Pax\cart-diagnoser\dist-v4\CartDiagnoser.exe`, built
  with Python 3.11.9 + PyInstaller 6.13.0 — **21,250,804 bytes,
  SHA-256 3f6a194cb4c605a15f1aa74b8e412736613f69114927557ff1e
  6504a2d96151d**.
- Clean-profile verification (fresh home, exe alone + user-placed
  DAT): self-seeded, catalogue populated, headless diagnoses —
  Batman: 171-5703 established, D12-D15 stuck present (cluster
  exactness is golden-gated on the same code path); Red Zone:
  NOT ESTABLISHED, zero occurrences of "171-5703" in its report,
  partial-ID headline ("Red Zone (USA, Europe)", ranking score
  0.929 labelled a similarity score), logical view present.
- GUI smoke on the clean home via scheduled task: marker written,
  LastTaskResult 0.
- **Swap performed** (no CartDiagnoser process was running):
  `dist\CartDiagnoser.exe` is now the round-2 build (hash above,
  verified after copy); the round-1 build is preserved as
  `dist\CartDiagnoserV3R1.exe` (21,192,497 B); V2 and V1 remain as
  `CartDiagnoserV2.exe` / `CartDiagnoserV1.exe`.

## Deviations and judgment calls

- Signal-name micro-labels (e.g. "A18w") render at ~5-6 px design
  size at the default 800 px-wide canvas (the GUI draws them at
  its 8 px floor). Pin NUMBERS hold the 11 px legibility floor
  exactly; the micro-labels are secondary annotations. Recorded
  here rather than hidden; widening the default window or dropping
  signal labels at small scales is a polish call for a later
  round.
- The map-side diagram model pitches its edge strip from the
  joined fingers (max slot 30) while the board-graph model uses
  the recorded 32 slots — the service geometry carries no slot
  count. Pin identities, relationships and evidence statuses
  agree exactly; the agreement test documents the difference.
- A mid-round full-suite run showed 3 failures + 27 errors, all
  `sqlite3.OperationalError: database or disk is full`: the VM's
  512 MB /tmp tmpfs had filled with 480 MB of retained pytest
  databases from repeated suite runs. Environment fault, not
  code; after cleanup the final run is 226 passed / 1 skipped.
- Tkinter stands. Nothing in this round showed Tk Canvas unable
  to meet the legibility/interaction standard once text was
  measured and drawn in consistent pixel units; the round-1/2
  defects were layout/measurement bugs, not toolkit limits. The
  PySide6 question therefore remains the owner's visual-quality
  call at first look, exactly as GPT ruled.

## Still open (unchanged, out of Round 2 scope)

- Native reader / protocol work (M2.1-M2.3; needs a staged
  USBPcap capture session with Adam at the PC).
- Wedge-ladder calibration (>=5 good reads per size class).
- Human walkthrough of the vendor app.
- Batman via-location verification (4 D12-D15 cross-back vias).
- Red Zone board identification (photo of Adam's cart).
- PySide6 verdict (Adam's, at first look).
- GitHub push (Adam's tap only; no remotes exist).
