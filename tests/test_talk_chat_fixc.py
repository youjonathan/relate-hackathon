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


# ---- "and N more": a read keeps what it showed, moves `looked_at` only past what was met, and the rest comes next -------------

def lines_of(n, base=0):
    return [{"id": f"event-{i:02d}", "kind": "k", "item": "i", "line": f"Thing {i} happened.", "at": f"2026-11-28T{11 + i // 60:02d}:{i % 60:02d}:00Z",
             "check": ""} for i in range(base, n)]


def patch_news(monkeypatch, count, summary=None, shown_cap=None):
    """The news reads `count[0]` lines; the summary is `summary(lines)` (default: none, as with no key)."""
    real = talknext.news

    def news(data, person, looked_at, project=None, skip=()):
        real(data, person, looked_at, project, skip)
        mine = [l for l in lines_of(count[0]) if l["at"] > (looked_at or "") and l["id"] not in skip]
        return {"lines": mine[-talknext.SECTION["news_lines_max"]:], "total": len(mine)}
    monkeypatch.setattr(talknext, "news", news)
    monkeypatch.setattr(talknextwrites.TalkNextWrites, "summary", lambda self, lines: summary(lines) if summary else {"state": "none"})


def news_texts(f):
    return [m["text"] for m in f["you"]["messages"] if m["id"].startswith("news:")]


def read_you(p):
    status, got = p.post("/api/talk/chat/read", {"conversation": "you"})
    assert status == 200
    return got


def test_with_no_key_no_read_line_ever_disappears_and_the_pile_drains_as_it_is_read(fullpage, monkeypatch):
    count = [7]
    patch_news(monkeypatch, count)
    first = news_texts(feed(fullpage))
    assert first == ["and 3 more", "Thing 3 happened.", "Thing 4 happened.", "Thing 5 happened.", "Thing 6 happened."]   # "and 3 more" sits by the time of Thing 2
    read_you(fullpage)
    second = news_texts(feed(fullpage))
    assert [t for t in second if t.startswith("Thing")] == [f"Thing {i} happened." for i in range(7)]   # the three behind it come, none went
    assert second[0] == "and 0 more" or "more" not in " ".join(second)
    seen = set(t for t in second if t.startswith("Thing"))
    for round_ in range(3):                                        # new lines arrive; everything read stays
        count[0] += 1
        read_you(fullpage)
        now = news_texts(feed(fullpage))
        assert seen <= set(now), (round_, now)
        seen |= set(t for t in now if t.startswith("Thing"))
    assert talknext.read_state(fullpage.copy, "maya")["looked_at"] >= "2026-11-28T11:06:00Z"   # once nothing waits it moves on


def test_while_the_summary_keeps_failing_the_rule_is_the_same(fullpage, monkeypatch):
    patch_news(monkeypatch, [9], summary=lambda lines: {"state": "failed", "reason": "no"})
    shown = news_texts(feed(fullpage))
    assert shown[0] == "and 5 more" and len(shown) == 5
    read_you(fullpage)
    now = news_texts(feed(fullpage))
    assert set(t for t in shown if t.startswith("Thing")) <= set(now) and "Thing 4 happened." in now and "Thing 0 happened." not in now
    assert talknext.read_state(fullpage.copy, "maya")["looked_at"] == ""        # older lines are still to be met


def test_a_summary_over_the_newest_40_of_45_lines_leaves_the_older_5_to_show_next(fullpage, monkeypatch):
    ready = lambda lines: ({"state": "ready", "sentences": [{"text": "Many things happened.", "rests": [], "lines": []}], "reason": ""}  # noqa: E731
                           if len(lines) > 10 else {"state": "none"})
    patch_news(monkeypatch, [45], summary=ready)
    assert [m["text"] for m in feed(fullpage)["you"]["messages"] if m["id"].startswith("news:summary:")] == ["Many things happened."]
    read_you(fullpage)
    assert talknext.read_state(fullpage.copy, "maya")["looked_at"] == ""        # five lines before the 40 were never covered
    after = feed(fullpage)["you"]
    texts = [m["text"] for m in after["messages"] if m["id"].startswith("news:")]
    assert "Many things happened." in texts                                       # the summary stays
    assert [t for t in texts if t.startswith("Thing")] == [f"Thing {i} happened." for i in range(1, 5)] and "and 1 more" in texts
    assert after["unread"] >= 4                                                   # the revealed lines are new to the person
    read_you(fullpage)
    read_you(fullpage)
    last = news_texts(feed(fullpage))
    assert "Thing 0 happened." in last and not any("more" in t for t in last)      # all 45 met, nothing waits


def test_and_more_sits_by_the_time_of_the_newest_line_it_hides_among_the_persons_own_turns():
    lines = [{"id": f"event-{i}", "line": f"Thing {i} happened.", "at": f"2026-11-28T11:0{i}:00Z", "check": ""} for i in range(3, 7)]
    news = {"lines": lines, "more": 3, "summary": {"state": "none"}, "more_at": "2026-11-28T11:02:00Z"}
    turns = [own_turn("talkturn-maya-1", "2026-11-28T11:01:00Z", "Early?", "Yes."), own_turn("talkturn-maya-2", "2026-11-28T11:10:00Z", "Late?", "Yes.")]
    texts = [m["text"] for m in talkchat.build(inputs(talkchat.empty_state(), turns, news=news))["you"]["messages"]]
    assert texts == ["Early?", "Yes.", "and 3 more", "Thing 3 happened.", "Thing 4 happened.", "Thing 5 happened.", "Thing 6 happened.", "Late?", "Yes."], texts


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
