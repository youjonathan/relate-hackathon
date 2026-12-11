"""The product drawn's core (src/gatekeeper/productdrawing.py, sync.py `exchange_drawings`, docs/product-drawing.md): the
check of a tree, the plain fallback, the stored files and their sync, the read answer (plain, drawn, picture, a plan change),
and the two POST routes through a real page server."""

import hashlib
import json
import re
import types

import pytest
import relate

from gatekeeper import pageserver, pictures, productdrawing, sync
from gatekeeper.appwrites import WriteError
from gatekeeper.pagedata import PageData
from gatekeeper.productdrawing import ProductDrawingError, validate_tree
from test_always_on import ups, wait_for  # noqa: F401  (the `ups` fixture)
from test_hooks import CHOICE_MATCH
from test_pagedata import make_copy
from test_pins_pictures import png
from test_pins_records import PERSON, a_picture
from test_pins_routes import Page
from test_product_drawing_seam import running, world  # noqa: F401  (fixtures)
from test_talk_records import V1

V1_TOP = ["account-sign-in", "background-saver", "groundwork", "history", "laptop-link", "pins"]   # the example's version-1
V2_TOP = ["groundwork", "history", "keyboard-row", "laptop-link", "pins"]                         # and version-2
V1_INIT = [p for p in V1_TOP if p != "groundwork"]   # IN IT: Groundwork is an underneath part (the project's setup), with no spot
V2_INIT = [p for p in V2_TOP if p != "groundwork"]


@pytest.fixture(autouse=True)
def no_sketch(monkeypatch):
    """The sketch piece is built apart: here it answers nothing, so the read's own rules are what is tested."""
    from gatekeeper import productsketch

    def not_built(*a, **k):
        raise NotImplementedError
    monkeypatch.setattr(productsketch, "status", not_built)
    monkeypatch.setattr(productsketch, "pick_frame", not_built)
    monkeypatch.setattr(productsketch, "maybe_start", lambda *a, **k: None)


def parts_of(*ids):
    return [{"id": i, "title": i.title(), "parent": None} for i in ids]


def good(ids=("a", "b")):
    return productdrawing.fallback_tree("browser", "Clipboard", parts_of(*ids))


def refuses(tree, ids=("a", "b"), frame="browser", text=""):
    with pytest.raises(ProductDrawingError) as e:
        validate_tree(tree, list(ids), frame)
    assert "\n" not in str(e.value) and "Traceback" not in str(e.value)
    assert text in str(e.value), str(e.value)


# ---- validate_tree ------------------------------------------------------------------------------

def test_a_good_tree_comes_back_as_a_cleaned_deep_copy():
    tree = good()
    out = validate_tree(tree, ["a", "b"], "browser")
    assert out == tree and out is not tree and out["children"] is not tree["children"]


def test_every_refusal_has_a_plain_reason():
    card = {"type": "card", "part": "a"}
    refuses("nope", text="not an object")
    refuses({"type": "svg"}, ids=(), text="not in the kit")
    refuses({"type": "card", "onclick": "x", "part": "a"}, ids=("a",), text="not in the kit")
    refuses({"type": "group", "children": [card]}, ids=("a", "b"), text="on no block")
    refuses({"type": "group", "children": [card, card]}, ids=("a",), text="2 blocks")
    refuses({"type": "group", "children": [card, {"type": "card", "part": "zzz"}]}, ids=("a",), text="not a live top-level part")
    refuses({"type": "group", "children": [{"type": "card", "part": 7}]}, ids=(), text="not a part id")
    refuses({"type": "keyboard"}, ids=(), frame="browser", text="not allowed in this frame")
    refuses({"type": "sidebar"}, ids=(), frame="phone", text="not allowed in this frame")
    refuses({"type": "card"}, ids=(), frame="watch", text="frame")
    refuses({"type": "text", "text": 5}, ids=(), text="not text")
    refuses({"type": "text", "text": "bad\x07bell"}, ids=(), text="control character")
    refuses({"type": "list", "items": "abc"}, ids=(), text="not a list")
    refuses({"type": "list", "items": [3]}, ids=(), text="not text")
    refuses({"type": "group", "children": "x"}, ids=(), text="not a list")
    refuses({"type": "group", "children": ["x"]}, ids=(), text="not an object")
    refuses({"type": "card", "part": "A B"}, ids=(), text="not a part id")


def test_the_caps_are_kept():
    refuses({"type": "text", "text": "x" * 121}, ids=(), text="120 allowed")
    validate_tree({"type": "text", "text": "x" * 120}, [], "browser")
    validate_tree({"type": "list", "items": ["i"] * 12}, [], "browser")
    refuses({"type": "list", "items": ["i"] * 13}, ids=(), text="12 allowed")
    refuses({"type": "list", "items": ["x" * 121]}, ids=(), text="120 allowed")
    deep = {"type": "text"}
    for _ in range(3):
        deep = {"type": "group", "children": [deep]}
    validate_tree(deep, [], "browser")   # four levels
    refuses({"type": "group", "children": [deep]}, ids=(), text="4 levels")
    refuses({"type": "group", "children": [{"type": "text"}] * 60}, ids=(), text="60 blocks")
    validate_tree({"type": "group", "children": [{"type": "text"}] * 59}, [], "browser")
    wide = {"type": "group", "children": [{"type": "group", "children": [{"type": "text", "text": "\U0001d11e" * 120}] * 10} for _ in range(5)]}
    refuses(wide, ids=(), text="bytes allowed")


def test_a_script_looking_text_stays_text():
    tree = {"type": "group", "children": [{"type": "text", "text": "<script>alert(1)</script>", "items": []},
                                          {"type": "list", "items": ["<img src=x onerror=alert(1)>", "javascript:void(0)"]}]}
    out = validate_tree(tree, [], "browser")
    assert out["children"][0]["text"] == "<script>alert(1)</script>"
    assert out["children"][1]["items"] == ["<img src=x onerror=alert(1)>", "javascript:void(0)"]
    assert set(out["children"][0]) <= set(productdrawing.BLOCK_KEYS)


def test_a_tree_may_tag_a_part_deeper_down_and_a_nested_parts_id_is_refused():
    tree = {"type": "group", "children": [{"type": "group", "children": [{"type": "card", "part": "a"}]}]}
    assert productdrawing.tagged_parts(validate_tree(tree, ["a"], "browser")) == ["a"]
    refuses({"type": "group", "children": [{"type": "card", "part": "a"}, {"type": "card", "part": "nested"}]}, ids=("a",),
            text="not a live top-level part")


def test_an_underneath_part_may_not_be_tagged_and_needs_no_block():
    tree = {"type": "group", "children": [{"type": "card", "part": "a"}, {"type": "card", "part": "setup"}]}
    with pytest.raises(ProductDrawingError, match="underneath"):
        validate_tree(tree, ["a"], "browser", underneath=["setup"])
    assert productdrawing.tagged_parts(validate_tree({"type": "group", "children": [{"type": "card", "part": "a"}]}, ["a"], "browser",
                                                     underneath=["setup"])) == ["a"]
    assert productdrawing.is_underneath("Groundwork") and productdrawing.is_underneath("groundwork")
    assert not productdrawing.is_underneath("Groundwork notes") and not productdrawing.is_underneath(None)


# ---- fallback_tree ------------------------------------------------------------------------------

NESTED = [{"id": "a", "title": "Alpha", "parent": None}, {"id": "a1", "title": "Under alpha", "parent": "a"},
          {"id": "a1x", "title": "Under that", "parent": "a1"}, {"id": "b", "title": "Beta", "parent": "gone"}]


def test_the_fallback_is_valid_and_the_same_every_time_for_every_frame():
    for frame in productdrawing.ALL_FRAMES:
        tree = productdrawing.fallback_tree(frame, "Clipboard", NESTED)
        assert tree == productdrawing.fallback_tree(frame, "Clipboard", NESTED)
        assert json.dumps(tree) == json.dumps(productdrawing.fallback_tree(frame, "Clipboard", [dict(p) for p in NESTED]))
        assert validate_tree(tree, ["a", "b"], frame) == tree, frame
        top, *boxes = tree["children"]
        assert top["type"] == {"terminal": "prompt_line", "diagram": "text"}.get(frame, "nav_bar") and top["text"] == "Clipboard"
        assert [b["part"] for b in boxes] == ["a", "b"] and [b["text"] for b in boxes] == ["Alpha", "Beta"]
        assert {b["type"] for b in boxes} == {"text" if frame == "terminal" else "card"}
        assert boxes[0]["children"][0]["text"] == "Under alpha" and "part" not in boxes[0]["children"][0]
        assert boxes[0]["children"][0]["children"][0]["text"] == "Under that"


def test_the_fallback_gives_an_underneath_part_and_what_is_inside_it_no_block():
    parts = NESTED + [{"id": "g", "title": "Groundwork", "parent": None}, {"id": "g1", "title": "Inside setup", "parent": "g"}]
    for frame in productdrawing.ALL_FRAMES:
        tree = productdrawing.fallback_tree(frame, "Clipboard", parts)
        assert productdrawing.tagged_parts(tree) == ["a", "b"] and "Inside setup" not in json.dumps(tree)
        assert validate_tree(tree, ["a", "b"], frame, underneath=["g"]) == tree


def test_the_fallback_with_no_parts_and_with_odd_titles_is_still_valid():
    for frame in productdrawing.ALL_FRAMES:
        assert validate_tree(productdrawing.fallback_tree(frame, "", []), [], frame)
    odd = [{"id": "a", "title": "x\x00y" + "z" * 300, "parent": None}]
    tree = productdrawing.fallback_tree("phone", "n" * 500, odd)
    assert validate_tree(tree, ["a"], "phone") == tree and len(tree["children"][1]["text"]) == 120


def test_deep_nesting_is_kept_inside_the_depth_cap_and_many_parts_become_items():
    chain = [{"id": f"p{i}", "title": f"P{i}", "parent": f"p{i - 1}" if i else None} for i in range(9)]
    tree = productdrawing.fallback_tree("phone", "X", chain)
    assert validate_tree(tree, ["p0"], "phone") == tree
    titles = []
    def walk(b):
        titles.append(b.get("text"))
        for c in b.get("children", ()):
            walk(c)
    walk(tree)
    assert {f"P{i}" for i in range(9)} <= set(titles)
    many = [{"id": "top", "title": "Top", "parent": None}] + [{"id": f"k{i}", "title": f"K{i}", "parent": "top"} for i in range(70)]
    tree = productdrawing.fallback_tree("browser", "X", many)
    assert validate_tree(tree, ["top"], "browser") == tree and len(tree["children"][1]["items"]) == 12
    with pytest.raises(ProductDrawingError, match="too many"):
        productdrawing.fallback_tree("browser", "X", parts_of(*[f"q{i}" for i in range(60)]))


# ---- the stored files ---------------------------------------------------------------------------

def test_store_and_read_round_trip_and_the_same_tree_is_the_same_file(tmp_path):
    tree = good()
    h = productdrawing.store_tree(tmp_path, tree)
    assert productdrawing.HASH.fullmatch(h) and productdrawing.store_tree(tmp_path, json.loads(json.dumps(tree))) == h
    data, kind = productdrawing.read_file(tmp_path, f"{h}.json")
    assert kind == "application/json" and hashlib.sha256(data).hexdigest() == h and json.loads(data) == tree
    assert data == json.dumps(tree, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    assert productdrawing.read_file(tmp_path, f"{'0' * 64}.json") is None
    assert productdrawing.read_file(tmp_path, f"{h}.svg") is None and productdrawing.read_file(tmp_path, "../x.json") is None
    with pytest.raises(ProductDrawingError):
        productdrawing.store_tree(tmp_path, {"type": "svg"})
    (tmp_path / "drawings" / f"{h}.json").write_bytes(b"{}")   # a damaged file is never served
    assert productdrawing.read_file(tmp_path, f"{h}.json") is None
    assert productdrawing.store_tree(tmp_path, tree) == h and productdrawing.read_file(tmp_path, f"{h}.json")   # and is mended


# ---- the sync arrival ---------------------------------------------------------------------------

def gk_of(root):
    return types.SimpleNamespace(copy=types.SimpleNamespace(root=root))


def put(folder, data, name=None):
    folder.mkdir(exist_ok=True)
    name = name or f"{hashlib.sha256(data).hexdigest()}.json"
    (folder / name).write_bytes(data)
    return name


def test_a_good_file_is_carried_both_ways_and_a_bad_one_is_named_once_and_left(tmp_path):
    mine, shared = tmp_path / "copy", tmp_path / "shared"
    mine.mkdir()
    shared.mkdir()
    h = productdrawing.store_tree(mine, good())
    other = json.dumps(good(("x",)), sort_keys=True, separators=(",", ":")).encode()
    theirs_ok = put(shared / "drawings", other)
    bad_hash = put(shared / "drawings", other, name=f"{'1' * 64}.json")
    not_json = put(shared / "drawings", b"not json at all")
    not_kit = put(shared / "drawings", json.dumps({"type": "script", "text": "x"}).encode())
    with_markup = put(shared / "drawings", json.dumps({"type": "text", "onclick": "x"}).encode())
    oversize = put(shared / "drawings", json.dumps({"type": "text", "text": "x", "pad": "y" * 30000}).encode())
    put(shared / "drawings", b"x", name="notes.txt")
    warnings, state = [], sync.SlipSharing()
    sync.exchange_drawings(gk_of(mine), shared, state, warnings.append)
    sync.exchange_drawings(gk_of(mine), shared, state, warnings.append)   # a second round says nothing more
    assert sorted(p.name for p in (mine / "drawings").iterdir()) == sorted([f"{h}.json", theirs_ok])
    assert (shared / "drawings" / f"{h}.json").read_bytes() == (mine / "drawings" / f"{h}.json").read_bytes()
    said = [w for w in warnings if "drawing file" in w]
    assert len(said) == 5 and all(n in " ".join(said) for n in (bad_hash, not_json, not_kit, with_markup, oversize))
    assert productdrawing.read_file(mine, theirs_ok) is not None
    for name in (bad_hash, not_json, not_kit, with_markup, oversize):   # left where they were, never kept here
        assert (shared / "drawings" / name).exists() and not (mine / "drawings" / name).exists()


def test_a_link_in_the_shared_drawings_folder_is_not_followed(tmp_path):
    import os
    mine, shared = tmp_path / "copy", tmp_path / "shared"
    mine.mkdir()
    (shared / "drawings").mkdir(parents=True)
    data = json.dumps({"type": "text"}).encode()
    elsewhere = tmp_path / "elsewhere.json"
    elsewhere.write_bytes(data)
    name = f"{hashlib.sha256(data).hexdigest()}.json"
    os.symlink(elsewhere, shared / "drawings" / name)
    sync.exchange_drawings(gk_of(mine), shared, sync.SlipSharing(), lambda m: None)
    assert not (mine / "drawings").exists() or not list((mine / "drawings").iterdir())


# ---- read ---------------------------------------------------------------------------------------

def add_graph(copy, nodes=(), links=()):
    c = relate.connect(str(copy / "graph"))
    try:
        for kind, item, fields in nodes:
            c.execute(f"CREATE (n:`{kind}` {{id: $id}}) SET n += $f", {"id": item, "f": fields})
        for link, a, ka, b, kb in links:
            c.execute(f"MATCH (a:`{ka}` {{id: $a}}), (b:`{kb}` {{id: $b}}) CREATE (a)-[:`{link}`]->(b)", {"a": a, "b": b})
    finally:
        c.close()


def draw(copy, n, version, tree=None, *, frame="browser", source="drawn", at="2026-11-28T10:00:00Z", picture=None, regions=None):
    """A ProductDrawing in the graph (as `record_drawing` would leave it); a drawn tree's file is stored here."""
    if source == "drawn":
        hash_, ext, regions = productdrawing.store_tree(copy, tree), "json", sorted(productdrawing.tagged_parts(tree))
    else:
        hash_, ext = picture["hash"], picture["ext"]
    nodes = [("ProductDrawing", f"productdrawing-jonathan-laptop-{n:016x}", {"at": at, "by": "Jonathan", "source": source, "frame": frame,
                                                                           "hash": hash_, "ext": ext, "regions": json.dumps(regions)})]
    links = [("DRAWS", nodes[0][1], "ProductDrawing", version, "Version")]
    if picture:
        links.append(("DRAWN_ON", nodes[0][1], "ProductDrawing", picture["id"], "Picture"))
    add_graph(copy, nodes, links)
    return nodes[0][1]


def a_stored_picture(copy):
    got = pictures.store_bytes(copy, png(30, 20, shade=4))
    pid = "picture-jonathan-laptop-0000000000000001"
    add_graph(copy, [("Picture", pid, {"hash": got["hash"], "ext": got["ext"], "width": "30", "height": "20", "source": "pasted"})])
    return {**got, "id": pid}


@pytest.fixture
def copy(tmp_path):
    return make_copy(tmp_path / "copy")


def read(copy, version):
    with PageData(copy) as data:
        return productdrawing.read(copy, data, "jonathan", version)


def states(answer):
    return {p["id"]: p["state"] for p in answer["parts"]}


def test_a_version_with_no_drawing_shows_the_plain_fallback(copy):
    got = read(copy, "version-2")
    assert (got["shows"], got["shows_line"], got["from_version"], got["picture"], got["regions"]) == ("plain", "Drawn from the plan", None, None, [])
    assert got["frame"] == "diagram" and got["frames"] == list(productdrawing.FRAMES) and got["sketch"] == {"state": "none"}
    assert [p["id"] for p in got["parts"]] == sorted(V2_TOP, key=str.casefold) and set(states(got).values()) == {"live"}
    assert validate_tree(got["tree"], V2_INIT, "diagram") == got["tree"]
    assert [b["text"] for b in got["tree"]["children"][1:]] == [p["title"] for p in got["parts"] if p["id"] != "groundwork"]
    assert got["can_record"] is False and got["can_record_why"]   # this copy has no running gatekeeper or helper slip
    json.dumps(got)


def test_a_part_with_no_builder_of_its_own_takes_its_nearest_nested_parts():
    helpers = [{"name": "far", "works": [{"choices": [{"id": "deep"}]}]}, {"name": "near", "works": [{"choices": [{"id": "mid2"}]}]},
               {"name": "own", "works": [{"choices": [{"id": "own-top"}]}]}]
    data = types.SimpleNamespace(change=lambda v: {"helpers": helpers})
    rows = [{"id": "top", "parent": None}, {"id": "mid1", "parent": "top"}, {"id": "mid2", "parent": "top"}, {"id": "deep", "parent": "mid1"},
            {"id": "own-top", "parent": None}, {"id": "own-kid", "parent": "own-top"}, {"id": "bare", "parent": None}]
    got = productdrawing._builders(data, "v", rows)
    assert got["top"] == "near" and got["mid1"] == "far" and got["own-top"] == "own" and "bare" not in got


def test_parts_carry_their_builder_and_parent(copy):
    got = read(copy, "version-1")
    by = {p["id"]: p for p in got["parts"]}
    assert set(by) == set(V1_TOP) | {"copy-alerts"}
    assert by["copy-alerts"]["parent"] == "background-saver" and by["history"]["parent"] is None
    assert all(set(p) == {"id", "title", "state", "builder", "parent"} for p in got["parts"])
    assert by["history"]["builder"] is None   # version-1 is replaced: nobody is shown as building under it
    v2 = {p["id"]: p for p in read(copy, "version-2")["parts"]}
    assert v2["history"]["builder"] == "matthew-codex-2" and v2["pins"]["builder"] == "emma-claude-2"
    assert v2["keyboard-row"]["builder"] is None and v2["groundwork"]["builder"] is None


def test_a_drawn_tree_is_shown_and_a_stored_tree_that_no_longer_fits_falls_back(copy):
    tree = productdrawing.fallback_tree("phone", "Clipboard", parts_of(*V2_TOP))
    tree["children"][1]["children"] = [{"type": "keyboard"}]
    draw(copy, 1, "version-2", tree, frame="phone")
    got = read(copy, "version-2")
    assert (got["shows"], got["frame"], got["from_version"], got["regions"]) == ("drawn", "phone", None, [])
    assert got["tree"] == tree and set(states(got).values()) == {"live"} and got["picture"] is None
    broken = productdrawing.fallback_tree("browser", "Clipboard", parts_of(*V2_TOP[:-1]))   # leaves a live part off
    draw(copy, 2, "version-2", broken, at="2026-11-28T10:05:00Z")
    got = read(copy, "version-2")   # the newest drawing is in force; it does not fit the version, so the plain fallback shows
    assert got["shows"] == "plain" and got["tree"]["children"][0]["text"] == "Clipboard" and got["from_version"] is None
    draw(copy, 3, "version-2", tree, frame="terminal", at="2026-11-28T10:06:00Z")   # a keyboard does not fit a terminal
    assert read(copy, "version-2")["shows"] == "plain"


def test_a_tampered_file_falls_back_too(copy):
    tree = productdrawing.fallback_tree("browser", "Clipboard", parts_of(*V2_TOP))
    draw(copy, 1, "version-2", tree)
    path = copy / "drawings" / f"{productdrawing.store_tree(copy, tree)}.json"
    path.write_bytes(b'{"type":"svg"}')
    assert read(copy, "version-2")["shows"] == "plain"


def test_a_picture_is_shown_with_its_boxes_and_the_unboxed_parts_are_not_placed(copy):
    pic = a_stored_picture(copy)
    boxes = [{"part": "history", "x": 0.1, "y": 0.2, "w": 0.3, "h": 0.4}, {"part": "pins", "x": 0, "y": 0, "w": 1, "h": 1}]
    draw(copy, 1, "version-2", source="picture", picture=pic, regions=boxes, frame="diagram")
    got = read(copy, "version-2")
    assert (got["shows"], got["tree"], got["regions"]) == ("picture", None, boxes)
    assert got["picture"] == {"hash": pic["hash"], "ext": "png", "url": f"/api/pictures/{pic['hash']}.png", "width": 30, "height": 20,
                              "at": got["picture"]["at"]}
    assert got["shows_line"] == "" and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", got["picture"]["at"])
    assert states(got) == {"history": "live", "pins": "live", "groundwork": "live", "keyboard-row": "not-placed", "laptop-link": "not-placed"}
    (copy / "pictures" / f"{pic['hash']}.png").unlink()   # a picture that is not here is never a broken image
    assert read(copy, "version-2")["shows"] == "plain"


def test_a_plan_change_shows_the_earlier_drawing_with_dropped_and_new_parts(copy, monkeypatch):
    tree = productdrawing.fallback_tree("browser", "Clipboard", [{"id": p, "title": p, "parent": None} for p in V1_TOP])
    draw(copy, 1, "version-1", tree)
    got = read(copy, "version-2")
    assert (got["shows"], got["from_version"], got["frame"], got["tree"]) == ("drawn", "version-1", "browser", tree)
    assert states(got) == {"groundwork": "live", "history": "live", "laptop-link": "live", "pins": "live", "keyboard-row": "not-placed",
                           "account-sign-in": "dropped", "background-saver": "dropped", "copy-alerts": "dropped"}
    assert {p["id"]: p["parent"] for p in got["parts"] if p["state"] == "dropped"} == {"account-sign-in": None, "background-saver": None,
                                                                                     "copy-alerts": "background-saver"}
    from gatekeeper import productsketch
    monkeypatch.setattr(productsketch, "status", lambda c, v: {"state": "running"}, raising=True)
    running_now = read(copy, "version-2")
    assert states(running_now)["keyboard-row"] == "being-drawn" and running_now["sketch"] == {"state": "running"}
    assert states(running_now)["history"] == "live"
    own = productdrawing.fallback_tree("browser", "Clipboard", parts_of(*V2_TOP))   # once version-2 has its own, it is in force
    draw(copy, 2, "version-2", own, at="2026-11-28T11:30:00Z")
    got = read(copy, "version-2")
    assert got["from_version"] is None and got["tree"] == own and "dropped" not in states(got).values()
    assert states(got)["keyboard-row"] == "live"


def test_a_plan_change_with_a_picture_marks_the_new_parts_and_unknown_versions_are_404(copy):
    pic = a_stored_picture(copy)
    boxes = [{"part": "account-sign-in", "x": 0, "y": 0, "w": 0.5, "h": 0.5}, {"part": "history", "x": 0.5, "y": 0.5, "w": 0.5, "h": 0.5}]
    draw(copy, 1, "version-1", source="picture", picture=pic, regions=boxes)
    got = read(copy, "version-2")
    assert got["shows"] == "picture" and got["from_version"] == "version-1" and got["regions"] == boxes
    assert states(got)["account-sign-in"] == "dropped" and states(got)["history"] == "live" and states(got)["keyboard-row"] == "not-placed"
    with PageData(copy) as data, pytest.raises(WriteError) as e:
        productdrawing.read(copy, data, "jonathan", "version-99")
    assert e.value.status == 404


def test_the_plain_fallbacks_frame_is_the_assistants_pick_when_it_is_built(copy, monkeypatch):
    from gatekeeper import productsketch
    seen = []
    monkeypatch.setattr(productsketch, "pick_frame", lambda statement, parts: seen.append((statement, [p["id"] for p in parts])) or "terminal")
    got = read(copy, "version-2")
    assert got["frame"] == "terminal" and got["tree"]["children"][0]["type"] == "prompt_line" and seen[0][1][0] == "groundwork"
    monkeypatch.setattr(productsketch, "pick_frame", lambda statement, parts: "hologram")   # not a frame: the diagram
    assert read(copy, "version-2")["frame"] == "diagram"


# ---- the two POST routes ------------------------------------------------------------------------

@pytest.fixture
def page(world, running, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "product_drawn")
    p = Page(world.laptop)
    yield p
    p.stop()


def v1_top(world):
    with PageData(world.laptop) as data:
        live = productdrawing._context(data, V1)["live"]
        return sorted(productdrawing._top_ids(live, V1))


def newest(page, what, check):
    """The drawing read once `check` holds of it: a write is seen by the page's read-only connection a moment later."""
    box = []
    def look():
        box[:] = [page.request("GET", f"/api/product/drawing?version={V1}")[2]]
        return check(box[0])
    wait_for(look, what)
    return box[0]


def test_the_frame_route_records_a_drawing_with_the_fallback_then_keeps_the_tree(world, page):
    top = v1_top(world)
    status, _, answer = page.request("POST", "/api/product/drawing/frame", {"version": V1, "frame": "phone"})
    assert status == 200 and answer["drawing"].startswith("productdrawing-laptop-"), answer
    got = newest(page, "the phone drawing", lambda g: g["shows"] == "drawn")
    assert got["frame"] == "phone" and productdrawing.tagged_parts(got["tree"]) == top
    assert got["can_record"] is True and got["can_record_why"] == ""
    tree = got["tree"]
    status, _, again = page.request("POST", "/api/product/drawing/frame", {"version": V1, "frame": "browser"})
    assert status == 200 and again["drawing"] != answer["drawing"]
    got = newest(page, "the browser drawing", lambda g: g["frame"] == "browser")   # two in one second: the later write is in force
    assert got["tree"] == tree   # the same tree under the new frame
    assert page.request("POST", "/api/product/drawing/frame", {"version": V1, "frame": "terminal"})[0] == 200
    after = newest(page, "the terminal drawing", lambda g: g["frame"] == "terminal")   # a card is not in a terminal: the fallback in that frame
    assert validate_tree(after["tree"], top, "terminal") == after["tree"] and after["tree"] != tree
    stored = productdrawing.read_file(world.laptop, f"{hashlib.sha256(productdrawing._compact(after['tree'])).hexdigest()}.json")
    assert stored is not None


def test_the_frame_route_refusals(world, page):
    post = lambda body, **kw: page.request("POST", "/api/product/drawing/frame", body, **kw)
    status, _, answer = post({"version": V1, "frame": "watch"})
    assert status == 422 and answer["ok"] is False and "frame" in answer["reason"]
    assert post({"version": V1})[0] == 422 and post({"version": 5, "frame": "phone"})[0] == 422
    assert post({"version": "version-nope", "frame": "phone"})[0] == 404
    assert post({"version": V1, "frame": "phone"}, origin=False)[0] == 403


def test_the_picture_route_records_a_picture_and_refuses_what_does_not_fit(world, page):
    from gatekeeper import pins
    top = v1_top(world)
    got = pictures.store_bytes(world.laptop, png(30, 20, shade=1))
    pic = pins.record_picture(world.laptop, hash=got["hash"], ext="png", width=30, height=20, source="pasted", by=PERSON, part=CHOICE_MATCH)
    unstored = a_picture(world, "zz")   # recorded, but its bytes are not a picture on this laptop
    post = lambda body: page.request("POST", "/api/product/drawing/picture", body)
    box = {"part": top[0], "x": 0.1, "y": 0.1, "w": 0.4, "h": 0.4}
    cases = [({"version": V1, "picture": pic, "regions": [{**box, "x": 0.7}]}, "edge"),
             ({"version": V1, "picture": pic, "regions": [{**box, "w": 1.5}]}, "0 to 1"),
             ({"version": V1, "picture": pic, "regions": [{**box, "x": "0.1"}]}, "0 to 1"),
             ({"version": V1, "picture": pic, "regions": [box, box]}, "only once"),
             ({"version": V1, "picture": pic, "regions": [{**box, "part": "choice-laptop-nowhere"}]}, "not a live top-level part"),
             ({"version": V1, "picture": pic, "regions": [{"part": top[0]}]}, "not {part"),
             ({"version": V1, "picture": pic, "regions": "x"}, "not a list"),
             ({"version": V1, "picture": V1, "regions": []}, "not a picture"),
             ({"version": V1, "picture": "picture-nope-1", "regions": []}, "not a picture"),
             ({"version": V1, "picture": unstored, "regions": []}, "not stored on this laptop"),
             ({"version": V1, "picture": pic}, "form expected")]
    for body, why in cases:
        status, _, answer = post(body)
        assert (status, answer["ok"]) == (422, False) and why in answer["reason"], (body, answer)
    assert post({"version": "version-nope", "picture": pic, "regions": []})[0] == 404
    assert page.request("POST", "/api/product/drawing/picture", {}, origin=False)[0] == 403
    assert page.request("GET", f"/api/product/drawing?version={V1}")[2]["shows"] == "plain"   # nothing was recorded
    status, _, answer = post({"version": V1, "picture": pic, "regions": [box]})
    assert status == 200 and answer["drawing"].startswith("productdrawing-laptop-"), answer
    got = newest(page, "the picture drawing", lambda g: g["shows"] == "picture")
    assert got["regions"] == [box] and got["picture"]["url"].startswith("/api/pictures/")
    assert states(got)[top[0]] == "live" and states(got)[top[1]] == "not-placed"
    status, _, answer = page.request("POST", "/api/product/drawing/frame", {"version": V1, "frame": "phone"})
    assert status == 422 and "no frame" in answer["reason"]


def test_a_page_with_no_person_refuses_both_writes(world, running, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RELATE_SWITCHES_ON", "product_drawn")
    p = Page(world.laptop, person=None)
    try:
        for path, body in (("/api/product/drawing/picture", {"version": V1, "picture": "p", "regions": []}),
                           ("/api/product/drawing/frame", {"version": V1, "frame": "phone"})):
            assert p.request("POST", path, body)[0] == 503
    finally:
        p.stop()


def test_the_graph_leaves_product_drawings_out(copy):
    tree = good(("history",))
    draw(copy, 1, "version-2", productdrawing.fallback_tree("browser", "C", parts_of(*V2_TOP)))
    with PageData(copy) as data:
        got = data.graph()
    assert "ProductDrawing" not in {i["kind"] for i in got["items"]} and not {"DRAWS", "DRAWN_ON"} & {l["link"] for l in got["links"]}
    assert "ProductDrawing" in __import__("gatekeeper.pagedata", fromlist=["x"]).PIN_KINDS and tree
