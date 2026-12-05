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

    def __init__(self, tmp):
        self.tmp = Path(tmp)
        self.remote = self.tmp / "github" / "team" / "pantry.git"
        self.remote.parent.mkdir(parents=True)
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

    def slip(self, folder, helper="helper-a", version=1, allow="[]", priv=None, sig_override=None):
        """Write a signed slip pair named as install_slip names it; returns the toml name."""
        import hashlib
        body = f'helper = "{helper}"\nversion = {version}\nallow = {allow}\n'.encode()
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


def test_a_second_home_with_the_same_copy_name_does_not_overwrite_the_first(world):
    first = world.laptop("alpha", home="home-first-0001", name="one")
    second = world.laptop("alpha", home="home-second-002", name="two")
    (first["shared"] / "alpha.jsonl").write_text("first home\n")
    (second["shared"] / "alpha.jsonl").write_text("second home\n")
    world.run(first)
    before = world.branch_commit("relate/alpha")
    r = world.run(second)
    assert world.branch_commit("relate/alpha") == before
    assert any("belongs to another home" in w for w in world.warnings(second))
    assert r.returncode == 0 or r.returncode == 1  # a plain line, no crash
    world.run(first)
    assert world.branch_commit("relate/alpha") == before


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
    git("config", "receive.denyNonFastForwards", "false", cwd=world.remote)
    assert world.run(a).returncode == 0  # no permanent stop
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
