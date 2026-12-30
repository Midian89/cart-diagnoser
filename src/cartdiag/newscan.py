"""New Scan walkthrough + workflow stages (Dec 29 rollout, Phase A
items 2, 4 and 5).

ONE obvious entry point -- "New scan" -- walks the operator through
the vendor-app acquisition sequence in order, in plain steps. Each
step states what to do and what happens next. The manual-size
workaround lives INSIDE this flow as a guided recovery step with
re-validation of the resulting file. Electrical-interrogation stages
are shown as UNAVAILABLE with current hardware -- never as passed,
never silently omitted.

This module is data + pure helpers; the GUI renders it, the
view-model exposes it, and tests drive it headlessly.
"""

# Workflow stages for the whole product life. capability marks
# whether the stage can run with the hardware this build has.
WORKFLOW_STAGES = (
    {"id": "identify", "label": "Identify the cartridge",
     "capability": "available",
     "detail": "From the dump header, checksum and catalogue."},
    {"id": "safety_check", "label": "Safety / hardware check",
     "capability": "available",
     "detail": "Reader connected, cart seated, adapter matches."},
    {"id": "passive_survey",
     "label": "Passive electrical survey (E1)",
     "capability": "unavailable",
     "detail": "Electrical interrogation unavailable with current "
               "hardware."},
    {"id": "acquire", "label": "Acquire the dump",
     "capability": "available",
     "detail": "The vendor app performs the read (guided fallback)."},
    {"id": "analyse", "label": "Analyse the dump",
     "capability": "available",
     "detail": "Fault analysis, identification and board mapping."},
    {"id": "address_response",
     "label": "Controlled address response (E2)",
     "capability": "unavailable",
     "detail": "Electrical interrogation unavailable with current "
               "hardware."},
    {"id": "read_cycle",
     "label": "Read-cycle data observation (E3)",
     "capability": "unavailable",
     "detail": "Electrical interrogation unavailable with current "
               "hardware."},
    {"id": "reconcile", "label": "Reconcile the evidence",
     "capability": "available",
     "detail": "Dump findings only; no electrical evidence exists "
               "to reconcile yet."},
    {"id": "diagnosis", "label": "Diagnosis",
     "capability": "available",
     "detail": "A dump-level diagnosis can be complete while "
               "battery coverage stays partial."},
)

ELECTRICAL_UNAVAILABLE_TEXT = (
    "Electrical interrogation unavailable with current hardware")


def workflow_stages():
    """The workflow stage list, with unavailable electrical stages
    explicitly present (never passed, never omitted)."""
    out = []
    for s in WORKFLOW_STAGES:
        entry = dict(s)
        entry["status"] = ("unavailable" if s["capability"]
                           == "unavailable" else "available")
        entry["passed"] = False if s["capability"] == "unavailable" \
            else None
        out.append(entry)
    return out


# The vendor-app acquisition sequence, in order, in plain steps.
# Each step: what to do, and what happens next.
NEW_SCAN_STEPS = (
    {"id": "connect_reader",
     "title": "Connect the reader",
     "instruction": "Plug in the RetroBlaster Mini and pick it in "
                    "the Reader list, then use Connect reader.",
     "what_happens_next": "The program checks the reader is there. "
                          "Next: put the cartridge in the adapter."},
    {"id": "insert_cart",
     "title": "Put the cartridge in the adapter",
     "instruction": "Seat the cartridge in the matching adapter, "
                    "label side to the adapter's 'Label Side', and "
                    "make sure the contacts are clean.",
     "what_happens_next": "Nothing is read yet. Next: start the "
                          "vendor app yourself."},
    {"id": "start_vendor_app",
     "title": "Start the vendor app yourself",
     "instruction": "Open the RetroBlaster vendor app on this "
                    "computer yourself. (Remote launches render "
                    "black, so the program never starts it for you.)",
     "what_happens_next": "The program checks the vendor app is "
                          "running and its settings are right. "
                          "Next: the settings check."},
    {"id": "check_vendor_config",
     "title": "Check the vendor app settings",
     "instruction": "In the vendor app settings, forceCOM must be "
                    "on and the port name must be the reader's port. "
                    "This exact setting unblocked the 2026-12-23 "
                    "session.",
     "what_happens_next": "If the settings are wrong, the program "
                          "says so and waits -- that is an "
                          "acquisition problem, not a cartridge "
                          "verdict. Next: power-cycle the reader."},
    {"id": "power_cycle",
     "title": "Power-cycle the reader",
     "instruction": "Unplug the reader, wait a few seconds, and "
                    "plug it back in. Wait until the reader shows "
                    "up again by its device identity (not just a "
                    "COM number).",
     "what_happens_next": "Next: confirm the game family and tab "
                          "in the vendor app."},
    {"id": "confirm_family_tab",
     "title": "Confirm the family tab and adapter",
     "instruction": "In the vendor app, pick the tab that matches "
                    "the cartridge family (for example Genesis) and "
                    "confirm the adapter fitted matches it.",
     "what_happens_next": "Next: choose how the size is set -- "
                          "manual size is the guided recovery for a "
                          "cart that will not auto-dump."},
    {"id": "choose_read_mode",
     "title": "Choose the read size (manual size if the cart is "
              "known-dead)",
     "instruction": "For a known-dead cart, use a manual size: type "
                    "the true size in KB (for example 512). Auto "
                    "size only works when the cart answers normally.",
     "what_happens_next": "Next: start the dump in the vendor app. "
                          "The program watches for the output file."},
    {"id": "start_and_watch",
     "title": "Start the dump in the vendor app",
     "instruction": "Press start in the vendor app and leave it "
                    "alone. The vendor app writes its output file "
                    "only when it finishes, so no file for a while "
                    "is normal.",
     "what_happens_next": "The program watches the output. If the "
                          "vendor app hangs, that is an acquisition "
                          "failure -- never a cartridge verdict. "
                          "Next: the output is checked."},
    {"id": "validate_output",
     "title": "The output file is checked",
     "instruction": "You do not need to do anything here. The "
                    "program waits until the file stops changing, "
                    "then checks its size.",
     "what_happens_next": "A file of the right size goes on to "
                          "diagnosis. A wrong-size, empty or missing "
                          "file goes to the recovery step -- it is "
                          "not treated as a dump."},
    {"id": "manual_size_recovery",
     "title": "Recovery: retry with a manual size",
     "instruction": "If the read failed or the size was wrong: in "
                    "the vendor app, set the manual size to the "
                    "cart's true size in KB, run the dump again, "
                    "then pick the new file here so the program "
                    "can re-validate it.",
     "what_happens_next": "The program re-validates the new file "
                          "(exists, not empty, size matches the "
                          "manual size). Only a file that passes "
                          "goes on to diagnosis."},
    {"id": "diagnose",
     "title": "Diagnose the dump",
     "instruction": "Use Diagnose a dump on the validated file.",
     "what_happens_next": "You get the diagnosis, the pin map and "
                          "the next bench steps. Electrical "
                          "interrogation stages stay shown as "
                          "unavailable with current hardware -- "
                          "they are not passed."},
)


def new_scan_steps():
    return [dict(s) for s in NEW_SCAN_STEPS]


def new_scan_model():
    return {
        "entry_label": "New scan",
        "entry_hint": ("Start here for a new cartridge: this walks "
                       "you through the vendor-app read, step by "
                       "step, in order. Next: connect the reader."),
        "steps": new_scan_steps(),
        "stages": workflow_stages(),
        "electrical_note": ELECTRICAL_UNAVAILABLE_TEXT,
    }


def classify_acquisition(status, failure_reason=None):
    """Honest acquisition classification (item 5): exactly one of
    successful / incomplete / failed, and never a cartridge verdict.

    - successful: status 'complete' with a validated artifact.
    - incomplete: 'partial' (some bytes, not a complete dump).
    - failed: every other final state (failed, invalid_output,
      cancelled, waiting states that ended the attempt, ...).
    A vendor-app hang maps here as a failure with
    failure_reason 'vendor_hang' when the caller reports it.
    """
    if status == "complete":
        category = "successful"
    elif status == "partial":
        category = "incomplete"
    else:
        category = "failed"
    return {
        "category": category,
        "status": status,
        "failure_reason": failure_reason,
        "is_cartridge_verdict": False,
        "text": (
            "Acquisition %s (%s). This is an acquisition outcome, "
            "not a cartridge verdict."
            % (category, status)),
    }


def guided_manual_size_recovery(expected_size_bytes):
    """The manual-size workaround as guided steps (item 4)."""
    kb = (expected_size_bytes // 1024
          if expected_size_bytes else None)
    return {
        "expected_size_bytes": expected_size_bytes,
        "expected_size_kb": kb,
        "steps": [
            "In the vendor app, stop any dump that is still running.",
            "Set the read mode to manual size and type %s KB."
            % (kb if kb is not None else "the cart's true size in"),
            "Run the dump again and wait for the vendor app to "
            "finish (it writes the file only at the end).",
            "Pick the new output file so the program can "
            "re-validate it: it must exist, not be empty, and be "
            "exactly %s bytes."
            % (expected_size_bytes if expected_size_bytes
               else "the manual size"),
        ],
        "what_happens_next": (
            "Only a re-validated file goes on to diagnosis. A file "
            "that fails re-validation stays an acquisition failure "
            "-- not a dump, and not a cartridge verdict."),
    }


def revalidate_manual_dump(path, expected_size_bytes):
    """Re-validate a file produced by the manual-size recovery.

    Returns a classification dict: status is 'complete' only when
    the file exists, is non-empty and is exactly the expected size;
    'invalid_output' for empty/wrong-size; 'failed' for missing or
    unreadable. The artifact is complete only in the first case.
    """
    import hashlib
    import os

    from .readers import AcquisitionArtifact
    path_str = str(path)
    if not os.path.exists(path_str) or not os.path.isfile(path_str):
        return {"status": "failed", "failure_reason": "file_missing",
                "artifact": None,
                **classify_acquisition("failed", "file_missing")}
    try:
        size = os.path.getsize(path_str)
        hasher = hashlib.sha256()
        with open(path_str, "rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                hasher.update(block)
    except OSError:
        return {"status": "failed",
                "failure_reason": "file_unreadable", "artifact": None,
                **classify_acquisition("failed", "file_unreadable")}
    if size == 0:
        return {"status": "invalid_output",
                "failure_reason": "zero_byte", "artifact": None,
                **classify_acquisition("invalid_output", "zero_byte")}
    if expected_size_bytes is not None and size != expected_size_bytes:
        artifact = AcquisitionArtifact(
            path=path_str, expected_size=expected_size_bytes,
            received_size=size, received_ranges=[(0, size)],
            missing_ranges=[], termination_reason="wrong_size",
            sha256=hasher.hexdigest(), complete=False)
        return {"status": "invalid_output",
                "failure_reason": "wrong_size", "artifact": artifact,
                **classify_acquisition("invalid_output", "wrong_size")}
    artifact = AcquisitionArtifact(
        path=path_str, expected_size=expected_size_bytes or size,
        received_size=size, received_ranges=[(0, size)],
        missing_ranges=[], termination_reason="complete",
        sha256=hasher.hexdigest(), complete=True)
    return {"status": "complete", "failure_reason": None,
            "artifact": artifact,
            **classify_acquisition("complete", None)}
