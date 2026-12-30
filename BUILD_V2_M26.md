# Cart Diagnoser V2 — Milestone M2.6 Report

**Portable release.** Built 2026-12-23/24 on the owner's PC
(DESKTOP-P7692J6). Full suite at release: **104 passed**.

## The artifact

- `C:\Pax\cart-diagnoser\dist-v2\CartDiagnoser.exe` —
  **21,167,853 bytes** (target ≤ 60 MB: PASS; V1 was 20,645,107;
  the +522,746 delta is pySerial + the V2 modules).
- PyInstaller 6.13.0, Python 3.11.9, `--onefile --windowed`,
  entry `src/cartdiag_app.py`, reference-dumps bundled via
  `--add-data`, pySerial 3.5 bundled (`--hidden-import serial`,
  `serial.tools.list_ports`).
- Source synced to the PC mirror `C:\Pax\cart-diagnoser\src` via
  the documented tar-over-ssh route and verified file-by-file
  (readers package, all four golden fixtures in
  `C:\Pax\cart-diagnoser\reference-dumps`).

## Acceptance points

| # | Point | Result | Evidence |
|---|---|---|---|
| 1 | Clean-profile offline verification: fresh CARTDIAG_HOME, launch, diagnose both golden fixtures end-to-end | **PASS** | Fresh home `C:\Pax\cart-diagnoser\clean-test` (exe copied in alone; DAT placed in `data\dat` as a user-supplied file). The exe self-extracted `reference-dumps`, self-seeded its DB (1,421,312 bytes), populated the catalogue from the DAT, and both `--headless-diagnose` runs exited 0. |
| 2 | Batman reproduces its signature (packaged build) | **PASS** | Clean-profile report: "Board: 171-5703 (established from case evidence, scope exact_revision)"; Stuck at 0: D4, D5, D6, D7, D12, D13, D14, D15; "Cluster: ROM pins 23-36 (top side, 11 faulty pins, non-faulty in span: [31, 32, 34])". |
| 3 | Red Zone emits zero pin claims (packaged build) | **PASS** | Clean-profile report: "Board: NOT ESTABLISHED (applicability: unassigned)"; Stuck at 0: D8–D15 intact; catalogue line "state provisional, best 'Red Zone (USA, Europe)', 563 size-matched candidates"; regex count of pin-claim lines in the report: **0**; 171-5703 does not appear as the case's board. |
| 4 | GUI smoke via scheduled task (the M2.5 point, executed here per its report) | **PASS (scoped)** | Task `PaxCartDiagnoserV2Smoke` ran the clean-test exe with `--gui-smoke` in the owner's interactive session: marker file written ("gui ok"), LastTaskResult 0, task removed afterwards. Proves the packaged V2 window builds, connects its dataset and runs its event loop on the real machine; pixel-level appearance remains Adam's first-look judgement (the spec's PySide6 pivot decision point). |
| 5 | Fallback-removed build test (packaging level) | **PASS** | The M2.5 subprocess architecture test passes in the suite, and the same import-hook check was run against the synced PC source: GUI + view-model modules import with `cartdiag.readers.fallback` blocked, the registry omits vendor-fallback, and the fake reader completes a read ("PC fallback-removed check OK"). |
| 6 | Full suite green | **PASS** | 104 passed (76 V1 baseline + 13 M2.4 + 15 M2.5), run at release time. |

## Deviations / open items

- **dist\CartDiagnoser.exe still contains V1.** The in-place
  overwrite failed with "being used by another process": the V1
  executable was RUNNING in the owner's console session at build
  time (PID 6276), and killing the owner's app was not an option.
  The V1 binary is preserved at `dist\CartDiagnoserV1.exe`; the V2
  binary is at `dist-v2\CartDiagnoser.exe` (plus the verified
  clean-test copy). Swapping is one copy once the V1 window is
  closed.
- First build attempt failed at the same lock (PyInstaller could
  not remove the running exe); the successful build targeted the
  fresh `dist-v2` path. No gate was weakened: the artifact was
  verified from the fresh home, not from the build tree.
- The DAT is not bundled in the exe (import-only licensing
  position, ATTRIBUTION.md): the clean-profile run placed the DAT
  in the fresh home's `data\dat`, which is exactly the documented
  user route, and the catalogue populated from it.
- Nothing was published: git commits are local only, no remotes
  were added, no push performed (the owner's tap, per V1).
