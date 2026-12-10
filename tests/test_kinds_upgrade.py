"""A kinds upgrade (docs/kinds.md, "Taking a newer kinds file"): a copy made with older kinds takes a
newer file that only adds, by an owner-signed record in its change log that every other copy
re-checks. The passkeys are software passkeys (`passkeys.SoftwarePasskey`): they show the checks work,
not that a real passkey protects anyone."""

import json
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from gatekeeper import cli, hooks, keys, kinds as kinds_mod, kindsupgrade, passkeys, permissions, session, slips, start
from gatekeeper.changes import build_statement
from gatekeeper.copy import Copy, CopyError, init_copy, install_slip, store_helper_key
from gatekeeper.gatekeeper import Gatekeeper
from gatekeeper.records import parse_record
from gatekeeper.store import same_snapshot
from gatekeeper.sync import export_records, pull
from test_changes import HELPER_ALLOW, ORIGIN, b64
from test_three_copies import COPIES, HELPER, IDEA, PERSON, V1, V2, Trio

REPO = Path(__file__).resolve().parent.parent
TEAM_FILE = REPO / "kinds" / "team.toml"
OLD_COMMIT = "b7cd6ca"  # the code before kinds upgrades existed


# ---- the kinds files used here -----------------------------------------------------------------

def newer_text(signed: bool = False) -> str:
    """kinds/team.toml plus one test-only kind (Remark) and link (ON_IDEA), and Remark on OF."""
    text = TEAM_FILE.read_text()
    text = text.replace("\n[links]\n", '\n[kinds.Remark]\nfields = ["text"]\n\n[links]\nON_IDEA   = [["Remark", "Idea"]]\n', 1)
    text = text.replace('OF        = [["Version", "Idea"],', 'OF        = [["Remark", "Version"], ["Version", "Idea"],', 1)
    if signed:
        text = text.replace('kinds = ["Idea",', 'kinds = ["Remark", "Idea",', 1)
        text = text.replace('links = [\n', 'links = [\n  ["ON_IDEA", "Remark", "Idea"],\n', 1)
    kinds_mod.loads(text.encode())  # a file the loader accepts
    return text


def toml(name="demo", add_only=True, kinds=None, links=None, signed_kinds=("A",),
         signed_links=(("L", "A", "B"),)) -> bytes:
    kinds = kinds if kinds is not None else {"A": (["x", "y"], None), "B": (["n"], "n")}
    links = links if links is not None else {"L": [["A", "B"]], "M": [["A", "A"]]}
    out = [f'name = "{name}"', f"add_only = {str(add_only).lower()}"]
    for kind, (fields, named_by) in kinds.items():
        out += [f"[kinds.{kind}]", "fields = " + json.dumps(fields)]
        if named_by:
            out.append(f'named_by = "{named_by}"')
    out.append("[links]")
    out += [f"{link} = {json.dumps(pairs)}" for link, pairs in links.items()]
    out += ["[signed]", "kinds = " + json.dumps(list(signed_kinds)),
            "links = " + json.dumps([list(t) for t in signed_links])]
    return "\n".join(out).encode()


BASE = kinds_mod.loads(toml())


def problems_of(**changes) -> list[str]:
    return kindsupgrade.problems(BASE, kinds_mod.loads(toml(**changes)))


def with_drafts(text: bytes, table: str) -> bytes:
    """A kinds file from `toml` with a draft kind C (accepted by the signed kind A) and a [drafts] table."""
    return text.replace(b"[links]", b'[kinds.C]\nfields = ["q"]\n[links]', 1) + b"\n[drafts]\n" + table.encode()



DRAFTS_OLD = kinds_mod.loads(with_drafts(toml(), 'C = "A"\n'))


def test_a_new_drafts_entry_is_only_adding_and_is_described():
    without = kinds_mod.loads(with_drafts(toml(), "").replace(b"\n[drafts]\n", b"\n"))
    assert dict(without.drafts) == {}
    assert kindsupgrade.problems(without, DRAFTS_OLD) == []
    assert kindsupgrade.additions(without, DRAFTS_OLD) == [
        "C is a draft kind: it counts only when a person's A accepts it"]
    assert kindsupgrade.problems(BASE, DRAFTS_OLD) == [] or all("C" not in p or "drafts" not in p
                                                                for p in kindsupgrade.problems(BASE, DRAFTS_OLD))


def test_a_drafts_entry_for_an_old_kind_is_only_adding():
    old = kinds_mod.loads(toml(kinds={"A": (["x"], None), "B": (["n"], "n"), "C": (["q"], None)},
                               links={"L": [["A", "B"]]}, signed_links=(("L", "A", "B"),)))
    new = kinds_mod.loads(toml(kinds={"A": (["x"], None), "B": (["n"], "n"), "C": (["q"], None)},
                               links={"L": [["A", "B"]]}, signed_links=(("L", "A", "B"),)) + b'\n[drafts]\nC = "A"\n')
    assert kindsupgrade.problems(old, new) == []


def test_a_drafts_entry_taken_out_or_changed_is_a_problem_naming_the_draft_kind():
    taken = kinds_mod.loads(with_drafts(toml(), "").replace(b"\n[drafts]\n", b"\n"))
    assert kindsupgrade.problems(DRAFTS_OLD, taken) == ["the draft kind C is taken out of [drafts]"]
    changed = kinds_mod.loads(with_drafts(toml(signed_kinds=("A", "B")), 'C = "B"\n'))
    wrong = kindsupgrade.problems(DRAFTS_OLD, changed)
    assert "the draft kind C is accepted by A and the newer file says B" in wrong


def test_a_copy_that_has_a_drafts_entry_holds_a_file_without_it_and_a_file_with_more_is_refused():
    taken = kinds_mod.loads(with_drafts(toml(), "").replace(b"\n[drafts]\n", b"\n"))
    assert kindsupgrade.held(DRAFTS_OLD, taken) is True  # the copy already holds all of it
    assert kindsupgrade.held(taken, DRAFTS_OLD) is False  # the other way it only adds
    act = kindsupgrade.make_action(with_drafts(toml(kinds={"A": (["x", "y"], None), "B": (["n"], "n"), "D": (["z"], None)},
                                                    links={"L": [["A", "B"]], "M": [["A", "A"]]}), "").decode(), DRAFTS_OLD.sha256)
    with pytest.raises(kindsupgrade.UpgradeError):
        kindsupgrade.step([DRAFTS_OLD.sha256], DRAFTS_OLD, act)


def test_the_team_file_adds_its_drafts_to_the_file_before_the_rights():
    before = kinds_mod.load(REPO / "tests" / "fixtures" / "team-before-rights.toml")
    now = kinds_mod.load(TEAM_FILE)
    assert dict(before.drafts) == {}
    assert kindsupgrade.problems(before, now) == []
    assert kindsupgrade.problems(now, before)  # the other way is not only adding
    assert "Card is a draft kind: it counts only when a person's Judgment accepts it" in kindsupgrade.additions(before, now)


# ---- the rule: only adds ------------------------------------------------------------------------

def test_a_file_that_only_adds_is_taken_and_described():
    new = kinds_mod.loads(toml(
        kinds={"A": (["x", "y"], None), "B": (["n"], "n"), "C": (["t", "u"], None)},
        links={"L": [["A", "B"], ["B", "A"]], "M": [["A", "A"]], "N": [["C", "A"]]},
        signed_kinds=("A", "C"), signed_links=(("L", "A", "B"), ("N", "C", "A"))))
    assert kindsupgrade.problems(BASE, new) == []
    lines = kindsupgrade.additions(BASE, new)
    assert "new kind C: fields t, u" in lines
    assert "new link N: C to A" in lines and "link L also joins B to A" in lines
    assert any("C" in l and "signed" in l for l in lines)


@pytest.mark.parametrize("changes, words", [
    (dict(kinds={"A": (["x", "y"], None)}, links={"M": [["A", "A"]]}, signed_links=()), "kind B is removed or renamed"),
    (dict(kinds={"A": (["x", "y"], None), "B2": (["n"], "n")},
          links={"L": [["A", "B2"]], "M": [["A", "A"]]}, signed_links=()), "kind B is removed or renamed"),
    (dict(links={"L": [["A", "B"]], "M2": [["A", "A"]]}), "link M is removed or renamed"),
    (dict(links={"L": [["A", "B"]], "M": []}), "the pair A to A is taken from link M"),
    (dict(kinds={"A": (["x", "y", "z"], None), "B": (["n"], "n")}), "field z is added to the existing kind A"),
    (dict(kinds={"A": (["x"], None), "B": (["n"], "n")}), "field y is taken from the kind A"),
    (dict(kinds={"A": (["x", "y"], None), "B": (["n"], None)}), "named_by of B changes"),
    (dict(name="other"), "the file's name changes"),
    (dict(add_only=False), "add_only changes"),
    (dict(signed_kinds=()), "kind A is taken out of [signed]"),
    (dict(signed_links=()), "L from A to B is taken out of [signed]"),
    (dict(signed_kinds=("A", "B")), "the existing kind B is newly put in [signed]"),
    (dict(signed_links=(("L", "A", "B"), ("M", "A", "A"))), "M from A to A is newly put in [signed]"),
])
def test_each_change_that_does_more_than_add_is_refused_and_named(changes, words):
    found = problems_of(**changes)
    assert any(words in p for p in found), found


# ---- a trio of copies on the team's kinds -------------------------------------------------------

@pytest.fixture
def trio(tmp_path):
    t = Trio(tmp_path)
    t.newer = tmp_path / "newer.toml"
    t.newer.write_text(newer_text())
    try:
        yield t
    finally:
        t.close()


def upgrade(trio, copy="laptop", text=None, key=None):
    data = (text if text is not None else newer_text()).encode()
    return trio.gk[copy].upgrade_kinds(data, key if key is not None else trio.owner)


def v2_slip(name, copy, public, extra=("add Remark (text)", "link Remark OF Version")) -> bytes:
    lines = "".join(f'  "{a}",\n' for a in [*HELPER_ALLOW, *extra])
    return (f'helper = "{name}"\nversion = 2\nkey = "{b64(public)}"\ncopy = "{copy}"\n'
            f"allow = [\n{lines}]\n").encode()


def install_v2(trio, copies=COPIES):
    """Each helper's version 2 slip, which allows Remark: only possible once the kinds are in force."""
    for target in copies:
        for c in COPIES:
            data = v2_slip(HELPER[c], c, trio.helper_key[c][1])
            install_slip(Copy.open(trio.dirs[target]), data, keys.sign(trio.owner, data))
        trio.gk[target].reload_slips()


def remark(trio, copy, n="r1", text="hello"):
    return trio.gk[copy].submit(HELPER[copy], {
        "action": "add_item", "kind": "Remark", "item_id": f"remark-{copy}-{n}", "fields": {"text": text}})


def sign_version(trio, copy, version, replaces, adds=(), stays=()):
    trio.change(copy, build_statement(
        PERSON[copy], copy, version, IDEA, f"sentence of {version}", "a reason", replaces, stays, [], adds,
        "Clipboard" if not replaces else None))


def test_the_upgrade_is_an_owner_signed_record_and_the_kinds_are_in_force(trio):
    before = Copy.open(trio.dirs["laptop"])
    assert "Remark" not in before.kinds.fields and before.upgrades == 0
    out = upgrade(trio)
    assert out.outcome == "accepted" and out.seq == 1 and "new kind Remark" in out.reason
    record = trio.gk["laptop"].own_records()[0]
    assert record["helper"] == "owner" and record["action"]["action"] == "upgrade_kinds"
    assert record["action"]["from_sha256"] == before.kinds.sha256
    after = Copy.open(trio.dirs["laptop"])
    assert "Remark" in after.kinds.fields and after.upgrades == 1
    assert after.born.sha256 == before.kinds.sha256  # kinds.toml and copy.toml stay as made
    assert (trio.dirs["laptop"] / "copy.toml").read_text().count(before.kinds.sha256) == 1
    install_v2(trio, ["laptop"])
    assert remark(trio, "laptop").outcome == "accepted"
    # again, and a file that does more than add, are plain refusals; nothing is logged
    assert upgrade(trio).headline == "already in force"
    bigger = newer_text().replace('fields = ["title", "text"]\n\n# one version', 'fields = ["title", "text", "more"]\n\n# one version', 1)
    out = upgrade(trio, text=bigger)
    assert out.outcome == "invalid" and "field more is added to the existing kind Idea" in out.reason
    assert len(trio.gk["laptop"].own_records()) == 2


def test_the_owner_key_is_required(trio):
    other_owner, _ = keys.generate_keypair()
    for key in (trio.helper_key["laptop"][0], trio.carrier["laptop"][0], other_owner):
        out = upgrade(trio, key=key)
        assert out.outcome == "refused" and out.headline == "not the owner's key"
    assert trio.gk["laptop"].own_records() == []
    assert "Remark" not in Copy.open(trio.dirs["laptop"]).kinds.fields


def test_no_request_or_slip_can_reach_it(trio):
    request = {"action": "upgrade_kinds", "kinds_text": newer_text(), "kinds_sha256": "0" * 64,
               "from_sha256": "0" * 64}
    out = trio.gk["laptop"].submit("laptop-helper", request)
    assert out.outcome == "invalid"
    assert trio.gk["laptop"].submit("owner", request).outcome == "invalid"
    assert trio.gk["laptop"].own_records() == []
    with pytest.raises(slips.SlipError):
        slips.parse_grant("upgrade_kinds")


def arrive(trio, receiver, origin="laptop"):
    export_records(trio.gk[origin], trio.shared)
    return trio.pull(receiver, [origin])


def test_the_upgrade_arrives_on_a_second_copy_and_is_re_checked(trio):
    upgrade(trio)
    told = arrive(trio, "cloud")
    assert [t.outcome for t in told] == ["received"]
    kinds = Copy.open(trio.dirs["cloud"]).kinds
    assert "Remark" in kinds.fields and ("Remark", "Idea") in kinds.links["ON_IDEA"]
    assert trio.gk["cloud"].copy.kinds.sha256 == trio.gk["laptop"].copy.kinds.sha256  # running copy too
    # the same upgrade again is already handled
    assert [t.outcome for t in trio.pull("cloud", ["laptop"])] == ["skipped"]


def test_a_hand_edited_upgrade_is_stopped_on_arrival(trio):
    upgrade(trio)
    export_records(trio.gk["laptop"], trio.shared)
    line = json.loads((trio.shared / "laptop.jsonl").read_text().splitlines()[0])
    tampered = json.loads(json.dumps(line))
    tampered["action"]["kinds_text"] += "\n# edited\n"          # text changed, sha256 not
    forged = json.loads(json.dumps(line))
    extra = newer_text() + "\n[kinds.Sneaky]\nfields = [\"z\"]\n"
    forged["action"] = kindsupgrade.make_action(extra, forged["action"]["from_sha256"])  # signature not redone
    for bad in (tampered, forged):
        (trio.shared / "laptop.jsonl").write_text(json.dumps(bad) + "\n")
        told = trio.pull("cloud", ["laptop"])
        assert [t.outcome for t in told] == ["stopped"]
    assert "Remark" not in Copy.open(trio.dirs["cloud"]).kinds.fields


def test_a_record_signed_by_a_helper_as_owner_is_not_a_record(trio):
    upgrade(trio)
    record = trio.gk["laptop"].own_records()[0]
    for helper in ("laptop-helper",):
        with pytest.raises(Exception):
            parse_record({**record, "helper": helper})


def test_a_copy_with_other_born_kinds_refuses_it_with_a_plain_reason(trio, tmp_path):
    root = init_copy(tmp_path / "shopcopy", "shopcopy", tmp_path / "owner.pub")  # the shop's kinds
    gk = Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05)
    try:
        upgrade(trio)
        export_records(trio.gk["laptop"], trio.shared)
        told = pull(gk, trio.shared)
        assert [t.outcome for t in told] == ["refused"]
        assert "other kinds" in told[0].reason
        assert "Remark" not in Copy.open(root).kinds.fields
    finally:
        gk.close()


def ahead_copy(trio, tmp_path):
    """A copy born with the newer kinds; its helper `ahead-helper` may add a Remark."""
    newer = tmp_path / "newer.toml"
    root = init_copy(tmp_path / "ahead", "ahead", tmp_path / "owner.pub", newer)
    key = keys.generate_keypair()
    copy = Copy.open(root)
    data = v2_slip("ahead-helper", "ahead", key[1], extra=("add Remark (text)",)).replace(b"version = 2", b"version = 1")
    install_slip(copy, data, keys.sign(trio.owner, data))
    store_helper_key(copy, "ahead-helper", key[0])
    v1 = v2_slip("ahead-helper", "ahead", key[1], extra=()).replace(b"version = 2", b"version = 1")
    return root, key, v1


def test_a_record_that_uses_new_kinds_with_no_upgrade_behind_it_is_refused_and_stays_refused(trio, tmp_path):
    root, key, v1 = ahead_copy(trio, tmp_path)
    for c in COPIES:  # the others know the helper by a slip that names only old kinds
        install_slip(Copy.open(trio.dirs[c]), v1, keys.sign(trio.owner, v1))
        trio.gk[c].reload_slips()
    ahead = Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05)
    try:
        out = ahead.submit("ahead-helper", {"action": "add_item", "kind": "Remark",
                                            "item_id": "remark-ahead-a1", "fields": {"text": "x"}})
        assert out.outcome == "accepted", out
        export_records(ahead, trio.shared)
    finally:
        ahead.close()
    told = trio.pull("laptop", ["ahead"])
    assert [t.outcome for t in told] == ["refused"]  # as today: no upgrade covers it
    upgrade(trio)
    trio.gk["laptop"].close()
    trio.gk["laptop"] = Gatekeeper.open(trio.dirs["laptop"], lock_attempts=2, lock_wait=0.05)  # replay
    def has_remark():
        return any(i["id"] == "remark-ahead-a1" for i in trio.gk["laptop"].snapshot()["items"])

    assert not has_remark()
    trio.gk["laptop"].close()
    Gatekeeper.rebuild(trio.dirs["laptop"])
    trio.gk["laptop"] = Gatekeeper.open(trio.dirs["laptop"], lock_attempts=2, lock_wait=0.05)
    assert not has_remark() and "Refusal" in json.dumps(trio.gk["laptop"].snapshot())  # refused as it was


def test_the_waiting_rule_holds_a_third_copys_record_until_the_upgrade_has_arrived(trio):
    upgrade(trio)                                # laptop: record 1
    export_records(trio.gk["laptop"], trio.shared)
    assert [t.outcome for t in trio.pull("cloud", ["laptop"])] == ["received"]
    install_v2(trio, ["cloud"])
    assert remark(trio, "cloud").outcome == "accepted"   # the cloud's record names laptop 1 in its seen
    cloud_record = trio.gk["cloud"].own_records()[0]
    assert cloud_record["seen"] == {"laptop": 1}
    export_records(trio.gk["cloud"], trio.shared)
    # the phone reads the cloud's file first, before the laptop's upgrade
    told = trio.pull("phone", ["cloud"])
    assert [t.outcome for t in told] == ["waiting"] and told[0].waiting_for == (("laptop", 1),)
    assert "Remark" not in Copy.open(trio.dirs["phone"]).kinds.fields
    # the laptop's file arrives; then the slip that allows Remark; then the waiting record is taken
    assert [t.outcome for t in trio.pull("phone", ["laptop"])] == ["received"]
    install_v2(trio, ["phone"])
    assert [t.outcome for t in trio.pull("phone", ["cloud"])] == ["received"]
    assert "remark-cloud-r1" in json.dumps(trio.gk["phone"].snapshot())
    # the owner's own copy takes it too once its slip for the cloud's helper allows Remark
    install_v2(trio, ["laptop"])
    t2 = trio.pull("laptop", ["cloud"])
    assert [t.outcome for t in t2] == ["received"]


def test_the_upgrading_copys_own_later_records_follow_it_in_its_own_order(trio):
    upgrade(trio)
    install_v2(trio, ["laptop"])
    assert remark(trio, "laptop").outcome == "accepted"
    export_records(trio.gk["laptop"], trio.shared)
    told = trio.pull("cloud", ["laptop"])
    assert [t.outcome for t in told] == ["received", "refused"]   # the upgrade; then the Remark: no slip yet
    assert "Remark" in Copy.open(trio.dirs["cloud"]).kinds.fields


def test_replay_and_rebuild_across_the_upgrade_give_the_same_graph_and_slips_and_the_passkey_keep_working(trio):
    sign_version(trio, "laptop", V1, "", [("choice-laptop-a", V1, "Part A")])
    trio.item("laptop", "Work", "work-laptop-w1", title="before")
    slip_files_before = sorted(p.name for p in (trio.dirs["laptop"] / "slips").iterdir())
    may_before = {h: trio.gk["laptop"]._call(lambda h=h: permissions.read_what_may_change(
        trio.gk["laptop"]._store.connection, h)) for h in (HELPER["laptop"], PERSON["laptop"])}
    upgrade(trio)
    may_after = {h: trio.gk["laptop"]._call(lambda h=h: permissions.read_what_may_change(
        trio.gk["laptop"]._store.connection, h)) for h in (HELPER["laptop"], PERSON["laptop"])}
    assert may_after == may_before                      # what existing slips grant is unchanged
    install_v2(trio, ["laptop"])
    assert remark(trio, "laptop").outcome == "accepted"
    # the same software passkey signs again after the upgrade: no new admission, no new slip for it
    sign_version(trio, "laptop", "version-laptop-v2", V1, [("choice-laptop-b", "version-laptop-v2", "Part B")],
                 ["choice-laptop-a"])
    trio.item("laptop", "Work", "work-laptop-w2", title="after")
    assert sorted(p.name for p in (trio.dirs["laptop"] / "slips").iterdir() if PERSON["laptop"] in p.name) == \
        [n for n in slip_files_before if PERSON["laptop"] in n]
    live = trio.gk["laptop"].snapshot()
    trio.gk["laptop"].close()
    trio.gk["laptop"] = Gatekeeper.open(trio.dirs["laptop"], lock_attempts=2, lock_wait=0.05)   # start replays the log
    assert same_snapshot(trio.gk["laptop"].snapshot(), live)
    trio.gk["laptop"].close()
    Gatekeeper.rebuild(trio.dirs["laptop"])
    trio.gk["laptop"] = Gatekeeper.open(trio.dirs["laptop"], lock_attempts=2, lock_wait=0.05)
    assert same_snapshot(trio.gk["laptop"].snapshot(), live)


def test_two_copies_end_with_the_same_graph_across_an_upgrade(trio):
    sign_version(trio, "laptop", V1, "", [("choice-laptop-a", V1, "Part A")])
    upgrade(trio)
    sign_version(trio, "laptop", "version-laptop-v2", V1, [("choice-laptop-b", "version-laptop-v2", "Part B")],
                 ["choice-laptop-a"])
    trio.item("laptop", "Work", "work-laptop-w2", title="after")
    export_records(trio.gk["laptop"], trio.shared)
    assert [t.outcome for t in trio.pull("cloud", ["laptop"])] == ["received"] * 4
    assert same_snapshot(trio.gk["cloud"].snapshot(), trio.gk["laptop"].snapshot())
    for c in ("laptop", "cloud"):
        trio.gk[c].close()
    assert cli.main(["compare", str(trio.dirs["laptop"]), str(trio.dirs["cloud"])]) == 0


def test_no_slip_line_can_grant_anything_in_signed_new_entries_included(trio, tmp_path):
    text = newer_text(signed=True)
    assert upgrade(trio, text=text).outcome == "accepted"
    force = Copy.open(trio.dirs["laptop"]).kinds
    assert "Remark" in force.signed_kinds and ("ON_IDEA", "Remark", "Idea") in force.signed_links
    for line in ("add Remark (text)", "link Remark ON_IDEA Idea"):
        with pytest.raises(slips.SlipError, match="signed"):
            slips.parse_grant(line, force)
    data = v2_slip("laptop-helper", "laptop", trio.helper_key["laptop"][1])
    with pytest.raises(slips.SlipError):
        install_slip(Copy.open(trio.dirs["laptop"]), data, keys.sign(trio.owner, data))


def test_status_names_the_kinds_in_force_and_how_many_upgrades(trio, capsys):
    upgrade(trio)
    trio.gk["laptop"].close()
    assert cli.main(["status", str(trio.dirs["laptop"])]) == 0
    out = capsys.readouterr().out
    assert "Remark" in out and "kinds upgrades in force: 1" in out
    assert cli.main(["status", str(trio.dirs["cloud"])]) == 0
    assert "kinds upgrades in force: 0" in capsys.readouterr().out


def test_the_command_prints_what_it_adds_and_needs_the_copy_to_itself(trio, capsys, tmp_path):
    key = tmp_path / "owner.key"
    keys.save_private_key(trio.owner, key, None)
    # while a gatekeeper holds the copy: one plain line
    with pytest.raises(cli.CliError, match="in use"):
        cli.cmd_kinds_upgrade(type("A", (), {"dir": str(trio.dirs["laptop"]), "kinds": str(trio.newer),
                                             "key": str(key)})())
    trio.gk["laptop"].close()
    assert cli.main(["kinds-upgrade", str(trio.dirs["laptop"]), "--kinds", str(trio.newer), "--key", str(key)]) == 0
    out = capsys.readouterr().out
    assert "new kind Remark: fields text" in out and "new link ON_IDEA: Remark to Idea" in out
    assert "upgraded: record 1" in out
    # a file that does more than add is refused with the reason, before any key is read
    bigger = tmp_path / "bigger.toml"
    bigger.write_text(newer_text().replace("[kinds.Remark]", "[kinds.Remark2]").replace('"Remark"', '"Remark2"') .replace(
        'fields = ["title", "text"]\n\n# one version', 'fields = ["title", "text", "more"]\n\n# one version', 1))
    assert cli.main(["kinds-upgrade", str(trio.dirs["laptop"]), "--kinds", str(bigger), "--key", str(key)]) == 1


# ---- a saved session across an upgrade -----------------------------------------------------------

def test_a_saved_session_with_an_upgrade_plays_back_into_the_same_graph(trio, tmp_path):
    sign_version(trio, "laptop", V1, "", [("choice-laptop-a", V1, "Part A")])
    upgrade(trio)
    install_v2(trio, ["laptop"])
    assert remark(trio, "laptop").outcome == "accepted"
    trio.item("laptop", "Work", "work-laptop-w2", title="after")
    export_records(trio.gk["laptop"], trio.shared)
    expected = trio.gk["laptop"].snapshot()
    for c in COPIES:
        trio.gk[c].close()
    folder = tmp_path / "saved"
    session.save([trio.dirs["laptop"]], to=folder, name="across")
    summary = session.play(folder, tmp_path / "play", copy="laptop")
    assert summary.ok, summary.lines()
    played = Copy.open(summary.path)
    assert "Remark" in played.kinds.fields and played.upgrades == 1
    gk = Gatekeeper.open(summary.path, lock_attempts=2, lock_wait=0.05)
    try:
        # the played copy holds the same items; its own permission layer differs only by its name
        mine = {(i["id"]) for i in gk.snapshot()["items"] if i["id"] and i["id"].startswith(("work-", "remark-", "choice-"))}
        theirs = {(i["id"]) for i in expected["items"] if i["id"] and i["id"].startswith(("work-", "remark-", "choice-"))}
        assert mine == theirs and "remark-laptop-r1" in mine
    finally:
        gk.close()


# ---- start's offer -------------------------------------------------------------------------------

def old_kinds_copy(tmp_path):
    """A copy made with `unsigned_team_kinds`-style older team kinds: team.toml without Remark is
    already what a copy has; the 'newer repo file' is the newer text."""
    owner, pub = keys.generate_keypair()
    key = tmp_path / "keys" / "owner.key"
    key.parent.mkdir()
    keys.save_private_key(owner, key, "pw")
    keys.save_public_key(pub, key.parent / "owner.pub")
    home = start.Home(tmp_path / "kit")
    home.root.mkdir()
    init_copy(home.copy, "jonathan-laptop", key.parent / "owner.pub", TEAM_FILE)
    newer = tmp_path / "team-newer.toml"
    newer.write_text(newer_text())
    return home, key, newer


def test_start_offers_the_upgrade_says_what_it_adds_and_yes_upgrades(tmp_path, monkeypatch, capsys):
    home, key, newer = old_kinds_copy(tmp_path)
    monkeypatch.setattr(start, "TEAM_KINDS", newer)
    upgrade_plan = start.pending_upgrade(home)
    assert upgrade_plan is not None and start.check_copy(home, "jonathan-laptop", None) is True
    asked = []
    monkeypatch.setattr(start, "need_terminal", lambda why: None)
    monkeypatch.setattr(start, "ask", lambda prompt: asked.append(prompt) or "yes")
    monkeypatch.setattr(start, "_ask_passphrase", lambda prompt: asked.append(prompt) or "pw")
    start.offer_upgrade(home, key, upgrade_plan)
    said = capsys.readouterr().out
    assert "new kind Remark: fields text" in said and "new link ON_IDEA: Remark to Idea" in said
    assert asked[0].startswith("Put these kinds in force") and "Owner key passphrase" in asked[1]
    assert "Remark" in Copy.open(home.copy).kinds.fields
    assert start.pending_upgrade(home) is None            # nothing more to offer


@pytest.mark.parametrize("answer", ["no", "", "yes please", "maybe"])
def test_start_only_a_typed_yes_or_y_goes_on(tmp_path, monkeypatch, answer):
    home, key, newer = old_kinds_copy(tmp_path)
    monkeypatch.setattr(start, "TEAM_KINDS", newer)
    plan = start.pending_upgrade(home)
    monkeypatch.setattr(start, "need_terminal", lambda why: None)
    monkeypatch.setattr(start, "ask", lambda prompt: answer)
    monkeypatch.setattr(start, "_ask_passphrase", lambda prompt: pytest.fail("no passphrase after a no"))
    before = (home.copy / "changes.jsonl").read_bytes()
    with pytest.raises(start.StartError, match="nothing was changed"):
        start.offer_upgrade(home, key, plan)
    assert (home.copy / "changes.jsonl").read_bytes() == before
    assert "Remark" not in Copy.open(home.copy).kinds.fields


def test_start_refuses_a_file_that_does_more_than_add_with_the_reason(tmp_path, monkeypatch):
    home, key, newer = old_kinds_copy(tmp_path)
    newer.write_text(newer_text().replace('fields = ["title", "text"]\n\n# one version',
                                          'fields = ["title", "text", "more"]\n\n# one version', 1))
    monkeypatch.setattr(start, "TEAM_KINDS", newer)
    with pytest.raises(start.StartError) as e:
        start.check_copy(home, "jonathan-laptop", None)
    flat = " ".join(str(e.value).split())
    assert "older kinds file" in flat and "field more is added to the existing kind Idea" in flat
    assert "Nothing was changed" in flat and "new --home" in flat


def test_a_copy_that_already_has_the_repos_kinds_in_force_is_not_offered_anything(tmp_path, monkeypatch):
    home, key, newer = old_kinds_copy(tmp_path)
    monkeypatch.setattr(start, "TEAM_KINDS", newer)
    gk = Gatekeeper.open(home.copy, lock_attempts=2, lock_wait=0.05)
    owner = keys.load_private_key(key, "pw")
    assert gk.upgrade_kinds(newer.read_bytes(), owner).outcome == "accepted"
    gk.close()
    assert start.pending_upgrade(home) is None and start.check_copy(home, "jonathan-laptop", None) is True


# ---- a copy made before this feature existed -----------------------------------------------------

OLD_SCRIPT = '''
import json, sys
from pathlib import Path
from cryptography.hazmat.primitives import serialization
from gatekeeper import copy as copy_mod, keys, passkeys, slips, start
from gatekeeper.changes import build_statement
from gatekeeper.gatekeeper import Gatekeeper

args = json.loads(sys.argv[1])
home = start.Home(Path(args["home"]))
owner = keys.load_private_key(Path(args["key"]), None)
home.root.mkdir(parents=True, exist_ok=True)
start.make_copy(home, "jonathan-laptop", Path(args["pub"]))           # start's own copy-making path
copy = copy_mod.Copy.open(home.copy)
carrier_private, carrier_public = keys.generate_keypair()
pk = passkeys.SoftwarePasskey()
text = slips.person_slip_text("jonathan", keys.public_key_b64(carrier_public), copy.name,
        passkeys.b64u_encode(pk.public_key_spki_der), passkeys.b64u_encode(pk.credential_id),
        args["origin"], copy.kinds).encode()
copy_mod.install_slip(copy, text, keys.sign(owner, text))
copy_mod.store_helper_key(copy, "jonathan", carrier_private)
with Gatekeeper.open(home.copy) as gk:
    st = build_statement("jonathan", copy.name, "version-jonathan-laptop-v1", "idea-jonathan-laptop-i1", "first", "why", "", (), (),
                         [("choice-jonathan-laptop-a", "version-jonathan-laptop-v1", "Part A")], "Clipboard")
    out = gk.submit_change("jonathan", st, pk.assertion(st.encode(), args["origin"]), passkeys.b64u_encode(pk.credential_id))
    assert out.outcome == "accepted", out
pem = pk._private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                               serialization.NoEncryption()).decode()
print(json.dumps({"pem": pem, "credential": passkeys.b64u_encode(pk.credential_id), "counter": pk.counter}))
'''


def have_old_commit() -> bool:
    return subprocess.run(["git", "cat-file", "-e", f"{OLD_COMMIT}^{{commit}}"], cwd=REPO,
                          capture_output=True).returncode == 0


@pytest.mark.skipif(not have_old_commit(), reason=f"the old commit {OLD_COMMIT} is not in this checkout")
def test_a_copy_made_by_the_code_before_this_feature_takes_a_newer_kinds_file_and_keeps_signing(tmp_path):
    old = tmp_path / "old-code"
    old.mkdir()
    archive = subprocess.run(["git", "archive", OLD_COMMIT, "src", "kinds"], cwd=REPO, capture_output=True, check=True)
    subprocess.run(["tar", "-x", "-C", str(old)], input=archive.stdout, check=True)
    assert not (old / "src" / "gatekeeper" / "kindsupgrade.py").exists()   # the old code has no such feature
    owner, pub = keys.generate_keypair()
    key = tmp_path / "keys" / "owner.key"
    key.parent.mkdir()
    keys.save_private_key(owner, key, None)
    keys.save_public_key(pub, key.parent / "owner.pub")
    home = tmp_path / "kit"
    script = tmp_path / "make_old_copy.py"
    script.write_text(OLD_SCRIPT)
    arg = json.dumps({"home": str(home), "key": str(key), "pub": str(key.parent / "owner.pub"), "origin": ORIGIN})
    run = subprocess.run([sys.executable, str(script), arg], cwd=old, capture_output=True, text=True,
                         env={**os.environ, "PYTHONPATH": str(old / "src"), "DO_NOT_TRACK": "1"})
    assert run.returncode == 0, run.stderr
    saved = json.loads(run.stdout.strip().splitlines()[-1])
    copy_dir = home / "copy"
    assert (copy_dir / "changes.jsonl").read_text().count("\n") == 1
    # the new code, plain: the old copy starts and reads
    assert Copy.open(copy_dir).upgrades == 0
    with Gatekeeper.open(copy_dir) as gk:
        assert gk.info()["own_records"] == 1
    # the newer kinds file: the team's plus one test-only kind and link
    newer = tmp_path / "newer.toml"
    newer.write_text(newer_text())
    assert cli.main(["kinds-upgrade", str(copy_dir), "--kinds", str(newer), "--key", str(key)]) == 0
    force = Copy.open(copy_dir)
    assert "Remark" in force.kinds.fields and force.upgrades == 1
    # it starts, reads, and the same person signs again with the same passkey: no new admission
    pk = passkeys.SoftwarePasskey.__new__(passkeys.SoftwarePasskey)
    from cryptography.hazmat.primitives import serialization
    pk._private = serialization.load_pem_private_key(saved["pem"].encode(), None)
    pk.credential_id = passkeys.b64u_decode(saved["credential"], "credential")
    pk.counter = saved["counter"]
    slips_before = sorted(p.name for p in (copy_dir / "slips").iterdir())
    with Gatekeeper.open(copy_dir) as gk:
        before = gk.snapshot()
        st = build_statement("jonathan", "jonathan-laptop", "version-jonathan-laptop-v2", "idea-jonathan-laptop-i1", "second", "why",
                             "version-jonathan-laptop-v1", ["choice-jonathan-laptop-a"], [], [], None)
        out = gk.submit_change("jonathan", st, pk.assertion(st.encode(), ORIGIN), passkeys.b64u_encode(pk.credential_id))
        assert out.outcome == "accepted", out
        assert any(i["id"] == "choice-jonathan-laptop-a" for i in gk.snapshot()["items"])
    assert sorted(p.name for p in (copy_dir / "slips").iterdir()) == slips_before
    Gatekeeper.rebuild(copy_dir)
    with Gatekeeper.open(copy_dir) as gk:
        assert gk.info()["own_records"] == 3 and len(gk.snapshot()["items"]) > len(before["items"])


# ---- review fixes ---------------------------------------------------------------------------------

def reopen(trio, copy):
    trio.gk[copy].close()
    trio.gk[copy] = Gatekeeper.open(trio.dirs[copy], lock_attempts=2, lock_wait=0.05)
    return trio.gk[copy]


def test_a_unicode_line_separator_in_the_kinds_comment_does_not_stop_a_copy_for_good(trio):
    """U+2028, U+2029 and U+0085 are written raw in the log; the log is split on "\\n" only."""
    text = newer_text().replace("# a teammate who can sign", "# pasted from the\u0085wiki: a teammate who can sign", 1)
    assert " " in text and " " in text
    kinds_mod.loads(text.encode())                       # the kinds loader takes it
    assert upgrade(trio, text=text).outcome == "accepted"
    export_records(trio.gk["laptop"], trio.shared)
    assert [t.outcome for t in trio.pull("cloud", ["laptop"])] == ["received"]   # a copy that synced it
    for c in ("laptop", "cloud"):
        assert "Remark" in Copy.open(trio.dirs[c]).kinds.fields
        assert "Remark" in reopen(trio, c).copy.kinds.fields          # restarts
    trio.gk["laptop"].close()
    Gatekeeper.rebuild(trio.dirs["laptop"])                            # and rebuilds
    assert "Remark" in reopen(trio, "laptop").copy.kinds.fields


def test_a_gatekeeper_waiting_for_the_copy_lock_starts_with_the_kinds_in_force_after_it(trio):
    import threading, time
    from gatekeeper.gatekeeper import GatekeeperError
    result = {}

    def second():
        try:
            gk2 = Gatekeeper.open(trio.dirs["laptop"], lock_attempts=200, lock_wait=0.05)
            result["fields"] = set(gk2.copy.kinds.fields)
            result["store"] = set(gk2._store.kinds.fields)
            gk2.close()
        except GatekeeperError as e:
            result["err"] = str(e)

    th = threading.Thread(target=second)
    th.start()
    time.sleep(0.5)                        # it has opened the copy and waits for the lock
    assert upgrade(trio).outcome == "accepted"
    trio.gk["laptop"].close()
    th.join(60)
    assert "err" not in result, result
    assert "Remark" in result["fields"] and "Remark" in result["store"]


def test_rebuild_waiting_for_the_copy_lock_replays_by_the_kinds_in_force_after_it(trio):
    """The rebuilt graph's permission layer (Kind and Field items, the version 2 slip) comes from the
    slips read against the kinds in force after the upgrade: a rebuild that worked the kinds out
    before it held the lock leaves Remark out of the layer."""
    import threading, time
    done = {}

    def rebuilding():
        try:
            done["aside"] = Gatekeeper.rebuild(trio.dirs["laptop"], lock_attempts=200, lock_wait=0.05)
        except Exception as e:
            done["err"] = str(e)

    th = threading.Thread(target=rebuilding)
    th.start()
    time.sleep(0.5)                         # it has read the copy (old kinds) and waits for the lock
    assert upgrade(trio).outcome == "accepted"
    data = v2_slip(HELPER["laptop"], "laptop", trio.helper_key["laptop"][1])      # allows Remark
    install_slip(Copy.open(trio.dirs["laptop"]), data, keys.sign(trio.owner, data))
    trio.gk["laptop"].reload_slips()
    assert remark(trio, "laptop").outcome == "accepted"
    trio.gk["laptop"].close()
    th.join(120)
    assert "err" not in done, done
    from gatekeeper.store import Store
    with Store.open(trio.dirs["laptop"] / "graph", Copy.open(trio.dirs["laptop"]).kinds) as store:   # as rebuilt: a start would remake the layer
        layer = lambda q: store._conn.execute(q).fetchall()[0]["c"]
        assert layer("MATCH (n:Kind {name: 'Remark'}) RETURN count(n) AS c") == 1     # the permission layer
        assert layer("MATCH (n:Slip) WHERE n.version = 2 RETURN count(n) AS c") >= 1  # holds the version 2 slip
        assert layer("MATCH (n {id: 'remark-laptop-r1'}) RETURN count(n) AS c") == 1  # and the item replayed
    trio.gk["laptop"] = Gatekeeper.open(trio.dirs["laptop"], lock_attempts=2, lock_wait=0.05)


def memo_text() -> str:
    return newer_text().replace("\n[links]\n", '\n[kinds.Memo]\nfields = ["text"]\n\n[links]\n', 1)


def memo_add(trio, copy="cloud"):
    return trio.gk[copy].submit(HELPER[copy], {"action": "add_item", "kind": "Memo",
                                               "item_id": f"memo-{copy}-m1", "fields": {"text": "x"}})


def install_memo_slip(trio, copy):
    data = v2_slip(HELPER["cloud"], "cloud", trio.helper_key["cloud"][1], extra=("add Memo (text)",))
    install_slip(Copy.open(trio.dirs[copy]), data, keys.sign(trio.owner, data))
    trio.gk[copy].reload_slips()


def test_two_copies_that_took_different_upgrades_agree_once_each_has_the_other(trio):
    new1, new2 = newer_text(), memo_text()              # new2 is new1 plus a Memo kind
    assert upgrade(trio, "laptop", new1).outcome == "accepted"
    assert upgrade(trio, "cloud", new2).outcome == "accepted"
    install_memo_slip(trio, "cloud")
    assert memo_add(trio).outcome == "accepted"
    assert upgrade(trio, "laptop", new2).outcome == "accepted"      # new1 to new2 only adds
    install_memo_slip(trio, "laptop")
    export_records(trio.gk["laptop"], trio.shared)
    export_records(trio.gk["cloud"], trio.shared)
    # the cloud holds new2: the laptop's new1 is in it, logged as received, nothing changes
    told = trio.pull("cloud", ["laptop"])
    assert [t.outcome for t in told] == ["received", "received"]
    assert "already in force" in told[0].headline
    told = trio.pull("laptop", ["cloud"])
    assert [t.outcome for t in told] == ["received", "received"]
    for c in ("laptop", "cloud"):
        assert "Memo" in trio.gk[c].copy.kinds.fields
        assert any(i["id"] == "memo-cloud-m1" for i in trio.gk[c].snapshot()["items"])
    assert same_snapshot(trio.gk["laptop"].snapshot(), trio.gk["cloud"].snapshot())
    for c in ("laptop", "cloud"):   # and each restarts, by replaying that log
        reopen(trio, c)
        trio.gk[c].close()
    assert cli.main(["compare", str(trio.dirs["laptop"]), str(trio.dirs["cloud"])]) == 0


def test_an_upgrade_that_adds_to_the_kinds_here_is_taken_whatever_it_upgrades_from(trio):
    assert upgrade(trio, "laptop", newer_text()).outcome == "accepted"
    assert upgrade(trio, "cloud", memo_text()).outcome == "accepted"   # from the born kinds, not new1
    export_records(trio.gk["cloud"], trio.shared)
    told = trio.pull("laptop", ["cloud"])
    assert [t.outcome for t in told] == ["received"] and "taken" in told[0].headline
    assert "Memo" in Copy.open(trio.dirs["laptop"]).kinds.fields
    assert reopen(trio, "laptop").copy.upgrades == 2          # replay follows the same rule in log order


def test_an_upgrade_each_side_lacks_something_of_is_refused_with_the_plain_reason(trio):
    other = TEAM_FILE.read_text().replace("\n[links]\n", '\n[kinds.Quux]\nfields = ["text"]\n\n[links]\n', 1)
    assert upgrade(trio, "laptop", newer_text()).outcome == "accepted"     # adds Remark
    assert upgrade(trio, "cloud", other).outcome == "accepted"             # adds Quux
    export_records(trio.gk["cloud"], trio.shared)
    told = trio.pull("laptop", ["cloud"])
    assert [t.outcome for t in told] == ["refused"]
    assert "each side has something the other lacks" in told[0].reason
    assert "Quux" not in Copy.open(trio.dirs["laptop"]).kinds.fields


def test_the_step_rule(trio):
    base = kinds_mod.loads(TEAM_FILE.read_bytes())
    new1 = kinds_mod.loads(newer_text().encode())
    new2 = kinds_mod.loads(memo_text().encode())
    act = lambda k, text: kindsupgrade.make_action(text, "0" * 64)       # a wrong "from" hash
    assert kindsupgrade.step([base.sha256], base, act(new1, newer_text())).sha256 == new1.sha256
    assert kindsupgrade.step([base.sha256, new2.sha256], new2, act(new1, newer_text())) is None
    with pytest.raises(kindsupgrade.UpgradeError):
        kindsupgrade.step([new1.sha256], new1,
                          act(None, TEAM_FILE.read_text().replace("\n[links]\n", '\n[kinds.Quux]\nfields = ["text"]\n\n[links]\n', 1)))


def test_a_saved_session_with_a_damaged_slip_signature_fails_at_once_with_that_reason(tmp_path):
    folder = tmp_path / "saved"
    shutil.copytree(REPO / "demo" / "sessions" / "example", folder)
    sig = next(folder.glob("slips/matthew-helper.*.toml.sig"))
    sig.write_text("AAAA" + sig.read_text()[4:])
    with pytest.raises(session.SessionError, match="slip signature does not verify against the owner's key"):
        session.play(folder, tmp_path / "play", copy="jonathan")


def test_start_signs_the_next_helper_slip_version_when_the_installed_one_lists_other_lines(trio):
    copy = Copy.open(trio.dirs["laptop"])
    book, _ = copy_mod_load(copy)
    current = book.current(HELPER["laptop"])
    assert start.helper_slip_job(copy, HELPER["laptop"], None).startswith(b'helper = "laptop-helper"\nversion = 1\n')
    text = start.helper_slip_job(copy, HELPER["laptop"], current)       # the test slip is not hooks.SLIP_LINES
    assert text is not None and f"version = {current.version + 1}\n".encode() in text
    assert f'copy = "{copy.name}"'.encode() in text and f'key = "{b64(trio.helper_key["laptop"][1])}"'.encode() in text
    sig = keys.sign(trio.owner, text)
    install_slip(copy, text, sig)
    book, _ = copy_mod_load(Copy.open(trio.dirs["laptop"]))
    newest = book.current(HELPER["laptop"])
    assert newest.version == current.version + 1
    assert {g.line() for g in newest.grants} == start.canonical_lines(hooks.SLIP_LINES, copy.kinds)
    assert start.helper_slip_job(Copy.open(trio.dirs["laptop"]), HELPER["laptop"], newest) is None   # nothing more to sign


def copy_mod_load(copy):
    from gatekeeper.copy import load_slipbook
    return load_slipbook(copy)


def test_an_upgrade_reaching_a_running_gatekeeper_does_not_read_the_slips_folder_again(trio):
    data = v2_slip(HELPER["laptop"], "laptop", trio.helper_key["laptop"][1], extra=())   # copied in after start
    install_slip(Copy.open(trio.dirs["laptop"]), data, keys.sign(trio.owner, data))
    assert trio.gk["laptop"]._book.current(HELPER["laptop"]).version == 1
    assert upgrade(trio).outcome == "accepted"
    assert trio.gk["laptop"]._book.current(HELPER["laptop"]).version == 1        # still the slips read at start
    export_records(trio.gk["laptop"], trio.shared)
    assert [t.outcome for t in trio.pull("cloud", ["laptop"])] == ["received"]
    assert trio.gk["cloud"]._book.current(HELPER["cloud"]).version == 1
    trio.gk["laptop"].reload_slips()
    assert trio.gk["laptop"]._book.current(HELPER["laptop"]).version == 2        # a reload still does


# ---- the helper's next slip keeps its key; up restarts; a held file is nothing to do; U+2028 ----------------

def slip_files(copy_dir):
    return sorted(p.name for p in (Path(copy_dir) / "slips").iterdir())


def test_the_next_helper_slip_names_the_same_key_and_the_copy_restarts_and_replays(trio):
    trio.item("laptop", "Agent", "agent-laptop-before", name="a", tool="t")
    trio.gk["laptop"].close()
    copy = Copy.open(trio.dirs["laptop"])
    key_file = copy.keys_dir / f"{HELPER['laptop']}.key"
    before = key_file.read_bytes()
    book, _ = copy_mod_load(copy)
    current = book.current(HELPER["laptop"])
    text = start.helper_slip_job(copy, HELPER["laptop"], current)
    assert f'key = "{b64(trio.helper_key["laptop"][1])}"'.encode() in text and key_file.read_bytes() == before
    install_slip(copy, text, keys.sign(trio.owner, text))
    gk = reopen(trio, "laptop")               # every older record still verifies and replays
    assert "agent-laptop-before" in {i["id"] for i in gk.snapshot()["items"]}


@pytest.mark.parametrize("how", ["missing", "other key"])
def test_the_next_helper_slip_stops_plainly_when_the_key_file_is_missing_or_another_key(trio, how):
    from gatekeeper import copy as copy_mod
    trio.gk["laptop"].close()
    copy = Copy.open(trio.dirs["laptop"])
    book, _ = copy_mod_load(copy)
    current = book.current(HELPER["laptop"])
    key_file = copy.keys_dir / f"{HELPER['laptop']}.key"
    key_file.unlink()
    if how == "other key":
        copy_mod.create_helper_key(copy, HELPER["laptop"])
    files, keys_now = slip_files(copy.root), sorted(p.name for p in copy.keys_dir.iterdir())
    with pytest.raises(start.StartError) as e:
        start.helper_slip_job(copy, HELPER["laptop"], current)
    assert "key file" in str(e.value) and "Nothing was signed or changed" in str(e.value) and "\n" not in str(e.value)
    assert slip_files(copy.root) == files and sorted(p.name for p in copy.keys_dir.iterdir()) == keys_now
    if how == "missing":
        assert not key_file.exists()          # no new key was made


def fake_up(copy_root, shared="x"):
    """A stand-in process that `up_pid` takes for this copy's `up` (the stop rule's two checks)."""
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)", "gatekeeper", "up",
                             str(copy_root), "--shared", shared], start_new_session=True)
    (Path(copy_root) / "state.json").write_text(json.dumps({"up": True, "pid": proc.pid}))
    import threading
    threading.Thread(target=proc.wait, daemon=True).start()     # reaped as init would, so it is not left a zombie
    return proc


def test_stop_up_stops_this_copys_up_by_the_stop_rule_and_waits_for_it(tmp_path):
    home = start.Home(tmp_path / "kit")
    home.copy.mkdir(parents=True)
    proc = fake_up(home.copy)
    try:
        assert start.up_pid(home.copy) == proc.pid
        start.stop_up(home)
        proc.wait(10)
        assert start.pid_gone(proc.pid)
    finally:
        if proc.poll() is None:
            proc.kill()


def test_stop_up_says_how_to_carry_on_when_the_process_is_not_that_up(tmp_path):
    home = start.Home(tmp_path / "kit")
    home.copy.mkdir(parents=True)
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"], start_new_session=True)
    try:
        (home.copy / "state.json").write_text(json.dumps({"up": True, "pid": other.pid}))
        with pytest.raises(start.StartError, match="new slip is not in force until you .*--stop"):
            start.stop_up(home)
        assert other.poll() is None           # nothing was signalled
    finally:
        other.kill()


def test_run_restarts_a_running_up_only_when_a_slip_was_installed_in_the_run():
    import inspect
    src = inspect.getsource(start.run)
    assert "if up is not None and jobs:" in src and src.index("stop_up(home)") < src.index("start_up(home, copy, helper, project)")


def test_a_bigger_file_the_copy_took_from_a_teammate_is_nothing_to_do_in_start(tmp_path, monkeypatch):
    home, key, newer = old_kinds_copy(tmp_path)
    bigger = tmp_path / "memo.toml"
    bigger.write_text(memo_text())
    gk = Gatekeeper.open(home.copy)
    assert gk.upgrade_kinds(bigger.read_bytes(), keys.load_private_key(key, "pw")).outcome == "accepted"
    gk.close()
    monkeypatch.setattr(start, "TEAM_KINDS", newer)       # the repo's file is the smaller one
    assert start.pending_upgrade(home) is None and start.check_copy(home, "jonathan-laptop", None) is True


def test_a_bigger_file_the_copy_took_is_already_in_force_for_the_command_and_exit_0(tmp_path, capsys):
    home, key, newer = old_kinds_copy(tmp_path)
    bigger = tmp_path / "memo.toml"
    bigger.write_text(memo_text())
    gk = Gatekeeper.open(home.copy)
    assert gk.upgrade_kinds(bigger.read_bytes(), keys.load_private_key(key, "pw")).outcome == "accepted"
    gk.close()
    before = (home.copy / "changes.jsonl").read_bytes()
    capsys.readouterr()
    assert cli.main(["kinds-upgrade", str(home.copy), "--kinds", str(newer), "--key", str(key)]) == 0
    assert "already in force" in capsys.readouterr().out
    assert (home.copy / "changes.jsonl").read_bytes() == before


def test_a_bigger_file_the_copy_took_is_already_in_force_for_the_owners_own_upgrade(tmp_path):
    home, key, newer = old_kinds_copy(tmp_path)
    owner = keys.load_private_key(key, "pw")
    gk = Gatekeeper.open(home.copy)
    assert gk.upgrade_kinds(memo_text().encode(), owner).outcome == "accepted"
    before = (home.copy / "changes.jsonl").read_bytes()
    out = gk.upgrade_kinds(newer.read_bytes(), owner)
    gk.close()
    assert out.outcome == "invalid" and out.headline == "already in force"
    assert (home.copy / "changes.jsonl").read_bytes() == before


def test_labels_read_the_whole_log_when_an_upgrade_comment_holds_u2028(trio):
    from gatekeeper import labels
    text = newer_text().replace("# a teammate who can sign", "# pasted from the\u2028wiki: a teammate who can sign", 1)
    assert upgrade(trio, text=text).outcome == "accepted"
    trio.item("laptop", "Agent", "agent-laptop-after", name="a", tool="t")
    log = trio.dirs["laptop"] / "changes.jsonl"
    assert "\u2028" in log.read_text(encoding="utf-8")
    assert len(labels.read_log(log)) == log.read_bytes().count(b"\n")


def test_the_team_file_is_the_union_of_main_and_the_rights_branch():
    """The merged `kinds/team.toml` only adds to `main`'s file and to the rights branch's file as each
    was before the two met, and holds every kind, link, signed entry and draft of both."""
    fixtures = REPO / "tests" / "fixtures"
    main_side = kinds_mod.load(fixtures / "team-main-before-rights-merge.toml")
    rights_side = kinds_mod.load(fixtures / "team-rights-branch-before-main-merge.toml")
    merged = kinds_mod.load(TEAM_FILE)
    for old in (main_side, rights_side):
        assert kindsupgrade.problems(old, merged) == []
        assert not set(old.fields) - set(merged.fields)
        assert not set(old.links) - set(merged.links)
        assert old.signed_kinds <= merged.signed_kinds and old.signed_links <= merged.signed_links
        assert set(old.drafts.items()) <= set(merged.drafts.items())
    assert {"Overturn", "Rights", "Ask", "AskAnswer", "Session", "Decided"} <= set(merged.fields)
    assert {"OVERTURNS", "ASKED", "DECIDED"} <= set(merged.links)
