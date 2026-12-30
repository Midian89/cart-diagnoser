"""View-model contracts (V2).

Typed objects the application service produces and the presentation
layer (GUI, map renderer) consumes. The presentation layer never
touches board repositories, board graph modules or raw dataset
connections: everything it may render arrives inside one of these
view models. The map renderer accepts MapViewModel only -- a plain
dict assembled by hand is rejected, so geometry can only ever come
from the service pipeline that ran the applicability resolver.
"""

from dataclasses import dataclass, field


@dataclass
class MapViewModel:
    """The live-map state for one case.

    geometry is None unless the board is established at revision
    scope; faulty_pins is non-empty only alongside geometry.
    identification_candidates carry names + evidence notes only --
    never geometry (candidate geometry is prohibited in the live map
    by the V2 spec).
    """
    state: str = "no_cartridge"
    family: str | None = None
    family_label: str = ""
    placeholder_label: str | None = None
    board_identity: dict | None = None
    geometry: dict | None = None
    faulty_pins: list = field(default_factory=list)
    logical_faults: dict = field(default_factory=dict)
    # Board-independent logical fault view (Round 1, item 2): set
    # only when no board is established; carries lanes/address bits
    # and NO physical geometry of any kind.
    logical_view: dict | None = None
    versions: dict | None = None
    identification_candidates: list = field(default_factory=list)
    identification_state: str | None = None

    @classmethod
    def from_service(cls, vm):
        """Adapt the service layer's map dict into the typed view
        model, preserving its state and content exactly."""
        return cls(
            state=vm.get("state", "no_cartridge"),
            family=vm.get("family"),
            family_label=vm.get("family_label", ""),
            placeholder_label=(vm.get("placeholder") or {}).get("label"),
            board_identity=vm.get("board_identity"),
            geometry=vm.get("geometry"),
            faulty_pins=list(vm.get("faulty_pins", [])),
            logical_faults=dict(vm.get("logical_faults", {})),
            logical_view=vm.get("logical_view"),
            versions=vm.get("versions"),
            identification_candidates=list(
                vm.get("identification_candidates", [])),
            identification_state=vm.get("identification_state"),
        )


@dataclass
class ProgressEvent:
    """One diagnosis/acquisition progress event with real units.
    total=None means indeterminate (no meaningful denominator)."""
    stage: str
    done: float = 0
    total: float | None = None
    unit: str = ""
    message: str = ""

    @property
    def fraction(self):
        if not self.total:
            return None
        return max(0.0, min(1.0, self.done / self.total))


@dataclass
class FindingsViewModel:
    """Everything the findings panel renders for one diagnosis."""
    file_name: str | None = None
    verdict: str = ""
    board_line: str = ""
    stuck_zero: list = field(default_factory=list)
    stuck_one: list = field(default_factory=list)
    alias_bits: list = field(default_factory=list)
    checksum_line: str = ""
    hypotheses: list = field(default_factory=list)
    leading_hypothesis: str | None = None
    claims: list = field(default_factory=list)
    claim_rejections: list = field(default_factory=list)
    next_steps: list = field(default_factory=list)
    identification_state: str | None = None
    candidates: list = field(default_factory=list)
    profile_correction: dict | None = None
    continuity_anchors: list = field(default_factory=list)

    @classmethod
    def from_report(cls, rep):
        header = rep.get("header") or {}
        checksum_line = ""
        if rep.get("platform") == "genesis" and header:
            checksum_line = (
                "Header checksum %s (stored 0x%04X, computed 0x%04X)"
                % ("VALID" if header.get("checksum_valid") else "INVALID",
                   header.get("stored_checksum", 0),
                   header.get("computed_checksum", 0)))
        bapp = rep.get("board_applicability") or {}
        if bapp.get("state") == "established":
            board_line = ("Board: %s (established, %s)"
                          % (bapp.get("board_model_number"),
                             bapp.get("established_scope")))
        elif bapp:
            board_line = ("Board: NOT ESTABLISHED (%s)"
                          % bapp.get("state"))
        else:
            board_line = ""
        hyp = rep.get("hypotheses") or {}
        cat = rep.get("catalogue_identification") or {}
        summary = rep.get("identification_summary") or {}
        # Round 2, item 6: the GUI shows the SAME display-policy
        # candidate list as the report (service-computed
        # candidate_display), never the raw catalogue ranking.
        disp = rep.get("candidate_display") or {}
        if disp.get("candidates") is not None:
            disp_candidates = [{
                "name": c.get("name", ""),
                "agreement": c.get("score"),
                "kind": c.get("kind"),
            } for c in disp.get("candidates", [])]
            disp_state = disp.get("state")
        else:
            disp_candidates = list(cat.get("candidates", []))
            disp_state = None
        return cls(
            file_name=rep.get("file"),
            verdict=rep.get("verdict") or "",
            board_line=board_line,
            stuck_zero=list(rep.get("constant_zero_data_bits", [])),
            stuck_one=list(rep.get("constant_one_data_bits", [])),
            alias_bits=list((rep.get("alias") or {}).get("bits", [])),
            checksum_line=checksum_line,
            hypotheses=list(hyp.get("hypotheses", [])),
            leading_hypothesis=hyp.get("leading"),
            claims=[c.get("text", "") for c in rep.get("claims", [])],
            claim_rejections=list(rep.get("claim_rejections", [])),
            next_steps=list(rep.get("next_steps", [])),
            identification_state=(disp_state or summary.get("status")
                                  or cat.get("state")),
            candidates=disp_candidates,
            profile_correction=rep.get("profile_correction"),
            continuity_anchors=list(
                rep.get("continuity_anchors") or []),
        )
