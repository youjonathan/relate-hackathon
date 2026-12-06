"""The open questions in the plan (docs/questions.md, docs/app-screens.md): Product's "Questions" list and the mark beside a part,
a change's page lines, and the queue's question item. Run in node through tests/js/app_harness.cjs on the answers of
`GET /api/questions` (tests/fixtures/questions-answers.json). Everything shows only with the `questions` switch on."""

import copy
import html
import json
import re

from test_pageserver import ROOT, run_app
from test_screen_change import V1, V2, run_screen, spec
from test_screen_product import SCREEN, answers_after, text as strip
from test_screen_queue import ROW, go as queue_go, queue

ANSWERS = json.loads((ROOT / "tests" / "fixtures" / "questions-answers.json").read_text(encoding="utf-8"))
OPEN, PICKED, BEST = ANSWERS["questions"]
IDEA = "idea-maya-shiftapp"
PATH = "/api/questions?idea=" + IDEA
OFF_WORDS = ["Questions", "pr-q", "open question", "Ask a question", "/question/"]


def text(h):
    return html.unescape(strip(h))


def product(on=True, questions=ANSWERS, steps=(), switches=True):
    answers = answers_after()
    if switches:
        answers["/api/switches"] = {"questions": on}
    answers[PATH] = questions
    return run_app({"defaults": False, "hash": "#/product", "answers": answers, "steps": list(steps)}, SCREEN)


def rows(s):
    return re.split(r'(?=<div class="pr-q(?: pr-qdone)?" data-go)', s)[1:]


# ---- Product, switch off ----

def test_with_the_switch_off_product_draws_what_it_drew_and_asks_for_no_questions():
    off, plain = product(on=False), product(switches=False)
    assert off["screen"] == plain["screen"] and off["fetched"] == plain["fetched"]
    assert not any(p.startswith("/api/questions") for p in off["fetched"])
    for w in OFF_WORDS:
        assert w not in off["screen"]


# ---- Product, switch on ----

def test_the_list_shows_the_open_question_first_with_its_part_options_notes_and_helpers():
    out = product()
    assert PATH in out["fetched"]
    s = out["screen"]
    first = rows(s)[0]
    t = text(first)
    assert "Which sign-up flow?" in t and "About Reminders" in t and "2 options, 1 note" in t and "Building: theo-codex-1" in t
    assert 'data-go="#/question/question-maya-1a2b3c4d"' in first
    assert "Picked" not in t and "Set aside" not in t
    assert len(rows(s)) == 3 and 'class="pr-q"' in first and "pr-qdone" in rows(s)[1]


def test_a_settled_question_says_what_was_picked_what_it_rested_on_and_what_was_set_aside_and_kept():
    r = rows(product()["screen"])
    own = text(r[1])
    assert "Picked ‘Own calendar’; rested on ‘Calendar vendors are slow’" in own
    assert "Set aside, kept: ‘Vendor <i>calendar</i>’" in own
    best = text(r[2])
    assert "Picked ‘Yes, a day before’; best call" in best and "Set aside, kept: ‘No reminders’" in best
    assert "About the whole product" in best


def test_the_questions_list_head_counts_them_and_asks_a_question_goes_to_the_new_question_page():
    s = product()["screen"]
    head = re.search(r'<div class="o1h pr-qh">.*?</div>', s, re.S).group(0)
    assert "Questions" in text(head) and ">3<" in head
    assert '<span class="lk" data-go="#/question/new">Ask a question</span>' in head
    assert product(steps=[{"click": "#/question/new"}])["steps"][0]["hash"] == "#/question/new"


def test_the_list_sits_under_in_it_now_and_before_dropped():
    s = product()["screen"]
    assert s.index("In it now") < s.index("Questions") < s.index("Dropped")


def test_the_part_with_an_open_question_shows_one_open_question_beside_its_name_and_no_other_does():
    s = product()["screen"]
    reminders = [r for r in s.split('<div class="o1 pr-row')[1:] if ">Reminders<" in r][0]
    assert '<span class="pr-qmark s12 acc">1 open question</span>' in reminders
    assert s.count("pr-qmark") == 1   # the settled questions' parts show nothing
    two = copy.deepcopy(ANSWERS)
    two["questions"].insert(1, dict(copy.deepcopy(OPEN), id="question-maya-second", title="Another?"))
    assert "2 open questions" in product(questions=two)["screen"]


def test_no_question_yet_says_so_and_still_offers_asking():
    s = product(questions={"switched_on": True, "questions": [], "open": 0, "settled": 0})["screen"]
    assert "Nothing is waiting for a pick." in s and 'data-go="#/question/new"' in s


def test_a_pick_that_rested_on_notes_this_laptop_does_not_hold_says_so_on_product():
    answers = copy.deepcopy(ANSWERS)
    answers["questions"][1]["pick"]["rested_on"] = []
    t = text(rows(product(questions=answers)["screen"])[1])
    assert "Picked ‘Own calendar’; rested on notes this laptop does not hold" in t and "best call" not in t


def test_nothing_is_drawn_before_the_first_answer_and_a_failed_read_leaves_the_plan_alone():
    answers = answers_after()
    answers["/api/switches"] = {"questions": True}
    answers[PATH] = {"$fail": True}
    out = run_app({"defaults": False, "hash": "#/product", "answers": answers}, SCREEN)
    assert "Questions" not in out["screen"] and "In it now" in out["screen"]


def test_the_questions_are_asked_again_every_five_seconds_for_the_idea_shown():
    out = product(steps=[{"fire": 5000}, {"fire": 5000}])
    assert out["fetched"].count(PATH) >= 2


def test_every_text_from_the_server_is_set_as_text():
    s = product()["screen"]
    assert "<b>calendar</b>" not in s and "&lt;b&gt;calendar&lt;/b&gt;" in s
    assert "<i>calendar</i>" not in s and "&lt;i&gt;calendar&lt;/i&gt;" in s


# ---- a change's page ----

def change(vid, on=True, mutate=None, switches=True):
    answers = copy.deepcopy(ANSWERS)
    if mutate:
        mutate(answers)
    extra = {"/api/questions": answers}
    if switches:
        extra["/api/switches"] = {"questions": on}
    return run_screen(spec(vid=vid, extra=extra))


def test_with_the_switch_off_a_change_page_draws_what_it_drew_and_asks_for_no_questions():
    off, plain = change(V2, on=False), change(V2, switches=False)
    assert off["screen"] == plain["screen"]
    assert "/api/questions" not in off["fetched"] and "ch-qs" not in off["screen"]


def test_the_asking_version_says_what_it_asked_and_links_to_the_question():
    s = change(V2)["screen"]
    assert "Asked: ‘Which sign-up flow?’, 2 options" in text(s)
    assert 'data-go="#/question/question-maya-1a2b3c4d"' in s
    assert s.index("Volunteers sign up by text message") < s.index("Asked:") < s.index("ch-said")


def test_the_picking_version_says_what_was_picked_what_it_rested_on_best_call_and_what_was_set_aside():
    t = text(change(V2)["screen"])
    assert "Picked ‘Own calendar’ for ‘Which <b>calendar</b> to use?’; rested on: ‘Calendar vendors are slow’" in t
    assert "Set aside, kept: ‘Vendor <i>calendar</i>’" in t
    assert "Picked ‘Yes, a day before’ for ‘Do we need reminders?’; best call" in t and "Set aside, kept: ‘No reminders’" in t
    s = change(V2)["screen"]
    assert s.count('data-go="#/question/question-maya-5e6f7a8b"') == 2 and "<b>calendar</b>" not in s


def test_a_pick_that_rested_on_notes_this_laptop_does_not_hold_says_so_on_the_change_page():
    def lost(a):
        a["questions"][1]["pick"]["rested_on"] = []
        a["questions"][1]["all_picks"][0]["rested_on"] = []
    t = text(change(V2, mutate=lost)["screen"])
    assert "Picked ‘Own calendar’ for ‘Which <b>calendar</b> to use?’; rested on notes this laptop does not hold" in t
    assert "best call" not in t.split("Do we need reminders?")[0]


def test_an_older_pick_shows_its_line_on_the_change_that_made_it():
    def two(a):
        q = a["questions"][1]
        newest = dict(q["pick"], id="pick-maya-zz", option="option-maya-bbbb0002", option_title="Vendor calendar",
                      rested="best call", rested_on=[], at="2026-12-05T12:00:00Z", version="version-maya-3")
        q["pick"], q["picks"] = newest, 2
        q["all_picks"] = [newest, dict(PICKED["pick"])]
    older = text(change(V2, mutate=two)["screen"])
    assert "Picked ‘Own calendar’ for ‘Which <b>calendar</b> to use?’; rested on: ‘Calendar vendors are slow’" in older
    assert "Set aside, kept: ‘Vendor <i>calendar</i>’" in older
    newest = text(change("version-maya-3", mutate=two)["screen"])
    assert "Picked ‘Vendor calendar’ for ‘Which <b>calendar</b> to use?’; best call" in newest
    assert "Set aside, kept: ‘Own calendar’" in newest and "rested on: ‘Calendar vendors" not in newest


def test_the_version_that_only_offered_an_option_says_so_and_a_version_that_did_nothing_says_nothing():
    def offered(a):
        a["questions"][1]["options"][0]["offered_in"] = V2
        a["questions"][1]["asked_in"] = "version-maya-0"
    t = text(change(V2, mutate=offered)["screen"])
    assert "Offered ‘Own calendar’ for ‘Which <b>calendar</b> to use?’" in t
    first = text(change(V1)["screen"])
    assert "Asked: ‘Which <b>calendar</b> to use?’, 2 options" in first and "Picked" not in first
    none = change(V1, mutate=lambda a: a.update(questions=[]))["screen"]
    assert "ch-qs" not in none


# ---- the queue ----

QUESTION = {"id": "question:question-maya-1a2b3c4d:researchnote-priya-1", "kind": "question",
            "title": "‘Which sign-up flow?’ waits for a pick: 2 options, 1 note", "why": "Which option the team takes is the team’s call",
            "at": "2026-12-06T10:50:00Z", "opens": "#/question/question-maya-1a2b3c4d", "parts": ["choice-maya-reminders"],
            "helper_waiting": False}


def test_a_question_item_draws_with_pick_and_its_link():
    out = queue_go(queue(items=[QUESTION]), steps=[ROW])
    qp = out["steps"][0]["els"]["qp"]
    t = text(qp)
    assert QUESTION["title"] in t and QUESTION["why"] in t and ">Pick<" in qp
    assert 'data-q="go" data-go="#/question/question-maya-1a2b3c4d"' in qp
    assert '<span class="cnt">1</span>' in out["steps"][0]["sb"]
    after = queue_go(queue(items=[QUESTION]), steps=[ROW, {"click": {"attrs": {"data-q": "go", "data-go": QUESTION["opens"]}}}])
    assert after["steps"][-1]["hash"] == "#/question/question-maya-1a2b3c4d" and after["steps"][-1]["els"]["qp"] == ""
