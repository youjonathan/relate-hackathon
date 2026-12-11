"""The crew's check and each person's answer beside a scoring line on the Event screen (the scorecard left Research; docs/app-screens.md,
"Event"), run in node through tests/js/app_harness.cjs on made-up answers in the shape of GET /api/research's `scorecard`."""

import copy
import re

from test_pageserver import run_app
from test_screen_event import answer as event_answer

SCREEN = "screen-event.js"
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
    answers = {"/api/event": event_answer(), "/api/assistant": {"source": "none", "model": "m", "relay_host": None},
               "/api/research": a, "/api/switches": {"research": on}}
    return run_app({"hash": "#/event", "person": "jonathan", "answers": answers, "steps": list(steps)}, "people.js", SCREEN)


def text(html):
    t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip().replace("&#39;", "'").replace("&quot;", '"')
    return re.sub(r" ([,.])", r"\1", t)


def beside(s, line_id):   # the part beside one scoring line
    row = s[s.index('data-line="' + line_id + '"'):].split('<div class="ev-row"')[0]
    return row[row.index('class="ev-beside"'):] if 'class="ev-beside"' in row else ""


def test_a_checkable_line_shows_given_of_points_its_finding_and_its_proof_behind_show_proof():
    s = run(ans([line("line-1", "Functionality", "checkable", check=CHECK), line("line-2", "Documentation", "checkable")]))["screen"]
    t = text(beside(s, "line-1"))
    assert "The crew checked it. 15 of 20 points. Found: The demo runs end to end." in t and "Show proof" in t and "x.example/run/1" not in t
    assert "The crew has not checked this line yet." in text(beside(s, "line-2"))


def test_a_proof_is_text_never_a_link():
    l = [line("line-1", "Functionality", "checkable", check=dict(CHECK, proof="javascript:alert(1)"))]
    b = beside(run(ans(l))["screen"], "line-1")
    assert "<a " not in b and 'href="javascript' not in b


def test_a_judgment_line_shows_each_persons_answer_and_never_a_number():
    mine = dict(YES, by="jonathan")
    s = run(ans([line("line-1", "Creativity", "judgment", judgment=mine, answers=[mine]), line("line-2", "Usefulness", "judgment", waiting=True, answers=[])]))["screen"]
    t = text(beside(s, "line-1"))
    assert "Jonathan" in t and "Yes" in t and "People would use it." in t
    assert "No one has answered yet." in text(beside(s, "line-2"))
    sneaky = [line("line-1", "Usefulness", "judgment", waiting=True, check=dict(CHECK, given="99"), score={"given": "99"}, answers=[])]
    assert "No one has answered yet." in text(beside(run(ans(sneaky))["screen"], "line-1"))


def test_a_mixed_line_shows_the_facts_the_crew_listed_and_the_persons_answer():
    facts = {"note": "note-f", "title": "Features used", "summary": "Three of five features are used.", "by": "crew judge", "person": "jonathan", "at": "2026-12-05T12:00:00Z"}
    no = dict(YES, answer="no", words="Only two matter.", by="jonathan")
    t = text(beside(run(ans([line("line-1", "Relate", "mixed", facts=facts, judgment=no, answers=[no])]))["screen"], "line-1"))
    assert "The crew listed the facts. Three of five features are used." in t and "No" in t and "Only two matter." in t


def test_an_answer_is_a_word_and_a_mark_never_colour_alone():
    mine = dict(YES, by="jonathan")
    s = beside(run(ans([line("line-1", "Creativity", "judgment", judgment=mine, answers=[mine])]))["screen"], "line-1")
    assert "✓" in s and "Yes" in s and "<b>Jonathan</b>" in s


def test_the_switch_off_shows_nothing_beside_a_line():
    s = run(ans([line("line-1", "Functionality", "checkable", check=CHECK)]), on=False)["screen"]
    assert "ev-beside" not in s and "The crew" not in text(s)


def test_everything_from_the_server_is_escaped():
    l = [line("line-1", "Functionality", "checkable", check=dict(CHECK, found=BAD, proof=BAD)),
         line("line-2", "Relate", "mixed", facts={"note": "n", "title": BAD, "summary": BAD}, judgment=dict(YES, words=BAD, by="jonathan"), answers=[dict(YES, words=BAD, by="jonathan")])]
    s = run(ans(l))["screen"]
    assert "<img" not in s and s.count("&lt;img src=x onerror=alert(1)&gt;") >= 3


def test_a_check_that_could_not_be_read_says_so_and_never_shows_a_number():
    l = [line("line-1", "Functionality", "checkable", check={"id": "check-9", "given": None, "unreadable": True, "found": "x", "proof": None, "by": "crew judge", "person": "jonathan", "at": "2026-12-05T12:00:00Z"})]
    t = text(beside(run(ans(l))["screen"], "line-1"))
    assert "The check could not be read." in t and " of 20" not in t
