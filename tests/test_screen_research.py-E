"""The Research screen (#/research), run in node through tests/js/app_harness.cjs on made-up answers in the shape of
GET /api/research (docs/page-data.md)."""

import copy
import re

from test_pageserver import run_app

SCREEN = "screen-research.js"
SHA = "0123456789abcdef" * 4
NOTE = {
    "id": "note-1", "title": "One thing working beat a pile of features", "summary": "A judge said so in a talk.",
    "address": "https://example.com/talk", "sha256": SHA, "read": "2026-12-05", "at": "2026-12-05T10:00:00Z", "saved": True,
    "added_by": {"kind": "helper", "id": "agent-matthew", "name": "matthew-claude", "tool": "claude-code", "person": "matthew"},
    "links": [
        {"id": "line-1", "kind": "ScoringLine", "name": "Usefulness", "stance": "supports", "dropped": False},
        {"id": "c-acct", "kind": "Choice", "name": "Account sign-in", "stance": "supports", "dropped": True},
        {"id": "c-bgs", "kind": "Choice", "name": "Background saver", "stance": "contradicts", "dropped": False},
        {"id": "idea-1", "kind": "Idea", "name": "Clipboard", "stance": "concerns", "dropped": False},
        {"id": "version-2", "kind": "Version", "name": "Keyboard row", "stance": "supports", "dropped": False}],
    "cited_by": [{"version": "version-2", "signer": "jonathan", "at": "2026-12-05T11:02:00Z", "sentence": "Cut Account sign-in"}],
    "replaces": None, "replaced_by": {"id": "note-2", "title": "Newer", "read": "2026-12-06"},
    "flags": [{"kind": "part-dropped", "words": "Account sign-in, which this note supports, was dropped by Jonathan at 11:02."},
              {"kind": "source-replaced", "words": "Read again on 2026-12-06: replaced by \"Newer\"."}]}
QUERIES = [{"name": "Notes", "cypher": "MATCH (n:ResearchNote) RETURN n.title"}]
ANS = {"kinds": True, "command": "python -m gatekeeper.hooks note --copy DIR --title T --summary S", "notes": [NOTE], "queries": QUERIES}


def run(ans=ANS, hash_="#/research", steps=()):
    return run_app({"hash": hash_, "answers": {"/api/research": ans, "/api/switches": {"research": True}},
                    "steps": list(steps)}, SCREEN)


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip().replace("&#39;", "'").replace("&quot;", '"')


def test_side_bar_order_and_lit_row():
    out = run()
    sb = out["sb"]
    order = re.findall(r'data-go="#/(\w+)"', sb)
    assert order == ["event", "product", "demo", "notes", "research", "helpers", "graph"]
    assert 'class="ni act" data-go="#/research"' in sb
    assert "/api/research" in out["fetched"]


def test_switched_off_there_is_no_row_but_the_address_still_opens_the_screen():
    for switches in ({"research": False}, {}, {"$fail": True}):   # off, not named, and a failed request
        out = run_app({"hash": "#/research", "answers": {"/api/research": ANS, "/api/switches": switches}}, SCREEN)
        assert "data-go=\"#/research\"" not in out["sb"] and "Research</div>" not in out["sb"], switches
        assert re.findall(r'data-go="#/(\w+)"', out["sb"]) == ["event", "product", "demo", "notes", "helpers", "graph"]
        assert "One thing working beat a pile of features" in out["screen"], switches


def test_the_switch_turns_the_row_on_while_the_app_runs():
    answers = {"/api/switches": [{"$fail": True}, {"research": True}]}
    assert 'data-go="#/research"' not in run_app({"hash": "#/graph", "answers": answers}, SCREEN)["sb"]
    out = run_app({"hash": "#/graph", "answers": answers, "steps": [{"fire": 2000}]}, SCREEN)
    assert 'data-go="#/research"' in out["sb"]


def test_a_flag_time_is_shown_as_a_time_of_day_never_as_the_raw_time():
    flags = [{"kind": "part-dropped", "words": "Account sign-in, which this note supports, was dropped by jonathan.",
              "at": "2026-12-05T11:02:00Z"},
             {"kind": "part-dropped", "words": "Background saver, which this note supports, was dropped at 2026-12-05T09:30:00Z."},
             {"kind": "source-replaced", "words": "Read again on 2026-12-06: replaced by \"Newer\".", "at": None}]
    t = text(run(dict(ANS, notes=[dict(NOTE, flags=flags)]))["screen"])
    assert "was dropped by jonathan at 11:02." in t and "Background saver, which this note supports, was dropped at 09:30." in t
    assert "replaced by \"Newer\"." in t
    assert not re.search(r"\d{4}-\d\d-\d\dT\d\d:\d\d", t) and "Z." not in t


def test_other_routes_still_open():
    out = run_app({"hash": "#/graph", "answers": {}}, SCREEN)
    assert out["hash"] == "#/graph" and 'class="ni act" data-go="#/graph"' in out["sb"]


def proof(ans=ANS, key="note:note-1"):   # the screen after "Show proof" of one note is pressed
    return run(ans, steps=[{"click": {"attrs": {"data-pf": key}, "tag": "BUTTON"}}])["screen"]


def test_the_card_shows_everything():
    s = proof()
    t = text(s)
    assert "One thing working beat a pile of features" in t and "A judge said so in a talk." in t
    assert '<a class="lk" href="https://example.com/talk" target="_blank" rel="noopener noreferrer">' in s
    assert "read on 2026-12-05" in t and SHA in t
    assert "saved on this laptop" in t
    assert "matthew-claude, Matthew’s helper" in t
    assert 'data-go="#/change/version-2"' in s and "Jonathan at 11:02" in t and "Cut Account sign-in" in t
    assert s.count('class="rs-flag"') == 2 and "dropped by Jonathan at 11:02." in t
    assert "How this is read" in t and "MATCH (n:ResearchNote) RETURN n.title" in s
    assert 'id="rs-crew"' in s


def test_links_are_grouped_by_stance():
    s = run()["screen"]
    t = text(s)
    assert t.index("Supports") < t.index("Contradicts") < t.index("About")
    assert "scoring line Usefulness" in t and "part Account sign-in dropped" in t and "idea Clipboard" in t
    assert "rs-dropped" in s and "rs-contra" in s
    note = copy.deepcopy(NOTE)
    note["links"] = [l for l in note["links"] if l["stance"] == "supports"]
    t2 = text(run(dict(ANS, notes=[note]))["screen"])
    assert "Contradicts" not in t2 and "About" not in t2 and "Supports" in t2


def test_page_not_on_laptop_and_no_fingerprint():
    note = dict(NOTE, saved=False)
    assert "not on this laptop" in text(proof(dict(ANS, notes=[note])))
    note = dict(NOTE, sha256="", saved=False)
    t = text(proof(dict(ANS, notes=[note])))
    assert "saved on this" not in t and "not on this laptop" not in t and "Fingerprint" not in t


def test_a_person_added_it():
    note = dict(NOTE, added_by={"kind": "person", "id": "p", "name": "jonathan", "tool": None, "person": None})
    assert "Added by Jonathan." in text(run(dict(ANS, notes=[note]))["screen"])


def test_cards_come_in_the_order_served():
    n2 = dict(NOTE, id="note-2", title="Second")
    s = run(dict(ANS, notes=[n2, NOTE]))["screen"]
    assert s.index("Second") < s.index("One thing working")


def test_empty_state_shows_the_command():
    s = run(dict(ANS, notes=[]))["screen"]
    assert "No research notes yet" in s and "python -m gatekeeper.hooks note --copy DIR" in s


def test_kinds_false_is_one_plain_line():
    t = text(run({"kinds": False, "command": "", "notes": [], "queries": []})["screen"])
    assert "no research notes yet" in t and "./start" in t and "newer kinds file" in t


def test_everything_from_the_server_is_escaped():
    bad = "<img src=x onerror=alert(1)>"
    note = dict(NOTE, title=bad, summary=bad, address="javascript:alert(1)")
    s = proof(dict(ANS, notes=[note]))
    assert "<img" not in s and "&lt;img src=x onerror=alert(1)&gt;" in s
    assert "href=" not in s.split('class="pf-body"')[1].split("</div></div>")[0]
    assert "javascript:alert(1)" in s


def test_only_http_and_https_addresses_are_links():
    for addr in ("ftp://x.example/a", "data:text/html,hi", "http://a b", "//x.example"):
        s = proof(dict(ANS, notes=[dict(NOTE, address=addr)]))
        assert "<a " not in s, addr
    assert "<a " in proof(dict(ANS, notes=[dict(NOTE, address="http://x.example/a")]))


def test_a_link_with_a_note_id_highlights_it():
    out = run(hash_="#/research/note-1")
    assert "rs-hit" in out["screen"] and 'id="rs-n-note-1"' in out["screen"]


def test_the_fold_stays_open_across_a_redraw():
    out = run(steps=[{"click": {"attrs": {"data-rs": "see-toggle"}}}, {"interval": True}])
    assert "<details class=\"rs-see\" open>" in out["steps"][-1]["screen"]


def test_notes_linked_to_nothing_are_their_own_group_after_the_others():
    loose = dict(copy.deepcopy(NOTE), id="note-9", title="This entry: a loose one", links=[], cited_by=[], flags=[])
    ans = dict(ANS, notes=[loose, NOTE])   # the server sends the loose one first
    out = run(ans)["screen"]
    assert out.index("One thing working beat") < out.index("Not linked to the plan") < out.index("This entry: a loose one")
    assert "Saved for the team but not tied to a part, a scoring line or a change." in text(out)
    assert out.count("Not linked to the plan") == 1
    assert "Not linked to the plan" not in run(ANS)["screen"]   # every note linked: no group
