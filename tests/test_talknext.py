"""The talk box's "one thing at a time" (src/gatekeeper/talknext.py and talknextwrites.py): the fixed order and the
dismissals, the line of what happened, who an item is for, the suggestion through a stand-in for Anthropic (a made-up
key, no real call) and its cache, and the contract's `talk_next` section.

The graph tests build an open question the way the open questions tests do. Every passkey is a software passkey."""

import json
import time
from pathlib import Path

import pytest

from gatekeeper import assistant, handout, talknext
from gatekeeper.pagedata import PageData
from gatekeeper.talknextwrites import TalkNextWrites
from talknext_standin import TalkNextStandIn
from test_question_reads import A1, A2, NOTE2, NOTE3, T, asked, clock, note, picked, put, world  # noqa: F401  (fixtures)
from test_question_statements import O1, O2, Q1, SIGNIN
from test_research_notes import NOTE1

ROOT = Path(__file__).resolve().parents[1]
FAKE_KEY = "sk-ant-test-0123456789-talknext-not-a-real-key"
NOBODY = talknext.empty_state()


# ---- a made-up page for the order rule ----------------------------------------------------------

class FakeData:
    root = Path("/no/such/copy")

    def __init__(self, items, questions=None, versions=()):
        self.items, self.questions, self.versions = items, questions, list(versions)

    def queue(self, person=None):
        return {"items": self.items}

    def _questions_for_queue(self):
        return None if self.questions is None else {"questions": self.questions}

    def changes(self):
        return {"changes": self.versions}


def item(id_, kind, at, parts=()):
    return {"id": id_, "kind": kind, "title": id_, "why": "", "at": at, "opens": "#/research", "parts": list(parts),
            "helper_waiting": False}


def question(qid, at, options=2, notes=(), pick=None, under=None):
    opts = [{"id": f"{qid}-o{n}", "title": f"Option {n}", "evidence": [n_ for n_ in notes if n_["option"] == f"{qid}-o{n}"]}
            for n in range(1, options + 1)]
    return {"id": qid, "title": f"Question {qid}", "at": at, "asked_by": "theo", "asked_in": f"v-{qid}", "under": under,
            "options": opts, "pick": pick}


def qitem(q, newest="", at=None):
    return item(f"question:{q['id']}:{newest}", "question", at or q["at"])


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "questions")


def order_of(data, state=NOBODY):
    found = talknext.next_thing(data, "maya", state)
    return [i["id"] for i in found["items"]], found


def test_an_open_question_with_options_first_then_judgment_suggestion_marks_and_a_kept_note():
    q = question("q1", "2026-12-06T10:30:00Z")
    items = [item("local-note:n1", "local-note", "2026-12-06T09:00:00Z"), item("marks:r1", "marks", "2026-12-06T09:01:00Z"),
             item("suggestion:r1:0", "suggestion", "2026-12-06T09:02:00Z"), item("judgment:l1:", "judgment", "2026-12-06T09:03:00Z"),
             qitem(q)]
    ids, found = order_of(FakeData(items, [q]))
    assert ids == ["question:q1:", "judgment:l1:", "suggestion:r1:0", "marks:r1", "local-note:n1"]
    assert found["item"]["id"] == "question:q1:" and found["more"] == 4


def test_the_oldest_waiting_is_first_in_each_kind_and_a_question_is_ordered_by_when_it_was_asked():
    old, new = question("q1", "2026-12-06T10:00:00Z"), question("q2", "2026-12-06T10:30:00Z")
    # q1 has a newer note, so the queue's own `at` for it is later; the question's own time still puts it first
    items = [qitem(new), qitem(old, "n9", at="2026-12-06T11:00:00Z"),
             item("judgment:b:", "judgment", "2026-12-06T08:00:00Z"), item("judgment:a:", "judgment", "2026-12-06T07:00:00Z")]
    ids, _ = order_of(FakeData(items, [old, new]))
    assert ids == ["question:q1:n9", "question:q2:", "judgment:a:", "judgment:b:"]


def test_a_question_with_no_option_yet_waits_behind_every_kind():
    bare, full = question("q1", "2026-12-06T08:00:00Z", options=0), question("q2", "2026-12-06T10:00:00Z")
    items = [qitem(bare), item("local-note:n1", "local-note", "2026-12-06T07:00:00Z"), qitem(full)]
    assert order_of(FakeData(items, [bare, full]))[0] == ["question:q2:", "local-note:n1", "question:q1:"]


def test_a_dismissed_question_stays_dismissed_when_a_new_note_changes_its_item_id_but_another_item_is_keyed_on_its_own_id():
    q = question("q1", "2026-12-06T10:00:00Z")
    state = {"shown": {}, "dismissed": {"q1": "2026-12-06T10:05:00Z", "judgment:l1:": "2026-12-06T10:05:00Z"}}
    items = [qitem(q, "n2"), item("judgment:l1:", "judgment", "2026-12-06T09:00:00Z"),
             item("judgment:l1:n7", "judgment", "2026-12-06T09:30:00Z")]   # new evidence makes the judgment a new item
    ids, found = order_of(FakeData(items, [q]), state)
    assert ids == ["judgment:l1:n7"] and found["more"] == 0


def test_with_nothing_waiting_there_is_no_item_and_nothing_to_say_for_nobody():
    found = talknext.next_thing(FakeData([]), "maya", NOBODY)
    assert found["item"] is None and found["more"] == 0 and found["for"] == [] and found["happened"] == ""


def test_the_question_item_holds_each_option_with_its_notes_for_and_against():
    notes = [{"note": "n1", "title": "Texts work", "summary": "five of five", "stance": "supports", "at": "t", "option": "q1-o1"},
             {"note": "n2", "title": "Email is slow", "summary": "", "stance": "contradicts", "at": "t", "option": "q1-o1"},
             {"note": "n3", "title": "About email", "summary": "", "stance": "is about", "at": "t", "option": "q1-o2"}]
    q = question("q1", "2026-12-06T10:00:00Z", notes=notes)
    shown = talknext.next_thing(FakeData([qitem(q)], [q]), "maya", NOBODY)["item"]["question"]
    first, second = shown["options"]
    assert [n["note"] for n in first["for"]] == ["n1"] and [n["note"] for n in first["against"]] == ["n2"]
    assert second["for"] == [] and second["against"] == []   # a note that is only about the option is neither


def test_the_state_is_kept_per_person_and_a_bad_file_reads_as_empty(tmp_path):
    assert talknext.read_state(tmp_path, "maya") == NOBODY and talknext.read_state(tmp_path, None) == NOBODY
    talknext.write_state(tmp_path, "maya", {"shown": {"q1": "a"}, "dismissed": {"q2": "b"}})
    assert talknext.read_state(tmp_path, "maya") == {"shown": {"q1": "a"}, "dismissed": {"q2": "b"}}
    assert talknext.read_state(tmp_path, "theo") == NOBODY
    (tmp_path / "talk" / "next" / "theo.json").write_text("[1,", encoding="utf-8")
    assert talknext.read_state(tmp_path, "theo") == NOBODY
    assert not (tmp_path / "queue").exists()   # the queue's own file is never written


# ---- what happened ------------------------------------------------------------------------------

def v(id_, at, signer, sentence):
    return {"id": id_, "at": at, "signer": signer, "sentence": sentence}


def test_a_change_a_pick_and_a_question_each_have_their_fixed_words_and_the_newest_wins():
    versions = [v("v1", "2026-12-06T11:02:00Z", "priya", "Google sign-in dropped.")]
    assert talknext.happened(versions, []) == "Priya made a change at 2026-12-06T11:02:00Z: “Google sign-in dropped.”"
    asking = question("q1", "2026-12-06T10:30:00Z")
    assert talknext.happened([], [asking]) == "Theo asked the team at 2026-12-06T10:30:00Z: “Question q1”"
    picked_ = question("q2", "2026-12-06T10:00:00Z", pick={"at": "2026-12-06T10:40:00Z", "by": "maya", "option_title": "Texts", "version": "v9"})
    assert talknext.happened([], [picked_]) == "Maya picked “Texts” for “Question q2” at 2026-12-06T10:40:00Z"
    assert talknext.happened(versions, [asking, picked_]).startswith("Priya made a change")   # 11:02 is the newest
    older = [v("v1", "2026-12-06T10:00:00Z", "priya", "Old.")]
    assert talknext.happened(older, [asking, picked_]).startswith("Maya picked")


def test_the_version_that_carries_a_question_or_a_pick_is_not_also_a_change():
    asking = question("q1", "2026-12-06T10:30:00Z")
    versions = [v("v-q1", "2026-12-06T10:30:00Z", "theo", "Open question: which?")]
    assert talknext.happened(versions, [asking]) == "Theo asked the team at 2026-12-06T10:30:00Z: “Question q1”"
    done = question("q2", "2026-12-06T09:00:00Z", pick={"at": "2026-12-06T10:40:00Z", "by": "maya", "option_title": "A", "version": "v3"})
    assert talknext.happened([v("v3", "2026-12-06T10:40:00Z", "maya", "A: picked.")], [done]).startswith("Maya picked")


def test_a_name_that_is_not_all_lower_case_is_shown_as_stored_and_a_long_sentence_is_cut():
    long = "word " * 60
    line = talknext.happened([v("v1", "2026-12-06T11:02:00Z", "McKay", long)], [])
    assert line.startswith("McKay made a change") and line.endswith("…”") and len(line) < 200


def test_the_words_never_say_signed():
    line = talknext.happened([v("v1", "2026-12-06T11:02:00Z", "maya", "Signed off on texts.")], [])
    assert "igned" not in line and "confirmed off on texts" in line


# ---- the graph: a real open question ------------------------------------------------------------

def read_item(world, state=NOBODY):
    world.close_all()
    with PageData(world.laptop) as data:
        return talknext.next_thing(data, "maya", state)


def test_a_real_open_question_is_the_item_with_its_options_notes_and_what_happened(world, clock, on):
    gk = asked(world, clock)
    put(gk, action="add_link", link="SUPPORTS", from_id=NOTE1, to_id=O1)
    note(gk, NOTE2, O1, "CONTRADICTS", agent=A2, title="Volunteers like email", summary="two of five said so")
    found = read_item(world)
    item_ = found["item"]
    assert item_["kind"] == "question" and item_["key"] == Q1 and item_["opens"] == f"#/question/{Q1}"
    assert found["more"] == 0 and found["for"] == []
    assert found["happened"] == "Maya asked the team at 2026-12-06T10:30:00Z: “Which sign-up flow?”"
    first, second = item_["question"]["options"]
    assert first["id"] == O1 and [n["note"] for n in first["for"]] == [NOTE1]
    assert [(n["note"], n["title"]) for n in first["against"]] == [(NOTE2, "Volunteers like email")]
    assert second["id"] == O2 and second["for"] == [] and second["against"] == []


def test_a_dismissed_real_question_stays_dismissed_when_a_new_note_lands(world, clock, on):
    gk = asked(world, clock)
    state = {"shown": {}, "dismissed": {Q1: "2026-12-06T10:31:00Z"}}
    assert read_item(world, state)["item"] is None
    gk = world.open(world.laptop)
    clock.t = T["late note"]
    note(gk, NOTE3, O2, "SUPPORTS", title="Email works")
    assert read_item(world, state)["item"] is None
    assert read_item(world)["item"]["id"].endswith(NOTE3)   # for someone who did not dismiss it, the id names the new note


def test_a_picked_real_question_is_gone_and_the_pick_is_what_happened(world, clock, on):
    picked(world, clock)
    found = read_item(world)
    assert found["item"] is None
    assert found["happened"].startswith("Maya picked “Text message sign-up” for “Which sign-up flow?” at ")


def test_with_the_questions_switch_off_there_is_no_question_item_and_the_change_is_what_happened(world, clock, monkeypatch):
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    asked(world, clock)
    found = read_item(world)
    assert found["item"] is None
    assert found["happened"].startswith("Maya made a change at ")


# ---- who an item is for -------------------------------------------------------------------------

def test_the_people_of_a_laptop_are_the_persons_whose_slip_names_that_copy(world):
    assert talknext.people_of(world.laptop, {"laptop"}) == ["maya"]
    assert talknext.people_of(world.laptop, {"cloud"}) == []
    assert talknext.people_of(world.laptop, set()) == [] and talknext.people_of(world.laptop, {""}) == []
    assert talknext.people_of(world.tmp / "no-such-copy", {"laptop"}) == []


def test_an_item_whose_part_is_handed_out_is_for_the_people_of_that_laptop_else_for_everyone(world, clock, on, monkeypatch):
    asked(world, clock)
    world.close_all()
    held = {SIGNIN: {"handout": "h1", "laptop": "laptop", "by": "", "why": "", "at": ""}}
    with PageData(world.laptop) as data:
        assert talknext.next_thing(data, "maya", NOBODY)["for"] == []       # no handout: everyone
        monkeypatch.setattr(handout, "current", lambda d: held)
        assert talknext.next_thing(data, "maya", NOBODY)["for"] == ["maya"]
        held[SIGNIN]["laptop"] = ""                                          # taken back from every laptop
        assert talknext.next_thing(data, "maya", NOBODY)["for"] == []
        held[SIGNIN]["laptop"] = "cloud"                                     # a laptop with no person
        assert talknext.next_thing(data, "maya", NOBODY)["for"] == []
        held[SIGNIN]["laptop"] = "laptop"
        held["some-other-part"] = {"laptop": "cloud"}
        assert talknext.next_thing(data, "maya", NOBODY)["for"] == ["maya"]  # only the item's own parts count


# ---- the suggestion -----------------------------------------------------------------------------

def sq(notes=(), options=2):
    """A `questionstate.read` question with `options` options and notes as (option number, stance, note id)."""
    opts = [{"id": f"o{n}", "title": f"Option {n}", "evidence": [
        {"note": nid, "title": f"Note {nid}", "summary": "says so", "stance": st, "at": f"2026-12-06T10:0{i}:00Z", "about_people": False}
        for i, (num, st, nid) in enumerate(notes) if num == n]} for n in range(1, options + 1)]
    return {"id": "q1", "title": "Which?", "at": "2026-12-06T10:00:00Z", "under": {"id": "p", "title": "Sign-in"}, "options": opts}


def test_the_facts_are_numbered_lines_of_the_question_each_option_and_each_note_with_its_stance():
    facts = talknext.suggestion_facts(sq([(1, "supports", "n1"), (2, "contradicts", "n2"), (2, "concerns", "n3")]))
    assert [f["id"] for f in facts] == ["f1", "f2", "f3", "f4", "f5", "f6"]
    assert facts[0]["line"] == "The question (about “Sign-in”): Which?"
    assert facts[1]["line"] == "Option o1: Option 1" and facts[2]["line"] == "Option o2: Option 2"
    lines = {f["line"] for f in facts[3:]}
    assert lines == {"The note “Note n1” supports option o1. says so", "The note “Note n2” contradicts option o2. says so",
                     "The note “Note n3” is about option o2. says so"}


def test_the_request_asks_for_the_schema_the_contract_names_and_never_holds_the_key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    facts = talknext.suggestion_facts(sq([(1, "supports", "n1")]))
    req = talknext.body(facts, ["o1", "o2"])
    c = assistant.CONTRACT
    assert req["model"] == c["model"] and req["system"] == c["talk_next"]["system"] and req["max_tokens"] == c["talk_next"]["max_tokens"]
    schema = req["output_config"]["format"]["schema"]
    assert schema["properties"]["option"]["enum"] == ["o1", "o2", ""]
    assert schema["properties"]["because"]["items"]["properties"]["rests"]["items"]["enum"] == [f["id"] for f in facts]
    assert "f4: The note" in req["messages"][0]["content"] and FAKE_KEY not in json.dumps(req)


def test_a_valid_answer_is_kept_with_the_lines_it_cites_and_no_pick_is_an_empty_option():
    facts = talknext.suggestion_facts(sq([(1, "supports", "n1")]))
    ok = talknext.validate({"option": "o1", "because": [{"text": "Note n1 favours it.", "rests": ["f4", "f4"]}]}, facts, ["o1", "o2"])
    assert ok == {"option": "o1", "because": [{"text": "Note n1 favours it.", "rests": ["f4"]}]}
    shown = talknext.shown_suggestion(ok, sq([(1, "supports", "n1")]), facts)
    assert shown["state"] == "ready" and shown["option_title"] == "Option 1"
    assert shown["because"][0]["lines"] == ["The note “Note n1” supports option o1. says so"]
    assert talknext.validate({"option": "", "because": [{"text": "x", "rests": ["nope"]}]}, facts, ["o1"]) == {"option": "", "because": []}


@pytest.mark.parametrize("raw,why", [
    ("text", "fields of a suggestion"),
    ({"option": "o1"}, "fields of a suggestion"),
    ({"option": "o9", "because": []}, "an option the question does not have"),
    ({"option": 3, "because": []}, "an option the question does not have"),
    ({"option": "o1", "because": "x"}, "not a list"),
    ({"option": "o1", "because": []}, "1 to 2 sentences"),
    ({"option": "o1", "because": [{"text": "a", "rests": ["f1"]}] * 3}, "1 to 2 sentences"),
    ({"option": "o1", "because": [{"text": "a"}]}, "fields text and rests"),
    ({"option": "o1", "because": [{"text": 3, "rests": ["f1"]}]}, "is not text"),
    ({"option": "o1", "because": [{"text": "  ", "rests": ["f1"]}]}, "is empty"),
    ({"option": "o1", "because": [{"text": "a\x07b", "rests": ["f1"]}]}, "control character"),
    ({"option": "o1", "because": [{"text": "a" * 301, "rests": ["f1"]}]}, "longer than 300"),
    ({"option": "o1", "because": [{"text": "a", "rests": []}]}, "cites no line"),
    ({"option": "o1", "because": [{"text": "a", "rests": ["f99"]}]}, "line that does not exist"),
    ({"option": "o1", "because": [{"text": "a", "rests": [4]}]}, "line that does not exist"),
])
def test_an_answer_that_breaks_a_rule_is_refused_with_one_plain_line(raw, why):
    facts = talknext.suggestion_facts(sq())
    with pytest.raises(talknext.TalkNextError) as e:
        talknext.validate(raw, facts, ["o1", "o2"])
    assert why in str(e.value) and str(e.value).startswith("The assistant's answer could not be used:")


def test_the_cache_key_names_the_question_its_options_and_the_notes_it_saw():
    a = talknext.cache_key(sq([(1, "supports", "n1")]))
    assert a == talknext.cache_key(sq([(1, "supports", "n1")]))
    assert a != talknext.cache_key(sq([(1, "supports", "n1"), (2, "supports", "n2")]))
    assert a != talknext.cache_key(sq([(1, "supports", "n1")], options=3))
    other = sq([(1, "supports", "n1")])
    other["id"] = "q2"
    assert a != talknext.cache_key(other)


def test_only_a_question_with_two_options_can_have_a_suggestion():
    assert talknext.suggestible(sq()) and not talknext.suggestible(sq(options=1)) and not talknext.suggestible(None)


# ---- the suggestion through the stand-in --------------------------------------------------------

@pytest.fixture
def standin(monkeypatch):
    s = TalkNextStandIn()
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    monkeypatch.setenv("RELATE_ANTHROPIC_URL", s.url)
    yield s
    s.close()


@pytest.fixture
def writes(tmp_path):
    return TalkNextWrites(tmp_path, "maya", None)


def settle(w, question, timeout=20):
    deadline = time.time() + timeout
    while time.time() < deadline:
        got = w.suggestion(question)
        if got["state"] != "working":
            return got
        time.sleep(0.05)
    raise AssertionError("the suggestion never settled")


NOTES = [(1, "supports", "n1"), (1, "supports", "n2"), (2, "contradicts", "n3")]


def test_a_suggestion_is_ready_with_the_option_and_the_lines_it_cites_and_never_leaves_a_key(standin, writes, tmp_path):
    got = settle(writes, sq(NOTES))
    assert got["state"] == "ready" and got["option"] == "o1" and got["option_title"] == "Option 1"
    (because,) = got["because"]
    assert because["text"] == "The notes favour Option 1." and len(because["lines"]) == 2
    assert all("supports option o1" in l for l in because["lines"])
    assert standin.calls == 1
    kept = "".join(p.read_text(encoding="utf-8") for p in (tmp_path / "talk" / "next").rglob("*") if p.is_file())
    assert FAKE_KEY not in kept and "o1" in kept


def test_no_notes_or_a_tie_gives_no_pick(standin, writes):
    got = settle(writes, sq([(1, "supports", "n1"), (2, "supports", "n2")]))
    assert got == {"state": "ready", "option": "", "option_title": "", "because": [], "reason": ""}


def test_a_cited_line_that_does_not_exist_is_refused_and_the_state_is_failed_with_one_plain_reason(standin, writes):
    standin.reply = {"option": "o1", "because": [{"text": "It is better.", "rests": ["f99"]}]}
    got = settle(writes, sq(NOTES))
    assert got["state"] == "failed" and got["reason"] == "The assistant's answer could not be used: sentence 1 cites a line that does not exist."


@pytest.mark.parametrize("mode,reason", [
    ("401", "Anthropic did not accept the key this page server has."),
    ("429", "Anthropic is busy or the key has used its limit. Try again in a minute."),
    ("500", "Anthropic could not answer (code 500). Try again in a minute."),
    ("refusal", "All-Nighter would not give a suggestion for this question."),
    ("max_tokens", "All-Nighter ran out of room before it finished."),
    ("garbage", "Anthropic's answer could not be read."),
])
def test_a_failed_call_says_why_in_one_plain_line_and_is_not_asked_again_at_once(standin, writes, mode, reason):
    standin.mode = mode
    got = settle(writes, sq(NOTES))
    assert got == {"state": "failed", "reason": reason}
    assert writes.suggestion(sq(NOTES)) == got and standin.calls == 1


def test_a_failed_call_is_asked_again_after_a_minute(standin, writes, monkeypatch):
    standin.mode = "500"
    assert settle(writes, sq(NOTES))["state"] == "failed"
    standin.mode = "ok"
    monkeypatch.setattr("gatekeeper.talknextwrites.RETRY_AFTER", 0.0)
    assert settle(writes, sq(NOTES))["state"] == "ready" and standin.calls == 2


def test_a_ready_suggestion_is_kept_and_a_second_read_or_a_new_process_makes_no_second_call(standin, writes, tmp_path):
    first = settle(writes, sq(NOTES))
    assert writes.suggestion(sq(NOTES)) == first
    again = TalkNextWrites(tmp_path, "maya", None)   # a new process on the same copy
    assert again.suggestion(sq(NOTES)) == first and standin.calls == 1


def test_a_new_note_or_a_new_option_asks_again(standin, writes):
    settle(writes, sq(NOTES))
    settle(writes, sq([*NOTES, (1, "supports", "n4")]))
    settle(writes, sq(NOTES, options=3))
    assert standin.calls == 3


def test_only_one_call_runs_at_a_time(standin, tmp_path):
    w = TalkNextWrites(tmp_path, "maya", None)
    w._running = "someone-elses-key"
    assert w.suggestion(sq(NOTES)) == {"state": "working"} and standin.calls == 0
    w._running = None
    assert settle(w, sq(NOTES))["state"] == "ready" and standin.calls == 1


def test_no_key_no_options_or_no_question_is_none_and_no_call_is_made(standin, writes, monkeypatch):
    assert writes.suggestion(sq(options=1)) == {"state": "none"} and writes.suggestion(None) == {"state": "none"}
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert writes.suggestion(sq(NOTES)) == {"state": "none"}
    assert standin.calls == 0


def test_a_kept_file_that_no_longer_passes_the_checks_is_asked_for_again(standin, writes, tmp_path):
    q = sq(NOTES)
    path = tmp_path / "talk" / "next" / "suggestions" / f"{talknext.cache_key(q)}.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"key": talknext.cache_key(q), "option": "o9", "because": []}), encoding="utf-8")
    assert settle(writes, q)["state"] == "ready" and standin.calls == 1


def test_the_request_the_stand_in_got_holds_the_numbered_lines_and_no_pasted_chat(standin, writes):
    settle(writes, sq(NOTES))
    (_, headers, body), = standin.seen
    text = body["messages"][0]["content"]
    assert "f1: The question" in text and "f6: The note" in text and "<asked>" not in text
    assert headers["x-api-key"] == FAKE_KEY and body["system"] == assistant.CONTRACT["talk_next"]["system"]


# ---- the contract -------------------------------------------------------------------------------

def test_the_contract_has_a_talk_next_section_that_says_it_suggests_and_never_picks_and_the_relay_copy_is_the_same():
    s = assistant.CONTRACT["talk_next"]
    assert {"max_tokens", "sentences_max", "sentence_max", "fact_line_max", "facts_max", "options_min", "system", "user_template"} <= set(s)
    assert s["sentences_max"] == 2 and s["sentence_max"] == 300 and "{{facts}}" in s["user_template"]
    assert "you never pick" in s["system"].lower() and "A person picks on the question's own page" in s["system"]
    assert (ROOT / "relay" / "src" / "contract.json").read_bytes() == assistant.CONTRACT_PATH.read_bytes()
