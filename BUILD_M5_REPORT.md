# Cart Diagnoser — Milestone 5 Build Report

Built 2026-12-23. Scope: Windows desktop app (stdlib tkinter) +
single-executable packaging on the PC. Code:
`~/workspace/cart-diagnoser-staging/src/`, synced to
`C:\Pax\cart-diagnoser\src`. Full suite: **67 passed** (62 prior +
5 M5). Executable: `C:\Pax\cart-diagnoser\dist\CartDiagnoser.exe`
(20,645,107 bytes, PyInstaller 6.13.0, Python 3.11, --onefile
--windowed).

## Acceptance checklist

| # | Point | Result | Evidence |
|---|-------|--------|----------|
| 1 | Desktop GUI, tkinter stdlib only, companion workflow | **PASS** | `cartdiag/gui.py`: configurable dump folder + Browse, Start/Stop watching (1.5 s poll, new/changed dumps auto-diagnosed), Diagnose file dialog, dumps-seen list. Diagnosis runs in a worker thread and calls `cli._report_for_dump` — the exact pipeline the CLI uses; the GUI contains no diagnostic logic of its own. |
| 2 | Verdict first, plain language; hypotheses with three-part confidence | **PASS** | Report pane shows identification + verdict first, then the ranked hypothesis list with the leading hypothesis marked, the control-discount line when applied, and the three confidence lines (observation certainty / hypothesis support / physical confirmation) verbatim from the report layer. Guided next steps below. Verified in the packaged exe's headless output (point 5), which renders the same report the GUI displays. |
| 3 | Schematic map shown in the app | **PASS** | "Schematic map" opens a scrollable window drawing the M4 layout model (`schematic.build_layout`) on a Tk canvas via `gui.draw_layout` — including dashed rendering for unresolved via routes. `test_draw_layout_issues_canvas_items` verifies the drawing calls against a fake canvas (no display needed). |
| 4 | Case history: open / save / export | **PASS** | Case list from `case_record`; Open case shows the record + latest analysis verdict; "Save diagnosis as case" persists the current report as a case + analysis_run; "Export package" runs the M3 case-package export. |
| 5 | Single portable executable, built on the PC, verified headless | **PASS** | `cartdiag_app.py` is the PyInstaller entry. Built on the PC with reference-dumps bundled (`--add-data`). Run in dist: `CartDiagnoser.exe --headless-diagnose ...\BatmanSG.md` extracted `reference-dumps\` beside itself, seeded its own DB at `dist\data\cartdiag.db`, and produced the full diagnosis (8 constant bits, hypotheses with common local conductive at 85.0 leading, verdict) written to `dist\headless-out.txt`. The dist folder is self-contained: exe + data + reference-dumps. |
| 6 | GUI smoke test in the owner's interactive session | **PASS (scoped)** | Via the standard PC route (scheduled task, HotStock pattern): `CartDiagnoser.exe --gui-smoke` ran in Adam's interactive session; the marker file `dist\gui-smoke-ok.txt` records the window was created and the Tk event loop ran 4 s without an exception, then closed itself; task LastTaskResult 0; task removed afterwards. **What this proves:** the packaged GUI starts, builds its full UI, connects its dataset, and runs its event loop on the real machine. **What it does not prove:** nobody visually inspected the rendered layout — pixel-level appearance is unverified until Adam opens it at the bench. |
| 7 | Full suite green + PC sync | **PASS** | 67 passed locally (102 s). src/ synced to the PC before the build; the build used the PC copy. |

**Score: 7 / 7 PASS** (point 6 scoped as stated).

## What was built

- `cartdiag/gui.py` — the desktop app: folder watching
  (`scan_folder` is a pure, tested function), threaded diagnosis,
  report panes, schematic window, case history, probe-sheet saving
  (reuses M4's generator). App home resolution: CARTDIAG_HOME →
  beside the exe when frozen → project root; frozen runs extract
  the bundled reference-dumps beside the exe on first run.
- `cartdiag_app.py` — entry point with three modes: GUI,
  `--gui-smoke` (marker-file self-test), `--headless-diagnose`
  (display-free verification path).
- Tests: `tests/test_m5.py` (5 tests: import hygiene, app-home,
  folder scanning, canvas drawing, headless end-to-end).

## Notes and honest gaps

- PyInstaller was already installed on the PC (6.13.0); no new
  tooling was purchased or installed.
- The exe is windowed-subsystem; `--headless-diagnose` writes its
  report to a file (and stderr) rather than a console that does not
  exist. That is the intended verification route on headless
  sessions.
- Diagnosis of a 1 MB dump takes a few seconds of engine time; the
  GUI runs it off the UI thread, but the dumps list does not yet
  show per-dump progress. Cosmetic; noted as a follow-up.
- The dist folder accumulates `data\` and `reference-dumps\` on
  first run by design (the dataset is data, versioned separately
  from the exe — round-3 design). Moving the exe alone to another
  machine still works: it re-extracts and re-seeds on first launch.
