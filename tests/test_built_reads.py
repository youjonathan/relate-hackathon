"""What the other helpers built (`builtstate`): the libraries and files others added, the files both changed
and the pairs of the same kind, read from a real store of a team copy whose records went through the
gatekeeper. A software passkey signs the person's change (`passkeys.SoftwarePasskey`): the tests show the
reads work, not that a real passkey protects anyone."""

import time

import pytest

from gatekeeper import actions, builtstate, hooks, keys
from gatekeeper.copy import Copy, install_slip
from gatekeeper.kinds import load as load_kinds
from gatekeeper.pagedata import ReadOnlyConnection
from test_changes import L, JONATHAN, TEAM_FILE, World, first
from test_research_notes import helper_slip_text

KINDS = load_kinds(TEAM_FILE)
P1, P2 = "choice-laptop-laptoplink", "choice-laptop-history"
A, B, C, D = ("agent-laptop-a", "agent-laptop-b", "agent-laptop-c", "agent-laptop-d")
WA, WB, WD = "work-laptop-a", "work-laptop-b", "work-laptop-d"


def dep_id(name):
    return actions.named_item_id("Dependency", {"name": name}, KINDS)


def file_id(path):
    return actions.named_item_id("File", {"path": path}, KINDS)


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    data = helper_slip_text(L, "laptop", w.helper_keys[L][1], hooks.SLIP_LINES)
    install_slip(Copy.open(w.laptop), data, keys.sign(w.owner, data))
    yield w
    w.close_all()


class Team:
    """The copy's gatekeeper and a few helpers to write what a helper's hooks would."""

    def __init__(self, world):
        self.world = world
        self.gk = world.open(world.laptop)
        adds = [(P1, "version-laptop-v1", "Laptop link"), (P2, "version-laptop-v1", "History")]
        assert world.submit(self.gk, first(adds=adds)).outcome == "accepted"

    def put(self, request):
        out = self.gk.submit(L, request)
        assert out.outcome == "accepted", (request, out)

    def item(self, kind, id_, **fields):
        self.put({"action": "add_item", "kind": kind, "item_id": id_, "fields": fields})

    def link(self, name, a, b):
        self.put({"action": "add_link", "link": name, "from_id": a, "to_id": b})

    def agent(self, id_, name, person=True):
        self.item("Agent", id_, name=name, tool="claude")
        if person:
            self.link("WORKS_FOR", id_, self.person())

    def person(self):
        return self.read("MATCH (p:Person {name: $n}) RETURN p.id AS id", n=JONATHAN)[0]["id"]

    def work(self, id_, part, *agents):
        self.item("Work", id_, title="a task")
        self.link("SERVES", id_, part)
        for a in agents:
            self.link("TOOK", a, id_)

    def changed(self, work, path):
        fid = file_id(path)
        self.put({"action": "add_if_absent", "kind": "File", "fields": {"path": path}})
        self.link("CHANGED", work, fid)

    def created(self, work, path):
        self.changed(work, path)
        self.link("CREATED", work, file_id(path))

    def added(self, work, name):
        did = dep_id(name)
        self.put({"action": "add_if_absent", "kind": "Dependency", "fields": {"name": name}})
        self.link("ADDED", work, did)

    def read(self, statement, **params):
        return builtstate.run(self.conn(), statement, params)

    def conn(self):
        return ReadOnlyConnection(self.world.laptop / "graph")

    def at(self, work):
        return self.read("MATCH (w:Work {id: $i}) RETURN w.at AS at", i=work)[0]["at"]

    def facts(self, agent):
        conn = self.conn()
        try:
            return builtstate.facts_for(conn, agent)
        finally:
            conn.close()

    def pairs(self):
        conn = self.conn()
        try:
            return builtstate.same_kind(conn)
        finally:
            conn.close()


@pytest.fixture
def team(world):
    """Three Agents: A on Laptop link, B on History, and C, an inner helper that shares A's Work; a fourth,
    D, on Laptop link too. A added `pypi:sqlalchemy` and created `src/laptop_link_view.py`; A and B both changed
    `src/clipboard.py`. (`src/db.py`, a file of the database category, is made by the tests that want it.)"""
    t = Team(world)
    t.agent(A, "shop-1a2b3c4d")
    t.agent(B, "shop-5e6f7a8b", person=False)
    t.agent(C, "shop-1a2b3c4d (Explore)")
    t.agent(D, "shop-9c0d1e2f", person=False)
    t.work(WA, P1, A, C)
    t.work(WB, P2, B)
    t.work(WD, P1, D)
    t.added(WA, "pypi:sqlalchemy")
    t.created(WA, "src/laptop_link_view.py")
    t.changed(WA, "src/clipboard.py")
    t.changed(WB, "src/clipboard.py")
    return t


def test_the_store_has_the_new_kinds_and_a_slip_with_the_lines_accepted(team):
    assert team.read("MATCH (:Work)-[:ADDED]->(d:Dependency) RETURN d.name AS n") == [{"n": "pypi:sqlalchemy"}]
    assert team.read("MATCH (:Work)-[:CREATED]->(f:File) RETURN f.path AS p") == [{"p": "src/laptop_link_view.py"}]


def test_another_helpers_library_and_shared_file_reach_b(team):
    team.created(WA, "src/db.py")
    f = team.facts(B)
    assert list(f) == ["dependencies", "files", "same_file", "same_kind"]
    [dep] = f["dependencies"]
    assert dep == {"key": f"dep:{dep_id('pypi:sqlalchemy')}:{A}", "dep": dep_id("pypi:sqlalchemy"), "name": "sqlalchemy",
                   "manager": "pypi", "agent": A, "agent_name": "shop-1a2b3c4d", "person": JONATHAN, "parts": ["Laptop link"],
                   "at": team.at(WA)}
    [new] = f["files"]
    assert new == {"key": f"new:{file_id('src/db.py')}", "file": file_id("src/db.py"), "path": "src/db.py", "agent": A,
                   "agent_name": "shop-1a2b3c4d", "person": JONATHAN, "parts": ["Laptop link"], "at": team.at(WA),
                   "why": "category"}
    assert f["same_kind"] == []


def test_a_plain_file_on_another_part_is_not_told_but_is_to_a_helper_on_the_same_part(team):
    team.created(WA, "src/db.py")
    assert "src/laptop_link_view.py" not in [x["path"] for x in team.facts(B)["files"]]
    got = {x["path"]: x["why"] for x in team.facts(D)["files"]}
    assert got == {"src/db.py": "same part", "src/laptop_link_view.py": "same part"}
    assert [x["name"] for x in team.facts(D)["dependencies"]] == ["sqlalchemy"]


def test_a_config_like_file_is_told_across_parts_as_common(team):
    team.created(WA, "src/config.py")
    got = {x["path"]: x["why"] for x in team.facts(B)["files"]}
    assert got == {"src/config.py": "common"}


def test_an_inner_helper_shares_the_works_and_sees_nothing_of_its_session_as_an_other(team):
    f = team.facts(C)
    assert f["dependencies"] == [] and f["files"] == [] and f["same_kind"] == []
    assert all(x["agent"] != A for x in f["same_file"])
    team.created(WA, "src/db.py")
    assert team.facts(C)["files"] == []
    assert team.facts(A)["dependencies"] == []
    assert [(x["agent"], x["path"]) for x in team.facts(A)["same_file"]] == [(B, "src/clipboard.py")]
    # and B's view of A is the one Agent that owns the Work, the session's, never the inner helper
    assert {x["agent"] for x in team.facts(B)["dependencies"] + team.facts(B)["files"]} == {A}


def test_a_file_both_changed_is_in_same_file_for_both(team):
    [fa] = team.facts(A)["same_file"]
    [fb] = team.facts(B)["same_file"]
    assert fa == {"key": f"file:{file_id('src/clipboard.py')}:{B}", "file": file_id("src/clipboard.py"), "path": "src/clipboard.py",
                  "mine": ["Laptop link"], "agent": B, "agent_name": "shop-5e6f7a8b", "person": None, "parts": ["History"],
                  "at": team.at(WB)}
    assert fb["key"] == f"file:{file_id('src/clipboard.py')}:{A}" and fb["mine"] == ["History"]
    assert (fb["agent"], fb["person"], fb["parts"]) == (A, JONATHAN, ["Laptop link"])


def test_two_helpers_each_adding_to_a_manifest_hear_the_libraries_and_no_same_file_line(team):
    team.changed(WA, "requirements.txt")
    team.changed(WB, "requirements.txt")
    team.added(WB, "pypi:peewee")
    for agent, other in ((A, B), (B, A)):
        f = team.facts(agent)
        assert [x["path"] for x in f["same_file"]] == ["src/clipboard.py"]
        assert all(x["agent"] == other for x in f["same_file"])
    assert [d["name"] for d in team.facts(B)["dependencies"]] == ["sqlalchemy"]
    assert [x["category"] for x in team.facts(B)["same_kind"]] == ["database"]


def test_a_file_that_is_no_manifest_is_still_told_when_both_changed_it(team):
    team.changed(WA, "src/settings.py")
    team.changed(WB, "src/settings.py")
    assert sorted(x["path"] for x in team.facts(B)["same_file"]) == sorted(["src/clipboard.py", "src/settings.py"])
    for manifest in ("pyproject.toml", "web/package.json", "requirements/dev.txt"):
        team.changed(WA, manifest)
        team.changed(WB, manifest)
    assert sorted(x["path"] for x in team.facts(B)["same_file"]) == sorted(["src/clipboard.py", "src/settings.py"])


def things(*pairs):
    return [{"thing": t, "name": n, "kind": k} for t, n, k in sorted(pairs)]


def test_two_works_with_things_of_one_category_are_one_entry_for_each_and_one_in_the_team(team):
    team.created(WA, "src/db.py")
    team.added(WB, "pypi:peewee")
    key = f"same:database:{'|'.join(sorted((WA, WB)))}"
    [for_a] = team.facts(A)["same_kind"]
    [for_b] = team.facts(B)["same_kind"]
    assert for_a["key"] == for_b["key"] == key and for_a["category"] == "database"
    both_a = things((dep_id("pypi:sqlalchemy"), "sqlalchemy", "dependency"), (file_id("src/db.py"), "src/db.py", "file"))
    assert list(for_b) == ["key", "category", "mine", "theirs", "at"]
    assert for_b["mine"] == {"work": WB, "things": things((dep_id("pypi:peewee"), "peewee", "dependency")),
                             "parts": ["History"]}
    assert for_b["theirs"] == {"work": WA, "things": both_a, "parts": ["Laptop link"], "agent": A,
                               "agent_name": "shop-1a2b3c4d", "person": JONATHAN}
    assert for_a["mine"]["things"] == both_a and for_a["theirs"]["agent"] == B
    assert for_b["at"] == max(team.at(WA), team.at(WB))
    [pair] = team.pairs()
    assert list(pair) == ["key", "category", "a", "b", "at"] and pair["key"] == key and pair["at"] == for_b["at"]
    assert [pair["a"]["work"], pair["b"]["work"]] == sorted((WA, WB))
    assert {pair["a"]["agent"], pair["b"]["agent"]} == {A, B}
    assert team.facts(D)["same_kind"] == []
    # the inner helper shares A's Work, so it is on A's side of the entry
    assert len(team.facts(C)["same_kind"]) == 1


def test_a_library_on_one_side_and_a_file_on_the_other_is_no_pair(team):
    team.created(WB, "src/database.py")
    assert team.pairs() == [] and team.facts(A)["same_kind"] == [] and team.facts(B)["same_kind"] == []


def test_a_file_on_each_side_is_a_pair(team):
    team.created(WA, "src/auth/login.py")
    team.created(WB, "app/sign_in.tsx")
    [pair] = team.pairs()
    assert pair["category"] == "sign-in"
    assert {t["kind"] for t in pair["a"]["things"] + pair["b"]["things"]} == {"file"}


def test_different_categories_are_no_entry(team):
    team.added(WB, "pypi:requests")
    assert team.pairs() == [] and team.facts(B)["same_kind"] == []


def test_the_same_library_added_by_both_is_no_pair(team):
    team.added(WB, "pypi:sqlalchemy")
    assert team.facts(A)["same_kind"] == [] and team.facts(B)["same_kind"] == []
    assert team.pairs() == []
    assert [d["agent"] for d in team.facts(B)["dependencies"]] == [A]


def test_helpers_on_two_parts_with_plain_files_hear_nothing(world):
    t = Team(world)
    t.agent(A, "shop-1a2b3c4d")
    t.agent(B, "shop-5e6f7a8b", person=False)
    t.work(WA, P1, A)
    t.work(WB, P2, B)
    t.created(WA, "src/laptop_link_view.py")
    t.created(WB, "src/store.py")
    t.changed(WA, "src/laptop_link.py")
    t.changed(WB, "src/history.py")
    empty = {"dependencies": [], "files": [], "same_file": [], "same_kind": []}
    assert t.facts(A) == empty and t.facts(B) == empty
    assert t.pairs() == []


def test_an_unknown_agent_hears_what_others_set_up_before_it_came(team):
    f = team.facts("agent-laptop-new")
    assert [d["name"] for d in f["dependencies"]] == ["sqlalchemy"]
    assert f["files"] == [] and f["same_file"] == []
    team.created(WA, "src/db.py")
    assert [x["path"] for x in team.facts("agent-laptop-new")["files"]] == ["src/db.py"]


def test_newest_first(team):
    team.created(WA, "src/db.py")
    time.sleep(1.1)
    team.work("work-laptop-e", P1, "agent-laptop-d")
    team.added("work-laptop-e", "npm:pg")
    team.created("work-laptop-e", "src/auth/login.py")
    f = team.facts(B)
    assert [d["name"] for d in f["dependencies"]] == ["pg", "sqlalchemy"]
    assert [x["path"] for x in f["files"]] == ["src/auth/login.py", "src/db.py"]


def test_a_store_without_the_new_kinds_reads_as_nothing_built():
    def old(statement, params):
        if "Dependency" in statement or "CREATED" in statement:
            raise RuntimeError("no such label")
        return []
    assert builtstate.facts_for(old, "agent-x") == {"dependencies": [], "files": [], "same_file": [], "same_kind": []}
    assert builtstate.same_kind(old) == []


def test_a_shared_library_alone_is_no_entry_but_another_different_thing_makes_one(team):
    team.added(WB, "pypi:sqlalchemy")
    assert team.pairs() == []
    team.added(WB, "pypi:peewee")
    [pair] = team.pairs()
    assert len(pair["a"]["things"]) + len(pair["b"]["things"]) == 3


# ---- the reads on a made-up store (decisions 3, 4, 5 and 11) ----

def fake(agents, added=(), created=(), changed=()):
    """A connection answering the reads from rows. `agents`: (agent, person, work, part) tuples."""
    def conn(statement, params):
        if statement == builtstate.AGENT_WORKS:
            return [{"agent": a, "agent_name": f"name-{a}", "person": p, "work": w, "at": f"2026-12-06T10:00:0{i}Z",
                     "part": part, "part_title": f"title-{part}"} for i, (a, p, w, part) in enumerate(agents)]
        rows = {builtstate.ADDED: added, builtstate.CREATED: created, builtstate.CHANGED: changed}.get(statement)
        return [{"work": w, "thing": f"id:{n}", "name": n} for w, n in rows or ()]
    return conn


FIRST = [("a1", "jonathan", "w1", "p1")]   # the first session: Jonathan, Laptop link


def test_a_new_session_of_the_same_person_on_the_same_part_hears_nothing_of_the_first_and_makes_no_card():
    conn = fake(FIRST + [("a2", "jonathan", "w2", "p1")], added=[("w1", "pypi:sqlalchemy"), ("w2", "pypi:peewee")],
                changed=[("w1", "src/clipboard.py"), ("w2", "src/clipboard.py")])
    f = builtstate.facts_for(conn, "a2")
    assert f == {"dependencies": [], "files": [], "same_file": [], "same_kind": []}
    assert builtstate.same_kind(conn) == []


@pytest.mark.parametrize("second", [("a2", "matthew", "w2", "p1"), ("a2", "jonathan", "w2", "p2"), ("a2", None, "w2", "p1")])
def test_another_person_or_another_part_or_no_person_still_hears_and_pairs(second):
    conn = fake(FIRST + [second], added=[("w1", "pypi:sqlalchemy"), ("w2", "pypi:peewee")], changed=[("w1", "src/clipboard.py"), ("w2", "src/clipboard.py")])
    f = builtstate.facts_for(conn, "a2")
    assert [d["name"] for d in f["dependencies"]] == ["sqlalchemy"]
    assert [x["path"] for x in f["same_file"]] == ["src/clipboard.py"] and len(f["same_kind"]) == 1
    assert len(builtstate.same_kind(conn)) == 1


def test_an_agent_with_no_person_is_never_the_same_person():
    conn = fake([("a1", None, "w1", "p1"), ("a2", None, "w2", "p1")], added=[("w1", "pypi:sqlalchemy"), ("w2", "pypi:peewee")])
    assert len(builtstate.facts_for(conn, "a2")["same_kind"]) == 1 and len(builtstate.same_kind(conn)) == 1


def pair_of(x, y):
    """The pairs read from one library on each of two helpers of different people."""
    conn = fake([("a1", "jonathan", "w1", "p1"), ("a2", "matthew", "w2", "p2")], added=[("w1", x), ("w2", y)])
    both = builtstate.same_kind(conn)
    assert len(builtstate.facts_for(conn, "a1")["same_kind"]) == len(both)
    return both


@pytest.mark.parametrize("x, y", [("npm:prisma", "npm:@prisma/client"), ("npm:chart.js", "npm:react-chartjs-2"),
                                  ("npm:passport", "npm:passport-local"), ("pypi:sqlalchemy", "pypi:psycopg2-binary"),
                                  ("pypi:sqlalchemy", "pypi:redis"), ("npm:next-auth", "npm:@auth/core"),
                                  ("npm:@clerk/nextjs", "npm:@clerk/backend"), ("npm:@nivo/bar", "npm:@nivo/line")])
def test_things_that_go_together_or_have_another_role_are_no_pair(x, y):
    assert pair_of(x, y) == [] and pair_of(y, x) == []


@pytest.mark.parametrize("x, y", [("pypi:sqlalchemy", "pypi:peewee"), ("npm:pg", "npm:mysql2"), ("npm:next-auth", "npm:passport")])
def test_two_libraries_of_one_kind_and_role_are_a_pair(x, y):
    assert len(pair_of(x, y)) == 1


def test_a_library_and_a_created_file_are_no_pair_but_two_files_are():
    conn = fake([("a1", "jonathan", "w1", "p1"), ("a2", "matthew", "w2", "p2")], added=[("w1", "pypi:sqlalchemy")],
                created=[("w2", "src/models/db.py")])
    assert builtstate.same_kind(conn) == []
    conn = fake([("a1", "jonathan", "w1", "p1"), ("a2", "matthew", "w2", "p2")], created=[("w1", "src/auth/login.py"), ("w2", "app/sign_in.tsx")])
    assert len(builtstate.same_kind(conn)) == 1


@pytest.mark.parametrize("lock", ["package-lock.json", "poetry.lock", "web/yarn.lock", "go.sum"])
def test_lock_files_are_never_a_file_both_changed_nor_a_created_file_told(lock):
    conn = fake([("a1", "jonathan", "w1", "p1"), ("a2", "matthew", "w2", "p1")], changed=[("w1", lock), ("w2", lock)],
                created=[("w1", lock)])
    assert builtstate.facts_for(conn, "a2")["same_file"] == [] and builtstate.facts_for(conn, "a2")["files"] == []
    conn = fake([("a1", "jonathan", "w1", "p1"), ("a2", "matthew", "w2", "p1")], changed=[("w1", "src/a.py"), ("w2", "src/a.py")],
                created=[("w1", "src/b.py")])
    assert len(builtstate.facts_for(conn, "a2")["same_file"]) == 1 and len(builtstate.facts_for(conn, "a2")["files"]) == 1


def test_only_a_store_without_the_dependency_kind_reads_as_nothing_built():
    def old(statement, params):
        if statement in builtstate.KIND_READS:
            raise RuntimeError("no such label")
        return fake(FIRST)(statement, params)
    assert builtstate.facts_for(old, "a1") == {"dependencies": [], "files": [], "same_file": [], "same_kind": []}
    assert builtstate.same_kind(old) == []


def test_any_other_read_error_is_raised():
    def broken_everywhere(statement, params):
        raise RuntimeError("connection lost")

    def broken_one(statement, params):
        if statement == builtstate.CHANGED:
            raise RuntimeError("disk")
        return fake(FIRST)(statement, params)

    def broken_agents(statement, params):
        if statement == builtstate.AGENT_WORKS:
            raise RuntimeError("no agents")
        return []
    for conn in (broken_everywhere, broken_one, broken_agents):
        with pytest.raises(RuntimeError):
            builtstate.facts_for(conn, "a1")
        with pytest.raises(RuntimeError):
            builtstate.same_kind(conn)


def test_in_a_real_store_a_second_session_of_the_same_person_on_the_same_part_is_not_an_other(team):
    team.agent("agent-laptop-e", "shop-5a6b7c8d")   # Jonathan again, like a new session after /clear
    team.work("work-laptop-e", P1, "agent-laptop-e")
    team.added("work-laptop-e", "pypi:peewee")
    team.changed("work-laptop-e", "src/clipboard.py")
    f = team.facts("agent-laptop-e")
    assert f["dependencies"] == [] and f["files"] == [] and f["same_kind"] == []
    assert [x["agent"] for x in f["same_file"]] == [B]   # only B, who has no person, also changed src/clipboard.py
    assert team.facts(A)["dependencies"] == [] and team.pairs() == []
    assert {x["agent"] for x in team.facts(B)["dependencies"]} == {A, "agent-laptop-e"}


@pytest.mark.parametrize("x, y", [("src/db/pins.py", "src/db/history.py"), ("src/auth/login.py", "src/auth/signup.py"),
                                  ("migrations/001_pins.sql", "migrations/002_history.sql")])
def test_two_files_in_one_folder_or_with_no_word_of_their_own_are_no_pair(x, y):
    conn = fake([("a1", "jonathan", "w1", "p1"), ("a2", "matthew", "w2", "p2")], created=[("w1", x), ("w2", y)])
    assert builtstate.same_kind(conn) == [] and builtstate.facts_for(conn, "a1")["same_kind"] == []


def test_files_named_for_one_thing_pair_and_a_file_in_a_category_folder_is_still_told_as_shared():
    conn = fake([("a1", "jonathan", "w1", "p1"), ("a2", "matthew", "w2", "p2")], created=[("w1", "src/auth.py"), ("w2", "app/login.tsx")])
    assert len(builtstate.same_kind(conn)) == 1
    conn = fake([("a1", "jonathan", "w1", "p1"), ("a2", "matthew", "w2", "p2")], created=[("w2", "src/db/pins.py")])
    [shared] = builtstate.facts_for(conn, "a1")["files"]
    assert shared["path"] == "src/db/pins.py" and shared["why"] == "category"
