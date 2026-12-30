"""Round 3, item 8: map final presentation.

The embedded Batman map: less black space at fit (vertical
dead-band compaction in the embedded scene only -- the shared
diagram model and the SVG are untouched), route evidence readable
without colour alone (dotted unverified vs solid inferred vs heavy
verified + badges), a more prominent board title, and pin numbers
still countable at fit (11 px floor, 40 labels).
"""

import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DUMPS = ROOT / "reference-dumps"

from cartdiag import cli, maprender, service, viewport  # noqa: E402
from cartdiag.viewmodels import MapViewModel  # noqa: E402


@pytest.fixture(scope="module")
def bat_vm(tmp_path_factory):
    db = tmp_path_factory.mktemp("r3m") / "t.db"
    conn = cli.ensure_db(db)
    cli.populate_catalogue(conn)
    data = (DUMPS / "BatmanSG.md").read_bytes()
    result = service.diagnose_dump(conn, data, file_name="BatmanSG.md",
                                   dumps_dir=DUMPS)
    return MapViewModel.from_service(result["map_view_model"])


def _content_extent(prims):
    xs, ys = [], []
    for p in prims[1:]:
        c = p["coords"]
        xs += [c[0], c[2] if len(c) > 2 else c[0]]
        ys += [c[1], c[3] if len(c) > 3 else c[1]]
    return max(xs) - min(xs), max(ys) - min(ys)


def test_fit_black_space_reduced(bat_vm):
    # Pre-round-3 baseline at 800x622: content width ~560 of 800
    # (240 px of horizontal black). Compaction must beat it clearly.
    prims = maprender.render(bat_vm, width=800, height=622)
    w, h = _content_extent(prims)
    assert w >= 600, w
    assert h <= 622


def test_pin_numbers_countable_at_fit(bat_vm):
    prims = maprender.render(bat_vm, width=800, height=622)
    labels = [p for p in prims if "pin_label" in p.get("tags", ())]
    assert len(labels) == 40
    assert all(p["size"] >= viewport.PIN_NUMBER_MIN_PX - 0.1
               for p in labels)
    assert {p["text"] for p in labels} == \
        {str(i) for i in range(1, 41)}


def test_route_styles_distinguish_evidence_without_colour(bat_vm):
    prims = maprender.render(bat_vm, width=800, height=622)
    lines = [p for p in prims if p["kind"] == "line"]
    unverified = [p for p in lines
                  if "route_unverified" in p.get("tags", ())]
    inferred = [p for p in lines
                if "route_photo_inferred" in p.get("tags", ())]
    assert unverified and inferred
    # Unverified via paths: dotted. Photo-inferred: solid.
    assert all(p.get("dash") == (2, 4) for p in unverified)
    assert all(p.get("dash") is None for p in inferred)
    # Badges carry the same classes a second way.
    badges = [p for p in prims if "route_badge" in p.get("tags", ())]
    assert len(badges) == 11


def test_board_title_prominent(bat_vm):
    prims = maprender.render(bat_vm, width=800, height=622)
    title = next(p for p in prims
                 if "board_title" in p.get("tags", ()))
    legend = next(p for p in prims
                  if "evidence_legend" in p.get("tags", ()))
    assert "171-5703" in title["text"]
    assert title.get("bold") is True
    assert title["size"] > legend["size"]


def test_shared_model_untouched_by_compaction(bat_vm):
    model = maprender.model_for(bat_vm)
    # The model's design-space bounds are the schematic's, not the
    # compacted embedded view's.
    assert model.bounds[2] - model.bounds[0] >= 1700
    assert model.bounds[3] - model.bounds[1] >= 1700
