"""install.sh --join: the install line that also joins (piece T of "three ways to join"). HOME is a temporary folder in
every test, the terminal is RELATE_INSTALL_TTY (never the developer's), `open` and `join` are stand-ins that record
how they were called, and the install steps themselves are stubbed or listed with --dry: nothing is downloaded."""

import os
import re
import subprocess
from pathlib import Path

import pytest

from test_install_sh import INSTALL, ROOT, SYSTEM_PATH

CODE = "rj1.abc-DEF_12.xyz"
GIT_CODE_SHAPE = "rj2.abc-DEF_12.xyz:git:aHR0cHM6Ly9leGFtcGxlLmludmFsaWQvdGVhbS9jbGlwYm9hcmQuZ2l0"   # the shape only: its check is join's

# What `bash install.sh --dry` printed before --join existed ({dir} is the project folder, {s} the seconds counter).
DRY_BEFORE = 'Dry run: every step is listed, nothing is done.\n\nStep 1 of 9 ({s} s so far): Checking this is a Mac that can run the app.\n  (dry run: not done)\n\nStep 2 of 9 ({s} s so far): Checking git is installed (macOS may open a window: click Install, then Agree).\n  (dry run: not done)\n\nStep 3 of 9 ({s} s so far): Getting the project into {dir} (or updating it; a project you ran this from is used as it is).\n  (dry run: not done)\n\nStep 4 of 9 ({s} s so far): Checking uv (a small tool that fetches Python) is installed.\n  (dry run: not done)\n\nStep 5 of 9 ({s} s so far): Getting Python 3.12 and running ./setup.\n  (dry run: not done)\n\nStep 6 of 9 ({s} s so far): Checking Node.js 22.12 or newer is available for the build (downloading it into {dir}/.tools/node if not).\n  (dry run: not done)\n\nStep 7 of 9 ({s} s so far): Building the app (about 20 seconds on a fast connection, more on a slow one; no window or password appears).\n  (dry run: not done)\n\nStep 8 of 9 ({s} s so far): Copying the app into Applications (an app of ours with the same name, or the earlier name, is replaced).\n  (dry run: not done)\n\nStep 9 of 9 ({s} s so far): Done.\n  (dry run: nothing was changed.)\n'

STUB_JOIN = """#!/bin/bash
{
  printf 'cwd=%s\\n' "$(pwd -P)"
  printf 'tty=%s\\n' "$([ -t 0 ] && echo yes || echo no)"
  read -r -t 2 line || line=""
  printf 'stdin=%s\\n' "$line"
  printf 'arg=%s\\n' "$@"
} > "$RELATE_TEST_RECORD"
exit "${RELATE_TEST_JOIN_EXIT:-0}"
"""
STUB_OPEN = """#!/bin/bash
printf '%s\\n' "$*" >> "$RELATE_TEST_OPEN_LOG"
"""


@pytest.fixture
def world(tmp_path):
    """A temporary HOME, a kit folder (RELATE_DIR) holding a stand-in join, a stand-in open on the PATH, a record file."""
    w = type("W", (), {})()
    w.tmp = tmp_path
    w.home = tmp_path / "home"
    w.home.mkdir()
    w.kit = tmp_path / "kit"
    w.kit.mkdir()
    (w.kit / "join").write_text(STUB_JOIN)
    (w.kit / "join").chmod(0o755)
    w.bin = tmp_path / "bin"
    w.bin.mkdir()
    (w.bin / "open").write_text(STUB_OPEN)
    (w.bin / "open").chmod(0o755)
    w.record = tmp_path / "record.txt"
    w.open_log = tmp_path / "open.log"
    w.tty = tmp_path / "tty.txt"
    w.tty.write_text("from-the-terminal\n")
    w.plain = tmp_path / "plain"
    w.plain.mkdir()
    return w


def env_for(w, **extra):
    env = {"HOME": str(w.home), "PATH": f"{w.bin}:{SYSTEM_PATH}", "RELATE_DIR": str(w.kit), "RELATE_INSTALL_LIB": "1",
           "RELATE_INSTALL_TTY": str(w.tty), "RELATE_NO_BROWSER": "1", "RELATE_TEST_RECORD": str(w.record),
           "RELATE_TEST_OPEN_LOG": str(w.open_log), "GIT_CONFIG_GLOBAL": "/dev/null"}
    env.update(extra)
    return env


def bash(w, script, *args, cwd, input=None, **extra):
    return subprocess.run(["bash", "-c", script, str(INSTALL), *args], capture_output=True, text=True, cwd=cwd,
                          env=env_for(w, **extra), input=input)


def join_team(w, cwd, code=CODE, github="", person="", app="", **extra):
    """Source install.sh from `cwd` and run its join step."""
    return bash(w, '. "$0"; JOIN_CODE=$1; JOIN_GITHUB=$2; JOIN_PERSON=$3; join_team "$4"', code, github, person, app,
                cwd=cwd, **extra)


def recorded(w):
    out = {"arg": []}
    for line in w.record.read_text().splitlines():
        k, _, v = line.partition("=")
        if k == "arg":
            out["arg"].append(v)
        else:
            out[k] = v
    return out


def git_project(path):
    path.mkdir()
    subprocess.run(["git", "init", "-q", str(path)], check=True, env={"PATH": SYSTEM_PATH, "HOME": str(path.parent)})
    return path


def run_main(w, *args, cwd=None, **extra):
    """Run install.sh's main with every install step stubbed, so only the option handling, the step list and the join step are real."""
    stubs = ('check_mac() { :; }; ensure_git() { :; }; ensure_repo() { :; }; ensure_uv() { :; }; ensure_python_and_setup() { :; }; '
             'ensure_node() { :; }; build_app() { echo "$RELATE_DIR/Fake.app"; }; install_app() { echo "$RELATE_DIR/Fake.app"; }; ')
    return bash(w, '. "$0"; ' + stubs + 'main "$@"', *args, cwd=cwd or w.plain, **extra)


# ---- T1: the dry run ----------------------------------------------------------------------------------

def test_dry_run_with_join_lists_ten_steps_in_order_and_does_nothing(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    r = subprocess.run(["bash", str(INSTALL), "--dry", "--join", CODE, "--github", "Emma-GH", "--person", "emma"],
                       capture_output=True, text=True, cwd=tmp_path,
                       env={"HOME": str(home), "PATH": SYSTEM_PATH, "RELATE_NO_BROWSER": "1"})
    assert r.returncode == 0, r.stderr
    positions = [r.stdout.index(f"Step {n} of 10") for n in range(1, 11)]
    assert positions == sorted(positions)
    assert "of 9" not in r.stdout
    assert r.stdout.index("Joining the team") > r.stdout.index("Step 9 of 10")
    assert list(home.iterdir()) == []
    assert not (tmp_path / "plain").exists() and sorted(p.name for p in tmp_path.iterdir()) == ["home"]


def test_dry_run_without_join_is_unchanged(tmp_path):
    home, kit = tmp_path / "home", tmp_path / "kit"
    home.mkdir()
    r = subprocess.run(["bash", str(INSTALL), "--dry"], capture_output=True, text=True, cwd=tmp_path,
                       env={"HOME": str(home), "PATH": SYSTEM_PATH, "RELATE_DIR": str(kit)})
    assert r.returncode == 0 and r.stderr == ""
    expected = DRY_BEFORE.replace("{dir}", str(kit))
    seconds = re.compile(r"\((\d+) s so far\)")
    assert seconds.sub("({s} s so far)", r.stdout) == seconds.sub("({s} s so far)", expected.replace("{s}", "0"))
    assert "Joining" not in r.stdout and "of 10" not in r.stdout


def test_stop_after_still_works_with_join(world):
    r = run_main(world, "--join", CODE, "--stop-after", "3")
    assert r.returncode == 0, r.stderr
    assert "Stopped after step 3" in r.stdout and "Joining" not in r.stdout
    assert not world.record.exists()
    r = run_main(world, "--join", CODE, "--stop-after", "9")
    assert "Stopped after step 9" in r.stdout and not world.record.exists()


def test_dry_run_with_join_never_calls_join_or_open(world):
    r = run_main(world, "--dry", "--join", CODE, "--github", "emma-gh", "--person", "emma", RELATE_NO_BROWSER="0")
    assert r.returncode == 0, r.stderr
    assert "Step 10 of 10" in r.stdout
    assert not world.record.exists() and not world.open_log.exists()


# ---- T2: the join step --------------------------------------------------------------------------------

def test_from_inside_a_project_it_joins_there_without_no_project(world):
    proj = git_project(world.tmp / "proj")
    (proj / "src").mkdir()
    r = join_team(world, proj / "src")
    assert r.returncode == 0, r.stderr
    rec = recorded(world)
    assert rec["arg"] == [CODE]
    assert Path(rec["cwd"]) == proj.resolve()


def test_from_a_plain_folder_it_adds_no_project(world):
    r = join_team(world, world.plain)
    assert r.returncode == 0, r.stderr
    rec = recorded(world)
    assert rec["arg"] == [CODE, "--no-project"]
    assert Path(rec["cwd"]) == world.plain.resolve()


def test_from_inside_the_kit_itself_it_adds_no_project(world):
    subprocess.run(["git", "init", "-q", str(world.kit)], check=True, env={"PATH": SYSTEM_PATH, "HOME": str(world.home)})
    (world.kit / "docs").mkdir()
    r = join_team(world, world.kit / "docs")
    assert r.returncode == 0, r.stderr
    assert recorded(world)["arg"] == [CODE, "--no-project"]


def test_github_and_person_pass_through_in_order(world):
    r = join_team(world, world.plain, github="Emma-GH", person="emma")
    assert r.returncode == 0, r.stderr
    assert recorded(world)["arg"] == [CODE, "--no-project", "--github", "Emma-GH", "--person", "emma"]
    proj = git_project(world.tmp / "proj")
    assert join_team(world, proj, github="Emma-GH", person="emma").returncode == 0
    assert recorded(world)["arg"] == [CODE, "--github", "Emma-GH", "--person", "emma"]


def test_join_reads_the_terminal_when_one_can_be_opened_else_keeps_its_input(world):
    r = join_team(world, world.plain, input="from-the-pipe\n")
    assert r.returncode == 0, r.stderr
    assert recorded(world)["stdin"] == "from-the-terminal"
    r = join_team(world, world.plain, input="from-the-pipe\n", RELATE_INSTALL_TTY=str(world.tmp / "no-such-terminal"))
    assert r.returncode == 0, r.stderr
    assert recorded(world)["stdin"] == "from-the-pipe"


def test_a_failing_join_makes_install_exit_1_and_says_to_paste_the_line_again(world):
    r = run_main(world, "--join", CODE, RELATE_TEST_JOIN_EXIT="3")
    assert r.returncode == 1
    assert "paste the same line again" in r.stderr
    assert "Step 10 of 10" in r.stdout
    assert "Something went wrong during step" not in r.stderr  # the join said its own reason; this is only the pointer


def test_a_good_run_joins_after_the_app_is_in_place(world):
    r = run_main(world, "--join", CODE, "--github", "emma-gh", "--person", "emma")
    assert r.returncode == 0, r.stderr
    assert r.stdout.index("Step 9 of 10") < r.stdout.index("Step 10 of 10")
    assert recorded(world)["arg"] == [CODE, "--no-project", "--github", "emma-gh", "--person", "emma"]


def test_the_real_join_accepts_the_flags_install_passes(world):
    """The one test with the real `join` (RELATE_DIR is this checkout): the line install.sh builds for a plain folder passes
    join's argument parsing, and join then refuses the made-up code in its own words, before it makes anything."""
    r = join_team(world, world.plain, code="rj1.not-a-real-code", github="emma-gh", person="emma", RELATE_DIR=str(ROOT))
    assert r.returncode == 1
    assert "not a join code" in r.stderr and "unrecognized arguments" not in r.stderr
    assert sorted(p.name for p in world.home.rglob("*")) == []


# ---- git mode: an rj2 code (the repo address is in the code) ---------------------------------------------

def git_code(repo):
    """A real rj2 code carrying `repo` (install.sh reads the address out of it; the stand-in join checks nothing else)."""
    from gatekeeper import join, keys
    _private, public = keys.generate_keypair()
    code = join.make_code(public, "ab" * 32, "emma-claude", "0123456789abcdef", repo)
    assert code.startswith("rj2.") and ":" in code
    return code


def clone_of(world, name, origin):
    proj = git_project(world.tmp / name)
    subprocess.run(["git", "-C", str(proj), "remote", "add", "origin", origin], check=True,
                   env={"PATH": SYSTEM_PATH, "HOME": str(world.tmp), "GIT_CONFIG_GLOBAL": "/dev/null"})
    return proj


def test_an_rj2_code_joins_in_a_clone_of_the_codes_repo_in_that_folder_even_at_another_address_form(world):
    code = git_code("https://github.com/Team/Clipboard.git")
    for origin in ("https://github.com/team/clipboard", "git@github.com:team/clipboard.git", "ssh://git@github.com/team/clipboard.git/"):
        proj = clone_of(world, "proj-" + str(abs(hash(origin))), origin)
        (proj / "src").mkdir()
        r = join_team(world, proj / "src", code=code)
        assert r.returncode == 0, r.stderr
        rec = recorded(world)
        assert rec["arg"] == [code] and Path(rec["cwd"]) == proj.resolve(), origin


def test_an_rj2_code_joins_with_no_project_from_a_plain_folder_a_clone_of_another_repo_or_a_project_with_no_origin(world):
    code = git_code("https://github.com/team/clipboard.git")
    for folder in (world.plain, clone_of(world, "other", "https://github.com/team/another-repo.git"), git_project(world.tmp / "no-origin")):
        r = join_team(world, folder, code=code)
        assert r.returncode == 0, r.stderr
        rec = recorded(world)
        assert rec["arg"] == [code, "--no-project"] and Path(rec["cwd"]) == folder.resolve()


def test_an_rj2_code_with_github_and_person_passes_them_through_and_a_dry_run_lists_ten_steps(world):
    code = git_code("https://github.com/team/clipboard.git")
    r = join_team(world, world.plain, code=code, github="Emma-GH", person="emma")
    assert r.returncode == 0, r.stderr
    assert recorded(world)["arg"] == [code, "--no-project", "--github", "Emma-GH", "--person", "emma"]
    world.record.unlink()
    r = run_main(world, "--dry", "--join", code, "--github", "emma-gh", "--person", "emma")
    assert r.returncode == 0, r.stderr
    assert "Step 10 of 10" in r.stdout and not world.record.exists()


def test_an_rj2_code_goes_through_a_good_run_to_the_join_step(world):
    code = git_code("https://github.com/team/clipboard.git")
    r = run_main(world, "--join", code)
    assert r.returncode == 0, r.stderr
    assert recorded(world)["arg"] == [code, "--no-project"]


# ---- T3: option shapes --------------------------------------------------------------------------------

@pytest.mark.parametrize("args", [
    ["--join", "nope"],
    ["--join", "rj3.abc"],
    ["--join", "rj1.a:b"],
    ["--join", "rj2."],
    ["--join", "rj2.ab/c"],
    ["--join", "rj2.ab c"],
    ["--join", "rj2.ab@c"],
    ["--join", "rj1."],
    ["--join", "rj1.ab c"],
    ["--join", "rj1.ab/c"],
    ["--join="],
    ["--join"],
    ["--join", CODE, "--github", "emma-gh"],
    ["--join", CODE, "--person", "emma"],
    ["--github", "emma-gh", "--person", "emma"],
    ["--github", "emma-gh"],
    ["--person", "emma"],
    ["--join", CODE, "--github", "-emma", "--person", "emma"],
    ["--join", CODE, "--github", "emma-", "--person", "emma"],
    ["--join", CODE, "--github", "em--ma", "--person", "emma"],
    ["--join", CODE, "--github", "em_ma", "--person", "emma"],
    ["--join", CODE, "--github", "a" * 40, "--person", "emma"],
    ["--join", CODE, "--github", "emma-gh", "--person", "Emma"],
    ["--join", CODE, "--github", "emma-gh", "--person", "1emma"],
    ["--join", CODE, "--github", "emma-gh", "--person", "em_ma"],
    ["--join", CODE, "--github=", "--person", "emma"],
])
def test_bad_option_shapes_stop_before_step_1_with_one_stopped_line(tmp_path, args):
    home = tmp_path / "home"
    home.mkdir()
    r = subprocess.run(["bash", str(INSTALL), "--dry", *args], capture_output=True, text=True, cwd=tmp_path,
                       env={"HOME": str(home), "PATH": SYSTEM_PATH})
    assert r.returncode == 1, r.stdout
    assert r.stdout == ""
    assert r.stderr.startswith("Stopped: ") and len(r.stderr.strip().splitlines()) == 1
    assert list(home.iterdir()) == []


def test_good_option_shapes_including_the_equals_form_pass(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    for args in (["--join", CODE], ["--join", GIT_CODE_SHAPE], [f"--join={CODE}", "--github=Emma-GH", "--person=emma-2"],
                 ["--join", CODE, "--github", "a" * 39, "--person", "a1-b2"]):
        r = subprocess.run(["bash", str(INSTALL), "--dry", *args], capture_output=True, text=True, cwd=tmp_path,
                           env={"HOME": str(home), "PATH": SYSTEM_PATH})
        assert r.returncode == 0, (args, r.stderr)
        assert "Step 10 of 10" in r.stdout


# ---- T4: open -----------------------------------------------------------------------------------------

def test_no_browser_means_open_is_never_called(world):
    r = join_team(world, world.plain, github="emma-gh", person="emma", app="/x/Fake.app", RELATE_NO_BROWSER="1")
    assert r.returncode == 0, r.stderr
    assert not world.open_log.exists()
    assert "sign in with GitHub as emma-gh first" in r.stdout


def test_without_the_switch_the_installed_app_is_opened_only_for_github(world):
    r = join_team(world, world.plain, github="emma-gh", person="emma", app="/x/Fake.app", RELATE_NO_BROWSER="0")
    assert r.returncode == 0, r.stderr
    assert world.open_log.read_text().splitlines() == ["/x/Fake.app"]
    world.open_log.unlink()
    assert join_team(world, world.plain, app="/x/Fake.app", RELATE_NO_BROWSER="0").returncode == 0
    assert not world.open_log.exists()


# ---- the shared folder with invites/ (sync.py) --------------------------------------------------------

def test_a_shared_folder_holding_invites_changes_nothing_in_sync(tmp_path):
    """sync.py reads only <copy>.jsonl files and slips/ in the shared folder: an invites/ folder (files, a stray folder inside,
    a bad name) is never read, written or warned about by sync, up's rounds (the same sync) or exchange_slips."""
    from gatekeeper.sync import SlipSharing, exchange_slips, sync
    from test_slip_sharing import Pair
    from test_sync import L

    pair = Pair(tmp_path)
    try:
        pair.install("laptop", L)
        gk = pair.gk("laptop")
        state = SlipSharing()
        pair.sync(gk, state)
        before = sorted(p.relative_to(pair.shared).as_posix() for p in pair.shared.rglob("*"))
        invites = pair.shared / "invites"
        (invites / "stray").mkdir(parents=True)
        (invites / "stray" / "inner.0123456789abcdef.json").write_text("{}")
        (invites / "emma-gh.0123456789abcdef.json").write_text('{"invite": 1}')
        (invites / "notes.txt").write_text("x")
        pair.warnings.clear()
        pair.sync(gk, state)
        exchange_slips(gk, pair.shared, state, pair.warn)
        after = sorted(p.relative_to(pair.shared).as_posix() for p in pair.shared.rglob("*") if "invites" not in p.parts)
        assert after == [n for n in before if "invites" not in n.split("/")]
        assert pair.warnings == []
        assert sorted(os.listdir(invites)) == ["emma-gh.0123456789abcdef.json", "notes.txt", "stray"]
        assert (invites / "emma-gh.0123456789abcdef.json").read_text() == '{"invite": 1}'
    finally:
        pair.close()


# ---- the installer ends by opening the app --------------------------------------------------------------

def test_the_installer_ends_by_opening_the_app_not_a_markdown_file(world):
    r = run_main(world, RELATE_NO_BROWSER="0")
    assert r.returncode == 0, r.stderr
    assert world.open_log.read_text().splitlines() == [f"{world.kit}/Fake.app"]
    assert "docs/desktop.md" not in r.stdout and "Opening the app now." in r.stdout


def test_a_join_that_signs_in_opens_the_app_once_and_a_dry_or_quiet_run_never(world):
    r = run_main(world, "--join", CODE, "--github", "emma-gh", "--person", "emma", RELATE_NO_BROWSER="0")
    assert r.returncode == 0, r.stderr
    assert world.open_log.read_text().splitlines() == [f"{world.kit}/Fake.app"]
    world.open_log.unlink()
    assert run_main(world).returncode == 0 and not world.open_log.exists()   # RELATE_NO_BROWSER=1 is the fixture's default
    assert run_main(world, "--dry", RELATE_NO_BROWSER="0").returncode == 0 and not world.open_log.exists()
