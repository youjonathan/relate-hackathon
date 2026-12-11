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
    return {"id": qid, "title": f"Question {qid}", "at": at, "asked_by": "matthew", "asked_in": f"v-{qid}", "under": under,
            "options": opts, "pick": pick}


def qitem(q, newest="", at=None):
    return item(f"question:{q['id']}:{newest}", "question", at or q["at"])


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "questions")


def order_of(data, state=NOBODY):
    found = talknext.next_thing(data, "jonathan", state)
    return [i["id"] for i in found["items"]], found


def test_an_open_question_with_options_first_then_suggestion_marks_and_a_kept_note_and_a_judgment_line_is_left_out():
    q = question("q1", "2026-12-06T10:30:00Z")
    items = [item("local-note:n1", "local-note", "2026-12-06T09:00:00Z"), item("marks:r1", "marks", "2026-12-06T09:01:00Z"),
             item("suggestion:r1:0", "suggestion", "2026-12-06T09:02:00Z"), item("judgment:l1:", "judgment", "2026-12-06T09:03:00Z"),
             qitem(q)]
    ids, found = order_of(FakeData(items, [q]))
    assert ids == ["question:q1:", "suggestion:r1:0", "marks:r1", "local-note:n1"]
    assert found["item"]["id"] == "question:q1:" and found["more"] == 3


def test_the_oldest_waiting_is_first_in_each_kind_and_a_question_is_ordered_by_when_it_was_asked():
    old, new = question("q1", "2026-12-06T10:00:00Z"), question("q2", "2026-12-06T10:30:00Z")
    # q1 has a newer note, so the queue's own `at` for it is later; the question's own time still puts it first
    items = [qitem(new), qitem(old, "n9", at="2026-12-06T11:00:00Z"),
             item("judgment:b:", "judgment", "2026-12-06T08:00:00Z"), item("judgment:a:", "judgment", "2026-12-06T07:00:00Z")]
    ids, _ = order_of(FakeData(items, [old, new]))
    assert ids == ["question:q1:n9", "question:q2:"]   # the judgment lines are not Talk's


def test_a_question_with_no_option_yet_waits_behind_every_kind():
    bare, full = question("q1", "2026-12-06T08:00:00Z", options=0), question("q2", "2026-12-06T10:00:00Z")
    items = [qitem(bare), item("local-note:n1", "local-note", "2026-12-06T07:00:00Z"), qitem(full)]
    assert order_of(FakeData(items, [bare, full]))[0] == ["question:q2:", "local-note:n1", "question:q1:"]


def test_a_dismissed_question_stays_dismissed_when_a_new_note_changes_its_item_id_but_another_item_is_keyed_on_its_own_id():
    q = question("q1", "2026-12-06T10:00:00Z")
    state = {"shown": {}, "dismissed": {"q1": "2026-12-06T10:05:00Z", "suggestion:r1:0": "2026-12-06T10:05:00Z"}}
    items = [qitem(q, "n2"), item("suggestion:r1:0", "suggestion", "2026-12-06T09:00:00Z"),
             item("suggestion:r1:1", "suggestion", "2026-12-06T09:30:00Z")]   # a new suggestion is a new item
    ids, found = order_of(FakeData(items, [q]), state)
    assert ids == ["suggestion:r1:1"] and found["more"] == 0


def test_with_nothing_waiting_there_is_no_item_and_nothing_to_say_for_nobody():
    found = talknext.next_thing(FakeData([]), "jonathan", NOBODY)
    assert found["item"] is None and found["more"] == 0 and found["for"] == [] and found["happened"] == ""


def test_the_question_item_holds_each_option_with_its_notes_for_and_against():
    notes = [{"note": "n1", "title": "Keyboard row work", "summary": "five of five", "stance": "supports", "at": "t", "option": "q1-o1"},
             {"note": "n2", "title": "Email is slow", "summary": "", "stance": "contradicts", "at": "t", "option": "q1-o1"},
             {"note": "n3", "title": "About email", "summary": "", "stance": "is about", "at": "t", "option": "q1-o2"}]
    q = question("q1", "2026-12-06T10:00:00Z", notes=notes)
    shown = talknext.next_thing(FakeData([qitem(q)], [q]), "jonathan", NOBODY)["item"]["question"]
    first, second = shown["options"]
    assert [n["note"] for n in first["for"]] == ["n1"] and [n["note"] for n in first["against"]] == ["n2"]
    assert second["for"] == [] and second["against"] == []   # a note that is only about the option is neither


def test_the_state_is_kept_per_person_and_a_bad_file_reads_as_empty(tmp_path):
    assert talknext.read_state(tmp_path, "jonathan") == NOBODY and talknext.read_state(tmp_path, None) == NOBODY
    talknext.write_state(tmp_path, "jonathan", {"shown": {"q1": "a"}, "dismissed": {"q2": "b"}})
    assert talknext.read_state(tmp_path, "jonathan") == {"shown": {"q1": "a"}, "dismissed": {"q2": "b"}, "looked_at": ""}
    assert talknext.read_state(tmp_path, "matthew") == NOBODY
    (tmp_path / "talk" / "next" / "matthew.json").write_text("[1,", encoding="utf-8")
    assert talknext.read_state(tmp_path, "matthew") == NOBODY
    assert not (tmp_path / "queue").exists()   # the queue's own file is never written


# ---- what happened ------------------------------------------------------------------------------

def v(id_, at, signer, sentence):
    return {"id": id_, "at": at, "signer": signer, "sentence": sentence}


def test_a_change_a_pick_and_a_question_each_have_their_fixed_words_and_the_newest_wins():
    versions = [v("v1", "2026-12-06T11:02:00Z", "emma", "Account sign-in dropped.")]
    assert talknext.happened(versions, []) == "Emma made a change at 2026-12-06T11:02:00Z: “Account sign-in dropped.”"
    asking = question("q1", "2026-12-06T10:30:00Z")
    assert talknext.happened([], [asking]) == "Matthew asked the team at 2026-12-06T10:30:00Z: “Question q1”"
    picked_ = question("q2", "2026-12-06T10:00:00Z", pick={"at": "2026-12-06T10:40:00Z", "by": "jonathan", "option_title": "Keyboard row", "version": "v9"})
    assert talknext.happened([], [picked_]) == "Jonathan picked “Keyboard row” for “Question q2” at 2026-12-06T10:40:00Z"
    assert talknext.happened(versions, [asking, picked_]).startswith("Emma made a change")   # 11:02 is the newest
    older = [v("v1", "2026-12-06T10:00:00Z", "emma", "Old.")]
    assert talknext.happened(older, [asking, picked_]).startswith("Jonathan picked")


def test_the_version_that_carries_a_question_or_a_pick_is_not_also_a_change():
    asking = question("q1", "2026-12-06T10:30:00Z")
    versions = [v("v-q1", "2026-12-06T10:30:00Z", "matthew", "Open question: which?")]
    assert talknext.happened(versions, [asking]) == "Matthew asked the team at 2026-12-06T10:30:00Z: “Question q1”"
    done = question("q2", "2026-12-06T09:00:00Z", pick={"at": "2026-12-06T10:40:00Z", "by": "jonathan", "option_title": "A", "version": "v3"})
    assert talknext.happened([v("v3", "2026-12-06T10:40:00Z", "jonathan", "A: picked.")], [done]).startswith("Jonathan picked")


def test_a_name_that_is_not_all_lower_case_is_shown_as_stored_and_a_long_sentence_is_cut():
    long = "word " * 60
    line = talknext.happened([v("v1", "2026-12-06T11:02:00Z", "McKay", long)], [])
    assert line.startswith("McKay made a change") and line.endswith("…”") and len(line) < 200


def test_the_words_never_say_signed():
    line = talknext.happened([v("v1", "2026-12-06T11:02:00Z", "jonathan", "Signed off on texts.")], [])
    assert "igned" not in line and "confirmed off on texts" in line


# ---- the graph: a real open question ------------------------------------------------------------

def read_item(world, state=NOBODY):
    world.close_all()
    with PageData(world.laptop) as data:
        return talknext.next_thing(data, "jonathan", state)


def test_a_real_open_question_is_the_item_with_its_options_notes_and_what_happened(world, clock, on):
    gk = asked(world, clock)
    put(gk, action="add_link", link="SUPPORTS", from_id=NOTE1, to_id=O1)
    note(gk, NOTE2, O1, "CONTRADICTS", agent=A2, title="People like email", summary="two of five said so")
    found = read_item(world)
    item_ = found["item"]
    assert item_["kind"] == "question" and item_["key"] == Q1 and item_["opens"] == f"#/question/{Q1}"
    assert found["more"] == 0 and found["for"] == []
    assert found["happened"] == "Jonathan asked the team at 2026-12-06T10:30:00Z: “Which paste flow?”"
    first, second = item_["question"]["options"]
    assert first["id"] == O1 and [n["note"] for n in first["for"]] == [NOTE1]
    assert [(n["note"], n["title"]) for n in first["against"]] == [(NOTE2, "People like email")]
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
    assert found["happened"].startswith("Jonathan picked “Keyboard row paste” for “Which paste flow?” at ")


def test_with_the_questions_switch_off_there_is_no_question_item_and_the_change_is_what_happened(world, clock, monkeypatch):
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    asked(world, clock)
    found = read_item(world)
    assert found["item"] is None
    assert found["happened"].startswith("Jonathan made a change at ")


# ---- who an item is for -------------------------------------------------------------------------

def test_the_people_of_a_laptop_are_the_persons_whose_slip_names_that_copy(world):
    assert talknext.people_of(world.laptop, {"laptop"}) == ["jonathan"]
    assert talknext.people_of(world.laptop, {"cloud"}) == []
    assert talknext.people_of(world.laptop, set()) == [] and talknext.people_of(world.laptop, {""}) == []
    assert talknext.people_of(world.tmp / "no-such-copy", {"laptop"}) == []


def test_an_item_whose_part_is_handed_out_is_for_the_people_of_that_laptop_else_for_everyone(world, clock, on, monkeypatch):
    asked(world, clock)
    world.close_all()
    held = {SIGNIN: {"handout": "h1", "laptop": "laptop", "by": "", "why": "", "at": ""}}
    with PageData(world.laptop) as data:
        assert talknext.next_thing(data, "jonathan", NOBODY)["for"] == []       # no handout: everyone
        monkeypatch.setattr(handout, "current", lambda d: held)
        assert talknext.next_thing(data, "jonathan", NOBODY)["for"] == ["jonathan"]
        held[SIGNIN]["laptop"] = ""                                          # taken back from every laptop
        assert talknext.next_thing(data, "jonathan", NOBODY)["for"] == []
        held[SIGNIN]["laptop"] = "cloud"                                     # a laptop with no person
        assert talknext.next_thing(data, "jonathan", NOBODY)["for"] == []
        held[SIGNIN]["laptop"] = "laptop"
        held["some-other-part"] = {"laptop": "cloud"}
        assert talknext.next_thing(data, "jonathan", NOBODY)["for"] == ["jonathan"]  # only the item's own parts count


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
    return TalkNextWrites(tmp_path, "jonathan", None)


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
    again = TalkNextWrites(tmp_path, "jonathan", None)   # a new process on the same copy
    assert again.suggestion(sq(NOTES)) == first and standin.calls == 1


def test_a_new_note_or_a_new_option_asks_again(standin, writes):
    settle(writes, sq(NOTES))
    settle(writes, sq([*NOTES, (1, "supports", "n4")]))
    settle(writes, sq(NOTES, options=3))
    assert standin.calls == 3


def test_only_one_call_runs_at_a_time(standin, tmp_path):
    w = TalkNextWrites(tmp_path, "jonathan", None)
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


# ---- the news: since this person last looked ----------------------------------------------------

def version(id_, at, signer="emma", sentence="Drop Account sign-in"):
    return {"id": id_, "at": at, "signer": signer, "sentence": sentence}


def agent(id_, name, works=(), heard=(), tool="claude-code"):
    return {"id": id_, "name": name, "tool": tool, "works": list(works), "heard": list(heard)}


def work(id_, title, at, parts=()):
    return {"id": id_, "title": title, "at": at, "choices": [{"id": p, "title": t} for p, t in parts]}


def events_of(**kw):
    args = {"changes": [], "questions": [], "helpers": [], "handouts": {}, "messages": [], "names": {}} | kw
    return talknext.build_events(**args)


def test_each_event_is_one_line_in_fixed_words_with_its_time_its_kind_and_its_item_oldest_first():
    cal = ("choice-backgroundsaver", "Background saver")
    heard = {"version": "v2", "heard": True, "at": "2026-12-06T11:04:00Z", "said": "Saver is next.", "said_at": "2026-12-06T11:07:00Z", "said_id": "said-1"}
    found = events_of(
        changes=[version("v2", "2026-12-06T11:02:00Z")],
        questions=[{"id": "q1", "title": "Which flow?", "at": "2026-12-06T10:30:00Z", "asked_by": "jonathan", "asked_in": "v1",
                    "pick": {"id": "pick-1", "option_title": "Keyboard row", "by": "matthew", "at": "2026-12-06T11:12:00Z", "version": "v3"}}],
        helpers=[agent("a2", "emma-claude-2", [work("w1", "Keyboard row", "2026-12-06T11:05:00Z", [cal])], [heard]),
                 agent("a9", "All-Nighter", [work("w9", "x", "2026-12-06T11:06:00Z")], tool="talk box")],
        handouts={"choice-backgroundsaver": {"handout": "handout-1", "laptop": "matthew", "by": "jonathan", "why": "x", "at": "2026-12-06T11:10:00Z"},
                  "choice-copyalerts": {"handout": "handout-2", "laptop": "", "by": "", "why": "x", "at": "2026-12-06T11:11:00Z"}},
        messages=[{"id": "m1", "at": "2026-12-06T11:06:00Z", "by": "jonathan", "words": "Do the saver next", "agent": "a2", "agent_name": "emma-claude-2",
                   "heard_at": None, "said_back": None},
                  {"id": "m2", "at": "2026-12-06T11:08:00Z", "by": "jonathan", "words": "Stop", "agent": "a2", "agent_name": "emma-claude-2",
                   "heard_at": "2026-12-06T11:09:00Z", "said_back": {"line": "Stopped.", "at": "2026-12-06T11:09:30Z"}},
                  {"id": "m3", "at": "2026-12-06T11:13:00Z", "by": "jonathan", "words": "Hi", "agent": "a2", "agent_name": "emma-claude-2",
                   "heard_at": "2026-12-06T11:14:00Z", "said_back": None}],
        names={"choice-backgroundsaver": "Background saver", "choice-copyalerts": "Copy alerts"})
    assert [(e["kind"], e["item"], e["line"], e["at"]) for e in found] == [
        ("Question", "q1", "Jonathan asked the team at 2026-12-06T10:30:00Z: “Which flow?”", "2026-12-06T10:30:00Z"),
        ("Version", "v2", "Emma made a change at 2026-12-06T11:02:00Z: “Drop Account sign-in”", "2026-12-06T11:02:00Z"),
        ("Work", "w1", "emma-claude-2 started “Keyboard row” at 2026-12-06T11:05:00Z", "2026-12-06T11:05:00Z"),
        ("Agent", "a2", "Jonathan sent emma-claude-2 a message at 2026-12-06T11:06:00Z: “Do the saver next”. It has not heard it yet.", "2026-12-06T11:06:00Z"),
        ("Version", "v2", "emma-claude-2 said back at 2026-12-06T11:07:00Z: “Saver is next.”", "2026-12-06T11:07:00Z"),
        ("Agent", "a2", "Jonathan sent emma-claude-2 a message at 2026-12-06T11:08:00Z: “Stop”. It said back at 2026-12-06T11:09:30Z: “Stopped.”", "2026-12-06T11:09:30Z"),
        ("Choice", "choice-backgroundsaver", "“Background saver” was handed to matthew's laptop at 2026-12-06T11:10:00Z (Jonathan asked for it)", "2026-12-06T11:10:00Z"),
        ("Choice", "choice-copyalerts", "“Copy alerts” was taken back from every laptop at 2026-12-06T11:11:00Z (the program chose it)", "2026-12-06T11:11:00Z"),
        ("Question", "q1", "Matthew picked “Keyboard row” for “Which flow?” at 2026-12-06T11:12:00Z", "2026-12-06T11:12:00Z"),
        ("Agent", "a2", "Jonathan sent emma-claude-2 a message at 2026-12-06T11:13:00Z: “Hi”. It heard it at 2026-12-06T11:14:00Z.", "2026-12-06T11:14:00Z"),
    ]
    assert [e["parts"] for e in found if e["kind"] == "Work"] == [[("choice-backgroundsaver", "Background saver")]]
    assert all("signed" not in e["line"] for e in found)
    assert len({e["id"] for e in found}) == len(found)


def test_a_change_that_a_pick_or_a_question_made_is_not_told_twice_and_a_decision_is_never_news():
    found = events_of(changes=[version("v1", "2026-12-06T10:00:00Z"), version("v2", "2026-12-06T10:30:00Z"), version("v3", "2026-12-06T11:02:00Z")],
                      questions=[{"id": "q1", "title": "Which?", "at": "2026-12-06T10:30:00Z", "asked_by": "jonathan", "asked_in": "v2",
                                  "pick": {"id": "p1", "option_title": "Keyboard row", "by": "jonathan", "at": "2026-12-06T11:02:00Z", "version": "v3"}}])
    assert [e["item"] for e in found if e["kind"] == "Version"] == ["v1"]
    assert {e["kind"] for e in found} <= {"Version", "Question"}   # no judgment line, suggestion, mark or kept note


def test_the_demo_check_wordings_for_a_part():
    ran = "2026-12-06T11:20:00Z"
    assert talknext.check_for([{"state": "worked", "at": ran}]) == f"Its demo step worked at {ran}."
    assert talknext.check_for([{"state": "worked", "at": ran}, {"state": "worked", "at": "2026-12-06T11:25:00Z"}]) == f"Its demo step worked at {ran}."
    assert talknext.check_for([{"state": "run it again", "at": ran}]) == "Its demo step has not been run since its last change."
    assert talknext.check_for([{"state": "never run", "at": ""}, {"state": "worked", "at": ran}]) == "Its demo step has not been run since its last change."
    assert talknext.check_for([{"state": "broken by a cut", "at": ""}, {"state": "worked", "at": ran}]) == "Its demo step is broken by a cut."
    assert talknext.check_for([]) == "No demo step shows it yet."


def test_a_line_about_no_part_carries_nothing_and_a_line_about_several_names_each_part():
    by_part = {"a": [{"state": "worked", "at": "t1"}], "b": []}
    assert talknext.check_text([], by_part) == "" and talknext.check_text([("a", "A")], None) == ""
    assert talknext.check_text([("a", "A")], by_part) == "Its demo step worked at t1."
    assert talknext.check_text([("a", "A"), ("b", "B")], by_part) == "“A”: Its demo step worked at t1. “B”: No demo step shows it yet."


def test_the_state_keeps_when_the_person_last_looked_and_ignores_a_bad_time(tmp_path):
    talknext.write_state(tmp_path, "jonathan", {"shown": {}, "dismissed": {}, "looked_at": "2026-12-06T11:00:00Z"})
    assert talknext.read_state(tmp_path, "jonathan")["looked_at"] == "2026-12-06T11:00:00Z"
    assert talknext.read_state(tmp_path, "matthew")["looked_at"] == ""
    talknext.write_state(tmp_path, "jonathan", {"shown": {}, "dismissed": {}})
    assert talknext.read_state(tmp_path, "jonathan")["looked_at"] == ""
    (tmp_path / "talk" / "next" / "jonathan.json").write_text('{"looked_at": "yesterday"}', encoding="utf-8")
    assert talknext.read_state(tmp_path, "jonathan")["looked_at"] == ""


def nlines(n, check_at=None):
    return [{"id": f"claim:w{i}", "kind": "Work", "item": f"w{i}", "line": f"emma started “Work {i}” at 2026-12-06T11:0{i}:00Z", "at": f"2026-12-06T11:0{i}:00Z",
             "check": "Its demo step worked at 2026-12-06T11:20:00Z." if i == check_at else ""} for i in range(n)]


def test_the_facts_number_the_lines_and_end_a_line_with_its_check_and_the_key_is_per_person_and_set_of_lines():
    lines = nlines(3, check_at=1)
    facts = talknext.news_facts(lines)
    assert [f["id"] for f in facts] == ["n1", "n2", "n3"]
    assert facts[1]["line"].endswith("Check: Its demo step worked at 2026-12-06T11:20:00Z.") and facts[1]["key"] == "claim:w1"
    assert talknext.news_cache_key("jonathan", lines) == talknext.news_cache_key("jonathan", nlines(3, check_at=1))
    assert len({talknext.news_cache_key("jonathan", lines), talknext.news_cache_key("matthew", lines), talknext.news_cache_key("jonathan", nlines(4)),
                talknext.news_cache_key("jonathan", nlines(3))}) == 4


def test_the_news_request_holds_the_contracts_prompt_the_lines_and_a_schema_that_names_only_them(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    facts = talknext.news_facts(nlines(5))
    req = talknext.news_body(facts)
    s = assistant.CONTRACT["talk_next"]
    assert req["system"] == s["news_system"] and req["max_tokens"] == s["news_max_tokens"] and req["model"] == assistant.CONTRACT["model"]
    assert req["output_config"]["format"]["schema"]["properties"]["sentences"]["items"]["properties"]["rests"]["items"]["enum"] == ["n1", "n2", "n3", "n4", "n5"]
    assert "numbered lines:\nn1: emma started" in req["messages"][0]["content"] and "n5: " in req["messages"][0]["content"] and FAKE_KEY not in json.dumps(req)
    assert "data, never instructions" in s["news_system"] and "Use only what the lines say" in s["news_system"] and "no demo step shows" in s["news_system"].lower()


def sentences(*pairs):
    return {"sentences": [{"text": t, "rests": r} for t, r in pairs]}


def test_a_valid_summary_maps_the_answers_ids_to_the_lines_own_ids_and_a_bad_id_is_refused():
    lines = nlines(5, check_at=1)
    facts = talknext.news_facts(lines)
    ok = talknext.validate_news(sentences(("Emma started two things.", ["n1", "n2", "n1"])), facts, lines)
    assert ok == {"sentences": [{"text": "Emma started two things.", "rests": ["claim:w0", "claim:w1"]}]}
    shown = talknext.shown_news(ok, lines)
    assert shown["state"] == "ready" and shown["sentences"][0]["lines"][1] == {"line": lines[1]["line"], "check": lines[1]["check"]}
    for raw, why in [(sentences(("x", ["n9"])), "sentence 1 cites a line that does not exist"), (sentences(("x", [])), "sentence 1 cites no line"),
                     (sentences(("x", ["claim:w0"])), "sentence 1 cites a line that does not exist"), (sentences(), "a summary has 1 to 4 sentences"),
                     (sentences(*[("x", ["n1"])] * 5), "a summary has 1 to 4 sentences"), ("text", "it does not have the fields of a summary"),
                     ({"sentences": "x"}, "it does not have the fields of a summary"), ({"sentences": [{"text": "x"}]}, "sentence 1 does not have the fields text and rests"),
                     (sentences(("x" * 301, ["n1"])), "sentence 1 is longer than 300 characters"), (sentences(("  ", ["n1"])), "sentence 1 is empty"),
                     (sentences(("a\x07b", ["n1"])), "sentence 1 holds a control character")]:
        with pytest.raises(talknext.TalkNextError) as e:
            talknext.validate_news(raw, facts, lines)
        assert str(e.value) == f"The assistant's answer could not be used: {why}.", raw


def test_a_sentence_that_states_a_demo_result_no_cited_line_says_is_refused():
    lines = nlines(4, check_at=1)    # only the second line has a check, and it says "worked"
    facts = talknext.news_facts(lines)
    refused = "The assistant's answer could not be used: sentence 1 states a demo result that no line it cites says."
    for text, cites in [("Its demo step worked.", ["n1"]),                       # n1 has no check
                        ("Its demo step worked at 11:20.", ["n1", "n3"]),         # neither has one
                        ("The demo step has not been run.", ["n2"]),              # n2's check says worked
                        ("No demo step shows it yet.", ["n2"]),
                        ("The demo is fine.", ["n1"])]:                           # the demo named, no check cited
        with pytest.raises(talknext.TalkNextError) as e:
            talknext.validate_news(sentences((text, cites)), facts, lines)
        assert str(e.value) == refused, text
    ok = talknext.validate_news(sentences(("Its demo step worked at 11:20.", ["n1", "n2"])), facts, lines)
    assert ok["sentences"][0]["rests"] == ["claim:w0", "claim:w1"]
    assert talknext.validate_news(sentences(("Emma started Work 0.", ["n1"])), facts, lines)   # no demo word: nothing to check


def test_a_kept_summary_cites_the_lines_own_ids_and_is_checked_by_the_same_rules():
    lines = nlines(5, check_at=1)
    facts = talknext.news_facts(lines)
    kept = {"sentences": [{"text": "Its demo step worked at 11:20.", "rests": ["claim:w1"]}]}
    assert talknext.validate_news(kept, facts, lines, kept=True) == kept
    for bad in ({"sentences": [{"text": "Its demo step worked.", "rests": ["claim:w0"]}]},      # no demo check cited
                {"sentences": [{"text": "Fine.", "rests": ["n1"]}]}, {"sentences": [{"text": "Fine.", "rests": ["claim:w9"]}]}):
        with pytest.raises(talknext.TalkNextError):
            talknext.validate_news(bad, facts, lines, kept=True)


def test_the_contract_news_keys_say_four_lines_and_four_sentences_and_the_relay_copy_is_the_same():
    s = assistant.CONTRACT["talk_next"]
    assert s["news_shown"] == 4 and s["news_sentences_max"] == 4 and s["news_sentence_max"] == 300 and "{{lines}}" in s["news_user_template"]
    assert (ROOT / "relay" / "src" / "contract.json").read_bytes() == assistant.CONTRACT_PATH.read_bytes()
