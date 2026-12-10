"""Three copies, laptop, cloud and phone, each writing its own records, end identical however the
records reach each of them (docs/sync.md: the waiting rule and the round-again pull); the labels
come out the same on every copy (docs/labels.md); the index on item names (docs/sync.md).

The passkeys are software passkeys (`passkeys.SoftwarePasskey`): they show the checks work, not
that a real passkey protects anyone."""

import json
import random
import shutil
from pathlib import Path

import pytest

from gatekeeper import cli, keys, labels, passkeys
from gatekeeper.changes import build_statement
from gatekeeper.copy import Copy, init_copy, install_slip, store_helper_key
from gatekeeper.gatekeeper import Gatekeeper
from gatekeeper.store import Store, same_snapshot
from gatekeeper.sync import export_records, pull
from test_changes import HELPER_ALLOW, ORIGIN, b64, helper_slip

REPO = Path(__file__).resolve().parent.parent
TEAM_FILE = REPO / "kinds" / "team.toml"
COPIES = ("laptop", "cloud", "phone")
PERSON = {"laptop": "jonathan", "cloud": "matthew", "phone": "emma"}
HELPER = {"laptop": "laptop-helper", "cloud": "cloud-helper", "phone": "phone-helper"}

V1, V2, V3 = "version-laptop-v1", "version-cloud-v2", "version-phone-v3"
IDEA = "idea-laptop-i1"


class Trio:
    """Laptop, cloud and phone copies on the team's kinds; Jonathan (laptop), Matthew (cloud) and Emma
    (phone) each hold a software passkey; each copy holds only its own helper's key."""

    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.owner, owner_pub = keys.generate_keypair()
        keys.save_public_key(owner_pub, tmp / "owner.pub")
        self.shared = tmp / "shared"
        self.shared.mkdir()
        self.passkey = {c: passkeys.SoftwarePasskey() for c in COPIES}
        self.carrier = {c: keys.generate_keypair() for c in COPIES}
        self.helper_key = {c: keys.generate_keypair() for c in COPIES}
        self.slips = []
        for c in COPIES:
            pk = self.passkey[c]
            person = (f'helper = "{PERSON[c]}"\nversion = 1\nkey = "{b64(self.carrier[c][1])}"\n'
                      f'copy = "{c}"\npasskey = "{passkeys.b64u_encode(pk.public_key_spki_der)}"\n'
                      f'credential = "{passkeys.b64u_encode(pk.credential_id)}"\n'
                      f'origin = "{ORIGIN}"\nallow = ["add Choice (text, title)"]\n').encode()
            self.slips += [person, helper_slip(HELPER[c], c, self.helper_key[c][1])]
        self.gk: dict[str, Gatekeeper] = {}
        self.dirs: dict[str, Path] = {}
        for c in COPIES:
            self.gk[c] = self.make(c, own=c)

    def make(self, name: str, own: str | None = None) -> Gatekeeper:
        """A new copy folder and its open gatekeeper. `own` names the copy whose keys it holds
        (none for a copy that only reads)."""
        root = init_copy(self.tmp / name, name, self.tmp / "owner.pub", TEAM_FILE)
        self.dirs[name] = root
        copy = Copy.open(root)
        for data in self.slips:
            install_slip(copy, data, keys.sign(self.owner, data))
        if own is not None:
            store_helper_key(copy, HELPER[own], self.helper_key[own][0])
            store_helper_key(copy, PERSON[own], self.carrier[own][0])
        return Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05)

    def close(self):
        for gk in self.gk.values():
            try:
                gk.close()
            except Exception:
                pass

    # -- writing --

    def do(self, copy: str, request: dict):
        out = self.gk[copy].submit(HELPER[copy], request)
        assert out.outcome == "accepted", out
        return out

    def item(self, copy, kind, item_id, **fields):
        self.do(copy, {"action": "add_item", "kind": kind, "item_id": item_id, "fields": fields})

    def link(self, copy, link, a, b):
        self.do(copy, {"action": "add_link", "link": link, "from_id": a, "to_id": b})

    def change(self, copy, text):
        pk = self.passkey[copy]
        out = self.gk[copy].submit_change(
            PERSON[copy], text, pk.assertion(text.encode("utf-8"), ORIGIN),
            passkeys.b64u_encode(pk.credential_id))
        assert out.outcome == "accepted", out

    def export_all(self):
        for c in COPIES:
            export_records(self.gk[c], self.shared)

    # -- reading, as a shared folder may deliver it --

    def pull(self, receiver: str, origins=None, fractions=None):
        """`receiver` pulls from an inbox that holds the first part of each named copy's file
        (all of every other copy's file if none is named)."""
        inbox = self.tmp / "inbox" / receiver
        shutil.rmtree(inbox, ignore_errors=True)
        inbox.mkdir(parents=True)
        for origin in (origins or [c for c in COPIES if c != receiver]):
            src = self.shared / f"{origin}.jsonl"
            if not src.exists():
                continue
            lines = src.read_text().splitlines(keepends=True)
            k = len(lines) if fractions is None else round(len(lines) * fractions[origin])
            (inbox / src.name).write_text("".join(lines[:k]))
        return pull(self.gk[receiver], inbox)


def weekend(trio: Trio, rng: random.Random | None, told: list):
    """The same weekend on every run: Jonathan, Matthew and Emma each sign, helpers do work and hear.
    With `rng`, extra pulls (some copy reads part of some files) happen between the steps; the
    pulls the story needs are always made."""
    def extra():
        if rng is None or rng.random() < 0.4:
            return
        receiver = rng.choice(COPIES)
        origins = [c for c in COPIES if c != receiver and rng.random() < 0.6] or None
        fractions = {c: rng.random() for c in COPIES}
        told.extend(trio.pull(receiver, origins, fractions))

    def forced(receiver, origins=None):
        told.extend(trio.pull(receiver, origins))

    extra()
    first = build_statement(
        "jonathan", "laptop", V1, IDEA, "copies are saved in an app", "the first plan", "", (), (),
        [("choice-laptop-backgroundsaver", V1, "Background saver"), ("choice-laptop-accountsignin", V1, "Account sign-in"),
         ("choice-laptop-copyalerts", "choice-laptop-backgroundsaver", "Copy alerts"),
         ("choice-laptop-history", V1, "History")], "Clipboard")
    trio.change("laptop", first)
    extra()
    trio.item("laptop", "Agent", "agent-laptop-a1", name="Jonathan's helper", tool="claude-code")
    trio.item("laptop", "Work", "work-laptop-w1", title="saver")
    trio.link("laptop", "SERVES", "work-laptop-w1", "choice-laptop-backgroundsaver")
    trio.link("laptop", "TOOK", "agent-laptop-a1", "work-laptop-w1")
    trio.export_all()
    extra()
    forced("cloud", ["laptop"])
    trio.item("cloud", "Agent", "agent-cloud-a1", name="Matthew's helper", tool="codex")
    trio.item("cloud", "Work", "work-cloud-w1", title="matching")
    trio.link("cloud", "SERVES", "work-cloud-w1", "choice-laptop-history")
    trio.link("cloud", "TOOK", "agent-cloud-a1", "work-cloud-w1")
    extra()
    trio.change("cloud", build_statement(
        "matthew", "cloud", V2, IDEA, "You paste earlier copies from the keyboard, not from an app.",
        "iOS does not let an app read the clipboard in the background", V1, ["choice-laptop-history"],
        ["choice-laptop-backgroundsaver", "choice-laptop-accountsignin"], [("choice-cloud-keyboardrow", V2, "Keyboard row")]))
    trio.export_all()
    extra()
    forced("phone")  # the cloud's file comes first: its change waits for the laptop's version
    trio.item("phone", "Agent", "agent-phone-a1", name="Emma's helper", tool="opencode")
    trio.item("phone", "Work", "work-phone-w1", title="Keyboard row")
    trio.link("phone", "SERVES", "work-phone-w1", "choice-cloud-keyboardrow")
    trio.link("phone", "TOOK", "agent-phone-a1", "work-phone-w1")
    extra()
    trio.item("phone", "Heard", "heard-phone-h1")
    trio.link("phone", "OF", "heard-phone-h1", V2)
    trio.link("phone", "HEARD", "agent-phone-a1", "heard-phone-h1")
    trio.item("phone", "Work", "work-phone-w2", title="matching again")
    trio.link("phone", "SERVES", "work-phone-w2", "choice-laptop-history")
    trio.link("phone", "TOOK", "agent-phone-a1", "work-phone-w2")
    extra()
    trio.change("phone", build_statement(
        "emma", "phone", V3, IDEA, "from the keyboard, with a menu bar list for the laptop",
        "some copies are private", V2, ["choice-laptop-history"], ["choice-cloud-keyboardrow"],
        [("choice-phone-voice", V3, "voice call")]))
    trio.export_all()
    extra()
    forced("laptop")
    trio.item("laptop", "Heard", "heard-laptop-h1")
    trio.link("laptop", "OF", "heard-laptop-h1", V2)
    trio.link("laptop", "HEARD", "agent-laptop-a1", "heard-laptop-h1")
    trio.item("laptop", "Work", "work-laptop-w2", title="texts again")
    trio.link("laptop", "SERVES", "work-laptop-w2", "choice-cloud-keyboardrow")
    trio.link("laptop", "TOOK", "agent-laptop-a1", "work-laptop-w2")
    trio.export_all()
    order = list(COPIES)
    for _ in range(4):  # everyone reads everything, a few rounds, in a mixed order
        if rng is not None:
            rng.shuffle(order)
        for c in order:
            told.extend(trio.pull(c))
        trio.export_all()


EXPECTED = {  # the label of each piece of work against version 2, the same in every run
    "work-laptop-w1": labels.BEFORE_CHANGE, "work-cloud-w1": labels.BEFORE_CHANGE,
    "work-phone-w1": labels.BEFORE_HEARD, "work-phone-w2": labels.AFTER_HEARD,
    "work-laptop-w2": labels.AFTER_HEARD,
}


def assert_identical(trio: Trio):
    snaps = {c: trio.gk[c].snapshot() for c in COPIES}
    assert same_snapshot(snaps["laptop"], snaps["cloud"])
    assert same_snapshot(snaps["laptop"], snaps["phone"])
    assert trio.gk["laptop"].positions().keys() == {"cloud", "phone"}


def assert_same_labels(trio: Trio):
    seen = []
    for c in COPIES:
        found = trio.gk[c].labels(V2)
        seen.append([(w.work, w.agent, w.label) for w in found.labels])
        assert found.coverage() == "all 5 pieces of work"
        for work, label in EXPECTED.items():
            assert trio.gk[c].label(work, V2) == label
    assert seen[0] == seen[1] == seen[2]


def run_weekend(tmp: Path, seed: int):
    tmp.mkdir(parents=True, exist_ok=True)
    trio = Trio(tmp)
    told: list = []
    weekend(trio, random.Random(seed), told)
    return trio, told


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    """24 runs of the weekend, each with its own seeded extra pulls: (seed, trio, everything
    told). Kept open for the tests below."""
    out = []
    for seed in range(24):
        trio, told = run_weekend(tmp_path_factory.mktemp(f"trio{seed}"), seed)
        out.append((seed, trio, told))
    yield out
    for _, trio, _ in out:
        trio.close()


def test_three_copies_end_identical_in_every_one_of_24_orders(runs):
    for seed, trio, told in runs:
        assert_identical(trio)
        # nothing is refused (a record that has to wait is never refused for waiting), and no
        # record is left waiting or stopped once everyone has read everything
        assert [o for o in told if o.outcome == "refused"] == [], seed
        for c in COPIES:
            again = trio.pull(c)
            assert [o for o in again if o.outcome in ("waiting", "stopped", "refused")] == []
        assert_identical(trio)


def test_the_runs_differ_and_some_changes_waited_for_their_version(runs):
    waited = {(o.helper, o.origin_seq) for _, _, told in runs for o in told
              if o.outcome == "waiting"}
    assert waited, "no record waited in any run"
    assert {h for h, _ in waited} >= {"cloud-helper"}  # the cloud's file is read before the laptop's
    assert len({tuple(sorted(o.outcome for o in told)) for _, _, told in runs}) > 1


def test_the_labels_are_the_same_on_every_copy_in_every_order(runs):
    for _, trio, _ in runs:
        assert_same_labels(trio)


def test_the_compare_command_says_identical(runs):
    _, trio, _ = runs[0]
    trio.close()
    for a, b in (("laptop", "cloud"), ("laptop", "phone")):
        assert cli.main(["compare", str(trio.dirs[a]), str(trio.dirs[b])]) == 0


def test_a_change_that_arrives_before_its_version_waits_and_is_then_taken(tmp_path):
    trio, _ = run_weekend(tmp_path / "t", 0)
    try:
        cloud = trio.gk["cloud"].own_records()
        matthew = next(r for r in cloud if r["action"]["action"] == "change_of_mind")
        upto = [r for r in cloud if r["seq"] <= matthew["seq"]]
        viewer = trio.make("viewer")
        try:
            out = viewer.receive(upto[0])  # the cloud's record 1 had read laptop records
            assert out.outcome == "waiting" and out.waiting_for[0][0] == "laptop"
            assert viewer.receive(matthew).outcome == "stopped"  # behind it: the gap
            assert viewer.positions() == {}  # the read position did not move
            assert viewer.info()["last_change"] == 0  # and nothing is logged
            for rec in trio.gk["laptop"].own_records():
                if rec["seen"]:  # later laptop records had read the cloud's and the phone's
                    break
                assert viewer.receive(rec).outcome == "received"
            outs = [viewer.receive(r).outcome for r in upto]
            assert outs == ["received"] * len(upto)  # the change is taken in, not refused
            assert viewer.positions()["cloud"] == matthew["seq"]
        finally:
            viewer.close()
    finally:
        trio.close()


def test_twenty_orders_of_single_records_end_identical(tmp_path):
    """Every record is handed to a copy that wrote none of them, one at a time, in 20 seeded
    orders (a record that is not ready is handed in again later). Each ends with the authors'
    graph, nothing refused."""
    trio, _ = run_weekend(tmp_path / "t", 1)
    try:
        everything = [r for c in COPIES for r in trio.gk[c].own_records()]
        want = trio.gk["laptop"].snapshot()
        for seed in range(20):
            viewer = trio.make(f"viewer{seed}")
            try:
                todo = list(everything)
                random.Random(seed).shuffle(todo)
                while todo:
                    later = []
                    for rec in todo:
                        out = viewer.receive(rec)
                        assert out.outcome != "refused", (seed, out)
                        if out.outcome in ("waiting", "stopped"):
                            later.append(rec)
                    assert len(later) < len(todo), (seed, "nothing could be taken in")
                    todo = later
                assert same_snapshot(viewer.snapshot(), want), seed
                for work, label in EXPECTED.items():
                    assert viewer.label(work, V2) == label
            finally:
                viewer.close()
    finally:
        trio.close()


def _phone_claims_cloud_record_50(trio):
    from gatekeeper.records import canonical, make_record
    bad = make_record(1, "phone", HELPER["phone"], "2026-11-28T00:00:00Z",
                      {"action": "add_item", "kind": "Agent", "item_id": "agent-phone-a1",
                       "fields": {"name": "P", "tool": "x"}},
                      trio.helper_key["phone"][0], seen={"cloud": 50})
    (trio.shared / "phone.jsonl").write_text(canonical(bad).decode() + "\n")


def test_a_record_claiming_the_receivers_future_records_is_stopped_not_waited_for(tmp_path):
    """Phone's helper signs a record saying it had read cloud record 50 when cloud wrote 2.
    Cloud stops it, so cloud's own later records do not depend on it, and the laptop takes them."""
    (tmp_path / "t").mkdir()
    trio = Trio(tmp_path / "t")
    try:
        trio.item("laptop", "Agent", "agent-laptop-a1", name="L", tool="x")
        trio.item("cloud", "Agent", "agent-cloud-a1", name="C", tool="x")
        trio.item("cloud", "Agent", "agent-cloud-a2", name="C2", tool="x")
        trio.export_all()
        _phone_claims_cloud_record_50(trio)
        told = [o for o in pull(trio.gk["cloud"], trio.shared) if o.outcome == "stopped"]
        assert [(o.origin_copy, o.origin_seq) for o in told] == [("phone", 1)]
        assert "never written" in told[0].headline and "never wrote" in told[0].reason
        assert trio.gk["cloud"].positions().get("phone", 0) == 0  # stopped: not logged
        trio.item("cloud", "Agent", "agent-cloud-a3", name="C3", tool="x")
        export_records(trio.gk["cloud"], trio.shared)
        assert "phone" not in trio.gk["cloud"].own_records()[2]["seen"]
        outs = pull(trio.gk["laptop"], trio.shared)
        assert not [o for o in outs if o.origin_copy == "cloud" and o.outcome != "received"]
        assert trio.gk["laptop"].positions()["cloud"] == 3
        # a claim about a third copy's future only waits, and holds back only its own sender
        waiting = [o for o in outs if o.outcome == "waiting"]
        assert [(o.origin_copy, o.origin_seq) for o in waiting] == [("phone", 1)]
    finally:
        trio.close()


# ---- the index on item names ----------------------------------------------------------------

def test_the_index_exists_after_start_and_after_rebuild(tmp_path):
    trio, _ = run_weekend(tmp_path / "t", 2)
    try:
        gk = trio.gk["phone"]
        want = sorted(f"item_id_{k}" for k in gk._store.index_kinds())
        assert gk._call(lambda: gk._store.index_names()) == want
        trio.close()
        Gatekeeper.rebuild(trio.dirs["phone"])
        with Gatekeeper.open(trio.dirs["phone"], lock_attempts=2, lock_wait=0.05) as again:
            assert again._call(lambda: again._store.index_names()) == want
            assert again.label("work-phone-w2", V2) == labels.AFTER_HEARD
    finally:
        trio.close()


def test_rebuild_does_not_add_indexes_to_the_old_graph_it_sets_aside(tmp_path):
    from gatekeeper.copy import Copy, init_copy
    root = init_copy(tmp_path / "c", "laptop", _owner_pub(tmp_path), TEAM_FILE)
    copy = Copy.open(root)
    Store.open(copy.graph_dir, copy.kinds, index=False).close()  # a graph with no indexes
    aside = Gatekeeper.rebuild(root)
    assert aside is not None
    old = Store.open(aside, copy.kinds, index=False)
    try:
        assert old.index_names() == []
    finally:
        old.close()
    with Gatekeeper.open(root, lock_attempts=2, lock_wait=0.05) as gk:
        assert gk._call(lambda: gk._store.index_names())  # the new graph has them


def _owner_pub(tmp_path):
    _, pub = keys.generate_keypair()
    keys.save_public_key(pub, tmp_path / "owner.pub")
    return tmp_path / "owner.pub"


def test_a_lookup_by_item_name_uses_the_index_and_is_much_faster_at_10000_items(tmp_path):
    import time
    from gatekeeper.kinds import load
    kinds = load(TEAM_FILE)
    names = list(kinds.fields)
    with Store.open(tmp_path / "graph", kinds) as store:
        conn = store.connection
        conn.autocommit = False
        for i in range(10_000):
            k = names[i % len(names)]
            conn.execute(f"CREATE (n:`{k}` {{id: $id, created_by: 'x'}})",
                         {"id": f"{k.lower()}-laptop-{i}"})
        conn.commit()
        conn.autocommit = True
        ids = [f"{names[i % len(names)].lower()}-laptop-{i}" for i in range(0, 10_000, 100)]

        def per_lookup(indexed):
            t = time.process_time()  # CPU time, so a busy machine does not tip the comparison
            for item_id in ids:
                assert len(store._find_rows(item_id, indexed)) == 1
            return (time.process_time() - t) / len(ids)

        assert store._find_rows("no-such-item") == []
        assert per_lookup(True) * 3 < per_lookup(False)
