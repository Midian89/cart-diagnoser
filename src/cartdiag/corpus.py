"""Synthetic fault corpus generator (Milestone 2).

Every fixture is derived deterministically from the clean Sonic 2
control image (or from hash-built synthetic content where that is
cleaner), and every fixture records its ground truth: what was done to
the image, in engine terms. Tests assert the engine DERIVES the ground
truth back out of the mutated bytes -- nothing in the engine knows
these fixtures exist.

Word-bit convention matches engine.word_bit_stats: the image is
big-endian 16-bit words; D0-D7 live in the low (odd-offset) byte,
D8-D15 in the high (even-offset) byte.
"""

import hashlib
import json
from pathlib import Path


def _set_word_bit(data, bit, value):
    """Return a copy of data with word data bit `bit` forced to value."""
    out = bytearray(data)
    byte_index_parity = 1 if bit < 8 else 0  # low byte is at odd offsets
    mask = 1 << (bit % 8)
    for i in range(byte_index_parity, len(out) - 1, 2):
        if value:
            out[i] |= mask
        else:
            out[i] &= ~mask & 0xFF
    return bytes(out)


def _hash_block(nbytes, seed=b"cartdiag-corpus"):
    out = bytearray()
    counter = 0
    while len(out) < nbytes:
        out += hashlib.sha256(
            seed + counter.to_bytes(4, "big")).digest()
        counter += 1
    return bytes(out[:nbytes])


# ------------------------------------------------------------------ fixtures
# Each factory takes the clean Sonic 2 bytes and returns
# (image_bytes, ground_truth_dict).

def fx_stuck0_single(sonic):
    img = _set_word_bit(sonic, 3, 0)
    return img, {"constant_zero_data_bits": ["D3"],
                 "constant_one_data_bits": []}


def fx_stuck1_single(sonic):
    img = _set_word_bit(sonic, 10, 1)
    return img, {"constant_zero_data_bits": [],
                 "constant_one_data_bits": ["D10"]}


def fx_masked_nibble(sonic):
    img = bytes(b & 0x0F for b in sonic)
    return img, {"constant_zero_data_bits": [
                     "D4", "D5", "D6", "D7", "D12", "D13", "D14", "D15"],
                 "constant_zero_byte_bits": [4, 5, 6, 7]}


def fx_multiple_data(sonic):
    img = _set_word_bit(sonic, 1, 0)
    img = _set_word_bit(img, 6, 0)
    img = _set_word_bit(img, 14, 1)
    return img, {"constant_zero_data_bits": ["D1", "D6"],
                 "constant_one_data_bits": ["D14"]}


def fx_alias_single(sonic):
    img = sonic[:524288] * 2
    return img, {"alias_bits": [19], "size": 1048576}


def fx_alias_combined(sonic):
    img = sonic[:131072] * 8
    return img, {"alias_bits": [17, 18, 19], "size": 1048576}


def fx_biased_bit(sonic):
    """D6 alive but rare: cleared everywhere, then set in every 128th
    word. Minority proportion 1/128 ~= 0.0078, transitions present.
    Ground truth: strongly biased, NEVER exactly stuck."""
    img = bytearray(_set_word_bit(sonic, 6, 0))
    words = len(img) // 2
    set_words = 0
    for w in range(0, words, 128):
        img[w * 2 + 1] |= 0x40  # D6 = low byte bit 6
        set_words += 1
    return bytes(img), {
        "bit": "D6",
        "expected_class": "strongly_biased",
        "minority_proportion": set_words / words,
        "set_words": set_words,
        "total_words": words,
    }


def fx_data_plus_address(sonic):
    base = _set_word_bit(sonic[:262144], 5, 0)
    img = base * 4
    return img, {"constant_zero_data_bits": ["D5"],
                 "alias_bits": [18, 19], "size": 1048576}


def fx_repeated_legit(sonic):
    """Legitimate periodic content, NO fault injected. The engine must
    report the aliasing as an observation only -- periodic data is a
    property of this image, not evidence of a confirmed fault."""
    block = _hash_block(16384)
    img = block * 4
    return img, {"alias_bits": [14, 15], "size": 65536,
                 "fault_injected": False}


def fx_corrupted_header(sonic):
    img = bytearray(sonic)
    for i in range(0x100, 0x200):
        img[i] ^= 0xFF
    return bytes(img), {"header_range": [0x100, 0x200],
                        "body_intact_from": 0x200,
                        "identifies_as": "Sonic the Hedgehog 2"}


def fx_truncated(sonic):
    img = sonic[:700000]
    return img, {"size": 700000, "size_power_of_two": False}


def fx_zero_padded(sonic):
    img = sonic + b"\x00" * (1572864 - len(sonic))
    return img, {"size": 1572864, "size_power_of_two": False,
                 "constant_zero_data_bits": [],
                 "constant_one_data_bits": []}


def fx_intermittent_pair(sonic):
    """Two reads of the same cart differing in exactly 37 bytes."""
    img = bytearray(sonic)
    offsets = [1000 + i * 25000 for i in range(37)]
    for off in offsets:
        img[off] ^= 0x01
    return bytes(img), {"differing_bytes": 37,
                        "differing_offsets": offsets,
                        "base_is_clean": True}


def fx_partial_alias(sonic):
    """Mostly periodic image with one 4 KiB region overwritten:
    exact invariance fails, but block pairs mostly match -- the
    partial-aliasing category. Mismatches cluster at the overwrite."""
    block = _hash_block(65536, seed=b"cartdiag-partial")
    img = bytearray(block * 8)  # 512 KiB
    img[0x20000:0x21000] = _hash_block(4096, seed=b"cartdiag-overwrite")
    return bytes(img), {
        "size": 524288,
        "exact_alias_bits": [],
        "partial_bits_include": [16, 17],
        "mismatch_cluster_start": 0x20000,
    }


def fx_regional_variant(sonic):
    """A 'regional variant' of Sonic 2: differs only in bits 4-5 of
    300 bytes in one region. Under a high-nibble dead mask it is
    indistinguishable from Sonic 2 on surviving bits -- the honest
    matcher outcome is multiple candidates."""
    img = bytearray(sonic)
    region = range(0x40000, 0x40000 + 300)
    for i in region:
        img[i] ^= 0x30
    return bytes(img), {
        "differs_from_base_in_bits": [4, 5],
        "differing_bytes": 300,
        "region": [0x40000, 0x40000 + 300],
    }


FACTORIES = {
    "stuck0_single": fx_stuck0_single,
    "stuck1_single": fx_stuck1_single,
    "masked_nibble": fx_masked_nibble,
    "multiple_data_faults": fx_multiple_data,
    "alias_single": fx_alias_single,
    "alias_combined": fx_alias_combined,
    "biased_bit": fx_biased_bit,
    "data_plus_address": fx_data_plus_address,
    "repeated_legit": fx_repeated_legit,
    "corrupted_header": fx_corrupted_header,
    "truncated": fx_truncated,
    "zero_padded": fx_zero_padded,
    "intermittent_b": fx_intermittent_pair,
    "partial_alias": fx_partial_alias,
    "regional_variant": fx_regional_variant,
}


def generate(sonic_bytes):
    """Build every fixture in memory. Returns {name: (bytes, truth)}."""
    return {name: factory(sonic_bytes)
            for name, factory in FACTORIES.items()}


def write_fixtures(out_dir, sonic_bytes):
    """Write fixture files + a ground-truth manifest to out_dir."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = {"base": "Sonic2SG.md (clean control image)",
                "fixtures": {}}
    for name, (img, truth) in generate(sonic_bytes).items():
        fname = f"{name}.bin"
        (out_dir / fname).write_bytes(img)
        manifest["fixtures"][name] = {
            "file": fname,
            "size_bytes": len(img),
            "sha256": hashlib.sha256(img).hexdigest(),
            "ground_truth": truth,
        }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n")
    return manifest
