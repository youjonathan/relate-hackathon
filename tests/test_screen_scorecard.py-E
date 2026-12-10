"""The Research screen's scorecard ("How we would score now"), run in node through tests/js/app_harness.cjs on made-up
answers in the shape of GET /api/research's `scorecard` (docs/app-screens.md, "Research")."""

import copy
import re

from test_pageserver import run_app

SCREEN = "screen-research.js"
BAD = "<img src=x onerror=alert(1)>"


def ev(group=()):
    return {"for": [], "against": [], "about": [], "rivals": []}


def line(id_, name, kind, points=20, **kw):
    l = {"id": id_, "name": name, "points": points, "words": name + " (" + str(points) + " points): the contest's words.", "kind": kind, "tagged": True,
         "check": None, "facts": None, "judgment": None, "card": None, "waiting": False, "question": "Is this actually " + name.lower() + "?", "evidence": ev()}
    l.update(kw)
    return l


CHECK = {"id": "check-1", "given": "15", "found": "The demo runs end to end.", "proof": "https://x.example/run/1", "by": "crew judge", "person": "jonathan", "at": "2026-12-05T12:00:00Z"}
YES = {"id": "judgment-1", "answer": "yes", "words": "People would use it.", "by": "jonathan", "at": "2026-12-05T12:30:00Z", "evidence": []}
LINES = [
    line("l-fn", "Functionality", "checkable", check=CHECK),
    line("l-doc", "Documentation", "checkable"),
    line("l-use", "Usefulness", "judgment", waiting=True),
    line("l-cre", "Creativity", "judgment", judgment=YES),
    line("l-rel", "Relate", "mixed", waiting=True, facts={"note": "note-f", "title": "Features used", "summary": "Three of five features are used.", "by": "crew judge", "person": "jonathan", "at": "2026-12-05T12:00:00Z"}),
    line("l-x", "Polish", "judgment", tagged=False, waiting=True),
]


def ans(lines=LINES, total=None, **kw):
    a = {"kinds": True, "command": "x", "notes": [], "queries": [], "runs": [],
         "scorecard": {"event": "event-1", "lines": copy.deepcopy(lines), "total": total}}
    a.update(kw)
    return a


def run(a, on=True, steps=()):
    return run_app({"hash": "#/research", "answers": {"/api/research": a, "/api/switches": {"research": on}}, "steps": list(steps)}, SCREEN)


def text(html):
    t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip().replace("&#39;", "'").replace("&quot;", '"')
    return re.sub(r" ([,.])", r"\1", t)


def block(s, name):   # the scorecard line for `name`
    sc = s[s.index('id="rs-sc"'):]
    parts = sc.split('<div class="rs-sl">')[1:]
    return next(p for p in parts if '<span class="rs-sn">' + name + "</span>" in p)


def test_the_scorecard_and_the_crew_panel_are_the_right_column_beside_the_notes():
    s = run(ans(notes=[{"id": "n", "title": "A note", "summary": "s", "links": [], "flags": []}], crew={"can_start": True, "defaults": {}, "jobs": []}))["screen"]
    assert "How we would score now" in text(s)
    assert s.index("A note") < s.index('<aside class="rs-side"') < s.index('id="rs-sc"') < s.index('id="rs-crew"')


def opened(a, line_id="l-fn"):   # the screen after the line's "Show proof" is pressed
    return run(a, steps=[{"click": {"attrs": {"data-pf": "check:" + line_id}, "tag": "BUTTON"}}])["screen"]


def test_a_checkable_line_shows_given_of_points_its_finding_its_proof_and_the_note_link():
    s = opened(ans())
    t = text(block(s, "Functionality"))
    assert "Checkable" in t and "20 points" in t and "15 of 20" in t and "Found: The demo runs end to end." in t
    assert "Proof https://x.example/run/1" in t and 'href="https://x.example/run/1"' in block(s, "Functionality") and "by the crew\u2019s judge (Jonathan\u2019s crew)" in t and "Crew judge" not in t and "by Jonathan" not in t
    assert "not checked yet" in text(block(s, "Documentation"))


def test_a_proof_that_is_not_a_web_address_is_text_not_a_link():
    l = [line("l-fn", "Functionality", "checkable", check=dict(CHECK, proof="javascript:alert(1)"))]
    b = block(opened(ans(l)), "Functionality")
    assert "<a " not in b and "Proof javascript:alert(1)" in text(b)


def test_a_judgment_line_shows_the_persons_answer_who_and_when_or_that_it_is_needed_and_never_a_number():
    s = run(ans())["screen"]
    t = text(block(s, "Creativity"))
    assert "Yes" in t and "People would use it." in t and "Jonathan" in t and "12:30" in t
    assert "Your answer" in text(block(s, "Usefulness")) and "rs-need" in block(s, "Usefulness")
    sneaky = [line("l-use", "Usefulness", "judgment", waiting=True, check=dict(CHECK, given="99"), score={"given": "99"})]
    b = text(block(run(ans(sneaky))["screen"], "Usefulness"))
    assert "99" not in b and " of 20" not in b


def test_a_mixed_line_shows_the_facts_note_summary_and_the_persons_answer_or_that_it_is_needed():
    s = run(ans())["screen"]
    b = block(s, "Relate")
    t = text(b)
    assert "Mixed" in t and "Features used" in t and "Three of five features are used." in t and "Your answer" in t
    assert "by the crew\u2019s judge (Jonathan\u2019s crew)" in t and "by Jonathan" not in t
    assert 'data-go="#/research/note-f"' in b
    answered = [line("l-rel", "Relate", "mixed", judgment=dict(YES, answer="no", words="Only two matter."))]
    t = text(block(run(ans(answered))["screen"], "Relate"))
    assert "No" in t and "Only two matter." in t and "Your answer" not in t


def test_an_untagged_line_says_it_is_treated_as_a_judgment_line():
    t = text(block(run(ans())["screen"], "Polish"))
    assert "treated as a judgment line" in t
    assert "treated as a judgment line" not in text(block(run(ans())["screen"], "Functionality"))


def test_the_total_shows_only_when_the_server_sends_one():
    assert "Total" not in text(run(ans())["screen"])
    only = [LINES[0]]
    t = text(run(ans(only, total={"given": 15, "points": 20}))["screen"])
    assert "Total 15 of 20" in t


def test_an_answer_is_a_word_and_a_mark_never_colour_alone():
    s = block(run(ans())["screen"], "Creativity")
    assert "✓" in s and "Yes" in s


def test_the_switch_off_shows_no_scorecard_and_an_event_with_no_lines_shows_none():
    for on in (False,):
        s = run(ans(), on=on)["screen"]
        assert "How would we score" not in s and "rs-sc" not in s and "Your turn" not in s
    assert "rs-sc" not in run(ans([]))["screen"]


def test_everything_from_the_server_is_escaped():
    l = [line("l-fn", BAD, "checkable", check=dict(CHECK, found=BAD, proof=BAD)),
         line("l-rel", "Relate", "mixed", facts={"note": "n", "title": BAD, "summary": BAD}, judgment=dict(YES, words=BAD)),
         line("l-use", "Usefulness", "judgment", waiting=True, question=BAD, words=BAD)]
    s = opened(ans(l))
    assert "<img" not in s and s.count("&lt;img src=x onerror=alert(1)&gt;") >= 6


def test_a_check_that_could_not_be_read_says_so_and_never_shows_a_number():
    l = [line("l-fn", "Functionality", "checkable", check={"id": "check-9", "given": None, "unreadable": True, "found": "x", "proof": None, "by": "crew judge", "person": "jonathan", "at": "2026-12-05T12:00:00Z"})]
    t = text(block(run(ans(l))["screen"], "Functionality"))
    assert "a check that could not be read" in t and "not checked yet" not in t and " of 20" not in t
