# Cart Diagnoser — Contributor Guide

Contributions are data, mostly: board records, fault knowledge,
and case evidence. The bar is evidence, not enthusiasm — every
record carries a source, a scope, and a grade, and the system
enforces honesty mechanically (gate G8) where it can.

## Board records

A board record is: platform → board model → board revision →
components with numbered pins → connector with numbered fingers →
nets → graph edges (joins, routes, via crossings) — where every
edge carries a **source** and a **verification status**:

| Status | Means |
|---|---|
| `unverified` | Recorded as existing, not yet evidenced |
| `photo_inferred` | Derived from board photographs |
| `document_derived` | From published pinout documents |
| `continuity_verified` | Beeped out with a meter |
| `electrically_verified` | Confirmed under power / in operation |
| `contradicted` / `superseded` | Known wrong / replaced |

Rules:

- **Never fabricate a join.** If documentation doesn't establish
  it, the record stays partial and says so. A wrong map is worse
  than no map: people probe where the map points.
- **Vias are nodes, not decorations.** A via whose location hasn't
  been measured is recorded with NO coordinates. The renderer
  draws its route dashed and unresolved; it will never invent a
  position.
- **Mind the address domains.** Image byte addresses, ROM word
  addresses, and physical pins are three different spaces. On
  Genesis-class hardware the ROM numbers word addresses from A0
  while the CPU numbers byte addresses, so ROM Aj wires to CPU
  A(j+1). Derive every join from the two pinout documents and
  sanity-check against a second source — our own first probe
  table was off by one here, and the drawn map caught it.
- **Readiness is capability-based.** A board can be ready for pin
  mapping but not routing claims. `boardlib.readiness` computes
  it from the records; don't hand-wave it.
- Board identity is the library's organizing key (a game ships on
  several boards; several games share a board). Key N64 records
  by save architecture — no usable N64 board-code catalog exists.

## Fault knowledge

Three record types, graded **separately** — a contributor can
document a symptom correctly and explain it wrongly, and the KB
must be able to keep the first while downgrading the second:

- **Observation** — what was seen (a dump pattern, a measurement).
- **Hypothesis** — the proposed physical cause.
- **Procedure** — diagnostic or repair steps, with expected vs
  problem readings per step.

Grades: **E0** unverified report · **E1** single/community report,
uncorroborated · **E2** documented and corroborated, not yet
instrument-confirmed · **E3** instrumented evidence on record ·
**E4** validated by an executed procedure with a measured outcome.

Rules:

- **Scope explicitly.** Applicability is one of exact revision /
  board model / platform / component part / component package /
  game variant. A revision-specific fault does NOT propagate to
  other revisions unless evidence says so — record the extension
  as its own decision.
- **Counterexamples are first-class.** "Same board, same symptom,
  continuity fine" is valuable data. Record failures to reproduce,
  not just successes — a KB of only successes teaches overconfidence.
- **Community techniques are recorded as observations of
  practice**, at E1, until validated. (Our example: poking a
  wooden toothpick into a corroded via is in the KB as a
  community-reported practice, explicitly NOT endorsed; the
  endorsed procedure is inspection + continuity testing.)

## Case evidence → knowledge

A closed case never writes to the KB directly. The path is:

1. Draft a `case_evidence_candidate` from the case.
2. Submit it.
3. A reviewer accepts (creating the KB record, citing the case as
   its source, at a grade the evidence earns — case-derived
   records start low) or rejects it (creating nothing).

The measurement is the evidence. That the software suggested
taking it is not.

## Submissions

Until the public release machinery exists, submissions are files
reviewed by the maintainers of record: a board record export, a
DAT-style knowledge file, or a case package. A submission needs:
platform and board identity (exact revision if known), component
identification, the symptom, the actual observations,
measurements with units and test conditions, the proposed cause
labelled as a hypothesis, the procedure attempted, the outcome,
and the source material (photos/documents) with permission to
redistribute it.

## Licensing

Check ATTRIBUTION.md before including any third-party data. Data
that isn't cleared for redistribution is import-only (the No-Intro
DAT mechanism is the model: the tool imports it; the dataset
never ships it).
