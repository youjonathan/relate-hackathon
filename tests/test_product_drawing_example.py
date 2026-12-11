"""The saved example's Clipboard drawing (demo/sessions/make_example.py, docs/replay.md): version 2 has a hand-made iPhone
drawing, a `drawn` ProductDrawing in the phone frame, on all three played copies, and the Product screen's read shows it."""

import json

import pytest

from gatekeeper import productdrawing, session, trycmd
from gatekeeper.pagedata import PageData

V2 = "version-jonathan-2"
V2_TOP = [f"choice-jonathan-{c}" for c in ("history", "keyboardrow", "laptoplink", "pins")]   # IN IT: Groundwork is underneath, with no block
GROUND = "choice-jonathan-groundwork"
COPIES = ("jonathan", "matthew", "emma")


@pytest.fixture(scope="module")
def played(tmp_path_factory):
    root = tmp_path_factory.mktemp("example")
    out = {}
    for name in COPIES:
        summary = session.play(trycmd.EXAMPLE, root, copy=name, pace="instant")
        assert summary.ok, " ".join(summary.lines())
        out[name] = summary.path
    return out


def read(copy, version=V2):
    with PageData(copy) as data:
        return productdrawing.read(copy, data, "jonathan", version)


def test_the_saved_session_holds_the_tree_file():
    files = sorted((trycmd.EXAMPLE / productdrawing.DIR_NAME).glob("*.json"))
    assert len(files) == 1
    assert productdrawing.read_file(trycmd.EXAMPLE, files[0].name) is not None


@pytest.mark.parametrize("name", COPIES)
def test_each_played_copy_has_the_tree_file(played, name):
    files = sorted(p.name for p in productdrawing.drawings_dir(played[name]).glob("*.json"))
    assert len(files) == 1
    assert productdrawing.read_file(played[name], files[0]) is not None


@pytest.mark.parametrize("name", COPIES)
def test_version_two_shows_a_drawn_phone_drawing_on_every_copy(played, name):
    answer = read(played[name])
    assert answer["shows"] == "drawn" and answer["frame"] == "phone"
    assert answer["from_version"] is None
    assert {p["id"]: p["state"] for p in answer["parts"] if p["parent"] is None} == {i: "live" for i in V2_TOP + [GROUND]}
    productdrawing.validate_tree(answer["tree"], V2_TOP, "phone")
    assert productdrawing.tagged_parts(answer["tree"]) == V2_TOP


def test_the_recorded_drawing_is_by_jonathan_with_the_tagged_parts(played):
    with PageData(played["matthew"]) as data:
        rows = data._read(lambda: data._rows(productdrawing._DRAWINGS))
    assert len(rows) == 1
    row = rows[0]
    assert (row["by"], row["source"], row["frame"], row["ext"], row["version"]) == ("Jonathan", "drawn", "phone", "json", V2)
    assert json.loads(row["regions"]) == V2_TOP
    assert productdrawing.read_file(played["matthew"], f"{row['hash']}.json") is not None


def test_version_one_has_no_drawing_of_its_own(played):
    answer = read(played["jonathan"], "version-jonathan-1")
    assert answer["shows"] == "plain"
