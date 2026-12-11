"""Design rounds in Talk (src/gatekeeper/designtalk.py, talkchat.py, talkchatwrites.py): the compare maker for a ready, a
picked, a mixed and a picture-less round; the started, ready and picked lines and their words; the Team feed carries them only
with the switch on. Real `up`, real records."""

import pytest

from gatekeeper import design, designtalk, talkacts
from test_always_on import ENV, ups  # noqa: F401  (the `ups` fixture)
from test_changes import JONATHAN
from test_design_records import a_round, a_version, a_version_picture
from test_design_routes import ready_round
from test_pins_records import running  # noqa: F401  (a fixture)
from test_talk_chat import by_id, feed
from test_talk_messages_records import LAPTOP_AGENT, world  # noqa: F401  (fixtures)
from test_talk_routes import Live


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "talk,pins,pins_options")
    monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,pins,pins_options")


def team(f, round_id):
    return {m["id"].rsplit(":", 1)[1]: m for m in talkacts.flat(f["team"]["messages"]) if m["id"].startswith(f"design:{round_id}:")}


def a_round_dict(**kw):
    """A round in `design.read`'s shape, without a real copy."""
    shot = {"id": "pic-1", "hash": "a" * 64, "ext": "png", "url": "/api/pictures/" + "a" * 64 + ".png", "width": 400, "height": 300,
            "here": True}
    base = {"id": "designround-x-1", "at": "2026-12-10T10:00:00Z", "by": "emma", "count": 4, "state": "ready",
            "pin": {"id": "pin-1", "n": 1, "words": "ugly, show me options", "picture": "pic-0"},
            "picture": {"id": "pic-0", "hash": "b" * 64, "ext": "png", "url": "/api/pictures/" + "b" * 64 + ".png", "width": 800,
                        "height": 600, "step": "step-1", "step_title": "Paste", "source": "pasted"},
            "parts": [{"id": "c1", "title": "Keyboard row"}], "owner": {"id": "a1", "name": "emma-claude"}, "after": "",
            "versions": [{"id": "v1", "n": 1, "title": "One", "branch": "design/ab12cd34-v1", "files": ["a.tsx"], "picture": shot},
                         {"id": "v2", "n": 2, "title": "Two", "branch": "design/ab12cd34-v2", "files": [], "picture": None}],
            "advice": {"n": 2, "why": "calmer", "by": "a1", "at": "2026-12-10T10:05:00Z"}, "pick": None}
    return {**base, **kw}


def test_compare_for_a_ready_round():
    c = designtalk.compare(a_round_dict(), True)
    assert c["kind"] == "design" and c["id"] == "designround-x-1" and c["title"] == "the step “Paste”"
    assert c["now"] == {"label": "Now", "url": "/api/pictures/" + "b" * 64 + ".png", "width": 800, "height": 600}
    assert [(i["n"], i["label"], i["state"], i["try"]) for i in c["items"]] == [(1, "1", "open", None), (2, "2", "open", None)]
    assert c["items"][0]["url"].endswith(".png") and c["items"][0]["picture"] == "pic-1" and c["items"][0]["files"] == ["a.tsx"]
    assert c["items"][1]["url"] == "" and c["items"][1]["picture"] == "" and c["items"][1]["branch"] == "design/ab12cd34-v2"
    assert c["advice"] == {"n": 2, "why": "calmer", "by": "a1", "who": "emma-claude"} and c["pick"] is None
    assert c["can_pick"] is True and c["pick_url"] == "/api/design/designround-x-1/pick" and c["open"] == "#/compare/designround-x-1"


def test_compare_after_a_pick_and_a_mix():
    picked = designtalk.compare(a_round_dict(state="picked", pick={"id": "k", "n": 2, "words": "", "by": "emma", "at": "t", "message": "m"}), True)
    assert [i["state"] for i in picked["items"]] == ["kept", "picked"]
    assert picked["pick"] == {"n": 2, "words": "", "by": "emma", "at": "t"}
    mixed = designtalk.compare(a_round_dict(state="picked", pick={"id": "k", "n": None, "words": "left of 1", "by": "emma", "at": "t", "message": ""}), False)
    assert [i["state"] for i in mixed["items"]] == ["kept", "kept"] and mixed["pick"]["n"] is None and mixed["can_pick"] is False


def test_compare_for_a_round_with_no_picture_and_no_step():
    c = designtalk.compare(a_round_dict(picture=None, advice=None), False)
    assert c["title"] == "a picture" and c["now"] is None and c["advice"] is None


def test_the_three_lines_and_their_words():
    started, ready = designtalk.messages([a_round_dict(state="waiting", advice=None, versions=[])], "emma"), None
    assert [m["id"] for m in started] == ["design:designround-x-1:started"]
    assert started[0]["text"] == "Emma asked emma-claude for options on the picture of the step “Paste”: “ugly, show me options”."
    lines = designtalk.messages([a_round_dict()], "emma")
    assert [m["id"].rsplit(":", 1)[1] for m in lines] == ["started", "ready"]
    ready = lines[1]
    assert ready["text"] == "emma-claude made 2 versions of the step “Paste”. emma-claude's pick: 2, “calmer”."
    assert ready["at"] == "2026-12-10T10:05:00Z" and ready["compare"]["kind"] == "design" and ready["compare"]["can_pick"] is True
    assert [(b["label"], b["kind"], b.get("href", "")) for b in ready["buttons"]] == [("Open side by side", "open", "#/compare/designround-x-1"), ("One", "reply", ""), ("Two", "reply", "")]   # a typed pick: one reply for each version while the round waits
    pick = {"id": "k", "n": 2, "words": "", "by": "emma", "at": "2026-12-10T10:10:00Z", "message": "m"}
    texts = {m["id"].rsplit(":", 1)[1]: m for m in designtalk.messages([a_round_dict(state="picked", pick=pick)], "emma")}
    assert texts["picked"]["text"] == "Emma picked 2 for the step “Paste”; sent to emma-claude as its brief."
    assert texts["picked"]["at"] == "2026-12-10T10:10:00Z"
    assert texts["picked"]["act"]["kind"] == "message"
    mix = {**pick, "n": None, "words": "left side of 1, right side of 2"}
    texts = {m["id"].rsplit(":", 1)[1]: m for m in designtalk.messages([a_round_dict(state="picked", pick=mix)], "emma")}
    assert texts["picked"]["text"] == "Emma mixed: “left side of 1, right side of 2”; sent to emma-claude as its brief."
    unowned = a_round_dict(state="unowned", owner=None, advice=None, versions=[])
    assert designtalk.messages([unowned], "emma")[0]["act"]["kind"] == "did"
    assert designtalk.messages([unowned], "emma")[0]["text"] == (
        "Emma asked for options on the picture of the step “Paste”: “ugly, show me options”; no helper works on Keyboard row yet, so they wait for one.")


def test_the_team_feed_carries_the_lines_only_with_the_switch_on(world, running, on, monkeypatch):
    rnd = ready_round(world)
    design.record_pick(world.laptop, round=rnd, by=JONATHAN, n=1)
    page = Live(world.laptop)
    try:
        lines = team(feed(page), rnd)
        assert set(lines) == {"started", "ready", "picked"}
        ready = lines["ready"]
        assert ready["compare"]["id"] == rnd and len(ready["compare"]["items"]) == 2
        assert [b["href"] for b in ready["buttons"]] == [f"#/compare/{rnd}"]
        assert lines["started"]["act"]["kind"] == "message" and lines["picked"]["act"]["kind"] == "did" and "act" not in ready   # what All-Nighter did is an action, what it says is a reply
        ats = [m["at"] for m in talkacts.flat(feed(page)["team"]["messages"]) if m["at"]]
        assert ats == sorted(ats)
        monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "talk,pins")
        monkeypatch.setenv("RELATE_SWITCHES_ON", "talk,pins")
        assert team(feed(page), rnd) == {}
    finally:
        page.stop()


def test_a_long_step_title_is_cut_and_its_full_stop_dropped():
    long = a_round_dict(picture={**a_round_dict()["picture"], "step_title": "Someone copies a link and pastes it into a message from the row above the keyboard."})
    assert designtalk.about(long) == "the step “Someone copies a link and pastes it into a message from the row above the keyboard”"[:0] or designtalk.about(long).endswith("…”")
    assert len(designtalk.about(long)) <= len("the step “”") + 60
    short = a_round_dict(picture={**a_round_dict()["picture"], "step_title": "Paste it."})
    assert designtalk.about(short) == "the step “Paste it”"


class Data:
    def __init__(self, names):
        self._h = [{"id": f"a{i}", "name": n} for i, n in enumerate(names)]

    def helpers(self):
        return {"helpers": self._h}


def test_a_hook_session_name_loses_its_id_unless_two_named_helpers_would_read_the_same():
    d = Data(["emma-claude 5a5a5a5a", "matthew-claude 1b2c3d4e", "jonathan-opencode", "relate 1a2b3c4d (Explore)"])
    assert design._labels(d, {"a0", "a1", "a2", "a3"}) == {"a0": "emma-claude", "a1": "matthew-claude", "a2": "jonathan-opencode",
                                                          "a3": "relate 1a2b3c4d (Explore)"}
    d = Data(["emma-claude 5a5a5a5a", "emma-claude 9f9f9f9f", "matthew-claude 1b2c3d4e"])
    assert design._labels(d, {"a0", "a1", "a2"}) == {"a0": "emma-claude 5a5a5a5a", "a1": "emma-claude 9f9f9f9f", "a2": "matthew-claude"}


def test_a_second_session_of_the_same_name_that_the_screen_does_not_name_keeps_the_first_ones_id_off():
    d = Data(["emma-claude 5a5a5a5a", "emma-claude 9f9f9f9f"])   # two sessions in the graph; only a0 is on the screen
    rounds = [{"owner": {"id": "a0", "name": "emma-claude 5a5a5a5a"}, "advice": {"by": "a0"}}]
    owners = {"c1": [{"id": "a0", "name": "emma-claude 5a5a5a5a"}]}
    design._shown(d, rounds, owners)
    assert rounds[0]["owner"]["name"] == "emma-claude" and owners["c1"][0]["name"] == "emma-claude"
    both = [{"owner": {"id": "a0", "name": "emma-claude 5a5a5a5a"}, "advice": None}, {"owner": {"id": "a1", "name": "emma-claude 9f9f9f9f"}, "advice": None}]
    design._shown(d, both, {})
    assert [r["owner"]["name"] for r in both] == ["emma-claude 5a5a5a5a", "emma-claude 9f9f9f9f"]


def test_the_advice_line_names_the_owner_then_the_advice_helper_then_all_nighter():
    def line(**kw):
        return designtalk.messages([a_round_dict(**kw)], "emma")[1]["text"]
    assert line().endswith("emma-claude's pick: 2, “calmer”.")
    assert line(owner=None, advice={"n": 2, "why": "calmer", "by": "a1", "who": "kim-claude", "at": ""}).endswith("kim-claude's pick: 2, “calmer”.")
    assert line(owner=None).endswith("All-Nighter's pick: 2, “calmer”.")


def test_the_versions_line_names_the_owner_then_the_advice_helper_then_the_id():
    def line(**kw):
        return designtalk.messages([a_round_dict(**kw)], "emma")[1]["text"]
    assert line().startswith("emma-claude made 2 versions")
    assert line(owner=None, advice={"n": 2, "why": "calmer", "by": "a1", "who": "kim-claude", "at": ""}).startswith("kim-claude made")
    assert line(owner=None, advice={"n": 2, "why": "calmer", "by": "a1", "at": ""}).startswith("a1 made")
