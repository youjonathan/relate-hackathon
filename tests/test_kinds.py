"""The kinds loader, a copy's own kinds file, and a copy that runs on the team's kinds."""

import base64
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import unsigned_team_kinds
from gatekeeper import actions, keys, kinds, schema, sync
from gatekeeper.copy import Copy, CopyError, create_helper_key, init_copy, install_slip
from gatekeeper.gatekeeper import Gatekeeper, GatekeeperError
from gatekeeper.slips import SlipError, parse_grant, parse_slip, sign_slip
from gatekeeper.store import same_snapshot

REPO = Path(__file__).resolve().parent.parent
SHOP_FILE = REPO / "kinds" / "shop.toml"
REAL_TEAM_FILE = REPO / "kinds" / "team.toml"
TEAM_FILE = unsigned_team_kinds()  # the team's kinds without [signed]; see conftest

GOOD = """
name = "tiny"
add_only = false
[kinds.Thing]
fields = ["title"]
named_by = "title"
[kinds.Other]
fields = ["text"]
[links]
POINTS_AT = [["Thing", "Other"], ["Thing", "Thing"]]
"""


# ---- the loader ------------------------------------------------------------------

def test_load_a_good_file():
    k = kinds.loads(GOOD.encode(), "tiny.toml")
    assert k.name == "tiny" and k.add_only is False
    assert k.fields == {"Thing": {"title"}, "Other": {"text"}}
    assert k.named_by == {"Thing": "title"}
    assert k.links == {"POINTS_AT": {("Thing", "Other"), ("Thing", "Thing")}}
    assert len(k.sha256) == 64


def test_loaded_kinds_cannot_be_changed():
    k = kinds.loads(GOOD.encode())
    with pytest.raises(Exception):
        k.name = "x"
    with pytest.raises(TypeError):
        k.fields["New"] = frozenset()
    with pytest.raises(TypeError):
        k.links["NEW"] = frozenset()


def test_shop_file_loads_as_the_schema_constants():
    shop = kinds.load(SHOP_FILE)
    assert schema.KINDS == shop.fields and schema.LINKS == shop.links
    assert shop.name == "shop" and shop.add_only is False and not shop.named_by


def test_team_file_loads():
    team = kinds.load(REAL_TEAM_FILE)
    assert team.name == "team" and team.add_only is True
    assert len(team.fields) == 41 and len(team.links) == 67
    assert team.named_by == {"File": "path", "Person": "name", "Dependency": "name"}
    assert team.signed_kinds == {"Idea", "Version", "Person", "Demo", "DemoStep", "Run", "Event",
                                 "ScoringLine", "RequiredItem", "Answers", "Mark", "LineKinds", "Judgment",
                                 "Overturn", "Rights", "RightsLine", "RightsClass", "AskAnswer",
                                 "Question", "Option", "Pick"}
    assert len(team.signed_links) == 53
    assert dict(team.drafts) == {"Ask": "AskAnswer", "Card": "Judgment"}


def test_schema_lists_no_shop_kind():
    text = (REPO / "src" / "gatekeeper" / "schema.py").read_text()
    for name in ("Decision", "CodeArea", "APPLIES_TO", "Task"):
        assert name not in text


def test_system_links_follow_the_kinds():
    k = kinds.loads(GOOD.encode())
    assert k.system_links() == {"TOUCHED": {("Refusal", "Thing"), ("Refusal", "Other")},
                                "ON": {("Clash", "Thing"), ("Clash", "Other")}}
    assert schema.SYSTEM_LINKS["TOUCHED"] == {("Refusal", k) for k in schema.KINDS}
    assert schema.SYSTEM_LINKS["ON"] == {("Clash", k) for k in schema.KINDS}


def bad(*pairs):
    """GOOD with each (old, new) text swapped."""
    text = GOOD
    for old, new in pairs:
        assert old in text
        text = text.replace(old, new)
    return text


BAD_FILES = {
    "not toml": "this is = = not toml",
    "missing name": bad(('name = "tiny"\n', "")),
    "missing add_only": bad(("add_only = false\n", "")),
    "extra top-level key": bad(("add_only = false\n", "add_only = false\nowner = 1\n")),
    "name not lowercase": bad(('"tiny"', '"Tiny"')),
    "name not a string": bad(('"tiny"', "3")),
    "add_only not a bool": bad(("add_only = false", 'add_only = "no"')),
    "kind name not an identifier": bad(("[kinds.Other]", '[kinds."my kind"]'),
                                       ('["Thing", "Other"]', '["Thing", "my kind"]')),
    "kind with an unknown key": bad(('[kinds.Other]\nfields = ["text"]',
                                     '[kinds.Other]\nfields = ["text"]\ncolour = "red"')),
    "kind without fields": bad(('[kinds.Other]\nfields = ["text"]', "[kinds.Other]")),
    "named kind with a second field": bad(('fields = ["title"]\nnamed_by', 'fields = ["title", "note"]\nnamed_by')),
    "kind name with an underscore": bad(("[kinds.Other]", "[kinds.Oth_er]"),
                                        ('["Thing", "Other"]', '["Thing", "Oth_er"]')),
    "kind name over 20 characters": bad(("[kinds.Other]", "[kinds.Aaaaaaaaaabbbbbbbbbbc]"),
                                        ('["Thing", "Other"]', '["Thing", "Aaaaaaaaaabbbbbbbbbbc"]')),
    "kind name matching a system kind by capitals": bad(("[kinds.Other]", "[kinds.HELPER]"),
                                                        ('["Thing", "Other"]', '["Thing", "HELPER"]')),
    "field name not an identifier": bad(('["text"]', '["a b"]')),
    "reserved field id": bad(('["text"]', '["id"]')),
    "reserved field created_by": bad(('["text"]', '["created_by"]')),
    "field repeated": bad(('["text"]', '["text", "text"]')),
    "named_by not a field": bad(('named_by = "title"', 'named_by = "other"')),
    "system kind name": bad(("[kinds.Other]", "[kinds.Refusal]"),
                            ('["Thing", "Other"]', '["Thing", "Refusal"]')),
    "link name not an identifier": bad(("POINTS_AT", '"POINTS AT"')),
    "system link name": bad(("POINTS_AT", "UNDER")),
    "link name TOUCHED": bad(("POINTS_AT", "TOUCHED")),
    "link pair names a kind not in the file": bad(('["Thing", "Other"]', '["Thing", "Nope"]')),
    "link pair not two kinds": bad(('["Thing", "Other"]', '["Thing"]')),
    "link pair holds a list": bad(('[["Thing", "Other"], ["Thing", "Thing"]]',
                                   '[[["Thing"], "Thing"]]')),
    "link pair holds a number": bad(('["Thing", "Other"]', '["Thing", 3]')),
    "kind names differ only in capitals": bad(("[kinds.Other]", "[kinds.THING]"),
                                              ('["Thing", "Other"]', '["Thing", "THING"]')),
    "field names differ only in capitals": bad(('["text"]', '["text", "Text"]')),
    "kind with an empty field list": bad(('[kinds.Other]\nfields = ["text"]',
                                          '[kinds.Other]\nfields = []')),
    "link pair repeated": bad(('["Thing", "Thing"]', '["Thing", "Other"]')),
    "links not a list of pairs": bad(('[["Thing", "Other"], ["Thing", "Thing"]]', '"x"')),
}


@pytest.mark.parametrize("rule", BAD_FILES)
def test_bad_file_is_refused_naming_file_and_problem(rule):
    with pytest.raises(kinds.KindsError) as e:
        kinds.loads(BAD_FILES[rule].encode(), "my-kinds.toml")
    message = str(e.value)
    assert message.startswith("my-kinds.toml: ") and len(message) > len("my-kinds.toml: ")


def test_a_file_that_is_not_utf8_or_not_there(tmp_path):
    with pytest.raises(kinds.KindsError, match="bad.toml"):
        kinds.loads(b"\xff\xfe", "bad.toml")
    with pytest.raises(kinds.KindsError, match="nothing.toml"):
        kinds.load(tmp_path / "nothing.toml")


# ---- a copy's own kinds file -----------------------------------------------------

@pytest.fixture
def owner(tmp_path):
    priv, pub = keys.generate_keypair()
    keys.save_public_key(pub, tmp_path / "owner.pub")
    return priv, tmp_path / "owner.pub"


def test_copy_gets_the_shop_by_default(tmp_path, owner):
    root = init_copy(tmp_path / "c", "c", owner[1])
    assert (root / "kinds.toml").read_bytes() == SHOP_FILE.read_bytes()
    assert f'kinds_sha256 = "{kinds.load(SHOP_FILE).sha256}"' in (root / "copy.toml").read_text()
    assert Copy.open(root).kinds.name == "shop"


def test_copy_with_the_teams_kinds(tmp_path, owner):
    root = init_copy(tmp_path / "c", "c", owner[1], TEAM_FILE)
    assert (root / "kinds.toml").read_bytes() == TEAM_FILE.read_bytes()
    copy = Copy.open(root)
    assert copy.kinds.name == "team" and "Choice" in copy.kinds.fields


def test_copy_made_before_kinds_files_uses_the_shop(tmp_path, owner):
    root = init_copy(tmp_path / "c", "c", owner[1])
    (root / "kinds.toml").unlink()
    (root / "copy.toml").write_text('name = "c"\n')
    copy = Copy.open(root)
    assert copy.kinds is schema.SHOP
    with Gatekeeper.open(root) as gk:
        assert gk.copy.kinds.name == "shop"


def test_a_bad_kinds_file_makes_no_copy(tmp_path, owner):
    bad_file = tmp_path / "bad.toml"
    bad_file.write_text(bad(("add_only = false\n", "")))
    with pytest.raises(CopyError, match="bad.toml"):
        init_copy(tmp_path / "c", "c", owner[1], bad_file)
    assert not (tmp_path / "c").exists()
    with pytest.raises(CopyError, match="nothing.toml"):
        init_copy(tmp_path / "c", "c", owner[1], tmp_path / "nothing.toml")


def test_one_changed_byte_refuses_to_start(tmp_path, owner):
    root = init_copy(tmp_path / "c", "c", owner[1], TEAM_FILE)
    path = root / "kinds.toml"
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(CopyError, match="changed"):
        Copy.open(root)
    with pytest.raises(GatekeeperError, match="changed"):
        Gatekeeper.open(root)


def test_a_missing_kinds_file_or_missing_sha_refuses(tmp_path, owner):
    root = init_copy(tmp_path / "c", "c", owner[1], TEAM_FILE)
    saved = (root / "kinds.toml").read_bytes()
    (root / "kinds.toml").unlink()
    with pytest.raises(CopyError, match="changed"):
        Copy.open(root)
    (root / "kinds.toml").write_bytes(saved)
    (root / "copy.toml").write_text('name = "c"\n')
    with pytest.raises(CopyError, match="changed"):
        Copy.open(root)


# ---- a copy that runs on the team's kinds ----------------------------------------

LAPTOP, CLOUD = "laptop-helper", "cloud-helper"

ALLOW = ['add Choice (title, text)', 'add Version (sentence, reason)',
         'link Choice PART_OF Version', 'link Choice PART_OF Choice']
HELPER_KEYS = {LAPTOP: keys.generate_keypair(), CLOUD: keys.generate_keypair()}
HELPER_COPY = {LAPTOP: "laptop", CLOUD: "cloud"}


def team_slip(helper, allow=ALLOW) -> str:
    pub = base64.b64encode(keys._raw(HELPER_KEYS[helper][1])).decode("ascii")
    lines = ",\n".join(f'  "{g}"' for g in allow)
    return (f'helper = "{helper}"\nversion = 1\nkey = "{pub}"\ncopy = "{HELPER_COPY[helper]}"\n'
            f"allow = [\n{lines},\n]\n")


def team_copy(tmp_path, owner, name, kinds_file=TEAM_FILE, allow=ALLOW):
    """A copy on `kinds_file` holding both helpers' slips and the private key of its own."""
    root = init_copy(tmp_path / name, name, owner[1], kinds_file)
    copy = Copy.open(root)
    for helper in (LAPTOP, CLOUD):
        data = team_slip(helper, allow).encode()
        path = tmp_path / f"{name}-{helper}.toml"
        path.write_bytes(data)
        sign_slip(path, owner[0], copy.kinds)
        install_slip(copy, data, Path(str(path) + ".sig").read_text())
    own = LAPTOP if HELPER_COPY[LAPTOP] == name else CLOUD
    copy.keys_dir.mkdir(exist_ok=True)
    os.chmod(copy.keys_dir, 0o700)
    keys.save_private_key(HELPER_KEYS[own][0], copy.keys_dir / f"{own}.key")
    return root


def add(item_id, kind, **fields):
    return {"action": "add_item", "item_id": item_id, "kind": kind, "fields": fields}


def link(link_name, a, b):
    return {"action": "add_link", "link": link_name, "from_id": a, "to_id": b}


@pytest.fixture
def team(tmp_path, owner):
    return team_copy(tmp_path, owner, "laptop")


def test_the_shops_signing_refuses_team_lines(tmp_path, owner):
    slip = tmp_path / "s.toml"
    slip.write_text('helper = "h"\nversion = 1\nallow = ["add Choice (title)"]\n')
    with pytest.raises(SlipError, match="unknown kind"):
        sign_slip(slip, owner[0])
    sign_slip(slip, owner[0], kinds.load(TEAM_FILE))


def test_team_slip_lines_parse():
    team = kinds.load(TEAM_FILE)
    g = parse_grant("add Choice (title)", team)
    assert (g.verb, g.kind, g.fields) == ("add", "Choice", ("title",))
    assert parse_grant("link Choice PART_OF Version", team).link == "PART_OF"
    with pytest.raises(SlipError):
        parse_grant("add Task (title)", team)
    with pytest.raises(SlipError):
        parse_grant("link Choice PART_OF Idea", team)
    with pytest.raises(SlipError):
        parse_grant("add Choice (title)")  # the shop has no Choice


def test_team_copy_serves_team_kinds_and_refuses_shop_kinds(team):
    with Gatekeeper.open(team) as gk:
        assert gk.slip_errors == []
        out = gk.submit(LAPTOP, add("version-laptop-1", "Version", sentence="by text", reason="r"))
        assert out.outcome == "accepted", out
        assert gk.submit(LAPTOP, add("choice-laptop-1", "Choice", title="Reminders",
                                     text="t")).outcome == "accepted"
        assert gk.submit(LAPTOP, link("PART_OF", "choice-laptop-1", "version-laptop-1")).outcome == "accepted"
        task = gk.submit(LAPTOP, add("task-laptop-1", "Task", title="x"))
        assert task.outcome == "invalid" and "unknown kind" in task.reason
        wrong = gk.submit(LAPTOP, link("PART_OF", "version-laptop-1", "choice-laptop-1"))
        assert wrong.outcome == "invalid"
        # a Choice's slip has no grant for a Person: refused by the slip, not invalid
        assert gk.submit(LAPTOP, {"action": "add_if_absent", "kind": "Person",
                                  "fields": {"name": "Maya"}}).outcome == "refused"
        before = gk.snapshot()
    assert {i["id"] for i in before["items"] if "Choice" in i["labels"]} == {"choice-laptop-1"}


def test_rebuild_and_restart_give_the_same_graph(team):
    with Gatekeeper.open(team) as gk:
        gk.submit(LAPTOP, add("version-laptop-1", "Version", sentence="s", reason="r"))
        gk.submit(LAPTOP, add("choice-laptop-1", "Choice", title="t", text="x"))
        gk.submit(LAPTOP, link("PART_OF", "choice-laptop-1", "version-laptop-1"))
        before = gk.snapshot()
    with Gatekeeper.open(team) as gk:  # a restart replays the log and must agree
        assert same_snapshot(gk.snapshot(), before)
    Gatekeeper.rebuild(team)
    with Gatekeeper.open(team) as gk:
        assert same_snapshot(gk.snapshot(), before)


def test_two_team_copies_sync_both_ways(tmp_path, owner):
    laptop = team_copy(tmp_path, owner, "laptop")
    cloud = team_copy(tmp_path, owner, "cloud")
    shared = tmp_path / "shared"
    shared.mkdir()
    with Gatekeeper.open(laptop) as a, Gatekeeper.open(cloud) as b:
        assert a.submit(LAPTOP, add("version-laptop-1", "Version", sentence="s", reason="r")).outcome == "accepted"
        assert b.submit(CLOUD, add("choice-cloud-1", "Choice", title="t", text="x")).outcome == "accepted"
        for gk in (a, b, a):
            for o in sync.sync(gk, shared):
                assert o.outcome in ("received", "skipped"), o
        assert b.submit(CLOUD, link("PART_OF", "choice-cloud-1", "version-laptop-1")).outcome == "accepted"
        for gk in (b, a):
            for o in sync.sync(gk, shared):
                assert o.outcome in ("received", "skipped"), o
        assert same_snapshot(a.snapshot(), b.snapshot())
        ids = {i["id"] for i in a.snapshot()["items"] if "Version" in i["labels"]
               or "Choice" in i["labels"]}
        assert ids == {"version-laptop-1", "choice-cloud-1"}


def test_a_copy_checks_arrivals_by_its_own_kinds_file(tmp_path, owner):
    """The cloud's kinds file gives Choice only a title, so the laptop's Choice with a text
    field is refused on arrival there, and the laptop's own copy accepts it."""
    narrow = tmp_path / "narrow.toml"
    narrow.write_text(TEAM_FILE.read_text().replace(
        '[kinds.Choice]\nfields = ["title", "text"]', '[kinds.Choice]\nfields = ["title"]'))
    assert narrow.read_text() != TEAM_FILE.read_text()
    laptop = team_copy(tmp_path, owner, "laptop")
    cloud = team_copy(tmp_path, owner, "cloud", narrow,
                      ["add Choice (title)", "add Version (sentence, reason)"])
    shared = tmp_path / "shared"
    shared.mkdir()
    with Gatekeeper.open(laptop) as a, Gatekeeper.open(cloud) as b:
        assert a.submit(LAPTOP, add("choice-laptop-1", "Choice", title="t",
                                    text="x")).outcome == "accepted"
        assert a.submit(LAPTOP, add("choice-laptop-2", "Choice", title="t")).outcome == "accepted"
        sync.export_records(a, shared)
        outcomes = sync.pull(b, shared)
        assert [o.outcome for o in outcomes] == ["refused", "received"]
        ids = {i["id"] for i in b.snapshot()["items"] if "Choice" in i["labels"]}
        assert ids == {"choice-laptop-2"}


# ---- the command line ------------------------------------------------------------

def cli(home, *args, stdin=""):
    env = {**os.environ, "HOME": str(home), "PYTHONPATH": str(REPO / "src"),
           "DO_NOT_TRACK": "1"}
    return subprocess.run([sys.executable, "-m", "gatekeeper", *map(str, args)],
                          cwd=REPO, env=env, input=stdin, capture_output=True, text=True,
                          timeout=120)


def test_cli_team_copy_end_to_end(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    key = tmp_path / "k" / "owner.key"
    assert cli(home, "owner-init", "--key", key, "--no-passphrase").returncode == 0
    pub = key.parent / "owner.pub"
    copy_dir = tmp_path / "copy"
    r = cli(home, "copy-init", copy_dir, "--name", "laptop", "--owner-pub", pub,
            "--kinds", TEAM_FILE)
    assert r.returncode == 0, r.stderr
    copy = Copy.open(copy_dir)
    keys.save_private_key(HELPER_KEYS[LAPTOP][0], copy.keys_dir / f"{LAPTOP}.key")
    slip = tmp_path / "slip.toml"
    slip.write_text(team_slip(LAPTOP))
    # the shop's kinds refuse to sign it; the team's file signs it
    assert cli(home, "slip-sign", slip, "--key", key).returncode == 1
    r = cli(home, "slip-sign", slip, "--key", key, "--kinds", TEAM_FILE)
    assert r.returncode == 0, r.stderr
    r = cli(home, "slip-install", copy_dir, slip)
    assert r.returncode == 0, r.stderr

    requests = "\n".join(json.dumps(x) for x in [
        add("version-laptop-1", "Version", sentence="s", reason="r"),
        add("choice-laptop-1", "Choice", title="t", text="x"),
        link("PART_OF", "choice-laptop-1", "version-laptop-1"),
        add("task-laptop-1", "Task", title="x")]) + "\n"
    r = cli(home, "serve", copy_dir, "--helper", LAPTOP, stdin=requests)
    assert r.returncode == 0, r.stderr
    outcomes = [json.loads(line)["outcome"] for line in r.stdout.splitlines()]
    assert outcomes == ["accepted", "accepted", "accepted", "invalid"]

    status = cli(home, "status", copy_dir)
    assert status.returncode == 0, status.stderr
    assert "kinds: team, 41 kinds" in status.stdout and "Choice" in status.stdout
    may = cli(home, "may", copy_dir, LAPTOP)
    assert may.returncode == 0, may.stderr
    assert "add choices (text, title)" in may.stdout
    assert "link choices to versions (PART_OF)" in may.stdout
    who = cli(home, "who-may", copy_dir, "choice-laptop-1")
    assert who.returncode == 0, who.stderr
    assert "choice-laptop-1 (Choice" in who.stdout
    assert cli(home, "rebuild", copy_dir).returncode == 0
    assert cli(home, "compare", copy_dir, copy_dir).returncode == 0

    path = copy_dir / "kinds.toml"
    path.write_bytes(path.read_bytes() + b"#")
    for command in (("status", copy_dir), ("serve", copy_dir, "--helper", LAPTOP),
                    ("may", copy_dir, LAPTOP), ("rebuild", copy_dir)):
        r = cli(home, *command)
        assert r.returncode == 1 and r.stderr.count("\n") == 1, (command, r.stderr)
        assert "kinds.toml changed after this copy was made" in r.stderr


# ---- the [drafts] table ------------------------------------------------------------------------

DRAFTS_BASE = """
name = "tiny"
add_only = false
[kinds.Card]
fields = ["question"]
[kinds.Judgment]
fields = ["answer"]
[links]
ANSWERS = [["Judgment", "Card"]]
[signed]
kinds = ["Judgment"]
links = [["ANSWERS", "Judgment", "Card"]]
"""


def test_a_drafts_table_is_read_into_kinds():
    k = kinds.loads((DRAFTS_BASE + '[drafts]\nCard = "Judgment"\n').encode(), "tiny.toml")
    assert dict(k.drafts) == {"Card": "Judgment"}
    with pytest.raises(TypeError):
        k.drafts["Judgment"] = "Card"  # read-only


def test_a_file_without_a_drafts_table_has_no_drafts():
    assert dict(kinds.loads(DRAFTS_BASE.encode(), "tiny.toml").drafts) == {}
    assert dict(kinds.load(SHOP_FILE).drafts) == {}


@pytest.mark.parametrize("table, words", [
    ('Ghost = "Judgment"', "drafts names 'Ghost', which is not a kind in this file"),
    ('Card = "Ghost"', "accepted by 'Ghost', which is not a kind in this file"),
    ('Judgment = "Judgment"', "drafts names Judgment, which is under [signed]"),
    ('Card = "Card"', "accepted by Card, which is not under [signed]"),
    ('Card = 5', "accepted by 5, which is not a kind name"),
])
def test_a_wrong_drafts_table_is_refused_with_a_plain_reason(table, words):
    with pytest.raises(kinds.KindsError, match="tiny.toml") as e:
        kinds.loads((DRAFTS_BASE + "[drafts]\n" + table + "\n").encode(), "tiny.toml")
    assert words in str(e.value)


def test_drafts_must_be_a_table():
    with pytest.raises(kinds.KindsError, match="drafts"):
        kinds.loads((DRAFTS_BASE.replace("[kinds.Card]", 'drafts = ["Card"]\n[kinds.Card]', 1)).encode(), "tiny.toml")


def test_a_draft_kind_needs_a_signed_table_to_name_its_accepting_kind():
    no_signed = DRAFTS_BASE.split("[signed]")[0]
    with pytest.raises(kinds.KindsError, match="not under \\[signed\\]"):
        kinds.loads((no_signed + '[drafts]\nCard = "Judgment"\n').encode(), "tiny.toml")
