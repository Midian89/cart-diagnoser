"""Board data for SEGA 171-5703 / MPR-13932.

CORRECTED 2026-12-29 (Dec 29 rollout, Phase A item 1): the ROM is a
40-pin package (JEDEC 27C400 layout), NOT the 42-pin JEDEC 27C800
layout this record originally carried. The correction is stored as
explicit metadata in PROFILE_CORRECTION below and is shown visibly
in the Batman case (report, probe sheet, schematic, GUI findings).
Pin-to-finger tables are built from the RetroShock edge pinout, the
27C400 pinout, and Adam's 2026-12-25 physical package verification
+ continuity survey (PROBE_SHEET.md, Bench truth section), which
outranks the earlier photo inference.

This module is DATA, not logic. Provenance per record is attached by the
importer as source rows. Do not edit values here without updating the
schematic generator and the probe sheet to match.
"""

# Explicit profile-correction metadata (Phase A item 1). This is a
# single recorded correction on this profile, NOT a general
# profile-revision framework.
PROFILE_CORRECTION = {
    "field": "component.pin_count / package layout",
    "previous_value": 42,
    "corrected_value": 40,
    "previous_package": "DIP-42 (JEDEC 27C800 layout)",
    "corrected_package": "DIP-40 (JEDEC 27C400 layout)",
    "reason": "physical package verification 2026-12-25",
    "date": "2026-12-25",
    "recorded_on": "2026-12-29",
    "affected_case": "Batman",
    "detail": ("Adam's own cart: chip marked SEGA MPR-13932 P20 "
               "9118WD041 on board 171-5703 is a 40-pin DIP. The "
               "42-pin expectation was a photo inference and is "
               "superseded."),
}

# Adam's 2026-12-25 continuity anchors, folded in as
# continuity-verified evidence (pin -> finger, pin->via->edge paths
# measured ~0.5 ohm). B16/B32/B4 are finger labels (face + slot).
CONTINUITY_ANCHORS = (
    {"pin": 40, "finger": "B4", "signal": "A8w",
     "resistance_ohms": "~0.5", "status": "continuity_verified",
     "note": "pin 40 <-> B4 (Adam's survey, 2026-12-25)"},
    {"pin": 30, "finger": "B32", "signal": "GND",
     "resistance_ohms": "~0.5", "status": "continuity_verified",
     "note": "pin 30 <-> B32 (Adam's survey, 2026-12-25); GND pin, "
             "matches the 40-pin layout GND = pin 30"},
    {"pin": 12, "finger": "B16", "signal": "OE",
     "resistance_ohms": "~0.5", "status": "continuity_verified",
     "note": "pin 12 <-> B16 (/CAS0) (Adam's survey, 2026-12-25); "
             "matches OE = pin 12 in the 40-pin layout"},
)
CONTINUITY_SURVEY_NOTE = (
    "Adam's 2026-12-25 survey: every pin-to-edge or pin-to-via path "
    "probed measured ~0.5 ohm (pins 22-29 and 32-39 each to a lower "
    "via ~0.5 ohm and to an upper via ~0.5-1 ohm); no measured net "
    "path is open.")


# Edge connector slots 1..32: (A-face/back signal, B-face/front signal).
# CPU signal names, per RetroShock.
SLOTS = {
    1: ('GND', 'SL1'), 2: ('Vcc', 'MRES'), 3: ('A8', 'SR1'), 4: ('A11', 'A9'),
    5: ('A7', 'A10'), 6: ('A12', 'A18'), 7: ('A6', 'A19'), 8: ('A13', 'A20'),
    9: ('A5', 'A21'), 10: ('A14', 'A22'), 11: ('A4', 'A23'), 12: ('A15', 'YS'),
    13: ('A3', 'VSYNC'), 14: ('A16', 'HSYNC'), 15: ('A2', 'EDCLK'), 16: ('A17', 'CAS0'),
    17: ('A1', 'CE0'), 18: ('GND', 'AS'), 19: ('D7', 'VCLK'), 20: ('D0', 'DTAK'),
    21: ('D8', 'CAS2'), 22: ('D6', 'D15'), 23: ('D1', 'D14'), 24: ('D9', 'D13'),
    25: ('D5', 'D12'), 26: ('D2', 'ASEL'), 27: ('D10', 'VRES'), 28: ('D4', 'LWR'),
    29: ('D3', 'UWR'), 30: ('D11', 'M3'), 31: ('Vcc', 'TIME'), 32: ('GND', 'CART'),
}

# ROM pins 1..40 (JEDEC 27C400 layout, corrected 2026-12-25).
# Address labels are WORD addresses: ROM Aj wires to CPU A(j+1).
ROM_SIG = {
    1: 'A17w', 2: 'A7w', 3: 'A6w', 4: 'A5w', 5: 'A4w', 6: 'A3w', 7: 'A2w', 8: 'A1w',
    9: 'A0w', 10: 'CE', 11: 'GND', 12: 'OE', 13: 'D0', 14: 'D8', 15: 'D1',
    16: 'D9', 17: 'D2', 18: 'D10', 19: 'D3', 20: 'D11', 21: 'Vcc', 22: 'D4',
    23: 'D12', 24: 'D5', 25: 'D13', 26: 'D6', 27: 'D14', 28: 'D7', 29: 'D15',
    30: 'GND', 31: 'BYTE', 32: 'A16w', 33: 'A15w', 34: 'A14w', 35: 'A13w',
    36: 'A12w', 37: 'A11w', 38: 'A10w', 39: 'A9w', 40: 'A8w',
}

# pin -> (slot, face 'A'=back / 'B'=front, signal at that finger).
# Every pin of the 40-pin package lands on a finger (no NC pin).
# Pin 31 (BYTE) is tied to the GND pour for 16-bit word mode, as in
# the previous record (its join entry is the GND* pour entry).
JOIN = {
    1: (6, 'B', 'A18'), 2: (3, 'A', 'A8'), 3: (5, 'A', 'A7'), 4: (7, 'A', 'A6'),
    5: (9, 'A', 'A5'), 6: (11, 'A', 'A4'), 7: (13, 'A', 'A3'), 8: (15, 'A', 'A2'),
    9: (17, 'A', 'A1'), 10: (17, 'B', 'CE0'), 11: (1, 'A', 'GND'),
    12: (16, 'B', 'CAS0'), 13: (20, 'A', 'D0'), 14: (21, 'A', 'D8'),
    15: (23, 'A', 'D1'), 16: (24, 'A', 'D9'), 17: (26, 'A', 'D2'),
    18: (27, 'A', 'D10'), 19: (29, 'A', 'D3'), 20: (30, 'A', 'D11'),
    21: (2, 'A', 'Vcc'), 22: (28, 'A', 'D4'), 23: (25, 'B', 'D12'),
    24: (25, 'A', 'D5'), 25: (24, 'B', 'D13'), 26: (22, 'A', 'D6'),
    27: (23, 'B', 'D14'), 28: (19, 'A', 'D7'), 29: (22, 'B', 'D15'),
    30: (1, 'A', 'GND'), 31: (1, 'A', 'GND*'), 32: (16, 'A', 'A17'),
    33: (14, 'A', 'A16'), 34: (12, 'A', 'A15'), 35: (10, 'A', 'A14'),
    36: (8, 'A', 'A13'), 37: (6, 'A', 'A12'), 38: (4, 'A', 'A11'),
    39: (5, 'B', 'A10'), 40: (4, 'B', 'A9'),
}

# DIP geometry from the schematic drawing: pins 1-20 form the bottom row
# (left to right), pins 21-40 the top row (pin 40 at the left end, pin 21
# at the right end). Position is the 1-based index from the left end of
# the row, matching how the pins are counted on the drawn map.
def pin_side(pin_number):
    return 'bottom' if pin_number <= 20 else 'top'


def pin_position(pin_number):
    if pin_number <= 20:
        return pin_number
    return 40 - pin_number + 1


def pin_kind(signal_name):
    if signal_name.startswith('D') and signal_name[1:].isdigit():
        return 'data'
    if signal_name.startswith('A') and signal_name.endswith('w'):
        return 'address'
    if signal_name in ('Vcc', 'GND'):
        return 'power'
    if signal_name in ('CE', 'OE'):
        return 'control'
    if signal_name == 'BYTE':
        return 'mode'
    if signal_name == 'NC':
        return 'nc'
    return 'other'


def signal_domain(signal_name):
    kind = pin_kind(signal_name)
    if kind in ('data', 'address', 'power', 'control'):
        return kind
    return 'other'


# The seven dead nets whose routes run straight on the solder side from
# the pin barrel to an A-face finger (probe sheet routing table,
# photo-derived). Signal names are the ROM-side (pin) names.
STRAIGHT_ROUTE_PINS = (22, 24, 26, 28, 32, 34, 35)  # D4 D5 D6 D7 A16w A14w A13w

# The four dead nets that must cross back to the front face through one
# via each on the back run (their fingers B22-B25 are front-face). Via
# locations are NOT known; they are beeped out at the bench.
VIA_ROUTE_PINS = (23, 25, 27, 29)  # D12 D13 D14 D15
