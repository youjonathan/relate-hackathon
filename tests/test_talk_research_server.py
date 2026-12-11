"""Research asked in Talk, the server's half (docs/talk.md, "Research in Talk"): the answer's `research` field and its rules, the
reports as facts, the stand-in's matching rules, `TalkWrites` calling `CrewWrites.start_from_talk` and `compare_writeup` (a fake
stands in: piece A builds the real ones), the quote and the picks a message carries, and the feed's researcher rows, report card,
kept view and write-up offer. No gatekeeper and no model: the turn is finished with the model's answer made by the test."""
import json
from types import SimpleNamespace

import pytest

from gatekeeper import research, talk, talkacts, talkchat, talkrecords, talkwrites
from gatekeeper.appwrites import WriteError
from talk_standin import rules as standin_rules
from test_always_on import ups  # noqa: F401  (the `ups` fixture)
from test_research_command import ready
from test_talk_records import world  # noqa: F401  (the team copies whose helpers may record talk turns)

JONATHAN = "jonathan"
TURN = "talkturn-jonathan-0123456789abcdef"
REPORTS = [{"id": "report-1", "at": "2026-12-10T11:18:00Z", "title": "Clipboard", "short": "Clipboard apps keep a history.", "turn": "", "follows_up": "", "run": ""},
           {"id": "report-2", "at": "2026-12-10T11:40:00Z", "title": "Pins", "short": "Pins keep notes in place.", "turn": "", "follows_up": "", "run": ""}]
OFFERS = {"research": {"reports": REPORTS}}
FACTS = [{"id": "f1", "kind": "", "item": "", "line": "The plan now is version 1.", "read": ""},
         {"id": "f2", "kind": "ResearchReport", "item": "report-1", "line": talk.report_line(REPORTS[0]), "read": ""},
         {"id": "f3", "kind": "ResearchReport", "item": "report-2", "line": talk.report_line(REPORTS[1]), "read": ""}]
QUOTE = {"report": "report-1", "section": "section-1", "start": 0, "end": 12, "text": "a history of copies"}


def answer(field, **over):
    out = {"answered": True, "sentences": [{"text": "Done.", "facts": ["f1"]}], "wants_change": False,
           "team_call": {"is": False, "class": "", "ask": {"wants": False, "title": "", "options": [], "under": ""}},
           "decided": {"wants": False, "chose": "", "why": "", "rests": []}}
    if field is not None:
        out["research"] = field
    out.update(over)
    return out


def want(kind="", question="", follows_up="", reports=()):
    return {"kind": kind, "question": question, "follows_up": follows_up, "reports": list(reports)}


def checked(field, looked=(), offers=OFFERS):
    return talk.validate_answer(answer(field), FACTS, None, "words", False, offers, looked)


# ---- the answer's rules ----
def test_an_ask_keeps_its_question_and_the_report_it_follows_up():
    got = checked(want("ask", "how images are stored", "report-1"))["research"]
    assert got == {"kind": "ask", "question": "how images are stored", "follows_up": "report-1", "reports": []}
    assert checked(want("ask", "a first question"))["research"]["follows_up"] == ""


@pytest.mark.parametrize("field", [want("ask", ""), want("ask", "x" * 301), want("ask", "q", "report-9"), want("compare", "", "", ["report-1"]),
                                   want("compare", "", "", ["report-1", "report-1"]), want("compare", "", "", ["report-1", "report-9"]),
                                   want("other"), want(""), {"kind": "ask"}, "ask", None])
def test_a_research_field_that_asks_nothing_usable_is_dropped_and_the_answer_stands(field):
    got = checked(field)
    assert got["research"] is None and got["answered"] and got["sentences"][0]["text"] == "Done."


def test_a_compare_keeps_two_or_more_different_reports_in_order_and_a_view_keeps_nothing_more():
    assert checked(want("compare", "", "", ["report-2", "report-1"]))["research"]["reports"] == ["report-2", "report-1"]
    assert checked(want("view"))["research"] == {"kind": "view", "question": "", "follows_up": "", "reports": []}


def test_nothing_is_kept_when_the_answer_looked_back_through_old_chat_or_did_not_answer():
    assert checked(want("ask", "q"), looked={"f9"})["research"] is None
    out = talk.validate_answer(answer(want("ask", "q"), answered=False, sentences=[]), FACTS, None, "words", False, OFFERS, ())
    assert out["research"] is None


def test_without_a_shelf_the_field_is_not_in_the_answer_and_one_that_arrives_anyway_fails_the_answer():
    plain = talk.validate_answer(answer(None), FACTS, None, "words", False, {}, ())
    assert "research" not in plain
    with pytest.raises(talk.TalkError):
        talk.validate_answer(answer(want("ask", "q")), FACTS, None, "words", False, {}, ())


def test_the_schema_and_the_system_text_carry_the_shelf_only_when_it_is_offered():
    props = talk.schema_for(FACTS, None, False, OFFERS)["properties"]["research"]
    assert props["properties"]["follows_up"]["enum"] == ["report-1", "report-2", ""]
    assert props["properties"]["kind"]["enum"] == ["", "ask", "view", "compare"] and props["required"] == ["kind", "question", "follows_up", "reports"]
    empty = talk.schema_for(FACTS, None, False, {"research": {"reports": []}})["properties"]["research"]["properties"]
    assert empty["follows_up"]["enum"] == [""] and empty["reports"]["items"] == {"type": "string"}
    assert "research" not in talk.schema_for(FACTS, None, False, {})["properties"]
    assert talk.RESEARCH_LINE in talk.system_text(None, OFFERS) and talk.RESEARCH_LINE not in talk.system_text(None, {})


def test_a_report_is_a_fact_line_with_its_id_title_time_and_short_version():
    line = talk.report_line({**REPORTS[0], "follows_up": "report-0"})
    assert line.startswith('Report report-1 "Clipboard", written at ') and "It follows up an earlier report." in line and line.endswith("Clipboard apps keep a history.")


def test_a_report_the_person_quoted_or_picked_is_always_offered(monkeypatch):
    many = [{**REPORTS[0], "id": f"report-{i}"} for i in range(1, 10)]
    monkeypatch.setattr(talkrecords, "read_research", lambda data: {"reports": many, "runs": []})
    assert [r["id"] for r in talk.shelf_reports(None)] == [f"report-{i}" for i in range(4, 10)]
    assert [r["id"] for r in talk.shelf_reports(None, ["report-1"])][:2] == ["report-1", "report-4"]


def test_a_copy_that_cannot_read_a_shelf_offers_no_reports(monkeypatch):
    def boom(data):
        raise RuntimeError("no shelf")
    monkeypatch.setattr(talkrecords, "read_research", boom)
    assert talk.shelf_reports(None) == []


# ---- the stand-in plays the model ----
def content(asked, lines=FACTS[1:]):
    return "\n".join(f'{f["id"]}: {f["line"]}' for f in FACTS[:1] + list(lines)) + f"\n<asked>\n{asked}\n</asked>"


SCHEMA = {"properties": {"research": {"properties": {"follows_up": {"enum": ["report-1", "report-2", ""]}}}}}


def test_the_stand_in_asks_for_research_follows_up_a_named_or_quoted_report_and_compares_two():
    out = standin_rules(content("research how Pins handle copies"), SCHEMA)
    assert out["research"] == want("ask", "how Pins handle copies", "report-2")
    quoted = standin_rules(content('The person quotes this passage from the report "Clipboard": “a history”\nlook into images'), SCHEMA)
    assert quoted["research"] == want("ask", "images", "report-1")
    judged = standin_rules(content('The person quotes this passage from the report "Clipboard": “a history”\nthis feels overhyped'), SCHEMA)
    assert judged["research"]["kind"] == "view" and judged["sentences"][0]["facts"] == ["f2"]
    both = standin_rules(content("compare Clipboard and Pins"), SCHEMA)
    assert both["research"] == want("compare", "", "", ["report-1", "report-2"]) and both["sentences"][0]["facts"] == ["f2", "f3"]
    picked = standin_rules(content('The person picked these reports: "Clipboard", "Pins"\ncompare them'), SCHEMA)
    assert picked["research"]["reports"] == ["report-1", "report-2"]
    plain = standin_rules(content("hello"), SCHEMA)
    assert plain["research"] == want() and plain["answered"] is False
    assert "research" not in standin_rules(content("research x"), {"properties": {}})


# ---- TalkWrites ----
class FakeCrew:
    def __init__(self):
        self.calls, self.fail, self.shared = [], None, []
        self.answer = (202, {"started": True, "why": ""})   # `CrewWrites.start_from_talk` answers `{started, why}`

    def start_from_talk(self, *args):
        self.calls.append(("start", args))
        if self.fail:
            raise self.fail
        return self.answer

    def share(self, body):
        self.shared.append(body)
        return 200, {"ok": True}

    def compare_writeup(self, *args):
        self.calls.append(("compare", args))
        return 202, {"ok": True}


@pytest.fixture
def tw(tmp_path, monkeypatch):
    """A `TalkWrites` that finishes a turn with the model's answer the test sets (`tw.model`), a fake crew and a fake quote record."""
    w = talkwrites.TalkWrites(tmp_path, JONATHAN, None, None, crew=FakeCrew())
    w.model, w.read, w.quotes = None, [], []
    monkeypatch.setattr(talk, "ask_looking_back", lambda said, facts, state, first, offers, lookback: (w.read.append((said, offers)) or w.model, facts, set()))
    monkeypatch.setattr(talk, "questions_allowed", lambda *a: False)
    monkeypatch.setattr(talk, "team_calls", lambda data: [])
    monkeypatch.setattr(talkwrites.TalkWrites, "_idea_id", lambda self: "")
    monkeypatch.setattr(talkwrites.TalkWrites, "_known_people", lambda self, names: names)
    monkeypatch.setattr(talkwrites.research, "_kinds_in_force", lambda root: None)
    monkeypatch.setattr(talkrecords, "record_turn", lambda *a, **k: [])

    def record_quote(home, person, section, start, end, text, words, turn):
        w.quotes.append((person, section, start, end, text, words, turn))
        return "quote-1"
    monkeypatch.setattr(research, "record_quote", record_quote)
    return w


def finish(w, asked, model, **rec):
    w.model = answer(model)
    turn = {"id": TURN, "at": "2026-12-10T12:00:00Z", "by": JONATHAN, "asked": asked, "status": "writing", "ns": 1, "everyone": True, **rec}
    return w._finish(turn, FACTS, None, "v1", None, None, {"reports": REPORTS})


def test_a_message_asking_for_research_calls_start_from_talk_with_the_person_the_question_and_the_turn(tw):
    done = finish(tw, "research how images are stored", want("ask", "how images are stored"))
    assert tw.crew.calls == [("start", (JONATHAN, "how images are stored", TURN, None, None))]
    assert done["research"] == {"kind": "ask", "question": "how images are stored", "follows_up": ""} and done["shared"] is True
    assert done["asked"] == "research how images are stored"   # the turn keeps the person's own words
    assert tw._shown(done, True, "")["research"]["kind"] == "ask"


def test_a_message_that_quotes_a_passage_records_the_quote_for_the_turn_and_follows_up_its_report(tw):
    done = finish(tw, "look into images", want("ask", "images"), quote={**QUOTE, "by": JONATHAN, "words": ""})
    assert tw.quotes == [(JONATHAN, "section-1", 0, 12, "a history of copies", "", TURN)]   # an ask keeps no words with the quote
    assert tw.crew.calls == [("start", (JONATHAN, "images", TURN, "quote-1", "report-1"))]
    said = tw.read[0][0]
    assert said == 'The person quotes this passage from the report "Clipboard": “a history of copies”\nlook into images'
    assert done["research"]["follows_up"] == "report-1" and done["quote"]["id"] == "quote-1"


def test_the_report_the_answer_names_wins_over_the_quoted_one(tw):
    finish(tw, "look into images", want("ask", "images", "report-2"), quote={**QUOTE, "by": JONATHAN, "words": ""})
    assert tw.crew.calls[0][1][4] == "report-2"


def test_a_judgment_of_a_quoted_passage_keeps_the_words_in_the_quote_and_starts_nothing(tw):
    done = finish(tw, "this feels overhyped", want("view"), quote={**QUOTE, "by": JONATHAN, "words": ""})
    assert tw.quotes == [(JONATHAN, "section-1", 0, 12, "a history of copies", "this feels overhyped", TURN)]
    assert tw.crew.calls == [] and done["quote"]["words"] == "this feels overhyped"
    assert done.get("research") is None


def test_a_reaction_that_bears_on_the_plan_is_not_kept_as_a_view(tw):
    done = finish(tw, "cut the pins part", want(""), quote={**QUOTE, "by": JONATHAN, "words": ""})
    assert tw.quotes[0][5] == "" and tw.crew.calls == [] and done["quote"]["words"] == ""


def test_picked_reports_are_named_to_the_model_and_a_compare_waits_for_the_tap_then_calls_compare_writeup(tw):
    done = finish(tw, "compare them", want("compare", "", "", ["report-1", "report-2"]), picked=["report-1", "report-2"])
    assert tw.read[0][0] == 'The person picked these reports: "Clipboard", "Pins"\ncompare them'
    assert tw.crew.calls == [] and done["research"] == {"kind": "compare", "reports": ["report-1", "report-2"]}
    tw._save(done)
    assert tw.write_up(TURN) == (202, {"ok": True})
    assert tw.crew.calls == [("compare", (JONATHAN, ["report-1", "report-2"], TURN))]
    with pytest.raises(WriteError) as e:   # once only
        tw.write_up(TURN)
    assert e.value.status == 409 and len(tw.crew.calls) == 1


def test_a_turn_that_compared_nothing_or_is_not_the_persons_cannot_be_written_up(tw):
    tw._save(finish(tw, "hello", None))
    with pytest.raises(WriteError) as e:
        tw.write_up(TURN)
    assert e.value.status == 409
    other = talkwrites.TalkWrites(tw.root, "emma", None, None, crew=tw.crew)
    tw._save(finish(tw, "compare", want("compare", "", "", ["report-1", "report-2"])))
    with pytest.raises(WriteError):
        other.write_up(TURN)


@pytest.mark.parametrize("fail,line", [(WriteError(409, "a crew run of this copy is running"), "a crew run of this copy is running"),
                                       (NotImplementedError("not built yet"), "not built yet")])
def test_a_research_start_that_is_refused_is_one_plain_line_under_the_answer_and_nothing_else_fails(tw, fail, line):
    tw.crew.fail = fail
    done = finish(tw, "research images", want("ask", "images"))
    assert done["status"] == "ready" and done["shared"] is True and "research" not in done
    assert done["research_problem"] == talkwrites.NO_RESEARCH_START.format(why=line)
    t = tw._shown(done, True, "")
    assert talkchat.turn_messages({**t, "answered": True}, JONATHAN)[1]["note"].endswith(line)


def test_a_quote_that_cannot_be_kept_says_so_and_the_turn_still_stands(tw, monkeypatch):
    def refuse(*a):
        raise research.ResearchError("the section is not in the plan")
    monkeypatch.setattr(research, "record_quote", refuse)
    done = finish(tw, "look into images", want("ask", "images"), quote={**QUOTE, "by": JONATHAN, "words": ""})
    assert done["research_problem"] == talkwrites.NO_QUOTE.format(why="the section is not in the plan")
    assert tw.crew.calls[0][1][3] is None and done["shared"] is True   # the research starts without the quote's id


def test_no_shelf_offered_means_no_research_in_the_request(tw):
    tw.model = answer(None)
    tw._finish({"id": TURN, "at": "2026-12-10T12:00:00Z", "by": JONATHAN, "asked": "hello", "status": "writing", "ns": 1, "everyone": True},
               FACTS, None, "v1", None, None, None)
    assert "research" not in tw.read[0][1]


def test_the_quote_and_the_picks_in_a_request_are_checked():
    check = talkwrites.TalkWrites._check_quote
    assert check(None) is None and check({**QUOTE, "text": "  spaced  "})["text"] == "spaced"
    for bad in ({}, {**QUOTE, "start": -1}, {**QUOTE, "start": 9, "end": 3}, {**QUOTE, "section": "no spaces allowed"}, {**QUOTE, "start": True},
                {**QUOTE, "extra": 1}, "text"):
        with pytest.raises(WriteError) as e:
            check(bad)
        assert e.value.status == 400
    for bad in ({**QUOTE, "text": "  "}, {**QUOTE, "text": "x" * 2001}, {**QUOTE, "text": "a\x00b"}):
        with pytest.raises(WriteError) as e:
            check(bad)
        assert e.value.status == 422
    pick = talkwrites.TalkWrites._check_picked
    assert pick(None) == [] and pick(["report-1", "report-1", "report-2"]) == ["report-1", "report-2"]
    for bad in ("report-1", [1], ["no spaces"], [f"report-{i}" for i in range(7)]):
        with pytest.raises(WriteError):
            pick(bad)


def test_the_route_takes_the_quote_and_the_picks_as_fields_and_refuses_others(tmp_path):
    w = talkwrites.TalkWrites(tmp_path, JONATHAN, None, None)
    with pytest.raises(WriteError) as e:
        w.ask({"asked": "hi", "quotes": []})
    assert "quote and picked" in str(e.value)
    with pytest.raises(WriteError) as e:
        w.ask({"asked": "hi", "quote": {"report": "r"}})
    assert e.value.status == 400


# ---- the feed ----
def turn(**over):
    t = {"id": TURN, "at": "2026-12-10T12:00:00Z", "by": JONATHAN, "asked": "look into images", "status": "ready", "answered": True,
         "sentences": [{"text": "Researchers will look into that.", "rests": []}], "rests_on": [], "kind": "asked", "for": [],
         "mine": True, "shared": True, "quote": None, "research": None, "research_problem": "", "writeup": False}
    t.update(over)
    return t


def inputs(turns, research_=None, person=JONATHAN):
    return SimpleNamespace(turns=turns, person=person, research=research_)


def run(jobs, report="", running=True):
    return {"id": "run-1", "at": "2026-12-10T12:00:05Z", "turn": TURN, "report": report, "running": running, "jobs": jobs}


JOBS = [{"name": "rules", "topic": "Clipboard history", "status": "running", "done": 2, "total": 4},
        {"name": "field", "topic": "Image handling", "status": "done", "done": 3, "total": 3},
        {"name": "problem", "topic": "Copy alerts", "status": "running", "done": 0, "total": 2}]


def test_the_researchers_are_one_row_each_under_one_line_that_says_how_many_and_on_what():
    made = talkacts.research_messages(inputs([turn(research={"kind": "ask", "question": "how images are stored"})], {"reports": [], "runs": [run(JOBS)]}))
    assert [m["text"] for m in made] == ["Clipboard history: 2 of 4 checked", "Image handling: finished", "Copy alerts: 0 of 2 checked"]
    assert all(m["act"]["kind"] == "researched" and m["from"] == "agent" and m["conv"] == "team" for m in made)
    folded = talkacts.fold(made)
    assert len(folded) == 1 and folded[0]["summary"] == "Sent 3 researchers on how images are stored"
    assert [a["id"] for a in folded[0]["acts"]] == ["research:run-1:row0", "research:run-1:row1", "research:run-1:row2"]


def test_the_rows_say_how_far_along_only_while_it_runs_and_a_stopped_researcher_says_so():
    done = talkacts.research_messages(inputs([turn()], {"reports": [], "runs": [run([{"name": "rules", "topic": "A", "status": "done", "done": 4, "total": 4}], report="report-1", running=False)]}))
    assert [m["text"] for m in done] == ["A: finished"]
    stopped = talkacts.research_messages(inputs([turn()], {"reports": [], "runs": [run([{"name": "rules", "topic": "A", "status": "stopped", "done": 1, "total": 4}])]}))
    assert stopped[0]["text"] == "A: stopped"
    bare = talkacts.research_messages(inputs([turn()], {"reports": [], "runs": [run([])]}))
    assert [m["text"] for m in bare] == ["look into images: starting"]


def test_a_run_with_one_researcher_says_one_researcher_and_the_topic_is_cut_when_long():
    made = talkacts.research_messages(inputs([turn(asked="x" * 100)], {"reports": [], "runs": [run(JOBS[:1])]}))
    assert talkacts.fold(made)[0]["summary"] == "Sent 1 researcher on " + "x" * 59 + "…"


def test_a_run_of_a_turn_this_feed_does_not_have_is_left_out_and_a_kept_turn_keeps_its_research_in_you():
    assert talkacts.research_messages(inputs([], {"reports": [], "runs": [run(JOBS)]})) == []
    assert talkacts.research_messages(inputs([turn()], None)) == []
    kept = talkacts.research_messages(inputs([turn(**{"for": [JONATHAN]})], {"reports": [], "runs": [run(JOBS)]}))
    assert {m["conv"] for m in kept} == {"you"}
    assert talkacts.research_messages(inputs([turn(**{"for": ["emma"]})], {"reports": [], "runs": [run(JOBS)]})) == []   # another person's kept turn is not this feed's


def test_a_finished_report_is_a_card_that_opens_its_place_on_the_shelf_and_says_which_kind():
    reports = [{**REPORTS[0], "turn": TURN, "follows_up": "report-0", "at": "2026-12-10T11:52:00Z"}, {**REPORTS[1], "turn": TURN}]
    first, follow = talkacts.research_messages(inputs([turn()], {"reports": reports, "runs": []}))
    assert follow["text"] == "Here's the report." and follow["card"]["href"] == "#/research/report-2" and follow["card"]["open"] == "Open"
    assert first["text"] == "They're back. I wrote it up as its own report, under the first one on the shelf."
    assert first["card"]["title"] == "Clipboard" and first["card"]["meta"].startswith("follow-up · ") and first["card"]["href"] == "#/research/report-1"
    assert talkchat.href_of("ResearchReport", "report-1") == "#/research/report-1" and talkchat.href_of("ResearchReport", "") == ""


def test_the_feed_has_the_researchers_the_card_and_the_asked_message_with_its_quote():
    t = turn(quote={"id": "quote-1", "by": JONATHAN, "text": "a history of copies", "words": ""}, research={"kind": "ask", "question": "images"})
    report = {**REPORTS[0], "turn": TURN, "at": "2026-12-10T12:09:00Z"}
    feed = talkchat.build(talkchat.Inputs(person=JONATHAN, turns=[t], state=talkchat.empty_state(), found=None, news=None, take=None, handed=[],
                                          people=[JONATHAN], decided={"count": 0}, research={"reports": [report], "runs": [run(JOBS)]}))
    msgs = feed["team"]["messages"]
    assert msgs[0]["id"] == TURN + ":asked" and msgs[0]["quote"] == {"text": "a history of copies", "by": JONATHAN}
    group = next(m for m in msgs if m.get("kind") == "acts")
    assert group["summary"] == "Sent 3 researchers on images"
    card = next(m for m in msgs if m["id"] == "research:report-1:back")
    assert card["card"]["href"] == "#/research/report-1" and "conv" not in card and not any("conv" in m for m in msgs)
    assert feed["you"]["messages"] == []


def test_two_research_questions_group_each_runs_rows_under_their_own_question():
    t1 = turn(id="talkturn-jonathan-1", at="2026-12-10T12:00:00Z", asked="look into images")
    t2 = turn(id="talkturn-jonathan-2", at="2026-12-10T12:20:00Z", asked="look into pins")
    run1 = {**run(JOBS[:2], report="report-1", running=False), "id": "run-1", "turn": t1["id"], "at": "2026-12-10T12:00:05Z"}
    run2 = {**run(JOBS), "id": "run-2", "turn": t2["id"], "at": "2026-12-10T12:20:05Z"}
    report = {**REPORTS[0], "turn": t1["id"], "at": "2026-12-10T12:10:00Z"}
    feed = talkchat.build(talkchat.Inputs(person=JONATHAN, turns=[t1, t2], state=talkchat.empty_state(), found=None, news=None, take=None, handed=[],
                                          people=[JONATHAN], decided={"count": 0}, research={"reports": [report], "runs": [run1, run2]}))
    msgs = feed["team"]["messages"]
    groups = [m for m in msgs if m.get("kind") == "acts"]
    assert [g["summary"] for g in groups] == ["Sent 2 researchers on look into images", "Sent 3 researchers on look into pins"]
    assert [[a["id"] for a in g["acts"]] for g in groups] == [["research:run-1:row0", "research:run-1:row1"], ["research:run-2:row0", "research:run-2:row1", "research:run-2:row2"]]
    ids = [m["id"] for m in msgs]
    assert ids.index(groups[0]["id"]) < ids.index("research:report-1:back") < ids.index(groups[1]["id"])   # the first report sits above the second question's rows
    assert ids[ids.index(groups[0]["id"]) + 1] == "talkturn-jonathan-1:s0" and ids[ids.index(groups[1]["id"]) + 1] == "talkturn-jonathan-2:s0"   # each group is above its own question's answer
    assert not any("turn" in m for m in msgs) and not any("turn" in a for g in groups for a in g["acts"])
    assert sum(1 for g in groups for a in g["acts"] if a["act"].get("stop")) == 3   # only the second run is still running


def test_a_kept_turns_research_is_in_you_not_in_team():
    t = turn(**{"for": [JONATHAN], "everyone": False})
    feed = talkchat.build(talkchat.Inputs(person=JONATHAN, turns=[t], state=talkchat.empty_state(), found=None, news=None, take=None, handed=[],
                                          people=[JONATHAN], decided={"count": 0}, research={"reports": [], "runs": [run(JOBS)]}))
    assert any(m.get("kind") == "acts" for m in feed["you"]["messages"]) and not any(m.get("kind") == "acts" for m in feed["team"]["messages"])


def test_a_judgment_is_kept_as_the_persons_view_with_their_words_in_the_row():
    t = turn(asked="this feels overhyped", research=None, quote={"id": "quote-1", "by": "emma", "text": "a solved problem", "words": "this feels overhyped"}, by="emma", mine=False)
    made = talkchat.turn_messages(t, JONATHAN)
    view = next(m for m in made if m["id"] == TURN + ":view")
    assert view["text"] == "Kept as Emma’s view" and view["act"]["kind"] == "kept" and view["act"]["detail"] == "“this feels overhyped”" and view["act"]["names"] == ["Emma"]
    assert talkacts.fold([view])[0]["summary"] == "Kept as Emma’s view"
    assert not any(m["id"].endswith(":view") for m in talkchat.turn_messages(turn(quote={"id": "q", "by": "emma", "text": "x", "words": ""}), JONATHAN))
    ask = turn(quote={"id": "q", "by": JONATHAN, "text": "x", "words": "words"}, research={"kind": "ask", "question": "q", "follows_up": "report-1"})
    assert not any(m["id"].endswith(":view") for m in talkchat.turn_messages(ask, JONATHAN))


def test_a_compare_is_answered_as_a_reply_with_the_quiet_line_and_an_offer_to_write_it_up_once():
    t = turn(asked="compare Clipboard and Pins", research={"kind": "compare", "reports": ["report-1", "report-2"]})
    made = talkchat.turn_messages(t, JONATHAN)
    read = next(m for m in made if m["id"] == TURN + ":read")
    assert read["text"] == "Read both reports; no new research needed" and talkacts.fold([read])[0]["summary"] == "Read both reports; no new research needed"
    offer = next(m for m in made if m["id"] == TURN + ":compare")
    assert [(b["id"], b["label"], b["kind"]) for b in offer["buttons"]] == [("writeup", "Write this up as a report on the shelf", "reply")]
    after = talkchat.turn_messages(turn(research=t["research"], writeup=True), JONATHAN)
    assert not any(m["id"].endswith(":compare") for m in after)
    theirs = talkchat.turn_messages(turn(research=t["research"], mine=False), JONATHAN)
    assert any(m["id"].endswith(":read") for m in theirs) and not any(m["id"].endswith(":compare") for m in theirs)
    three = talkchat.turn_messages(turn(research={"kind": "compare", "reports": ["a", "b", "c"]}), JONATHAN)
    assert next(m for m in three if m["id"].endswith(":read"))["text"] == "Read all 3 reports; no new research needed"


def test_the_turn_as_shown_carries_the_quote_the_research_and_the_write_up(tw):
    shown = tw._shown({"id": TURN, "at": "x", "by": JONATHAN, "asked": "a", "status": "ready", "quote": {"text": "t"}, "research": {"kind": "ask"},
                       "research_problem": "p", "writeup": True}, True, "")
    assert (shown["quote"], shown["research"], shown["research_problem"], shown["writeup"]) == ({"text": "t"}, {"kind": "ask"}, "p", True)
    bare = tw._shown({"id": TURN, "at": "x", "by": JONATHAN, "asked": "a", "status": "ready"}, True, "")
    assert (bare["quote"], bare["research"], bare["research_problem"], bare["writeup"]) == (None, None, "", False)


def test_the_write_up_tap_goes_through_the_feed_button_to_the_turn(tw):
    from gatekeeper import talkchatwrites
    chat = talkchatwrites.TalkChatWrites.__new__(talkchatwrites.TalkChatWrites)
    chat.talk = tw
    tw._save(finish(tw, "compare them", want("compare", "", "", ["report-1", "report-2"])))
    assert chat._do(TURN + ":compare", "writeup", None, {"edit": None}, "team", None, None, None, None, {}) is None
    assert tw.crew.calls == [("compare", (JONATHAN, ["report-1", "report-2"], TURN))]
    with pytest.raises(WriteError) as e:
        chat._do(TURN + ":other", "writeup", None, {"edit": None}, "team", None, None, None, None, {})
    assert e.value.status == 404


# ---- the reads, against a real copy ----
def test_the_shelf_reads_parse_on_a_copy_with_the_shelfs_kinds_and_answer_nothing_when_nothing_was_written(world, ups):
    from gatekeeper.pagedata import PageData
    ready(world, ups)   # the read-only server needs the graph a running `up` builds
    data = PageData(world.laptop)
    try:
        assert talkrecords.shelf_kinds_allow(research._kinds_in_force(world.laptop))
        assert talkrecords.read_research(data) == {"reports": [], "runs": []}
        assert talkrecords.read_quotes(data) == {}
        assert talk.shelf_reports(data) == []
    finally:
        data.close()


def test_a_report_written_before_the_shelf_is_titled_by_its_day():
    assert talkrecords._day_title("2026-12-09T10:00:00Z") == "Research of 9 December" and talkrecords._day_title("") == "Research"


# ---- the review fixes (R4, R5, R7 to R12) ----
def test_a_start_the_crew_says_it_did_not_make_is_one_quiet_line_and_records_no_research(tw):
    tw.crew.answer = (200, {"started": False, "why": "a crew run of this copy is already running"})
    done = finish(tw, "research images", want("ask", "images"))
    assert done["research_problem"] == "Research didn't start: a crew run of this copy is already running"
    assert "research" not in done and done["shared"] is True
    t = tw._shown(done, True, "")
    assert talkchat.turn_messages({**t, "answered": True}, JONATHAN)[1]["note"].endswith("Research didn't start: a crew run of this copy is already running")
    tw.crew.answer = (202, {"started": True, "why": ""})
    started = finish(tw, "research images", want("ask", "images"))
    assert started["research"]["kind"] == "ask" and not started.get("research_problem")


def test_a_run_that_never_appeared_after_the_runner_refused_is_a_quiet_line_in_the_turns_group():
    found = {"reports": [], "runs": [], "refused": {TURN: "the claude command was not found"}}
    made = talkacts.research_messages(inputs([turn(research={"kind": "ask", "question": "images"})], found))
    assert [m["text"] for m in made] == ["Research didn't start: the claude command was not found"]
    assert talkacts.fold(made)[0]["summary"] == "Research didn't start: the claude command was not found"
    assert talkacts.research_messages(inputs([], found)) == []   # a turn this feed does not have


def test_the_refusal_belongs_to_the_newest_asked_turn_that_has_no_run(monkeypatch, tmp_path):
    from gatekeeper import crewwrites, talkchatwrites
    chat = talkchatwrites.TalkChatWrites.__new__(talkchatwrites.TalkChatWrites)
    chat.root = tmp_path
    monkeypatch.setattr(crewwrites, "last_error", lambda root: "no claude")
    asked = lambda i: {"id": i, "research": {"kind": "ask"}}   # noqa: E731
    assert chat._refused([asked("a"), asked("b")], [{"turn": "a"}]) == {"b": "no claude"}
    assert chat._refused([asked("a")], [{"turn": "a"}]) == {} and chat._refused([{"id": "c", "research": None}], []) == {}
    monkeypatch.setattr(crewwrites, "last_error", lambda root: None)   # the runner is still starting, or left nothing
    assert chat._refused([asked("a")], []) == {}


def test_the_words_kept_as_a_view_are_one_line_cut_at_a_word_to_500_characters(tw):
    long = "this feels overhyped\n\n" + "word " * 200
    done = finish(tw, long, want("view"), quote={**QUOTE, "by": JONATHAN, "words": ""})
    kept = tw.quotes[0][5]
    assert "\n" not in kept and len(kept) <= 500 and kept.endswith("word…") and kept.startswith("this feels overhyped word word")
    assert done["quote"]["words"] == kept
    short = finish(tw, "line one\n  line two", want("view"), quote={**QUOTE, "by": JONATHAN, "words": ""})
    assert tw.quotes[-1][5] == "line one line two" and short["quote"]["words"] == "line one line two"
    exact = "x" * 500
    assert talkwrites.TalkWrites._view_words(exact) == exact and talkwrites.TalkWrites._view_words("x" * 501) == "x" * 499 + "…"


def test_a_running_run_says_when_it_stops_by_itself_and_has_a_stop_link_and_a_finished_one_has_neither():
    running = {**run(JOBS), "rules": {"minutes": 20, "cap_usd": 5}}
    made = talkacts.research_messages(inputs([turn()], {"reports": [], "runs": [running]}))
    assert made and all(m["act"]["detail"] == "Stops by itself at 20 min or $5." and m["act"]["stop"] is True for m in made)
    assert talkacts.stops_line({"minutes": 7.5, "cap_usd": 0.5}) == "Stops by itself at 7.5 min or $0.5."
    unknown = talkacts.research_messages(inputs([turn()], {"reports": [], "runs": [run(JOBS)]}))   # rules not known: the link stays, no line
    assert all(m["act"]["detail"] == "" and m["act"]["stop"] is True for m in unknown) and talkacts.stops_line({"minutes": None}) == ""
    done = talkacts.research_messages(inputs([turn()], {"reports": [], "runs": [{**running, "running": False, "report": "report-1"}]}))
    assert all(m["act"]["detail"] == "" and "stop" not in m["act"] for m in done)
    assert talkacts.fold(made)[0]["acts"][0]["act"]["stop"] is True   # it survives folding


def test_a_researcher_row_says_what_it_looks_into_never_the_jobs_own_name():
    jobs = [{"name": "rules"}, {"name": "field"}, {"name": "problem"}, {"name": "judge"},
            {"name": "review-1", "items": ["a case made on part choice-1 (Pins)", "a case made on the idea as a whole"]},
            {"name": "review-2", "items": ["a case made on the idea as a whole"]},
            {"name": "other", "items": ["a first checklist item"]}, {"name": "other"},
            {"name": "rules", "topic": "  its own\ntopic "}]
    rows = [m["text"] for m in talkacts.research_messages(inputs([turn()], {"reports": [], "runs": [run(jobs, running=False)]}))]
    assert rows == ["the event's rules and judges: finished", "the closest entries and the ideas nobody took: finished",
                    "first-hand accounts of the problem: finished", "evidence for each scoring line: finished", "the case for Pins: finished",
                    "the case for the idea: finished", "a first checklist item: finished", "the question: finished", "its own topic: finished"]
    assert not any(n in " ".join(rows) for n in ("review-1", "review-2", "judge:"))


def test_the_feeds_jobs_carry_the_run_record_topic_the_checklist_items_and_the_rules(monkeypatch, tmp_path):
    from gatekeeper import talkchatwrites
    chat = talkchatwrites.TalkChatWrites.__new__(talkchatwrites.TalkChatWrites)
    chat.person, chat.data, chat.root = JONATHAN, None, tmp_path
    live = {"id": "run-1", "running": True, "rules": {"minutes": 20, "cap_usd": 5},
            "jobs": [{"name": "field", "topic": "rival entries", "status": "running", "checklist": [{"item": "one", "done": True}, {"item": "two", "done": False}]}]}
    monkeypatch.setattr(talkrecords, "read_research", lambda data: {"reports": [], "runs": [{"id": "run-1", "at": "", "turn": TURN, "report": ""}]})
    chat.data = SimpleNamespace(research=lambda person: {"runs": [live]})
    got = chat._research(chat.data, [{"id": TURN}])
    assert got["runs"][0]["rules"] == {"minutes": 20, "cap_usd": 5} and got["runs"][0]["running"] is True
    assert got["runs"][0]["jobs"] == [{"name": "field", "topic": "rival entries", "status": "running", "items": ["one", "two"], "done": 1, "total": 2}]


def test_a_report_fact_line_has_no_footnote_marks():
    line = talk.report_line({**REPORTS[0], "short": "Clipboard apps keep a history.[^note-1] Pins do too [^note-2].\nThey last."})
    assert "[^" not in line and line.endswith("Clipboard apps keep a history. Pins do too. They last.")


def local_item():
    return {"id": "local-note:n1", "key": "k1", "kind": "local-note", "title": "Share “Praise” with the team, or keep it here",
            "why": "It names people: shared only if you say so", "at": "", "opens": "", "parts": [], "helper_waiting": False, "note": "n1"}


def test_a_kept_note_in_talk_has_its_own_two_actions_and_opens_nothing():
    found = {"item": local_item(), "more": 0, "happened": "", "for": [], "question": None, "items": []}
    item = talkchat.queue_item(SimpleNamespace(found=found))
    assert [(b["id"], b["label"], b["kind"]) for b in item.buttons] == [("share", "Share with the team", "reply"), ("keep", "Keep it here", "reply")]
    old = {**local_item(), "opens": "#/research"}
    assert not any(b["kind"] == "open" for b in talkchat.queue_item(SimpleNamespace(found={**found, "item": old})).buttons)
    other = {**local_item(), "kind": "marks", "opens": "#/event"}   # another item keeps its Open and Not yet
    assert [b["id"] for b in talkchat.queue_item(SimpleNamespace(found={**found, "item": other})).buttons] == ["open", "notyet"]


def test_sharing_a_kept_note_in_talk_calls_the_research_share_and_keeping_it_only_hides_the_item(monkeypatch, tmp_path):
    from gatekeeper import talknext, talkchatwrites
    chat = talkchatwrites.TalkChatWrites.__new__(talkchatwrites.TalkChatWrites)
    crew = FakeCrew()
    chat.root, chat.person, chat.data, chat.talk = tmp_path, JONATHAN, None, SimpleNamespace(_crew=lambda: crew)
    monkeypatch.setattr(talknext, "next_thing", lambda data, person, state: {"item": local_item(), "more": 0, "question": None})
    monkeypatch.setattr(talknext, "write_state", lambda *a: None)
    nstate = {"dismissed": {}}
    assert chat._next("k1", "keep", nstate) is None and crew.shared == [] and "k1" in nstate["dismissed"]
    nstate = {"dismissed": {}}
    assert chat._next("k1", "share", nstate) is None and crew.shared == [{"note": "n1"}] and "k1" in nstate["dismissed"]
    with pytest.raises(WriteError) as e:
        chat._next("k1", "other", {"dismissed": {}})
    assert e.value.status == 404
    with pytest.raises(WriteError) as e:   # a different item is waiting now
        chat._next("k2", "share", {"dismissed": {}})
    assert e.value.status == 409 and len(crew.shared) == 1


def test_a_report_may_be_rested_on_only_where_the_helper_slip_in_force_has_the_line(monkeypatch, tmp_path):
    from gatekeeper import copy as copymod, slips
    kinds = SimpleNamespace(links={"RESTS_ON": {("TalkTurn", "ResearchReport")}})
    held = [[]]
    monkeypatch.setattr(research, "_kinds_in_force", lambda root: kinds)
    monkeypatch.setattr(talkrecords, "_helper_name", lambda c: "helper-1")
    monkeypatch.setattr(slips, "parse_grant", lambda line, k: SimpleNamespace(line=lambda: line))
    monkeypatch.setattr(copymod.Copy, "open", staticmethod(lambda p: None))
    monkeypatch.setattr(copymod, "load_slipbook", lambda c: (SimpleNamespace(current=lambda name: SimpleNamespace(grants=[SimpleNamespace(line=lambda l=l: l) for l in held[0]])), None))
    assert talkrecords.rests_on_reports(tmp_path) is False   # the copy's kinds have the shelf, the slip is the older one
    held[0] = [*talkrecords.SLIP_LINES]
    assert talkrecords.rests_on_reports(tmp_path) is False
    held[0] = [*talkrecords.SLIP_LINES, talkrecords.REPORT_REST_LINE]
    assert talkrecords.rests_on_reports(tmp_path) is True
    kinds.links = {"RESTS_ON": {("TalkTurn", "Version")}}   # the copy's kinds lack the link
    assert talkrecords.rests_on_reports(tmp_path) is False
    monkeypatch.setattr(talkrecords, "_helper_name", lambda c: None)
    kinds.links = {"RESTS_ON": {("TalkTurn", "ResearchReport")}}
    assert talkrecords.rests_on_reports(tmp_path) is False   # no helper running


def test_the_facts_offer_report_lines_only_where_a_turn_may_rest_on_a_report(monkeypatch, tmp_path):
    from test_talk_facts import played_until
    from gatekeeper.pagedata import PageData
    data = PageData(played_until(tmp_path, None))
    try:
        monkeypatch.setattr(talkrecords, "read_research", lambda d: {"reports": REPORTS, "runs": []})
        for allowed in (False, True):
            monkeypatch.setattr(talkrecords, "rests_on_reports", lambda root, allowed=allowed: allowed)
            got = [f for f in talk.facts(data, []) if f["kind"] == "ResearchReport"]
            assert [f["item"] for f in got] == (["report-1", "report-2"] if allowed else [])
    finally:
        data.close()
