# Cart Diagnoser — Release Manifest (Phase A, 2026-12-29 — current)

Authoritative FOR: the identity of the round-3 shipped build.
Outranked by: the live exe's own `--build-info` output and the
file hash of the shipped binary itself.

| Field | Value |
|---|---|
| App version | 3.4.0 |
| Engine version | 2.0.0 |
| Schema version | 2 |
| Board applicability resolver | 2.0.0 |
| Dataset release | no-intro-genesis-2026.11.14 |
| Dataset DAT SHA-256 | 00498033b0c67ba056861065020c0e6a139d46ef583e32b6d1f0ff949e692510 |
| Build date | 2026-12-29 |
| Exe file | CartDiagnoser.exe (single file, PyInstaller 6.13.0, Python 3.11.9, windowed) |
| Exe size | 21,369,430 bytes |
| Exe SHA-256 | b2226321c65a6e357d349125d876e04fb8ef1ae99c4ee0e36bfd66c0e9383953 |
| Installed at | C:\Pax\cart-diagnoser\dist\CartDiagnoser.exe |
| Previous build preserved as | C:\Pax\cart-diagnoser\dist\CartDiagnoserV3R2.exe (round 2, 21,250,804 B, SHA-256 3f6a194c…96151d) |
| Source | git c1286ad + c18050e on top of bb5fc86 (Phase A; see BUILD_PHASE_A_REPORT.md) — no remotes, nothing pushed |

Runtime properties (verified on the PC, clean profile):
- Launches with no Python installed, fully offline; no developer
  paths or machine-specific config (the app home is chosen by the
  CARTDIAG_HOME environment variable or defaults beside the exe).
- Persistent data (dataset DB, case store, preserved dumps, logs)
  lives in the app home, never in the PyInstaller temp extraction
  dir; a home placed inside the temp dir is refused with an
  explicit problem entry.
- The No-Intro DAT is user-placed at <home>\data\dat (it is not
  redistributed inside the exe); its absence is reported
  explicitly (startup log + home panel), never a silent wrong
  answer. The three reference dumps are bundled and self-extract.
- No vendor driver is installed; the native reader is explicitly
  unavailable in this build (labelled in the UI), with the vendor
  app route offered as the guided fallback.
