"""Milestone 2 golden tests: engine hardening.

Corpus ground truth lives in cartdiag.corpus; the engine must DERIVE
it from the mutated bytes. Hypothesis expectations come from the
Batman case file (REPAIR_PATH.md): the common local conductive-path
fault leads; the control read discounts the adapter hypothesis only.
"""

import json
from pathlib import Path

import pytest

from cartdiag import caselinks, corpus, engine, hypotheses, importer
from cartdiag import report, schema

ROOT = Path(__file__).resolve().parents[2]
DUMPS = ROOT / "reference-dumps"
BATMAN_DIR = Path.home() / "workspace" / "retroblaster" / "batman"


@pytest.fixture(scope="module")
def db_path(tmp_path_factory):
    path = tmp_path_factory.mktemp("db2") / "cartdiag.db"
    conn = schema.connect(path)
    schema.create_schema(conn)
    importer.import_all(conn, DUMPS, BATMAN_DIR)
    conn.close()
    return path


@pytest.fixture()
def conn(db_path):
    c = schema.connect(db_path)
    yield c
    c.close()


@pytest.fixture(scope="module")
def sonic():
    return (DUMPS / "Sonic2SG.md").read_bytes()


@pytest.fixture(scope="module")
def batman():
    return (DUMPS / "BatmanSG.md").read_bytes()


@pytest.fixture(scope="module")
def fixtures(sonic):
    return corpus.generate(sonic)


def _classes_word(analysis):
    return {c["bit"]: c for c in analysis["bit_classes"]["word"]}


# ------------------------------------------------------------- corpus basics

def test_corpus_ground_truth_derived(fixtures):
    """Every data/address fixture's ground truth is derived, not told."""
    for name in ("stuck0_single", "stuck1_single", "masked_nibble",
                 "multiple_data_faults", "data_plus_address"):
        img, truth = fixtures[name]
        a = engine.analyze_dump(img)
        assert a["constant_zero_data_bits"] == sorted(
            truth.get("constant_zero_data_bits", []),
            key=lambda s: int(s[1:])), name
        assert a["constant_one_data_bits"] == sorted(
            truth.get("constant_one_data_bits", []),
            key=lambda s: int(s[1:])), name
    for name in ("alias_single", "alias_combined", "data_plus_address"):
        img, truth = fixtures[name]
        a = engine.analyze_dump(img)
        assert a["alias"]["bits"] == truth["alias_bits"], name
        assert a["alias"]["verified"] is True, name


def test_stuck_fixtures_classified_exactly(fixtures):
    img, _ = fixtures["stuck0_single"]
    classes = _classes_word(engine.analyze_dump(img))
    assert classes[3]["class"] == "constant_zero"
    img, _ = fixtures["stuck1_single"]
    classes = _classes_word(engine.analyze_dump(img))
    assert classes[10]["class"] == "constant_one"


# ------------------------------------------------------------ biased bit (3)

def test_biased_bit_is_biased_not_stuck(fixtures):
    img, truth = fixtures["biased_bit"]
    a = engine.analyze_dump(img)
    # never reported exactly stuck
    assert a["constant_zero_data_bits"] == []
    assert a["constant_one_data_bits"] == []
    cls = _classes_word(a)[6]
    assert cls["class"] == truth["expected_class"] == "strongly_biased"
    assert cls["class"] not in ("constant_zero", "constant_one")
    assert 0 < cls["minority_proportion"] <= 0.01
    assert cls["transitions"] > 0
    assert abs(cls["minority_proportion"]
               - truth["minority_proportion"]) < 1e-9


def test_windowed_stats_present(sonic, batman):
    a = engine.analyze_dump(sonic)
    w = a["windowed"]
    assert w["primary_window"] == 4096 and w["secondary_window"] == 256
    assert len(w["byte_bits"]) == 8 and len(w["word_bits"]) == 16
    b = engine.analyze_dump(batman)
    word = {r["bit"]: r for r in b["windowed"]["word_bits"]}
    # Batman's dead bits are constant in EVERY primary window
    for bit in (4, 5, 6, 7, 12, 13, 14, 15):
        assert word[bit]["constant_everywhere"] is True
    # Sonic's bits are constant in NO window set
    s_word = {r["bit"]: r for r in a["windowed"]["word_bits"]}
    assert all(not r["constant_everywhere"] for r in s_word.values())


# ------------------------------------------------- repeated-data negative (4)

def test_repeated_legit_is_observation_only(fixtures):
    img, truth = fixtures["repeated_legit"]
    a = engine.analyze_dump(img, platform="genesis")
    assert a["alias"]["bits"] == truth["alias_bits"]
    assert a["alias"]["claim_grade"] == "observation"
    assert a["constant_zero_data_bits"] == []
    rep = report.build_report(a)
    verdict = rep["verdict"]
    assert "observation" in verdict
    assert "not a confirmed fault" in verdict
    assert "dump is faulty" not in verdict


# ------------------------------------------------------- partial aliasing (9)

def test_partial_aliasing_own_category(fixtures):
    img, truth = fixtures["partial_alias"]
    a = engine.analyze_dump(img)
    assert a["alias"]["bits"] == truth["exact_alias_bits"]
    partial = {p["bit"]: p for p in a["partial_alias"]}
    for bit in truth["partial_bits_include"]:
        assert bit in partial, bit
        p = partial[bit]
        assert p["category"] == "partial_aliasing"
        assert p["pairs_matching"] >= 1
        assert p["pairs_mismatching"] >= 1
        assert 0.5 <= p["match_ratio"] < 1.0
    p16 = partial[16]
    assert any(r[0] == truth["mismatch_cluster_start"]
               for r in p16["mismatch_ranges"])


# ------------------------------------------------------ size anomalies / pair

def test_wrong_size_dumps_flagged(fixtures):
    for name in ("truncated", "zero_padded"):
        img, truth = fixtures[name]
        a = engine.analyze_dump(img)
        assert a["size"] == truth["size"], name
        assert a["size_power_of_two"] is False, name
        assert a["alias"]["bits"] == [], name
        assert a["alias"]["verified"] is False, name
        assert a["classification"] == "data_present", name
    img, truth = fixtures["zero_padded"]
    a = engine.analyze_dump(img)
    assert a["constant_zero_data_bits"] == []
    assert a["constant_one_data_bits"] == []


def test_intermittent_pair_compare_reads(sonic, fixtures):
    img, truth = fixtures["intermittent_b"]
    cmp_result = engine.compare_reads(sonic, img)
    assert cmp_result["differing_bytes"] == truth["differing_bytes"]
    assert cmp_result["differing_offsets"] == truth["differing_offsets"]
    assert cmp_result["category"] == "divergent_reads"
    same = engine.compare_reads(sonic, sonic)
    assert same["identical"] is True and same["differing_bytes"] == 0


# ------------------------------------------- masked reconstruction (8) + ID

def test_batman_header_reconstruction(batman):
    a = engine.analyze_dump(batman)
    recon = engine.reconstruct_genesis_header(
        batman, dead_mask=0xF0, title_candidates=["BATMAN"])
    assert recon["status"] == "partially_reconstructed"
    sys_field = recon["fields"]["system_name"]
    assert sys_field["reconstructed"] == "SEGA MEGA DRIVE"
    assert sys_field["status"] == "reconstructed"
    for field in ("domestic_title", "overseas_title"):
        assert recon["fields"][field]["reconstructed"] == "BATMAN"
    # the analysis-carried reconstruction (system strings only) also
    # surfaces the SEGA system string
    auto = a["header_reconstruction"]
    assert auto["fields"]["system_name"]["reconstructed"] == \
        "SEGA MEGA DRIVE"
    # raw rendering keeps the mask visible: dead nibbles are marked
    assert "·" in sys_field["raw_masked_render"]


def test_reconstruction_not_required_when_clean(sonic):
    a = engine.analyze_dump(sonic)
    assert a["header_reconstruction"]["status"] == "not_required"
    assert a["header_reconstruction"]["dead_byte_mask"] == 0


def _references(sonic, batman, fixtures):
    variant_img, _ = fixtures["regional_variant"]
    return [
        {"name": "Batman", "data": batman},
        {"name": "Sonic the Hedgehog 2", "data": sonic},
        {"name": "Sonic the Hedgehog 2 (regional variant)",
         "data": variant_img},
    ]


def test_batman_partial_match_ranks_itself_first(sonic, batman, fixtures):
    refs = _references(sonic, batman, fixtures)
    match = engine.match_references(
        batman, refs, dead_mask=0xF0, alias_mask=(1 << 14) | (1 << 15)
        | (1 << 17))
    assert match["best"] == "Batman"
    top = match["candidates"][0]
    assert top["name"] == "Batman"
    assert top["agreement"] == 1.0
    assert match["state"] == "high_confidence"
    # duplicated regions counted once: unique coverage is 1/8
    assert match["unique_physical_coverage"] == pytest.approx(0.125)


def test_corrupted_header_identified_by_body(fixtures, sonic, batman):
    img, truth = fixtures["corrupted_header"]
    a = engine.analyze_dump(img)
    # the header itself really is destroyed
    assert a["header"]["checksum_valid"] is False
    refs = [{"name": "Sonic the Hedgehog 2", "data": sonic},
            {"name": "Batman", "data": batman}]
    match = engine.match_references(img, refs)
    assert match["best"] == "Sonic the Hedgehog 2"
    assert match["state"] in ("high_confidence", "provisional")
    top = match["candidates"][0]
    assert top["agreement"] >= 0.999


def test_near_identical_pair_honest_outcomes(sonic, fixtures):
    variant_img, truth = fixtures["regional_variant"]
    refs = [{"name": "Sonic the Hedgehog 2", "data": sonic},
            {"name": "Sonic the Hedgehog 2 (regional variant)",
             "data": variant_img}]
    # Clean variant dump: separated exactly (it IS the variant)
    m = engine.match_references(variant_img, refs)
    assert m["best"] == "Sonic the Hedgehog 2 (regional variant)"
    assert m["state"] == "high_confidence"
    # Under a high-nibble dead mask the variant's only differences
    # (bits 4-5) are invisible: both candidates agree perfectly on
    # surviving bits and the matcher must say so.
    masked = bytes(b & 0x0F for b in sonic)
    m2 = engine.match_references(masked, refs, dead_mask=0xF0)
    assert m2["state"] == "multiple_candidates"
    assert {c["name"] for c in m2["candidates"]
            if c["agreement"] == 1.0} == {
        "Sonic the Hedgehog 2",
        "Sonic the Hedgehog 2 (regional variant)"}


def test_matcher_never_manufactures_certainty(sonic):
    # An unrelated synthetic image matches nothing.
    img, _ = corpus.generate(sonic)["repeated_legit"]
    m = engine.match_references(
        img, [{"name": "Sonic the Hedgehog 2", "data": sonic}])
    assert m["state"] == "not_identified"


# ------------------------------------------------------------- hypotheses (7)

def _batman_report_inputs(conn_fixture=None, batman=None, sonic=None):
    a = engine.analyze_dump(batman)
    control = {"present": True, "clean": True, "comparable": True,
               "name": "Sonic2SG.md"}
    return a, control


def test_batman_hypothesis_ranking(conn, batman, sonic):
    a = engine.analyze_dump(batman)
    board = report.load_board_context(conn)
    control = {"present": True, "clean": True, "comparable": True,
               "name": "Sonic2SG.md"}
    rep = report.build_report(
        a, board=board,
        fingerprint={"game_title": "Batman", "role": "diagnosis_target",
                     "source_file_name": "BatmanSG.md"},
        file_name="BatmanSG.md", data=batman, control=control)
    hyp = rep["hypotheses"]
    assert hyp["leading"] == "common_local_conductive"
    by_id = {h["id"]: h for h in hyp["hypotheses"]}
    assert hyp["hypotheses"][0]["id"] == "common_local_conductive"
    # control discount: adapter visibly discounted, contact NOT
    d = hyp["control_discount"]
    assert d["applied"] is True
    assert d["before"] > 0
    assert d["after"] == pytest.approx(d["before"] * 0.1)
    assert by_id["adapter_acquisition_fault"]["support"] == \
        pytest.approx(d["after"])
    contact = by_id["cart_contact_fault"]
    assert contact["support"] == sum(contact["families"].values())
    assert contact["support"] > by_id["adapter_acquisition_fault"]["support"]
    # three-part confidence: confirmation stays required
    conf = hyp["confidence"]
    assert "required" in conf["physical_confirmation"]
    assert "exact" in conf["observation_certainty"]
    # text rendering carries the hypothesis story
    text = report.render_text(rep)
    assert "HYPOTHESES" in text
    assert "control discount" in text
    assert "NOT discounted" in text
    # report also carries the labelled reconstruction
    recon = rep["header_reconstruction"]
    assert recon["fields"]["system_name"]["reconstructed"] == \
        "SEGA MEGA DRIVE"
    assert recon["fields"]["domestic_title"]["reconstructed"] == "BATMAN"


def test_hypotheses_no_control_no_discount(batman):
    a = engine.analyze_dump(batman)
    hyp = hypotheses.rank_hypotheses(a)
    assert hyp["leading"] == "common_local_conductive"
    assert hyp["control_discount"]["applied"] is False
    by_id = {h["id"]: h for h in hyp["hypotheses"]}
    assert by_id["adapter_acquisition_fault"]["support"] == \
        hyp["control_discount"]["before"]


def test_sonic_hypotheses_all_zero(sonic):
    a = engine.analyze_dump(sonic)
    hyp = hypotheses.rank_hypotheses(a)
    assert hyp["leading"] is None
    assert all(h["support"] == 0 for h in hyp["hypotheses"])


# ------------------------------------------------------------ case linkage

def test_case_linkage_persists_analysis(conn, batman, sonic, db_path):
    a_bat = engine.analyze_dump(batman)
    a_sonic = engine.analyze_dump(sonic)
    board = report.load_board_context(conn)
    control = {"present": True, "clean": True, "comparable": True,
               "name": "Sonic2SG.md"}
    rep = report.build_report(
        a_bat, board=board,
        fingerprint={"game_title": "Batman", "role": "diagnosis_target",
                     "source_file_name": "BatmanSG.md"},
        file_name="BatmanSG.md", data=batman, control=control)
    linkage = caselinks.persist_batman_analysis(conn, a_bat, rep, a_sonic)
    assert linkage is not None
    run = conn.execute(
        "SELECT engine_version, result_json FROM analysis_run"
        " WHERE id = ?", (linkage["analysis_run_id"],)).fetchone()
    assert run["engine_version"] == engine.ENGINE_VERSION
    stored = json.loads(run["result_json"])
    assert stored["hypotheses"]["leading"] == "common_local_conductive"
    ctl = conn.execute(
        "SELECT method, notes FROM acquisition WHERE id = ?",
        (linkage["control_acquisition_id"],)).fetchone()
    assert "CONTROL READ" in ctl["notes"]
    assert str(linkage["acquisition_id"]) in ctl["notes"]
    obs = conn.execute(
        "SELECT observation_kind FROM case_observation"
        " WHERE analysis_run_id = ?",
        (linkage["analysis_run_id"],)).fetchall()
    assert {r[0] for r in obs} == {
        "stuck_data_bits", "address_aliasing", "spatial_cluster"}
    # idempotent: a second persist returns the same run, no duplicate
    again = caselinks.persist_batman_analysis(conn, a_bat, rep, a_sonic)
    assert again["analysis_run_id"] == linkage["analysis_run_id"]
    count = conn.execute(
        "SELECT COUNT(*) FROM analysis_run WHERE acquisition_id = ?",
        (linkage["acquisition_id"],)).fetchone()[0]
    assert count == 1


# ------------------------------------------------------------- corpus files

def test_corpus_write_fixtures(tmp_path, sonic):
    manifest = corpus.write_fixtures(tmp_path, sonic)
    assert set(manifest["fixtures"]) == set(corpus.FACTORIES)
    for name, entry in manifest["fixtures"].items():
        raw = (tmp_path / entry["file"]).read_bytes()
        assert len(raw) == entry["size_bytes"]
        import hashlib
        assert hashlib.sha256(raw).hexdigest() == entry["sha256"]
