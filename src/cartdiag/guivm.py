"""Headless GUI view-model layer (V2 spec 7).

All application logic the window needs, with NO tkinter imports:
the map state machine, reader orchestration, diagnosis plumbing and
progress bookkeeping live here so they are unit-testable without a
display. The Tk module (gui.py) is a thin adapter over this class.

Map states (spec 7.3): no_cartridge, reader_connected,
family_detected, dump_available, identification_candidates,
board_model_candidate, revision_candidate, board_model_established,
board_revision_established, physical_diagnosis_complete,
case_closed.
"""

from . import service
from .readers import registry as reader_registry
from .viewmodels import FindingsViewModel, MapViewModel, ProgressEvent

NATIVE_READER_NOTE = (
    "Native reading is not yet available in this build: the "
    "program cannot read a cartridge by itself yet. Diagnose an "
    "existing dump file, or use the vendor app through the guided "
    "fallback.")
FALLBACK_LABEL = ("Vendor app acquisition (guided fallback -- the "
                  "RetroBlaster vendor app performs the read)")

MAP_STATES = (
    "no_cartridge", "reader_connected", "family_detected",
    "dump_available", "identification_candidates",
    "board_model_candidate", "revision_candidate",
    "board_model_established", "board_revision_established",
    "physical_diagnosis_complete", "case_closed",
)

FAMILY_LABELS = {
    "genesis": "GENESIS", "n64": "N64", "gb": "GAME BOY",
    "gba": "GAME BOY ADVANCE", "snes": "SNES", "nes": "NES",
}


class AppViewModel:
    def __init__(self, conn=None, rig_id=None):
        self.conn = conn
        self.rig_id = rig_id
        self.map_vm = MapViewModel()
        self.findings = FindingsViewModel()
        self.progress_events = []
        self.status = "Ready."
        self.reader = None
        self.reader_id = None
        self.devices = []
        self.last_artifact = None
        self.last_result = None
        self.last_journey = None
        self.completion_summary = None
        self.summary_text = ""
        self.startup_report = None
        self.acquisition_session = None
        self.last_acquisition = None
        self._family = None

    # -- state machine ------------------------------------------------
    def _set_map(self, vm):
        self.map_vm = vm

    def on_reader_connected(self, label=""):
        self._set_map(MapViewModel(state="reader_connected"))
        self.status = "Reader connected%s." % (
            ": " + label if label else "")

    def on_family_selected(self, family):
        self._family = family
        label = FAMILY_LABELS.get(family, family.upper())
        self._set_map(MapViewModel(
            state="family_detected", family=family,
            family_label=label,
            placeholder_label="%s — BOARD PENDING" % label))
        self.status = ("%s cartridge expected. The board refines "
                       "only when evidence establishes it." % label)

    def on_dump_acquired(self, family=None):
        fam = family or self._family
        label = FAMILY_LABELS.get(fam, (fam or "").upper())
        self._set_map(MapViewModel(
            state="dump_available", family=fam, family_label=label,
            placeholder_label="%s — BOARD PENDING" % label))
        self.status = "Dump acquired. Diagnosing..."

    def on_case_closed(self):
        self.map_vm.state = "case_closed"
        self.status = "Case closed."

    # -- progress -------------------------------------------------------
    def on_progress(self, stage, done, total, unit):
        ev = ProgressEvent(stage=stage, done=done, total=total,
                           unit=unit)
        self.progress_events.append(ev)
        return ev

    @property
    def current_progress(self):
        return self.progress_events[-1] if self.progress_events else None

    # -- readers --------------------------------------------------------
    def available_readers(self):
        return reader_registry.available_readers()

    def select_reader(self, reader_id, **kwargs):
        self.reader = reader_registry.create_reader(reader_id,
                                                    **kwargs)
        self.reader_id = reader_id
        self.devices = self.reader.enumerate_devices()
        return self.devices

    def connect_first_device(self):
        if not self.reader or not self.devices:
            self.status = "No reader device found."
            return False
        for ev in self.reader.connect(self.devices[0].device_id):
            if ev.kind == "device_connected":
                self.on_reader_connected(self.devices[0].label)
                return True
            if ev.kind == "read_failed":
                self.status = ev.message
                return False
        return False

    # -- diagnosis --------------------------------------------------------
    def diagnose_bytes(self, data, file_name, dumps_dir):
        """Run the full service pipeline for an in-memory dump and
        fold the result into the view models. Returns the service
        result dict."""
        self.progress_events = []
        result = service.diagnose_dump(
            self.conn, data, file_name=file_name, dumps_dir=dumps_dir,
            rig_id=self.rig_id, progress=self.on_progress)
        self.last_result = result
        vm = MapViewModel.from_service(result["map_view_model"])
        # The acquisition layer may already have moved us to
        # dump_available; the service VM is authoritative from here.
        self._set_map(vm)
        self.findings = FindingsViewModel.from_report(result["report"])
        self.status = result["report"].get("verdict") or "Diagnosed."
        return result

    def diagnose_artifact(self, artifact, file_name=None):
        self.last_artifact = artifact
        with open(artifact.path, "rb") as fh:
            data = fh.read()
        name = file_name or artifact.path.replace("\\", "/").split("/")[-1]
        return self.diagnose_bytes(data, name,
                                   dumps_dir=None)

    # -- the one-action journey (Round 3, item 1) --------------------
    def diagnose_file(self, path, home):
        """ONE action: validate -> preserve -> case -> analysis ->
        authorization -> visual -> report -> case save -> summary.
        The GUI's file-open and dump-list selection both call this;
        nothing else is required of the operator."""
        from pathlib import Path

        from . import journey
        outcome = journey.diagnose_dump_file(
            self.conn, Path(path), Path(home), rig_id=self.rig_id,
            progress=self.on_progress)
        self.last_journey = outcome
        self.completion_summary = outcome["summary"]
        self.summary_text = outcome["summary_text"]
        result = outcome["result"]
        if result is None:
            # Validation failed: an acquisition outcome, never a
            # diagnosis. No case state changes.
            self.status = outcome["summary"]["headline"]
            return outcome
        self.last_result = result
        self._set_map(MapViewModel.from_service(
            result["map_view_model"]))
        self.findings = FindingsViewModel.from_report(result["report"])
        self.status = outcome["summary"]["headline"]
        return outcome

    # -- acquisition state machine (Round 3, item 3) ------------------
    def acquire(self, request, on_state=None):
        """Run one acquisition attempt through the explicit state
        machine with the selected reader. A complete artifact is
        diagnosed; a partial stays explicitly partial (its withheld
        analyses are named); a failure is an ACQUISITION outcome,
        never a diagnosis."""
        from . import summary as summarymod
        from .acquisition import AcquisitionSession

        if self.acquisition_session is None:
            self.acquisition_session = AcquisitionSession()
        if self.reader is None:
            raise RuntimeError("no reader selected")
        outcome = self.acquisition_session.run_reader(
            self.reader, request, on_state=on_state)
        self.last_acquisition = outcome
        if outcome.status == "complete" and outcome.artifact is not None:
            self.diagnose_artifact(outcome.artifact)
            self.completion_summary = summarymod.build_summary(
                acquisition_status="complete",
                acquisition_detail=outcome.detail,
                dump_info={
                    "file_name": outcome.artifact.path,
                    "size_bytes": outcome.artifact.received_size,
                    "sha256": outcome.artifact.sha256,
                    "complete": True},
                result=self.last_result,
                report_status={"status": "generated",
                               "detail": "diagnosis complete"},
                case_save={"status": "not_run",
                           "detail": "analysis persisted in the "
                                     "dataset"})
            self.summary_text = summarymod.render_summary_text(
                self.completion_summary)
            self.status = self.completion_summary["headline"]
        elif outcome.status == "partial" and \
                outcome.artifact is not None:
            self.last_artifact = outcome.artifact
            self.on_dump_acquired(request.family)
            self.status = (
                "Partial acquisition: %d of %s bytes received; the "
                "artifact is explicitly partial and was NOT "
                "diagnosed as a complete dump. Recovery: %s"
                % (outcome.artifact.received_size,
                   outcome.artifact.expected_size,
                   "; ".join(a["label"]
                             for a in outcome.recovery_actions)))
        else:
            self.completion_summary = summarymod.build_summary(
                acquisition_status=outcome.status,
                acquisition_detail=outcome.detail,
                result=None)
            self.summary_text = summarymod.render_summary_text(
                self.completion_summary)
            self.status = (
                "Acquisition %s (%s). Recovery: %s"
                % (outcome.status, outcome.failure_reason,
                   "; ".join(a["label"]
                             for a in outcome.recovery_actions)))
        return outcome

    # -- first-run home model (Round 3, item 2) ------------------------
    def home_model(self, home):
        """What the opening window must answer: what can I do now,
        what needs to be connected or selected, what happens next.
        Data only; the GUI renders it."""
        from pathlib import Path

        from . import casecommit, startup
        home = Path(home)
        recent = []
        try:
            for entry in casecommit.list_committed(home / "cases"):
                recent.append({
                    "case_id": entry.get("case_id"),
                    "title": entry.get("title"),
                    "committed_at": entry.get("committed_at"),
                })
        except Exception:
            recent = []
        problems = []
        if self.startup_report:
            problems = self.startup_report.get("problems", [])
        from . import newscan
        scan = newscan.new_scan_model()
        return {
            "new_scan_action": scan["entry_label"],
            "new_scan_hint": scan["entry_hint"],
            "new_scan_steps": scan["steps"],
            "workflow_stages": scan["stages"],
            "electrical_note": scan["electrical_note"],
            "primary_action": "Diagnose a dump",
            "primary_hint": ("Pick a ROM dump file: it is validated, "
                             "preserved, diagnosed, mapped and saved "
                             "as a case in one action."),
            "fallback_label": FALLBACK_LABEL,
            "native_note": NATIVE_READER_NOTE,
            "reader_status": startup.reader_status(),
            "recent_cases": recent,
            "problems": problems,
            "can_diagnose": self.conn is not None,
        }

    def new_scan_model(self):
        """The New Scan walkthrough model (Dec 29 item 2)."""
        from . import newscan
        return newscan.new_scan_model()

    def recover_with_manual_size(self, path, expected_size_bytes):
        """Guided manual-size recovery (Dec 29 item 4): re-validate
        the file the operator produced with the manual-size
        workaround. Only a complete re-validation is diagnosed-
        ready; anything else stays an acquisition outcome."""
        from . import newscan
        result = newscan.revalidate_manual_dump(
            path, expected_size_bytes)
        self.last_acquisition = result
        if result["status"] == "complete":
            self.status = (
                "Manual-size recovery re-validated: %s is %d bytes "
                "and matches the manual size. Next: diagnose it "
                "with Diagnose a dump."
                % (path, result["artifact"].received_size))
        else:
            self.status = (
                "Manual-size recovery did not validate: %s "
                "(%s). This is an acquisition failure, not a "
                "cartridge verdict."
                % (result["status"], result["failure_reason"]))
        return result

    def recent_case_dump(self, home, case_id):
        """The preserved dump of a committed case, for reopening:
        re-diagnosing it reproduces the case's diagnosis."""
        from pathlib import Path

        from . import casecommit
        pkg = casecommit.committed_package_dir(
            Path(home) / "cases", case_id)
        if pkg is None:
            return None
        dump = Path(pkg) / "dump.bin"
        return dump if dump.exists() else None

    def probe_sheet(self):
        if not self.last_result:
            return None
        return service.probe_sheet_for_case(
            self.conn, self.last_result["case_id"])

    def probe_sheet_text(self):
        sheet = self.probe_sheet()
        if sheet is None:
            return None
        from . import probesheet
        return probesheet.render_text(sheet)

    def probe_sheet_html(self):
        sheet = self.probe_sheet()
        if sheet is None:
            return None
        from . import probesheet
        return probesheet.render_html(sheet)

    def schematic_svg(self):
        if not self.last_result:
            return None
        return service.schematic_for_case(
            self.conn, self.last_result["case_id"])
