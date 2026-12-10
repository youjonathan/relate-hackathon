"""A person lists an AI helper whose program has no hooks (docs/listed-helpers.md): the statement, each
refusal, what a hook session may never write to a listed helper, how a listed helper is counted, a copy
whose kinds lack LISTED_BY, and the read part B shows ("listed by Jonathan").

Every passkey here is a software passkey (`passkeys.SoftwarePasskey`): the tests show the checks work,
not that a real passkey protects anyone."""

import json
import re
from pathlib import Path

import pytest

import test_screen_helpers as hp
from gatekeeper import actions, cli, demo, event, hooks, keys, kindsupgrade, passkeys, research, session
from gatekeeper import kinds as kinds_mod
from gatekeeper.copy import Copy, init_copy, install_slip
from gatekeeper.demo import DemoError
from gatekeeper.event import build_listing
from gatekeeper.kinds import load as load_kinds
from gatekeeper.pagedata import PageData
from gatekeeper.store import same_snapshot
from test_changes import C, L, JONATHAN, ORIGIN, TEAM_FILE, World, b64, first, kinds_in, memory_only, second, snap, store_helper_key
from test_research_notes import helper_slip_text
from test_screen_no_hooks import LEAD, LINE, helpers_spec, jonathan_row

LISTED_LINE = "It is listed, so All-Nighter cannot tell it about changes."   # a listed OpenCode helper: OpenCode has hooks
LISTED_LEAD = "4 of 5 AI helpers have heard it. 1 cannot hear: All-Nighter cannot tell 1 listed helper about changes."

AGENT, WORK = "agent-laptop-listed0a1b2c3d", "work-laptop-listed1"
CAL, SIGNIN, MATCHING = "choice-laptop-backgroundsaver", "choice-laptop-accountsignin", "choice-laptop-history"
ROOT = Path(__file__).resolve().parent.parent


def listing(agent=AGENT, name="jonathan-opencode", program="opencode", work=WORK, title="Laptop link",
            part=MATCHING, person=JONATHAN, copy="laptop"):
    return build_listing(person, copy, agent, name, program, work, title, part)


def sign(world, gk, text, **kw):
    return gk.submit_person_statement(kw.get("person", JONATHAN), text, kw.get("assertion", world.sign(text)),
                                      kw.get("credential", world.credential()))


@pytest.fixture
def world(tmp_path):
    """Laptop and cloud; the helpers hold the hooks' lines and the research lines."""
    w = World(tmp_path)
    for root, name, copy in ((w.laptop, L, "laptop"), (w.cloud, C, "cloud")):
        data = helper_slip_text(name, copy, w.helper_keys[name][1], hooks.SLIP_LINES + research.SLIP_LINES)
        install_slip(Copy.open(root), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


def with_idea(world):
    laptop = world.open(world.laptop)
    assert world.submit(laptop, first()).outcome == "accepted"
    return laptop


def listed(world):
    laptop = with_idea(world)
    out = sign(world, laptop, listing())
    assert out.outcome == "accepted", out
    return laptop


def ids(gk):
    s = snap(gk)
    return {i["id"] for i in s["items"]}, {tuple(x) for x in s["links"]}


# ---- the statement ---------------------------------------------------------------------------

def test_a_listing_builds_to_canonical_text_and_parses_back():
    text = listing()
    assert passkeys.is_canonical(text.encode())
    assert json.loads(text) == {"what": "list-helper", "person": JONATHAN, "copy": "laptop", "agent": AGENT,
                                "name": "jonathan-opencode", "program": "opencode", "work": WORK,
                                "title": "Laptop link", "part": MATCHING}
    st = demo.parse_statement(text)
    assert isinstance(st, event.ListingStatement) and event.to_text(st) == text
    assert demo.what_of(st) == "list-helper" and st.item_id == AGENT and st.touches is None


@pytest.mark.parametrize("over", [{"name": "Jonathan Opencode"}, {"name": "jonathan opencode"}, {"name": ""},
                                  {"name": "x" * 41}, {"program": "Open Code"}, {"program": ""},
                                  {"title": ""}, {"title": "a\nb"}, {"work": AGENT}, {"part": WORK}])
def test_a_listing_that_is_not_well_formed_is_not_built(over):
    with pytest.raises(DemoError):
        listing(**over)


def test_a_listing_with_an_extra_or_missing_key_is_not_read():
    d = json.loads(listing())
    for bad in ({**d, "more": "x"}, {k: v for k, v in d.items() if k != "title"}):
        with pytest.raises(DemoError):
            demo.parse_statement(json.dumps(bad, sort_keys=True, separators=(",", ":")))


# ---- what it writes --------------------------------------------------------------------------

def test_signing_a_listing_writes_exactly_the_four_things(world):
    laptop = with_idea(world)
    items_before, links_before = ids(laptop)
    out = sign(world, laptop, listing())
    assert out.outcome == "accepted", out
    items_after, links_after = ids(laptop)
    assert items_after - items_before == {AGENT, WORK}  # the Jonathan Person is already there
    assert links_after - links_before == {(AGENT, "TOOK", WORK), (WORK, "SERVES", MATCHING),
                                          (AGENT, "LISTED_BY", "person-" + _person_hash())}
    agent = next(i for i in snap(laptop)["items"] if i["id"] == AGENT)
    assert agent["fields"]["name"] == "jonathan-opencode" and agent["fields"]["tool"] == "opencode"
    work = next(i for i in snap(laptop)["items"] if i["id"] == WORK)
    assert work["fields"]["title"] == "Laptop link"
    # nothing came from the listed helper: no Heard, SaidBack, note, key or other Work
    assert kinds_in(laptop, "Heard") == kinds_in(laptop, "SaidBack") == kinds_in(laptop, "ResearchNote") == []
    assert kinds_in(laptop, "Work") == [WORK]
    assert not (Path(world.laptop) / "keys" / "jonathan-opencode").exists()


def _person_hash():
    import hashlib
    return hashlib.sha256(JONATHAN.encode()).hexdigest()[:16]


def test_the_listed_id_has_a_form_a_hook_session_cannot_make(world):
    for session_id in ("abc", "0f8c1d2e-aaaa-bbbb", "listed", ""):
        mine = hooks.agent_item_id("laptop", session_id)
        assert re.fullmatch(r"agent-laptop-[0-9a-f]{16}", mine) and "listed" not in mine
    assert event.new_agent_id("laptop").split("-", 2)[2].startswith("listed")
    with pytest.raises(DemoError, match="a form no hook session can make"):
        from gatekeeper import event as ev
        st = ev.parse_listing(listing(agent="agent-laptop-abcdef0123456789"))
        ev._check_listing(st, ev.EventFacts({st.agent: None, st.work: None, st.part: "Choice"},
                                            live_parts=frozenset({MATCHING})), "laptop")


# ---- each refusal writes nothing ------------------------------------------------------------

def refused(world, text, message, **kw):
    laptop = with_idea(world)
    before = snap(laptop)
    out = sign(world, laptop, text, **kw)
    assert out.outcome in ("invalid", "refused"), out
    assert message in out.reason or message in out.headline, (out.headline, out.reason)
    assert snap(laptop) == before
    return out


def test_claude_code_is_refused_with_the_line_to_set_up_hooks(world):
    refused(world, listing(program="claude-code"),
            "Claude Code has hooks, so a person cannot list a Claude Code helper: set up hooks for it "
            "instead (./start and ./join install them) and it hears for itself")


def test_codex_is_refused_with_the_line_to_set_up_hooks(world):
    refused(world, listing(program="codex"),
            "Codex has hooks, so a person cannot list a Codex helper: set up hooks for it instead "
            "(./start and ./join install them) and it hears for itself")


def test_the_research_crews_program_is_refused(world):
    refused(world, listing(program="crew"), "the research crew's helpers")


def test_a_name_any_agent_holds_is_refused(world):
    laptop = with_idea(world)
    out = laptop.submit(L, {"action": "add_item", "kind": "Agent", "item_id": "agent-laptop-0123456789abcdef",
                            "fields": {"name": "jonathan-opencode", "tool": "claude-code"}})
    assert out.outcome == "accepted", out
    before = snap(laptop)
    out = sign(world, laptop, listing())
    assert out.outcome == "invalid" and "a helper named jonathan-opencode is already here" in out.reason
    assert snap(laptop) == before
    # the refused listing left nothing behind: the copy holds the other Agent and none of the listing's
    held = ids(laptop)[0]
    assert "agent-laptop-0123456789abcdef" in held and AGENT not in held and WORK not in held


def test_a_listed_name_is_taken_for_a_second_listing(world):
    laptop = listed(world)
    before = snap(laptop)
    out = sign(world, laptop, listing(agent="agent-laptop-listed99999999", work="work-laptop-listed2"))
    assert out.outcome == "invalid" and "a helper named jonathan-opencode is already here" in out.reason
    assert snap(laptop) == before


def test_a_part_not_in_the_current_version_is_refused(world):
    laptop = with_idea(world)
    assert world.submit(laptop, second()).outcome == "accepted"  # drops the background saver and the sign-in
    before = snap(laptop)
    for part, why in ((CAL, f"part {CAL} is not in the current version"),
                      ("choice-laptop-nothere", "there is no part choice-laptop-nothere here")):
        out = sign(world, laptop, listing(part=part))
        assert out.outcome == "invalid" and why in out.reason, out
        assert snap(laptop) == before
    assert sign(world, laptop, listing(part="choice-laptop-keyboardrow")).outcome == "accepted"


def test_a_signer_who_is_not_a_person_is_refused(world):
    laptop = with_idea(world)
    before = snap(laptop)
    text = listing(person=L)
    out = laptop.submit_person_statement(L, text, world.sign(text), world.credential())
    assert out.outcome == "refused" and out.headline == "a helper cannot sign a listing"
    assert snap(laptop) == before


def test_a_listing_is_for_this_copy_and_for_its_signer(world):
    refused(world, listing(copy="cloud"), "the statement is for copy cloud, but the record is from laptop")


# ---- a hook session never writes to a listed Agent ---------------------------------------------

def test_no_helper_can_make_an_agent_with_a_listed_id(world):
    laptop = with_idea(world)
    before = snap(laptop)
    out = laptop.submit(L, {"action": "add_item", "kind": "Agent", "item_id": "agent-laptop-listedffff",
                            "fields": {"name": "x y", "tool": "claude-code"}})
    assert out.outcome == "invalid" and "only a person's signed listing makes one" in out.reason
    assert snap(laptop) == before


def test_a_hook_session_name_is_never_a_listed_name():
    for folder, session_id in (("relate", "abcd1234efgh"), ("", "abcd1234efgh"), ("   ", "abcd1234"), ("x", "")):
        name = hooks.agent_name(f"{folder} {session_id[:8]}")
        assert " " in name and event.LISTED_NAME.fullmatch(name) is None
    assert hooks.agent_name("relate abcd1234") == "relate abcd1234"
    assert hooks.agent_name("abcd1234") == "session abcd1234"   # a name that would be one word


def test_a_listed_name_is_one_word():
    for name in ("jonathan-opencode", "a", "x" * 40, "agent7"):
        assert event.LISTED_NAME.fullmatch(name)
    for name in ("relate abcd1234", "Jonathan", "-x", "x" * 41, ""):
        assert event.LISTED_NAME.fullmatch(name) is None


# ---- nothing is recorded as coming from a listed helper --------------------------------------

def helper_steps(laptop):
    """The four links a helper's own steps write for an Agent, each to an item that exists ."""
    for kind, item, fields in (("Heard", "heard-laptop-h1", {}), ("SaidBack", "saidback-laptop-s1", {"line": "ok"}),
                               ("Work", "work-laptop-w9", {"title": "other"}),
                               ("ResearchNote", "researchnote-laptop-n1",
                                {"title": "t", "summary": "s", "address": "https://example.org", "sha256": "",
                                 "read": "2026-12-05"})):
        assert laptop.submit(L, {"action": "add_item", "kind": kind, "item_id": item,
                                 "fields": fields}).outcome == "accepted", kind
    return [("HEARD", "heard-laptop-h1"), ("SAID", "saidback-laptop-s1"), ("NOTED", "researchnote-laptop-n1"),
            ("TOOK", "work-laptop-w9")]


def test_no_hook_and_no_slip_can_add_a_heard_a_saidback_a_note_or_a_work_for_a_listed_agent(world):
    laptop = listed(world)
    steps = helper_steps(laptop)
    # the same four links from an ordinary Agent are taken (the slip does allow them)
    assert laptop.submit(L, {"action": "add_item", "kind": "Agent", "item_id": "agent-laptop-0123456789abcdef",
                             "fields": {"name": "relate abcd1234", "tool": "claude-code"}}).outcome == "accepted"
    for link, target in steps:
        assert laptop.submit(L, {"action": "add_link", "link": link, "from_id": "agent-laptop-0123456789abcdef",
                                 "to_id": target}).outcome == "accepted", link
    for link, target in steps:
        before = snap(laptop)
        out = laptop.submit(L, {"action": "add_link", "link": link, "from_id": AGENT, "to_id": target})
        assert out.outcome == "invalid", (link, out)
        assert "a helper a person listed" in out.reason and "cannot hear" in out.reason
        assert snap(laptop) == before
    mine = [tuple(x) for x in snap(laptop)["links"] if x[0] == AGENT]
    assert sorted(mine) == sorted([(AGENT, "TOOK", WORK), (AGENT, "LISTED_BY", "person-" + _person_hash())])


def test_the_refusal_holds_on_a_copy_a_listed_helpers_record_arrives_on(world):
    laptop = listed(world)
    cloud = world.open(world.cloud)
    for rec in laptop.own_records():
        assert cloud.receive(rec).outcome == "received"
    assert same_snapshot(memory_only(snap(laptop)), memory_only(snap(cloud)))
    out = cloud.submit(C, {"action": "add_item", "kind": "Heard", "item_id": "heard-cloud-h1", "fields": {}})
    assert out.outcome == "accepted"
    out = cloud.submit(C, {"action": "add_link", "link": "HEARD", "from_id": AGENT, "to_id": "heard-cloud-h1"})
    assert out.outcome == "invalid" and "a helper a person listed" in out.reason


# ---- a listed helper cannot hear: it is never waiting ----------------------------------------

def test_hooked_programs_are_one_list_in_python_and_the_screens_copy_agrees():
    js = (ROOT / "src" / "gatekeeper" / "app" / "app.js").read_text(encoding="utf-8")
    mirrored = re.search(r"var HOOKED_PROGRAMS = \[([^\]]*)\]", js).group(1)
    assert tuple(re.findall(r"'([^']+)'", mirrored)) == hooks.PROGRAMS
    answers_js = (ROOT / "web" / "answers" / "pagedata.js").read_text(encoding="utf-8")
    web = re.search(r"var HOOK_PROGRAMS = \[([^\]]*)\]", answers_js).group(1)
    assert tuple(re.findall(r"'([^']+)'", web)) == hooks.PROGRAMS


def test_a_listed_helper_reads_as_cannot_hear_and_never_as_waiting(world, monkeypatch):
    laptop = listed(world)
    laptop.close()
    with PageData(world.laptop) as data:
        row = next(h for h in data.helpers()["helpers"] if h["id"] == AGENT)
    assert row["tool"] == "opencode" and row["tool"] in hooks.PROGRAMS  # listed, so it cannot hear whatever its program
    s = helpers_spec(monkeypatch, tool=row["tool"])
    for h in s["answers"]["/api/helpers"]["helpers"]:
        if h["id"] == "agent-jonathan-opencode":   # the row `jonathan_row` reads: the saved example's helper, given the real read's listing
            h["listed_by"] = row["listed_by"]
    out = hp.go(s)
    assert LISTED_LINE in re.sub(r"\s+", " ", jonathan_row(out)) and LISTED_LEAD in hp.text(out["screen"])
    assert "Waiting for its next step" not in out["screen"] and "pill attn" not in out["screen"]


# ---- a copy whose kinds lack LISTED_BY ----------------------------------------------------------

def old_kinds(tmp_path) -> Path:
    text = TEAM_FILE.read_text()
    text = text.replace('LISTED_BY     = [["Agent", "Person"]]\n', "")
    text = text.replace('  ["LISTED_BY", "Agent", "Person"],\n', "")
    path = tmp_path / "team-before-listing.toml"
    path.write_text(text)
    kinds_mod.load(path)
    return path


def test_the_new_kinds_are_an_added_only_upgrade(tmp_path):
    old, new = kinds_mod.load(old_kinds(tmp_path)), load_kinds(TEAM_FILE)
    assert kindsupgrade.problems(old, new) == []
    assert kindsupgrade.additions(old, new) and kindsupgrade.problems(new, old) != []
    assert set(new.links) - set(old.links) == {"LISTED_BY"}
    assert new.links["LISTED_BY"] == {("Agent", "Person")}
    assert ("LISTED_BY", "Agent", "Person") in new.signed_links
    assert new.signed_kinds == old.signed_kinds and new.fields == old.fields


def old_copy_of(world, tmp_path):
    root = init_copy(tmp_path / "old", "cloud", tmp_path / "owner.pub", old_kinds(tmp_path))
    copy = Copy.open(root)
    for data in (_jonathan_slip(world),):
        install_slip(copy, data, keys.sign(world.owner, data))
    return world.open(root)


def _jonathan_slip(world):
    return (f'helper = "{JONATHAN}"\nversion = 1\nkey = "{b64(world.carrier.public_key())}"\ncopy = "laptop"\n'
            f'passkey = "{passkeys.b64u_encode(world.passkey.public_key_spki_der)}"\n'
            f'credential = "{passkeys.b64u_encode(world.passkey.credential_id)}"\n'
            f'origin = "{ORIGIN}"\nallow = ["add Choice (text, title)"]\n').encode()


def test_a_copy_without_listed_by_takes_the_record_as_an_unknown_link_and_does_not_crash(world, tmp_path):
    laptop = listed(world)
    older = old_copy_of(world, tmp_path)
    outcomes = [older.receive(rec) for rec in laptop.own_records()]
    print([(o.outcome, o.headline, o.reason) for o in outcomes])
    assert outcomes[0].outcome == "received"            # the first version is plain
    assert outcomes[1].outcome == "refused", outcomes[1]
    items_there = {i["id"] for i in snap(older)["items"]}
    assert AGENT not in items_there and WORK not in items_there   # nothing of the listing is shown
    assert kinds_in(older, "Refusal")                              # one Refusal says why, in the graph
    # the copy still takes what comes after
    assert older.receive(laptop.own_records()[0]).outcome == "skipped"


def test_a_copy_without_listed_by_reads_no_listing(world, tmp_path):
    older = old_copy_of(world, tmp_path)
    root = older.copy.root
    older.close()
    with PageData(root) as data:
        assert data._listed() == {}
        assert all(h["listed_by"] is None for h in data.helpers()["helpers"])


# ---- the read part B shows ---------------------------------------------------------------------

def test_the_helpers_read_says_who_listed_each_helper(world):
    laptop = listed(world)
    assert laptop.submit(L, {"action": "add_item", "kind": "Agent", "item_id": "agent-laptop-0123456789abcdef",
                             "fields": {"name": "relate abcd1234", "tool": "claude-code"}}).outcome == "accepted"
    laptop.close()
    with PageData(world.laptop) as data:
        rows = {h["id"]: h for h in data.helpers()["helpers"]}
    assert rows[AGENT]["listed_by"] == JONATHAN and rows[AGENT]["name"] == "jonathan-opencode"
    assert rows["agent-laptop-0123456789abcdef"]["listed_by"] is None
    assert [w["title"] for w in rows[AGENT]["works"]] == ["Laptop link"]


def test_the_web_copy_of_the_read_has_the_same_field():
    js = (ROOT / "web" / "answers" / "pagedata.js").read_text(encoding="utf-8")
    assert "listed_by: listed.has(a.id)" in js and "LISTED_BY" in js
    queries = json.loads((ROOT / "web" / "queries.json").read_text(encoding="utf-8"))
    assert "LISTED_BY" in queries["pagedata"]["LISTED"]


# ---- the command ------------------------------------------------------------------------------

def test_the_command_checks_the_listing_and_writes_an_unsigned_draft(world, capsys):
    laptop = with_idea(world)
    laptop.close()
    base = ["list-helper", str(world.laptop), "--person", JONATHAN, "--name", "jonathan-opencode",
            "--program", "opencode", "--task", "Laptop link", "--part", MATCHING]
    assert cli.main(base) == 0
    said = capsys.readouterr().out
    drafts = list((Path(world.laptop) / "drafts").glob("agent-laptop-listed*.json"))
    assert len(drafts) == 1
    text = json.loads(drafts[0].read_text())["statement"]
    assert text in said and event.parse_listing(text).name == "jonathan-opencode"
    assert cli.main(base[:6] + ["--program", "codex"] + base[8:]) == 1
    assert "Codex has hooks" in capsys.readouterr().err
    assert cli.main(base[:-1] + ["choice-laptop-nope"]) == 1
    assert "there is no part choice-laptop-nope here" in capsys.readouterr().err
    assert len(list((Path(world.laptop) / "drafts").glob("*.json"))) == 1


# ---- a listed helper has a laptop and an owner, and counts as one that cannot hear ----------------------

def real_row(world):
    with PageData(world.laptop) as data:
        return next(h for h in data.helpers()["helpers"] if h["id"] == AGENT)


def test_the_real_read_gives_a_listed_helper_the_laptop_its_listing_names_and_its_lister_as_owner(world):
    laptop = listed(world)
    laptop.close()
    row = real_row(world)
    assert row["laptop"] == "laptop" and row["person"] == row["listed_by"] == JONATHAN


def test_cannot_hear_is_one_rule_listed_or_a_program_without_hooks():
    from gatekeeper import pagedata
    assert pagedata.cannot_hear("aider", False) and pagedata.cannot_hear("aider", True)
    assert pagedata.cannot_hear("opencode", True) and not pagedata.cannot_hear("opencode", False)  # OpenCode has hooks: only the listing keeps it from hearing
    assert pagedata.cannot_hear("claude-code", True) and not pagedata.cannot_hear("claude-code", False)
    assert not pagedata.cannot_hear(None, False)


def test_an_unlisted_helper_of_a_program_with_no_hooks_that_has_heard_counts_as_heard_everywhere(world):
    """Only raw helper writes can make it (the hooks cover three programs): an Agent of tool aider with a Heard record."""
    import relate
    from gatekeeper import sorting, trycmd
    laptop = with_idea(world)
    ag, wk, hd, v1 = "agent-laptop-aider0000000001", "work-laptop-aider1", "heard-laptop-aider1", "version-laptop-v1"
    steps = [("add_item", {"kind": "Agent", "item_id": ag, "fields": {"name": "aider-1", "tool": "aider"}}),
             ("add_item", {"kind": "Work", "item_id": wk, "fields": {"title": "History"}}),
             ("add_item", {"kind": "Heard", "item_id": hd, "fields": {}}),
             ("add_link", {"link": "SERVES", "from_id": wk, "to_id": MATCHING}),
             ("add_link", {"link": "TOOK", "from_id": ag, "to_id": wk}),
             ("add_link", {"link": "OF", "from_id": hd, "to_id": v1}),
             ("add_link", {"link": "HEARD", "from_id": ag, "to_id": hd})]
    for action, body in steps:
        assert laptop.submit(L, dict(body, action=action)).outcome == "accepted", (action, body)
    laptop.close()
    with PageData(world.laptop) as data:
        change, helpers = data.change(v1), data.helpers()
    row = next(h for h in change["helpers"] if h["id"] == ag)
    assert row["heard"] and change["counts"]["cannot_hear"] == 0
    assert "1 of 1 have heard" in change["coverage"] and "cannot hear" not in change["coverage"]
    assert "cannot hear" not in helpers["coverage"] and "1 of 1 have heard" in helpers["coverage"]
    conn = relate.connect(str(Path(world.laptop) / "graph"), read_only=True)
    try:
        text = "\n".join(trycmd.report(sorting.sort_version(conn, v1), [], trycmd._listed_ids(conn)))
    finally:
        conn.close()
    assert "NOT HEARD" in text and "CANNOT HEAR" not in text and "cannot hear" not in text
    assert "1 of 1 have heard" in text


def test_the_screens_show_the_real_reads_listed_helper_under_its_laptop_and_in_mine(world, monkeypatch):
    laptop = listed(world)
    laptop.close()
    row = real_row(world)
    s = helpers_spec(monkeypatch)
    for h in s["answers"]["/api/helpers"]["helpers"]:
        if h["id"] == "agent-jonathan-opencode":   # the real read's values, not hand-set ones
            for key in ("tool", "person", "laptop", "listed_by"):
                h[key] = row[key]
    s["answers"]["/api/copies"].update({"copy": "laptop", "person": JONATHAN})
    out = hp.go(s)
    t = re.sub(r"\s+", " ", jonathan_row(out))
    assert "Listed by Jonathan" in t and "yours" in t
    assert any(g.startswith("laptop 1") for g in hp.groups(out["screen"]))
    s["hash"] = "#/helpers/agent-jonathan-opencode"
    assert "OpenCode, on laptop" in hp.text(hp.panel(hp.go(s)))


def test_a_listed_helper_whose_program_has_hooks_still_cannot_hear(monkeypatch):
    s = helpers_spec(monkeypatch, tool="claude-code")
    for h in s["answers"]["/api/helpers"]["helpers"]:
        if h["id"] == "agent-jonathan-opencode":
            h["listed_by"] = "Jonathan"
    out = hp.go(s)
    t = re.sub(r"\s+", " ", jonathan_row(out))
    assert "Cannot hear" in t and "Waiting for its next step" not in out["screen"]
    assert "It is listed, so All-Nighter cannot tell it about changes." in t and "has no hooks for" not in out["screen"]
    assert "1 cannot hear: All-Nighter cannot tell 1 listed helper about changes." in hp.text(out["screen"])
    late = hp.go(dict(s, now="2026-11-28T13:02:00Z"))
    assert "pill attn" not in late["screen"]


# ---- the same name on two copies; a helper never takes a listed name ---------------------------

def open_both(world):
    laptop = with_idea(world)
    store_helper_key(Copy.open(world.cloud), JONATHAN, world.carrier)   # Jonathan signs on both laptops
    cloud = world.open(world.cloud)
    for rec in laptop.own_records():
        assert cloud.receive(rec).outcome == "received"
    return laptop, cloud


def matthew_on_cloud(world):
    """Matthew is a person on the cloud copy, with a passkey of his own; both copies hold his slip."""
    passkey, carrier = passkeys.SoftwarePasskey(), keys.generate_keypair()[0]
    data = (f'helper = "matthew"\nversion = 1\nkey = "{keys.public_key_b64(carrier.public_key())}"\ncopy = "cloud"\n'
            f'passkey = "{passkeys.b64u_encode(passkey.public_key_spki_der)}"\n'
            f'credential = "{passkeys.b64u_encode(passkey.credential_id)}"\n'
            f'origin = "{ORIGIN}"\nallow = ["add Choice (text, title)"]\n').encode()
    for root in (world.laptop, world.cloud):
        install_slip(Copy.open(root), data, keys.sign(world.owner, data))
    store_helper_key(Copy.open(world.cloud), "matthew", carrier)
    return passkey


def test_two_copies_that_list_one_name_both_keep_both_and_agree(world):
    passkey = matthew_on_cloud(world)
    laptop, cloud = open_both(world)
    cloud_agent = "agent-cloud-listed0a1b2c3d"
    assert sign(world, laptop, listing()).outcome == "accepted"
    text = listing(agent=cloud_agent, work="work-cloud-listed1", copy="cloud", person="matthew")
    out = sign(world, cloud, text, person="matthew", assertion=passkey.assertion(text.encode(), ORIGIN),
               credential=passkeys.b64u_encode(passkey.credential_id))
    assert out.outcome == "accepted", out      # the cloud does not hold the laptop's listing yet
    for a, b in ((laptop, cloud), (cloud, laptop)):
        for rec in a.own_records():
            if rec["action"].get("action") == "person_statement":
                assert b.receive(rec).outcome == "received", rec
    assert same_snapshot(memory_only(snap(laptop)), memory_only(snap(cloud)))
    assert {AGENT, cloud_agent} <= ids(laptop)[0] and {AGENT, cloud_agent} <= ids(cloud)[0]
    laptop.close()
    cloud.close()
    for root in (world.laptop, world.cloud):
        with PageData(root) as data:
            names = sorted((h["name"], h["laptop"]) for h in data.helpers()["helpers"] if h["listed_by"])
        assert names == [("jonathan-opencode", "cloud"), ("jonathan-opencode", "laptop")]


def test_two_copies_that_add_one_agent_name_both_keep_both(world):
    laptop, cloud = open_both(world)
    for gk, who, copy in ((laptop, L, "laptop"), (cloud, C, "cloud")):
        out = gk.submit(who, {"action": "add_item", "kind": "Agent", "item_id": f"agent-{copy}-0123456789abcdef",
                              "fields": {"name": "relate abcd1234", "tool": "claude-code"}})
        assert out.outcome == "accepted", out
    for a, b in ((laptop, cloud), (cloud, laptop)):
        for rec in a.own_records():
            if rec["action"].get("item_id", "").startswith("agent-"):
                assert b.receive(rec).outcome == "received", rec
    assert same_snapshot(memory_only(snap(laptop)), memory_only(snap(cloud)))


def test_an_ordinary_agent_cannot_take_a_listed_name_but_two_hook_sessions_may_share_one(world):
    laptop = listed(world)
    before = snap(laptop)
    out = laptop.submit(L, {"action": "add_item", "kind": "Agent", "item_id": "agent-laptop-0123456789abcdef",
                            "fields": {"name": "jonathan-opencode", "tool": "claude-code"}})
    assert out.outcome == "invalid" and "already here" in out.reason
    assert snap(laptop) == before
    ok = {"action": "add_item", "kind": "Agent", "item_id": "agent-laptop-0123456789abcdef",
          "fields": {"name": "relate abcd1234", "tool": "claude-code"}}
    assert laptop.submit(L, ok).outcome == "accepted"
    # two hook sessions of one folder may share a name (a second registration of a session): told apart by id
    assert laptop.submit(L, dict(ok, item_id="agent-laptop-fedcba9876543210")).outcome == "accepted"


# ---- every link a helper writes from a listed Agent or its Work is refused -------------------------

@pytest.fixture
def barred_steps(world):
    """The three links the review got accepted from a raw helper request, each with its target in place."""
    laptop = listed(world)
    kinds = Copy.open(world.laptop).kinds
    file_id = actions.named_item_id("File", {"path": "a.txt"}, kinds)
    assert laptop.submit(L, {"action": "add_if_absent", "kind": "File", "fields": {"path": "a.txt"}}).outcome == "accepted"
    person = next(x[2] for x in snap(laptop)["links"] if x[0] == AGENT and x[1] == "LISTED_BY")
    return laptop, [("WORKS_FOR", AGENT, person), ("CHANGED", WORK, file_id), ("SERVES", WORK, CAL)]


IDS = ["WORKS_FOR from the agent", "CHANGED from its task", "SERVES from its task"]


@pytest.mark.parametrize("which", [0, 1, 2], ids=IDS)
def test_no_helper_writes_a_link_from_a_listed_agent_or_its_work(barred_steps, which):
    laptop, steps = barred_steps
    link, frm, to = steps[which]
    before = snap(laptop)
    out = laptop.submit(L, {"action": "add_link", "link": link, "from_id": frm, "to_id": to})
    assert out.outcome == "invalid" and "a helper a person listed" in out.reason, out
    assert snap(laptop) == before


@pytest.mark.parametrize("which", [0, 1, 2], ids=IDS)
def test_the_same_links_are_refused_when_they_arrive_from_another_copy(world, barred_steps, which, monkeypatch):
    from gatekeeper.store import Store
    laptop, steps = barred_steps
    link, frm, to = steps[which]
    data = helper_slip_text(L, "laptop", world.helper_keys[L][1], hooks.SLIP_LINES + research.SLIP_LINES)   # the laptop helper's slip, on the cloud too
    install_slip(Copy.open(world.cloud), data, keys.sign(world.owner, data))
    cloud = world.open(world.cloud)
    for rec in laptop.own_records():
        assert cloud.receive(rec).outcome == "received"
    with monkeypatch.context() as m:   # a copy that does not refuse it, as a raw or older copy would not
        m.setattr(Store, "_refuse_for_listed", lambda self, action, local=False: None)
        assert laptop.submit(L, {"action": "add_link", "link": link, "from_id": frm, "to_id": to}).outcome == "accepted"
    rec = [r for r in laptop.own_records() if r["action"].get("link") == link and r["action"].get("from_id") == frm][-1]
    out = cloud.receive(rec)
    assert out.outcome != "received" and "a helper a person listed" in out.reason, out
    assert (frm, link, to) not in {tuple(x) for x in snap(cloud)["links"]}
