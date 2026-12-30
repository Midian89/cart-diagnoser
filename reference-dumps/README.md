# Reference dumps — NOT distributed

These are the owner's own cartridge dumps, used as local test
fixtures and identification references. They are **not** committed
to version control (see `.gitignore`) and must not be redistributed
with the project — they are commercial ROM content.

To use the test suite or reproduce the golden diagnoses, supply
your own dumps of the same cartridges with these identities:

| File | Size | SHA-256 | Role |
|---|---|---|---|
| BatmanSG.md | 524,288 | 11d87bf6050127d5af10c4e11d4c5d72016d81af2405a2f48c135eafdbb01683 | Diagnosis target (Batman, Sunsoft, Genesis — the faulty cart) |
| Sonic2SG.md | 1,048,576 | 193bc4064ce0daf27ea9e908ed246d87ec576cc294833badebb590b6ad8e8f6b | Bit-perfect control (Sonic the Hedgehog 2) |
| MysteryGame.z64 | 8,388,608 | 68a16a82f7f404ea39540d6e23797cac4144494d1761c4a7701fb55571bb782e | Reference fixture (Hexen, N64) |

The synthetic corpus in `fixtures/` is likewise derived from the
control dump and is not distributed; regenerate it from your own
Sonic 2 dump with `cartdiag.corpus`.
