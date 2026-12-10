"""Signed permission slips reach every copy through the shared folder (docs/sync.md, "Slips"),
and a running `up` takes a new slip in without a restart (docs/always-on.md)."""

import hashlib
import json
import os
import time
from pathlib import Path

import pytest

from gatekeeper import keys, store as store_mod
from gatekeeper.always_on import AlwaysOn
from gatekeeper.copy import Copy, init_copy, install_slip
from gatekeeper.gatekeeper import Gatekeeper
from gatekeeper.sync import (MAX_SLIP_BYTES, SLIPS_DIR_NAME, SlipSharing, exchange_slips,
                             pull, sync)
from test_sync import C, L, slip_bytes


class Pair:
    """An owner, two copies (laptop, cloud) and a shared folder. A copy holds only the slips
    the test installs in it."""

    def __init__(self, tmp):
        self.tmp = tmp
        self.owner, owner_pub = keys.generate_keypair()
        keys.save_public_key(owner_pub, tmp / "owner.pub")
        self.keys = {L: keys.generate_keypair(), C: keys.generate_keypair()}
        self.shared = tmp / "shared"
        self.shared.mkdir()
        self.roots = {n: init_copy(tmp / n, n, tmp / "owner.pub") for n in ("laptop", "cloud")}
        for helper, copy in ((L, "laptop"), (C, "cloud")):
            keys.save_private_key(self.keys[helper][0],
                                  Copy.open(self.roots[copy]).keys_dir / f"{helper}.key")
        self.open_gks = []
        self.warnings = []

    def slip(self, helper, **kw):
        data = slip_bytes(helper, self.keys[helper][1], self.tmp, **kw)
        return data, keys.sign(self.owner, data)

    def install(self, copy, helper, **kw):
        data, sig = self.slip(helper, **kw)
        return install_slip(Copy.open(self.roots[copy]), data, sig)

    def gk(self, copy):
        g = Gatekeeper.open(self.roots[copy], lock_attempts=2, lock_wait=0.05)
        self.open_gks.append(g)
        return g

    def warn(self, message):
        self.warnings.append(message)

    def sync(self, gk, state=None):
        return sync(gk, self.shared, warn=self.warn, slip_state=state)

    @property
    def slips(self):
        return self.shared / SLIPS_DIR_NAME

    def close(self):
        for g in self.open_gks:
            g.close()


@pytest.fixture
def pair(tmp_path):
    p = Pair(tmp_path)
    yield p
    p.close()


def names(folder):
    return sorted(os.listdir(folder)) if Path(folder).is_dir() else []


def has_slip_item(gk, helper, version=1):
    return any(i["id"] == store_mod.slip_item_id(helper, version) for i in gk.snapshot()["items"])


# ---- publishing -------------------------------------------------------------------------

def test_every_slip_pair_is_published_under_its_install_name(pair):
    mine = pair.install("laptop", L)
    pair.install("laptop", C)
    gk = pair.gk("laptop")
    pair.sync(gk)
    assert len(names(pair.slips)) == 4
    for n in names(pair.slips):
        assert (pair.slips / n).read_bytes() == (Path(mine).parent / n).read_bytes()
    assert not [n for n in names(pair.slips) if n.endswith(".tmp") or n.startswith(".")]


def test_publishing_twice_changes_nothing_and_never_overwrites(pair):
    path = pair.install("laptop", L)
    gk = pair.gk("laptop")
    pair.sync(gk)
    published = pair.slips / path.name
    before = os.stat(published).st_mtime_ns
    pair.sync(gk)
    assert os.stat(published).st_mtime_ns == before and pair.warnings == []
    published.write_bytes(b"something else")  # a file of that name with different bytes
    pair.sync(gk)
    assert published.read_bytes() == b"something else"
    assert any("different bytes" in w and path.name in w for w in pair.warnings)


def test_publishing_never_deletes(pair):
    pair.install("laptop", L)
    gk = pair.gk("laptop")
    (pair.slips).mkdir()
    extra = pair.slips / "readme.txt"
    extra.write_text("hi")
    pair.sync(gk)
    assert extra.exists()


# ---- taking in --------------------------------------------------------------------------

def test_a_slip_in_the_shared_folder_is_installed_and_shown_in_the_graph(pair):
    pair.install("cloud", C)
    pair.install("laptop", L)
    cloud, laptop = pair.gk("cloud"), pair.gk("laptop")
    assert not has_slip_item(laptop, C) and laptop._book.current(C) is None
    pair.sync(cloud)
    pair.sync(laptop)
    assert laptop._book.current(C) is not None
    assert has_slip_item(laptop, C)
    assert len([n for n in names(laptop.copy.slips_dir) if n.endswith(".toml")]) == 2


def test_a_slip_put_in_the_copy_folder_while_running_is_noticed(pair):
    pair.install("laptop", L)
    gk = pair.gk("laptop")
    state = SlipSharing()
    pair.sync(gk, state)
    assert state.held == 1 and gk._book.current(C) is None
    pair.install("laptop", C)  # as `slip-install` or `join` do, from outside
    assert exchange_slips(gk, pair.shared, state, pair.warn) is True
    assert gk._book.current(C) is not None and has_slip_item(gk, C) and state.held == 2
    assert exchange_slips(gk, pair.shared, state, pair.warn) is False  # nothing new, no reload
    assert names(pair.slips).count(next(n for n in names(pair.slips) if n.startswith(C))) == 1


def test_a_record_stopped_for_want_of_a_slip_is_taken_in_when_the_slip_arrives(pair):
    # the cloud has both slips; the laptop has only its own
    pair.install("cloud", L)
    pair.install("cloud", C)
    pair.install("laptop", L)
    cloud, laptop = pair.gk("cloud"), pair.gk("laptop")
    seeds = [1, 2]
    for n in seeds:
        note = {"action": "add_item", "kind": "Note", "item_id": f"note-{n}",
                "fields": {"text": f"note {n}"}}
        assert cloud.submit(C, note).outcome == "accepted"
    # records only, as before the slip exchange: stopped, nothing logged, position unmoved
    from gatekeeper.sync import export_records
    export_records(cloud, pair.shared)
    outs = pull(laptop, pair.shared)
    assert [o.outcome for o in outs] == ["stopped"] and laptop.positions() == {}
    before = len(laptop.snapshot()["items"])
    # the cloud's next round publishes its slips; the laptop's round takes them in and then
    # reads the record, in the same round
    pair.sync(cloud)
    outs = pair.sync(laptop)
    assert [o.outcome for o in outs] == ["received"] * len(seeds)
    assert laptop.positions() == {"cloud": len(seeds)}
    assert len(laptop.snapshot()["items"]) > before


def test_a_pair_is_waited_for_never_an_error(pair):
    pair.install("cloud", C)
    pair.install("laptop", L)
    cloud, laptop = pair.gk("cloud"), pair.gk("laptop")
    pair.sync(cloud)
    toml = next(n for n in names(pair.slips) if n.endswith(".toml") and n.startswith(C))
    held = (pair.slips / toml).read_bytes()
    sig = (pair.slips / (toml + ".sig")).read_bytes()
    (pair.slips / toml).unlink()  # only the .sig
    state = SlipSharing()
    pair.sync(laptop, state)
    assert laptop._book.current(C) is None and state.refused_list() == []
    (pair.slips / (toml + ".sig")).unlink()
    (pair.slips / toml).write_bytes(held)  # only the .toml
    pair.sync(laptop, state)
    assert laptop._book.current(C) is None and state.refused_list() == []
    (pair.slips / (toml + ".sig")).write_bytes(sig)  # the pair is whole
    pair.sync(laptop, state)
    assert laptop._book.current(C) is not None and pair.warnings == []


# ---- nothing loosens --------------------------------------------------------------------

def put(pair, name, toml, sig):
    pair.slips.mkdir(exist_ok=True)
    (pair.slips / name).write_bytes(toml)
    (pair.slips / (name + ".sig")).write_text(sig + "\n")


def install_name(toml):
    helper = next(l for l in toml.decode().splitlines() if l.startswith("helper")).split('"')[1]
    return f"{helper}.v1.{hashlib.sha256(toml).hexdigest()[:12]}.toml"


def refused_names(state):
    return {r["file"]: r["reason"] for r in state.refused_list()}


def test_nothing_that_fails_a_check_is_installed(pair):
    pair.install("laptop", L)
    laptop = pair.gk("laptop")
    state = SlipSharing()
    pair.slips.mkdir()
    # signed by another owner key
    other, _ = keys.generate_keypair()
    data = slip_bytes(C, pair.keys[C][1], pair.tmp)
    put(pair, install_name(data), data, keys.sign(other, data))
    # a slip this copy's kinds cannot hold
    odd = slip_bytes(C, pair.keys[C][1], pair.tmp).decode().replace('"add Note (text)"',
                                                                    '"add Spaceship (name)"')
    odd = odd.encode()
    assert b"Spaceship" in odd
    put(pair, install_name(odd), odd, keys.sign(pair.owner, odd))
    # a good slip under a name that does not match its content
    good, good_sig = pair.slip(C, version=2)
    put(pair, f"{C}.v2.{'0' * 12}.toml", good, good_sig)
    # a name that is not a slip file name
    put(pair, "notes.toml", good, good_sig)
    # a symlink in place of a slip
    real = pair.tmp / "real.toml"
    real.write_bytes(good)
    link = f"{C}.v2.{hashlib.sha256(good).hexdigest()[:12]}.toml"
    os.symlink(real, pair.slips / link)
    (pair.slips / (link + ".sig")).write_text(good_sig + "\n")
    # a file over the size cap
    big = good + b"#" * MAX_SLIP_BYTES
    put(pair, f"{C}.v3.{hashlib.sha256(big).hexdigest()[:12]}.toml", big, keys.sign(pair.owner, big))
    # a directory with a slip's name (not a regular file)
    dname = f"{C}.v4.{'1' * 12}.toml"
    (pair.slips / dname).mkdir()
    (pair.slips / (dname + ".sig")).write_text(good_sig + "\n")

    pair.sync(laptop, state)
    assert laptop._book.current(C) is None and not has_slip_item(laptop, C)
    assert [n for n in names(laptop.copy.slips_dir) if n.startswith(C)] == []
    refused = refused_names(state)
    assert set(refused) == {install_name(data), install_name(odd), f"{C}.v2.{'0' * 12}.toml",
                            "notes.toml", link, f"{C}.v3.{hashlib.sha256(big).hexdigest()[:12]}.toml",
                            dname}
    assert "owner's key" in refused[install_name(data)]
    assert "does not match" in refused[f"{C}.v2.{'0' * 12}.toml"]
    assert "not a slip file name" in refused["notes.toml"]
    assert "regular" in refused[link] and "larger" in refused[next(k for k in refused if ".v3." in k)]
    assert len(pair.warnings) == len(refused)  # each named once in the log
    told = list(pair.warnings)
    pair.sync(laptop, state)
    pair.sync(laptop, state)
    assert pair.warnings == told  # not retried, not told again


def test_a_refused_file_is_looked_at_again_when_it_changes(pair):
    pair.install("laptop", L)
    laptop = pair.gk("laptop")
    state = SlipSharing()
    good, sig = pair.slip(C)
    name = install_name(good)
    put(pair, name, good, "AAAA")  # a signature that does not verify
    pair.sync(laptop, state)
    assert name in refused_names(state) and laptop._book.current(C) is None
    time.sleep(0.01)
    put(pair, name, good, sig)  # now the real signature
    pair.sync(laptop, state)
    assert refused_names(state) == {} and laptop._book.current(C) is not None


def test_a_sig_without_toml_and_the_reverse_wait_in_the_copy_folder_too(pair):
    pair.install("laptop", L)
    gk = pair.gk("laptop")
    good, sig = pair.slip(C)
    name = install_name(good)
    (gk.copy.slips_dir / (name + ".sig")).write_text(sig + "\n")
    state = SlipSharing()
    pair.sync(gk, state)
    assert not [n for n in names(pair.slips) if n.startswith(C)]
    assert state.refused_list() == [] and state.held == 1


def test_the_newest_slip_rule_is_unchanged(pair):
    pair.install("cloud", C)
    pair.install("cloud", C, version=2)
    pair.install("laptop", L)
    cloud, laptop = pair.gk("cloud"), pair.gk("laptop")
    pair.sync(cloud)
    pair.sync(laptop)
    assert laptop._book.current(C).version == 2


# ---- the running `up` -------------------------------------------------------------------

def test_state_shows_the_slips_held_and_refused_and_a_round_takes_a_new_slip_in(pair):
    pair.install("cloud", C)
    pair.install("laptop", L)
    cloud, laptop = pair.gk("cloud"), pair.gk("laptop")
    pair.sync(cloud)
    pair.slips.mkdir(exist_ok=True)
    (pair.slips / "junk.toml").write_text("x")
    up = AlwaysOn(laptop, pair.shared, L, 1.0)
    try:
        up.sync_round()   # with the switch `wake` on this starts a wake thread: it must be stopped
        state = json.loads(laptop.copy.state_path.read_text())
        assert state["slips_held"] == 2
        assert state["slips_refused"] == [{"file": "junk.toml", "in": "shared folder",
                                           "reason": "not a slip file name"}]
    finally:
        up.stop()
    assert laptop._book.current(C) is not None


def test_a_slip_refused_before_a_kinds_upgrade_arrives_is_taken_in_after_it(tmp_path):
    """The laptop upgrades its kinds and signs a version 2 helper slip naming a new kind. The
    cloud copy refuses the slip ("unknown kind") and takes the upgrade in the same round; the
    refusal depended on the kinds in force, so a later round reads the slip again."""
    import test_kinds_upgrade as K
    from gatekeeper.sync import sync
    t = K.Trio(tmp_path)
    try:
        assert K.upgrade(t).outcome == "accepted"
        data = K.v2_slip(K.HELPER["laptop"], "laptop", t.helper_key["laptop"][1])
        install_slip(Copy.open(t.dirs["laptop"]), data, keys.sign(t.owner, data))
        t.gk["laptop"].reload_slips()
        sync(t.gk["laptop"], t.shared, warn=lambda m: None, slip_state=SlipSharing())
        state, said = SlipSharing(), []
        for _ in range(3):
            sync(t.gk["cloud"], t.shared, warn=said.append, slip_state=state)
        assert "Remark" in t.gk["cloud"].copy.kinds.fields
        assert t.gk["cloud"]._book.current(K.HELPER["laptop"]).version == 2
        assert state.refused_list() == []
        assert K.remark(t, "laptop").outcome == "accepted"
        sync(t.gk["laptop"], t.shared, warn=lambda m: None, slip_state=SlipSharing())
        outs = sync(t.gk["cloud"], t.shared, warn=said.append, slip_state=state)
        assert "received" in [o.outcome for o in outs if o.origin_copy == "laptop"]
    finally:
        t.close()


def test_a_slip_and_a_record_that_use_an_upgrade_arriving_together_are_both_taken_in(tmp_path):
    """The laptop upgrades its kinds, signs a version 2 slip allowing Remark and adds a Remark
    record while the cloud copy is offline. One sync on the cloud copy takes the upgrade, reads
    the slips again, and only then judges the record, so it is received, not refused for good."""
    import test_kinds_upgrade as K
    from gatekeeper.sync import sync
    t = K.Trio(tmp_path)
    try:
        assert K.upgrade(t).outcome == "accepted"
        data = K.v2_slip(K.HELPER["laptop"], "laptop", t.helper_key["laptop"][1])
        install_slip(Copy.open(t.dirs["laptop"]), data, keys.sign(t.owner, data))
        t.gk["laptop"].reload_slips()
        assert K.remark(t, "laptop").outcome == "accepted"
        sync(t.gk["laptop"], t.shared, warn=lambda m: None, slip_state=SlipSharing())
        outs = sync(t.gk["cloud"], t.shared, warn=lambda m: None, slip_state=SlipSharing())
        mine = [(o.outcome, o.headline) for o in outs if o.origin_copy == "laptop"]
        assert [o for o, _ in mine] == ["received", "received"], mine
        assert t.gk["cloud"]._book.current(K.HELPER["laptop"]).version == 2
        assert "refused" not in [o.outcome for o in outs]
    finally:
        t.close()
