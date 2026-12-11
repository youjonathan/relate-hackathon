"""Reading the research notes (docs/research.md, "Reading the notes"): `GET /api/research`, the two lists a
change's page carries, the draft route's `based_on`, `python -m gatekeeper research`, `change-draft
--based-on` and `./try`'s RESEARCH section, on real copies built through the gatekeeper (and, for the
draft route, a running `up`).

Every passkey here is a software passkey (`passkeys.SoftwarePasskey`): the tests show the checks work,
not that a real passkey protects anyone."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
import relate

import test_changes
from gatekeeper import changes, eventtext, hooks, keys, passkeys, research, researchstate, trycmd
from gatekeeper.copy import Copy, init_copy, install_slip, store_helper_key
from gatekeeper.pagedata import PageData
from test_always_on import ENV, ups, wait_for  # noqa: F401  (ups is a fixture)
from test_app_writes import App, Page, free_port
from test_changes import L, JONATHAN, ORIGIN, World, b64, first, second, snap
from test_demo_statements import sign as sign_statement
from test_event_statements import LN1, LN2, event_text
from test_hooks import CHOICE_DRAG, CHOICE_MATCH, SESSION, folder_of, hook, rows
from test_pageserver import run_app
from test_research_notes import helper_slip_text, old_team_toml
from test_screen_research import text as screen_text

ROOT = Path(__file__).resolve().parent.parent
V1, V2, IDEA = "version-laptop-v1", "version-laptop-v2", "idea-laptop-i1"
CAL, SIGNIN = "choice-laptop-backgroundsaver", "choice-laptop-accountsignin"
A, B, C2, D = ("researchnote-laptop-a", "researchnote-laptop-b", "researchnote-laptop-c", "researchnote-laptop-d")
AGENT = "agent-laptop-matthew"
PAGE = "A thread: one thing working perfectly beat a pile of features."
SHA = eventtext.sha256_text(PAGE)
OTHER_SHA = eventtext.sha256_text("a page this laptop never saved")


def add_helper_slip(w):
    data = helper_slip_text(L, "laptop", w.helper_keys[L][1], hooks.SLIP_LINES + research.SLIP_LINES)
    install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))


def put(gk, request):
    out = gk.submit(L, request)
    assert out.outcome == "accepted", (request, out)


def add_note(gk, note_id, who, title, summary, address="", sha="", read="2026-12-05", links=(), replaces=None):
    put(gk, {"action": "add_item", "kind": "ResearchNote", "item_id": note_id,
             "fields": {"title": title, "summary": summary, "address": address, "sha256": sha, "read": read}})
    put(gk, {"action": "add_link", "link": "NOTED", "from_id": who, "to_id": note_id})
    for stance, target in links:
        put(gk, {"action": "add_link", "link": stance, "from_id": note_id, "to_id": target})
    if replaces:
        put(gk, {"action": "add_link", "link": "REPLACES", "from_id": note_id, "to_id": replaces})


def person_id(gk) -> str:
    [p] = [i["id"] for i in snap(gk)["items"] if "Person" in i["labels"]]
    return p


@pytest.fixture(scope="module")
def empty(tmp_path_factory):
    """A copy with version 1 and the event signed, and no notes."""
    w = World(tmp_path_factory.mktemp("empty"))
    add_helper_slip(w)
    gk = w.open(w.laptop)
    assert w.submit(gk, first()).outcome == "accepted"
    w.close_all()
    return w


@pytest.fixture(scope="module")
def seeded(tmp_path_factory):
    """Version 1 and the event, four notes (a helper's, a person's, one replacing the person's, one with
    a page this laptop never saved), then version 2, which drops the saver and Account sign-in and
    cites notes A and C; A is then linked to version 2 by the helper."""
    w = World(tmp_path_factory.mktemp("seeded"))
    add_helper_slip(w)
    gk = w.open(w.laptop)
    assert w.submit(gk, first()).outcome == "accepted"
    assert sign_statement(w, gk, event_text()).outcome == "accepted"
    jonathan = person_id(gk)
    put(gk, {"action": "add_item", "kind": "Agent", "item_id": AGENT, "fields": {"name": "matthew-claude", "tool": "claude-code"}})
    put(gk, {"action": "add_link", "link": "WORKS_FOR", "from_id": AGENT, "to_id": jonathan})
    (w.laptop / "sources").mkdir()
    (w.laptop / "sources" / f"{SHA}.txt").write_text(PAGE, encoding="utf-8")
    add_note(gk, A, AGENT, "One thing working perfectly", "A thread: one feature done well beats many.",
             address="https://example.org/thread", sha=SHA, read="2026-12-04",
             links=[("SUPPORTS", LN1), ("SUPPORTS", SIGNIN), ("SUPPORTS", V1), ("CONTRADICTS", CHOICE_MATCH),
                    ("CONCERNS", IDEA)])
    add_note(gk, B, jonathan, "Sign-in costs a day", "Jonathan read that sign-in screens eat the first day.",
             address="https://example.org/signin", read="2026-12-03",
             links=[("CONTRADICTS", SIGNIN), ("CONCERNS", LN2)])
    add_note(gk, C2, AGENT, "Sign-in costs a day, again", "A newer reading of the same page.",
             address="https://example.org/signin", read="2026-12-05", links=[("SUPPORTS", CHOICE_MATCH)], replaces=B)
    add_note(gk, D, AGENT, "A page nobody kept", "Its text is not on this laptop.", sha=OTHER_SHA)
    text = citing_text(A, C2)
    assert w.submit(gk, text).outcome == "accepted"
    put(gk, {"action": "add_link", "link": "SUPPORTS", "from_id": A, "to_id": V2})
    w.close_all()
    return w


def citing_text(*notes):
    return changes.build_statement(JONATHAN, "laptop", V2, IDEA, "You paste earlier copies from the keyboard, not from an app.",
                                   "iOS does not let an app read the clipboard in the background", V1, ("choice-laptop-history",),
                                   (CAL, SIGNIN), [("choice-laptop-keyboardrow", V2, "Keyboard row")], based_on=notes)


def read(w):
    with PageData(w.laptop) as data:
        return data.research(), data


def by_id(answer):
    return {n["id"]: n for n in answer["notes"]}


# ---- GET /api/research: the shape ------------------------------------------------------------

def test_a_copy_with_no_notes_answers_an_empty_list(empty):
    answer, _ = read(empty)
    assert list(answer) == ["kinds", "command", "notes", "queries", "crew", "runs", "scorecard"]
    assert answer["kinds"] is True and answer["notes"] == []
    assert " -m gatekeeper.hooks note --copy " in answer["command"] and '"one-line summary"' in answer["command"]
    assert answer["queries"] == researchstate.QUERIES and all(q["cypher"].startswith("MATCH") for q in answer["queries"])


def test_every_note_has_exactly_the_contract_keys_newest_first(seeded):
    answer, _ = read(seeded)
    assert [n["id"] for n in answer["notes"]] == [n["id"] for n in sorted(
        answer["notes"], key=lambda n: (n["at"], n["id"]), reverse=True)]
    assert {n["id"] for n in answer["notes"]} == {A, B, C2, D}
    for n in answer["notes"]:
        assert set(n) == {"id", "title", "summary", "address", "sha256", "read", "at", "saved", "added_by", "links",
                          "cited_by", "replaces", "replaced_by", "flags"}
        assert n["at"].endswith("Z")
        for link in n["links"]:
            assert set(link) == {"id", "kind", "name", "stance", "dropped"}
        for c in n["cited_by"]:
            assert set(c) == {"version", "signer", "at", "sentence"}
        for f in n["flags"]:
            assert set(f) == {"kind", "words", "at"} and f["kind"] in ("part-dropped", "source-replaced")


def test_a_helpers_note_and_a_persons_note_say_who_added_them(seeded):
    notes = by_id(read(seeded)[0])
    assert notes[A]["added_by"] == {"kind": "helper", "id": AGENT, "name": "matthew-claude", "tool": "claude-code",
                                    "person": "jonathan"}
    assert notes[B]["added_by"]["kind"] == "person" and notes[B]["added_by"]["name"] == "jonathan"
    assert notes[B]["added_by"]["tool"] is None and notes[B]["added_by"]["person"] is None


def test_links_carry_all_three_stances_to_all_four_kinds(seeded):
    a = by_id(read(seeded)[0])[A]
    got = [(l["stance"], l["kind"], l["id"], l["name"]) for l in a["links"]]
    assert got == [("supports", "ScoringLine", LN1, "Creativity"), ("supports", "Choice", SIGNIN, "Account sign-in"),
                   ("supports", "Version", V1, "an app saves everything you copy"),
                   ("supports", "Version", V2, "You paste earlier copies from the keyboard, not from an app."),
                   ("contradicts", "Choice", CHOICE_MATCH, "History"),
                   ("concerns", "Idea", IDEA, "Clipboard")]
    assert [l["dropped"] for l in a["links"]] == [False, True, False, False, False, False]


def test_a_note_supporting_a_dropped_part_is_flagged_and_one_contradicting_it_is_not(seeded):
    answer, _ = read(seeded)
    notes = by_id(answer)
    with PageData(seeded.laptop) as data:
        [v2] = [c for c in data.changes()["changes"] if c["id"] == V2]
    flag = {"kind": "part-dropped", "words": "Account sign-in, which this note supports, was dropped by Jonathan.", "at": v2["at"]}
    assert notes[A]["flags"] == [flag]   # the words carry no time: each screen shows `at` as the person's own time of day
    assert researchstate.flag_words(flag) == f"Account sign-in, which this note supports, was dropped by Jonathan at {v2['at']}."
    assert [l["dropped"] for l in notes[B]["links"] if l["id"] == SIGNIN] == [True]
    assert [f["kind"] for f in notes[B]["flags"]] == ["source-replaced"]
    assert notes[C2]["flags"] == [] and notes[D]["flags"] == []


def test_a_replaced_note_is_flagged_and_both_ways_are_named(seeded):
    notes = by_id(read(seeded)[0])
    assert notes[B]["replaced_by"] == {"id": C2, "title": "Sign-in costs a day, again", "read": "2026-12-05"}
    assert notes[B]["replaces"] is None
    assert notes[B]["flags"] == [{"kind": "source-replaced",
                                  "words": 'Read again on 2026-12-05: replaced by "Sign-in costs a day, again".', "at": None}]
    assert notes[C2]["replaces"] == B and notes[C2]["replaced_by"] is None


def test_a_note_cited_by_a_signed_change_names_the_change_and_its_signer(seeded):
    notes = by_id(read(seeded)[0])
    with PageData(seeded.laptop) as d:
        [v2] = [c for c in d.changes()["changes"] if c["id"] == V2]
    cite = {"version": V2, "signer": "jonathan", "at": v2["at"], "sentence": "You paste earlier copies from the keyboard, not from an app."}
    assert notes[A]["cited_by"] == [cite] and notes[C2]["cited_by"] == [cite]
    assert notes[B]["cited_by"] == [] and notes[D]["cited_by"] == []


def test_saved_is_true_only_when_the_page_is_in_the_sources_folder(seeded):
    notes = by_id(read(seeded)[0])
    assert notes[A]["saved"] is True and notes[A]["sha256"] == SHA
    assert notes[D]["saved"] is False and notes[D]["sha256"] == OTHER_SHA
    assert notes[B]["saved"] is False and notes[B]["sha256"] == ""
    (seeded.laptop / "sources" / f"{OTHER_SHA}.txt").write_text("not the page that hash names", encoding="utf-8")
    try:
        assert by_id(read(seeded)[0])[D]["saved"] is False
    finally:
        (seeded.laptop / "sources" / f"{OTHER_SHA}.txt").unlink()


def old_copy(tmp_path):
    """A laptop made with the kinds file before research notes, with Jonathan's first version signed."""
    old_file = tmp_path / "old-team.toml"
    old_file.write_bytes(old_team_toml())
    owner, owner_pub = keys.generate_keypair()
    keys.save_public_key(owner_pub, tmp_path / "owner.pub")
    root = init_copy(tmp_path / "old", "laptop", tmp_path / "owner.pub", old_file)
    pk, (carrier, carrier_pub) = passkeys.SoftwarePasskey(), keys.generate_keypair()
    data = (f'helper = "{JONATHAN}"\nversion = 1\nkey = "{b64(carrier_pub)}"\ncopy = "laptop"\n'
            f'passkey = "{passkeys.b64u_encode(pk.public_key_spki_der)}"\n'
            f'credential = "{passkeys.b64u_encode(pk.credential_id)}"\norigin = "{ORIGIN}"\n'
            'allow = ["add Choice (text, title)"]\n').encode()
    install_slip(Copy.open(root), data, keys.sign(owner, data))
    store_helper_key(Copy.open(root), JONATHAN, carrier)
    from gatekeeper.gatekeeper import Gatekeeper
    with Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05) as gk:
        text = first()
        assert gk.submit_change(JONATHAN, text, pk.assertion(text.encode(), ORIGIN), passkeys.b64u_encode(pk.credential_id)).outcome == "accepted"
    return root


def test_a_copy_whose_kinds_have_no_research_note_answers_kinds_false_and_an_empty_list(tmp_path):
    root = old_copy(tmp_path)
    with PageData(root) as data:
        answer = data.research()
        assert answer["kinds"] is False and answer["notes"] == []
        change = data.change(V1)
        assert change["based_on"] == [] and change["linked_by_helpers"] == []
    done = subprocess.run([sys.executable, "-m", "gatekeeper", "research", str(root), "--show-query"],
                          capture_output=True, text=True, env=ENV, cwd=ROOT, timeout=120)
    assert done.returncode == 0 and "kinds have no ResearchNote" in done.stdout, done.stdout + done.stderr


# ---- GET /api/changes/<id> -------------------------------------------------------------------

def test_a_change_carries_the_notes_it_cites_and_the_notes_helpers_linked_to_it(seeded):
    with PageData(seeded.laptop) as data:
        v2, v1 = data.change(V2), data.change(V1)
        notes = by_id(data.research())
    assert [n["id"] for n in v2["based_on"]] == [n["id"] for n in sorted(
        (notes[A], notes[C2]), key=lambda n: (n["at"], n["id"]), reverse=True)]
    for n in v2["based_on"]:
        assert set(n) == {"id", "title", "summary", "address", "read", "flags"}
        assert n["flags"] == notes[n["id"]]["flags"] and n["title"] == notes[n["id"]]["title"]
    assert v2["linked_by_helpers"] == [{"id": A, "title": "One thing working perfectly", "added_by": "matthew-claude",
                                        "stance": "supports"}]
    assert v1["based_on"] == [] and v1["linked_by_helpers"] == v2["linked_by_helpers"]


def test_a_change_with_nothing_cited_or_linked_has_two_empty_lists(empty):
    with PageData(empty.laptop) as data:
        change = data.change(V1)
    assert change["based_on"] == [] and change["linked_by_helpers"] == []


# ---- over HTTP, the command, ./try, change-draft ----------------------------------------------

def test_the_page_server_answers_research_and_serves_the_screen_files(seeded):
    page = Page(seeded.laptop, free_port(), person=None)
    try:
        status, answer = page.get("/api/research")
        assert status == 200
        assert answer == json.loads(json.dumps(read(seeded)[0])), "the route answers what the data layer answers"
        assert page.get("/api/changes/" + V2)[1]["based_on"][0]["id"] in (A, C2)
        for name in ("screen-research.js", "screen-research.css"):
            assert page.request("GET", "/app/" + name)[0] == 200
        assert page.post("/api/research", {})[0] == 405
        assert page.get("/api/research", host="evil.example")[0] == 403
    finally:
        page.stop()


def run_cli(*args):
    return subprocess.run([sys.executable, "-m", "gatekeeper", *args], capture_output=True, text=True, env=ENV,
                          cwd=ROOT, timeout=180)


def test_the_research_command_prints_the_same_facts_and_queries_as_the_api(seeded):
    answer, _ = read(seeded)
    done = run_cli("research", str(seeded.laptop), "--show-query")
    assert done.returncode == 0, done.stderr
    for n in answer["notes"]:
        assert "\n".join(researchstate.note_lines(n)) in done.stdout
    for q in answer["queries"]:
        assert q["name"] in done.stdout and q["cypher"] in done.stdout
    assert 'supports part "Account sign-in" [dropped]' in done.stdout
    assert "source: https://example.org/thread, read 2026-12-04, fingerprint " + SHA[:12] + ", page saved on this laptop" in done.stdout
    assert "added by: matthew-claude, jonathan's helper" in done.stdout and "added by: jonathan (a person)" in done.stdout
    assert f"cited by jonathan at " in done.stdout and "flag: Account sign-in, which this note supports, was dropped by Jonathan at " in done.stdout
    assert "Cypher of each graph read" not in run_cli("research", str(seeded.laptop)).stdout


def test_the_research_command_on_a_copy_with_no_notes(empty):
    done = run_cli("research", str(empty.laptop))
    assert done.returncode == 0 and done.stdout.strip() == "No research notes yet."


def test_try_prints_a_research_section_with_the_same_facts_and_queries(seeded):
    conn = relate.connect(str(seeded.laptop / "graph"), read_only=True)
    try:
        out = "\n".join(trycmd.research_section(conn, seeded.laptop / "changes.jsonl"))
    finally:
        conn.close()
    answer, _ = read(seeded)
    assert "RESEARCH (4 notes, newest first)" in out
    for n in answer["notes"]:
        for line in researchstate.note_lines(n):
            assert "  " + line in out
    for q in answer["queries"]:
        assert trycmd._clauses(q["cypher"])[0] in out and trycmd._clauses(q["cypher"])[-1] in out
    assert out.count("The query") == len(answer["queries"])


def test_try_prints_the_saved_examples_notes_and_whatif_prints_none():
    out = "\n".join(trycmd.run([]))  # the saved example holds 28 notes (docs/example.md), so there is no "none" line
    assert "RESEARCH (28 notes, newest first)" in out and "RESEARCH: none" not in out
    assert not [l for l in trycmd.run(["whatif", "--drop", "pins", "--sentence", "x"]) if "RESEARCH" in l]


def test_change_draft_based_on_writes_a_draft_that_holds_the_ids(seeded, tmp_path):
    import shutil
    work = tmp_path / "laptop"
    shutil.copytree(seeded.laptop, work)
    done = run_cli("change-draft", str(work), "--person", JONATHAN, "--replaces", V2, "--sentence", "More texts.",
                   "--reason", "they work", "--based-on", C2, "--based-on", A)
    assert done.returncode == 0, done.stdout + done.stderr
    [draft] = (work / "drafts").glob("*.json")
    st = changes.parse_statement(json.loads(draft.read_text())["statement"])
    assert st.based_on == (A, C2)
    done = run_cli("change-draft", str(work), "--person", JONATHAN, "--replaces", V2, "--sentence", "No cite.",
                   "--reason", "x")
    assert done.returncode == 0, done.stderr
    plain = [p for p in (work / "drafts").glob("*.json") if p != draft][0]
    assert "based_on" not in json.loads(json.loads(plain.read_text())["statement"])
    bad = run_cli("change-draft", str(work), "--person", JONATHAN, "--replaces", V2, "--sentence", "x", "--reason", "x",
                  "--based-on", "researchnote-laptop-nothing")
    assert bad.returncode == 1 and "is not a research note" in bad.stderr


# ---- the Research screen on a real copy's answer ----------------------------------------------

def test_the_research_screen_draws_a_real_copys_answer(seeded):
    answer = json.loads(json.dumps(read(seeded)[0]))
    out = run_app({"hash": "#/research", "answers": {"/api/research": answer}}, "screen-research.js")
    s = out["screen"]
    t = screen_text(s)
    assert s.count('class="rs-card') == 4
    assert "One thing working perfectly" in t and "A thread: one feature done well beats many." in t
    assert "page saved on this laptop" not in t and "Show proof" in t   # the page's state sits in the proof, behind Show proof
    presses = [{"click": {"attrs": {"data-pf": "note:" + n["id"]}, "tag": "BUTTON"}} for n in answer["notes"] if n.get("sha256")]
    opened = run_app({"hash": "#/research", "answers": {"/api/research": answer}, "steps": presses}, "screen-research.js")["steps"][-1]["screen"]
    assert "saved on this laptop" in screen_text(opened) and "not on this laptop" in screen_text(opened)
    assert "matthew-claude, Jonathan’s helper" in t
    assert "Account sign-in, which this note supports, was dropped by Jonathan at" in t
    assert "replaced by &quot;Sign-in costs a day, again&quot;" in s or 'replaced by "Sign-in costs a day, again"' in t
    assert 'data-go="#/change/' + V2 + '"' in s and "rs-dropped" in s and "rs-contra" in s
    assert "How this is read" in t
    out = run_app({"hash": "#/research", "answers": {"/api/research": {"kinds": False, "notes": [], "command": "x", "queries": []}}},
                  "screen-research.js")
    assert "kinds have no research notes" in screen_text(out["screen"])


# ---- the draft route's based_on, against a running up -----------------------------------------

@pytest.fixture
def live(tmp_path, monkeypatch, ups):  # noqa: F811
    port = free_port()
    monkeypatch.setattr(test_changes, "ORIGIN", f"http://localhost:{port}")
    w = World(tmp_path)
    w.port = port
    add_helper_slip(w)
    up = ups(w.laptop, w.shared, L, every="30").ready()
    page = Page(w.laptop, port)
    try:
        yield w, up, page, App(w, up, page)
    finally:
        page.stop()
        w.close_all()


def run_note(w, *args):
    return subprocess.run([sys.executable, "-m", "gatekeeper.research", "note", "--copy", str(w.laptop),
                           "--session", SESSION, *args], capture_output=True, text=True, cwd=folder_of(w),
                          env=ENV, timeout=120)


def test_the_draft_route_takes_based_on_and_it_previews_signs_and_links(live):
    w, up, page, a = live
    v1, choices = a.first_signed()
    out, code, err = hook(w, "SessionStart", "tell", extra={"source": "startup"})
    assert code == 0, err
    ids = []
    for n, title in enumerate(("Second thread", "First thread")):
        done = run_note(w, "--title", title, "--summary", "s", "--address", f"https://example.org/{n}",
                        "--supports", choices[0])
        assert done.returncode == 0, done.stderr
    wait_for(lambda: len(page.get("/api/research")[1]["notes"]) == 2, "both notes on /api/research")
    notes = page.get("/api/research")[1]["notes"]
    ids = [n["id"] for n in notes]
    assert all(n["added_by"]["kind"] == "helper" and n["links"][0]["stance"] == "supports" for n in notes)

    # without based_on: the statement has no such key, and is the statement it always was
    plain_id, plain = a.draft(replaces=v1, goes=[choices[0]], sentence="Keyboard row, not an app.", reason="no app", add=["Keyboard row"])
    st = changes.parse_statement(plain)
    assert "based_on" not in json.loads(plain) and changes.to_text(st) == plain and st.based_on == ()
    same_id, same = a.draft(replaces=v1, goes=[choices[0]], sentence="Keyboard row, not an app.", reason="no app", add=["Keyboard row"],
                            based_on=[])
    assert "based_on" not in json.loads(same)

    # with it: written sorted, previewed, signed, and the version has the links
    draft_id, text = a.draft(replaces=v1, goes=[choices[0]], sentence="Keyboard row, based on two threads.", reason="no app",
                             add=["Keyboard row"], based_on=sorted(ids, reverse=True))
    assert json.loads(text)["based_on"] == sorted(ids) and changes.parse_statement(text).based_on == tuple(sorted(ids))
    status, preview = page.post(f"/api/drafts/{draft_id}/preview")
    assert status == 200 and preview["ok"], preview
    a.signed(draft_id)
    wait_for(lambda: draft_id in a.change_ids(), "the signed change")
    got = rows(w, "MATCH (v:Version {id: $v})-[:BASED_ON]->(n:ResearchNote) RETURN n.id AS id ORDER BY id", v=draft_id)
    assert [r["id"] for r in got] == sorted(ids)
    cited = page.get(f"/api/changes/{draft_id}")[1]["based_on"]
    assert sorted(n["id"] for n in cited) == sorted(ids)
    assert all(n["cited_by"] and n["cited_by"][0]["version"] == draft_id
               for n in page.get("/api/research")[1]["notes"])
    # the research command and the API agree while `up` runs
    done = run_cli("research", str(w.laptop))
    assert done.returncode == 0 and f"cited by jonathan at " in done.stdout, done.stdout + done.stderr


@pytest.mark.parametrize("value,words", [
    ("a note", "based_on must be a list of text"), ([1], "based_on must be a list of text"),
    ({"x": 1}, "based_on must be a list of text"), ([["a"]], "based_on must be a list of text")])
def test_a_malformed_based_on_is_a_400_with_a_plain_reason(live, value, words):
    w, up, page, a = live
    v1, choices = a.first_signed()
    status, answer = page.post("/api/drafts", {"replaces": v1, "goes": [choices[0]], "sentence": "s", "reason": "r",
                                               "based_on": value})
    assert status == 400 and answer["ok"] is False and words in answer["reason"], answer
    assert not (w.laptop / "drafts" / "x").exists()


def test_a_based_on_that_is_not_a_note_or_names_one_twice_is_refused_before_a_passkey(live):
    w, up, page, a = live
    v1, choices = a.first_signed()
    body = {"replaces": v1, "goes": [choices[0]], "sentence": "s", "reason": "r"}
    status, answer = page.post("/api/drafts", {**body, "based_on": ["researchnote-laptop-nothing"]})
    assert status == 422 and "is not a research note" in answer["reason"], answer
    status, answer = page.post("/api/drafts", {**body, "based_on": [choices[1], choices[1]]})
    assert status == 422 and answer["ok"] is False, answer
    status, answer = page.post("/api/drafts", {**body, "based_on": [f"researchnote-laptop-{i}" for i in range(21)]})
    assert status == 422 and "1 to 20" in answer["reason"], answer


# ---- the side bar switch -----------------------------------------------------------------------

def test_the_switch_file_has_research_on_and_the_page_server_serves_it_read_only(tmp_path, monkeypatch):
    from gatekeeper import pageserver, switches
    assert json.loads(switches.FILE.read_text()) == {"research": True, "decided": True, "wake": True, "sayback_ask": False, "built": False, "questions": False, "talk": True, "product_lead": False, "demo_tests": True, "invite": True, "invite_talk": True, "carry_over": False, "room": False, "talk_answers": True, "github_keep": True, "overnight": True, "runner_next": True, "done_checks": True, "orchestrator_decides": True, "video": False, "join_paths": True, "team_calls": True, "laptop_slots": True, "work_list": True, "no_double_take": True, "judge_path": True, "notes_writer": True, "pins": True, "product_drawn": True, "fresh_helper": True, "part_reports": False, "pins_options": False, "product_live": False, "signin_lines": False}
    assert "/api/switches" in pageserver.ADDRESSES
    monkeypatch.delenv(switches.ENV, raising=False)
    assert pageserver.switches() == {"research": True, "decided": True, "wake": True, "sayback_ask": False, "built": False, "questions": False, "talk": True, "product_lead": False, "demo_tests": True, "invite": True, "invite_talk": True, "carry_over": False, "room": False, "talk_answers": True, "github_keep": True, "overnight": True, "runner_next": True, "done_checks": True, "orchestrator_decides": True, "video": False, "join_paths": True, "team_calls": True, "laptop_slots": True, "work_list": True, "no_double_take": True, "judge_path": True, "notes_writer": True, "pins": True, "product_drawn": True, "fresh_helper": True, "part_reports": False, "pins_options": False, "product_live": False, "signin_lines": False}
    monkeypatch.setenv(switches.ENV, "extra, other,")   # names turn on without editing the file
    assert pageserver.switches() == {"research": True, "extra": True, "decided": True, "wake": True, "sayback_ask": False, "built": False, "questions": False, "talk": True, "product_lead": False, "demo_tests": True, "invite": True, "invite_talk": True, "carry_over": False, "room": False, "talk_answers": True, "github_keep": True, "overnight": True, "runner_next": True, "done_checks": True, "orchestrator_decides": True, "video": False, "join_paths": True, "team_calls": True, "laptop_slots": True, "work_list": True, "no_double_take": True, "judge_path": True, "notes_writer": True, "pins": True, "product_drawn": True, "fresh_helper": True, "part_reports": False, "pins_options": False, "product_live": False, "signin_lines": False, "other": True}
    monkeypatch.setattr(switches, "FILE", tmp_path / "missing.json")   # no file: nothing on but the named
    assert pageserver.switches() == {"extra": True, "other": True}
    monkeypatch.delenv(switches.ENV)
    (tmp_path / "bad.json").write_text("[1]")
    monkeypatch.setattr(switches, "FILE", tmp_path / "bad.json")
    assert pageserver.switches() == {}


def test_get_api_switches_over_http(empty):
    page = Page(empty.laptop, free_port(), person=None)
    try:
        assert page.get("/api/switches") == (200, {"research": True, "decided": True, "wake": True, "sayback_ask": False, "built": False, "questions": False, "talk": True, "product_lead": False, "demo_tests": True, "invite": True, "invite_talk": True, "carry_over": False, "room": False, "talk_answers": True, "github_keep": True, "overnight": True, "runner_next": True, "done_checks": True, "orchestrator_decides": True, "video": False, "join_paths": True, "team_calls": True, "laptop_slots": True, "work_list": True, "no_double_take": True, "judge_path": True, "notes_writer": True, "pins": True, "product_drawn": True, "fresh_helper": True, "part_reports": False, "pins_options": False, "product_live": False, "signin_lines": False})
        assert page.post("/api/switches", {})[0] == 405
        assert page.get("/api/switches", host="evil.example")[0] == 403
    finally:
        page.stop()


def test_the_page_server_reads_the_copy_folders_run_file_as_everything_else_does(tmp_path, monkeypatch, wake_off):
    from gatekeeper import pageserver, switches
    monkeypatch.setenv(switches.ENV, "wake")
    assert switches.write_run(tmp_path)  # what `up` writes for its run
    monkeypatch.delenv(switches.ENV)
    assert pageserver.switches(tmp_path)["wake"] is True and pageserver.switches()["wake"] is False
