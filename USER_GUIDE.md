# Cart Diagnoser — User Guide

## The companion workflow

Cart Diagnoser does not dump cartridges. Your dumper (in our
setup, the RetroBlaster vendor app) writes dump files; Cart
Diagnoser analyzes them. Two ways to work:

**Desktop app (recommended).** Launch `CartDiagnoser.exe` (or
`python src/cartdiag_app.py`). Point it at the folder your dumper
writes to, press **Start watching**, and every new or changed dump
in that folder is diagnosed automatically. You can also use
**Diagnose file...** for one-off dumps anywhere.

**Command line.** `python -m cartdiag diagnose <dump>` prints the
full report; `--json` gives the structured form.

The first run creates its dataset at `data/cartdiag.db` beside the
app (or under `CARTDIAG_HOME` if set) and seeds it with the
reference dumps and the 171-5703 board record.

## The Dead Cart flow

1. **Prep (a precondition, not a diagnostic step).** Clean the
   cart's contacts and confirm orientation — label to the
   adapter's "Label Side" text. The diagnoser assumes this was
   done and never wastes steps re-checking it.
2. **Control first.** Dump a known-good cart on the same adapter
   and diagnose it. It should come back clean. A bit-perfect
   control clears the reader, the adapter, and the dumping app in
   one move — and the diagnoser uses it formally: a clean control
   discounts the adapter hypothesis in the ranking. Without a
   control, adapter faults stay on the table.
3. **Dump the dead cart.** If the dumper can't recognize the
   header or invents a size, dump manually at the game's true
   size. A 0-byte file means the read never completed.
4. **Read the diagnosis.** The verdict comes first, in plain
   language: what's alive, which lines are misbehaving, and the
   leading hypothesis. Identification and fault analysis are
   separate — a cart too damaged to identify still gets a full
   fault analysis.
5. **Open the schematic map** (app button, or the `schematic`
   command). The faulty nets are drawn from chip pin to edge
   finger. Dashed lines with an UNRESOLVED tag mean the route
   crosses a via nobody has located yet — the map will not invent
   one.
6. **Print the probe sheet** (app button, or `probe-sheet`). It
   carries the fault signature, the faulty-net table with the
   evidence status of every routing statement, any predictions
   registered before measurement, and the probe order with
   expected-vs-problem readings.
7. **Bench.** Work the probe sheet. Record measurements against
   the case. When the fault is found and repaired, verify the way
   the control was verified: a fresh dump at full size, header
   checksum valid, bit analysis clean.

## Reading a report

- **Classification** — what the dump looks like as a whole
  (normal data, all-FF, all-00, empty...).
- **Constant / biased bits** — a bit that never changes across the
  whole image is an observation, not a guess. A *biased* bit (rare
  minority value, still transitioning) is reported as biased —
  never upgraded to "stuck".
- **Aliasing** — when address bits provably don't matter (the
  image repeats), the report distinguishes three grades: the
  pattern is in the image (observation), a reference confirms the
  regions should differ (reference-confirmed), or a meter has
  confirmed it (physically confirmed). Aliasing alone is never
  called a fault — some games legitimately repeat data.
- **Identification** — exact hash match, or partial matching on
  the surviving bits with the candidate separation shown. "Multiple
  candidates" means the evidence genuinely can't separate them;
  the tool says so instead of picking one.
- **Hypotheses** — ranked by evidence-family weights (0–100,
  prioritization, *not* probabilities). The confidence block always
  separates observation certainty, hypothesis support, and physical
  confirmation status. "Required" means: get the meter out.
- **Claims** — every pin/routing statement carries its evidence
  status. Photo-derived routes are labelled as such and are a
  guide for probing, not fact.

## Cases

Diagnoses worth keeping become cases: **Save diagnosis as case**
in the app, or work with the CLI (`export-case`, `import-case`).
A case package is a folder with its own database, the immutable
dump, and the analysis — it can be archived, moved, and
re-imported, and its hashes are verified on the way in and out.

## Adding a board

Board records live in the dataset. The library ships complete for
SEGA 171-5703 (Genesis) and connector-only for N64, Game Boy,
GBA, and 32X — the readiness command tells you what a board can
and can't support:

```
python -m cartdiag board-readiness --board NUS-006
```

A connector-only board supports identification but not pin
mapping. Growing a board record is data work (pinouts, joins,
routing evidence), covered in CONTRIBUTOR_GUIDE.md. Never record
a join you don't have a source for — a wrong map is worse than
no map.

## Updating the dataset

Dataset updates are release packages (a folder with a manifest):

```
python -m cartdiag dataset-install <store> <package-folder>
python -m cartdiag dataset-active <store>
python -m cartdiag dataset-rollback <store>
```

Installation validates every file hash before anything changes,
activates atomically, and keeps the previous release for
rollback. Everything works offline, from a local folder or USB
stick. Releases are not cryptographically signed in this version
(the manifest reserves the field) — only install packages from
sources you trust.
