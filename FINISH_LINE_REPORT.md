# Cart Diagnoser — Finish-Line Report

Rollout completed 2026-12-23 under the owner's finish-line
instruction ("Roll out all milestones, take us to your finish
line"). Every milestone was built in order, kept green, synced to
the PC, and scored in its own report. The owner tests hands-on at
the bench; nothing here needed his hands to finish.

## Per milestone

**M2 — Engine hardening. 11/11 PASS** (report filed by the M2
builder; independently re-verified by the rollout coordinator:
full suite run locally, 39 passed). Biased-bit tiers with windowed
stats, partial aliasing as its own category, masked-header
reconstruction, surviving-bit partial identification with honest
candidate states, the competing-hypothesis layer with evidence
families and the control-read discount, and a 15-fixture synthetic
corpus whose ground truth the engine re-derives.
Lives: `src/cartdiag/` (engine v2.0.0), `fixtures/` + manifest.

**M3 — Knowledge + case system. 10/10 PASS.**
KB seeded from our own documented material only: the Batman case
(observation E3 / hypothesis E2 / bench procedure E2, scoped to
171-5703), the five-pattern dump verdict table (platform-general),
and the community via-corrosion knowledge at E1 with the
toothpick practice recorded as community-reported and explicitly
NOT endorsed (the endorsed procedure is inspection + continuity).
Case packages export/re-import with hash verification both ways;
the promotion path (draft → submitted → reviewed) is the only
route from a case to the KB. DAT import mechanism for
No-Intro/libretro files; no third-party DAT data ships.
Lives: `cartdiag/knowledge.py`, `casepkg.py`, `datimport.py`.

**M4 — Boards + schematics. 8/8 PASS.**
The Batman map generator generalized into the package: any board
record renders as a pin↔finger SVG map; the regenerated Batman
map matches the hand-built original's content (same 42 joins,
same 11-pin dead set — one documented equivalence: pin 32's
'GND*' annotation vs the stored finger name GND). Probe-sheet
generator produces printable HTML + text with G8-gated routing
statements and the pre-registered prediction. Partial records for
N64 (50-pin, N64brew), GB (32-pin, Gekkio), GBA (32-pin,
jojolebarjos/ConsoleArtisan), 32X (Genesis table) — connector
only, zero invented joins, readiness flags honest.
Lives: `cartdiag/schematic.py`, `probesheet.py`, `boardlib.py`.

**M5 — Desktop app + packaging. 7/7 PASS (GUI smoke scoped).**
tkinter companion app: folder watching with automatic diagnosis,
verdict-first report panes, three-part confidence display,
schematic window (the M4 layout on a Tk canvas), case history
with open/save/export. Packaged on the PC with PyInstaller:
`C:\Pax\cart-diagnoser\dist\CartDiagnoser.exe` (20.6 MB),
verified display-free via `--headless-diagnose` (full Batman
diagnosis from the packaged exe, self-seeded dataset), and via a
scheduled-task GUI smoke in the owner's interactive session
(window created, event loop ran clean, task result 0). **Not
verified:** the rendered layout's visual appearance — nobody has
seen the window yet; that is part of the owner's bench testing.
Lives: `cartdiag/gui.py`, `src/cartdiag_app.py`, PC `dist\`.

**M6 — Release readiness. 7/7 PASS.**
Dataset update machinery (versioned releases, hash-manifest
validation before any change, atomic pointer activation,
rollback, offline folder import; failed updates provably leave
the previous release active). ATTRIBUTION.md covering every
source with redistribution status. README + user guide +
contributor guide. Local git repo staged (2 commits, 41 files,
ROM content and vendor binaries excluded by .gitignore), full
regression green from a clean clone (72 passed + the finish
report's own existence test, 73 in the staging tree). **Nothing
pushed or published; no remotes exist.**

## Where everything lives

- Source of truth: `~/workspace/cart-diagnoser-staging/`
  (git repo; `src/cartdiag/`, tests, docs, reports)
- PC mirror: `C:\Pax\cart-diagnoser\` (`src\`, `reference-dumps\`,
  `data\`, `dist\CartDiagnoser.exe`)
- Design + method: `~/workspace/retroblaster/DIAGNOSER_APP.md`,
  `REPAIR_PATH.md`, `PRIOR_ART.md`
- Per-milestone evidence: `BUILD_M1_REPORT.md` …
  `BUILD_M6_REPORT.md` in the staging root

## Honest completion state

**Release-ready as a local, single-user tool.** The complete
pipeline — dump in, diagnosis + map + probe sheet out, cases,
knowledge, updates — works from the CLI, from source, and from
the packaged executable, with the full 73-test suite green. It is
NOT yet a public release: the GitHub push is the owner's tap, and
two license re-checks (N64brew wiki, jojolebarjos repo) are
flagged in ATTRIBUTION.md for that moment.

## What remains open, and why

1. **Batman's four via locations (D12–D15)** — bench evidence.
   They close when the owner beeps them out; until then the board
   record keeps them unverified with no coordinates and every
   output suppresses routing claims for those nets. By design,
   not by omission.
2. **171-5703 exact board revision + MPR-13932 part-marking
   confirmation** — bench evidence, same session as the vias
   (the record is built from the reference photo and documents;
   protocol step 1 is confirming them on the owner's own cart).
3. **The Batman bench session itself** — the diagnosis has been
   complete since 2026-12-22; the repair is the owner's hands.
   GPT's falsifiable prediction (~0–2 Ω across the eleven nets)
   is on record in the KB and on the probe sheet, waiting to be
   tested.
4. **Public GitHub release** — the owner's word. The repo is
   staged and ready; the two attribution license re-checks ride
   along with it.
5. **Dataset signing** — deferred by design (round-4 decision);
   the manifest reserves the field. Hash integrity + trusted
   sources until distribution exists.
6. **Direct USB protocol to the RetroBlaster** — a separate
   future milestone by design; the protocol is undocumented and
   the companion architecture doesn't need it.

## Follow-ups discovered during the rollout (not scope creep —
## recorded, not silently absorbed)

- Schema wart: the fingerprint hash column is named `sha256` but
  DAT imports store SHA1/MD5/CRC32 values with the algorithm
  explicit. A future append-only migration should rename it to
  `hash_value`.
- The acquisition table has no control-read column; the linkage
  rides in notes text (M2 note). Same future migration.
- Suite runtime is ~100 s, dominated by the pure-Python windowed
  and partial-alias passes over 1 MiB images. If the corpus
  grows, make the windowed pass opt-in per analysis depth.
- The report verdict string still embeds Batman's raw
  nibble-masked header bytes (cosmetic; the labelled
  reconstruction view sits alongside it).
- GUI polish items: per-dump progress indication in the watch
  list; the schematic window's rotated finger labels depend on
  the Tk build's text-angle support (graceful fallback exists).
- Case packages currently carry case + context rows, not the
  full board graph; extending them to embed the board record
  would make a package fully standalone for board analysis.
