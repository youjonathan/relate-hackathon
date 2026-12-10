"""The shared-folder bridge's git mode (tools/shared-bridge/bridge.py with a `git:` REMOTE_SHARED): real git, a local bare
repository standing in for GitHub (`file://`), temporary folders, no network and no server."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from gatekeeper import keys, slipcheck  # noqa: E402

BRIDGE = Path(__file__).resolve().parent.parent / "tools" / "shared-bridge" / "bridge.py"
pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")

ENV = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")


def git(*a, cwd=None, check=True):
    return subprocess.run(["git", *a], cwd=cwd, env=ENV, capture_output=True, text=True, check=check)


class World:
    """One 'GitHub' (a bare repo), the owner's key pair, and any number of laptops (folder + store + home id each)."""

    def __init__(self, tmp, reftable=False):
        self.tmp = Path(tmp)
        self.remote = self.tmp / "github" / "team" / "pantry.git"
        self.remote.parent.mkdir(parents=True)
        if reftable:  # GitHub tells `Alpha` from `alpha`; a reftable repo does too, whatever the disk
            r = git("init", "--bare", "-q", "--ref-format=reftable", str(self.remote), check=False)
            if r.returncode:
                pytest.skip("this git cannot make a reftable repository")
        else:
            git("init", "--bare", "-q", str(self.remote))
        self.url = f"git:file://{self.remote}"
        self.priv, pub = keys.generate_keypair()
        self.pub = self.tmp / "owner.pub"
        keys.save_public_key(pub, self.pub)
        self.laptops = {}

    def laptop(self, copy, home=None, name=None):
        name = name or copy
        d = self.tmp / f"laptop-{name}"
        (d / "shared").mkdir(parents=True, exist_ok=True)
        lap = {"copy": copy, "shared": d / "shared", "store": d / "plan.git", "home": home or f"home-{name}-0001",
               "log": d / "log"}
        self.laptops[name] = lap
        return lap

    def run(self, lap, url=None, once=True, extra=()):
        cmd = [sys.executable, str(BRIDGE), str(lap["shared"]), url or self.url, "--mine", lap["copy"],
               "--git-store", str(lap["store"]), "--home-id", lap["home"], "--owner-pub", str(self.pub),
               "--python", sys.executable, "--log", str(lap["log"]), "--once", *extra]
        return subprocess.run(cmd, capture_output=True, text=True, timeout=120, env=ENV)

    def state(self, lap):
        return json.loads((lap["store"] / "relate-state.json").read_text())

    def warnings(self, lap):
        try:
            lines = [json.loads(x) for x in lap["log"].read_text().splitlines()]
        except OSError:
            return []
        return [x["warning"] for x in lines if x.get("event") == "warning"]

    def branch_commit(self, branch):
        r = git("rev-parse", "--verify", "-q", f"refs/heads/{branch}", cwd=self.remote, check=False)
        return r.stdout.strip() or None

    def slip(self, folder, helper="helper-a", version=1, allow="[]", priv=None, sig_override=None, extra=""):
        """Write a signed slip pair named as install_slip names it; returns the toml name."""
        import hashlib
        body = f'helper = "{helper}"\nversion = {version}\nallow = {allow}\n{extra}'.encode()
        name = f"{helper}.v{version}.{hashlib.sha256(body).hexdigest()[:12]}.toml"
        d = Path(folder) / "slips"
        d.mkdir(parents=True, exist_ok=True)
        (d / name).write_bytes(body)
        (d / (name + ".sig")).write_text((sig_override or keys.sign(priv or self.priv, body)) + "\n")
        return name

    def junk_branch(self, branch, files, links=None, executable=(), pre=None):
        """Another 'laptop' (a plain git login) pushes a branch holding exactly this tree."""
        w = self.tmp / f"junk-{abs(hash((branch, str(sorted(files)))))}"
        shutil.rmtree(w, ignore_errors=True)
        w.mkdir()
        git("init", "-q", cwd=w)
        git("config", "user.email", "x@x", cwd=w)
        git("config", "user.name", "x", cwd=w)
        for rel, data in files.items():
            p = w / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data if isinstance(data, bytes) else data.encode())
        for rel, target in (links or {}).items():
            (w / rel).parent.mkdir(parents=True, exist_ok=True)
            os.symlink(target, w / rel)
        for rel in executable:
            os.chmod(w / rel, 0o755)
        git("add", "-A", "-f", cwd=w)
        git("commit", "-q", "-m", pre or "junk", cwd=w)
        git("push", "-q", "--force", f"file://{self.remote}", f"HEAD:refs/heads/{branch}", cwd=w)


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def tree_files(root):
    return sorted(str(p.relative_to(root)) for p in Path(root).rglob("*") if p.is_file() or p.is_symlink())


def test_two_laptops_hear_each_other(world):
    a, b = world.laptop("alpha"), world.laptop("beta")
    (a["shared"] / "alpha.jsonl").write_text("a1\n")
    (b["shared"] / "beta.jsonl").write_text("b1\n")
    (b["shared"] / "joins").mkdir()
    (b["shared"] / "joins" / "beta.json").write_text('{"req": 1}')
    slip = world.slip(a["shared"])
    for lap in (a, b, a, b):
        r = world.run(lap)
        assert r.returncode == 0, r.stderr
    assert (b["shared"] / "alpha.jsonl").read_text() == "a1\n"
    assert (a["shared"] / "beta.jsonl").read_text() == "b1\n"
    assert (a["shared"] / "joins" / "beta.json").read_text() == '{"req": 1}'
    assert (b["shared"] / "slips" / slip).read_bytes() == (a["shared"] / "slips" / slip).read_bytes()
    assert (b["shared"] / "slips" / (slip + ".sig")).exists()
    # a later version replaces the earlier one
    (a["shared"] / "alpha.jsonl").write_text("a1\na2\n")
    world.run(a)
    world.run(b)
    assert (b["shared"] / "alpha.jsonl").read_text() == "a1\na2\n"


def test_three_laptops_hear_each_other(world):
    laps = [world.laptop(c) for c in ("alpha", "beta", "gamma")]
    for lap in laps:
        (lap["shared"] / f"{lap['copy']}.jsonl").write_text(f"{lap['copy']} record\n")
    world.slip(laps[2]["shared"], helper="helper-g")
    for _ in range(2):
        for lap in laps:
            assert world.run(lap).returncode == 0
    for lap in laps:
        for other in laps:
            assert (lap["shared"] / f"{other['copy']}.jsonl").read_text() == f"{other['copy']} record\n"
        assert len(list((lap["shared"] / "slips").glob("*.toml"))) == 1


def test_junk_on_another_branch_is_replaced_by_its_writers_next_round(world):
    x, y = world.laptop("xray"), world.laptop("yank")
    (x["shared"] / "xray.jsonl").write_text("genuine 1\n")
    world.run(x)
    world.run(y)
    assert (y["shared"] / "xray.jsonl").read_text() == "genuine 1\n"
    world.junk_branch("relate/xray", {"xray.jsonl": "JUNK\n", "x": "y"})
    world.run(y)  # the transport may carry the junk to the folder: `up` refuses it by its signature
    (x["shared"] / "xray.jsonl").write_text("genuine 1\ngenuine 2\n")
    world.run(x)
    assert world.state(x)["overwritten_rounds"] == 1
    world.run(y)
    assert (y["shared"] / "xray.jsonl").read_text() == (x["shared"] / "xray.jsonl").read_text()
    assert world.state(x)["pushes"] == 2


def test_junk_signature_under_a_real_slips_name_does_not_block_the_real_pair(world):
    real, reader = world.laptop("real"), world.laptop("reader")
    name = world.slip(real["shared"])
    (real["shared"] / "real.jsonl").write_text("r\n")
    evil_priv, _ = keys.generate_keypair()
    body = (real["shared"] / "slips" / name).read_bytes()
    world.junk_branch("relate/aaa-evil", {"aaa-evil.jsonl": "e\n", f"slips/{name}": body,
                                          f"slips/{name}.sig": "bm90IGEgc2lnbmF0dXJl\n"})
    world.junk_branch("relate/aab-evil", {"aab-evil.jsonl": "e\n", f"slips/{name}": body,
                                          f"slips/{name}.sig": keys.sign(evil_priv, body) + "\n"})
    world.run(real)
    assert world.run(reader).returncode == 0
    assert (reader["shared"] / "slips" / name).read_bytes() == body
    assert (reader["shared"] / "slips" / (name + ".sig")).read_text() == (real["shared"] / "slips" / (name + ".sig")).read_text()
    assert any("not taken" in w and "aaa-evil" in w for w in world.warnings(reader))
    assert any("aab-evil" in w for w in world.warnings(reader))


def test_a_slip_with_a_wrong_name_digest_or_foreign_signature_is_never_written(world):
    reader = world.laptop("reader")
    evil_priv, _ = keys.generate_keypair()
    name = world.slip(reader["shared"].parent / "scratch", helper="helper-e", priv=evil_priv)
    scratch = reader["shared"].parent / "scratch" / "slips"
    wrong = "helper-w.v1.000000000000.toml"
    world.junk_branch("relate/evil", {"evil.jsonl": "e\n", f"slips/{name}": (scratch / name).read_bytes(),
                                      f"slips/{name}.sig": (scratch / (name + ".sig")).read_text(),
                                      f"slips/{wrong}": (scratch / name).read_bytes(),
                                      f"slips/{wrong}.sig": (scratch / (name + ".sig")).read_text()})
    assert world.run(reader).returncode == 0
    assert not (reader["shared"] / "slips").exists() or list((reader["shared"] / "slips").iterdir()) == []


def test_a_deleted_branch_is_pushed_again(world):
    a = world.laptop("alpha")
    (a["shared"] / "alpha.jsonl").write_text("one\n")
    world.run(a)
    assert world.branch_commit("relate/alpha")
    git("branch", "-D", "relate/alpha", cwd=world.remote)
    assert world.branch_commit("relate/alpha") is None
    assert world.run(a).returncode == 0
    assert world.branch_commit("relate/alpha")
    assert world.state(a)["deleted_rounds"] == 1


def test_two_homes_with_one_copy_name_fight_in_the_open(world):
    """Copy names are kept unique at admission; if two homes still share one, each pushes its own files every round and
    says so every round (state and log), never silently."""
    first = world.laptop("alpha", home="home-first-0001", name="one")
    second = world.laptop("alpha", home="home-second-002", name="two")
    (first["shared"] / "alpha.jsonl").write_text("first home\n")
    (second["shared"] / "alpha.jsonl").write_text("second home\n")
    for _ in range(3):
        world.run(first)
        world.run(second)
    for lap in (first, second):
        assert world.state(lap)["other_home_rounds"] >= 2
        assert sum("names another home" in w for w in world.warnings(lap)) >= 2
        assert world.state(lap)["pushes"] >= 2  # it keeps pushing its own files


def test_junk_trees_write_nothing(world):
    reader = world.laptop("reader")
    big = b"x" * (70 * 1024)
    world.junk_branch("relate/evil", {"README": "hello", "extra/deep.txt": "x", "slips/notaslip.txt": "x",
                                      "slips/helper-a.v1.abcdef012345.toml": "exec bit",
                                      "joins/evil.json": big, "slips/helper-b.v1.abcdef012345.toml": big,
                                      "slips/helper-b.v1.abcdef012345.toml.sig": "s", "evil2.jsonl": "other copy's file"},
                      links={"evil.jsonl": "/etc/hosts"}, executable=["slips/helper-a.v1.abcdef012345.toml"])
    world.junk_branch("relate/odd/name", {"odd/name.jsonl": "x"})
    world.junk_branch("relate/Bad_Name", {"Bad_Name.jsonl": "x"})
    world.junk_branch("relate/linky", {"linky.json": "x"}, links={"joins": "/tmp", "slips": "/tmp"})
    assert world.run(reader).returncode == 0
    assert tree_files(reader["shared"]) == []
    assert world.warnings(reader)  # every skip is said


def test_a_symlinked_local_slips_folder_is_not_written_through(world):
    a, b = world.laptop("alpha"), world.laptop("beta")
    world.slip(a["shared"])
    (a["shared"] / "alpha.jsonl").write_text("a\n")
    world.run(a)
    target = b["shared"].parent / "elsewhere"
    target.mkdir()
    os.symlink(target, b["shared"] / "slips")
    world.run(b)
    assert list(target.iterdir()) == []
    assert any("link" in w for w in world.warnings(b))


def test_nothing_changed_means_no_push(world):
    a = world.laptop("alpha")
    (a["shared"] / "alpha.jsonl").write_text("one\n")
    world.run(a)
    commit = world.branch_commit("relate/alpha")
    for _ in range(3):
        assert world.run(a).returncode == 0
    assert world.branch_commit("relate/alpha") == commit
    st = world.state(a)
    assert st["pushes"] == 1 and st["unchanged_skips"] == 3
    # the same bytes written again (new time stamp) is still no change
    (a["shared"] / "alpha.jsonl").write_text("one\n")
    world.run(a)
    assert world.state(a)["pushes"] == 1
    (a["shared"] / "alpha.jsonl").write_text("one\ntwo\n")
    world.run(a)
    assert world.state(a)["pushes"] == 2 and world.branch_commit("relate/alpha") != commit


def test_the_overwritten_count_goes_up_under_a_junk_loop(world):
    a = world.laptop("alpha")
    (a["shared"] / "alpha.jsonl").write_text("mine\n")
    world.run(a)
    for i in range(3):
        world.junk_branch("relate/alpha", {"alpha.jsonl": f"junk {i}\n"})
        assert world.run(a).returncode == 0
        assert world.state(a)["overwritten_rounds"] == i + 1
        assert world.state(a)["overwritten_by_copy"] == {"alpha": i + 1}
    r = world.run(a)  # a quiet round: nothing more is counted, and nothing has stopped
    assert world.state(a)["overwritten_rounds"] == 3
    b = world.laptop("beta")
    world.run(b)
    assert (b["shared"] / "alpha.jsonl").read_text() == "mine\n"


def test_offline_remote_local_work_goes_on_and_catches_up(world):
    a, b = world.laptop("alpha"), world.laptop("beta")
    (a["shared"] / "alpha.jsonl").write_text("one\n")
    world.run(a)
    gone = world.remote.with_name("away.git")
    world.remote.rename(gone)
    (a["shared"] / "alpha.jsonl").write_text("one\ntwo\n")
    r = world.run(a)
    assert r.returncode == 1 and "cannot reach the remote" in r.stderr
    assert any("cannot reach the remote" in w for w in world.warnings(a))
    assert (a["shared"] / "alpha.jsonl").read_text() == "one\ntwo\n"  # untouched
    gone.rename(world.remote)
    assert world.run(a).returncode == 0
    world.run(b)
    assert (b["shared"] / "alpha.jsonl").read_text() == "one\ntwo\n"
    assert world.state(a)["last_error"] is None


def test_a_refused_force_push_is_said_plainly_and_retried(world):
    a = world.laptop("alpha")
    (a["shared"] / "alpha.jsonl").write_text("one\n")
    world.run(a)
    git("config", "receive.denyNonFastForwards", "true", cwd=world.remote)
    (a["shared"] / "alpha.jsonl").write_text("one\ntwo\n")
    r = world.run(a)
    assert r.returncode == 1
    assert any("refused the push of relate/alpha" in w and "force-push" in w for w in world.warnings(a))
    assert world.state(a)["push_problem"]  # the app's connection line shows a refusal
    git("config", "receive.denyNonFastForwards", "false", cwd=world.remote)
    assert world.run(a).returncode == 0  # no permanent stop
    assert world.state(a)["push_problem"] is None
    assert world.state(a)["pushes"] == 2


def test_the_store_is_bare_with_hooks_off_and_no_address_kept(world):
    a = world.laptop("alpha")
    (a["shared"] / "alpha.jsonl").write_text("one\n")
    world.run(a)
    cfg = git("config", "--file", str(a["store"] / "config"), "--list").stdout
    assert "core.bare=true" in cfg and "core.hookspath=/dev/null" in cfg
    assert str(world.remote) not in (a["store"] / "config").read_text()
    assert not (a["store"] / "hooks").exists() or not any((a["store"] / "hooks").iterdir())


@pytest.mark.parametrize("url", ["git:https://user:secret@example.com/t/r", "git:https://tok@github.com/t/r",
                                 "git:--upload-pack=x", "git:"])
def test_an_address_with_a_login_is_refused(world, url):
    a = world.laptop("alpha")
    (a["shared"] / "alpha.jsonl").write_text("one\n")
    r = world.run(a, url=url)
    assert r.returncode == 1 and "refused" in r.stderr and "secret" not in r.stderr


def test_git_arguments_are_needed_in_git_mode_only(world):
    a = world.laptop("alpha")
    r = subprocess.run([sys.executable, str(BRIDGE), str(a["shared"]), world.url, "--mine", "alpha", "--once"],
                       capture_output=True, text=True)
    assert r.returncode != 0 and "git mode needs" in r.stderr
    r = subprocess.run([sys.executable, str(BRIDGE), str(a["shared"]), str(a["shared"]), "--mine", "alpha", "--home-id", "abcdefgh",
                        "--once"], capture_output=True, text=True)
    assert r.returncode != 0 and "only with a git:" in r.stderr


def test_slipcheck_command(world, tmp_path):
    name = world.slip(tmp_path)
    t = tmp_path / "slips" / name
    assert slipcheck.check(t, t.with_name(name + ".sig"), world.pub) is None
    assert "digest" in slipcheck.check(*_renamed(t, "helper-a.v1.000000000000.toml"), world.pub)
    other, _ = keys.generate_keypair()
    t.with_name(name + ".sig").write_text(keys.sign(other, t.read_bytes()) + "\n")
    assert "does not verify" in slipcheck.check(t, t.with_name(name + ".sig"), world.pub)
    r = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, sys.argv.pop(1)); "
                        "from gatekeeper.slipcheck import main; sys.exit(main(sys.argv[1:]))",
                        str(BRIDGE.parent.parent.parent / "src"), "--owner-pub", str(world.pub), str(t), str(t) + ".sig"],
                       capture_output=True, text=True)
    assert r.returncode == 1 and r.stdout.startswith("refused: ")


def _renamed(toml, new):
    dst = toml.with_name(new)
    shutil.copy(toml, dst)
    shutil.copy(toml.with_name(toml.name + ".sig"), dst.with_name(new + ".sig"))
    return dst, dst.with_name(new + ".sig")


def many_junk(world, names):
    w = world.tmp / "junk-many"
    shutil.rmtree(w, ignore_errors=True)
    w.mkdir()
    git("init", "-q", cwd=w)
    git("config", "user.email", "x@x", cwd=w)
    git("config", "user.name", "x", cwd=w)
    (w / "f").write_text("junk")
    git("add", "f", cwd=w)
    git("commit", "-q", "-m", "junk", cwd=w)
    git("push", "-q", "--force", f"file://{world.remote}", *[f"HEAD:refs/heads/relate/{n}" for n in names], cwd=w)


def test_a_case_twin_branch_stops_nobody(tmp_path):
    """`relate/Alpha` beside `relate/alpha`. On a case-insensitive disk (the Mac's default) fetching both into ref files
    collided and stopped every laptop; on a case-sensitive disk (Modal's) it passes without meaning much. The remote is a
    reftable repository, which keeps both names as GitHub does. Only lowercase names are listed and fetched."""
    world = World(tmp_path, reftable=True)
    a, b, c = world.laptop("alpha"), world.laptop("beta"), world.laptop("gamma")
    for lap in (a, b, c):
        (lap["shared"] / f"{lap['copy']}.jsonl").write_text(f"{lap['copy']} 1\n")
    for _ in range(2):
        for lap in (a, b, c):
            assert world.run(lap).returncode == 0
    world.junk_branch("relate/Alpha", {"alpha.jsonl": "JUNK\n"})
    for lap in (a, b, c):
        (lap["shared"] / f"{lap['copy']}.jsonl").write_text(f"{lap['copy']} 1\n{lap['copy']} 2\n")
    for _ in range(3):
        for lap in (a, b, c):
            r = world.run(lap)
            assert r.returncode == 0, r.stderr
    for lap in (a, b, c):
        assert world.state(lap)["last_error"] is None
        for other in (a, b, c):
            if other is not lap:
                assert (lap["shared"] / f"{other['copy']}.jsonl").read_text() == f"{other['copy']} 1\n{other['copy']} 2\n"
    assert any("not a copy name" in w for w in world.warnings(c))


def test_a_branch_under_the_copys_name_is_removed_so_the_copy_can_write(world):
    a, b = world.laptop("alpha"), world.laptop("beta")
    for lap in (a, b):
        (lap["shared"] / f"{lap['copy']}.jsonl").write_text(f"{lap['copy']} 1\n")
        world.run(lap)
    git("update-ref", "-d", "refs/heads/relate/alpha", cwd=world.remote)
    world.junk_branch("relate/alpha/x", {"x": "y"})
    (a["shared"] / "alpha.jsonl").write_text("alpha 1\nalpha 2\n")
    for _ in range(2):
        assert world.run(a).returncode == 0
    assert world.branch_commit("relate/alpha")
    assert world.branch_commit("relate/alpha/x") is None
    world.run(b)
    assert (b["shared"] / "alpha.jsonl").read_text() == "alpha 1\nalpha 2\n"


def test_a_lost_push_reply_is_not_an_overwrite(world):
    a = world.laptop("alpha")
    (a["shared"] / "alpha.jsonl").write_text("one\n")
    world.run(a)
    old = git("rev-parse", "refs/relate-own/alpha", cwd=a["store"]).stdout.strip()
    (a["shared"] / "alpha.jsonl").write_text("one\ntwo\n")
    world.run(a)
    # the reply of that second push is "lost": the bridge's own records still point at the first commit
    git("update-ref", "refs/relate-own/alpha", old, cwd=a["store"])
    git("update-ref", "-d", "refs/relate-pending/alpha", cwd=a["store"])
    assert world.run(a).returncode == 0
    st = world.state(a)
    assert st["overwritten_rounds"] == 0 and st["pushes"] == 2
    assert git("rev-parse", "refs/relate-own/alpha", cwd=a["store"]).stdout.strip() == world.branch_commit("relate/alpha")
    # but different files on the remote are an overwrite
    world.junk_branch("relate/alpha", {"alpha.jsonl": "junk\n"})
    world.run(a)
    assert world.state(a)["overwritten_rounds"] == 1


def test_junk_branches_are_capped_and_never_hold_back_our_own_push(world):
    a, b = world.laptop("alpha"), world.laptop("beta")
    (a["shared"] / "alpha.jsonl").write_text("one\n")
    (b["shared"] / "beta.jsonl").write_text("b\n")
    many_junk(world, [f"j{i:02d}" for i in range(80)])
    assert world.run(a).returncode == 0
    assert world.branch_commit("relate/alpha")  # pushed in the first round, before any of the reading
    st = world.state(a)
    assert st["skipped_last_round"].get("branches", 0) >= 16
    assert st["last_slow_round"]["skipped"]
    assert any("capped round" in w for w in world.warnings(a))
    world.run(b)
    world.run(a)
    assert (a["shared"] / "beta.jsonl").read_text() == "b\n"  # copies named in slips or sorted first are still heard


def test_slip_check_results_are_kept_on_disk_across_restarts(world, tmp_path):
    real, reader = world.laptop("real"), world.laptop("reader")
    name = world.slip(real["shared"])
    body = (real["shared"] / "slips" / name).read_bytes()
    world.junk_branch("relate/evil", {"evil.jsonl": "e\n", f"slips/{name}": body, f"slips/{name}.sig": "bm90IGEgc2ln\n"})
    counter = tmp_path / "calls"
    wrapper = tmp_path / "py.sh"
    wrapper.write_text(f"#!/bin/sh\ncase \"$*\" in *--owner-pub*) echo x >> {counter};; esac\nexec {sys.executable} \"$@\"\n")
    wrapper.chmod(0o755)
    cmd = [sys.executable, str(BRIDGE), str(reader["shared"]), world.url, "--mine", "reader", "--git-store", str(reader["store"]),
           "--home-id", reader["home"], "--owner-pub", str(world.pub), "--python", str(wrapper), "--log", str(reader["log"]), "--once"]
    for _ in range(3):
        assert subprocess.run(cmd, capture_output=True, text=True, env=ENV).returncode == 0
    assert counter.read_text().count("x") == 1
    assert (reader["store"] / "relate-slipcache.json").exists()


def test_the_persons_own_ssh_command_is_kept(world, tmp_path):
    marker = tmp_path / "used"
    script = tmp_path / "myssh.sh"
    script.write_text(f"#!/bin/sh\ntouch {marker}\nexit 1\n")
    script.chmod(0o755)
    gcfg = tmp_path / "gitconfig"
    gcfg.write_text(f"[core]\n\tsshCommand = {script}\n")
    a = world.laptop("alpha")
    (a["shared"] / "alpha.jsonl").write_text("one\n")
    env = dict(ENV, GIT_CONFIG_GLOBAL=str(gcfg))
    env.pop("GIT_SSH_COMMAND", None)
    cmd = [sys.executable, str(BRIDGE), str(a["shared"]), "git:ssh://git@127.0.0.1:1/team/repo.git", "--mine", "alpha",
           "--git-store", str(a["store"]), "--home-id", a["home"], "--owner-pub", str(world.pub), "--python", sys.executable,
           "--log", str(a["log"]), "--once"]
    r = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=60)
    assert marker.exists() and r.returncode == 1 and "cannot reach the remote" in r.stderr


def test_an_own_file_over_the_cap_is_said(world):
    a = world.laptop("alpha")
    with open(a["shared"] / "alpha.jsonl", "wb") as f:
        f.truncate(65 * 1024 * 1024)  # sparse: nothing is written to disk
    (a["shared"] / "joins").mkdir()
    (a["shared"] / "joins" / "alpha.json").write_text("{}")
    assert world.run(a).returncode == 0
    assert world.state(a)["own_files_skipped"] == ["alpha.jsonl"]
    assert any("alpha.jsonl is not shared: it is over 64 MB" in w for w in world.warnings(a))


def load_bridge():
    import importlib.util
    spec = importlib.util.spec_from_file_location("relate_bridge_under_test", BRIDGE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_a_cached_check_is_for_a_file_name_and_a_wrong_named_local_slip_is_replaced(world):
    import hashlib
    real, reader = world.laptop("real"), world.laptop("reader")
    (real["shared"] / "real.jsonl").write_text("r\n")
    (reader["shared"] / "reader.jsonl").write_text("x\n")
    n1 = world.slip(real["shared"], version=1)
    t1 = (real["shared"] / "slips" / n1).read_bytes()
    s1 = (real["shared"] / "slips" / (n1 + ".sig")).read_text()
    world.run(real)
    world.run(reader)
    assert (reader["shared"] / "slips" / n1).read_bytes() == t1  # v1's pair is now in the reader's cache as good
    n2 = world.slip(real["shared"], version=2, allow='["add Choice (text)"]')
    t2 = (real["shared"] / "slips" / n2).read_bytes()
    # version 1's genuine bytes pushed under version 2's file name, on a branch that sorts first
    world.junk_branch("relate/aaa", {"aaa.jsonl": "j\n", f"slips/{n2}": t1, f"slips/{n2}.sig": s1})
    # and a laptop already holding the wrong bytes under that name (as the earlier fault left it)
    (reader["shared"] / "slips" / n2).write_bytes(t1)
    (reader["shared"] / "slips" / (n2 + ".sig")).write_text(s1)
    world.run(real)
    for _ in range(2):
        world.run(reader)
    got = (reader["shared"] / "slips" / n2).read_bytes()
    assert got == t2 and hashlib.sha256(got).hexdigest()[:12] == n2.split(".")[2]


def test_a_joining_laptops_request_is_heard_through_seventy_junk_branches(world):
    owner, maya = world.laptop("owner"), world.laptop("maya")
    (owner["shared"] / "owner.jsonl").write_text("o\n")
    world.slip(owner["shared"], helper="owner-helper")
    world.run(owner)
    many_junk(world, [f"a{i:02d}" for i in range(70)])
    (maya["shared"] / "joins").mkdir()
    (maya["shared"] / "joins" / "maya.json").write_text('{"request": "maya"}')
    assert world.run(maya).returncode == 0
    for rounds in range(1, 8):
        world.run(owner)
        if (owner["shared"] / "joins" / "maya.json").exists():
            break
    # 71 branches, 16 fetched per round, oldest-looked-at first: every branch is fetched and read within ceil(71 / 16) = 5 rounds
    assert (owner["shared"] / "joins" / "maya.json").read_text() == '{"request": "maya"}'
    assert rounds <= 5


def junk_pairs(world, branches, per):
    import hashlib
    for b in range(branches):
        files = {f"zz{b:02d}.jsonl": "j\n", f"joins/zz{b:02d}.json": '{"request": "junk"}'}
        for k in range(per):
            body = f'helper = "junk{b}x{k}"\nversion = 1\nallow = []\n'.encode()
            name = f"junk{b}x{k}.v1.{hashlib.sha256(body).hexdigest()[:12]}.toml"
            files[f"slips/{name}"] = body
            files[f"slips/{name}.sig"] = "bm90IGEgc2lnbmF0dXJl\n"
        world.junk_branch(f"relate/zz{b:02d}", files)


def test_a_real_slip_arrives_through_junk_pairs_that_outnumber_the_check_budget(world):
    real, reader = world.laptop("zreal"), world.laptop("reader")
    (real["shared"] / "zreal.jsonl").write_text("r\n")
    name = world.slip(real["shared"], helper="new-helper")
    world.run(real)
    junk_pairs(world, 25, 10)  # 250 junk pairs with right-looking names against 20 checks a round
    for rounds in range(1, 5):
        world.run(reader)
        if (reader["shared"] / "slips" / name).exists():
            break
    # 26 branches with pairs to check, 20 checks a round, one branch at a time in turn: within ceil(26 / 20) = 2 rounds
    assert (reader["shared"] / "slips" / name).exists() and rounds <= 2


def test_a_slip_under_an_installed_helper_is_checked_first(world):
    real, reader = world.laptop("zreal"), world.laptop("reader")
    (real["shared"] / "zreal.jsonl").write_text("r\n")
    world.slip(reader["shared"], helper="team-helper", version=1)
    name2 = world.slip(real["shared"], helper="team-helper", version=2)
    world.run(real)
    junk_pairs(world, 25, 10)
    world.run(reader)
    assert (reader["shared"] / "slips" / name2).exists()  # in the first round


def test_the_slip_cache_never_drops_a_slip_that_is_on_disk_or_whose_helper_is_installed():
    b = load_bridge()
    cache = {f"junk{i}.v1.aaaaaaaaaaaa.toml|x|y|p": False for i in range(10)}
    cache["keep.v1.bbbbbbbbbbbb.toml|x|y|p"] = True
    cache["other.v2.cccccccccccc.toml|x|y|p"] = True
    cache.update({f"late{i}.v1.dddddddddddd.toml|x|y|p": False for i in range(5)})
    protected = lambda k: k.split("|", 1)[0] == "keep.v1.bbbbbbbbbbbb.toml" or k.startswith("other.")
    b.trim_slip_cache(cache, protected, 3)
    assert "keep.v1.bbbbbbbbbbbb.toml|x|y|p" in cache and "other.v2.cccccccccccc.toml|x|y|p" in cache
    assert len(cache) == 3 and not any(k.startswith("junk0.") for k in cache)  # oldest unprotected went first


def test_git_mode_refuses_a_python_older_than_3_11_for_the_slip_check(world, tmp_path):
    a = world.laptop("alpha")
    (a["shared"] / "alpha.jsonl").write_text("one\n")
    old = tmp_path / "oldpython"
    old.write_text("#!/bin/sh\nexit 1\n")  # stands for a Python that answers "older than 3.11"
    old.chmod(0o755)
    r = subprocess.run([sys.executable, str(BRIDGE), str(a["shared"]), world.url, "--mine", "alpha", "--git-store", str(a["store"]),
                        "--home-id", a["home"], "--owner-pub", str(world.pub), "--python", str(old), "--once"],
                       capture_output=True, text=True, env=ENV)
    assert r.returncode == 1 and "needs the kit's Python (3.11 or later" in r.stderr
    # the bridge itself runs under any Python 3.8 or later: a plain system python3 older than 3.11 works when --python is the kit's
    plain = shutil.which("python3", path="/usr/bin")
    if plain and subprocess.run([plain, "-c", "import sys; sys.exit(sys.version_info >= (3, 11))"]).returncode == 0:
        r = subprocess.run([plain, str(BRIDGE), str(a["shared"]), world.url, "--mine", "alpha", "--git-store", str(a["store"]),
                            "--home-id", a["home"], "--owner-pub", str(world.pub), "--python", sys.executable, "--once"],
                           capture_output=True, text=True, env=ENV)
        assert r.returncode == 0, r.stderr


def test_a_branch_whose_fetch_times_out_is_backed_off_from_for_longer_each_time(world):
    b = load_bridge()
    a = world.laptop("alpha")
    (a["shared"] / "alpha.jsonl").write_text("one\n")
    args = b.parse_args([str(a["shared"]), world.url, "--mine", "alpha", "--git-store", str(a["store"]), "--home-id", a["home"],
                         "--owner-pub", str(world.pub), "--python", sys.executable])
    bridge = b.GitBridge(args, b.Logger(str(a["log"])))
    bridge.check_start()
    real_git = bridge.git

    def slow(*a_, **k):
        if a_ and a_[0] == "fetch":
            raise subprocess.TimeoutExpired("git", 1)
        return real_git(*a_, **k)

    bridge.git = slow
    steps = []
    for n in range(1, 12):
        bridge.round_no = n
        if bridge.is_backed_off("slowpoke"):
            continue  # skipped this round, as the round does
        bridge.fetch(["slowpoke"])
        steps.append(bridge.backoff["slowpoke"][1])
    assert steps[:4] == [1, 2, 4, 8]
    bridge.save_state()
    assert bridge.state["fetch_backoff"]["slowpoke"] > 0


def many_junk_joins(world, names):
    """Each junk branch holds a join request under its own name, as a real joiner's branch would."""
    w = world.tmp / "junk-joins"
    shutil.rmtree(w, ignore_errors=True)
    w.mkdir()
    git("init", "-q", cwd=w)
    git("config", "user.email", "x@x", cwd=w)
    git("config", "user.name", "x", cwd=w)
    for n in names:
        (w / "joins").mkdir(exist_ok=True)
        (w / "joins" / f"{n}.json").write_text('{"request": "junk"}')
        git("add", "-A", cwd=w)
        git("commit", "-q", "-m", n, cwd=w)
        git("push", "-q", "--force", f"file://{world.remote}", f"HEAD:refs/heads/relate/{n}", cwd=w)


def test_junk_join_requests_do_not_keep_a_real_joiner_out(world):
    """Join files earn no place at the front; a quarter of the slots always go to the branches looked at longest ago.
    Static junk: every branch is fetched and read within ceil(71 / 16) = 5 rounds (the stated worst case, with junk
    that changes every round, is ceil(N / 4) rounds)."""
    owner, maya = world.laptop("owner"), world.laptop("maya")
    (owner["shared"] / "owner.jsonl").write_text("o\n")
    world.run(owner)
    many_junk_joins(world, [f"a{i:02d}" for i in range(70)])
    (maya["shared"] / "joins").mkdir()
    (maya["shared"] / "joins" / "maya.json").write_text('{"request": "maya"}')
    assert world.run(maya).returncode == 0
    for rounds in range(1, 8):
        world.run(owner)
        if (owner["shared"] / "joins" / "maya.json").exists():
            break
    assert (owner["shared"] / "joins" / "maya.json").read_text() == '{"request": "maya"}'
    assert rounds <= 5


def test_a_new_slip_from_an_installed_copys_branch_arrives_in_one_round_through_junk(world):
    owner, reader = world.laptop("owner"), world.laptop("reader")
    (owner["shared"] / "owner.jsonl").write_text("o\n")
    world.slip(reader["shared"], helper="reader-helper", extra='copy = "owner"\n')  # an installed slip naming the owner's copy
    name = world.slip(owner["shared"], helper="new-helper")
    world.run(owner)
    junk_pairs(world, 25, 10)  # junk branches, each with a junk join request and 10 junk pairs
    world.run(reader)
    assert (reader["shared"] / "slips" / name).exists()


def test_a_bad_value_in_the_state_file_resets_to_zero_and_the_bridge_runs(world):
    a = world.laptop("alpha")
    (a["shared"] / "alpha.jsonl").write_text("one\n")
    world.run(a)
    state = world.state(a)
    state.update({"rounds": "many", "pushes": 1.5, "check_rotor": [], "slow_rounds": True, "deleted_rounds": -3,
                  "overwritten_by_copy": 5, "unchanged_skips": None})
    (a["store"] / "relate-state.json").write_text(json.dumps(state))
    r = world.run(a)
    assert r.returncode == 0, r.stderr
    st = world.state(a)
    assert st["rounds"] == 1 and st["pushes"] == 0 and st["overwritten_by_copy"] == {}
    assert sum("was not a whole number; reset to zero" in w for w in world.warnings(a)) >= 6
    (a["store"] / "relate-state.json").write_text("[1, 2]")  # not even an object
    assert world.run(a).returncode == 0


def test_kept_slip_check_results_are_only_for_pairs_on_disk_and_are_capped(world):
    import hashlib
    b = load_bridge()
    a = world.laptop("alpha")
    (a["shared"] / "alpha.jsonl").write_text("one\n")
    name = world.slip(a["shared"], helper="owner-helper")
    args = b.parse_args([str(a["shared"]), world.url, "--mine", "alpha", "--git-store", str(a["store"]), "--home-id", a["home"],
                         "--owner-pub", str(world.pub), "--python", sys.executable])
    bridge = b.GitBridge(args, b.Logger(str(a["log"])))
    bridge.check_start()
    toml = (a["shared"] / "slips" / name).read_bytes()
    sig = (a["shared"] / "slips" / (name + ".sig")).read_bytes()
    exact = f"{name}|{hashlib.sha256(toml).hexdigest()}|{hashlib.sha256(sig).hexdigest()}|{bridge.pub_tag}"
    assert bridge.slip_keys_on_disk() == {exact}
    cache = {exact: True}  # the oldest entry: only protection keeps it
    for i in range(b.MAX_SLIP_CACHE + 1000):  # junk results under the installed helper's name and under the installed name itself
        cache[f"owner-helper.v{i + 5}.{i:012x}.toml|{i:064x}|{i:064x}|{bridge.pub_tag}"] = False
        cache[f"{name}|{i + 1:064x}|{i:064x}|{bridge.pub_tag}"] = False
    bridge.slip_cache, bridge.slip_cache_dirty = cache, True
    bridge.save_state()
    assert exact in bridge.slip_cache and len(bridge.slip_cache) <= b.MAX_SLIP_CACHE
    assert len(json.loads((a["store"] / "relate-slipcache.json").read_text())) <= b.MAX_SLIP_CACHE


def test_branches_that_cannot_be_fetched_do_not_keep_a_joiner_out(world):
    """64 junk branches whose fetch always fails (a stand-in refuses them): each try counts as a look and backed-off branches
    take no slot, so the joiner's branch is fetched and read in round 2."""
    b = load_bridge()
    owner, maya = world.laptop("owner"), world.laptop("maya")
    (owner["shared"] / "owner.jsonl").write_text("o\n")
    names = [f"a{i:02d}" for i in range(64)]
    many_junk_joins(world, names)
    (maya["shared"] / "joins").mkdir()
    (maya["shared"] / "joins" / "maya.json").write_text('{"request": "maya"}')
    assert world.run(maya).returncode == 0
    args = b.parse_args([str(owner["shared"]), world.url, "--mine", "owner", "--git-store", str(owner["store"]), "--home-id",
                         owner["home"], "--owner-pub", str(world.pub), "--python", sys.executable])
    bridge = b.GitBridge(args, b.Logger(str(owner["log"])))
    bridge.check_start()
    real_git = bridge.git

    def refuse(*a, **k):
        if a and a[0] == "fetch" and any(f"relate/{n}:" in x for x in a for n in names):
            return subprocess.CompletedProcess(a, 1, b"", b"fatal: refused (stand-in)\n")
        return real_git(*a, **k)

    bridge.git = refuse
    for rounds in range(1, 7):
        bridge.round()
        if (owner["shared"] / "joins" / "maya.json").exists():
            break
    assert (owner["shared"] / "joins" / "maya.json").read_text() == '{"request": "maya"}'
    assert rounds <= 3
    assert bridge.state["skipped_last_round"].get("backed_off", 0) > 0


def test_the_first_group_is_slip_checked_in_turns_too(world):
    """Copies named in installed slips are checked first, but not always in the same name order: with 40 such branches and 20
    checks a round, every branch gets its turn within 2 rounds even when no result is ever final (so nothing is cached)."""
    import hashlib
    b = load_bridge()
    a = world.laptop("reader")
    args = b.parse_args([str(a["shared"]), world.url, "--mine", "reader", "--git-store", str(a["store"]), "--home-id", a["home"],
                         "--owner-pub", str(world.pub), "--python", sys.executable])
    bridge = b.GitBridge(args, b.Logger(str(a["log"])))
    bridge.check_start()
    blobs, branches, names = {}, {}, [f"c{i:02d}" for i in range(40)]
    for i, x in enumerate(names):
        body = f"pair {i}".encode()
        n = f"h{i:02d}.v1.{hashlib.sha256(body).hexdigest()[:12]}.toml"
        blobs[f"t{i}"], blobs[f"s{i}"] = body, b"sig"
        branches[x] = {"jsonl": None, "join": None, "slips": {n: f"t{i}", n + ".sig": f"s{i}"}}
    bridge.blob = lambda oid, cap: blobs[oid]
    checked = []

    def undecided(n, toml, sig):
        checked.append(n)
        return None, "stand-in: no answer"

    bridge.slipcheck = undecided
    for _ in range(2):
        bridge.checks_left = b.MAX_SLIP_CHECKS
        bridge.take_slips(branches, set(names))
    assert len(set(checked)) == 40, sorted(set(checked))


def test_a_stop_signal_ends_a_slow_fetch_within_seconds(world, tmp_path):
    import signal
    import time
    slow = tmp_path / "slow-ssh.sh"
    marker = tmp_path / "started"
    slow.write_text(f"#!/bin/sh\necho $$ > {marker}\nexec sleep 60\n")
    slow.chmod(0o755)
    a = world.laptop("alpha")
    (a["shared"] / "alpha.jsonl").write_text("one\n")
    env = dict(ENV)
    env.pop("GIT_SSH_COMMAND", None)
    proc = subprocess.Popen([sys.executable, str(BRIDGE), str(a["shared"]), "git:ssh://git@127.0.0.1/team/repo.git", "--mine", "alpha",
                             "--git-store", str(a["store"]), "--home-id", a["home"], "--owner-pub", str(world.pub),
                             "--python", sys.executable, "--git-config", f"core.sshCommand={slow}"],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    try:
        t0 = time.time()
        while not marker.exists() and time.time() - t0 < 30:
            time.sleep(0.1)
        assert marker.exists(), "the slow ssh command never started"
        child = int(marker.read_text())
        t1 = time.time()
        proc.send_signal(signal.SIGTERM)
        assert proc.wait(timeout=10) == 0
        assert time.time() - t1 < 5
        for _ in range(30):
            try:
                os.kill(child, 0)
            except ProcessLookupError:
                break
            time.sleep(0.1)
        else:
            raise AssertionError("the slow ssh child is still running")
    finally:
        if proc.poll() is None:
            proc.kill()


def test_git_config_settings_are_applied_to_every_git_command_and_other_keys_are_refused(world, tmp_path):
    b = load_bridge()
    a = world.laptop("alpha")
    (a["shared"] / "alpha.jsonl").write_text("one\n")
    base = [str(a["shared"]), "git:pantry:repo", "--mine", "alpha", "--git-store", str(a["store"]), "--home-id", a["home"],
            "--owner-pub", str(world.pub), "--python", sys.executable]
    # a rewritten address (url.<base>.insteadOf) is applied: `pantry:repo` reaches the bare repo
    r = subprocess.run([sys.executable, str(BRIDGE), *base, "--once", "--git-config",
                        f"url.file://{world.remote}.insteadOf=pantry:repo"], capture_output=True, text=True, env=ENV)
    assert r.returncode == 0, r.stderr
    assert world.branch_commit("relate/alpha")
    # the families the project's wiring needs are accepted; anything else is refused
    for ok in ("core.sshCommand=ssh -i key", "credential.helper=store", "http.proxy=http://p:1", "url.x.pushInsteadOf=y"):
        assert b.parse_args([*base, "--git-config", ok]).git_config == [ok]
    for bad in ("core.hooksPath=/x", "core.editor=vi", "alias.x=!sh", "credential=x", "http", "url.x.other=y", "core.sshCommand\n=x"):
        r = subprocess.run([sys.executable, str(BRIDGE), *base, "--once", "--git-config", bad], capture_output=True, text=True, env=ENV)
        assert r.returncode == 2 and "only core.sshCommand" in r.stderr, (bad, r.stderr)
    r = subprocess.run([sys.executable, str(BRIDGE), str(a["shared"]), str(a["shared"]), "--mine", "alpha", "--git-config", "http.x=y"],
                       capture_output=True, text=True, env=ENV)
    assert r.returncode == 2 and "only with a git:" in r.stderr


def test_an_installed_copys_record_arrives_before_any_junk_fetch_starts(world):
    """Installed copies' branches are fetched and read in a phase of their own, first. A stand-in remote that is slow (and then
    fails) for junk branches therefore cannot delay them: the record is already in the folder when the first junk fetch starts."""
    import time
    b = load_bridge()
    owner, reader = world.laptop("owner"), world.laptop("reader")
    (owner["shared"] / "owner.jsonl").write_text("owner record 1\n")
    (reader["shared"] / "reader.jsonl").write_text("r\n")
    world.slip(reader["shared"], helper="reader-helper", extra='copy = "owner"\n')  # installed, and it names the owner's copy
    world.run(owner)
    junk = [f"a{i:02d}" for i in range(30)]
    many_junk_joins(world, junk)
    args = b.parse_args([str(reader["shared"]), world.url, "--mine", "reader", "--git-store", str(reader["store"]), "--home-id",
                         reader["home"], "--owner-pub", str(world.pub), "--python", sys.executable])
    bridge = b.GitBridge(args, b.Logger(str(reader["log"])))
    bridge.check_start()
    real_git = bridge.git
    seen = []

    def slow_for_junk(*a, **k):
        if a and a[0] == "fetch" and any(f"relate/{n}:" in x for x in a for n in junk):
            seen.append((reader["shared"] / "owner.jsonl").exists())  # was the owner's record taken in before this?
            time.sleep(1)  # stands for a fetch that hangs
            return subprocess.CompletedProcess(a, 1, b"", b"fatal: timed out (stand-in)\n")
        return real_git(*a, **k)

    bridge.git = slow_for_junk
    bridge.round()
    assert seen and seen[0] is True, seen
    assert (reader["shared"] / "owner.jsonl").read_text() == "owner record 1\n"


def test_stale_lock_files_in_the_store_are_cleared_at_the_start_of_every_round(world):
    b = load_bridge()
    a = world.laptop("alpha")
    (a["shared"] / "alpha.jsonl").write_text("one\n")
    args = b.parse_args([str(a["shared"]), world.url, "--mine", "alpha", "--git-store", str(a["store"]), "--home-id", a["home"],
                         "--owner-pub", str(world.pub), "--python", sys.executable, "--push-pace", "0"])  # two pushes in a row: no wait between them
    bridge = b.GitBridge(args, b.Logger(str(a["log"])))
    bridge.check_start()
    assert bridge.round()
    locks = [a["store"] / "refs" / "relate-own" / "alpha.lock", a["store"] / "packed-refs.lock", a["store"] / "index.lock",
             a["store"] / "refs" / "relate-pending" / "alpha.lock", a["store"] / "objects" / "info" / "commit-graphs.lock"]
    for lk in locks:
        lk.parent.mkdir(parents=True, exist_ok=True)
        lk.write_text("")  # as left by a killed git, just now (not old)
    (a["shared"] / "alpha.jsonl").write_text("one\ntwo\n")
    assert bridge.round()
    assert not any(lk.exists() for lk in locks)
    assert bridge.state["pushes"] == 2
    assert any("removed a stale lock file" in w for w in world.warnings(a))


def test_git_settings_in_a_private_file_never_show_on_any_command_line(world, tmp_path):
    import signal
    import time
    secret = "S3CRET-VALUE-9f2a71"
    snapshot, marker = tmp_path / "ps-snapshot", tmp_path / "started"
    slow = tmp_path / "slow-ssh.sh"
    slow.write_text(f"#!/bin/sh\nps -axww -o pid=,ppid=,command= > {snapshot}\necho $$ > {marker}\nexec sleep 60\n")
    slow.chmod(0o755)
    cfg = tmp_path / "git-config"
    cfg.write_text(f"# the project's own settings\nhttp.extraHeader=X-Secret: {secret}\ncore.sshCommand={slow}\n")
    cfg.chmod(0o600)
    a = world.laptop("alpha")
    (a["shared"] / "alpha.jsonl").write_text("one\n")
    env = dict(ENV)
    env.pop("GIT_SSH_COMMAND", None)
    base = [sys.executable, str(BRIDGE), str(a["shared"]), "git:ssh://git@127.0.0.1/team/repo.git", "--mine", "alpha", "--git-store",
            str(a["store"]), "--home-id", a["home"], "--owner-pub", str(world.pub), "--python", sys.executable,
            "--git-config-file", str(cfg)]
    proc = subprocess.Popen(base, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    try:
        t0 = time.time()
        while not marker.exists() and time.time() - t0 < 30:
            time.sleep(0.1)
        assert marker.exists(), "the slow ssh command never started"
        rows = [x.split(None, 2) for x in snapshot.read_text().splitlines() if x.strip()]
        rows = [(int(r[0]), int(r[1]), r[2] if len(r) > 2 else "") for r in rows]
        tree, grew = {proc.pid}, True
        while grew:  # the bridge and everything it started (other processes on this machine are none of its business)
            grew = False
            for pid, ppid, _ in rows:
                if ppid in tree and pid not in tree:
                    tree.add(pid)
                    grew = True
        mine = [cmd for pid, _, cmd in rows if pid in tree]
        assert any("--git-config-file" in c and "shared-bridge/bridge.py" in c for c in mine)  # the bridge's own command line is there
        assert len(mine) >= 3 and any("ls-remote" in c for c in mine)  # and git's
        assert not any(secret in c for c in mine)  # no value on the bridge's, git's or ssh's command line
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=10)
    finally:
        if proc.poll() is None:
            proc.kill()
    # the file is applied: an insteadOf rewrite in it reaches the bare repo
    cfg2 = tmp_path / "git-config-2"
    cfg2.write_text(f"url.file://{world.remote}.insteadOf=pantry:repo\n")
    cfg2.chmod(0o600)
    r = subprocess.run([sys.executable, str(BRIDGE), str(a["shared"]), "git:pantry:repo", "--mine", "alpha", "--git-store",
                        str(a["store"]), "--home-id", a["home"], "--owner-pub", str(world.pub), "--python", sys.executable,
                        "--git-config-file", str(cfg2), "--once"], capture_output=True, text=True, env=ENV)
    assert r.returncode == 0, r.stderr
    assert world.branch_commit("relate/alpha")
    # a file others can read, or with a key outside the allowed families, is refused
    cfg2.chmod(0o644)
    r = subprocess.run([*base[:-1], str(cfg2), "--once"], capture_output=True, text=True, env=ENV)
    assert r.returncode == 2 and "mode 0600" in r.stderr
    cfg2.chmod(0o600)
    cfg2.write_text("core.hooksPath=/x\n")
    r = subprocess.run([*base[:-1], str(cfg2), "--once"], capture_output=True, text=True, env=ENV)
    assert r.returncode == 2 and "only core.sshCommand" in r.stderr


# ---- push pacing, a person's change at once, invites/ (docs/sync.md, "Git mode")

def count_pushes(world):
    """Real pushes, counted at the remote: a post-receive hook appends one line (the time and the branch) per branch updated."""
    log = world.tmp / "pushes.log"
    hook = world.remote / "hooks" / "post-receive"
    hook.write_text(f"#!{sys.executable}\nimport sys, time\n"
                    f"for line in sys.stdin.read().splitlines():\n"
                    f"    open({str(log)!r}, 'a').write(repr(time.time()) + ' ' + line.split()[-1] + chr(10))\n")
    hook.chmod(0o755)
    return log


def push_lines(log):
    try:
        return [(float(x.split()[0]), x.split()[1]) for x in log.read_text().splitlines()]
    except OSError:
        return []


def push_times(log):
    return [t for t, _ in push_lines(log)]


def start_bridge(world, lap, *extra):
    return subprocess.Popen([sys.executable, str(BRIDGE), str(lap["shared"]), world.url, "--mine", lap["copy"],
                             "--git-store", str(lap["store"]), "--home-id", lap["home"], "--owner-pub", str(world.pub),
                             "--python", sys.executable, "--log", str(lap["log"]), "--every", "0.2", *extra],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=ENV)


def stop_all(procs):
    for p in procs:
        if p.poll() is None:
            p.terminate()
    for p in procs:
        try:
            p.wait(timeout=20)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


def machine_slips(world, laps):
    """Every laptop's folder holds the three machine slips (a key line and a copy line), so each counts three laptops."""
    _, pub = keys.generate_keypair()
    keyfile = world.tmp / "machine.pub"
    keys.save_public_key(pub, keyfile)
    key = keyfile.read_text().strip()
    for lap in laps:
        for other in laps:
            world.slip(lap["shared"], helper=f"{other['copy']}-helper", extra=f'key = "{key}"\ncopy = "{other["copy"]}"\n')


def test_three_laptops_changing_every_second_push_at_most_six_times_a_minute(world):
    """Scaled 20 to 1: --push-pace 0.5 stands for 10 s, so three laptops wait 1.5 s (30 s really), and 3 s of the test stand
    for the real minute: no 3 s window may hold more than 6 pushes, and no laptop pushes twice within 1.5 s."""
    import threading
    import time
    laps = [world.laptop(c) for c in ("alpha", "beta", "gamma")]
    machine_slips(world, laps)
    log = count_pushes(world)
    procs = [start_bridge(world, lap, "--push-pace", "0.5") for lap in laps]
    stop = threading.Event()

    def writer():
        n = 0
        while not stop.is_set():
            n += 1
            for lap in laps:
                with open(lap["shared"] / f"{lap['copy']}.jsonl", "a") as f:
                    f.write(f"change {n}\n")
            stop.wait(0.2)  # a change every 0.2 s of test time is every 4 s really; the pace is what holds the pushes back

    t = threading.Thread(target=writer)
    t.start()
    try:
        time.sleep(11)
    finally:
        stop.set()
        t.join()
        stop_all(procs)
    times = sorted(push_times(log))
    assert len(times) >= 9, times  # they do push (first pushes at once, then one a wait): 3 laptops over 11 s
    for t0 in times:
        assert len([x for x in times if t0 <= x < t0 + 3.0]) <= 6, times  # at most 6 in any real minute
    for lap in laps:  # the cause: each laptop's own pushes are at least its wait (3 x 0.5 s) apart
        own = sorted(t for t, ref in push_lines(log) if ref == f"refs/heads/relate/{lap['copy']}")
        assert len(own) >= 3 and all(y - x >= 1.5 for x, y in zip(own, own[1:])), own
    assert all(p.poll() is not None for p in procs)


def test_a_persons_change_is_pushed_in_the_next_round_even_in_the_middle_of_the_wait(world):
    import time
    a = world.laptop("alpha")
    marker = world.tmp / "push-now"
    log = count_pushes(world)
    (a["shared"] / "alpha.jsonl").write_text("one\n")
    proc = start_bridge(world, a, "--push-pace", "600", "--push-marker", str(marker))
    try:
        end = time.time() + 30
        while len(push_times(log)) < 1 and time.time() < end:
            time.sleep(0.1)
        assert len(push_times(log)) == 1
        (a["shared"] / "alpha.jsonl").write_text("one\ntwo\n")
        time.sleep(2.0)  # many rounds (0.2 s each) inside a 600 s wait: nothing is pushed
        assert len(push_times(log)) == 1
        marker.write_text("now\n")
        t0 = time.time()
        while len(push_times(log)) < 2 and time.time() - t0 < 10:
            time.sleep(0.05)
        assert len(push_times(log)) == 2, "the marker did not make the bridge push"
        assert time.time() - t0 < 3.0  # one round (0.2 s) plus the push, not the 600 s wait
        end = time.time() + 5
        while marker.exists() and time.time() < end:
            time.sleep(0.05)
        assert not marker.exists()
        assert world.branch_commit("relate/alpha")
    finally:
        stop_all([proc])


def test_a_marker_skips_the_wait_once_and_a_refused_push_goes_back_to_the_pace(world):
    """A remote that refuses every push (a pre-receive hook, which also counts each attempt): the marker makes one more try, then
    the bridge keeps to the pace (600 s here), so the attempts do not follow every round."""
    import time
    a = world.laptop("alpha")
    marker = world.tmp / "push-now"
    tries = world.tmp / "tries.log"
    hook = world.remote / "hooks" / "pre-receive"
    hook.write_text(f"#!{sys.executable}\nimport sys\nsys.stdin.read()\nopen({str(tries)!r}, 'a').write('x' + chr(10))\nsys.exit(1)\n")
    hook.chmod(0o755)
    count = lambda: len(tries.read_text().splitlines()) if tries.exists() else 0
    (a["shared"] / "alpha.jsonl").write_text("one\n")
    proc = start_bridge(world, a, "--push-pace", "600", "--push-marker", str(marker))
    try:
        end = time.time() + 30
        while count() < 1 and time.time() < end:
            time.sleep(0.1)
        assert count() == 1   # the first push is never held back; it is refused
        marker.write_text("now\n")
        end = time.time() + 15
        while count() < 2 and time.time() < end:
            time.sleep(0.05)
        assert count() == 2, "the marker did not make one more try"
        end = time.time() + 10
        while marker.exists() and time.time() < end:
            time.sleep(0.05)
        assert not marker.exists()   # the marker goes after the refused try
        time.sleep(3.0)   # fifteen rounds (0.2 s each) inside the 600 s wait: no further try
        assert count() == 2, count()
    finally:
        stop_all([proc])


def test_a_branch_in_the_way_that_cannot_be_removed_counts_as_a_push_and_goes_back_to_the_pace(world):
    """A branch under relate/alpha/ stops relate/alpha from existing; the remote refuses every deletion (a pre-receive hook, which
    counts each attempt). The failed deletion is a push tried: the marker goes after it and the attempts keep to the pace."""
    import time
    a = world.laptop("alpha")
    marker = world.tmp / "push-now"
    tries = world.tmp / "tries.log"
    world.junk_branch("relate/alpha/inner", {"x.txt": "x"})
    hook = world.remote / "hooks" / "pre-receive"
    hook.write_text(f"#!{sys.executable}\nimport sys\nsys.stdin.read()\nopen({str(tries)!r}, 'a').write('x' + chr(10))\nsys.exit(1)\n")
    hook.chmod(0o755)
    count = lambda: len(tries.read_text().splitlines()) if tries.exists() else 0
    (a["shared"] / "alpha.jsonl").write_text("one\n")
    proc = start_bridge(world, a, "--push-pace", "600", "--push-marker", str(marker))
    try:
        end = time.time() + 30
        while count() < 1 and time.time() < end:
            time.sleep(0.1)
        assert count() == 1   # the first try is never held back; it is refused
        marker.write_text("now\n")
        end = time.time() + 15
        while count() < 2 and time.time() < end:
            time.sleep(0.05)
        assert count() == 2, "the marker did not make one more try"
        end = time.time() + 10
        while marker.exists() and time.time() < end:
            time.sleep(0.05)
        assert not marker.exists()   # the marker goes after the refused deletion
        time.sleep(3.0)   # fifteen rounds (0.2 s each) inside the 600 s wait: no further try
        assert count() == 2, count()
    finally:
        stop_all([proc])


def test_a_marker_with_nothing_new_pushes_nothing_and_is_removed(world):
    a = world.laptop("alpha")
    marker = world.tmp / "push-now"
    (a["shared"] / "alpha.jsonl").write_text("one\n")
    assert world.run(a, extra=["--push-marker", str(marker)]).returncode == 0
    marker.write_text("now\n")
    assert world.run(a, extra=["--push-marker", str(marker)]).returncode == 0
    assert world.state(a)["pushes"] == 1 and not marker.exists()


def test_the_wait_follows_the_machine_slips_in_the_folder(world):
    mod = load_bridge()
    a = world.laptop("alpha")
    args = mod.parse_args([str(a["shared"]), world.url, "--mine", "alpha", "--git-store", str(a["store"]), "--home-id", a["home"],
                           "--owner-pub", str(world.pub), "--push-pace", "2"])
    b = mod.GitBridge(args, mod.Logger(None))
    assert b.laptops() == 1  # no slips: at least one
    _, pub = keys.generate_keypair()
    keyfile = world.tmp / "m.pub"
    keys.save_public_key(pub, keyfile)
    key = keyfile.read_text().strip()
    world.slip(a["shared"], helper="alpha-helper", extra=f'key = "{key}"\ncopy = "alpha"\n')
    world.slip(a["shared"], helper="beta-helper", extra=f'key = "{key}"\ncopy = "beta"\n')
    world.slip(a["shared"], helper="beta-helper", version=2, extra=f'key = "{key}"\ncopy = "beta"\n')  # the same laptop again
    world.slip(a["shared"], helper="emma", extra=f'key = "{key}"\ncopy = "beta"\npasskey = "p"\n')  # a person's slip: no laptop of its own
    world.slip(a["shared"], helper="no-key")  # names no copy
    assert b.laptops() == 2
    world.slip(a["shared"], helper="gamma-helper", extra=f'key = "{key}"\ncopy = "gamma"\n')
    assert b.laptops() == 3  # read again when the slips change
    assert b.paced_out("alpha", urgent=False) is False  # nothing pushed yet
    b.last_push["alpha"] = __import__("time").monotonic()
    assert b.paced_out("alpha", urgent=False) is True and b.paced_out("alpha", urgent=True) is False


def test_the_push_marker_and_pace_are_for_git_mode_and_the_marker_stays_out_of_the_shared_folder(world):
    a = world.laptop("alpha")
    base = [sys.executable, str(BRIDGE), str(a["shared"]), world.url, "--mine", "alpha", "--git-store", str(a["store"]),
            "--home-id", a["home"], "--owner-pub", str(world.pub), "--once"]
    r = subprocess.run([*base, "--push-marker", str(a["shared"] / "push-now")], capture_output=True, text=True)
    assert r.returncode != 0 and "outside the shared folder" in r.stderr
    r = subprocess.run([sys.executable, str(BRIDGE), str(a["shared"]), str(a["shared"]), "--mine", "alpha", "--push-marker",
                        str(world.tmp / "m"), "--once"], capture_output=True, text=True)
    assert r.returncode != 0 and "only with a git:" in r.stderr


def invite_name(login="emma-gh", n="0123456789abcdef"):
    return f"{login}.{n}.json"


def test_invites_travel_both_ways_add_only_and_a_changed_one_is_warned_of_once(world):
    a, b = world.laptop("alpha"), world.laptop("beta")
    (a["shared"] / "alpha.jsonl").write_text("a\n")
    (b["shared"] / "beta.jsonl").write_text("b\n")
    n1, n2 = invite_name(), invite_name("matthew-gh", "fedcba9876543210")
    (a["shared"] / "invites").mkdir()
    (a["shared"] / "invites" / n1).write_text('{"invite": 1}')
    (b["shared"] / "invites").mkdir()
    (b["shared"] / "invites" / n2).write_text('{"invite": 2}')
    (a["shared"] / "invites" / "notes.txt").write_text("not an invite name")
    (a["shared"] / "invites" / invite_name("big-one", "0000000000000001")).write_bytes(b"x" * 1_000_001)
    for lap in (a, b, a, b):
        assert world.run(lap).returncode == 0
    assert (b["shared"] / "invites" / n1).read_text() == '{"invite": 1}'
    assert (a["shared"] / "invites" / n2).read_text() == '{"invite": 2}'
    assert not (b["shared"] / "invites" / "notes.txt").exists()
    assert not (b["shared"] / "invites" / invite_name("big-one", "0000000000000001")).exists()
    # a file the other side holds is never replaced; different bytes are warned of once (by one running bridge, over several rounds)
    (b["shared"] / "invites" / n1).write_text('{"invite": "changed"}')
    (a["shared"] / "alpha.jsonl").write_text("a\nmore\n")
    world.run(a)
    mod = load_bridge()
    args = mod.parse_args([str(b["shared"]), world.url, "--mine", "beta", "--git-store", str(b["store"]), "--home-id", b["home"],
                           "--owner-pub", str(world.pub), "--python", sys.executable, "--log", str(b["log"])])
    running = mod.GitBridge(args, mod.Logger(args.log))
    running.check_start()
    for _ in range(3):
        running.round()
    assert (b["shared"] / "invites" / n1).read_text() == '{"invite": "changed"}'
    assert (a["shared"] / "invites" / n1).read_text() == '{"invite": 1}'
    assert len([w for w in world.warnings(b) if f"invites/{n1} differs" in w]) == 1
    # nothing else travels: a branch holding other files under invites/ gives them to nobody
    world.junk_branch("relate/evil", {"evil.jsonl": "e\n", "invites/readme.txt": "x", "invites/emma-gh.0123456789abcdeg.json": "x"})
    world.run(a)
    assert sorted(p.name for p in (a["shared"] / "invites").iterdir()) == sorted([n1, n2, "notes.txt", invite_name("big-one", "0000000000000001")])


MARKER = '{"copy": "alpha", "release": "v1.0.0", "at": "2026-12-10T00:00:00Z", "helper": "alpha-helper", "sig": "x"}'


def test_a_release_marker_reaches_the_teammates_shared_folder_and_is_written_only_when_it_changed(world):
    a, b = world.laptop("alpha"), world.laptop("beta")
    (a["shared"] / "release").mkdir()
    (a["shared"] / "release" / "alpha.json").write_text(MARKER)
    for lap in (a, b, a, b):
        r = world.run(lap)
        assert r.returncode == 0, r.stderr
    got = b["shared"] / "release" / "alpha.json"
    assert got.read_text() == MARKER
    os.utime(got, (1, 1))
    for lap in (a, b):
        assert world.run(lap).returncode == 0
    assert got.stat().st_mtime == 1   # unchanged: not written again
    newer = MARKER.replace("v1.0.0", "v1.1.0")
    (a["shared"] / "release" / "alpha.json").write_text(newer)
    for lap in (a, b, a, b):
        assert world.run(lap).returncode == 0
    assert got.read_text() == newer


def test_a_release_marker_named_for_another_copy_or_oversized_or_not_plain_is_not_taken(world):
    b = world.laptop("beta")
    world.junk_branch("relate/alpha", {"alpha.jsonl": "a1\n", "release/gamma.json": MARKER, "release/alpha.json.bak": MARKER})
    world.junk_branch("relate/delta", {"delta.jsonl": "d1\n", "release/delta.json": "x" * 5000})
    world.junk_branch("relate/eps", {"eps.jsonl": "e1\n", "release/eps.json": MARKER}, executable=("release/eps.json",))
    world.junk_branch("relate/zeta", {"zeta.jsonl": "z1\n"}, links={"release": "/tmp"})
    for _ in range(2):
        r = world.run(b)
        assert r.returncode == 0, r.stderr
    assert (b["shared"] / "alpha.jsonl").exists() and (b["shared"] / "delta.jsonl").exists()
    assert not (b["shared"] / "release").exists() or tree_files(b["shared"] / "release") == []


def test_a_release_marker_of_the_exact_cap_is_taken(world):
    b = world.laptop("beta")
    ok = MARKER + " " * (4096 - len(MARKER))
    world.junk_branch("relate/alpha", {"alpha.jsonl": "a1\n", "release/alpha.json": ok})
    assert world.run(b).returncode == 0
    assert (b["shared"] / "release" / "alpha.json").read_text() == ok
