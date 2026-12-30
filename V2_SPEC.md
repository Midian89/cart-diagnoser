# Cart Diagnoser V2 — frozen spec (Pax synthesis of the GPT consult, 2026-12-23)

Authoritative for the V2 build. Source: the three-round consult in the
"Diagnostic Design Critique" ChatGPT thread (2026-12-23 evening), Round 3
is the resolution of record where rounds differ. Adam's mandates: all-in-one
program (native reading is the destination), no feature cuts (scope slips
in time to named later milestones instead), finish-line execution.

## Product definition

One offline-first Windows application, single portable exe, that reads the
RetroBlaster Mini itself, diagnoses the dump, resolves the applicable board
from evidence, and presents the evolving diagnosis in a single skinned
window with an embedded live map and genuine progress. The vendor
RetroBlaster app is a temporary acquisition adapter behind the reader
interface — never an architectural dependency, never labelled "V2
complete" on its own.

## Load-bearing (never slip)

1. Native Mini reader behind the CartridgeReader interface (protocol
   track; see M2.1 gates). Partial-byte preservation from native reads.
2. Board applicability resolver + machine-enforced claim authorization
   (the Red Zone fix).
3. No-Intro catalogue import (populated, metadata only) + partial-ID
   candidate ranking.
4. BuyBot-inspired skin, single main window, embedded live map with the
   placeholder -> established refinement flow.
5. Diagnosis progress events with real units; native acquisition progress
   as bytes received / expected size.
6. PyInstaller single-file exe (target <= 60 MB, review > 60 MB, hard
   ceiling 100 MB), clean-profile offline test, dataset hash manifests.

Slip order if time runs long (in this order): other Genesis boards
(-> M3.2), full 171-5703 route verification (-> M3.1), other platforms'
partial records breadth (-> M3.3), extended partial-dump analysis
(-> M4.1), secondary GUI polish (-> M4.2). Skin, map, native reader, ID,
applicability never slip.

## Architecture contracts

### CartridgeReader (acquisition boundary)

```
CartridgeReader (Protocol):
  enumerate_devices() -> list[ReaderDevice]
  connect(device) -> ReaderSession
  configure(request) -> ReadConfiguration
  read(request) -> AcquisitionStream   (events + byte chunks)
  cancel(); disconnect()
Events: DeviceConnected | ReadConfigured | ReadStarted | BytesReceived |
        ReadProgress | ReadCompleted | ReadWarning | ReadFailed |
        ReadCancelled
Implementations: NativeRetroBlasterReader; VendorAppFallbackReader.
```

- Bytes stream into a temp artifact, hashed incrementally, committed
  atomically on validated completion.
- Partial artifacts are first-class: expected length, received ranges,
  missing ranges, termination reason, partial-artifact hash. Never
  padded, never presented as complete.
- Architecture test: the app must build and run with the fallback package
  REMOVED (native-only) and with a fake reader. GUI/engine/case code may
  not import the fallback implementation directly.

### Vendor fallback behaviour (interim)

- Guided sequence: select reader -> vendor-app session check (must be the
  operator's interactive session; the app says so plainly when it is not)
  -> config check (forceCOM / comName vs selected port) -> reader
  power-cycle step (waits for device disappearance + reappearance by
  identity, not COM number) -> family/adapter + vendor tab confirmation
  -> read mode (manual size is the DEFAULT for known-dead carts; auto
  requires explicit override) -> start + monitor -> validate (file stable
  >= 5 s, expected size match; wrong size = invalid artifact, not a dump).
- Wedge monitor, 1 s sampling of: target file size/growth, vendor process
  CPU (psutil-style rolling 30 s average; supporting evidence only),
  port occupancy, elapsed time. Corrected ladder (calibrated against a
  measured good-read baseline — 5 successful reads per size class on the
  rig; until that baseline exists the points are labelled uncalibrated):
  - 60 s, no completed file: status only ("read in progress"), NOT a
    warning — the vendor app writes only at completion, so no growth is
    expected on healthy reads.
  - 180 s: "long read" status.
  - 300 s + port occupied: recommend operator review.
  - 600 s + 0-byte target + port occupied: "matches the prolonged
    no-output pattern observed on dead cartridges; recommended recovery:
    stop, power-cycle reader, retry manual size."
  - Never auto-kills the vendor process or power-cycles the reader.
- Fallback UI progress is honest-indeterminate (state + elapsed + output
  size); a determinate bar appears only for file validation/hashing.
  No fabricated percentages for the opaque vendor read.

### Board applicability (schema v2 + G9)

New tables: `case_board_applicability` (append-only decisions:
applicability_id, case_id, board_model_id?, board_revision_id?, state,
established_scope, confidence (assessment only), evidence_record_ids,
contradiction_record_ids, resolver_version, created_at, supersedes_id)
and `claim_authorization` (authorization_id, case_id, claim_id,
applicability_id, required_scope, authorized, reason_code, created_at).
Rename the existing KB scope table to `knowledge_applicability`.
`case_record.current_board_applicability_id` points at the latest
decision. States: unassigned | family_candidate | board_model_candidate |
revision_candidate | established | ambiguous | rejected.

Types (the enforcement is in the types, not in caller discipline):

```
BoardContext = UnresolvedBoardContext(family, applicability_id, reason)
             | AuthorizedBoardContext(scope, board_model_id,
                                      board_revision_id?, graph_snapshot,
                                      applicability_id)
```

- UnresolvedBoardContext has NO graph attribute. diagnose_physical_topology
  dispatches on the type; unresolved -> status board_unresolved, zero pin
  claims, zero route claims, zero clusters.
- The diagnose path NEVER loads a board by platform name. Library lookup
  requires an explicit board identity from the resolver.
- ApplicabilityAssessment (state + confidence + evidence ids) is a
  different type from AuthorizedBoardScope; only an evidence rule converts
  assessment -> scope. The authorization service accepts
  AuthorizedBoardScope only — confidence can never authorize.
- The claim authorization service (not report, not GUI) writes one
  authorization row per candidate claim. Output surfaces receive only
  authorized claims + explicit rejections. A board-derived claim with no
  authorization row is not renderable: dev/test raises
  UnauthorizedClaimError; production suppresses + logs + renders an
  unresolved-evidence note.
- Control reads carry rig identity (machine + reader + session rig id).
  A control from a different rig is labelled as such and does NOT apply
  the adapter-hypothesis discount.

Negative regression (release gate):
`test_red_zone_unresolved_board_emits_zero_pin_claims` — Red Zone fixture,
Genesis family known, no board evidence, 171-5703 present in dataset.
Asserts across ALL FIVE surfaces (engine physical diagnosis, report,
probe sheet, schematic export, main-map view model): applicability
unassigned, context is UnresolvedBoardContext, pin/route claims empty,
clusters empty, no board_specific claim authorized, and "171-5703" never
appears as the case's board identity (candidate/exclusion mentions in a
candidate list are a different structured field).

### Partial-dump diagnosis rules

Per-stage gating (engine enforces, report states what was withheld):
artifact/hash on received bytes (labelled partial); header parse only if
the full header range is present; bit activity on received ranges with
sample sizes reported; stuck/biased bits need the calibrated minimum
sample, else provisional; aliasing only over sufficiently covered address
regions (no exhaustive-mask claim without full address-space coverage);
checksum withheld unless all required bytes present; exact ID withheld
unless the comparison is valid for the acquired range; partial-ID ranking
allowed on surviving evidence, candidates provisional; board applicability
runs independently (never from a partial dump alone); pin mapping only
after authorized board scope. Partial reports open with a PARTIAL
ACQUISITION banner: received/expected bytes, missing ranges, and the
withheld analyses listed.

### Identification

- Populate the Genesis candidate catalogue via the existing No-Intro DAT
  importer from the libretro-database DAT mirror (metadata only: title,
  region, revision, size, CRC32/MD5/SHA-1, header checksum where present;
  DAT source + version recorded in the dataset). No ROM bytes anywhere in
  the dataset. MAME board data: research lead only, never redistributed.
- Partial-ID: score candidates on surviving header fragments (title bytes
  under the case's dead-bit mask), size, checksum fragments; return a
  ranked candidate list with the evidence used/missing per candidate;
  never a single claimed identity below the high-confidence gate.
  Acceptance: Red Zone's dump, masked as observed, ranks Red Zone at or
  near the top of the Genesis candidate list.
- The operator's own verified dumps may be indexed locally as references
  (private, never redistributed).

### GUI (single window; the map is the interface to the evidence)

- Tkinter + ttk custom theme + Canvas map (PySide6 pivot only if the
  prototype fails the acceptance checks below and Adam judges it so at
  first look — record the decision; do not silently switch).
- Layout: left case/acquisition panel; centre embedded live map (Canvas,
  zoom/pan, selectable elements); right findings/diagnosis panel; bottom
  progress + status bar. No separate schematic window in normal operation.
- Theme (BuyBot spirit, dark): background #1a1a1a, panel #2d2d2d, text
  #e0e0e0, fault #ff4444, inferred #ffaa00, confirmed #44ff44, unresolved
  #888888. Status colours carry the evidence semantics everywhere.
- Map state machine (single explicit state, driven by applicability +
  acquisition state): no_cartridge | reader_connected | family_detected
  (generic family placeholder ONLY: edge-connector outline + blank board
  rectangle labelled e.g. "GENESIS — BOARD PENDING"; no ROM package, pin
  numbers, routes or clusters) | dump_available (placeholder + dump health
  + logical signal faults in the findings panel, NOT on pins) |
  identification_candidates (candidates in side panel; map unchanged) |
  board_model_candidate / revision_candidate (names + evidence in side
  panel; candidate geometry NEVER in the live map; candidate pinouts only
  in a separate evidence-review view) | board_model_established
  (model-level geometry only where the graph is valid model-wide) |
  board_revision_established (exact geometry + authorized pin/finger map;
  unverified routes visually distinct) | physical_diagnosis_complete |
  case_closed.
- Diagnosis pipeline stages publish progress with real units:
  file validation (bytes hashed/total), header parsing, bit activity
  (bytes examined), aliasing (masks evaluated), image integrity (checks),
  identification (candidates compared), board applicability (candidates
  evaluated), physical mapping (joins resolved/eligible), claim
  authorization (claims evaluated), report/case persistence (artifacts).
  No invented denominators; a stage without a meaningful total shows a
  named stage + indeterminate activity. Engine runs in a worker thread;
  UI stays responsive.
- GUI module boundary: the GUI package may not import board repositories,
  board graph modules, or raw dataset connections. It receives view
  models from the application service. Enforced by tests:
  test_gui_cannot_import_board_repositories,
  test_map_renderer_requires_authorized_map_view_model,
  test_no_platform_to_board_revision_implicit_lookup.
- Prototype acceptance (Adam judges visual quality vs BuyBot; Pax judges
  function/DPI): skinned main window with no default-looking widgets;
  embedded map with zoom/pan + live state changes; placeholder/refinement
  states render without candidate leakage; findings panel readable;
  legible/usable at 100/150/200% DPI.

### Golden fixtures (frozen)

| Fixture | Expected |
|---|---|
| BatmanSG.md (524,288 B) | D4-D7 + D12-D15 constant 0; A14/A15/A17 alias; ROM alive; header checksum invalid under mask; board 171-5703 established only via its case evidence |
| RedZone.md (2,097,152 B) | D8-D15 constant 0; A9/A10/A18/A19/A20 alias; 65,536 unique bytes; checksum invalid as consequence; board UNRESOLVED (zero pin claims) until its own board evidence exists |
| Sonic2SG.md | clean control, checksum valid |

Both real dumps run through: engine, identification, applicability,
authorization, map view model, report, probe sheet, schematic export,
case save/reopen.

## Milestones

- **M2.1 Protocol feasibility (HARDWARE TRACK — Pax + Adam at the PC).**
  Passive USB capture (USBPcap + Wireshark; USBTreeView for descriptors)
  on the diagnosis rig; vendor app in Adam's interactive session. First
  capture: known-good Genesis manual-size read with a vendor dump on file
  for byte comparison (capture with and without the capture driver once,
  to prove capture transparency). Then Batman manual, Red Zone manual,
  one auto-hang reproduction each if safe, one other family/adapter.
  Gate A (after first capture sessions): framing + data path identified
  and payload reconstructable -> proceed. Gate B (prototype deadline):
  no byte-identical native read -> pivot to direct USB endpoint access
  (libusb); firmware-level route only with Adam's explicit approval.
  GPT planning envelope: 13-23 engineer-days + 3 contingency (an agent
  build compresses calendar time; the GATES, not the days, bind).
- **M2.2 Native reader prototype** (after M2.1 Gate A): enumerate, open,
  init, configure Genesis adapter, read Sonic-class good cart, stream to
  artifact, hash/length byte-identical to the vendor dump, clean
  disconnect, no vendor process involved.
- **M2.3 Acquisition hardening**: the consult's test table (good read,
  Batman manual, Red Zone manual, unplug mid-read -> partial preserved,
  timeout, wrong size, duplicate/missing blocks, cancel, reconnect, no
  response, repeated reads). Dead-cart completeness is required, not
  just good-cart.
- **M2.4 Applicability + identification + evidence safety** (parallel
  with M2.2/M2.3): schema v2 migration, resolver, authorization service,
  rig-tagged controls, catalogue population, partial-ID ranking, the
  five-surface Red Zone negative test, 171-5703 record integrity (42
  joins, 7 routes at their true grades, 4 vias still unresolved).
- **M2.5 GUI rebuild** (starts immediately, against the reader interface
  with the fallback + a fake reader): theme, single window, map state
  machine, acquisition panel (guided flow + wedge monitor), diagnosis
  progress, architecture-boundary tests.
- **M2.6 Portable release**: PyInstaller one-file with pySerial bundled;
  size gates; clean-profile offline run on the PC (fresh data dir, no
  Python, no network): launch, load dataset, enumerate Mini, diagnose
  both golden fixtures, reopen cases; full suite green (76 V1 tests +
  all V2 tests); fallback-removal build test.

## V2 does NOT do (schedule boundaries, not cuts)

Other reader hardware; full routing for every Genesis board; complete
N64/GB/GBC/GBA/32X boards (partial records + family placeholders remain);
ROM image redistribution; MAME board-data redistribution; community
portal / automated review (manual file-based contribution stays);
dataset signing (hash manifests ship; signature field stays reserved);
public release automation; a schematic editor; automatic board ID from
ROM title alone (prohibited — evidence constraint); automatic power-cycle
or destructive recovery (operator decides, always).
