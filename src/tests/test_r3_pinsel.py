"""Round 3 regression: pin selection net details.

The round-3 zoomed-selection harness state exposed a latent crash:
gui._select_pin iterated the map geometry's "nets" mapping as if
it were a list of dicts with a "pins" key; the real shape is a
dict of net name -> info with "pin_number". Every pin click in
the shipped GUI hit AttributeError inside the Tk callback. The
reader of that shape is now gui.pin_net_details, tested here
against the shape service.py actually produces.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cartdiag import gui


GEOMETRY = {
    "pins": [{"number": 23}, {"number": 24}],
    "nets": {
        "D4": {"pin_number": 23, "finger_label": "A28",
               "join_status": "document_derived",
               "route_statuses": ["photo_inferred"],
               "via_statuses": []},
        "D5": {"pin_number": 24, "finger_label": "A25",
               "join_status": "document_derived",
               "route_statuses": ["photo_inferred"],
               "via_statuses": []},
        "BYTE": {"pin_number": None, "finger_label": None,
                 "join_status": None, "route_statuses": [],
                 "via_statuses": []},
    },
}


def test_details_for_known_pin():
    assert gui.pin_net_details(GEOMETRY, 23) == [
        "D4 (document_derived)"]


def test_details_empty_for_unconnected_pin():
    assert gui.pin_net_details(GEOMETRY, 32) == []


def test_details_tolerate_empty_geometry():
    assert gui.pin_net_details(None, 23) == []
    assert gui.pin_net_details({}, 23) == []
    assert gui.pin_net_details({"nets": {}}, 23) == []
