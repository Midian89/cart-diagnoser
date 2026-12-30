"""Rig identity (schema v2).

A rig is the concrete acquisition setup that produced a read: machine
+ reader (+ session where that matters). Control reads carry the rig
that produced them; the adapter-hypothesis discount compares the
control's rig against the rig that produced the diagnosis target.
A control read from a different rig is labelled cross-rig and does
NOT discount -- a clean read on another machine says nothing about
this reader/adapter chain.

The rig id is an opaque string. The default derives from the local
machine hostname; CARTDIAG_RIG_ID overrides it (the seed data records
the historical session rig for the 2026-12-22 laptop reads).
"""

import os
import socket

# The rig that produced the seeded reference reads (Batman target and
# Sonic 2 control, both dumped 2026-12-22 in one session on the
# owner's laptop through the RetroBlaster Mini). Recorded on those
# acquisition rows at seed time so their control relationship keeps
# its same-rig meaning under the v2 rules.
SEED_SESSION_RIG = "adam-laptop/retroblaster-mini/2026-12-22"


def current_rig_id(reader="retroblaster-mini"):
    """This machine's rig id for new acquisitions."""
    override = os.environ.get("CARTDIAG_RIG_ID")
    if override:
        return override
    return f"{socket.gethostname()}/{reader}"
