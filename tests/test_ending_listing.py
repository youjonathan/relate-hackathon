"""A person ends a confirmed listing (docs/listed-helpers.md, "Ending a listing"): the statement, who may end it,
what is recorded and as whom, how the counts follow it (Python, the JavaScript mirror, `./try`), the same name listed
again on one copy and on two, and a copy that does not know the new link.

Every passkey here is a software passkey (`passkeys.SoftwarePasskey`): the tests show the checks work, not that a
real passkey protects anyone."""

import json
import re
import shutil
from pathlib import Path

import pytest

import ending_session
import test_web_answers as wa
from gatekeeper import endings, event, kindsupgrade, trycmd
from gatekeeper import kinds as kinds_mod
from gatekeeper.copy import Copy
from gatekeeper.demo import DemoError
from gatekeeper.kinds import load as load_kinds
from gatekeeper.pagedata import PageData
from gatekeeper.store import same_snapshot
from test_changes import L, JONATHAN, ORIGIN, TEAM_FILE, build_statement, kinds_in, memory_only, second, snap
from test_listed_helpers import (AGENT, MATCHING, WORK, listed, listing, old_copy_of, old_kinds, open_both, sign,  # noqa: F401
                                 matthew_on_cloud, with_idea, world)
from gatekeeper import passkeys

V2, V3 = "version-laptop-v2", "version-laptop-v3"


def ending(agent=AGENT, person=JONATHAN, copy="laptop"):
    return event.build_ending(person, copy, agent)


def third(version=V3):
    return build_statement(JONATHAN, "laptop", version, "idea-laptop-i1", "You see your copies in one list.", "less to carry",
                           V2, ("choice-laptop-history", "choice-laptop-keyboardrow"), (), [])


def read(world, version=None):
    """PageData answers for the laptop copy once it is closed."""
    with PageData(world.laptop) as data:
        return {"helpers": data.helpers(), "change": data.change(version) if version else None,
                "graph": data.graph(version) if version else None}


def ended_flow(world):
    """Listing signed, version 2 signed after it; the laptop copy is returned open."""
    laptop = listed(world)
    assert world.submit(laptop, second()).outcome == "accepted"
    return laptop


# ---- the statement ---------------------------------------------------------------------------

def test_an_ending_builds_to_canonical_text_and_parses_back():
    text = ending()
    st = event.parse_ending(text)
    assert (st.person, st.copy, st.agent) == (JONATHAN, "laptop", AGENT) and st.what == "end-listing"
    assert event.build_ending(JONATHAN, "laptop", AGENT) == text == event.to_text(st)
    assert json.loads(text) == {"what": "end-listing", "person": JONATHAN, "copy": "laptop", "agent": AGENT}


def test_an_ending_with_an_extra_or_missing_key_or_a_bad_id_is_not_read():
    d = json.loads(ending())
    for bad in (dict(d, words="x"), {k: v for k, v in d.items() if k != "agent"}, dict(d, agent="Not An Id")):
        with pytest.raises(DemoError):
            event.parse(json.dumps(bad, sort_keys=True, separators=(",", ":")))


# ---- who may end it, and what is recorded ----------------------------------------------------

def test_the_person_who_listed_it_ends_it_and_only_the_ending_link_is_written_as_theirs(world):
    laptop = listed(world)
    before_items, before_links = {i["id"] for i in snap(laptop)["items"]}, {tuple(x) for x in snap(laptop)["links"]}
    out = sign(world, laptop, ending())
    assert out.outcome == "accepted", out
    after_items, after_links = {i["id"] for i in snap(laptop)["items"]}, {tuple(x) for x in snap(laptop)["links"]}
    assert after_items == before_items                                    # no item at all
    new = after_links - before_links
    assert len(new) == 1 and next(iter(new))[:2] == (AGENT, "ENDED_BY")       # one link, from the helper's item to the Person
    mine = laptop.own_records()[-1]
    assert mine["helper"] == JONATHAN and mine["action"]["action"] == "person_statement"   # the record is the person's own
    assert all(r["helper"] != "jonathan-opencode" and AGENT not in r["helper"] for r in laptop.own_records())
    assert kinds_in(laptop, "Heard") == kinds_in(laptop, "SaidBack") == []              # nothing says the helper heard or said anything
    assert not (Path(world.laptop) / "keys" / "jonathan-opencode").exists()


def test_anyone_else_is_refused_and_nothing_is_written(world):
    passkey = matthew_on_cloud(world)
    laptop, cloud = open_both(world)
    assert sign(world, laptop, listing()).outcome == "accepted"
    for rec in laptop.own_records():
        if rec["action"].get("action") == "person_statement":
            assert cloud.receive(rec).outcome == "received"
    before = snap(cloud)
    text = ending(person="matthew", copy="cloud")
    out = sign(world, cloud, text, person="matthew", assertion=passkey.assertion(text.encode(), ORIGIN),
               credential=passkeys.b64u_encode(passkey.credential_id))
    assert out.outcome in ("invalid", "refused") and "This listing was made by Jonathan, so only Jonathan can end it." in (out.reason + out.headline), out
    assert snap(cloud) == before
    assert sign(world, laptop, ending()).outcome == "accepted"      # the person who listed it can


def test_an_ending_is_refused_for_a_helper_that_is_not_listed_and_for_one_already_ended(world):
    laptop = with_idea(world)
    out = sign(world, laptop, ending())
    assert out.outcome in ("invalid", "refused") and "There is no listed helper with this name." in (out.reason + out.headline)
    assert sign(world, laptop, listing()).outcome == "accepted"
    assert sign(world, laptop, ending()).outcome == "accepted"
    again = sign(world, laptop, ending())
    assert again.outcome in ("invalid", "refused") and "This listing has already ended." in (again.reason + again.headline)


def test_a_signer_who_is_not_a_person_cannot_end_a_listing(world):
    laptop = listed(world)
    before = snap(laptop)
    text = ending(person=L)
    out = laptop.submit_person_statement(L, text, world.sign(text), world.credential())
    assert out.outcome == "refused" and out.headline == "a helper cannot sign the ending of a listing"
    assert snap(laptop) == before


# ---- the older copy ---------------------------------------------------------------------------

def test_the_new_link_is_an_added_only_upgrade(tmp_path):
    text = TEAM_FILE.read_text().replace('ENDED_BY      = [["Agent", "Person"]]\n', "").replace('  ["ENDED_BY", "Agent", "Person"],\n', "")
    path = tmp_path / "team-before-ending.toml"
    path.write_text(text)
    old, new = kinds_mod.load(path), load_kinds(TEAM_FILE)
    assert kindsupgrade.problems(old, new) == [] and kindsupgrade.additions(old, new)
    assert set(new.links) - set(old.links) == {"ENDED_BY"} and ("ENDED_BY", "Agent", "Person") in new.signed_links
    assert new.fields == old.fields and new.signed_kinds == old.signed_kinds


def test_a_copy_that_does_not_know_the_link_refuses_the_ending_with_a_refusal_and_goes_on(world, tmp_path):
    laptop = listed(world)
    assert sign(world, laptop, ending()).outcome == "accepted"
    text = TEAM_FILE.read_text().replace('ENDED_BY      = [["Agent", "Person"]]\n', "").replace('  ["ENDED_BY", "Agent", "Person"],\n', "")
    path = tmp_path / "team-before-ending.toml"
    path.write_text(text)
    from test_listed_helpers import _jonathan_slip
    from gatekeeper import keys
    from gatekeeper.copy import init_copy, install_slip
    root = init_copy(tmp_path / "older", "cloud", tmp_path / "owner.pub", path)
    copy = Copy.open(root)
    install_slip(copy, _jonathan_slip(world), keys.sign(world.owner, _jonathan_slip(world)))
    older = world.open(root)
    outcomes = [older.receive(rec) for rec in laptop.own_records()]
    assert [o.outcome for o in outcomes][-1] == "refused", outcomes[-1]
    assert "ENDED_BY" in (outcomes[-1].reason + outcomes[-1].headline)
    assert {WORK, AGENT} <= {i["id"] for i in snap(older)["items"]}               # the listing itself was taken
    assert kinds_in(older, "Refusal")                                            # one Refusal says why
    assert older.receive(laptop.own_records()[0]).outcome == "skipped"            # it still takes everything else
    older.close()
    with PageData(root) as data:
        assert data.helpers()["helpers"] and all(h["ended"] is None for h in data.helpers()["helpers"])


# ---- the same name again ---------------------------------------------------------------------

def test_after_the_ending_the_same_name_can_be_listed_again_and_before_it_cannot(world):
    laptop = listed(world)
    again = dict(agent="agent-laptop-listed0a1b2c3e", work="work-laptop-listed2")
    out = sign(world, laptop, listing(**again))
    assert out.outcome in ("invalid", "refused") and "a helper named jonathan-opencode is already here" in (out.reason + out.headline)
    assert sign(world, laptop, ending()).outcome == "accepted"
    assert sign(world, laptop, listing(**again)).outcome == "accepted"
    names = sorted(i["fields"]["name"] for i in snap(laptop)["items"] if "Agent" in i["labels"])
    assert names == ["jonathan-opencode", "jonathan-opencode"]
    # an ordinary helper session may take the name of an ended listing too (it could not take a live listing's)
    ordinary = {"action": "add_item", "kind": "Agent", "item_id": "agent-laptop-0123456789abcdef",
                "fields": {"name": "jonathan-opencode", "tool": "claude-code"}}
    assert laptop.submit(L, ordinary).outcome == "invalid"     # the new listing holds the name now


def test_two_copies_that_sync_the_ending_and_a_new_listing_of_the_name_agree(world):
    passkey = matthew_on_cloud(world)
    laptop, cloud = open_both(world)
    again = dict(agent="agent-laptop-listed0a1b2c3e", work="work-laptop-listed2")
    cloud_agent = "agent-cloud-listed0a1b2c3d"
    assert sign(world, laptop, listing()).outcome == "accepted"
    assert sign(world, laptop, ending()).outcome == "accepted"
    assert sign(world, laptop, listing(**again)).outcome == "accepted"
    # while apart, Matthew lists the same name on the cloud copy: it knows nothing of the others yet
    text = listing(agent=cloud_agent, work="work-cloud-listed1", copy="cloud", person="matthew")
    out = sign(world, cloud, text, person="matthew", assertion=passkey.assertion(text.encode(), ORIGIN),
               credential=passkeys.b64u_encode(passkey.credential_id))
    assert out.outcome == "accepted", out
    for a, b in ((laptop, cloud), (cloud, laptop)):
        for rec in a.own_records():
            if rec["action"].get("action") == "person_statement":
                assert b.receive(rec).outcome == "received", rec
    assert same_snapshot(memory_only(snap(laptop)), memory_only(snap(cloud)))
    ended = {tuple(x)[0] for x in snap(cloud)["links"] if x[1] == "ENDED_BY"}
    assert ended == {AGENT}
    laptop.close()
    cloud.close()
    for root in (world.laptop, world.cloud):
        with PageData(root) as data:
            rows = {h["id"]: h for h in data.helpers()["helpers"]}
        assert rows[AGENT]["ended"] is not None and rows[again["agent"]]["ended"] is None and rows[cloud_agent]["ended"] is None


# ---- the counts follow the change log, not the clock -----------------------------------------

def test_a_change_signed_after_the_ending_leaves_the_helper_out_and_an_earlier_one_keeps_it(world):
    laptop = ended_flow(world)
    laptop.close()
    with PageData(world.laptop) as data:               # version 2 is current, signed before the ending
        before = data.change(V2)
        assert [h["id"] for h in before["helpers"]] == [AGENT] and "; 1 cannot hear" in before["coverage"]
        assert before["counts"]["cannot_hear"] == 1
    laptop = world.open(world.laptop)
    assert sign(world, laptop, ending()).outcome == "accepted"
    with_v2 = laptop
    with_v2.close()
    with PageData(world.laptop) as data:               # the ending came after version 2: version 2 still says it
        still = data.change(V2)
        assert [h["id"] for h in still["helpers"]] == [AGENT] and still["counts"]["cannot_hear"] == 1
        assert "; 1 cannot hear" in still["coverage"]
        row = next(h for h in data.helpers()["helpers"] if h["id"] == AGENT)
        assert row["ended"]["by"] == JONATHAN and row["ended"]["out_of"] == []      # not out of the current version
        assert "; 1 cannot hear" in data.helpers()["coverage"]
    laptop = world.open(world.laptop)
    assert world.submit(laptop, third()).outcome == "accepted"
    laptop.close()
    with PageData(world.laptop) as data:
        after = data.change(V3)
        assert after["helpers"] == [] and after["counts"] == {"with_work": 0, "sorted": 0, "heard": 0, "cannot_hear": 0}
        assert "cannot hear" not in after["coverage"] and "0 of 0 helpers" in after["coverage"]
        graph = data.graph(V3)
        assert AGENT not in {i["id"] for i in graph["items"]} and not [e for e in graph["links"] if AGENT in (e["from"], e["to"])]
        assert WORK in {i["id"] for i in graph["items"]}                         # its task is still there, with no builder
        assert not [e for e in graph["links"] if e["link"] == "TOOK" and e["to"] == WORK]
        assert graph["paths"] == [] and "1 ended listing left out" in graph["coverage"]
        helpers = data.helpers()
        row = next(h for h in helpers["helpers"] if h["id"] == AGENT)
        assert row["ended"]["out_of"] == [V3] and "cannot hear" not in helpers["coverage"]
        assert "0 of 0 have heard " + V3 in helpers["coverage"]


def test_the_order_is_the_change_logs_not_the_clock(world):
    laptop = ended_flow(world)
    assert sign(world, laptop, ending()).outcome == "accepted"
    assert world.submit(laptop, third()).outcome == "accepted"
    recs = laptop.own_records()
    laptop.close()
    entries = [{"kind": "own", "n": i, "record": r} for i, r in enumerate(recs, 1)]
    by = {AGENT: JONATHAN}
    ended = endings.endings(entries, by)
    assert endings.out_of(entries, V3, ended) == {AGENT} and endings.out_of(entries, V2, ended) == frozenset()
    # the clock says the opposite: the ending's record dated after the change's, but it was seen by the change
    flipped = json.loads(json.dumps(entries))
    for e in flipped:
        if e["record"]["action"].get("action") == "person_statement" and "end-listing" in e["record"]["action"]["statement"]:
            e["record"]["at"] = "2099-01-01T00:00:00Z"
    ended = endings.endings(flipped, by)
    assert endings.out_of(flipped, V3, ended) == {AGENT} and endings.out_of(flipped, V2, ended) == frozenset()
    # a change that had not seen the ending keeps the helper in, whatever the clock says
    unseen = json.loads(json.dumps(entries))
    for e in unseen:
        if "change_of_mind" == e["record"]["action"].get("action") and V3 in e["record"]["action"]["statement"]:
            e["record"]["seen"], e["record"]["copy"], e["record"]["seq"] = {}, "elsewhere", 1
    assert endings.out_of(unseen, V3, endings.endings(unseen, by)) == frozenset()
    # a version the log does not hold, or an ending it does not hold, cannot be ordered: the helper stays in
    assert endings.out_of(entries, "version-nope", endings.endings(entries, by)) == frozenset()
    assert endings.out_of(entries, V3, endings.endings([e for e in entries if "end-listing" not in json.dumps(e)], by)) == frozenset()


def test_try_leaves_an_ended_helper_out_of_the_report_for_a_change_signed_after_it(world, monkeypatch, tmp_path):
    laptop = ended_flow(world)
    assert sign(world, laptop, ending()).outcome == "accepted"
    assert world.submit(laptop, third()).outcome == "accepted"
    laptop.close()
    import relate
    from gatekeeper import sorting
    conn = relate.connect(str(world.laptop / "graph"), read_only=True)
    try:
        lines = trycmd._answer(conn, False, [], None, input, world.laptop / "changes.jsonl")
    finally:
        conn.close()
    text = "\n".join(lines)
    assert "CANNOT HEAR" not in text and "jonathan-opencode" not in text.split("DEMO")[0]
    assert "0 of 0 helpers with work sorted" in text


def test_try_still_says_cannot_hear_for_the_change_signed_before_the_ending(world):
    laptop = ended_flow(world)
    assert sign(world, laptop, ending()).outcome == "accepted"
    laptop.close()
    import relate
    conn = relate.connect(str(world.laptop / "graph"), read_only=True)
    try:
        text = "\n".join(trycmd._answer(conn, False, [], None, input, world.laptop / "changes.jsonl"))
    finally:
        conn.close()
    assert "CANNOT HEAR version v2: 1 of 1 helpers\n  jonathan-opencode: It is listed, so All-Nighter cannot tell it about changes." in text


# ---- the JavaScript mirror ------------------------------------------------------------------------

@pytest.fixture(scope="module")
def session_with_ending(tmp_path_factory):
    folder = tmp_path_factory.mktemp("ending-session")
    return ending_session.build(folder / "work", folder / "example")


def _cut(src: Path, to: Path, at: str) -> Path:
    shutil.copytree(src, to)
    for f in (to / "records").glob("*.jsonl"):
        lines = f.read_text(encoding="utf-8").splitlines(keepends=True)
        f.write_text("".join(l for l in lines if json.loads(l)["at"] <= at), encoding="utf-8")
    return to


def _replay_of(folder: Path, tmp: Path) -> Path:
    from gatekeeper import webreplay
    path = tmp / "replay.json"
    path.write_text(webreplay.dumps(webreplay.record_session(folder, "jonathan")), encoding="utf-8")
    return path


@pytest.mark.parametrize("cut_at", [None, "2026-11-28T11:31:00Z"], ids=["after-version-3", "ending-without-version-3"])
def test_the_answers_in_javascript_equal_the_page_servers_with_an_ending(wa_home, session_with_ending, tmp_path, cut_at):
    folder = session_with_ending if cut_at is None else _cut(session_with_ending, tmp_path / "cut", cut_at)
    py = wa._python_answers(wa._play(folder, tmp_path / "root"))
    replay_path = _replay_of(folder, tmp_path)
    js = wa._node(replay_path, wa.QUERIES)
    replay = json.loads(replay_path.read_text(encoding="utf-8"))
    wa._same_but_wall_clock(js, py, replay)
    wa._compare(js, py)
    rows = {h["name"]: h for h in py["helpers"]["helpers"]}
    ended = rows["jonathan-opencode"]["ended"]
    assert ended["by"] == "jonathan" and ended["at"] == "2026-11-28T11:30:00Z"
    if cut_at is None:
        assert ended["out_of"] == [ending_session.V3]
        v3 = py["change"][ending_session.V3]
        assert [h["name"] for h in v3["helpers"]] == ["emma-claude", "emma-claude-2", "matthew-codex-1", "matthew-codex-2"]
        assert "cannot hear" not in v3["coverage"] and v3["counts"]["cannot_hear"] == 0
        assert "all 6 pieces of work labelled" in v3["coverage"]                    # the listed task is not counted for it
    else:
        assert ended["out_of"] == []
        v2 = py["change"]["version-jonathan-2"]
        assert "jonathan-opencode" in [h["name"] for h in v2["helpers"]] and "; 1 cannot hear" in v2["coverage"]
        assert "6 of 7 pieces of work labelled" in v2["coverage"]


@pytest.fixture(scope="module")
def wa_home(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("HOME", str(tmp_path_factory.mktemp("home")))
    mp.setenv("RELATE_NO_BROWSER", "1")
    mp.setenv("DO_NOT_TRACK", "1")
    yield
    mp.undo()


# ---- a draft is after every ending: the New change preview and `change-draft` leave the ended helper out ----

def test_the_new_change_preview_and_change_draft_leave_an_ended_listing_out(wa_home, tmp_path, capsys):
    from gatekeeper import cli
    from gatekeeper.gatekeeper import Gatekeeper
    folder = ending_session.build(tmp_path / "work", tmp_path / "example", version_3=False)   # the ending is the last thing in the log
    copy_dir = wa._play(folder, tmp_path / "root")
    version = "version-jonathan-2"
    with Gatekeeper.open(copy_dir) as gk:
        stays = gk._call(lambda: list(gk._store.top_choices(version)))
        draft = build_statement("jonathan", "jonathan-replay", "version-jonathan-replay-draft", "idea-jonathan-clipboardapp", "The keyboard row, not an app.", "no app",
                                version, stays, [], [])
        preview = gk.preview_change(draft)
    assert "jonathan-opencode" not in [a["name"] for a in preview["agents"]]
    assert preview["coverage"]["with_work"] == len(preview["agents"])
    code = cli.main(["change-draft", str(copy_dir), "--person", "jonathan", "--replaces", version,
                     "--sentence", "The keyboard row, not an app.", "--reason", "no app"])
    out = capsys.readouterr().out
    assert code == 0, out
    assert "preview, nothing saved" in out and "jonathan-opencode" not in out.split("preview, nothing saved")[1]
    # and the same preview before the ending (nothing left out) does name it: the check is not vacuous
    cut = _cut(folder, tmp_path / "cut", "2026-11-28T11:29:00Z")
    before = wa._play(cut, tmp_path / "root2")
    with Gatekeeper.open(before) as gk:
        stays = gk._call(lambda: list(gk._store.top_choices(version)))
        draft = build_statement("jonathan", "jonathan-replay", "version-jonathan-replay-draft", "idea-jonathan-clipboardapp", "The keyboard row, not an app.", "no app",
                                version, stays, [], [])
        assert "jonathan-opencode" in [a["name"] for a in gk.preview_change(draft)["agents"]]
