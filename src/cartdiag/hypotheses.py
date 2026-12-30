"""Competing-hypothesis ranking over engine observations.

This layer consumes plain data (an analysis dict, the report's spatial
cluster and claims, control-read information) and produces a ranked
hypothesis list. It imports nothing from the engine, the CLI or the
database: the report layer assembles its inputs.

Scoring is transparent and deliberately uncalibrated: evidence is
grouped into families (data activity / address invariance / spatial
geometry / connectivity / reference agreement / control acquisition),
aggregated INSIDE each family first, then combined -- correlated
observations (zero ones, zero transitions, zero entropy are one
observation) are never counted twice. Support scores are
prioritization weights on a 0-100 scale, NOT probabilities.

Confidence is reported in the three-part form settled in the design:
observation certainty / hypothesis support / physical confirmation
status. Physical confirmation stays 'required' until bench
measurements exist -- this layer never claims it.
"""

HYPOTHESES = [
    ("common_local_conductive",
     "Common local conductive-path fault (bridge or conductive "
     "contamination holding a group of neighbouring nets)"),
    ("distributed_board_fault",
     "Distributed board fault (multiple independent net/path failures "
     "across the board)"),
    ("rom_internal_failure",
     "ROM-internal failure (die or output-driver failure inside the "
     "mask ROM)"),
    ("adapter_acquisition_fault",
     "Adapter / acquisition fault (reader, adapter or dump process)"),
    ("cart_contact_fault",
     "Cart-specific contact fault (this cartridge's fingers, joints "
     "or connector interface)"),
]

FAMILIES = [
    "data_activity", "address_invariance", "spatial_geometry",
    "connectivity", "reference_agreement", "control_acquisition",
]

# Provisional control-read discount (round-2 consult): a bit-perfect
# control read through the same configuration cuts the adapter-wide
# hypothesis by one order of magnitude. It is NEVER applied to the
# cart-specific contact hypothesis -- a clean control says nothing
# about this cartridge's own fingers.
CONTROL_DISCOUNT_FACTOR = 0.1


def _blank():
    return {hid: {fam: 0.0 for fam in FAMILIES} for hid, _ in HYPOTHESES}


def rank_hypotheses(analysis, cluster=None, claims=None, control=None,
                    identification=None, diagnosis_rig_id=None):
    """Rank the five hypotheses against one analysis.

    control: None or {'present': bool, 'clean': bool,
    'comparable': bool, 'name': str, 'rig_id': str (optional)}.
    diagnosis_rig_id: the rig that produced the target read. The
    control discount applies only when the control is proven to come
    from the SAME rig (schema v2): a cross-rig control is labelled
    and does NOT discount. When neither side carries a rig id (the
    V1 unit-test contract), the historical same-configuration
    assumption applies.
    identification: None or the report's identification dict / matcher
    result; a positive identification is reference-agreement evidence
    that the dump is a genuine read of a real cart.
    """
    fam = _blank()
    notes = {hid: [] for hid, _ in HYPOTHESES}

    stuck = (analysis.get("constant_zero_data_bits", [])
             + analysis.get("constant_one_data_bits", []))
    alias_bits = (analysis.get("alias") or {}).get("bits", [])
    partial = analysis.get("partial_alias") or []
    n_stuck = len(stuck)

    # --- family: data activity -------------------------------------
    if n_stuck >= 2:
        fam["common_local_conductive"]["data_activity"] += 20
        fam["distributed_board_fault"]["data_activity"] += 15
        fam["rom_internal_failure"]["data_activity"] += 15
        fam["cart_contact_fault"]["data_activity"] += 10
        fam["adapter_acquisition_fault"]["data_activity"] += 10
        notes["common_local_conductive"].append(
            f"{n_stuck} data lines held constant: a grouped cause is "
            "the pattern a common conductive path produces.")
    elif n_stuck == 1:
        fam["rom_internal_failure"]["data_activity"] += 15
        fam["cart_contact_fault"]["data_activity"] += 10
        fam["common_local_conductive"]["data_activity"] += 5
        fam["adapter_acquisition_fault"]["data_activity"] += 5
        notes["rom_internal_failure"].append(
            "A single held data line is consistent with one dead "
            "output driver.")

    # --- family: address invariance --------------------------------
    if alias_bits:
        fam["common_local_conductive"]["address_invariance"] += 20
        fam["distributed_board_fault"]["address_invariance"] += 15
        fam["cart_contact_fault"]["address_invariance"] += 10
        fam["adapter_acquisition_fault"]["address_invariance"] += 10
        notes["common_local_conductive"].append(
            "Exact address aliasing means address lines are being "
            "held: an internal ROM failure cannot hold the ROM's own "
            "address inputs low, so the cause sits outside the die.")
        notes["rom_internal_failure"].append(
            "Address aliasing argues AGAINST a purely internal ROM "
            "failure (no support added from this family).")
    elif partial:
        fam["common_local_conductive"]["address_invariance"] += 5
        fam["distributed_board_fault"]["address_invariance"] += 5
        fam["adapter_acquisition_fault"]["address_invariance"] += 5
        notes["distributed_board_fault"].append(
            "Partial (approximate) aliasing only: weaker, mixed "
            "evidence, kept in its own category.")

    # --- family: spatial geometry ----------------------------------
    if cluster:
        if cluster.get("single_side") and cluster.get("faulty_count", 0) >= 3:
            fam["common_local_conductive"]["spatial_geometry"] += 25
            notes["common_local_conductive"].append(
                "Faulty signals cluster on pins %d-%d, one side of "
                "the package: one physical region, one local cause "
                "to look for first."
                % (cluster["pin_interval"][0], cluster["pin_interval"][1]))
        else:
            fam["distributed_board_fault"]["spatial_geometry"] += 10
            notes["distributed_board_fault"].append(
                "Faulty pins do not form one single-side cluster.")

    # --- family: connectivity (claim layer output) ------------------
    if claims:
        faulty_routes = [c for c in claims if c.get("kind") == "routing"]
        photo = [c for c in faulty_routes
                 if c.get("status") == "photo_inferred"]
        unresolved = [c for c in faulty_routes
                      if c.get("status") == "unresolved"]
        if photo:
            fam["common_local_conductive"]["connectivity"] += 10
            notes["common_local_conductive"].append(
                "The faulty nets have documented board-side routes "
                "(photo-derived): the fault region is on the board, "
                "along those paths.")
        if unresolved:
            fam["common_local_conductive"]["connectivity"] += 5
            notes["common_local_conductive"].append(
                "Some faulty-net routes are still unresolved (open "
                "vias): routing is unconfirmed, which caps what this "
                "family can say.")

    # --- family: reference agreement --------------------------------
    identified = False
    if identification:
        if identification.get("match") == "sha256":
            identified = True
        elif identification.get("state") in (
                "high_confidence", "provisional"):
            identified = True
    if identified:
        for hid in ("common_local_conductive", "distributed_board_fault",
                    "cart_contact_fault"):
            fam[hid]["reference_agreement"] += 5
        notes["cart_contact_fault"].append(
            "The dump identifies as a real cart read at the expected "
            "size: the anomalies belong to this cartridge, not to a "
            "phantom read.")
    elif n_stuck or alias_bits:
        fam["adapter_acquisition_fault"]["reference_agreement"] += 5
        notes["adapter_acquisition_fault"].append(
            "No reference identification: an acquisition-side "
            "explanation cannot be excluded on reference evidence.")

    # --- combine families, then the control discount ----------------
    support = {}
    for hid, _ in HYPOTHESES:
        support[hid] = min(100.0, sum(fam[hid].values()))

    discount = {"applied": False, "factor": CONTROL_DISCOUNT_FACTOR,
                "target": "adapter_acquisition_fault",
                "before": support["adapter_acquisition_fault"],
                "after": support["adapter_acquisition_fault"],
                "control": None, "rig_match": None,
                "control_rig": None, "diagnosis_rig": diagnosis_rig_id,
                "not_applied_reason": None}
    if control and control.get("present"):
        discount["control"] = control.get("name")
        discount["control_rig"] = control.get("rig_id")
        ctrl_rig = control.get("rig_id")
        if ctrl_rig and diagnosis_rig_id and \
                ctrl_rig != diagnosis_rig_id:
            discount["rig_match"] = False
            discount["not_applied_reason"] = "cross_rig"
            notes["adapter_acquisition_fault"].append(
                "Control read (%s) came from a DIFFERENT rig (%s) "
                "than this diagnosis (%s): labelled cross-rig; the "
                "adapter discount is NOT applied -- a clean read on "
                "another setup says nothing about this reader chain."
                % (control.get("name"), ctrl_rig, diagnosis_rig_id))
        elif bool(ctrl_rig) != bool(diagnosis_rig_id):
            discount["rig_match"] = False
            discount["not_applied_reason"] = "rig_unknown"
            notes["adapter_acquisition_fault"].append(
                "Control read (%s) has incomplete rig identity "
                "(control rig: %s; diagnosis rig: %s): the adapter "
                "discount is NOT applied."
                % (control.get("name"), ctrl_rig, diagnosis_rig_id))
        else:
            discount["rig_match"] = True
            if control.get("clean") and control.get("comparable", True):
                before = support["adapter_acquisition_fault"]
                after = before * CONTROL_DISCOUNT_FACTOR
                support["adapter_acquisition_fault"] = after
                discount.update({"applied": True, "before": before,
                                 "after": after})
                notes["adapter_acquisition_fault"].append(
                    "Discounted x%.1f by the bit-perfect control read "
                    "(%s) through the same configuration."
                    % (CONTROL_DISCOUNT_FACTOR, control.get("name")))
                notes["cart_contact_fault"].append(
                    "The control discount does NOT apply here: a clean "
                    "control read says nothing about this cartridge's own "
                    "contacts.")

    ranked = sorted(
        ({"id": hid,
          "label": label,
          "support": support[hid],
          "families": fam[hid],
          "notes": notes[hid]} for hid, label in HYPOTHESES),
        key=lambda h: -h["support"])
    leading = None
    if ranked and ranked[0]["support"] > 0:
        leading = ranked[0]["id"]

    if n_stuck or alias_bits:
        obs_certainty = (
            "exact: stuck-bit and alias findings are mathematical "
            "properties of the dump, verified exhaustively")
    elif partial:
        obs_certainty = (
            "approximate: partial aliasing only; match/mismatch "
            "counts are reported, no exact signature")
    else:
        obs_certainty = "no dump-visible anomalies observed"

    return {
        "hypotheses": ranked,
        "leading": leading,
        "control_discount": discount,
        "confidence": {
            "observation_certainty": obs_certainty,
            "hypothesis_support": (
                "ranked by transparent evidence-family weights "
                "(provisional, uncalibrated engineering values -- "
                "prioritization, not probabilities)"),
            "physical_confirmation": (
                "required: no bench measurements recorded; the "
                "engine never claims physical confirmation"),
        },
    }
