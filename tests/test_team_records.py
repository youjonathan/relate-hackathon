"""Team records are only ever added; ids carry the laptop's name; a file is named by its
path; times come from the record. Two copies on the team's kinds: laptop and cloud."""

import json
import re
from pathlib import Path

import pytest

from conftest import unsigned_team_kinds
from gatekeeper import actions, keys
from gatekeeper.actions import InvalidAction
from gatekeeper.copy import Copy, init_copy, install_slip
from gatekeeper.gatekeeper import Gatekeeper, GatekeeperError
from gatekeeper.kinds import load
from gatekeeper.records import canonical, make_record
from gatekeeper.schema import ITEM_ID
from gatekeeper.slips import SlipError, parse_grant
from gatekeeper.sync import export_records, pull, sync
from gatekeeper.store import Store, refusal_id_for

KINDS = unsigned_team_kinds()  # the team's kinds without [signed]; see conftest
TEAM_TEXT = KINDS.read_text()
TEAM = load(KINDS)
L, C = "laptop-agent", "cloud-agent"
ALLOW = [
    "add Idea (title, text)", "add Version (sentence, reason)", "add Choice (title, text)",
    "add Work (title)", "add File (path)", "add Heard (at)", "add Agent (name, tool)",
    "link Version OF Idea", "link Work SERVES Choice", "link Work CHANGED File",
    "link Heard OF Version", "link Agent HEARD Heard",
]
PATH = "src/clipboard/store.py"


def slip_text(helper, copy, public_key, tmp, allow=ALLOW):
    pub = Path(tmp) / f"{helper}.pub"
    keys.save_public_key(public_key, pub)
    key = pub.read_text().strip()
    pub.unlink()
    lines = "".join(f'  "{a}",\n' for a in allow)
    return (f'helper = "{helper}"\nversion = 1\nkey = "{key}"\ncopy = "{copy}"\n'
            f"allow = [\n{lines}]\n").encode()


class World:
    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.owner, owner_pub = keys.generate_keypair()
        keys.save_public_key(owner_pub, tmp_path / "owner.pub")
        self.keys = {L: keys.generate_keypair(), C: keys.generate_keypair()}
        self.shared = tmp_path / "shared"
        self.shared.mkdir()
        self.laptop = self.make_copy("laptop", L)
        self.cloud = self.make_copy("cloud", C)
        self._open = []

    def make_copy(self, name, holds, copy_name=None):
        root = init_copy(self.tmp / name, name, self.tmp / "owner.pub", KINDS)
        copy = Copy.open(root)
        for helper, home in ((L, "laptop"), (C, "cloud")):
            data = slip_text(helper, home, self.keys[helper][1], self.tmp)
            install_slip(copy, data, keys.sign(self.owner, data))
        keys.save_private_key(self.keys[holds][0], copy.keys_dir / f"{holds}.key")
        return root

    def open(self, root):
        gk = Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05)
        self._open.append(gk)
        return gk

    def forge(self, helper, copy, seq, action, at="2026-11-28T10:00:00Z", seen=None):
        return make_record(seq, copy, helper, at, action, self.keys[helper][0], seen or {})

    def close_all(self):
        for gk in self._open:
            gk.close()


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    yield w
    w.close_all()


def items(gk, kind=None):
    return [i for i in gk.snapshot()["items"] if kind is None or kind in i["labels"]]


def write_shared(world, name, records):
    path = world.shared / f"{name}.jsonl"
    path.write_text("".join(canonical(r).decode() + "\n" for r in records))


def add_idea(gk, helper, **kw):
    return gk.submit(helper, {"action": "add_item", "kind": "Idea",
                              "fields": {"title": "copies", "text": "paste by tap"}, **kw})


# ---- 1. only ever added ---------------------------------------------------------------

def test_edit_remove_and_unlink_are_invalid_locally(world):
    laptop = world.open(world.laptop)
    a = add_idea(laptop, L)
    assert a.outcome == "accepted"
    w = laptop.submit(L, {"action": "add_item", "kind": "Work", "fields": {"title": "t"}})
    assert w.outcome == "accepted"
    for request in (
            {"action": "edit_field", "item_id": a.item_id, "field": "title", "value": "x",
             "last_seen": "copies"},
            {"action": "remove_item", "item_id": a.item_id},
            {"action": "remove_link", "link": "OF", "from_id": a.item_id, "to_id": w.item_id}):
        out = laptop.submit(L, request)
        assert out.outcome == "invalid", out
        assert out.reason == "team records are only ever added."
    assert len(items(laptop, "Idea")) == 1


def test_a_slip_with_an_edit_remove_or_unlink_line_is_rejected_naming_the_line():
    for line in ("edit Idea (title)", "edit own Idea (title)", "remove Idea",
                 "unlink Version OF Idea"):
        with pytest.raises(SlipError) as e:
            parse_grant(line, TEAM)
        assert f'bad line "{line}"' in str(e.value)
        assert "only ever added" in str(e.value)
    assert parse_grant("add Idea (title)", TEAM).verb == "add"
    assert parse_grant("link Version OF Idea", TEAM).verb == "link"
    assert parse_grant("edit Task (status)").verb == "edit"  # the shop's kinds as before


def test_a_signed_slip_with_an_edit_line_is_not_installed(world):
    data = slip_text("laptop-agent", "laptop", world.keys[L][1], world.tmp,
                     ALLOW + ["edit Idea (title)"])
    with pytest.raises(SlipError, match='bad line "edit Idea \\(title\\)"'):
        install_slip(Copy.open(world.laptop), data, keys.sign(world.owner, data))


def test_arriving_edit_remove_and_unlink_are_refused_with_a_refusal_item(world):
    cloud, laptop = world.open(world.cloud), world.open(world.laptop)
    idea = f"idea-cloud-{'a' * 8}"
    work = f"work-cloud-{'b' * 8}"
    acts = [
        {"action": "add_item", "kind": "Idea", "item_id": idea, "fields": {"title": "t"}},
        {"action": "add_item", "kind": "Work", "item_id": work, "fields": {"title": "w"}},
        {"action": "add_link", "link": "SERVES", "from_id": work, "to_id": idea},
        {"action": "edit_field", "item_id": idea, "field": "title", "value": "x",
         "last_seen": "t"},
        {"action": "remove_link", "link": "SERVES", "from_id": work, "to_id": idea},
        {"action": "remove_item", "item_id": work},
    ]
    # the third is not allowed by kinds (Work SERVES Choice); use a real pair instead
    acts[2] = {"action": "add_item", "kind": "Choice", "item_id": f"choice-cloud-{'c' * 8}",
               "fields": {"title": "c"}}
    acts[4] = {"action": "remove_link", "link": "SERVES", "from_id": work,
               "to_id": f"choice-cloud-{'c' * 8}"}
    write_shared(world, "cloud", [world.forge(C, "cloud", n, a) for n, a in enumerate(acts, 1)])
    outs = pull(laptop, world.shared)
    assert [o.outcome for o in outs] == ["received"] * 3 + ["refused"] * 3
    for o in outs[3:]:
        assert o.reason == "team records are only ever added."
    ids = {i["id"] for i in items(laptop)}
    assert {refusal_id_for("cloud", n) for n in (4, 5, 6)} <= ids
    why = laptop.why_refused(refusal_id_for("cloud", 4))
    assert why["step"] == "invalid"
    assert {i["id"] for i in items(laptop, "Idea")} == {idea}
    assert items(laptop, "Idea")[0]["fields"]["title"] == "t"


# ---- 2. ids carry the laptop's name ---------------------------------------------------

def test_new_ids_carry_the_copy_name_and_fit_the_id_rule():
    one = actions.new_item_id("Idea", "laptop")
    assert re.fullmatch(r"idea-laptop-[0-9a-f]{8}", one)
    assert one != actions.new_item_id("Idea", "laptop")
    longest_kind, longest_copy = "A" * 20, "x" * 30
    for kind in ("Idea", "Heard", longest_kind):
        for name in ("a", "laptop", longest_copy, "a-b-c"):
            made = actions.new_item_id(kind, name)
            assert ITEM_ID.fullmatch(made) and made.startswith(f"{kind.lower()}-{name}-")
    assert actions.new_item_id("Work", "laptop") != actions.new_item_id("Heard", "laptop")


def test_a_copy_name_over_30_characters_is_refused_by_copy_init(tmp_path):
    from gatekeeper.copy import CopyError
    _, pub = keys.generate_keypair()
    keys.save_public_key(pub, tmp_path / "owner.pub")
    init_copy(tmp_path / "ok", "x" * 30, tmp_path / "owner.pub", KINDS)
    with pytest.raises(CopyError, match="at most 30"):
        init_copy(tmp_path / "long", "x" * 31, tmp_path / "owner.pub", KINDS)


def test_the_three_collisions_are_closed():
    # kind part has no hyphen: `Work_log` on `x` and `Work` on `log-x` once both made work-log-x-...
    with pytest.raises(Exception, match="letters and digits"):
        from gatekeeper.kinds import loads
        loads(TEAM_TEXT.replace("[kinds.Work]", "[kinds.Work_log]").replace(
            '["Work", "Choice"]', '["Work_log", "Choice"]').replace(
            '["Agent", "Work"]', '["Agent", "Work_log"]').replace(
            '["Work", "File"]', '["Work_log", "File"]').encode(), "t.toml")
    # the suffix has no hyphen: copy `laptop` cannot make an id that belongs to `laptop-a`
    act = actions.AddItem("Idea", "idea-laptop-a-1234", {"title": "t"})
    with pytest.raises(InvalidAction):
        actions.validate(act, TEAM, "laptop")
    actions.validate(act, TEAM, "laptop-a")
    # and the other copy's own names are still refused
    with pytest.raises(InvalidAction):
        actions.validate(actions.AddItem("Idea", "idea-laptop-1", {"title": "t"}), TEAM,
                         "laptop-a")


def test_add_if_absent_for_a_kind_clashing_with_a_reserved_prefix_is_refused():
    act = actions.AddIfAbsent("File", {"path": "p"}, "helper-" + "0" * 16)
    with pytest.raises(InvalidAction):
        actions.validate(act, TEAM, "laptop")


def test_made_ids_carry_each_copys_name(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    a, b = add_idea(laptop, L), add_idea(cloud, C)
    assert re.fullmatch(r"idea-laptop-[0-9a-f]{8}", a.item_id)
    assert re.fullmatch(r"idea-cloud-[0-9a-f]{8}", b.item_id)


def test_a_local_add_item_with_an_id_that_lacks_this_copys_name_is_invalid(world):
    laptop = world.open(world.laptop)
    for bad in ("idea-cloud-12345678", "idea-1", "work-laptop-1", "idea-laptopx-1"):
        out = add_idea(laptop, L, item_id=bad)
        assert out.outcome == "invalid", bad
        assert "idea-laptop-" in out.reason
    assert add_idea(laptop, L, item_id="idea-laptop-mine").outcome == "accepted"


def test_an_arriving_add_item_with_the_other_copys_name_is_refused(world):
    laptop = world.open(world.laptop)
    good = {"action": "add_item", "kind": "Idea", "item_id": "idea-cloud-1",
            "fields": {"title": "t"}}
    bad = {**good, "item_id": "idea-laptop-1"}  # cloud's record using laptop's name
    other = {**good, "item_id": "idea-2"}
    write_shared(world, "cloud", [world.forge(C, "cloud", n, a)
                                  for n, a in enumerate((good, bad, other), 1)])
    outs = pull(laptop, world.shared)
    assert [o.outcome for o in outs] == ["received", "refused", "refused"]
    assert {i["id"] for i in items(laptop, "Idea")} == {"idea-cloud-1"}
    assert laptop.why_refused(refusal_id_for("cloud", 2))["step"] == "invalid"


def test_the_shops_copies_keep_accepting_any_valid_id(tmp_path):
    from gatekeeper.kinds import shop
    action = actions.AddItem("Task", "task-7", {"title": "t"})
    actions.validate(action, shop(), "laptop")


# ---- 3. a file is named by its path ----------------------------------------------------

def file_request(path=PATH):
    return {"action": "add_if_absent", "kind": "File", "fields": {"path": path}}


def test_the_id_comes_from_the_path_the_same_everywhere():
    import hashlib
    want = "file-" + hashlib.sha256(PATH.encode()).hexdigest()[:16]
    assert actions.named_item_id("File", {"path": PATH}, TEAM) == want
    act = actions.from_dict(file_request(), TEAM)
    assert act.item_id == want
    assert actions.to_dict(act) == file_request()
    assert actions.from_dict(file_request(), TEAM) == act
    assert actions.named_item_id("File", {"path": "other"}, TEAM) != want
    assert ITEM_ID.fullmatch(want)


def test_add_if_absent_is_for_named_kinds_only_and_add_item_is_not(world):
    laptop = world.open(world.laptop)
    out = laptop.submit(L, {"action": "add_if_absent", "kind": "Idea",
                            "fields": {"title": "x"}})
    assert out.outcome == "invalid"
    out = laptop.submit(L, {"action": "add_item", "kind": "File", "item_id": "file-laptop-1",
                            "fields": {"path": "a"}})
    assert out.outcome == "invalid" and "add_if_absent" in out.reason
    out = laptop.submit(L, {"action": "add_if_absent", "kind": "File", "fields": {}})
    assert out.outcome == "invalid"
    out = laptop.submit(L, {**file_request(), "item_id": "file-x"})
    assert out.outcome == "invalid"
    assert items(laptop, "File") == []


def test_add_if_absent_adds_once_and_the_second_is_accepted_and_changes_nothing(world):
    laptop = world.open(world.laptop)
    first = laptop.submit(L, file_request())
    second = laptop.submit(L, file_request())
    assert first.outcome == second.outcome == "accepted"
    assert "already there" in second.reason and "already there" not in first.reason
    assert first.item_id == second.item_id
    files = items(laptop, "File")
    assert len(files) == 1
    assert files[0]["fields"] == {"path": PATH}  # no created_by
    assert (first.seq, second.seq) == (1, 2)  # both are signed and logged


def test_it_is_granted_by_the_add_line_only(world):
    data = slip_text(L, "laptop", world.keys[L][1], world.tmp,
                     [a for a in ALLOW if "File" not in a or "link" in a])
    copy = Copy.open(world.laptop)
    data2 = data.replace(b"version = 1", b"version = 2")
    install_slip(copy, data2, keys.sign(world.owner, data2))
    laptop = world.open(world.laptop)
    out = laptop.submit(L, file_request())
    assert out.outcome == "refused"
    assert out.missing == ("add File (path)",)


def test_two_copies_adding_the_same_path_end_identical(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    a, b = laptop.submit(L, file_request()), cloud.submit(C, file_request())
    assert a.outcome == b.outcome == "accepted" and a.item_id == b.item_id
    for gk in (laptop, cloud, laptop):
        assert {o.outcome for o in sync(gk, world.shared)} <= {"received", "skipped"}
    sync(cloud, world.shared)
    assert len(items(laptop, "File")) == len(items(cloud, "File")) == 1
    assert laptop.snapshot() == cloud.snapshot()


def test_it_replays_the_same_on_restart_and_rebuild(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    laptop.submit(L, file_request())
    cloud.submit(C, file_request())
    cloud.submit(C, file_request("src/other.py"))
    sync(laptop, world.shared)
    sync(cloud, world.shared)
    sync(laptop, world.shared)
    before = laptop.snapshot()
    laptop.close()
    again = world.open(world.laptop)  # a restart replays the log and checks the graph
    assert again.snapshot() == before
    again.close()
    Gatekeeper.rebuild(world.laptop, lock_attempts=2, lock_wait=0.05)
    rebuilt = world.open(world.laptop)
    assert rebuilt.snapshot() == before
    assert len(items(rebuilt, "File")) == 2


def test_an_arriving_add_if_absent_with_a_wrong_shape_is_refused(world):
    laptop = world.open(world.laptop)
    on_idea = {"action": "add_if_absent", "kind": "Idea", "fields": {"title": "x"}}
    no_path = {"action": "add_if_absent", "kind": "File", "fields": {"path": ""}}
    write_shared(world, "cloud", [world.forge(C, "cloud", n, a)
                                  for n, a in enumerate((on_idea, no_path), 1)])
    outs = pull(laptop, world.shared)
    assert [o.outcome for o in outs] == ["refused", "refused"]


def test_a_refusal_of_an_add_if_absent_points_at_the_file(world):
    laptop = world.open(world.laptop)
    data = slip_text(C, "cloud", world.keys[C][1], world.tmp, ["add Idea (title)"])
    data = data.replace(b"version = 1", b"version = 2")
    install_slip(Copy.open(world.laptop), data, keys.sign(world.owner, data))
    laptop.reload_slips()
    write_shared(world, "cloud", [world.forge(C, "cloud", 1, file_request())])
    outs = pull(laptop, world.shared)
    assert outs[0].outcome == "refused" and outs[0].missing == ("add File (path)",)
    want = actions.named_item_id("File", {"path": PATH}, TEAM)
    refusal = next(i for i in items(laptop, "Refusal")
                   if i["id"] == refusal_id_for("cloud", 1))
    assert refusal["fields"]["target_id"] == want


# ---- 4. times come from the record -----------------------------------------------------

def test_a_request_that_sets_at_is_invalid(world):
    laptop = world.open(world.laptop)
    out = laptop.submit(L, {"action": "add_item", "kind": "Work",
                            "fields": {"title": "t", "at": "2020-01-01T00:00:00Z"}})
    assert out.outcome == "invalid" and "at" in out.reason
    assert items(laptop, "Work") == []


def test_an_items_at_is_its_records_at_on_both_copies(world):
    laptop, cloud = world.open(world.laptop), world.open(world.cloud)
    out = laptop.submit(L, {"action": "add_item", "kind": "Work", "fields": {"title": "t"}})
    assert out.outcome == "accepted"
    record = laptop.own_records()[0]
    sync(laptop, world.shared)
    sync(cloud, world.shared)
    for gk in (laptop, cloud):
        work = items(gk, "Work")[0]
        assert work["fields"]["at"] == record["at"]
        assert work["fields"]["title"] == "t"
    assert laptop.snapshot() == cloud.snapshot()


def test_an_arriving_add_item_that_sets_at_is_refused(world):
    laptop = world.open(world.laptop)
    act = {"action": "add_item", "kind": "Heard", "item_id": "heard-cloud-1",
           "fields": {"at": "1999-01-01T00:00:00Z"}}
    write_shared(world, "cloud", [world.forge(C, "cloud", 1, act)])
    assert [o.outcome for o in pull(laptop, world.shared)] == ["refused"]
    assert items(laptop, "Heard") == []


def test_at_survives_a_restart_and_a_rebuild(world):
    laptop = world.open(world.laptop)
    laptop.submit(L, {"action": "add_item", "kind": "Heard", "fields": {}})
    before = laptop.snapshot()
    record = laptop.own_records()[0]
    assert items(laptop, "Heard")[0]["fields"]["at"] == record["at"]
    laptop.close()
    Gatekeeper.rebuild(world.laptop, lock_attempts=2, lock_wait=0.05)
    again = world.open(world.laptop)
    assert again.snapshot() == before


# ---- plain-English plurals ---------------------------------------------------------------

def test_plurals_read_naturally_for_the_teams_kinds():
    from gatekeeper.permissions import describe_line
    def say(kind):
        return describe_line({"verb": "add", "kind": kind, "fields": ["x"]})
    assert say("Work") == "add pieces of work (x)"
    assert say("Heard") == "add heard records (x)"
    assert say("File") == "add files (x)"
    assert say("Choice") == "add choices (x)"
    assert say("Idea") == "add ideas (x)"
    assert say("Task") == "add tasks (x)"


# ---- the refusal's missing lines use the copy's own kinds ----------------------------------

def test_a_refusal_on_arrival_matches_the_graph_after_a_restart(world):
    from gatekeeper.store import same_snapshot
    # the laptop's slip for the cloud agent lacks "add Idea (title, text)"
    narrow = [a for a in ALLOW if a != "add Idea (title, text)"]
    data = slip_text(C, "cloud", world.keys[C][1], world.tmp, narrow)
    data = data.replace(b"version = 1", b"version = 2")
    install_slip(Copy.open(world.laptop), data, keys.sign(world.owner, data))
    cloud = Gatekeeper.open(world.cloud, lock_attempts=2, lock_wait=0.05)
    world._open.append(cloud)
    # (the cloud's own gatekeeper accepts it; the laptop's newer slip does not)
    assert add_idea(cloud, C).outcome == "accepted"
    sync(cloud, world.shared)
    laptop = world.open(world.laptop)
    outs = pull(laptop, world.shared)
    assert [o.outcome for o in outs] == ["refused"] and outs[0].missing
    running = laptop.snapshot()
    from gatekeeper.store import slipline_item_id
    line_id = slipline_item_id(outs[0].helper, outs[0].slip_version, outs[0].missing[0])
    line = next(i for i in running["items"] if i["id"] == line_id)  # the slip version it names
    assert line["fields"].get("verb") == "add" and line["fields"].get("kind") == "Idea"
    laptop.close()
    again = world.open(world.laptop)
    assert same_snapshot(again.snapshot(), running)
