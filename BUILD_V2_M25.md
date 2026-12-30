# Cart Diagnoser V2 — Milestone M2.5 Report

**GUI rebuild + reader layer.** Built 2026-12-24 against
V2_SPEC.md sections 6–7. Full suite: **104 passed** (89 after M2.4
+ 15 new M2.5 tests, 0 regressions).

## Acceptance points

| # | Point | Result | Evidence |
|---|---|---|---|
| 1 | CartridgeReader interface is real: native reader can drop in without engine/GUI changes | **PASS** | `cartdiag/readers/` — protocol base (enumerate/connect/configure/read/cancel/disconnect), event kinds, `AcquisitionArtifact` with expected size, received/missing ranges, termination reason, SHA-256, complete flag. Bytes stream to a `.partial` temp file and commit atomically (`os.replace`); partial artifacts are never renamed to the final name and never presented as complete (asserted in tests). |
| 2 | FakeReader | **PASS** | Deterministic in-memory reader: chunked reads with byte-unit progress, simulated unplug producing a partial artifact (received 3500/10000, missing range [(3500, 10000)], reason `unplug`), cancel path. |
| 3 | VendorAppFallbackReader: guided flow | **PASS** | Eight guided steps (reader select → vendor session → vendor config → power cycle → family/tab → read mode → start+monitor → validate). All environment contact goes through a `SystemProbe`; `WindowsProbe` implements the real checks (RetroBlaster user.config glob + XML read/write of forceCOM/comName — the exact fix from the 2026-12-23 session; pySerial port enumeration/occupancy). Headless tests with a scripted virtual-clock probe cover: guided checks, config repair, happy-path read with 5 s stability validation, wrong-size output rejected as an invalid artifact (never a dump). |
| 4 | Manual size is the DEFAULT for known-dead carts | **PASS** | `choose_read_mode` forces manual size when `known_dead` and the operator has not explicitly overridden; live carts keep the choice (both asserted). |
| 5 | Wedge monitor with the corrected 60/180/300/600 ladder | **PASS** | Pure decision logic (`readers/wedgemon.py`), unit-tested at every rung: 60 s no-file = status only ("the vendor app writes only at completion" — the Red Zone correction), 180 s = long-read status, 300 s + port occupied = operator review, 600 s + 0-byte + port occupied = dead-cart pattern with the stop/power-cycle/manual-size recovery recommendation. The monitor never acts (no kill, no power cycle — asserted in message text and by design). CPU is supporting evidence only. All statuses carry the "uncalibrated" label until a rig baseline exists. Fallback read loop surfaces ladder escalations as `read_warning` events (tested end-to-end on virtual time). |
| 6 | Honest progress | **PASS** | Fallback progress events are indeterminate (total=None, unit "seconds elapsed"); determinate bars only where real units exist (FakeReader/native byte counts; engine diagnosis stages from M2.4). |
| 7 | Single-window skinned tkinter app, embedded live map | **PASS (code + headless verification; visual acceptance is Adam's)** | `gui.py` rewritten as a thin adapter over the headless `guivm.AppViewModel`: left case/acquisition panel, centre Canvas map, right findings panel, bottom progress + status bar. ttk clam theme with the spec palette (bg #1a1a1a, panel #2d2d2d, text #e0e0e0, fault #ff4444, inferred #ffaa00, confirmed #44ff44, unresolved #888888); evidence-semantic colours in the map. Canvas zoom (wheel) / pan (drag) / pin selection with net detail. Diagnosis runs in a worker thread; the UI drains results via `after()`. No separate schematic window in normal operation (SVG export only, and only for established boards). PC GUI smoke: executed against the packaged exe in M2.6 (same continuous run; V1's M5 pattern). |
| 8 | Map state machine (11 states) driven by view models | **PASS** | `guivm.MAP_STATES` lists all eleven; transitions tested headlessly: no_cartridge → reader_connected → family_detected (placeholder) → dump_available (Red Zone) → physical_diagnosis_complete (Batman) → case_closed. Candidate/model states exist in the machine; the current resolver produces exact-revision establishments only, so model-scope states are reachable when a future resolver emits them. |
| 9 | Candidate geometry NEVER in the live map | **PASS** | Candidates travel in the view model as names + evidence only — there is no geometry field for them. Renderer tests: Red Zone map has zero pin primitives, zero ovals, no "171-5703" text, while the candidate list correctly ranks "Red Zone (USA, Europe)" first in the side data. |
| 10 | GUI import-boundary architecture tests | **PASS** | `test_gui_cannot_import_board_repositories` (AST scan: gui.py imports no boardlib/boarddata/schematic/probesheet/report/sqlite3; guivm/maprender import no board modules), `test_map_renderer_requires_authorized_map_view_model` (renderer raises TypeError on hand-built dicts/None — only service-produced MapViewModel renders), `test_no_platform_to_board_revision_implicit_lookup` (no `load_board_context` anywhere in service/gui/guivm). |
| 11 | Fallback-removed build test | **PASS** | Subprocess with an import hook blocking `cartdiag.readers.fallback`: GUI + view-model modules import cleanly, the registry omits vendor-fallback and still serves the fake reader end-to-end. The registry is the only lookup point and imports the fallback lazily. |
| 12 | GUI logic testable headlessly | **PASS** | All 15 M2.5 tests run without a display: view models, state machine, renderer primitives (placeholder → no pins; established → 42 pin primitives, 11 in the fault colour), progress event flow. |

## Design decisions inside the spec

- The Tk layer keeps the V1 helper contracts (`app_home`,
  `ensure_runtime_files`, `scan_folder`, `draw_layout`,
  `DiagnoserApp`, `launch`, `main`) so the packaging entry point
  and M5 tests are untouched; the window internals are new.
- The map renderer lays the established revision's pin records out
  as two package rows (top/bottom side by position) from the view
  model's pin records — coordinates are a presentation concern;
  the evidence (which pins, which nets, which statuses) comes from
  the service.
- Probe-sheet rendering moved behind the view-model layer
  (`probe_sheet_text/html`), keeping the Tk module free of surface
  builders per the import boundary.

## Deviations

- PC GUI smoke runs in M2.6 against the packaged executable rather
  than against PC-side source (V1's M5 did the same). Recorded
  here so the sequencing is explicit; the smoke result lands in
  BUILD_V2_M26.md.
- PySide6 pivot: not triggered. The tkinter prototype meets the
  functional acceptance headlessly; per spec the pivot decision is
  Adam's at first visual look, so the exe ships the tkinter build
  for his judgement.
