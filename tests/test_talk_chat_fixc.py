"""Review fixes of the chat feed, third round (docs/talk.md): a kept news line sits in You by its own time, "and N more"
and the lines behind it survive a read, a hand-off is drawn only under the tap that made it, a malformed kept entry is
dropped when the file is read, and the 100-line cap on kept news.

Page servers run in this process on a port the system gives (never 8770); the model is the stand-in on 127.0.0.1."""

import json

from gatekeeper import handout, talkchat, talknext, talknextwrites
from test_talk_chat import feed, full, fullpage, reply  # noqa: F401
from test_talk_records import world  # noqa: F401
from test_talk_routes import Live, example, page, standin  # noqa: F401


def inputs(state, turns=(), handed=(), news=None, people=("maya",)):
    return talkchat.Inputs(person="maya", turns=list(turns), state=state, found=None, news=news, take=None, handed=list(handed),
                           people=list(people), decided={"count": 0})


def own_turn(id_, at, asked, answer):
    return {"id": id_, "at": at, "by": "maya", "asked": asked, "kind": "asked", "for": ["maya"], "status": "ready", "answered": True,
            "sentences": [{"text": answer, "rests": []}], "rests_on": []}


# ---- finding 1: kept news sits in You by its own time ---------------------------------------------------------------

def test_a_kept_news_line_sits_among_the_persons_own_turns_by_its_time():
    state = talkchat.empty_state()
    state["news"] = [{"id": "news:old", "at": "2026-11-28T10:00:00Z", "text": "Priya claimed Texts.", "note": "", "buttons": []},
                     {"id": "news:mid", "at": "2026-11-28T14:30:00Z", "text": "A change was made.", "note": "", "buttons": []},
                     {"id": "news:late", "at": "2026-11-28T16:00:00Z", "text": "Theo said hello.", "note": "", "buttons": []}]
    turns = [own_turn("talkturn-maya-1", "2026-11-28T14:00:00Z", "Who is free?", "Priya is free.")]
    texts = [m["text"] for m in talkchat.build(inputs(state, turns))["you"]["messages"]]
    assert texts == ["Priya claimed Texts.", "Who is free?", "Priya is free.", "A change was made.", "Theo said hello."], texts


# ---- finding 2: "and N more" and the lines behind it survive a read ---------------------------------------------------

def seven(monkeypatch, summary=None):
    lines = [{"id": f"event-{i}", "kind": "k", "item": "i", "line": f"Thing {i} happened.", "at": f"2026-11-28T11:0{i}:00Z", "check": ""}
             for i in range(7)]
    real = talknext.news

    def news(data, person, looked_at, project=None):
        found = real(data, person, looked_at, project)
        mine = [l for l in lines if l["at"] > (looked_at or "")]
        return {"lines": mine, "total": len(mine)}
    monkeypatch.setattr(talknext, "news", news)
    monkeypatch.setattr(talknextwrites.TalkNextWrites, "summary", lambda self, lines: summary or {"state": "working"})


def news_of(f):
    return [(m["id"], m["text"]) for m in f["you"]["messages"] if m["id"].startswith("news:")]


def test_the_and_more_line_and_the_lines_behind_it_stay_after_a_read_and_a_later_summary_still_shows(fullpage, monkeypatch):
    seven(monkeypatch)
    before = news_of(feed(fullpage))
    assert [t for _, t in before] == ["Thing 3 happened.", "Thing 4 happened.", "Thing 5 happened.", "Thing 6 happened.", "and 3 more"]
    status, got = fullpage.post("/api/talk/chat/read", {"conversation": "you"})
    assert status == 200 and got["you"]["unread"] == 0
    assert news_of(feed(fullpage)) == before                                   # the same lines, "and 3 more" included
    assert talknext.read_state(fullpage.copy, "maya")["looked_at"] == ""        # nothing behind it was passed over
    ready = {"state": "ready", "sentences": [{"text": "Seven things happened.", "rests": ["n1"]}], "lines": []}
    monkeypatch.setattr(talknextwrites.TalkNextWrites, "summary", lambda self, lines: ready)
    got = feed(fullpage)["you"]
    assert [m["text"] for m in got["messages"] if m["id"].startswith("news:summary:")] == ["Seven things happened."]
    assert got["unread"] == 1                                                    # the summary is new, as it is today
    assert fullpage.post("/api/talk/chat/read", {"conversation": "you"})[0] == 200
    assert talknext.read_state(fullpage.copy, "maya")["looked_at"] == "2026-11-28T11:06:00Z"   # a summed-up rest is passed over as today


# ---- finding 3: a hand-off is drawn only under the tap that made it --------------------------------------------------

def test_another_persons_hand_off_is_not_drawn_under_this_persons_earlier_tap():
    state = talkchat.empty_state()
    q = {"id": "take:texts:q", "text": "priya-claude is free. Who takes Texts?", "note": "", "to": ""}
    state["replies"] = [{"id": "talkturn-laptop-1", "conv": "team", "at": "2026-11-28T11:00:00Z", "text": "priya-claude", "before": [q],
                         "after": ["handed:texts#handout-1"]}]
    theo_tap = {"id": "talkturn-theo-2", "at": "2026-11-28T12:00:00Z", "by": "theo", "asked": "theo-codex-1", "kind": "reply", "for": [],
                "status": "ready"}
    handed = [{"part": "texts", "title": "Texts", "laptop": "theo", "helper": "theo-codex-1", "at": "2026-11-28T12:00:00Z",
               "by": "theo", "brief": "", "handout": "handout-2"}]
    texts = [m["text"] for m in talkchat.build(inputs(state, [theo_tap], handed, people=["maya", "theo"]))["team"]["messages"]]
    assert texts == ["priya-claude is free. Who takes Texts?", "priya-claude", "theo-codex-1",
                     "Handed Texts to theo's laptop, where theo-codex-1 is free."], texts
    # the hand-off that tap did make still goes right under it
    handed[0]["handout"] = "handout-1"
    texts = [m["text"] for m in talkchat.build(inputs(state, [theo_tap], handed, people=["maya", "theo"]))["team"]["messages"]]
    assert texts[:3] == ["priya-claude is free. Who takes Texts?", "priya-claude", "Handed Texts to theo's laptop, where theo-codex-1 is free."]


def test_a_tap_keeps_the_id_of_the_hand_off_it_made_and_a_new_brief_keeps_it_current(fullpage, monkeypatch):
    held, made = {}, []

    def record(root, part, laptop, why, **k):
        made.append(f"handout-maya-{len(made) + 1:016x}")
        held[part] = {"handout": made[-1], "laptop": laptop, "by": "maya", "why": why, "at": "2026-11-28T12:00:00Z", "brief": k.get("brief") or ""}
        return made[-1]
    monkeypatch.setattr("gatekeeper.talkchatwrites.handout.record", record)
    monkeypatch.setattr(handout, "current", lambda data: held)
    q = next(m for m in feed(fullpage)["team"]["messages"] if m["id"].endswith(":q") and m["id"].startswith("take:"))
    assert reply(fullpage, q["id"], "helper:agent-priya-claude1")[0] == 200
    (tap,) = [r for r in talkchat.read_state(fullpage.copy, "maya")["replies"] if r["after"]]
    part, _, hid = tap["after"][0].partition("#")
    assert part.startswith("handed:") and hid == made[0]
    handed = next(m for m in feed(fullpage)["team"]["messages"] if m["id"] == part)
    assert reply(fullpage, handed["id"], "brief", "A new brief.")[0] == 200
    (tap,) = [r for r in talkchat.read_state(fullpage.copy, "maya")["replies"] if r["after"]]
    assert tap["after"][0] == part + "#" + made[1]
    team = [m["id"] for m in feed(fullpage)["team"]["messages"]]
    assert team.count(part) == 1 and team.index(part) == next(i for i, m in enumerate(team) if m.startswith(tap["id"])) + 1


# ---- finding 4: a malformed kept entry never stops the chat ----------------------------------------------------------

def test_a_malformed_kept_entry_is_dropped_when_the_file_is_read_and_the_next_write_heals_the_file(fullpage):
    path = talkchat._state_path(fullpage.copy, "maya")
    path.parent.mkdir(parents=True, exist_ok=True)
    good = {"id": "news:ok", "at": "2026-11-28T10:00:00Z", "text": "Fine line.", "note": "", "buttons": []}
    path.write_text(json.dumps({
        "news": [{}, {"id": "news:n", "at": 5, "text": "x"}, {"id": 3, "at": "a", "text": "x"}, "text", good,
                 {**good, "id": "news:b", "buttons": [{"id": "later"}, 7, {"id": "go", "label": "Go", "kind": "reply"}]}],
        "replies": [{}, {"id": "r", "at": None, "text": "x"}, {"id": "talkturn-x", "at": "2026-11-28T09:00:00Z", "text": "tap", "after": [{}, "a"],
                                                              "before": [{"id": 1}, {"id": "b", "text": "was"}]}],
        "said": [{"id": "said:x", "conv": "team", "at": 4, "text": "x"}, {"id": "said:y", "conv": "nope", "at": "a", "text": "x"}]}), encoding="utf-8")
    state = talkchat.read_state(fullpage.copy, "maya")
    assert [n["id"] for n in state["news"]] == ["news:ok", "news:b"] and state["news"][1]["buttons"] == [{"id": "go", "label": "Go", "kind": "reply"}]
    assert [r["id"] for r in state["replies"]] == ["talkturn-x"] and state["replies"][0]["after"] == ["a"]
    assert state["replies"][0]["before"] == [{"id": "b", "text": "was", "note": "", "to": ""}] and state["said"] == []
    texts = [m["text"] for m in feed(fullpage)["you"]["messages"]]
    assert "Fine line." in texts
    assert fullpage.post("/api/talk/chat/read", {"conversation": "you"})[0] == 200
    healed = json.loads(path.read_text(encoding="utf-8"))
    assert all(isinstance(n["at"], str) for n in healed["news"]) and {n["id"] for n in healed["news"]} >= {"news:ok", "news:b"}
    assert healed["replies"] == [] or all(isinstance(r["at"], str) for r in healed["replies"])
    path.write_text("not json", encoding="utf-8")                                # a file that is not JSON still resets
    assert talkchat.read_state(fullpage.copy, "maya") == talkchat.empty_state() and feed(fullpage)["you"]["messages"] is not None
