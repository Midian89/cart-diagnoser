# Cart Diagnoser V2 — Finish-Line Report (software track)

Date: 2026-12-23 (evening). Authorization: Adam's V2 mandate ("go back to
GPT, tell it the truth, push twice more, then fully execute — that will
be V2") plus the all-in-one addition. Spec: V2_SPEC.md. Per-milestone
reports: BUILD_V2_M24.md, BUILD_V2_M25.md, BUILD_V2_M26.md.

## What shipped

**M2.4 — Applicability, identification, evidence safety: 8/8 PASS.**
Schema v2 by explicit migration (knowledge_applicability rename;
case_board_applicability + claim_authorization ledgers; rig-tagged
acquisitions), verified against a genuine V1 database. BoardContext sum
types make the Red Zone failure structural: an unresolved context has no
graph; the authorization service accepts AuthorizedBoardScope only, so a
0.99-confidence assessment cannot authorize a claim. Cross-rig controls
are labelled and no longer discount (V1's Red Zone adapter discount is
corrected: support stays 25.0). Five-surface negative test green: Red
Zone emits zero pin claims on engine, report, probe sheet, schematic and
map view model, with 171-5703 absent as its board, while its dump-level
findings stay intact. Genesis catalogue populated from the libretro
No-Intro DAT "Sega - Mega Drive - Genesis" v2026.11.14 (2,800 ROM
references, idempotent, provenance recorded; metadata only, no ROM
bytes). Partial-ID now ranks Red Zone #1 of 563 size-matched candidates
(0.929, provisional, separation 0.447) — V1 could not identify it at all.

**M2.5 — Reader layer + GUI rebuild: 12/12 PASS.** CartridgeReader
protocol with streaming artifacts and first-class partials; FakeReader;
VendorAppFallbackReader behind a lazily-loaded registry — guided 8-step
flow, live config check/repair (forceCOM/comName), manual size default
for known-dead carts, wrong-size output rejected as an invalid artifact.
Wedge monitor implements the corrected ladder (60 s status only / 180
long-read / 300 review / 600 dead-cart pattern with recovery advice),
labelled uncalibrated, and never acts on its own. Single-window themed
tkinter app (spec palette) over a headless view-model layer; embedded
Canvas live map on the 11-state machine; candidate geometry structurally
absent from the live map; GUI import-boundary and fallback-removed
architecture tests green.

**M2.6 — Portable release: 6/6 PASS.** PyInstaller one-file exe with
pySerial bundled: C:\Pax\cart-diagnoser\dist\CartDiagnoser.exe,
21,167,853 bytes (target <= 60 MB). Clean-profile verification from a
fresh home: self-seeded, catalogue populated from a user-placed DAT,
Batman reproduces its signature exactly (171-5703 established, cluster
pins 23-36), Red Zone emits zero pin claims with board NOT ESTABLISHED.
GUI smoke in Adam's session: clean. Full suite: **104 tests green**
(76 V1 baseline + 28 new). Git: 3 local commits (c530475, 9557ee9,
bb855c4), no remotes, nothing pushed.

## Deviations / notes

- The V2 exe initially landed in dist-v2\ because the V1 exe was still
  running in Adam's session and the builder would not kill his app.
  Pax completed the swap after the session's work ended: V2 is now at
  the canonical dist\CartDiagnoser.exe; V1 preserved as
  dist\CartDiagnoserV1.exe. The Genesis DAT is placed in
  dist\data\dat\ so Adam's install populates its catalogue on the
  sanctioned import route (the DAT is deliberately not bundled, per the
  import-only licensing position).
- PySide6 pivot NOT triggered: tkinter meets the functional acceptance
  headlessly. Per spec, the visual-quality verdict is Adam's at first
  look — the smoke test proves launch and operation, not appearance.
- probe-sheet --board is now advisory-only (G9 consequence): a value
  disagreeing with the case's established board is ignored with a note.

## Still open (by design or Adam's call)

1. **M2.1-M2.3 — the native reader (the all-in-one completion gate).**
   Needs one staged capture session at the PC with Adam: USBPcap +
   Wireshark passive captures of vendor reads (Sonic-class good cart,
   Batman, Red Zone), then the prototype + hardening gates from the
   spec. Until it lands, V2 ships the vendor fallback behind the reader
   interface — an honest staged release, NOT the finished all-in-one.
2. Red Zone's board identification (photo of Adam's cart or published
   board data) -> its own board record -> pin map + probe sheet.
3. Good-read baseline measurements (5 reads per size class) to calibrate
   the wedge ladder.
4. Batman bench session (unchanged since Dec 22).
5. GitHub public push — Adam's tap only.
6. Deferred by the consult's slip order: M3.1 171-5703 full route
   verification, M3.2 other Genesis boards, M3.3 other platforms'
   records, M4.1 extended partial-dump forensics, M4.2 GUI polish.
