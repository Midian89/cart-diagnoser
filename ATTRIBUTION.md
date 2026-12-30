# Attribution and Licensing Manifest

Every data source the Cart Diagnoser dataset uses, what was taken
from it, and whether it may be redistributed with the dataset.
**Anything not explicitly cleared below is import-only or
excluded — it does not ship.**

| Source | What we use | Redistribution status |
|---|---|---|
| RetroShock Mega Drive documentation (retroshock.bplaced.net/mdg.html) | Genesis edge-connector pinout; JEDEC 27C800-style 42-pin mask ROM pinout. Basis of the 171-5703 joins (document_derived) and the 32X connector table. | **Factual pin data, recorded as our own derived records with citation.** Pin assignments are facts; no text or artwork is copied. Cleared on that basis. |
| The Batman case file (REPAIR_PATH.md + PROBE_SHEET.md, CatAlien, 2026-12-22) | The eleven-line fault diagnosis, bench protocol, routing findings from four board photographs, the pre-registered prediction. | **Ours.** The project owner's own work product. Cleared. |
| Board photographs of 171-5703 carts (eBay listing photo + four front photos) | Board identity, ROM marking, routing derivation (photo_inferred edges). | **Photos are NOT shipped.** Only derived facts (routing structure, statuses) are recorded, with the photos cited as sources. |
| N64brew wiki — Game Pak page | N64 Game Pak 50-pin connector table (connector record, document_derived). | **Factual pin data with citation.** Only the factual pin assignments are recorded, no text copied. License re-checked 2026-12-30 ahead of the public release: the wiki's content is CC BY-SA 4.0; pin assignments are facts and the source is cited here and in the record. Cleared. |
| Gekkio — "Gameboy cartridge types" (Mooneye GB) | Game Boy 32-pin connector table (document_derived). | **Factual pin data with citation.** No text copied. License not separately confirmed; pin assignments are facts. |
| jojolebarjos/gba-cartridge (GitHub) | GBA 32-pin connector pin list (document_derived). | **Factual pin data with citation.** Only pin assignments recorded. License re-checked 2026-12-30 ahead of the public release: the repo is MIT (LICENSE.txt); pin assignments are facts and the source is cited. Cleared. |
| ConsoleArtisan — Game Boy family + cross-platform repair references | Corroboration only (GBA AD/A pin ranges; board-code grammars; the N64 "no board-code catalog" finding). | **Nothing copied.** Cited as a corroborating source in record notes. |
| AllPinouts — GameBoy cartridge page | Consulted; NOT used (its GB table conflicts with Gekkio/Pan Docs and was judged wrong on the evidence). | Not used. Recorded here so the divergence is on record. |
| Community repair knowledge (forums / repair community) | Genesis via-corrosion reports; the toothpick contact-restoration practice. Paraphrased into E1 records; no text copied. | **Paraphrased facts only, graded E1.** No posts, text, or images reproduced. |
| No-Intro DATs / libretro-database | The Genesis candidate catalogue is populated AT RUNTIME by the importer (`import-dat` / automatic population) from a user-supplied DAT file: metadata only (titles, regions, sizes, CRC32/MD5/SHA-1, serials). The DAT used for the V2 population: "Sega - Mega Drive - Genesis", version 2026.11.14, from the libretro-database `metadat/no-intro/` mirror (source recorded in the dataset as release `no-intro-genesis-2026.11.14` with the DAT's SHA-256). No ROM bytes are involved at any point. | **Import-only. The DAT file and its data are never bundled into the repository or any shipped artifact**; each installation populates its own local catalogue from a DAT the user supplies. No license is stated in the DAT or the libretro-database README, so the conservative position stands. |
| MAME software lists | NOT in the dataset. The game→board/chip pairing idea (171-5703 · MPR-xxxxx) is the join-key concept; the specific pairing in our record is independently evidenced by our own board photographs and probe sheet. | **Not redistributed.** MAME data terms were not confirmed in the prior-art scan, so no MAME data ships. |
| RetroStage RetroBlaster software/firmware | NOT included. Cart Diagnoser is a companion: the vendor app performs dumps; we analyze the files. No vendor code, binaries, or assets are used or shipped. | Excluded entirely. |
| Sega / Nintendo / Sunsoft ROM content | The reference dumps are the owner's own cartridge dumps, kept locally as test fixtures. | **NOT distributed.** ROM images are not committed to the repository and not shipped in any release. Only their SHA-256 hashes and sizes are published (in the dataset seed manifest), as facts. |

## The rule

When a new source is added: record it here first, with what was
taken and its redistribution status. If the status is not
"cleared", the data is import-only or stays out. When in doubt,
import-only.
