# Cart Diagnoser — Hardware Test Stack Design (controlling specification)

Authoritative for: the design of the active electrical-interrogation extension to Cart Diagnoser. Outranked by: Adam's word, and by bench evidence as phases execute.
Status: DESIGN COMPLETE 2026-12-25 (three argued GPT consult rounds, ChatGPT thread 6b2ecb4d). Execution NOT authorized. Held for the Dec 29, 2026 token refresh; every phase beyond the Dec 29 software rollout needs Adam's explicit word, and every spend needs its own authorization.
Origin: Adam's proposal (2026-12-25) — the reader hardware should be a second, active test stack beside dump analysis: drive tests via the pins, treat "life where there shouldn't be" as a flag. Vision: plug in cart, click button, full battery — dump, test, diagnosis. The dump file is only part of it.

## Architecture (resolved)

One Windows application, one operator workflow, two independently controlled measurement stacks, one evidence-fusion system.

- **Acquisition stack** (exists): RetroBlaster Mini + vendor app for dumps; dump validation, bit/alias/masking analysis, catalogue identification, board resolution.
- **Interrogation stack** (future): a controlled Genesis electrical instrument performing three operations (below). RetroBlaster is retained for acquisition in v1 (two-device arrangement, provisional — Adam's final call; see Open decisions). The app orchestrates both devices: device detection and readiness (a USB connection is not proof of readiness), stage sequencing, and failure attribution — a vendor-app hang is an ACQUISITION failure, never a cartridge verdict; a protection trip is a SAFETY abort; a dump/electrical disagreement is an EVIDENCE CONFLICT finding in its own right.
- **Fusion**: the existing case/evidence model remains the single source of truth — no parallel evidence lifecycle. Two status concepts: diagnosis_status (a dump-only diagnosis can be COMPLETE) and battery_coverage_status (e.g. PARTIAL — ELECTRICAL TESTS UNAVAILABLE). Agreement between stacks is NOT independent confirmation when both depend on the same board profile; dependency tracking is mandatory.

## The battery — three operations, Genesis only (resolved)

- **E1 Passive electrical survey** (cart unpowered): supply-to-GND resistance; dead-net to GND and to Vcc; mutual pin-to-pin resistance inside suspicious groups; diode mode both polarities; continuity where a defined path is under investigation. In-circuit readings are observations, not automatic proof of a short.
- **E2 Controlled address response**: one verified address input changed at a time; actual cartridge-side voltage measured (commanded state is not evidence); neighbours observed; data response recorded. This MERGES Adam's walking/coupling idea and address-response testing into one operation with two observations (did the signal arrive; did the cart respond). No generic walking-1/0 routine across unknown pins.
- **E3 Read-cycle data observation**: data-bus behaviour during valid reads compared against the dump; separates cartridge-side behaviour from acquisition anomalies. The reader NEVER drives a ROM output.

Deferred/excluded from v1 (each a separate future design review): standalone walking tests, weak-bias deselected-bus measurement (cut — intentional pull networks make generic thresholds misread normal boards), current-based fault diagnosis (current is safety telemetry only until a reference programme exists: minimum five known-good carts of the same board revision/config, three repeats each — not scheduled), per-pin current, thermal, N64/GB/GBA active protocols.

## Safety rules (non-negotiable)

Unknown pin direction = input-only. Never drive a signal the cartridge may be driving. Output-disable protection must not depend solely on Windows software. Voltage domain verified before supply or excitation. Hardware current limiting + independent shutdown. Comms loss/reset → safe state. No hot insertion/removal. No active interrogation without a validated board/adapter profile. No measurement outside its validated envelope may upgrade a physical claim. Genesis is a 5 V-class profile; 3.3 V systems need separate validated profiles; N64's 12 V contacts must be isolated from logic measurement circuitry.

## The five signatures and fusion

S1 hard short to ground · S2 hard short between nets · S3 resistive leakage · S4 dead ROM output/input with normal connectivity · S5 acquisition-side fault with a healthy cart. Fusion examples: aliasing + abnormal address voltage = stronger address-path hypothesis; aliasing + normal voltage/response = investigate acquisition; stuck bit + abnormal read-cycle response = cartridge-side supported; stuck bit + normal response = acquisition explanation elevated; invalid interrogation conditions = no evidence upgrade, ever. The system must be able to leave multiple candidates unresolved, and must distinguish "not detected" from "ruled out."

## Profile-correction governance

Profile corrections never silently rewrite history. Dec 29: the 171-5703 correction (42→40) ships as explicit correction metadata on the board profile (previous value, corrected value, reason = physical package verification, date, affected case) shown visibly in the Batman case. The full immutable-revision framework is NOT built until the first interrogation record exists to bind to a profile revision; at that point interrogation records carry profile_id + profile_revision_id + profile_content_hash + test_plan revisions, and a correction triggers dependency-based invalidation (pin-dependent claims superseded; demonstrably unaffected measurements preserved; uncertain cases conservatively superseded) through the existing supersession machinery.

## Beginner workflow (one flow, capability-dependent stages)

One workflow for the product's whole life; capabilities change, the flow doesn't. Home screen's dominant action is **New scan**. Stages: identify → safety/hardware check → passive survey → acquire dump → analyse → address response → read-cycle observation → reconcile → diagnosis. Unavailable stages say so ("Electrical interrogation unavailable with connected hardware") — never shown as passed, never silently omitted. The manual-size acquisition workaround lives INSIDE the acquisition stage as a guided recovery step with re-validation; acquisition failure / incomplete dump / successful acquisition are distinct states. Beginner surface: plain-language findings, recommended next physical check, coverage and limitations; technical evidence and the pin diagram one click down. No test names, thresholds, or health percentages on the beginner surface.

## Programme sequence (gates are real; a failed gate stops progression)

- **Phase A — Dec 29 software rollout.** C$0 hardware. Closed scope (below). Kill: any change threatening existing diagnostic correctness.
- **Phase B — Phase 0 bench study.** C$0. METER-ONLY baseline (a scope is NOT confirmed on Adam's bench — GPT assumed one in round 1; corrected in round 3). Session 1 IS the already-owed Batman measurements on the corrected 40-pin numbering with Sonic 2 as control: dead-net (data 22–29, address 32/34/35) resistance to GND (pin 30) and Vcc (pin 21); mutual pairs (28 within the data group, 3 within the address group, 55 across all eleven); diode mode both polarities to GND and Vcc; identical protocol on Sonic 2's equivalent nets; every reading recorded with range/polarity; unmeasured nets marked unmeasured, never zero. The standing ~0–2 Ω mutual/to-ground prediction is tested as pre-registered — threshold not moved after seeing data. Sessions 2–4: signature study on sacrificial stock + acquisition-side repeatability checks. Exit: separability report. Gate: at least three signatures defensibly distinguishable, else stop or escalate to B.5.
- **Phase B.5 — conditional scope decision.** ONLY if meter-only Phase 0 cannot separate signatures that functional observation credibly could. Owner-authorized purchase; planning allowance ≤ C$350 all-in (basic two-channel scope). Not automatic.
- **Phase C — Genesis fault fixture.** Built AFTER the separability report (the report defines which nets/fault values matter). Ceiling C$150 parts, sacrificial board from stock. Requirements: removable interposer/breakout; switchable signal-to-GND and signal-to-signal shorts; selectable leakage 220 Ω / 1 kΩ / 4.7 kΩ / 10 kΩ / 47 kΩ / 100 kΩ; switchable open; labelled test points both sides of every imposed fault; healthy configuration explicit; every configuration independently meter-verified (the fixture never verifies itself through the instrument); ten-run reproducibility; results reported as a detection curve with limits and false positives/negatives, never a blanket capability claim.
- **Phase D — hardware decision.** Five-day, C$0 feasibility spike (documentation/accessible unit only): OSCR reuse vs OSCR hybrid vs dedicated Genesis interface. OSCR is a CANDIDATE, not the default — it donates a slot, adapters, an MCU and USB, but analogue measurement, hardware interlock and deterministic sampling are unproven, and if the fork requires replacing the critical electrical interface (≈75% of a dedicated build's work), it is rejected. A dedicated Genesis interface is the current design target. Deliverable: one documented decision; no fourth "keep investigating" state.
- **Phase E — interrogation prototype + validation.** Planning ceiling C$450, separately authorized. Exit: all three operations validated against the fixture, interlocks and repeatability demonstrated. Kill: unsafe operation, unreliable measurement, unacceptable false positives.
- **Phase F — integration + Genesis release.** One-button orchestration of both devices, fusion, dependency handling. Kill: cannot be operated safely/reliably through the normal workflow, or results don't improve the Batman diagnosis.

All dollar figures are planning ceilings/allowances, not quotations. GPT's round-1 OSCR price (US$269.99) was UNVERIFIED and is excluded.

## Programme acceptance test (Batman)

Fixture first: S1/S2/S3 imposed and independently verified; open verified; healthy control verified; ten-run reproducibility; detection limits documented. Then the validated battery on the real Batman (40-pin profile): success = measurements valid and repeatable, at least two of the five signatures defensibly eliminated or materially downgraded (five candidates → ≤3), remaining candidates explicit, and the recommended next physical measurement more targeted than today's broad short/open investigation. Failure (fixture can't separate imposed faults, healthy control false-positives, Batman readings irreproducible, stacks agree only via a shared wrong profile, or the next step is no more targeted than before) sends the programme back to Phase 0/C — the battery is never expanded to compensate for an invalid instrument.

## Dec 29 rollout — CLOSED scope (absorbs and supersedes the earlier banked three items)

1. 171-5703 board record corrected 42→40 pins (MPR-13932 40-pin: data 22–29, A16w 32, A15w 33 live control, A14w 34, A13w 35, GND 30, BYTE 31, Vcc 21) with correction metadata visible in the Batman case; diagrams (embedded map, exported schematic, probe-map/schematic PNGs) regenerated on the corrected layout; Adam's Dec 25 continuity anchors (pin 40 ↔ B4, pin 30 ↔ B32, pin 12 ↔ B16) and via structure folded in as continuity-verified evidence where his survey establishes it.
2. New scan walkthrough: one obvious entry from the home screen walking the vendor-app acquisition sequence in plain steps.
3. Control labelling pass: every control says what it does and what happens next.
4. Acquisition recovery inside the flow: manual-size workaround as a guided step with re-validation.
5. Acquisition failure states: failed / incomplete / successful acquisition distinguished; a hang is never presented as a cartridge verdict; electrical stages shown as unavailable with current hardware.
Explicitly excluded: profile-revision framework, interrogation schema placeholders, hardware detection, new evidence classes, new systems. Nothing from the hardware programme delays this rollout.

## Open decisions (Adam's)

1. Two-device v1 (RetroBlaster acquires, instrument interrogates) vs single-device acquisition — recommendation: two-device. Needed before Phase D approval. If overridden: the instrument must also implement acquisition/validation, materially increasing firmware and validation scope and risking recreating the vendor-app reliability problem in-house.
2. Scope purchase if Phase 0 requires it (≤ C$350 planning allowance) — after Phase 0 reports.
3. OSCR vs dedicated reader — Phase D, recommendation dedicated unless the spike proves meaningful reuse.
4. Spend ceilings per build (fixture C$150, prototype C$450) — authorized separately, before each build.
5. Implicit: abandon if Phase 0 shows no meaningful separation — recommendation: yes, stop.

## Pax's implementation notes (2026-12-25 — PROPOSALS, not spec until Adam ratifies)

1. Golden self-test cart: a Genesis-edge plug with fixed known resistor/pull networks. The instrument checks itself against it at session start; if it can't read the golden cart correctly, it refuses to authorize claims that session. Catches instrument drift/cable faults before they become false cart verdicts. A mini, fixed version of the fault fixture.
2. Breakout interposer FIRST: a passive Genesis pass-through board with every net broken out to labelled test points, usable between the RetroBlaster adapter and a cart (mechanical fit permitting) and standalone on the bench. Makes Phase 0 probing and all future manual confirmation probes dramatically easier, becomes the fixture's base and later the instrument's adapter. Useful even if the whole programme stops at Phase 0.
3. Drive through a known series resistance (e.g. 100-330 ohm) on every driven line, and measure BOTH sides of it. Two wins: a wiring mistake becomes survivable instead of destructive, and E2 upgrades from "line reached the rail / didn't" to an actual measure of how hard a line is being held (voltage divider against the known resistor) — clamp strength, not just clamp presence.
4. Per-session zero calibration for E1: the instrument shorts its own measurement path and stores the lead/contact baseline in the record, subtracting it from readings. Adam's manual Batman readings (~0.5 ohm everywhere) include lead resistance; the automated survey must not inherit that offset or every net reads half an ohm.
5. MCU candidate for Phase D: RP2040/RP2350 class — the PIO blocks give deterministic pin timing and per-pin capture cheaply (that's what makes E3's expected-vs-observed possible without a scope), and the bench already knows this family (Wii U rig). Caveat: native 3.3 V part on a 5 V cart domain, so buffering/level handling is a real design item, not a footnote.
6. Replaceable slot sub-board: the Genesis edge connector is a wear item (30-year-old carts, bent pins); the instrument's connector should be a cheap sacrificial sub-board, and E1 should sanity-check the cart's ground-path contact quality before trusting the rest of the survey.
7. Console as a third evidence source (zero hardware): the case model should accept structured console-behaviour observations (boots / black screen / lockout behaviour) as a manual evidence type — Adam already generates this evidence informally on every repair.
8. Bench measurement entry in the app (Phase 0 support, NOT Dec 29 scope): a form keyed to the probe sheet where meter readings are entered against the expected table and stored in the case with full provenance — Phase 0's Batman matrix becomes structured case data in the same format the fixture truth records will use later.
