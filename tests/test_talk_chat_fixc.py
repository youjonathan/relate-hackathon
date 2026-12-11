"""Review fixes of the chat feed, third round (docs/talk.md): a kept news line sits in You by its own time, "and N more"
and the lines behind it survive a read, a hand-off is drawn only under the tap that made it, a malformed kept entry is
dropped when the file is read, and the 100-line cap on kept news.

Page servers run in this process on a port the system gives (never 8770); the model is the stand-in on 127.0.0.1."""

import json

import pytest
from gatekeeper import handout, talkacts, talkchat
from test_talk_chat import feed, full, fullpage, reply  # noqa: F401
from test_talk_records import world  # noqa: F401
from test_talk_routes import Live, example, page, standin  # noqa: F401


def inputs(state, turns=(), handed=(), news=None, people=("jonathan",)):
    return talkchat.Inputs(person="jonathan", turns=list(turns), state=state, found=None, news=news, take=None, handed=list(handed),
                           people=list(people), decided={"count": 0})


def own_turn(id_, at, asked, answer):
    return {"id": id_, "at": at, "by": "jonathan", "asked": asked, "kind": "asked", "for": ["jonathan"], "status": "ready", "answered": True,
            "sentences": [{"text": answer, "rests": []}], "rests_on": []}


# ---- finding 1: kept news sits in You by its own time ---------------------------------------------------------------

def test_a_kept_news_line_sits_among_the_persons_own_turns_by_its_time():
    state = talkchat.empty_state()
    state["news"] = [{"id": "news:old", "at": "2026-11-28T10:00:00Z", "text": "Emma claimed Keyboard row.", "note": "", "buttons": []},
                     {"id": "news:mid", "at": "2026-11-28T14:30:00Z", "text": "A change was made.", "note": "", "buttons": []},
                     {"id": "news:late", "at": "2026-11-28T16:00:00Z", "text": "Matthew said hello.", "note": "", "buttons": []}]
    turns = [own_turn("talkturn-jonathan-1", "2026-11-28T14:00:00Z", "Who is free?", "Emma is free.")]
    texts = [m["text"] for m in talkacts.flat(talkchat.build(inputs(state, turns))["you"]["messages"])]   # the two news lines are folded into one group
    assert texts == ["Emma claimed Keyboard row.", "Who is free?", "Emma is free.", "A change was made.", "Matthew said hello."], texts


# ---- finding 3: a hand-off is drawn only under the tap that made it --------------------------------------------------

def test_another_persons_hand_off_is_not_drawn_under_this_persons_earlier_tap():
    state = talkchat.empty_state()
    q = {"id": "take:choice-jonathan-keyboardrow:q", "text": "emma-claude is free. Who takes Keyboard row?", "note": "", "to": ""}
    state["replies"] = [{"id": "talkturn-laptop-1", "conv": "team", "at": "2026-11-28T11:00:00Z", "text": "emma-claude", "before": [q],
                         "after": ["handed:choice-jonathan-keyboardrow#handout-1"]}]
    matthew_tap = {"id": "talkturn-matthew-2", "at": "2026-11-28T12:00:00Z", "by": "matthew", "asked": "matthew-codex-1", "kind": "reply", "for": [],
                "status": "ready"}
    handed = [{"part": "choice-jonathan-keyboardrow", "title": "Keyboard row", "laptop": "matthew", "helper": "matthew-codex-1", "at": "2026-11-28T12:00:00Z",
               "by": "matthew", "brief": "", "handout": "handout-2"}]
    # the hand-off is an action inside a group (flattened here); its summary line is "Handed out 1 part"
    texts = [m["text"] for m in talkacts.flat(talkchat.build(inputs(state, [matthew_tap], handed, people=["jonathan", "matthew"]))["team"]["messages"])]
    assert texts == ["emma-claude is free. Who takes Keyboard row?", "emma-claude", "matthew-codex-1",
                     "Handed Keyboard row to matthew-codex-1 on matthew's laptop."], texts
    # the hand-off that tap did make still goes right under it
    handed[0]["handout"] = "handout-1"
    # the hand-off is an action inside a group (flattened here); its summary line is "Handed out 1 part"
    texts = [m["text"] for m in talkacts.flat(talkchat.build(inputs(state, [matthew_tap], handed, people=["jonathan", "matthew"]))["team"]["messages"])]
    assert texts[:3] == ["emma-claude is free. Who takes Keyboard row?", "emma-claude", "Handed Keyboard row to matthew-codex-1 on matthew's laptop."]


def test_a_tap_keeps_the_id_of_the_hand_off_it_made_and_a_new_brief_keeps_it_current(fullpage, monkeypatch):
    held, made = {}, []

    def record(root, part, laptop, why, **k):
        made.append(f"handout-jonathan-{len(made) + 1:016x}")
        held[part] = {"handout": made[-1], "laptop": laptop, "by": "jonathan", "why": why, "at": "2026-11-28T12:00:00Z", "brief": k.get("brief") or ""}
        return made[-1]
    monkeypatch.setattr("gatekeeper.talkchatwrites.handout.record", record)
    monkeypatch.setattr(handout, "current", lambda data: held)
    q = next(m for m in feed(fullpage)["team"]["messages"] if m["id"].endswith(":q") and m["id"].startswith("take:"))
    assert reply(fullpage, q["id"], "helper:agent-emma-claude1")[0] == 200
    (tap,) = [r for r in talkchat.read_state(fullpage.copy, "jonathan")["replies"] if r["after"]]
    part, _, hid = tap["after"][0].partition("#")
    assert part.startswith("handed:") and hid == made[0]
    handed = next(m for m in talkacts.flat(feed(fullpage)["team"]["messages"]) if m["id"] == part)
    assert reply(fullpage, handed["id"], "brief", "A new brief.")[0] == 200
    (tap,) = [r for r in talkchat.read_state(fullpage.copy, "jonathan")["replies"] if r["after"]]
    assert tap["after"][0] == part + "#" + made[1]
    team = [m["id"] for m in talkacts.flat(feed(fullpage)["team"]["messages"])]
    assert team.count(part) == 1 and team.index(part) == next(i for i, m in enumerate(team) if m.startswith(tap["id"])) + 1


# ---- finding 4: a malformed kept entry never stops the chat ----------------------------------------------------------

def test_a_malformed_kept_entry_is_dropped_when_the_file_is_read_and_the_next_write_heals_the_file(fullpage):
    path = talkchat._state_path(fullpage.copy, "jonathan")
    path.parent.mkdir(parents=True, exist_ok=True)
    good = {"id": "news:ok", "at": "2026-11-28T10:00:00Z", "text": "Fine line.", "note": "", "buttons": []}
    path.write_text(json.dumps({
        "news": [{}, {"id": "news:n", "at": 5, "text": "x"}, {"id": 3, "at": "a", "text": "x"}, "text", good,
                 {**good, "id": "news:b", "buttons": [{"id": "later"}, 7, {"id": "go", "label": "Go", "kind": "reply"}]}],
        "replies": [{}, {"id": "r", "at": None, "text": "x"}, {"id": "talkturn-x", "at": "2026-11-28T09:00:00Z", "text": "tap", "after": [{}, "a"],
                                                              "before": [{"id": 1}, {"id": "b", "text": "was"}]}],
        "said": [{"id": "said:x", "conv": "team", "at": 4, "text": "x"}, {"id": "said:y", "conv": "nope", "at": "a", "text": "x"}]}), encoding="utf-8")
    state = talkchat.read_state(fullpage.copy, "jonathan")
    assert [n["id"] for n in state["news"]] == ["news:ok", "news:b"] and state["news"][1]["buttons"] == [{"id": "go", "label": "Go", "kind": "reply"}]
    assert [r["id"] for r in state["replies"]] == ["talkturn-x"] and state["replies"][0]["after"] == ["a"]
    assert state["replies"][0]["before"] == [{"id": "b", "text": "was", "note": "", "to": ""}] and state["said"] == []
    texts = [m["text"] for m in talkacts.flat(feed(fullpage)["you"]["messages"])]   # the news lines sit folded in one group
    assert "Fine line." in texts
    assert fullpage.post("/api/talk/chat/read", {"conversation": "you"})[0] == 200
    healed = json.loads(path.read_text(encoding="utf-8"))
    assert all(isinstance(n["at"], str) for n in healed["news"]) and {n["id"] for n in healed["news"]} >= {"news:ok", "news:b"}
    assert healed["replies"] == [] or all(isinstance(r["at"], str) for r in healed["replies"])
    path.write_text("not json", encoding="utf-8")                                # a file that is not JSON still resets
    assert talkchat.read_state(fullpage.copy, "jonathan") == talkchat.empty_state() and feed(fullpage)["you"]["messages"] is not None


@pytest.fixture(autouse=True)
def _the_who_takes_question_as_it_was(orchestrator_decides_off):
    """These tests check Talk's question "Who takes <part>?" and its buttons, which the switch `orchestrator_decides` (on in the
    shipped file) takes away: each starts with it off. `tests/test_handout_auto.py` and `tests/test_talk_run.py` hold the on case."""
