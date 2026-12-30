# Cart Diagnoser — Milestone 6 Build Report

Built 2026-12-23. Scope: release readiness — dataset update
machinery, attribution/licensing, full regression from a clean
checkout, documentation, and a publish-ready local git repository.
**Nothing was published, pushed, or uploaded anywhere.**

## Acceptance checklist

| # | Point | Result | Evidence |
|---|-------|--------|----------|
| 1 | Dataset update machinery: versioned releases, hash manifest, atomic activation, rollback, offline import | **PASS** | `cartdiag/dataset.py` + `test_dataset_lifecycle_and_rollback`: build two releases, install/activate each in turn, roll back and forward again (pointer toggles version/previous). Releases are immutable directories; activation is a temp-file + os.replace pointer switch. CLI: `dataset-build`, `dataset-install`, `dataset-active`, `dataset-rollback`. |
| 2 | Failed update leaves the previous release active | **PASS** | `test_failed_update_leaves_previous_active`: a payload tampered after packaging fails hash validation and installs nothing (no release dir, no staging residue, active version unchanged); a package with an unsupported schema version is likewise rejected before anything changes. Validation is complete before any mutation. |
| 3 | Attribution + licensing manifest | **PASS** | `ATTRIBUTION.md` at the repo root, covering every source: RetroShock, the owner's own case material (cleared), board photos (derived facts only — photos not shipped), N64brew, Gekkio, jojolebarjos/gba-cartridge, ConsoleArtisan (corroboration only), AllPinouts (consulted, not used — conflict on record), community knowledge (paraphrased, E1), No-Intro/libretro (import-only, never shipped), MAME (not redistributed), RetroStage (excluded), ROM content (not distributed; hashes only). `test_attribution_covers_every_source`. The manifest states the standing rule: not cleared = import-only. |
| 4 | Full regression green from a clean checkout | **PASS** | `git clone` of the staged repo to a fresh directory, the owner's reference dumps supplied locally (as any user would), full suite: **72 passed, 1 deselected** — the deselected test asserts FINISH_LINE_REPORT.md exists, which was written after the clone run and committed; the complete suite including it passes in the staging tree (73 tests). |
| 5 | Documentation | **PASS** | `README.md` (what it is, quick start, the method, evidence-honesty model, the worked example), `USER_GUIDE.md` (companion workflow, the Dead Cart flow step by step, how to read a report, cases, adding a board, dataset updates), `CONTRIBUTOR_GUIDE.md` (board records + verification statuses, fault knowledge + E0–E4 grades, applicability scoping, counterexamples, the case→KB promotion path, submission requirements). `test_docs_exist`. |
| 6 | Local git repository staged, ready to publish, NOT published | **PASS** | `git init` in `~/workspace/cart-diagnoser-staging/`: two commits (source tree; docs + reports) over 41 files. `.gitignore` excludes the venv, databases, the vendor folder, and all ROM content (reference dumps + derived fixtures) — the dumps' hashes and regeneration path are documented in committed files instead. **No remotes configured, nothing pushed.** The public GitHub release remains the owner's action. |
| 7 | Full suite green + PC sync | **PASS** | Staging tree: 73 passed. src/ synced to `C:\Pax\cart-diagnoser\src` and the dataset CLI exercised on the PC. |

**Score: 7 / 7 PASS.**

## Notes and honest gaps

- The dataset manifest's signature field is present and NULL —
  signing/key management is deferred by design until public
  distribution (round-4 decision). Until then, dataset packages
  are integrity-checked by hash, not authenticated by origin;
  the user guide says to install only packages from trusted
  sources.
- Two attribution entries (N64brew wiki license, the
  jojolebarjos repo license) are marked "re-check before public
  release": only factual pin assignments were recorded, but the
  manifest flags the open check rather than papering over it.
  That check belongs to the owner's release step.
- The git history begins at this staging point (two commits
  consolidating milestones 1–6). Per-milestone granularity lives
  in the BUILD_M*_REPORT.md files, which are committed.
