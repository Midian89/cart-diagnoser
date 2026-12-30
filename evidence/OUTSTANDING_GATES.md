# Cart Diagnoser — Still-open items after Round 3

These were explicitly out of scope for the three stress-test
rounds and remain open. Nothing here is claimed by the round-3
release.

1. **Native reader** — the all-in-one destination (the program
   reading the cartridge itself over USB) is not built. It needs
   one staged capture session at the PC with the owner present
   (USBPcap/Wireshark passive captures of known reads), then the
   Gate A framing check. Until then the build ships the vendor
   app as a clearly labelled guided fallback, and the UI states
   plainly that native reading is not yet available.
2. **Wedge calibration** — the fallback's stall thresholds
   (60 s status / 180 s long-read / 300 s review / 600 s
   dead-cart pattern) remain labelled UNCALIBRATED until a
   baseline of at least 5 timed reads per size class exists.
   Nothing auto-cancels on them.
3. **Vendor-app human walkthrough** — a person-driven end-to-end
   pass of the guided fallback with the real vendor app and a
   real cartridge has not been run as a formal gate (the
   fallback's behaviour is covered by fixtures and the state
   machine tests).
4. **Batman via verification** — the four D12–D15 nets cross the
   board through via locations that are unverified; confirming
   them needs the bench session (continuity/resistance work on
   the physical cartridge). The app names all four as unknowns
   and claims no location for them.
5. **Red Zone board identification** — no board record exists
   for this cartridge. Identifying it (silkscreen model number +
   ROM part marking + board photos, recorded on the case) is the
   report's first next step; only then can a pin map, probe
   sheet and physical diagnosis exist for it.
6. **Physical repair confirmation** — no repair has been
   performed or confirmed for either cartridge; every diagnosis
   in this release is dump-evidence only, and the app says so.
7. **PySide6** — the GUI remains tkinter by design; a PySide6
   port was not attempted in any round.
