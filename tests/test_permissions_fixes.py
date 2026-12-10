"""Fixes after the review of the permission layer (docs/permissions.md)."""

import json
import re
import shutil
import subprocess
import sys
from argparse import Namespace
from pathlib import Path

import pytest
import relate

from gatekeeper import cli, permissions
from gatekeeper.actions import RemoveItem
from gatekeeper.copy import Copy
from gatekeeper.demo_seed import seed
from gatekeeper.gatekeeper import Gatekeeper, GatekeeperError
from gatekeeper.permissions import line_props, project_permissions
from gatekeeper.slips import slip_views
from gatekeeper.sync import pull
from gatekeeper.store import slip_item_id, slipline_item_id

from test_cli import home, run, two  # noqa: F401  (fixtures and the CLI runner)
from test_gatekeeper import copy_dir, hand_edit, owner, seed as seed_gk  # noqa: F401
from test_permissions import DEMO, cloud_text, demo_book
from gatekeeper import keys
from test_sync import C, L, kinds, tampered_removal, world  # noqa: F401


# ---- 1. slip-install shows the new slip in the graph ---------------------------------------

@pytest.fixture
def perm_owner():
    return keys.generate_keypair()


@pytest.fixture
def projected(store, tmp_path, perm_owner):
    seed(store)
    project_permissions(store._conn, slip_views(demo_book(tmp_path, perm_owner)))
    return store


def v2_cloud_slip(two_root, tmp_path, home_dir, *, drop="edit own Task (status)"):
    """A signed version 2 of the cloud helper's slip (same key and copy line), without `drop`."""
    old = next((two_root / "cloud" / "slips").glob("cloud-helper.v1.*.toml")).read_text()
    new = old.replace("version = 1", "version = 2").replace(f'  "{drop}",\n', "")
    assert new != old.replace("version = 1", "version = 2")
    f = tmp_path / "cloud-helper.toml"
    f.write_text(new)
    r = run(home_dir, "slip-sign", f, "--key", tmp_path / "k" / "owner.key")
    assert r.returncode == 0, r.stderr
    return f


def test_slip_install_shows_the_new_slip_in_the_graph_at_once(two, home, tmp_path):
    before = run(home, "may", two / "laptop", "cloud-helper")
    assert "slip version 1" in before.stdout and "edit status on tasks it created" in before.stdout
    f = v2_cloud_slip(two, tmp_path, home)
    r = run(home, "slip-install", two / "laptop", f)
    assert r.returncode == 0, r.stderr
    assert "graph will show" not in r.stdout
    after = run(home, "may", two / "laptop", "cloud-helper")
    assert after.stdout.splitlines()[0] == "cloud-helper (slip version 2) may:"
    assert "edit status on tasks it created" not in after.stdout
    # the old version is kept as history, and the copy still starts
    assert re.search(r"^slip cloud-helper: version 2$", run(home, "status", two / "laptop").stdout, re.M)


def test_slip_install_while_a_gatekeeper_holds_the_copy_says_so(two, home, tmp_path):
    f = v2_cloud_slip(two, tmp_path, home)
    with Gatekeeper.open(two / "laptop", lock_attempts=2, lock_wait=0.05) as gk:
        r = run(home, "slip-install", two / "laptop", f)
        assert r.returncode == 0, r.stderr
        lines = [ln for ln in r.stdout.splitlines() if "All-Nighter" in ln]
        assert lines == ["All-Nighter is running on this copy: it reads slips only when it starts, "
                         "so restart it for the new slip to count and show in the graph"]
        gk.reload_slips()
    assert "cloud-helper (slip version 2) may:" in run(home, "may", two / "laptop",
                                                        "cloud-helper").stdout


def test_slip_install_while_up_holds_the_copy_says_no_restart(two, home, tmp_path):
    f = v2_cloud_slip(two, tmp_path, home)
    copy_root = two / "laptop"
    # a stand-in process whose command line reads `gatekeeper up <copy> --shared ...`
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)",
                             "gatekeeper", "up", str(copy_root), "--shared", str(two / "shared")])
    try:
        (copy_root / "state.json").write_text(json.dumps({"up": True, "pid": proc.pid}))
        with Gatekeeper.open(copy_root, lock_attempts=2, lock_wait=0.05):
            r = run(home, "slip-install", copy_root, f)
        assert r.returncode == 0, r.stderr
        lines = [ln for ln in r.stdout.splitlines() if "All-Nighter" in ln]
        assert lines == ["All-Nighter is running on this copy: it takes the new slip in, and shows "
                         "it in the graph, within one sync round (no restart)"]
    finally:
        proc.kill()
        proc.wait()


def test_up_holds_the_copy_whatever_way_the_path_is_spelled(two, tmp_path, monkeypatch):
    copy_root = two / "laptop"
    link = tmp_path / "link-to-laptop"
    link.symlink_to(copy_root)
    # `up` was started with the copy named through a link; the check is by real path
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)",
                             "gatekeeper", "up", str(link), "--shared", str(two / "shared")])
    try:
        (copy_root / "state.json").write_text(json.dumps({"up": True, "pid": proc.pid}))
        monkeypatch.chdir(copy_root.parent)
        assert cli._up_holds(Path(copy_root.name))           # a relative path
        assert cli._up_holds(copy_root)
        assert cli._up_holds(link)
        assert not cli._up_holds(two / "cloud")              # another copy
        (copy_root / "state.json").write_text(json.dumps({"up": False, "pid": proc.pid}))
        assert not cli._up_holds(copy_root)                  # the stop rule's checks still apply
        (copy_root / "state.json").write_text(json.dumps({"up": True, "pid": 1}))
        assert not cli._up_holds(copy_root)                  # another process
    finally:
        proc.kill()
        proc.wait()


# ---- 2. who-may names a remover only if the real check would allow it ----------------------

def book_with(tmp_path, owner, **slips):
    return demo_book(tmp_path, owner,
                     [(f"{h}-v2.toml", t) for h, t in slips.items()])


def laptop_text(version, extra):
    text = (DEMO / "laptop-helper.toml").read_text().replace("version = 1", f"version = {version}")
    return text.replace("\n]", "\n" + "".join(f'  "{x}",\n' for x in extra) + "]")


def removers(store, item_id):
    return {g["helper"] for g in store.who_may_change(item_id)["grants"] if g["verb"] == "remove"}


def test_a_remove_line_without_unlink_lines_is_not_listed(tmp_path, perm_owner, store):
    seed(store)
    book = book_with(tmp_path, perm_owner,
                     **{"cloud-helper": cloud_text(2, ["remove Decision"])})
    project_permissions(store._conn, slip_views(book))
    assert "cloud-helper" not in removers(store, "decision-email-login")
    verdict = book.check("cloud-helper", RemoveItem("decision-email-login"),
                         store.facts_for(RemoveItem("decision-email-login")))
    assert not verdict.allowed


def test_laptop_helper_with_remove_decision_is_listed(tmp_path, perm_owner, store):
    seed(store)
    book = book_with(tmp_path, perm_owner,
                     **{"laptop-helper": laptop_text(2, ["remove Decision"])})
    project_permissions(store._conn, slip_views(book))
    assert removers(store, "decision-email-login") == {"laptop-helper"}
    assert book.check("laptop-helper", RemoveItem("decision-email-login"),
                      store.facts_for(RemoveItem("decision-email-login"))).allowed
    # the CodeArea has links in from decisions, rules and tasks: no one may remove it
    assert removers(store, "area-auth") == set()


VARIANTS = {
    "demo": {},
    "laptop remove Decision": {"laptop-helper": laptop_text(2, ["remove Decision"])},
    "laptop remove CodeArea": {"laptop-helper": laptop_text(2, ["remove CodeArea"])},
    "laptop remove Rule, Decision, own Note": {"laptop-helper": laptop_text(
        2, ["remove Rule", "remove own Note", "remove Decision"])},
    "cloud remove Decision only": {"cloud-helper": cloud_text(2, ["remove Decision"])},
    "cloud remove own Task and unlink it": {"cloud-helper": cloud_text(
        2, ["remove own Task", "unlink Task TOUCHES CodeArea"])},
    "cloud remove Task, no unlink": {"cloud-helper": cloud_text(2, ["remove Task"])},
}


@pytest.mark.parametrize("name", sorted(VARIANTS))
def test_who_may_remove_agrees_with_the_real_check_for_every_item(name, tmp_path, perm_owner, store):
    seed(store)
    book = book_with(tmp_path, perm_owner, **VARIANTS[name])
    project_permissions(store._conn, slip_views(book))
    items = [r["id"] for r in store._conn.execute(
        "MATCH (n) WHERE n.created_by IS NOT NULL RETURN n.id AS id").fetchall()]
    assert len(items) == 9
    for item_id in items:
        facts = store.facts_for(RemoveItem(item_id))
        expect = {h for h in ("cloud-helper", "laptop-helper")
                  if book.check(h, RemoveItem(item_id), facts).allowed}
        assert removers(store, item_id) == expect, (name, item_id)


def test_a_history_link_to_a_system_item_does_not_block_a_remover(tmp_path, perm_owner, store):
    seed(store)
    store._conn.execute("MATCH (d {id: 'decision-email-login'}) "
                        "CREATE (:Refusal {id: 'refusal-x-1'})-[:TOUCHED]->(d)")
    book = book_with(tmp_path, perm_owner, **{"laptop-helper": laptop_text(
        2, ["remove Decision"])})
    project_permissions(store._conn, slip_views(book))
    assert removers(store, "decision-email-login") == {"laptop-helper"}


def test_the_query_is_one_statement_with_the_remove_rule_inside_it():
    assert ";" not in permissions.WHO_MAY_CHANGE
    assert "NOT EXISTS" in permissions.WHO_MAY_CHANGE and "'unlink'" in permissions.WHO_MAY_CHANGE


# ---- 3. an id clash in the real graph is a plain refused start -----------------------------

def clash(copy_root):
    hand_edit(copy_root, "CREATE (:Task {id: 'kind-task', created_by: 'x'})")


def test_an_id_clash_in_the_real_graph_refuses_the_start_in_plain_words(copy_dir):
    with Gatekeeper.open(copy_dir) as g:
        seed_gk(g)
    clash(copy_dir)
    for _ in range(2):  # the second try proves the copy lock was released
        with pytest.raises(GatekeeperError, match="does not match the change log.*Rebuild"):
            Gatekeeper.open(copy_dir, lock_attempts=2, lock_wait=0.05)
    assert not isinstance(GatekeeperError("x"), ValueError)


def test_an_id_clash_in_the_real_graph_is_one_plain_line_on_serve(two, home):
    clash(two / "laptop")
    r = run(home, "serve", two / "laptop", "--helper", L, stdin="")
    assert r.returncode == 1 and r.stdout == ""
    assert "Traceback" not in r.stderr and len(r.stderr.strip().splitlines()) == 1
    assert "does not match the change log" in r.stderr and "Rebuild" in r.stderr


# ---- 4. who-may prints from columns only ---------------------------------------------------

def test_who_may_returns_the_link_columns(projected):
    grants = projected.who_may_change("decision-email-login")["grants"]
    link = next(g for g in grants if g["text"] == "link Decision APPLIES_TO CodeArea")
    assert (link["verb"], link["link"], link["from_kind"], link["to_kind"]) == (
        "link", "APPLIES_TO", "Decision", "CodeArea")
    edit = next(g for g in grants if g["verb"] == "edit")
    assert edit["kind"] == "Decision" and edit["fields"] == ["status", "text", "title"]


def test_who_may_prints_from_columns_not_from_line_text(two, home, capsys, monkeypatch):
    hand_edit(two / "laptop",
              "MATCH (l:SlipLine) SET l.text = 'zzz ' + l.text")  # text no longer parses
    monkeypatch.setattr(permissions, "safe_line_props",
                        lambda t: pytest.fail("the CLI parsed line text"))
    monkeypatch.setattr(permissions, "line_props",
                        lambda t: pytest.fail("the CLI parsed line text"))
    assert cli.cmd_who_may(Namespace(dir=two / "laptop", item_id="decision-email-login",
                                     show_query=False)) == 0
    out = capsys.readouterr().out
    assert "  link decisions to code areas (APPLIES_TO)" in out
    assert "  unlink notes from decisions (ABOUT)" in out
    assert "  edit status, text, title on decisions" in out


# ---- 5. a decision never reads the graph's permission items --------------------------------

def edit_layer_through_the_running_gatekeeper(gk, helper, *lines):
    """TEST HELPER: write an ALLOWS link and SlipLine items into the running gatekeeper's own
    store connection, as a lying layer: the helper's current slip appears to allow `lines`."""
    def run_in_writer():
        conn = gk._store._conn
        for text in lines:
            props = line_props(text)
            line_id = slipline_item_id(helper, 99, text)
            conn.execute("MATCH (h:Helper {name: $h})-[:CURRENT_SLIP]->(s:Slip) "
                         "CREATE (l:SlipLine {id: $id}) SET l += $props CREATE (s)-[:ALLOWS]->(l)",
                         {"h": helper, "id": line_id, "props": props})
            permissions.link_line(conn, line_id, props)
    gk._call(run_in_writer)


LYING = ("remove Decision", "unlink Decision APPLIES_TO CodeArea")


def test_a_lying_graph_changes_no_decision_locally(copy_dir):
    with Gatekeeper.open(copy_dir) as g:
        seed_gk(g)
        edit_layer_through_the_running_gatekeeper(g, C, *LYING)
        # the lie took: the graph now says the cloud helper may remove the decision
        assert "cloud-helper" in removers(_Reader(g), "decision-email-login")
        out = g.submit(C, {"action": "remove_item", "item_id": "decision-email-login"})
        assert out.outcome == "refused", out
        assert "decision-email-login" in {i["id"] for i in g.snapshot()["items"]}


class _Reader:
    """Lets `removers` ask a running gatekeeper's store (on its writer thread)."""
    def __init__(self, gk):
        self.gk = gk

    def who_may_change(self, item_id):
        return self.gk._call(lambda: self.gk._store.who_may_change(item_id))


def test_a_lying_graph_changes_no_decision_on_receive(world):
    laptop, cloud, out = tampered_removal(world)
    edit_layer_through_the_running_gatekeeper(laptop, C, *LYING)
    assert "cloud-helper" in removers(_Reader(laptop), "decision-email-login")
    outs = pull(laptop, world.shared)
    assert kinds(outs) == ["refused"]
    assert "decision-email-login" in {i["id"] for i in laptop.snapshot()["items"]}


# ---- 7. status counts only what the projection owns as the permission layer ---------------

def test_status_counts_refusal_only_lines_in_the_main_counts(world):
    laptop, cloud, out = tampered_removal(world)
    assert kinds(pull(laptop, world.shared)) == ["refused"]
    snap = laptop.snapshot()
    laptop.close()
    items, links = snap["items"], snap["links"]
    allowed = {l[2] for l in links if l[1] == "ALLOWS"}
    lines = {i["id"] for i in items if i["labels"] == ["SlipLine"]}
    assert lines - allowed  # the two lines the refusal says are lacking
    main, main_links, layer_items, layer_links = cli._graph_counts(Path(world.laptop) / "graph")
    expect_layer = [i for i in items if i["labels"] in (["Kind"], ["Field"], ["Helper"], ["Slip"])
                    or i["id"] in allowed]
    assert layer_items == len(expect_layer)
    assert main["Refusal"] == 1 and main["SlipLine"] == len(lines - allowed) == 2
    assert main["Decision"] == 2
    assert sum(main.values()) + layer_items == len(items)
    assert main_links + layer_links == len(links)
    assert main_links >= 2 + 2 + 2  # LACKS, NEEDED, and the two lines' COVERS/FROM/TO links
    assert not {"Kind", "Field"} & set(main)


def test_layer_label_and_link_sets_live_in_permissions_only():
    root = Path(__file__).resolve().parent
    for f in ("test_sync.py", "test_gatekeeper.py", "test_actions.py"):
        assert '"HAS_FIELD"' not in (root / f).read_text()
    assert not hasattr(cli, "LAYER_KINDS") and not hasattr(cli, "LAYER_LINKS")
    assert set(permissions.LAYER_LABELS) == {"Helper", "Slip", "SlipLine", "Kind", "Field"}
    assert set(permissions.PROJECTED_LINKS) < set(permissions.LAYER_LINKS)
