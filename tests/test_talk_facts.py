"""The talk box's facts (src/gatekeeper/talk.py): the plan's answers turned into numbered plain lines.

The saved example is played into a fresh copy up to a moment (a copy of the session folder keeps only
the records at or before it), so each test reads the plan as a person would have seen it then.
"""

import json
import shutil
from pathlib import Path

import pytest

from gatekeeper import talk, talkrecords
from gatekeeper.pagedata import PageData
from gatekeeper.session import play

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "demo" / "sessions" / "example"
KINDS = {"Version", "Choice", "Agent", "Work", "ScoringLine", "RequiredItem", "TalkTurn", "ResearchReport", ""}
AFTER_JONATHAN_BEFORE_MATTHEW = "2026-11-28T11:05:00Z"  # version 2 at 11:02, matthew-codex-1 hears it at 11:08
ONLY_VERSION_1 = "2026-11-28T11:01:00Z"


def played_until(tmp: Path, cut: str | None) -> Path:
    """The saved example played into a fresh copy, keeping only records at or before `cut`; the jonathan copy."""
    session = EXAMPLE
    if cut:
        session = tmp / "session"
        shutil.copytree(EXAMPLE, session)
        for p in (session / "records").glob("*.jsonl"):
            keep = [l for l in p.read_text(encoding="utf-8").splitlines() if json.loads(l)["at"] <= cut]
            p.write_text("\n".join(keep) + "\n", encoding="utf-8")
    play(session, tmp / "root", out=lambda line: None)
    return tmp / "root" / "jonathan"


def fresh_data(tmp: Path) -> PageData:
    """A page's reads of a team copy with no version at all (the caller closes it)."""
    from test_changes import World
    world = World(tmp)
    world.open(world.laptop)   # makes the graph; nothing is written to it
    world.close_all()
    return PageData(world.laptop)


@pytest.fixture(scope="module")
def opened(tmp_path_factory):
    datas = {}
    for name, cut in (("early", AFTER_JONATHAN_BEFORE_MATTHEW), ("full", None)):
        datas[name] = PageData(played_until(tmp_path_factory.mktemp(name), cut))
    yield datas
    for d in datas.values():
        d.close()


def turn(n: int, by: str = "jonathan", asked: str = "Who has not heard the change?", answered: bool = True) -> dict:
    return {"id": f"talkturn-jonathan-{n:016x}", "at": f"2026-11-28T11:{n % 60:02d}:00Z", "by": by, "asked": asked,
            "answered": answered,
            "sentences": [{"text": "matthew-codex-1 has not heard version 2 yet.", "rests": [0]}] if answered else [],
            "rests_on": [], "drafted": "", "version": "version-jonathan-2"}


def test_before_matthew_hears_a_fact_says_matthew_codex_1_has_not_heard_version_2(opened):
    got = talk.facts(opened["early"], [])
    silent = [f for f in got if f["kind"] == "Agent" and f["item"] == "agent-matthew-codex1"
              and "has not heard version 2" in f["line"]]
    assert len(silent) == 1
    assert "Account sign-in" in silent[0]["line"] and "stop" in silent[0]["line"]
    assert silent[0]["read"] == "GET /api/changes/version-jonathan-2"
    assert [f["item"] for f in got if " has not heard " in f["line"]] == ["agent-matthew-codex1"]
    assert [f["line"] for f in got if " cannot hear " in f["line"]] == [
        'jonathan-opencode cannot hear version 2. For it the change means: a warning ("Laptop link" needs "Account sign-in", which is no longer live).']
    heard = [f for f in got if f["kind"] == "Agent" and f["item"] == "agent-emma-claude1"]
    assert any("heard version 2 at 2026-11-28 11:02 UTC" in f["line"] for f in heard)


def test_each_dropped_part_has_a_line_with_its_reason(opened):
    got = talk.facts(opened["early"], [])
    dropped = {f["item"]: f["line"] for f in got if "was dropped by version 2" in f["line"]}
    assert set(dropped) == {"choice-jonathan-backgroundsaver", "choice-jonathan-copyalerts", "choice-jonathan-accountsignin"}
    assert "iOS doesn't let an app read the clipboard in the background" in dropped["choice-jonathan-backgroundsaver"]
    assert "Copies go only between your own phone and laptop now" in dropped["choice-jonathan-accountsignin"]
    assert all(f["kind"] == "Choice" for f in got if f["item"] in dropped and "was dropped" in f["line"])


def test_the_plan_now_the_versions_the_parts_and_the_work_are_in_the_facts(opened):
    got = talk.facts(opened["early"], [])
    lines = [f["line"] for f in got]
    assert lines[0].startswith('The plan now is version 2 of the idea "Clipboard", made by jonathan at 2026-11-28 11:02 UTC')
    assert any(l.startswith("Version 1 was made by jonathan") for l in lines)
    assert any(l.startswith("Part in the plan now: Laptop link.") for l in lines)
    assert any(f["kind"] == "Work" and "matthew-codex-1 (codex, on matthew) took the task Account sign-in" in f["line"]
               for f in got)
    assert any(f["kind"] == "ScoringLine" and "Usefulness, 20 points: nothing answers it yet" in f["line"] for f in got)
    assert any(f["kind"] == "RequiredItem" and "nothing in the record shows it yet" in f["line"] for f in got)
    assert any(f["kind"] == "" and f["line"].startswith("Deadline ") and (" left." in f["line"] or " ago." in f["line"])
               for f in got)   # the time left depends on the clock: hours before the deadline, minutes near it, "ago" after


def test_played_to_the_end_nobody_has_not_heard(opened):
    got = talk.facts(opened["full"], [])
    assert not [f for f in got if "not heard" in f["line"]]
    assert any(f["item"] == "agent-matthew-codex1" and "matthew-codex-1 heard version 2 at 2026-11-28 11:08 UTC" in f["line"]
               for f in got)


@pytest.mark.parametrize("which", ["early", "full"])
def test_every_fact_has_a_unique_id_a_short_line_and_never_says_signed(opened, which):
    got = talk.facts(opened[which], [turn(1)])
    assert 0 < len(got) <= talk.TALK["facts_max"]
    assert [f["id"] for f in got] == [f"f{i}" for i in range(1, len(got) + 1)]
    for f in got:
        assert set(f) == {"id", "kind", "item", "line", "read"} and f["kind"] in KINDS
        assert 0 < len(f["line"]) <= talk.TALK["fact_line_max"] and "\n" not in f["line"]
        assert "signed" not in f["line"].lower() and f["read"].startswith("GET /api/")


def test_facts_are_cut_at_facts_max(opened, monkeypatch):
    monkeypatch.setitem(talk.TALK, "facts_max", 5)
    assert [f["id"] for f in talk.facts(opened["early"], [])] == ["f1", "f2", "f3", "f4", "f5"]


def test_facts_read_only_through_the_four_public_reads(opened):
    class Spy:
        def __init__(self, data):
            self.data, self.called = data, set()

        def __getattr__(self, name):
            assert name in {"changes", "change", "helpers", "event", "root", "_read", "_rows"}, name   # the last three: the messages' own read
            self.called.add(name)
            return getattr(self.data, name)
    spy = Spy(opened["early"])
    talk.facts(spy, [])
    assert spy.called - {"root", "_read", "_rows"} == {"changes", "change", "helpers", "event"}


def test_the_last_ten_talk_turns_are_facts_and_their_words_are_cleaned(opened):
    turns = [turn(n) for n in range(1, 13)] + [
        turn(13, by="emma", asked="Was it signed off?  " + "x" * 300, answered=False)]
    got = [f for f in talk.facts(opened["early"], turns) if f["kind"] == "TalkTurn"]
    assert [f["item"] for f in got] == [t["id"] for t in turns[-10:]]
    assert got[0]["line"].startswith("jonathan asked at 2026-11-28 11:04 UTC: \"Who has not heard the change?\" Answer: matthew-codex-1")
    last = got[-1]
    assert "signed" not in last["line"].lower() and len(last["line"]) <= 200
    assert last["line"].startswith("emma asked") and last["line"].endswith("Answer: The plan did not say.")
    assert "confirmed off?" in last["line"]


def test_a_long_or_untidy_line_is_cut_at_a_word_and_cleaned():
    assert talk._fit("a  b\n c\x00d", 200) == "a b cd"
    long = ("word " * 100).strip()
    cut = talk._fit(long, 50)
    assert len(cut) <= 50 and cut.endswith("…") and not cut.endswith(" …")
    assert talk._fit("It was Signed and signed.", 200) == "It was confirmed and confirmed."
    assert talk._fit("a\ud83dz", 10) == "az"


def test_state_for_gives_the_current_versions_product_or_none(opened):
    state = talk.state_for(opened["early"])
    assert state["version"] == "version-jonathan-2" and state["idea"] == "Clipboard"
    assert any(p["name"] == "Laptop link" and p["under"] is None for p in state["parts"])

    class Empty:
        def changes(self):
            return {"changes": []}
    assert talk.state_for(Empty()) is None


def test_a_copy_with_no_version_has_one_fact_saying_there_is_no_plan_and_no_state(tmp_path):
    data = fresh_data(tmp_path)
    try:
        out = talk.facts(data, [])
        assert out == [{"id": "f1", "kind": "", "item": "", "line": "There is no plan yet: nobody has made a first "
                        "version.", "read": "GET /api/changes"}]
        assert talk.state_for(data) is None
    finally:
        data.close()


def test_with_a_version_the_no_plan_line_is_never_a_fact(opened):
    assert not any(f["line"] == talk.NO_PLAN for f in talk.facts(opened["early"], []))


# ---- handouts ---------------------------------------------------------------------------------

def a_handout(laptop="emma", by="", why="Background saver is the next open part in the plan, and this laptop has room.",
              at="2026-11-28T11:03:00Z", n=1):
    return {"handout": f"handout-jonathan-{n:016x}", "laptop": laptop, "by": by, "why": why, "at": at}


def test_a_part_with_a_handout_has_one_line_naming_the_laptop_and_who_chose(opened):
    ctx = talk.handout_context(opened["early"])
    assert ctx["current"] == {} and ctx["parts"]["choice-jonathan-laptoplink"] == "Laptop link"
    assert ctx["laptops"] == sorted(ctx["laptops"]) and "jonathan" in ctx["laptops"] and ctx["kinds"] is True
    part = "choice-jonathan-laptoplink"
    ctx["current"] = {part: a_handout(why="Laptop link is the next open part.")}
    (line,) = [f for f in talk.facts(opened["early"], [], ctx) if f["item"] == part and "handed to" in f["line"]]
    assert line["kind"] == "Choice" and line["read"] == "GET /api/talk"
    assert line["line"] == "“Laptop link” is handed to emma's laptop: Laptop link is the next open part. (the program chose it)"
    ctx["current"] = {part: a_handout(by="jonathan", why="Asked for in Talk: “Hand Laptop link to emma”")}
    (line,) = [f for f in talk.facts(opened["early"], [], ctx) if f["item"] == part and "handed to" in f["line"]]
    assert line["line"] == "“Laptop link” is handed to emma's laptop: Asked for in Talk: “Hand Laptop link to emma” (Jonathan asked for it)"


def test_a_taken_back_part_says_so_and_a_handout_for_a_part_not_in_the_plan_has_no_line(opened):
    ctx = talk.handout_context(opened["early"])
    ctx["current"] = {"choice-jonathan-laptoplink": a_handout(laptop="", by="jonathan", why="Asked for in Talk: “x”"),
                      "choice-jonathan-backgroundsaver": a_handout()}   # a dropped part
    got = talk.facts(opened["early"], [], ctx)
    assert [f["line"] for f in got if f["item"] == "choice-jonathan-laptoplink" and "taken back" in f["line"]] == [
        "“Laptop link” was taken back from every laptop (Jonathan asked for it)."]
    assert not [f for f in got if "handed to" in f["line"]]


def test_a_long_reason_is_cut_but_who_chose_it_is_kept_and_the_line_is_short(opened):
    ctx = talk.handout_context(opened["early"])
    ctx["current"] = {"choice-jonathan-laptoplink": a_handout(by="matthew", why="word " * 100)}
    (line,) = [f for f in talk.facts(opened["early"], [], ctx) if "handed to" in f["line"]]
    assert len(line["line"]) <= talk.TALK["fact_line_max"] and line["line"].endswith("… (Matthew asked for it)")
    assert "signed" not in line["line"].lower()


def test_no_handouts_means_no_handout_lines_and_the_other_facts_do_not_move(opened):
    plain = talk.facts(opened["early"], [])
    ctx = talk.handout_context(opened["early"])
    assert talk.facts(opened["early"], [], ctx) == plain


def a_message(**over):
    m = {"id": "message-jonathan-0123456789abcdef", "at": "2026-11-28T11:06:12Z", "by": "jonathan",
         "words": "Please check the alert text.", "agent": "agent-matthew-codex1", "agent_name": "matthew-codex-1",
         "turn": "", "heard_at": None, "said_back": None}
    m.update(over)
    return m


def message_facts(opened, monkeypatch, *messages):
    monkeypatch.setattr(talkrecords, "messages_sent", lambda data: list(messages))
    return [f for f in talk.facts(opened["early"], []) if " a message" in f["line"]]


def test_a_message_not_heard_yet_is_one_agent_line_saying_so(opened, monkeypatch):
    (line,) = message_facts(opened, monkeypatch, a_message())
    assert line["kind"] == "Agent" and line["item"] == "agent-matthew-codex1" and line["read"] == "GET /api/talk"
    assert line["line"] == "Jonathan sent matthew-codex-1 a message at 11:06: “Please check the alert text.”. It has not heard it yet."


def test_a_heard_message_says_when_and_a_said_back_message_says_what(opened, monkeypatch):
    (heard,) = message_facts(opened, monkeypatch, a_message(heard_at="2026-11-28T11:07:30Z"))
    assert heard["line"].endswith("”. It heard it at 11:07.") and "has not heard" not in heard["line"]
    said = {"line": "Done: the text now says 7 pm.", "at": "2026-11-28T11:09:00Z"}
    (back,) = message_facts(opened, monkeypatch, a_message(heard_at="2026-11-28T11:07:30Z", said_back=said))
    assert back["line"] == ("Jonathan sent matthew-codex-1 a message at 11:06: “Please check the alert text.”. "
                            "It heard it at 11:07. It said back: “Done: the text now says 7 pm.”")
    assert back["kind"] == "Agent" and back["item"] == "agent-matthew-codex1"


def test_long_words_and_a_long_said_back_are_cut_and_every_line_stays_short_and_never_says_signed(opened, monkeypatch):
    long_words = "word " * 120
    said = {"line": "said " * 60, "at": "2026-11-28T11:09:00Z"}
    for m in (a_message(words=long_words), a_message(words=long_words, heard_at="2026-11-28T11:07:00Z", said_back=said),
              a_message(words="short", heard_at="2026-11-28T11:07:00Z", said_back=said)):
        (line,) = message_facts(opened, monkeypatch, m)
        assert len(line["line"]) <= talk.TALK["fact_line_max"] and "signed" not in line["line"].lower()
        assert "It has not heard it yet." in line["line"] or "It heard it at 11:07." in line["line"]
        assert line["line"].startswith("Jonathan sent matthew-codex-1 a message at 11:06: “")
    assert message_facts(opened, monkeypatch, a_message(words=long_words, heard_at="x", said_back=said))[0]["line"].endswith("…”")


def test_no_messages_means_no_message_lines_and_the_other_facts_do_not_move(opened):
    plain = talk.facts(opened["early"], [])
    assert not [f for f in plain if " a message" in f["line"]]
    assert talk.facts(opened["early"], [], talk.handout_context(opened["early"])) == plain
