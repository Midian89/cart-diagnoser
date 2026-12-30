"""Control labelling (Dec 29 rollout, Phase A item 3).

Every control in the window has an entry here: a plain label, what
it does, and what happens next. The GUI builds its buttons from
these labels and attaches the does/next text as tooltips and hint
text, so no control is a mystery. Tests assert every GUI control id
is covered.
"""

CONTROL_LABELS = {
    "new_scan": {
        "label": "New scan",
        "does": "Starts a new cartridge scan from the beginning.",
        "next": "It walks you through the vendor-app read, step "
                "by step, starting with connecting the reader."},
    "diagnose_dump": {
        "label": "Diagnose a dump",
        "does": "Opens a ROM dump file you already have.",
        "next": "The file is validated, preserved, diagnosed, "
                "mapped and saved as a case in one action."},
    "reader_select": {
        "label": "Reader",
        "does": "Chooses which reader the program talks to.",
        "next": "Use Connect reader after choosing."},
    "connect_reader": {
        "label": "Connect reader",
        "does": "Connects to the first device of the chosen reader.",
        "next": "If it connects, pick the cartridge family next. "
                "If no device is found, check the USB connection "
                "and try again."},
    "family_select": {
        "label": "Family",
        "does": "Tells the program which cartridge family to "
                "expect.",
        "next": "The map shows that family's placeholder until a "
                "dump establishes the exact board."},
    "known_dead": {
        "label": "Known-dead cart (manual size default)",
        "does": "Marks the cart as known-dead, so a manual read "
                "size is the default instead of auto size.",
        "next": "In the vendor app, type the cart's true size "
                "when you start the dump."},
    "watch_folder": {
        "label": "Watch folder (vendor dumps)",
        "does": "The folder the program watches for new vendor "
                "dump files.",
        "next": "Use Watch / stop watching to start or stop "
                "watching it."},
    "watch_toggle": {
        "label": "Watch / stop watching",
        "does": "Starts or stops watching the watch folder for "
                "new dumps.",
        "next": "New dump files that appear are listed under "
                "Dumps seen; pick one to diagnose it."},
    "open_dump": {
        "label": "Open a dump file...",
        "does": "Opens a file picker for a ROM dump file.",
        "next": "The picked file is diagnosed in one action, "
                "exactly like Diagnose a dump."},
    "dump_list": {
        "label": "Dumps seen",
        "does": "Lists dump files found in the watch folder.",
        "next": "Selecting a file diagnoses it."},
    "recent_cases": {
        "label": "Recent cases",
        "does": "Lists cases saved earlier.",
        "next": "Double-click a case to reopen and re-diagnose "
                "its preserved dump."},
    "save_probe_sheet": {
        "label": "Save probe sheet...",
        "does": "Saves the bench probe sheet for the current "
                "diagnosis.",
        "next": "Pick a file name; the sheet is written there "
                "for printing or bench use."},
    "export_schematic": {
        "label": "Export schematic SVG...",
        "does": "Exports the pin-to-finger schematic map as an "
                "SVG file.",
        "next": "Pick a file name; if no board is established "
                "yet, the program says so and exports nothing."},
    "fit_view": {
        "label": "Fit view",
        "does": "Fits the whole board map into the window.",
        "next": "Your pin selection stays selected; only the "
                "zoom and pan reset."},
    "zoom_in": {
        "label": "Zoom +",
        "does": "Zooms the board map in around the centre.",
        "next": "Drag the map to pan, or use Fit view to reset."},
    "zoom_out": {
        "label": "Zoom -",
        "does": "Zooms the board map out around the centre.",
        "next": "Drag the map to pan, or use Fit view to reset."},
    "hide_unverified": {
        "label": "Hide unverified routes",
        "does": "Hides map routes whose evidence is unverified.",
        "next": "The map redraws without those routes; the "
                "diagnosis itself does not change."},
    "dim_inferred": {
        "label": "Dim photo-inferred",
        "does": "Dims map routes that are only photo-inferred.",
        "next": "The map redraws with those routes dimmed; the "
                "diagnosis itself does not change."},
    "walkthrough_next": {
        "label": "Next step",
        "does": "Moves the New scan walkthrough to the next step.",
        "next": "Do that step, then move on again."},
    "walkthrough_back": {
        "label": "Back",
        "does": "Moves the New scan walkthrough back one step.",
        "next": "Nothing you already did is undone."},
    "manual_size_revalidate": {
        "label": "Re-validate this file",
        "does": "Checks a dump file made with the manual-size "
                "recovery: it must exist, not be empty, and match "
                "the manual size exactly.",
        "next": "A file that passes can be diagnosed. A file "
                "that fails stays an acquisition failure -- not "
                "a dump, and not a cartridge verdict."},
}


def control_label(control_id):
    return CONTROL_LABELS[control_id]["label"]


def control_tooltip(control_id):
    c = CONTROL_LABELS[control_id]
    return "%s Next: %s" % (c["does"], c["next"])


def all_control_ids():
    return sorted(CONTROL_LABELS)
