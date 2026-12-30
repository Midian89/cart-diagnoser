# Cart Diagnoser — Milestone 4 Build Report

Built 2026-12-23. Scope: generalized schematic renderer, probe-sheet
generator, partial board records for the other adapter families.
Code: `~/workspace/cart-diagnoser-staging/src/` (stdlib only),
synced to the PC at `C:\Pax\cart-diagnoser`. Full suite: **62
passed** (20 M1 + 19 M2 + 14 M3 + 9 M4).

## Acceptance checklist

| # | Point | Result | Evidence |
|---|-------|--------|----------|
| 1 | Map renderer generalized into the package | **PASS** | `cartdiag/schematic.py`: `load_board_graph` assembles any board revision from the DB (component pins, connector fingers, join/route/via records); `build_layout` computes the drawing as data (ROM block, countable slot strip, harness lines, correspondence table, evidence legend generated from the statuses actually present); `render_svg` emits SVG. Layout-as-data means the M5 GUI can draw the same model on a Tk canvas. |
| 2 | Regenerated Batman map matches the hand-built original's content | **PASS** | `test_schematic_content_matches_handbuilt`: all 42 joins from the DB record equal boarddata.JOIN (the verbatim extraction from make_schematic.py), all document_derived; dead set from the layout equals {23–30, 33, 35, 36}; table has 42 rows. One documented equivalence: pin 32's finger is 'GND*' in the hand-built table where '*' is the original's annotation ("tied to GND pour or NC"); the DB stores the finger name as GND — same join (slot 1, face A), annotation vs name. `test_schematic_dead_set_from_diagnosis`: the dead set derived from a fresh engine diagnosis (spatial cluster) matches too. |
| 3 | Unresolved routes drawn as unresolved (G8) | **PASS** | `test_schematic_vias_unresolved_never_located`: the four D12–D15 via nodes are unverified with NULL coordinates in the graph; their harness lines render dashed with "VIA UNRESOLVED" tags; the legend states no via position is drawn or implied. Photo-inferred routes are labelled photo-derived in the legend. All 32 slots drawn and countable. |
| 4 | Probe-sheet generator | **PASS** | `cartdiag/probesheet.py` + `test_probe_sheet_batman`: from the Batman diagnosis + board record + KB, produces HTML (printable) and text sheets carrying the verdict, fault signature, the faulty-net table with per-net G8 routing statements (D12–D15 `unresolved`, D4–D7/A-nets `photo_inferred` "NOT continuity-verified"), the pre-registered prediction from the case file (the ~0–2 Ω prediction rides along verbatim), the 8-step bench protocol as the probe order with expected-vs-problem readings, and the repair-path ground rules. CLI `probe-sheet` exercised end to end. |
| 5 | Partial board records: N64, GB/GBC, GBA, 32X | **PASS** | `cartdiag/boardlib.py::import_partial_boards` + `test_partial_boards_connector_data`: N64 Game Pak 50-pin connector (N64brew table; AD15 pin 3, AD0 pin 28); Game Boy 32-pin (Gekkio table; A0–A15 pins 6–21, D0–D7 pins 22–29, RST pin 30); GBA 32-pin (jojolebarjos pin list corroborated by ConsoleArtisan; AD0–AD15 pins 6–21, A16–A23 pins 22–29, CS2 pin 30); 32X 64 fingers reusing the documented Genesis slot table. Every record cites its source; all marked completeness `connector_documented`. |
| 6 | No fabricated joins; readiness flags conservative | **PASS** | `test_partial_boards_have_no_invented_joins`: zero components and zero join edges on all four partial records. `test_readiness_flags_honest`: 171-5703 = connector/pin-mapping/geometry READY, routing_claims NOT ready (its routes are photo-derived only — the flag requires continuity/electrically verified edges); partial boards = connector only. `boardlib.readiness` is capability-based per the round-3 design. |
| 7 | Batman's four vias stay open | **PASS** | Nothing in M4 touches the via nodes' status or coordinates; they close only when the owner beeps them out at the bench. Verified by test 3 above. |
| 8 | Full suite green + PC sync/smoke | **PASS** | 62 passed locally (88 s). On the PC: `seed-boards` creates all four partial records, `schematic` renders the Batman map (1760×2538, 42 rows, 11 faulty nets), `board-readiness` reports 171-5703 honestly. |

**Score: 8 / 8 PASS.**

## What was built

- `cartdiag/schematic.py` — DB-driven layout model + SVG renderer.
  Output is SVG rather than the original's PNG because Pillow is
  not stdlib and the product constraint is stdlib-only; SVG is
  viewable/printable anywhere, and the layout model is the real
  deliverable (the M5 GUI renders it natively).
- `cartdiag/probesheet.py` — probe sheets (HTML + text) reusing the
  claim layer for every routing statement.
- `cartdiag/boardlib.py` — capability readiness + the four partial
  board records with cited sources.
- `cartdiag/cli.py` — new commands: `schematic`, `probe-sheet`,
  `seed-boards`, `board-readiness`.

## Notes and honest gaps

- **Pinout conflict found and resolved on evidence:** AllPinouts'
  Game Boy table disagrees with Gekkio's (it shifts the control
  signals and drops A15). Gekkio's table — consistent with the Pan
  Docs pinout — is the one recorded; the record cites Gekkio only.
- No representative per-game board was recorded for N64/GB/GBA:
  the acceptance allows "at most one where sources are solid", and
  no per-board pin-to-finger source solid enough to record was in
  hand for those families (for N64, per the prior-art scan, no
  usable board-code catalog exists at all). Connector-only is the
  honest state; the records say so in their own notes.
- The generalized renderer's harness routing handles top- and
  bottom-row DIP pins; other package geometries (QFP etc.) would
  need layout work when a board with one enters the library.
- The verdict string in reports still embeds the raw (nibble-
  masked) header bytes for Batman — a cosmetic wart carried from
  M1; the labelled reconstruction view exists alongside it since
  M2. Not an M4 item; noted for the finish-line follow-ups.
