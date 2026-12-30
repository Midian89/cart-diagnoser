# Cart Diagnoser

A full troubleshooting diagnostic system for dead game cartridges,
built around a RetroBlaster Mini (or any dumper that produces ROM
dump files). You put in a cartridge that doesn't work, dump it, and
by the end of the read you know what's wrong with the game — which
lines are misbehaving, which pins on which chip they land on, which
edge fingers they leave by, and what to measure first at the bench.

It is a companion, not a replacement: the vendor application
performs the dump; Cart Diagnoser does everything after that.
**Reads only — it never writes to a cartridge.**

## What it does

- **Identification** — header parse, internal checksums, exact-hash
  matching against your own reference dumps, and fault-aware
  partial identification (surviving-bit matching) for dumps too
  damaged to hash-match. States are honest: high-confidence /
  provisional / multiple candidates / not identified. It never
  manufactures certainty.
- **Fault analysis** — the full dump-side battery, automated:
  per-bit activity (global and windowed), exactly-stuck and biased
  line detection, address-aliasing proofs (per-bit invariance,
  verified against the whole image), partial aliasing, whole-image
  classification (all-FF / all-00 / nibble-masked / mirrored /
  scattered errors), masked-header reconstruction, and spatial
  clustering of the faulty signals onto physical chip pins.
- **Competing hypotheses** — ranked by transparent evidence
  families (no double counting), with a bit-perfect control read
  discounting the adapter hypothesis while never discounting the
  cartridge's own contacts. Confidence is always three separate
  numbers: what was observed, what is hypothesized, and what still
  needs physical confirmation. The tool never claims a measurement
  it hasn't seen.
- **Schematic maps** — per-board pin↔finger maps drawn from the
  board library, with the faulty nets highlighted and every routing
  statement labelled with its evidence status.
- **Probe sheets** — the bench document: fault signature, the
  faulty-net table, predictions registered before measurement, and
  an expedited probe order with expected-vs-problem readings.
- **Known-faults knowledge base** — evidence-graded records
  (E0 unverified report → E4 validated procedure), scoped by board
  revision, with counterexamples kept as first-class records.
- **Case system** — every diagnosis can become a self-contained
  case package (its own database + the immutable dump + analysis),
  and case evidence reaches the knowledge base only through a
  reviewed promotion path. A case can never write to the KB
  directly, so the tool can never cite its own suggestion as
  confirmation.

## Evidence honesty (gate G8)

Every statement the system makes about physical routing is gated
by the verification status of the records underneath it
(unverified → photo-inferred → document-derived →
continuity-verified → electrically-verified). A route that crosses
a via whose location hasn't been measured is reported as
UNRESOLVED — no route, no location, no invented coordinates. This
is enforced in code (the claim layer), with an injection test: feed
it an unverified edge and no output may upgrade it.

## Quick start

Requirements: Python 3.11+ (standard library only), or the
packaged Windows executable (no Python needed).

From source:

```
cd src
python -m cartdiag diagnose <dump-file>          # full report
python -m cartdiag diagnose <dump-file> --json   # structured JSON
python -m cartdiag verify-board                  # validate 171-5703
python -m cartdiag seed-kb                       # seed the KB
python -m cartdiag seed-boards                   # partial boards
python -m cartdiag schematic --board 171-5703 --from-report report.json --out map.svg
python -m cartdiag probe-sheet <dump-file> --html-out sheet.html
python -m cartdiag gui                           # (via cartdiag_app.py)
```

Desktop app: run `src/cartdiag_app.py` (or the packaged
`CartDiagnoser.exe`). It watches a folder for new dumps and
diagnoses them automatically. See USER_GUIDE.md.

## The worked example

The system's golden case is a Sunsoft Batman cartridge (Genesis,
board 171-5703, mask ROM MPR-13932) diagnosed 2026-12-22: eleven
lines held at constant 0 (D4–D7, D12–D15, byte A14/A15/A17), all on
ROM pins 23–36, with a bit-perfect Sonic 2 control clearing the
reader chain. The engine reproduces this diagnosis from the raw
dump with nothing hard-coded; it is regression test #1. Four via
locations on that board are deliberately still open in the board
record — they close when the cart is beeped out at the bench, and
until then the app suppresses routing claims for those nets.

## Layout

- `src/cartdiag/` — the package (engine, schema, knowledge, cases,
  schematics, probe sheets, dataset updates, GUI)
- `src/tests/` — the pytest suite (run:
  `python -m pytest tests/` from `src/`)
- `reference-dumps/` — the owner's own cartridge dumps used as
  references (NOT distributed; see that folder's README)
- `fixtures/` — the synthetic fault corpus (regenerable from a
  clean Sonic 2 dump via `cartdiag.corpus`)
- `BUILD_M*_REPORT.md` — per-milestone acceptance reports
- `ATTRIBUTION.md` — every data source, with redistribution status

## Status

Milestones 1–6 complete (see the build reports): engine, knowledge
+ cases, boards + schematics, desktop app + packaged executable,
release machinery + docs. Open items are listed in
FINISH_LINE_REPORT.md — chiefly bench evidence (four via
locations) and the public release itself, which is the owner's
call.
