"""The live Product frame in Talk (src/gatekeeper/talknext.py `live_events`, talkchat.py, docs/product-live.md, "Talk"): what was
found for the product, what is missing, and when the frame began showing it live are fixed-word lines in You (and so in
"Since you last looked"), read from this laptop's own `<copy>/live/state.json`; nothing recorded, nothing sent to a model; with
either switch off nothing of `live/` is read. Real page servers in this process on a port the system gives (never 8770)."""

import json
from types import SimpleNamespace
from pathlib import Path

import pytest

from gatekeeper import productlive, talkacts, talknext
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_talk_chat import feed
from test_talk_messages_records import world, with_agents  # noqa: F401  (fixtures)
from test_talk_routes import Live

FOUND_AT, LIVE_AT = "2026-12-10T18:00:00Z", "2026-12-10T18:05:00Z"
FOUND = {"kind": "cli", "how": "tool", "source": 'package.json "bin" clip', "name": "clip", "frame": "terminal", "missing": ""}
STATE = {"found": FOUND, "found_at": FOUND_AT, "live_at": LIVE_AT, "live_shows": "live-cli"}


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "talk,product_drawn,product_live")
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,product_drawn,product_live")


def write_state(copy, state):
    d = productlive.state_dir(copy)
    d.mkdir(parents=True, exist_ok=True)
    (d / "state.json").write_text(state if isinstance(state, str) else json.dumps(state), encoding="utf-8")


def live_lines(f, conv="you"):
    return [m for m in talkacts.flat(f[conv]["messages"]) if m["id"].startswith("news:productlive:")]


def test_found_and_live_lines_in_you_by_their_times(world, ups, on):
    with_agents(world, ups)
    write_state(world.laptop, STATE)
    page = Live(world.laptop)
    try:
        f = feed(page)
        found, live = live_lines(f)
        assert found["id"] == f"news:productlive:found:{FOUND_AT}" and found["at"] == FOUND_AT
        assert found["text"] == ("Product: found the command-line tool clip (package.json \"bin\" clip). "
                                 "Not the right one? Name it in .all-nighter/product.toml in the project.")
        assert live["id"] == f"news:productlive:live:{LIVE_AT}" and live["at"] == LIVE_AT
        assert live["text"] == "The Product screen now shows clip running live (command-line tool). The drawing is one tap away."
        assert [(b["id"], b["label"], b["kind"], b.get("href")) for b in live["buttons"]] == [
            ("product", "Open Product", "open", "#/product"), ("later", "Later", "reply", None)]
        assert not found["buttons"]
        ats = [m["at"] for m in talkacts.flat(f["you"]["messages"]) if m["at"]]
        assert ats == sorted(ats)
        assert live_lines(f, "team") == []   # this laptop's own: not in Team
    finally:
        page.stop()


def test_a_missing_tool_is_said_and_the_frame_falls_back(world, ups, on):
    with_agents(world, ups)
    write_state(world.laptop, {**STATE, "live_at": None, "live_shows": None,
                               "found": {**FOUND, "kind": "phone-web", "name": "Clipboard", "missing": "the Flutter SDK isn't installed on this laptop"}})
    page = Live(world.laptop)
    try:
        found, missing = live_lines(feed(page))
        assert found["text"].startswith("Product: found the phone app's web build Clipboard (")
        assert missing["id"] == f"news:productlive:missing:{FOUND_AT}" and missing["at"] == FOUND_AT
        assert missing["text"] == ("Product: Clipboard can't run on this laptop: the Flutter SDK isn't installed on this laptop. "
                                   "The Product screen shows the drawing.")
    finally:
        page.stop()


def test_the_kind_words(world, on):
    for kind, word in (("website", "website"), ("phone-web", "phone app's web build"), ("desktop-web", "desktop app's page")):
        [e, *_] = _events(world, {**STATE, "found": {**FOUND, "kind": kind}})
        assert f"found the {word} clip" in e["line"]


def _events(world, state):
    write_state(world.laptop, state)
    return talknext.live_events(SimpleNamespace(root=world.laptop))


def test_the_ids_are_stable_and_later_and_read_work(world, ups, on):
    with_agents(world, ups)
    write_state(world.laptop, STATE)
    page = Live(world.laptop)
    try:
        a, b = feed(page), feed(page)
        assert [m["id"] for m in live_lines(a)] == [m["id"] for m in live_lines(b)] and len(live_lines(b)) == 2
        assert [m["id"] for m in live_lines(a)] == [f"news:productlive:found:{FOUND_AT}", f"news:productlive:live:{LIVE_AT}"]
        write_state(world.laptop, {**STATE, "live_at": None, "live_shows": None})   # stopped: the live line goes, the found line stays
        assert [m["id"] for m in live_lines(feed(page))] == [f"news:productlive:found:{FOUND_AT}"]
    finally:
        page.stop()


def test_a_missing_or_broken_file_gives_no_line_and_no_error(world, ups, on):
    with_agents(world, ups)
    page = Live(world.laptop)
    try:
        assert live_lines(feed(page)) == []   # no file
        for bad in ("{not json", "[]", "null", json.dumps({"found": "x", "found_at": 5, "live_at": [], "live_shows": "nope"}),
                    json.dumps({"found": {"kind": "cli"}, "found_at": FOUND_AT})):
            write_state(world.laptop, bad)
            assert live_lines(feed(page)) == []
    finally:
        page.stop()


def test_with_a_switch_off_there_are_no_lines_and_the_file_is_not_read(world, ups, monkeypatch, product_drawn_off):   # the shipped file has product_drawn on; this test states it off itself
    with_agents(world, ups)
    write_state(world.laptop, STATE)
    reads = []
    real = Path.read_text

    def spy(self, *a, **k):
        reads.append(str(self))
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", spy)
    for on_names in ("talk", "talk,product_live", "talk,product_drawn"):   # product_live needs product_drawn too (off here, from the fixture)
        monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", on_names)
        monkeypatch.setenv("RELATE_SWITCHES_ON", on_names)
        page = Live(world.laptop)
        try:
            assert live_lines(feed(page)) == []
        finally:
            page.stop()
        assert not [r for r in reads if r.endswith("live/state.json")], on_names


def test_nothing_is_recorded(world, ups, on):
    with_agents(world, ups)
    write_state(world.laptop, STATE)
    def size():
        return sorted((str(p.relative_to(world.laptop)), p.stat().st_size) for p in Path(world.laptop).rglob("*")
                      if p.is_file() and "live" not in p.relative_to(world.laptop).parts and "talk" not in p.relative_to(world.laptop).parts)
    before = size()
    page = Live(world.laptop)
    try:
        assert len(live_lines(feed(page))) == 2
        feed(page)
    finally:
        page.stop()
    assert size() == before


def test_the_old_summary_path_never_carries_the_lines(world, ups, on):
    with_agents(world, ups)
    """The lines are fixed words for the person: `talknext.news` without the chat's own read (the path that can ask a model
    for a summary) leaves them out."""
    from gatekeeper.pagedata import PageData
    write_state(world.laptop, STATE)
    found = talknext.news(PageData(world.laptop), "jonathan", "")
    assert not [l for l in found["lines"] if l["id"].startswith("productlive:")]
    kept = talknext.news(PageData(world.laptop), "jonathan", "", None, set())
    assert [l["id"] for l in kept["lines"] if l["id"].startswith("productlive:")] == [f"productlive:found:{FOUND_AT}", f"productlive:live:{LIVE_AT}"]
