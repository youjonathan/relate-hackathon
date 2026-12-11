"""An answer kept on this laptop only is read in You (src/gatekeeper/talkchat.py `build`): a question typed in Team whose
turn is not shared with the team keeps its question in Team, holds one quiet line where the answer would be, and shows
the answer in You. A shared answer is unchanged."""

from gatekeeper import talkchat

TID = "talkturn-jonathan-aaaaaaaaaaaaaaaa"


def turn(shared, **over):
    t = {"id": TID, "at": "2026-11-28T10:00:00Z", "by": "jonathan", "asked": "Who has not heard the change?", "status": "ready",
         "answered": True, "sentences": [{"text": "matthew-codex-1 has not heard it.", "rests": []}], "rests_on": [], "for": [],
         "shared": shared, "shared_reason": "", "drafted": "", "version": "", "kind": "asked"}
    t.update(over)
    return t


def feed(*turns):
    inp = talkchat.Inputs(person="jonathan", turns=list(turns), state=talkchat.empty_state(), found=None, news=None, take=None,
                          handed=[], people=["jonathan", "matthew", "emma"], decided={})
    return talkchat.build(inp)


def ids(f, conv):
    return [m["id"] for m in f[conv]["messages"]]


def test_a_team_answer_kept_on_this_laptop_is_shown_in_you_and_team_holds_the_line_at_its_place():
    f = feed(turn(False))
    assert ids(f, "team") == [TID + ":asked", TID + ":routed"]
    line = f["team"]["messages"][1]
    assert line["text"] == talkchat.ANSWERED_IN_YOU == "Answered in You: only you see this"
    assert line["from"] == "agent" and line["goto"] == "you" and line["buttons"] == [] and line["edit"] is None
    assert ids(f, "you") == [TID + ":asked", TID + ":s0"]
    answer = f["you"]["messages"][1]
    assert answer["text"] == "matthew-codex-1 has not heard it." and answer["to"] == ""
    assert f["team"]["unread"] == 0 and f["you"]["unread"] == 1      # the line is never unread; the answer is


def test_the_line_sits_between_the_asked_question_and_what_comes_after_it():
    later = turn(True, id="talkturn-jonathan-bbbbbbbbbbbbbbbb", at="2026-11-28T10:05:00Z", asked="Anything else?")
    f = feed(turn(False), later)
    assert ids(f, "team") == [TID + ":asked", TID + ":routed", later["id"] + ":asked", later["id"] + ":s0"]


def test_a_shared_answer_is_unchanged():
    f = feed(turn(True))
    assert ids(f, "team") == [TID + ":asked", TID + ":s0"] and ids(f, "you") == []
    assert not any("goto" in m for m in f["team"]["messages"])


def test_only_a_ready_unshared_team_question_is_routed():
    assert ids(feed(turn(False, status="writing")), "you") == []               # still being written: not routed yet
    assert ids(feed(turn(False, **{"for": ["jonathan"]})), "team") == []       # asked in You: already there, no line
    assert not any("goto" in m for m in feed(turn(False, **{"for": ["jonathan"]}))["you"]["messages"])
    more = feed(turn(False, **{"for": ["emma", "matthew"]}))                   # for two others, kept here: the question carries its label
    assert more["team"]["messages"][0]["to"] == "To Emma and Matthew" and more["team"]["messages"][1]["goto"] == "you"
