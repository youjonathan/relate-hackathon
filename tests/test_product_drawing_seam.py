"""The product drawn's seam (src/gatekeeper/productdrawing.py, drawingroutes.py, docs/product-drawing.md): the switch is shipped
off and last, switched off every drawing address answers like an unknown one and the Product screen is as it was, switched
on each route reaches its module, the kit and frame tables and the kind's fields and links are the contract, and
`record_drawing` writes a ProductDrawing through a real running gatekeeper and refuses a bad source or link."""

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from gatekeeper import design, hooks, pageserver, productdrawing, productsketch, schema, switches
from test_hooks import CHOICE_MATCH
from test_pagedata import make_copy
from test_pins_records import PERSON, a_picture, refused as pins_refused  # noqa: F401
from test_pins_routes import Page
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_talk_messages_records import query, with_agents, world  # noqa: F401  (fixtures)
from test_talk_records import V1

APP = Path(pageserver.__file__).parent / "app"
HASH = "ab" * 32
GETS = ("/api/product/drawing?version=version-laptop-v1", f"/api/drawings/{HASH}.json")
POSTS = (("/api/product/drawing/picture", {"version": "version-laptop-v1", "picture": "picture-laptop-1", "regions": []}),
         ("/api/product/drawing/frame", {"version": "version-laptop-v1", "frame": "phone"}))


@pytest.fixture
def copy(tmp_path):
    return make_copy(tmp_path / "copy")


@pytest.fixture
def on(copy, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "product_drawn")
    page = Page(copy)
    yield page
    page.stop()


@pytest.fixture
def no_person(copy, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "product_drawn")
    page = Page(copy, person=None)
    yield page
    page.stop()


def test_the_switch_is_shipped_on_and_before_the_live_one(monkeypatch):
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    shipped = json.loads(switches.FILE.read_text(encoding="utf-8"))
    assert list(shipped)[-8:] == ["product_drawn", "fresh_helper", "part_reports", "pins_options", "product_live", "signin_lines", "app_setup", "tabs_seven"] and shipped["product_drawn"] is True
    assert pageserver.switches()["product_drawn"] is True


def test_switched_off_every_drawing_address_answers_like_an_unknown_one(copy, product_drawn_off):
    page = Page(copy)
    try:
        assert pageserver.switches()["product_drawn"] is False
        for path in GETS:
            want = page.request("GET", "/api/nothing-here" + path[4:])
            got = page.request("GET", path)
            assert got[0] == 404 and got[0] == want[0] and got[2] == want[2], path
        for path, body in POSTS:
            want = page.request("POST", "/api/nothing-here" + path[4:], body)
            got = page.request("POST", path, body)
            assert got[0] == 405 and got[0] == want[0] and got[2] == want[2], path
    finally:
        page.stop()


def test_switched_on_every_route_reaches_its_module(on):
    """An unknown version or file is its plain 404 and a write for one is refused 404."""
    for path in GETS:
        status, _, body = on.request("GET", path)
        assert status == 404 and body != {"error": "not built yet"}, path
    for path, body in POSTS:
        status, _, answer = on.request("POST", path, body)
        assert status == 404 and answer["ok"] is False and answer["reason"], path


def test_a_read_without_a_version_is_refused_and_a_write_needs_the_pages_origin_and_a_person(on, no_person):
    assert on.request("GET", "/api/product/drawing")[0] == 400
    assert on.request("GET", "/api/product/drawing?version=NOT%20AN%20ID")[0] == 400
    path, body = POSTS[0]
    assert on.request("POST", path, body, origin=False)[0] == 403
    assert no_person.request("POST", path, body)[0] == 503


def test_the_drawing_file_route_names_only_a_hash_and_json(on):
    for path in (f"/api/drawings/{HASH}.svg", "/api/drawings/abc.json", f"/api/drawings/{HASH.upper()}.json", f"/api/drawings/../{HASH}.json"):
        assert on.request("GET", path)[0] == 404, path


def test_the_kit_and_the_frames_are_the_contract():
    assert productdrawing.FRAMES == ("phone", "browser", "desktop", "terminal", "diagram")
    assert productdrawing.FRAMES_EXTRA == ("android", "tablet", "windows")
    assert set(productdrawing.FRAME_BLOCKS) == set(productdrawing.ALL_FRAMES)
    for frame, allowed in productdrawing.FRAME_BLOCKS.items():
        assert set(allowed) <= set(productdrawing.BLOCKS), frame
    assert "keyboard" in productdrawing.FRAME_BLOCKS["phone"] and "keyboard" not in productdrawing.FRAME_BLOCKS["browser"]
    assert "prompt_line" in productdrawing.FRAME_BLOCKS["terminal"] and "prompt_line" not in productdrawing.FRAME_BLOCKS["phone"]
    assert "sidebar" not in productdrawing.FRAME_BLOCKS["phone"]
    assert (productdrawing.TEXT_MAX, productdrawing.ITEMS_MAX, productdrawing.DEPTH_MAX, productdrawing.BLOCKS_MAX,
            productdrawing.TREE_BYTES_MAX) == (120, 12, 4, 60, 20_000)


def test_the_kinds_links_and_slip_lines_are_the_contract():
    from gatekeeper import kinds, slips
    team = kinds.load(Path(__file__).resolve().parent.parent / "kinds" / "team.toml")
    assert set(team.fields[productdrawing.DRAWING]) == set(productdrawing.DRAWING_FIELDS)
    assert ("ProductDrawing", "Version") in team.links["DRAWS"] and ("ProductDrawing", "Picture") in team.links["DRAWN_ON"]
    assert productdrawing.DRAWING not in team.signed_kinds and not any(productdrawing.DRAWING in l for l in team.signed_links)
    assert not {"DRAWS", "DRAWN_ON"} & set(schema.SYSTEM_LINKS)
    for line in productdrawing.SLIP_LINES:
        slips.parse_grant(line, team)
    from gatekeeper import design, partreport   # the part reports' lines come after the product drawing's
    after = len(partreport.SLIP_LINES) + len(design.SLIP_LINES)
    assert hooks.SLIP_LINES[-after - len(productdrawing.SLIP_LINES):-after] == productdrawing.SLIP_LINES


def test_the_product_screen_hook_is_one_if_that_leaves_the_switch_off_page_alone():
    product = (APP / "screen-product.js").read_text(encoding="utf-8")
    assert sum("product_drawn" in line for line in product.splitlines()) == 1 and "App.switchOn('product_drawn')" in product
    drawn = (APP / "screen-product-drawn.js").read_text(encoding="utf-8")
    assert "window.App.productDrawn" in drawn and "return false" in drawn
    index = (APP / "index.html").read_text(encoding="utf-8")
    assert "/app/screen-product-drawn.js" in index and "/app/screen-product-drawn.css" in index
    assert pageserver.APP_FILES["screen-product-drawn.js"] == "text/javascript" and pageserver.APP_FILES["screen-product-drawn.css"] == "text/css"


# ---- record_drawing, through a real running gatekeeper ------------------------------------------------------------------

def tree_hash(tag="a") -> str:
    return hashlib.sha256(b"{}" + tag.encode()).hexdigest()


@pytest.fixture
def running(world, ups):  # noqa: F811
    return with_agents(world, ups)[0]


def refused(world, **kw):
    args = dict(version=V1, source="drawn", frame="phone", hash=tree_hash(), ext="json", regions=[CHOICE_MATCH], by=PERSON)
    with pytest.raises(productdrawing.ProductDrawingError) as e:
        productdrawing.record_drawing(world.laptop, **{**args, **kw})
    assert "\n" not in str(e.value) and "Traceback" not in str(e.value)
    return str(e.value)


def test_a_drawn_tree_is_recorded_as_a_drawing_that_draws_a_version(world, running):
    ok, why = productdrawing.may_record(world.laptop)
    assert ok, why
    did = productdrawing.record_drawing(world.laptop, version=V1, source="drawn", frame="phone", hash=tree_hash(), ext="json",
                                        regions=[CHOICE_MATCH], by=PERSON)
    assert did.startswith("productdrawing-laptop-")
    assert query(world.laptop, "MATCH (d:ProductDrawing {id: $i})-[:DRAWS]->(v:Version) RETURN v.id AS v, d.source AS s, d.hash AS h, "
                 "d.ext AS e, d.frame AS f, d.regions AS r, d.by AS b", i=did) == [
        {"v": V1, "s": "drawn", "h": tree_hash(), "e": "json", "f": "phone", "r": json.dumps([CHOICE_MATCH]), "b": PERSON}]


def test_a_picture_drawing_is_drawn_on_its_picture_with_its_boxes(world, running):
    pic = a_picture(world)
    boxes = [{"part": CHOICE_MATCH, "x": 0.1, "y": 0.25, "w": 0.5, "h": 0.5}]
    did = productdrawing.record_drawing(world.laptop, version=V1, source="picture", frame="browser", hash=tree_hash("p"), ext="png",
                                        regions=boxes, by=PERSON, picture=pic)
    assert query(world.laptop, "MATCH (d:ProductDrawing {id: $i})-[:DRAWN_ON]->(p:Picture) RETURN p.id AS p", i=did) == [{"p": pic}]
    [row] = query(world.laptop, "MATCH (d:ProductDrawing {id: $i}) RETURN d.regions AS r", i=did)
    assert json.loads(row["r"]) == boxes


def test_a_bad_source_link_or_value_is_refused_with_nothing_recorded(world, running):
    pic = a_picture(world)
    assert "source is not one of drawn, picture" in refused(world, source="plain")
    assert "frame is not one of" in refused(world, frame="watch")
    assert "hash is not 64" in refused(world, hash="abc")
    assert "not json" in refused(world, ext="png")
    assert "not png or jpg" in refused(world, source="picture", ext="json", picture=pic, regions=[])
    assert "needs the picture" in refused(world, source="picture", ext="png", regions=[])
    assert "is not drawn on a picture" in refused(world, picture=pic)
    assert "is not a signed version" in refused(world, version=CHOICE_MATCH)
    assert "is not a picture" in refused(world, source="picture", ext="png", regions=[], picture=V1)
    assert "past the picture's edge" in refused(world, source="picture", ext="png", picture=pic,
                                                regions=[{"part": CHOICE_MATCH, "x": 0.5, "y": 0, "w": 0.6, "h": 0.1}])
    assert "longer than the 2000" in refused(world, regions=[f"choice-laptop-{i:040d}" for i in range(40)])
    assert query(world.laptop, "MATCH (d:ProductDrawing) RETURN d.id AS i") == []


def test_without_the_kinds_or_a_running_gatekeeper_nothing_is_recorded(world):
    assert "not running" in refused(world)


def test_a_failing_start_never_stops_the_read(on, monkeypatch, capsys):
    def boom(*args):
        raise RuntimeError("secret detail")
    monkeypatch.setattr(productsketch, "maybe_start", boom)
    status, _, body = on.request("GET", "/api/product/drawing?version=version-2")
    assert status == 200 and isinstance(body, dict)
    out = capsys.readouterr().out
    assert "RuntimeError" in out and "secret detail" not in out
