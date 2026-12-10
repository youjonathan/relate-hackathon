"""New change's review step marks the lines an AI wrote that the person never touched (screen-new.js), through the
New change screen's driver (tests/test_screen_new.py) on made-up answers: a crew suggestion, a Notes assistant
suggestion and a signed "no" open the form prefilled; a line the person edits, or writes, carries no mark."""
import json

from test_screen_new import VER, answers, click, drafted, run, statement, type_
from test_screen_new_crew import RESEARCH, crew
from test_screen_suggested import SUG_URL, ROUTE, saved, suggestion

MARK = "Written by the AI; you have not changed it"


def crew_statement(**over):
    base = dict(sentence="Cut Account sign-in and Laptop link", reason="Nobody wants them", goes=["choice-acct", "choice-link"],
                stays=["choice-bgs", "choice-pins"], adds=[], product=None, part_notes=[], drop_reasons=[], based_on=["note-a", "note-b"])
    base.update(over)
    return statement(**base)


def reviewed(spec, st, steps):
    text, posts = drafted(st)
    spec = dict(spec)
    spec["posts"] = posts
    spec["steps"] = list(steps) + [click("review")]
    return run(spec, __import__("pathlib").Path(spec.pop("tmp")))["screen"]


def crew_review(tmp_path, st, steps=()):
    spec = crew(0)
    spec["tmp"] = str(tmp_path)
    return reviewed(spec, st, steps)


def test_a_crew_suggestion_left_alone_marks_every_line_the_ai_wrote(tmp_path):
    s = crew_review(tmp_path, crew_statement())
    assert "4 lines were written by the AI and not changed: read them before you confirm." in s
    assert s.count(MARK) == 4   # the sentence, the reason and the two notes it cited


def test_an_edited_line_carries_no_mark_and_the_count_follows(tmp_path):
    st = crew_statement(sentence="Cut Account sign-in and alerts")
    s = crew_review(tmp_path, st, [type_("sentence", "Cut Account sign-in and alerts"), type_("reason", "I say so"), click("based", id="note-a")])
    assert s.count(MARK) == 1 and "1 line was written by the AI and not changed: read it before you confirm." in s
    # a note the person unticked and ticked again is theirs now
    st = crew_statement(based_on=["note-a", "note-b"])
    s = crew_review(tmp_path, st, [click("based", id="note-a"), click("based", id="note-a")])
    assert s.count(MARK) == 3


def test_a_line_typed_back_to_the_same_words_is_still_the_persons_edit(tmp_path):
    s = crew_review(tmp_path, crew_statement(), [type_("sentence", "x"), type_("sentence", "Cut Account sign-in and Laptop link")])
    assert s.count(MARK) == 3


def test_a_change_typed_from_scratch_shows_no_marks(tmp_path):
    st = statement()
    text, posts = drafted(st)
    steps = [type_("sentence", st["sentence"]), type_("reason", st["reason"]), click("drop", id="choice-bgs"),
             type_("dw:choice-bgs", "Nobody opens a saver"), click("add"), type_("at:1", "Keyboard row"),
             type_("ad:1", "Tap a copy to paste it"), type_("product", st["product"]), click("review")]
    s = run({"steps": steps, "posts": posts}, tmp_path)["screen"]
    assert "You are about to confirm" in s and MARK not in s and "written by the AI" not in s


def suggested_review(tmp_path, st, steps=(), sug=None):
    a = answers()
    a[SUG_URL] = sug or saved("ready")
    text, posts = drafted(st)
    spec = {"hash": ROUTE, "answers": a, "posts": posts, "steps": list(steps) + [click("review")]}
    return run(spec, tmp_path)["screen"]


def suggested_statement(**over):
    base = {"drop_reasons": ["choice-bgs|Nobody opens a saver|"]}
    base.update(over)
    return statement(**base)


def test_a_notes_suggestion_marks_the_sentence_reason_product_drop_reason_added_part_and_its_note(tmp_path):
    s = suggested_review(tmp_path, suggested_statement())
    assert "6 lines were written by the AI and not changed: read them before you confirm." in s
    assert s.count(MARK) == 6


def test_editing_the_drop_reason_and_the_added_parts_description_removes_their_marks(tmp_path):
    s = suggested_review(tmp_path, suggested_statement(drop_reasons=["choice-bgs|Savers are slow|"],
                                                       part_notes=["choice-pins|Pinned copies stay at the top", "choice-jonathan-t1|Tap to skip",
                                                                   "choice-link|Laptop link follows your copies by device name"]),
                         [type_("dw:choice-bgs", "Savers are slow"), type_("ad:1", "Tap to skip")])
    assert s.count(MARK) == 4   # sentence, reason, product, the added part's name


def test_accepting_a_row_is_not_an_edit(tmp_path):
    s = suggested_review(tmp_path, suggested_statement(), [click("sg-all")])
    assert s.count(MARK) == 6


def test_a_row_the_person_added_in_a_suggested_form_is_not_marked(tmp_path):
    st = suggested_statement(adds=["choice-jonathan-t1|version-jonathan-bbbb2222|Keyboard row", "choice-jonathan-t2|version-jonathan-bbbb2222|Mine"])
    s = suggested_review(tmp_path, st, [click("add"), type_("at:2", "Mine")])
    assert s.count(MARK) == 6


def test_a_judgment_no_marks_only_the_notes_it_ticked_not_the_persons_own_words(tmp_path):
    no = {"id": "judgment-9", "answer": "no", "words": "Nobody would use it.", "evidence": [{"id": "note-a", "title": "First note"}]}
    r = json.loads(json.dumps(RESEARCH))
    r["scorecard"] = {"lines": [{"id": "l-use", "name": "Usefulness", "judgment": no}]}
    a = answers()
    a["/api/switches"] = {"research": True}
    a["/api/research"] = r
    st = statement(reason="Nobody would use it.", based_on=["note-a"], adds=[], part_notes=[], drop_reasons=[], goes=[],
                   stays=["choice-bgs", "choice-pins"], product=None)
    text, posts = drafted(st)
    steps = [type_("sentence", st["sentence"]), click("review")]
    s = run({"hash": "#/new/judgment/judgment-9", "answers": a, "posts": posts, "steps": steps}, tmp_path)["screen"]
    assert s.count(MARK) == 1 and "1 line was written by the AI" in s and "First note" in s


def test_ai_text_is_escaped_in_the_marked_review(tmp_path):
    bad = "<img src=x onerror=alert(1)>"
    r = json.loads(json.dumps(RESEARCH))
    r["runs"][0]["report"]["suggestions"][0].update(sentence=bad, reason=bad)
    spec = crew(0, r=r)
    spec["tmp"] = str(tmp_path)
    s = reviewed(spec, crew_statement(sentence=bad, reason=bad), [])
    assert "<img" not in s and "&lt;img src=x onerror=alert(1)&gt;" in s and s.count(MARK) == 4
