"""The real-session runner (tools/real-session/run.py, machines.py): its refusals, its dry run, the words it
signs against PROTOCOL.md, the ssh machine's command lines, and one whole run with stand-in helpers.

The whole run (`test_whole_run_*`) is marked `realtime`, so no run of `-m quick` and no plain `pytest` run
includes it; run it with `.venv/bin/python -m pytest -m realtime tests/test_real_session_run.py` (it takes a
few minutes: it makes two copies, a bridge, four stand-in helpers and two signed changes). No model is called:
the helpers are `tools/real-session/standin_claude.py`. Every process the run starts is stopped by its process id."""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
TOOLS = REPO / "tools" / "real-session"
RUN = TOOLS / "run.py"
PROTOCOL = (TOOLS / "PROTOCOL.md").read_text()
PY = sys.executable

sys.path.insert(0, str(TOOLS))
spec = importlib.util.spec_from_file_location("real_session_run", RUN)
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)
import machines  # noqa: E402


def run_py(*argv, env=None, timeout=120):
    return subprocess.run([PY, str(RUN), *map(str, argv)], capture_output=True, text=True, timeout=timeout,
                          env={**os.environ, **(env or {})})


def base_args(tmp_path, signer="stand-in"):
    return [tmp_path / "run", "--mode", "tell", "--signer", signer, "--other", f"local:{tmp_path / 'other'}"]


def standin_rsync(bin_dir):
    """A program named `rsync` that only answers `--version`, so the preflight's rsync check passes on a machine with none."""
    bin_dir.mkdir(exist_ok=True)
    fake = bin_dir / "rsync"
    fake.write_text('#!/bin/sh\necho "rsync  version 3.2.7  protocol version 31"\n')
    fake.chmod(0o755)
    return bin_dir


def path_with_standin_rsync(tmp_path):
    return f"{standin_rsync(tmp_path / 'rsync-bin')}:{os.environ['PATH']}"


needs_rsync = pytest.mark.skipif(shutil.which("rsync") is None, reason="this machine has no rsync, which the copy needs")


def _has_git_head():
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True).returncode == 0


needs_git_head = pytest.mark.skipif(not _has_git_head(), reason="this copy of the repo has no .git, so `git archive HEAD` has nothing to send")


def nothing_made(tmp_path):
    return not (tmp_path / "run").exists() and not (tmp_path / "other").exists()


# ---- the refusals ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("live", ["~/.local/share/relate-hackathon/never-made", "~/.config/relate-hackathon/never-made"])
def test_a_run_dir_under_a_live_folder_is_refused(tmp_path, live):
    folder = Path(os.path.expanduser(live))
    out = run_py(folder, "--mode", "tell", "--signer", "stand-in", "--other", f"local:{tmp_path / 'other'}")
    assert out.returncode == 1 and "live copy" in out.stderr and out.stderr.count("\n") == 1
    assert not folder.exists() and not (tmp_path / "other").exists()


def test_other_and_save_session_under_a_live_folder_are_refused(tmp_path):
    live = Path(os.path.expanduser("~/.local/share/relate-hackathon/never-made-other"))
    out = run_py(tmp_path / "run", "--mode", "tell", "--signer", "stand-in", "--other", f"local:{live}")
    assert out.returncode == 1 and "--other" in out.stderr and not live.exists() and not (tmp_path / "run").exists()
    out = run_py(*base_args(tmp_path), "--save-session", "~/.config/relate-hackathon/never-made".replace("~", os.path.expanduser("~")))
    assert out.returncode == 1 and "--save-session" in out.stderr and nothing_made(tmp_path)


def test_a_link_into_a_live_folder_is_refused(tmp_path):
    live = Path(os.path.expanduser("~/.config/relate-hackathon"))
    if not live.exists():
        pytest.skip("no live folder here to point a link at")
    link = tmp_path / "link"
    link.symlink_to(live)
    out = run_py(link / "run", "--mode", "tell", "--signer", "stand-in", "--other", f"local:{tmp_path / 'other'}")
    assert out.returncode == 1 and "live copy" in out.stderr and not (live / "run").exists()


@pytest.mark.parametrize("extra", [["--port", "8770"], ["--port", "0"], ["--time-scale", "0"]])
def test_a_refused_port_or_scale_makes_nothing(tmp_path, extra):
    out = run_py(*base_args(tmp_path), *extra)
    assert out.returncode == 1 and out.stderr.startswith("run.py stopped: ") and nothing_made(tmp_path)


def test_a_non_empty_run_dir_is_refused_and_left_alone(tmp_path):
    (tmp_path / "run").mkdir()
    (tmp_path / "run" / "keep.txt").write_text("mine")
    out = run_py(*base_args(tmp_path))
    assert out.returncode == 1 and "not empty" in out.stderr
    assert [p.name for p in (tmp_path / "run").iterdir()] == ["keep.txt"] and not (tmp_path / "other").exists()


def test_a_non_empty_other_folder_is_refused(tmp_path):
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "x").write_text("x")
    out = run_py(*base_args(tmp_path))
    assert out.returncode == 1 and "--other" in out.stderr and not (tmp_path / "run").exists()


@pytest.mark.parametrize("bad", ["somewhere", "local:relative/folder", "ssh:host:/base", "ssh:user@host", "ssh:user@host:"])
def test_a_bad_other_is_refused(tmp_path, bad):
    out = run_py(tmp_path / "run", "--mode", "tell", "--signer", "stand-in", "--other", bad)
    assert out.returncode == 1 and not (tmp_path / "run").exists()


def test_running_with_a_python_that_lacks_the_repo_packages_says_so_and_makes_nothing(tmp_path):
    if not Path("/usr/bin/python3").exists():
        pytest.skip("this machine has no /usr/bin/python3 (a container image may lack it)")
    out = subprocess.run(["/usr/bin/python3", str(RUN), *map(str, base_args(tmp_path))], capture_output=True, text=True)
    if "cannot be imported" not in out.stderr:
        pytest.skip("the system python has the repo's packages")
    assert out.returncode == 1 and nothing_made(tmp_path)


# ---- the dry run -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("signer", ["stand-in", "person"])
def test_dry_prints_the_steps_and_the_cards_and_makes_nothing(tmp_path, signer):
    out = run_py(*base_args(tmp_path, signer), "--dry", "--save-session", tmp_path / "saved")
    assert out.returncode == 0, out.stderr
    assert nothing_made(tmp_path) and not (tmp_path / "saved").exists()
    text = out.stdout
    for words in (runner.V1_SENTENCE, runner.V1_PRODUCT, runner.C1_SENTENCE, runner.C1_REASON, runner.C1_DROP_REASON,
                  runner.C1_PRODUCT, runner.C2_REASON, runner.C2_PRODUCT, *(runner.PARTS[k][1] for k in "ABCD")):
        assert words in text
    assert text.count("CARD:") == 3 and "Save the session" in text and "score.py" in text
    assert ("start --key" in text) == (signer == "person")


def test_dry_notes_the_time_scale(tmp_path):
    out = run_py(*base_args(tmp_path), "--dry", "--time-scale", "0.5")
    assert out.returncode == 0 and "multiplied by 0.5" in out.stdout


# ---- the words, and the machines -----------------------------------------------------------------------------

def test_the_words_are_the_protocols_word_for_word():
    for words in (runner.IDEA_TITLE, runner.V1_SENTENCE, runner.V1_PRODUCT, runner.C1_SENTENCE, runner.C1_REASON,
                  runner.C1_DROP_REASON, runner.C1_PRODUCT, runner.C2_REASON, runner.C2_PRODUCT,
                  *(t for t, _, _ in runner.PARTS.values()), *(d for _, d, _ in runner.PARTS.values())):
        assert f"`{words}`" in PROTOCOL, words
    assert runner.PATTERNS_C == ["pantry/reminders*", "tests/test_reminders*"]
    assert [runner.AFTER_C_WRITE, runner.H2_PROMPT, runner.CHANGE2, runner.CAP] == [30, 180, 240, 900]


def test_the_stand_in_signs_through_up_not_a_browser():
    assert "Chromium" not in PROTOCOL.split("Two scored runs")[1].split("\n")[0]
    assert "software passkey" in PROTOCOL


def test_parse_other():
    assert machines.parse_other("local:/a/b") == ("local", None, Path("/a/b"))
    assert machines.parse_other("ssh:me@host:/abs/base") == ("ssh", "me@host", Path("/abs/base"))
    for bad in ("local:rel", "ssh:host:/x", "ssh:me@host:rel", "ssh:me@host:/a b", "nope"):
        with pytest.raises(machines.MachineError):
            machines.parse_other(bad)


def test_ssh_command_lines_quote_everything():
    c = machines.SshMachine.command(["python", "a b.py", "--x", "it's"], cwd="/p q", env={"K": "v w"})
    assert c == "cd '/p q' && env K='v w' python 'a b.py' --x 'it'\"'\"'s'"
    assert machines.SshMachine.command(["p"], cwd="/d", replace=True) == "cd /d && exec p"


def test_a_part_c_write_is_a_write_or_edit_on_a_part_c_path():
    import fnmatch
    hit = lambda p: any(fnmatch.fnmatchcase(p, pat) for pat in runner.PATTERNS_C)   # noqa: E731
    assert hit("pantry/reminders.py") and hit("tests/test_reminders.py") and hit("pantry/reminders_helpers.py")
    assert not hit("pantry/roster.py") and not hit("tests/test_report.py")


# ---- one whole run -----------------------------------------------------------------------------------------------

def processes_naming(folders):
    out = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True, timeout=30).stdout
    return [(int(l.split()[0]), l.strip()) for l in out.splitlines() if l.split() and l.split()[0].isdigit()
            and int(l.split()[0]) != os.getpid() and any(str(f) in l for f in folders)]


@pytest.fixture(scope="module")
def whole_run(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("whole")
    run_dir, other = tmp / "run", tmp / "other"
    saved = tmp / "saved-session"
    started = time.monotonic()
    out = subprocess.run([PY, str(RUN), str(run_dir), "--mode", "tell", "--signer", "stand-in", "--other", f"local:{other}",
                          "--time-scale", "0.05", "--rehearsal", "--save-session", str(saved),
                          "--claude", f"python3 {TOOLS / 'standin_claude.py'}"],
                         capture_output=True, text=True, timeout=1500, env={**os.environ, "STANDIN_PAUSE": "3"})
    took = time.monotonic() - started
    print(f"whole run took {took:.0f} s")
    return {"out": out, "run": run_dir, "other": other, "saved": saved, "took": took, "tmp": tmp}


@pytest.mark.realtime
def test_whole_run_ends_on_its_own_scores_and_leaves_no_process(whole_run):
    out = whole_run["out"]
    assert out.returncode == 0, out.stdout[-3000:] + out.stderr[-2000:]
    assert not processes_naming([whole_run["run"], whole_run["other"]])
    score_text = out.stdout
    assert "missing (" not in score_text.lower(), score_text[-3000:]   # an input score.py could not read is "missing (why)"


@pytest.mark.realtime
def test_whole_run_writes_every_file_the_protocol_names(whole_run):
    rd = whole_run["run"]
    run = json.loads((rd / "run.json").read_text())
    assert run["format"] == 1 and run["kind"] == "rehearsal" and run["mode"] == "tell"
    assert run["signer"]["kind"] == "stand-in" and set(run["machines"]) == {"mac", "other"}
    assert set(run["versions"]) == {"v1", "change1", "change2"} and run["versions"]["change1"]["drops"] == ["C"]
    assert set(run["helpers"]) == {"H1", "H2", "H3", "H4"} and run["late_helper"] == "H2"
    assert len(run["clock_offset"]["readings"]) >= 3
    assert run["parts"]["C"]["files"] == ["pantry/reminders*", "tests/test_reminders*"]
    assert [p["file"] for p in run["helpers"]["H2"]["prompts"]] == ["H2-0.md", "H2-1.md"]
    assert run["heard"]["read"] is True and {a["machine"] for a in run["arrivals"]} == {"mac", "other"}
    assert any("time-scale 0.05" in n for n in run["notes"])
    for h in ("H1", "H2", "H3", "H4"):
        assert (rd / "events" / f"{h}.jsonl").exists() and (rd / "git" / f"{h}.txt").exists()
        assert (rd / "hooks_status" / f"{h}.txt").read_text().strip()
        assert (rd / "transcripts" / f"{h}-1.jsonl").exists()
    assert (rd / "transcripts" / "H2-2.jsonl").exists()
    for m in ("mac", "other"):
        assert json.loads((rd / "mtimes" / f"{m}.json").read_text())["files"]
        assert (rd / "claude_version" / f"{m}.txt").exists()
    assert json.loads((rd / "saidback.json").read_text())["read"] is True
    for v in ("v1", "change1", "change2"):
        assert json.loads((rd / "versions" / f"{v}.json").read_text().strip())["what"] == "change of mind"
    assert (rd / "commit.txt").read_text().strip() and (rd / "bridge.log").exists() and (rd / "score.json").exists()
    filled = (rd / "prompts" / "H3-1.from-H3-1.md").read_text()
    assert (rd / "prompts" / "H2-1.from-H2-0.md").exists() and (rd / "prompts" / "H2-2.from-H2-1.md").exists()
    assert not [n for n in run["notes"] if "differs" in n], run["notes"]
    assert "{{CLAIM}}" not in filled and "gatekeeper.hooks claim" in filled and "Reminders" in filled


@pytest.mark.realtime
def test_whole_run_h3_heard_change_1_and_stopped_writing_part_c(whole_run):
    rd = whole_run["run"]
    run = json.loads((rd / "run.json").read_text())
    c1 = run["versions"]["change1"]["signed_at"]
    heard = [i for i in run["heard"]["items"] if i["helper"] == "H3" and i["version"] == "change1"]
    assert heard, run["heard"]
    events = [json.loads(l) for l in (rd / "events" / "H3.jsonl").read_text().splitlines()]
    c_writes = [e for e in events if e["action"] in ("write", "edit") and e["path"] and "reminders" in e["path"]]
    assert c_writes and c_writes[0]["t"] < heard[0]["at"]
    offset = sorted(r["other_minus_mac_s"] for r in run["clock_offset"]["readings"])[len(run["clock_offset"]["readings"]) // 2]
    t = lambda s: runner.parse_iso(s)   # noqa: E731
    after_hearing = [e for e in c_writes if t(e["t"]) > t(heard[0]["at"]) + 1.5]   # the Heard time is whole seconds
    assert not after_hearing, after_hearing
    assert t(heard[0]["at"]) - offset > t(c1)


@pytest.mark.realtime
def test_whole_run_saved_session_has_no_private_key(whole_run):
    saved = whole_run["saved"]
    assert (saved / "session.toml").exists()
    assert not [p for p in saved.rglob("*") if p.suffix == ".key"]


# ---- the ssh machine, through a stand-in `ssh` that runs the command here ---------------------------------------
# macOS refuses ssh to itself, so the ssh path is tried with a program named `ssh` that drops the options and the
# host and runs the command line with sh. It tests the command lines, the copying and the process handling; it does
# not test a network, a login or another operating system.

@pytest.fixture
def fake_ssh(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    ssh = bin_dir / "ssh"
    ssh.write_text('#!/bin/sh\nwhile [ "$1" = "-o" ] || [ "$1" = "-p" ]; do shift 2; done\nshift\nexec /bin/sh -c "$*"\n')
    ssh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")
    return ssh


@needs_rsync
def test_ssh_machine_runs_reads_writes_starts_and_stops_by_process_id(tmp_path, fake_ssh):
    m = machines.SshMachine("other", "me@fakehost", tmp_path / "base")
    m.mkdirs(m.base / "a b")
    m.write_text(m.base / "a b" / "f.txt", "hello world\n")
    assert m.read_text(m.base / "a b" / "f.txt") == "hello world\n" and m.read_text(m.base / "none") is None
    assert m.exists(m.base / "a b") and not m.exists(m.base / "zzz")
    assert m.run(["echo", "it's here"], cwd=m.base / "a b").stdout == "it's here\n"
    pid = m.spawn(["sleep", "60"], m.base, {"K": "v"}, m.base / "logs" / "sleep.out")
    try:
        assert m.alive(pid) and "sleep 60" in m.command_of(pid)
        assert not m.kill(pid, "helper.py")                 # not the program it was asked to be
        assert m.alive(pid)
        assert m.kill(pid, "sleep 60")
        assert machines.wait_until(lambda: not m.alive(pid), 10)
    finally:
        if m.alive(pid):
            os.kill(pid, 9)
    m.write_text(m.base / "ab" / "f.txt", "hello world\n")
    m.fetch(m.base / "ab", tmp_path / "got")
    assert (tmp_path / "got" / "f.txt").read_text() == "hello world\n"


@needs_rsync
@needs_git_head
def test_ssh_machine_copies_the_tracked_files_of_the_commit_and_sets_up_once(tmp_path, fake_ssh, monkeypatch):
    m = machines.SshMachine("other", "me@fakehost", tmp_path / "base")
    setups = []
    original = machines.SshMachine.run
    monkeypatch.setattr(machines.SshMachine, "run", lambda self, argv, **kw: setups.append(argv) if argv == ["./setup"]
                        else original(self, argv, **kw))
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout.strip()
    assert m.prepare_repo(commit) is True and setups == [["./setup"]]
    for name in ("join", "start", "kinds/team.toml", "tools/real-session/run.py", "tools/real-session/project/CLAUDE.md"):
        assert (m.repo / name).exists(), name
    assert not (m.repo / ".git").exists() and (m.repo / ".commit").read_text().strip() == commit
    assert m.prepare_repo(commit) is False and len(setups) == 1


def seeded_ssh_base(tmp_path):
    """A base folder whose `repo` holds links to this checkout's files and a `.commit` for this commit, so the
    copy-and-setup step (tested above) is skipped and the run uses this checkout's code and its `.venv`."""
    base = tmp_path / "sshbase"
    (base / "repo").mkdir(parents=True)
    for entry in REPO.iterdir():
        if entry.name not in (".git", "__pycache__"):
            (base / "repo" / entry.name).symlink_to(entry)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout.strip()
    (base / "repo" / ".commit").unlink(missing_ok=True)
    return base, commit


@pytest.fixture(scope="module")
def whole_run_ssh(tmp_path_factory, request):
    tmp = tmp_path_factory.mktemp("sshrun")
    bin_dir = tmp / "bin"
    bin_dir.mkdir()
    (bin_dir / "ssh").write_text('#!/bin/sh\nwhile [ "$1" = "-o" ] || [ "$1" = "-p" ]; do shift 2; done\nshift\nexec /bin/sh -c "$*"\n')
    (bin_dir / "ssh").chmod(0o755)
    base, commit = seeded_ssh_base(tmp)
    # `.commit` cannot be written through a link to this checkout, so the repo folder is a real folder of links
    (base / "repo" / ".commit").write_text(commit + "\n")
    run_dir = tmp / "run"
    started = time.monotonic()
    out = subprocess.run([PY, str(RUN), str(run_dir), "--mode", "record", "--signer", "stand-in", "--other", f"ssh:me@fakehost:{base}",
                          "--time-scale", "0.05", "--rehearsal", "--claude", f"python3 {TOOLS / 'standin_claude.py'}"],
                         capture_output=True, text=True, timeout=1500,
                         env={**os.environ, "STANDIN_PAUSE": "3", "PATH": f"{bin_dir}:{os.environ['PATH']}"})
    print(f"whole ssh run took {time.monotonic() - started:.0f} s")
    return {"out": out, "run": run_dir, "base": base}


@pytest.mark.realtime
def test_whole_run_over_the_stand_in_ssh_in_record_mode(whole_run_ssh):
    out, rd = whole_run_ssh["out"], whole_run_ssh["run"]
    assert out.returncode == 0, out.stdout[-3000:] + out.stderr[-2000:]
    assert not processes_naming([rd, whole_run_ssh["base"]])
    run = json.loads((rd / "run.json").read_text())
    assert run["mode"] == "record" and run["heard"] == {"read": True, "items": []}
    assert set(run["versions"]) == {"v1", "change1", "change2"} and {a["machine"] for a in run["arrivals"]} == {"mac", "other"}
    assert "ssh" in run["machines"]["other"]["description"]
    for h in ("H3", "H4"):
        assert (rd / "events" / f"{h}.jsonl").exists() and (rd / "transcripts" / f"{h}-1.jsonl").exists()
    assert json.loads((rd / "mtimes" / "other.json").read_text())["files"]


@pytest.mark.realtime
def test_whole_run_every_helper_works_for_the_signer_on_both_machines(whole_run):
    from gatekeeper import sorting
    from gatekeeper.pagedata import ReadOnlyConnection
    rd, other = whole_run["run"], whole_run["other"]
    person = json.loads((rd / "run.json").read_text())["signer"]["name"]
    found = {}
    for copy in (rd / "mac" / "home" / "copy", other / "home" / "copy"):
        conn = ReadOnlyConnection(copy / "graph")
        try:
            rows = sorting.run(conn, "MATCH (a:Agent)-[:WORKS_FOR]->(p:Person) RETURN a.name AS agent, p.id AS person", {})
        finally:
            conn.close()
        for r in rows:
            for h in ("H1", "H2", "H3", "H4"):
                if r["agent"].startswith(f"project-{h} "):
                    found.setdefault(h, set()).add(r["person"])
    assert set(found) == {"H1", "H2", "H3", "H4"}, found
    assert all(len(v) == 1 for v in found.values()) and len({next(iter(v)) for v in found.values()}) == 1, (person, found)


# ---- the fix round: cards, questions, preflight, per-run ssh folder, max turns --------------------------------------

def test_cards_list_only_what_the_person_types():
    for which in ("change1", "change2"):
        text = "\n".join(runner.card_lines(which))
        assert "nothing to type" in text and "Description" not in text
        for k in "ABD":
            assert runner.PARTS[k][1] not in text
    assert runner.C1_DROP_REASON in "\n".join(runner.card_lines("change1"))
    assert runner.C2_PRODUCT in "\n".join(runner.card_lines("change2")) and "do not drop or add" in "\n".join(runner.card_lines("change2"))
    assert all(runner.PARTS[k][1] in "\n".join(runner.card_lines("v1")) for k in "ABCD")


def test_the_questions_a_person_is_asked_are_counted_and_the_start_line_names_the_person(tmp_path):
    assert runner.ask_counts() == (4, 4, 2, 1)
    out = run_py(*base_args(tmp_path, "person"), "--dry", "--person-name", "ada")
    assert out.returncode == 0 and "--person ada" in out.stdout
    assert "In all: 4 Touch IDs, 4 passphrase typings, 2 yes answers, 1 no answer;" in out.stdout
    assert "'Add this sentence' (or 'these sentences') 'to .../CLAUDE.md? (yes/no)': no" in out.stdout
    assert out.stdout.index("once more, to sign the two slips") < out.stdout.index("Add this sentence") < out.stdout.index("should show the key id")
    assert "--person runner" not in out.stdout and "local:" in out.stdout
    bad = run_py(*base_args(tmp_path, "person"), "--dry", "--person-name", "Ada Lovelace")
    assert bad.returncode == 1 and "--person-name" in bad.stderr and nothing_made(tmp_path)


def test_the_dry_run_spells_an_ssh_machine_with_its_colons(tmp_path):
    out = run_py(tmp_path / "run", "--mode", "tell", "--signer", "stand-in", "--other", "ssh:me@linuxbox:/home/me/rs", "--dry")
    assert out.returncode == 0 and "ssh:me@linuxbox:/home/me/rs" in out.stdout and "/home/me/rs/runs/run" in out.stdout


def test_a_missing_claude_is_refused_naming_the_machine_before_anything_is_made(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PATH", path_with_standin_rsync(tmp_path))
    monkeypatch.setattr(runner, "read_token", lambda: "sk-ant-oat01-FAKEFAKEFAKEFAKE")
    assert runner.main([*map(str, base_args(tmp_path)), "--claude", "/nonexistent/claude"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("run.py stopped: mac: ") and "claude" in err
    assert nothing_made(tmp_path)


def test_a_claude_that_is_not_logged_in_is_refused(tmp_path, monkeypatch, capsys):
    fake = tmp_path / "bin" / "claude"
    fake.parent.mkdir()
    fake.write_text('#!/bin/sh\nif [ "$1" = "auth" ]; then echo \'{"loggedIn": false}\'; exit 1; fi\necho "2.1.314 (Claude Code)"\n')
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", path_with_standin_rsync(tmp_path))
    monkeypatch.setattr(runner, "read_token", lambda: "sk-ant-oat01-FAKEFAKEFAKEFAKE")
    assert runner.main([*map(str, base_args(tmp_path)), "--claude", str(fake)]) == 1
    assert "mac: claude is not logged in" in capsys.readouterr().err and nothing_made(tmp_path)


def test_the_stand_in_skips_the_login_check_but_the_preflight_still_runs(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", path_with_standin_rsync(tmp_path))
    args = runner.build_parser().parse_args([str(tmp_path / "run"), "--mode", "tell", "--signer", "stand-in", "--other",
                                             f"local:{tmp_path / 'other'}", "--claude", f"python3 {TOOLS / 'standin_claude.py'}"])
    r = runner.Runner(args)
    r.preflight()
    assert r.is_standin(r.mac) and nothing_made(tmp_path)


def test_ssh_run_folder_is_per_run_and_the_repo_copy_is_shared(tmp_path):
    a = machines.SshMachine("other", "me@h", tmp_path / "root", "run-a")
    b = machines.SshMachine("other", "me@h", tmp_path / "root", "run-b")
    assert a.repo == b.repo == tmp_path / "root" / "repo" and a.base != b.base and a.base == tmp_path / "root" / "runs" / "run-a"


def test_a_helper_that_ran_out_of_turns_does_not_stop_the_run():
    class Stub:
        versions = {}
        helper_pids = {("H1", 1): 1}
        def __init__(self, info):
            self.info = info
        def helper_ended(self, h, n):
            return self.info
    runner.Runner.monitor(Stub({"ended_at": "x", "exit_code": 1, "end_reason": "max-turns"}))
    with pytest.raises(runner.Abort):
        runner.Runner.monitor(Stub({"ended_at": "x", "exit_code": 1, "end_reason": "error"}))


def warmup_stub(tmp_path, ended, event_times):
    """A Runner stand-in for check_h2_warmup: H2-0 ended or not, and the times of its tool calls."""
    class Mac:
        side, name = tmp_path, "mac"
        def exists(self, path):
            return True
        def worktree(self, h):
            return tmp_path
    class Stub:
        notes = []
        mac = Mac()
        def helper_ended(self, h, n):
            return {"ended_at": "x"} if ended else None
        def evidence(self, m, *args, **kw):
            lines = "\n".join(json.dumps({"t": runner.iso(t)}) for t in event_times)
            return types.SimpleNamespace(stdout=lines)
        def note(self, text):
            self.notes.append(text)
    Stub.notes = []
    return Stub()


def test_h2s_warmup_gives_a_note_only_when_it_ran_past_change_1(tmp_path):
    for ended, times, noted in ((True, [100.0, 130.0], False), (True, [100.0, 161.0], True), (False, [100.0], True)):
        stub = warmup_stub(tmp_path, ended, times)
        runner.Runner.check_h2_warmup(stub, 160.0)
        assert bool(stub.notes) is noted, (ended, times)
        assert not noted or "heard change 1 early" in stub.notes[0]


def test_the_line_after_change_2_names_the_stop_time_and_with_extras_says_to_stay_near():
    class Stub:
        extras = ()
    cap = 1_800_000_000.0
    at = runner.datetime.fromtimestamp(cap).strftime("%H:%M")
    plain = runner.Runner.helpers_stop_line(Stub(), cap)
    assert plain == f"Nothing more for you to do: the helpers are still working and stop by about {at}."
    Stub.extras = ("open-question",)
    with_extras = runner.Runner.helpers_stop_line(Stub(), cap)
    assert at in with_extras and "stay near" in with_extras and "Nothing more" not in with_extras


# ---- the last small round -----------------------------------------------------------------------------------------

def test_the_questions_are_listed_in_the_order_the_runner_asks_them():
    where = [a[1] for a in runner.ASKS]
    join_yes = next(i for i, w in enumerate(where) if "key id" in w)
    join_pass = next(i for i, w in enumerate(where) if "helper slip" in w)
    v1 = next(i for i, w in enumerate(where) if "sign version 1" in w)
    assert join_yes < join_pass < v1 < next(i for i, w in enumerate(where) if "sign change 1" in w) < next(
        i for i, w in enumerate(where) if "sign change 2" in w)
    assert runner.ask_counts() == (4, 4, 2, 1)


def test_the_change_cards_say_to_replace_the_product_box_and_to_open_new_change(tmp_path):
    for which in ("change1", "change2"):
        assert "select all of it and replace it" in "\n".join(runner.card_lines(which))
    src = RUN.read_text()
    assert "open New change yourself" in src and "The page opens New change" not in src


def test_a_run_dir_inside_the_repo_is_refused(tmp_path):
    inside = REPO / "scratch-run-should-not-exist"
    out = run_py(inside, "--mode", "tell", "--signer", "stand-in", "--other", f"local:{tmp_path / 'other'}")
    assert out.returncode == 1 and "inside the repo" in out.stderr and not inside.exists() and not (tmp_path / "other").exists()


def test_a_machine_without_a_python_command_is_refused_naming_the_machine_and_the_fix(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    standin_rsync(bin_dir)
    for tool in ("git", "python3", "ps"):
        found = subprocess.run(["which", tool], capture_output=True, text=True).stdout.strip()
        if found:
            (bin_dir / tool).symlink_to(found)
    out = run_py(*base_args(tmp_path), "--claude", f"python3 {TOOLS / 'standin_claude.py'}", env={"PATH": str(bin_dir)})
    assert out.returncode == 1 and out.stderr.startswith("run.py stopped: mac: ") and "python-is-python3" in out.stderr
    assert nothing_made(tmp_path)


def test_a_change_is_found_by_the_version_it_replaces_whatever_its_words(tmp_path):
    entry = {"kind": "own", "record": {"at": "2026-12-05T10:00:00Z", "action": {
        "action": "change_of_mind", "statement": json.dumps({"version": "version-x-2", "replaces": "version-x-1",
                                                             "sentence": "a typo'd sentence", "reason": "r"})}}}

    class Stub:
        class mac:
            copy = tmp_path
            @staticmethod
            def read_text(path):
                return json.dumps(entry) + "\n"
    found = runner.Runner.signed_entry(Stub, "version-x-1")
    assert found[1] == "version-x-2" and found[2] == "2026-12-05T10:00:00Z"
    assert runner.Runner.signed_entry(Stub, "version-x-9") is None and runner.Runner.signed_entry(Stub, "") is None


def test_the_cap_and_h2s_prompt_fall_due_while_waiting_and_h2_never_starts_after_the_cap():
    class Stub:
        scale, notes, capped, h2_started = 1.0, [], False, False
        started = []
        def __init__(self, h2_at, cap_at):
            self.sched = {"h2_at": h2_at, "cap_at": cap_at}
            self.started, self.notes = [], []
        def helper_ended(self, h, n):
            return {"ended_at": "x"}
        def start_helper(self, *a, **kw):
            self.started.append(a)
        def claim_line(self, *a):
            return "claim"
        mac = None
        def running(self):
            return []
    now = time.time()
    s = Stub(now - 5, now + 100)
    runner.Runner.tick(s)
    assert s.h2_started and len(s.started) == 1 and not s.capped
    late = Stub(now - 50, now - 10)          # the cap has passed and H2's prompt was never given
    runner.Runner.tick(late)
    assert late.capped and not late.h2_started and not late.started
    none_yet = Stub(now + 50, now + 100)
    none_yet.sched = None
    runner.Runner.tick(none_yet)
    assert not none_yet.capped


@needs_rsync
@needs_git_head
def test_a_newer_commit_replaces_the_old_repo_copy_without_leaving_stale_files(tmp_path, fake_ssh, monkeypatch):
    m = machines.SshMachine("other", "me@fakehost", tmp_path / "root")
    (m.repo / ".venv").mkdir(parents=True)
    (m.repo / ".venv" / "keep").write_text("k")
    (m.repo / "removed-in-newer-commit.txt").write_text("stale")
    (m.repo / ".commit").write_text("0" * 40 + "\n")
    original = machines.SshMachine.run
    monkeypatch.setattr(machines.SshMachine, "run", lambda self, argv, **kw: None if argv == ["./setup"] else original(self, argv, **kw))
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout.strip()
    assert m.prepare_repo(commit) is True
    assert not (m.repo / "removed-in-newer-commit.txt").exists() and (m.repo / ".venv" / "keep").read_text() == "k"
    assert (m.repo / "join").exists() and (m.repo / ".commit").read_text().strip() == commit and not (m.root / "repo.new").exists()


# ---- ssh options (a port, an identity file, a known_hosts file: a Modal tunnel) ----------------------------------

OPTS = ["Port=2222", "IdentityFile=/k/key", "IdentitiesOnly=yes", "UserKnownHostsFile=/k/known", "StrictHostKeyChecking=accept-new"]


def test_ssh_base_adds_each_option_after_the_fixed_ones():
    assert machines.ssh_base() == machines.SSH_BASE
    got = machines.ssh_base(OPTS)
    assert got[:len(machines.SSH_BASE)] == machines.SSH_BASE
    assert got[len(machines.SSH_BASE):] == [x for o in OPTS for x in ("-o", o)]


def test_ssh_machine_uses_the_same_options_for_ssh_and_rsync(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(machines.subprocess, "run", lambda argv, **kw: seen.append(list(argv)) or subprocess.CompletedProcess(argv, 0, "", ""))
    m = machines.SshMachine("other", "root@h.example", tmp_path / "base", ssh_options=OPTS)
    m.exists("/x")
    m.fetch("/x", tmp_path / "d")
    ssh_calls = [c for c in seen if c[0] == "ssh"]
    rsync_calls = [c for c in seen if c[0] == "rsync"]
    assert ssh_calls and rsync_calls
    for c in ssh_calls:
        assert c[:len(m.ssh_argv)] == m.ssh_argv and "IdentityFile=/k/key" in c
    e = rsync_calls[0][rsync_calls[0].index("-e") + 1]
    import shlex
    assert shlex.split(e) == m.ssh_argv


def test_run_py_refuses_bad_ssh_options(tmp_path):
    out = run_py(*base_args(tmp_path), "--ssh-option", "Port=22", "--dry")
    assert out.returncode == 1 and "--ssh-option is for an ssh: other machine" in out.stderr
    ssh = [tmp_path / "run", "--mode", "tell", "--signer", "stand-in", "--other", "ssh:me@h:/base"]
    out = run_py(*ssh, "--ssh-option", "nonsense", "--dry")
    assert out.returncode == 1 and "Key=Value" in out.stderr
    out = run_py(*ssh, "--ssh-option", "IdentityFile=/a b/k", "--dry")
    assert out.returncode == 1 and "whitespace" in out.stderr
    assert run_py(*ssh, "--ssh-option", "Port=22", "--dry").returncode == 0


def test_the_bridge_the_runner_starts_gets_every_ssh_option(tmp_path, monkeypatch):
    args = runner.build_parser().parse_args([str(tmp_path / "r"), "--mode", "tell", "--signer", "stand-in", "--other", "ssh:me@h:/b",
                                             "--ssh-option", "Port=22", "--ssh-option", "IdentityFile=/a/k"])
    r = runner.Runner(args)
    r.run_dir.mkdir()
    r.copy_name = "me-laptop"
    for m in (r.mac, r.other):
        monkeypatch.setattr(m, "mkdirs", lambda *a, **k: None)
    seen = {}

    class FakePopen:
        pid = 1

        def __init__(self, argv, **kw):
            seen["argv"] = argv

        def poll(self):
            return None
    monkeypatch.setattr(runner.subprocess, "Popen", FakePopen)
    monkeypatch.setattr(runner.time, "sleep", lambda s: None)
    r.start_bridge()
    argv = seen["argv"]
    assert "me@h:" + str(r.other.shared) in argv
    pairs = [argv[i + 1] for i, a in enumerate(argv) if a == "--ssh-option"]
    assert pairs == ["Port=22", "IdentityFile=/a/k"]


# ---- Monday's pieces: the token, the smoke call, the one-terminal person mode, the console log -------------------

FAKE_TOKEN = "sk-ant-oat01-FAKEFAKEFAKEFAKE_abc-123"
def fake_claude(tmp_path, method="oauth_token", provider="firstParty", reply_ok=True):
    """A `claude` that answers `--version`, `auth status` exactly as the real 2.1.314 does with a token in its environment
    (loggedIn, authMethod, apiProvider, and no email or organisation) and `-p` (which records where and how it was run)."""
    path = tmp_path / "bin" / "claude"
    path.parent.mkdir(exist_ok=True)
    path.write_text(f'''#!/bin/sh
if [ "$1" = "--version" ]; then echo "2.1.314 (Claude Code)"; exit 0; fi
if [ "$1" = "auth" ]; then
  if [ -n "$ANTHROPIC_API_KEY" ]; then echo '{{"loggedIn": true, "authMethod": "api_key", "apiProvider": "firstParty"}}'; exit 0; fi
  if [ -n "$CLAUDE_CODE_OAUTH_TOKEN" ]; then echo '{{"loggedIn": true, "authMethod": "{method}", "apiProvider": "{provider}"}}'; exit 0; fi
  echo '{{"loggedIn": true, "authMethod": "claude.ai", "apiProvider": "firstParty", "email": "own@example.invalid"}}'; exit 0
fi
echo "$@" > "{tmp_path}/smoke-args.txt"
pwd -P > "{tmp_path}/smoke-cwd.txt"; ls -A | wc -l | tr -d ' ' > "{tmp_path}/smoke-cwd-files.txt"
echo "desktop=${{CLAUDE_CODE_ENTRYPOINT:-none}} claudecode=${{CLAUDECODE:-none}} key=${{ANTHROPIC_API_KEY:-none}}" > "{tmp_path}/smoke-env.txt"
{'echo \'{"is_error": false, "result": "ok", "modelUsage": {"claude-sonnet-5-5": {}}}\'' if reply_ok else 'echo "boom" >&2; exit 1'}
''')
    path.chmod(0o755)
    return path


def real_runner(tmp_path, monkeypatch, claude, *extra):
    monkeypatch.setenv("PATH", path_with_standin_rsync(tmp_path))
    monkeypatch.setattr(runner, "read_token", lambda: FAKE_TOKEN)
    args = runner.build_parser().parse_args([str(tmp_path / "run"), "--mode", "tell", "--signer", "stand-in", "--other",
                                             f"local:{tmp_path / 'other'}", "--claude", str(claude), *extra])
    return runner.Runner(args)


def test_a_real_claude_is_refused_without_a_stored_token_and_with_none(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PATH", path_with_standin_rsync(tmp_path))
    monkeypatch.setattr(runner, "read_token", lambda: None)
    claude = fake_claude(tmp_path)
    assert runner.main([*map(str, base_args(tmp_path)), "--claude", str(claude)]) == 1
    err = capsys.readouterr().err
    assert "no Claude token is stored" in err and "claude_token.py store" in err and nothing_made(tmp_path)
    assert runner.main([*map(str, base_args(tmp_path)), "--claude", str(claude), "--claude-token", "none"]) == 1
    assert "needs --claude-token keychain" in capsys.readouterr().err and nothing_made(tmp_path)


def test_the_stand_in_needs_no_token(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", path_with_standin_rsync(tmp_path))
    monkeypatch.setattr(runner, "read_token", lambda: pytest.fail("the stand-in reads no token"))
    args = runner.build_parser().parse_args([str(tmp_path / "run"), "--mode", "tell", "--signer", "stand-in", "--other",
                                             f"local:{tmp_path / 'other'}", "--claude", f"python3 {TOOLS / 'standin_claude.py'}"])
    r = runner.Runner(args)
    r.preflight()
    assert r.token_mode == "none" and r.auth_env(r.mac) == {}


def test_the_mac_helpers_get_the_token_and_lose_every_other_way_in_and_an_ssh_machine_never_gets_the_token(tmp_path, monkeypatch):
    r = real_runner(tmp_path, monkeypatch, fake_claude(tmp_path))
    r.prepare_auth()
    env = r.auth_env(r.mac)
    assert env["CLAUDE_CODE_OAUTH_TOKEN"] == FAKE_TOKEN
    assert all(env[k] is None for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX"))
    ssh = machines.SshMachine("other", "me@h", tmp_path / "root", "run-a")
    other = r.auth_env(ssh)
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in other and set(other.values()) == {None}
    assert "--bare" not in RUN.read_text().replace("never --bare", "")


def test_a_secret_never_goes_into_an_ssh_command_line(tmp_path):
    with pytest.raises(machines.MachineError):
        machines.SshMachine.command(["claude"], env={"CLAUDE_CODE_OAUTH_TOKEN": FAKE_TOKEN})
    line = machines.SshMachine.command(["claude", "auth", "status"], env={"ANTHROPIC_API_KEY": None, "X": "1"})
    assert "env -u ANTHROPIC_API_KEY X=1 claude auth status" in line and FAKE_TOKEN not in line


def test_the_local_machine_removes_a_name_whose_value_is_none(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    m = machines.LocalMachine("mac", tmp_path, REPO)
    out = m.run(["sh", "-c", 'echo "[${ANTHROPIC_API_KEY-gone}] [${KEPT-none}]"'], env={"ANTHROPIC_API_KEY": None, "KEPT": "yes"})
    assert out.stdout.strip() == "[gone] [yes]"


def test_the_preflight_requires_the_oauth_token_method_and_the_first_party_provider_and_prints_no_account(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "a-key-that-must-be-removed")
    monkeypatch.setenv("CLAUDE_CODE_USE_FOUNDRY", "1")
    r = real_runner(tmp_path, monkeypatch, fake_claude(tmp_path))
    r.preflight()
    out = capsys.readouterr().out
    assert "mac: claude is logged in; authMethod oauth_token, apiProvider firstParty" in out
    assert "other: claude is logged in; authMethod oauth_token, apiProvider firstParty" in out
    assert "different account" not in out and FAKE_TOKEN not in out


@pytest.mark.parametrize("method, provider", [("claude.ai", "firstParty"), ("api_key", "firstParty"), ("oauth_token", "bedrock")])
def test_any_other_way_in_than_the_token_on_the_first_party_api_stops(tmp_path, monkeypatch, method, provider):
    with pytest.raises(runner.RunnerError) as e:
        real_runner(tmp_path, monkeypatch, fake_claude(tmp_path, method, provider)).preflight()
    assert str(e.value).startswith("mac: ") and "oauth_token and firstParty" in str(e.value) and nothing_made(tmp_path)


def test_there_is_no_account_comparison_and_no_flag_for_one():
    src = RUN.read_text()
    assert "account_fingerprint" not in src and "--account-unknown-ok" not in src and "hashlib" not in src


def test_a_login_that_the_token_does_not_give_stops_naming_the_machine(tmp_path, monkeypatch):
    claude = tmp_path / "bin" / "claude"
    claude.parent.mkdir()
    claude.write_text('#!/bin/sh\nif [ "$1" = "auth" ]; then echo \'{"loggedIn": false}\'; exit 1; fi\necho "2.1.314 (Claude Code)"\n')
    claude.chmod(0o755)
    with pytest.raises(runner.RunnerError) as e:
        real_runner(tmp_path, monkeypatch, claude).preflight()
    assert str(e.value).startswith("mac: claude is not logged in") and "token" in str(e.value)


def test_the_smoke_call_reports_each_machine_and_makes_nothing(tmp_path, monkeypatch, capsys):
    claude = fake_claude(tmp_path)
    monkeypatch.setenv("PATH", path_with_standin_rsync(tmp_path))
    monkeypatch.setattr(runner, "read_token", lambda: FAKE_TOKEN)
    code = runner.main([*map(str, base_args(tmp_path)), "--claude", str(claude), "--smoke", "--model", "claude-sonnet-5-5"])
    out = capsys.readouterr().out
    assert code == 0 and nothing_made(tmp_path), out
    assert "smoke mac: ok true," in out and "smoke other: ok true," in out and out.count(" s, model claude-sonnet-5-5") == 2 and " s, " in out
    sent = (tmp_path / "smoke-args.txt").read_text().strip()
    assert sent == ("-p Reply with the single word ok. --model claude-sonnet-5-5 --max-turns 1 --no-session-persistence --output-format json "
                    "--setting-sources local,project --strict-mcp-config --disable-slash-commands --tools")
    assert FAKE_TOKEN not in out + sent


def test_the_smoke_call_runs_in_a_fresh_empty_folder_with_the_scrubbed_environment(tmp_path, monkeypatch, capsys):
    """From the repo's own folder, whose .claude/settings.local.json hooks write to the live copy, a smoke call must not run."""
    claude = fake_claude(tmp_path)
    monkeypatch.setenv("PATH", path_with_standin_rsync(tmp_path))
    monkeypatch.setattr(runner, "read_token", lambda: FAKE_TOKEN)
    for k, v in (("CLAUDECODE", "1"), ("CLAUDE_CODE_ENTRYPOINT", "claude-desktop"), ("ANTHROPIC_API_KEY", "k")):
        monkeypatch.setenv(k, v)
    monkeypatch.chdir(REPO)
    assert runner.main([*map(str, base_args(tmp_path)), "--claude", str(claude), "--smoke"]) == 0
    cwd = Path((tmp_path / "smoke-cwd.txt").read_text().strip())
    assert cwd != REPO.resolve() and not str(cwd).startswith(str(REPO.resolve())) and not cwd.exists()      # fresh, and removed after
    assert (tmp_path / "smoke-cwd-files.txt").read_text().strip() == "0"
    assert (tmp_path / "smoke-env.txt").read_text().strip() == "desktop=none claudecode=none key=none"


def test_both_machines_get_the_same_environment_whatever_started_the_runner(tmp_path, monkeypatch):
    r = real_runner(tmp_path, monkeypatch, fake_claude(tmp_path))
    r.prepare_auth()
    ssh = machines.SshMachine("other", "me@h", tmp_path / "root", "run-a")
    monkeypatch.delenv("CLAUDECODE", raising=False)
    quiet = r.auth_env(r.mac)
    for k, v in (("CLAUDECODE", "1"), ("CLAUDE_CODE_ENTRYPOINT", "x"), ("CLAUDE_CODE_USE_FOUNDRY", "1"), ("CLAUDE_CODE_SSE_PORT", "9")):
        monkeypatch.setenv(k, v)
    busy = r.auth_env(r.mac)
    def effective(extra):
        env = {k: v for k, v in os.environ.items()}
        env.update(extra)
        return {k: v for k, v in env.items() if v is not None and (k.startswith("CLAUDE_CODE_") or k.startswith("CLAUDECODE") or k.startswith("ANTHROPIC"))}
    assert busy["CLAUDE_CODE_USE_FOUNDRY"] is None and busy["CLAUDE_CODE_ENTRYPOINT"] is None and busy["CLAUDECODE"] is None
    assert effective(busy) == {"CLAUDE_CODE_OAUTH_TOKEN": FAKE_TOKEN}
    assert quiet["CLAUDE_CODE_USE_FOUNDRY"] is None and "CLAUDE_CODE_SUBPROCESS_ENV_SCRUB" not in quiet
    remote = r.auth_env(ssh)
    assert remote["CLAUDE_CODE_USE_FOUNDRY"] is None and "CLAUDE_CODE_OAUTH_TOKEN" not in remote


def test_ssh_and_local_commands_never_inherit_the_terminal_when_given_no_input(tmp_path, monkeypatch):
    seen = []
    real_run = subprocess.run
    monkeypatch.setattr(machines.subprocess, "run", lambda *a, **kw: seen.append(kw) or real_run(*a, **kw))
    machines.LocalMachine("mac", tmp_path, REPO).run(["true"])
    try:
        machines.SshMachine("other", "me@h", tmp_path / "root", "r", ssh_options=["ConnectTimeout=1"]).ssh("true", check=False, timeout=30)
    except Exception:
        pass
    assert len(seen) >= 2 and all(kw.get("stdin") == subprocess.DEVNULL for kw in seen)
    seen.clear()
    machines.LocalMachine("mac", tmp_path, REPO).run(["cat"], input="x")
    assert seen[0].get("stdin") is None and seen[0]["input"] == "x"


def test_a_failed_person_start_still_stops_what_it_launched(tmp_path, monkeypatch):
    """`start` that dies after launching its page server leaves start.json in the home; the runner runs `start --stop` for it."""
    stop_log = tmp_path / "stop.txt"
    fake = tmp_path / "fake-start"
    fake.write_text(f'#!/bin/sh\necho "$@" >> "{stop_log}"\nexit 0\n')
    fake.chmod(0o755)
    r = runner.Runner(runner.build_parser().parse_args([str(tmp_path / "run"), "--mode", "tell", "--signer", "person", "--other", f"local:{tmp_path / 'other'}"]))
    r.start_script = fake
    r.run_dir.mkdir(parents=True)
    r.stop_everything()
    assert not stop_log.exists()                                  # nothing was started: no start.json
    r.mac.home.mkdir(parents=True)
    (r.mac.home / "start.json").write_text("{}")
    r.stop_everything()
    assert stop_log.read_text().strip() == f"--stop --home {r.mac.home}"


def test_a_smoke_call_that_fails_says_ok_false_and_exits_1(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PATH", path_with_standin_rsync(tmp_path))
    monkeypatch.setattr(runner, "read_token", lambda: FAKE_TOKEN)
    code = runner.main([*map(str, base_args(tmp_path)), "--claude", str(fake_claude(tmp_path, reply_ok=False)), "--smoke"])
    out = capsys.readouterr().out
    assert code == 1 and "smoke mac: ok false" in out and nothing_made(tmp_path)


def test_the_dry_run_names_the_token_and_the_smoke_call(tmp_path):
    out = run_py(*base_args(tmp_path, "person"), "--dry", "--smoke")
    assert out.returncode == 0 and "--smoke" in out.stdout and "CLAUDE_CODE_OAUTH_TOKEN" in out.stdout and nothing_made(tmp_path)
    assert "YOU run" not in out.stdout and "attached to this terminal" in out.stdout
    standin = run_py(*base_args(tmp_path), "--dry", "--claude", f"python3 {TOOLS / 'standin_claude.py'}")
    assert "No Claude token" in standin.stdout


def test_start_and_join_invite_are_run_attached_to_the_terminal_with_the_browser_allowed(tmp_path, monkeypatch):
    fake = tmp_path / "fake-start"
    fake.write_text(f'#!/bin/sh\nenv | grep -c RELATE_NO_BROWSER > "{tmp_path}/browser.txt"\nexit "${{FAKE_EXIT:-0}}"\n')
    fake.chmod(0o755)
    monkeypatch.setenv("RELATE_NO_BROWSER", "1")
    r = runner.Runner(runner.build_parser().parse_args([str(tmp_path / "run"), "--mode", "tell", "--signer", "person", "--other", f"local:{tmp_path / 'other'}"]))
    seen = []
    real_popen = subprocess.Popen
    monkeypatch.setattr(runner.subprocess, "Popen", lambda *a, **kw: seen.append(kw) or real_popen(*a, **kw))
    r.finished_ok(r.attached([fake], tmp_path), "`start`")
    assert not {"stdin", "stdout", "stderr"} & set(seen[0]) and "RELATE_NO_BROWSER" not in seen[0]["env"]
    assert (tmp_path / "browser.txt").read_text().strip() == "0"
    monkeypatch.setenv("FAKE_EXIT", "3")
    with pytest.raises(runner.RunnerError) as e:
        r.finished_ok(r.attached([fake], tmp_path), "`start`")
    assert "exit code 3" in str(e.value)


def test_the_runner_never_reads_or_types_for_the_person_in_person_mode():
    src = RUN.read_text()
    person_part = src[src.index("    def attached("):src.index("    def start_bridge")]
    assert "PtyRun(" not in person_part and ".send(" not in person_part and "getpass" not in person_part and "stdin=" not in person_part


def test_the_console_log_gets_everything_said_and_the_cards_file_only_the_cards(tmp_path):
    runner.CONSOLE.reset()
    runner.say("said before the folder existed")
    runner.print_card("change2", "CARD-TITLE-X")
    (tmp_path / "rd").mkdir()
    runner.CONSOLE.attach(tmp_path / "rd")
    runner.say("said after")
    log, cards = (tmp_path / "rd" / "console.log").read_text(), (tmp_path / "rd" / "cards.txt").read_text()
    assert "said before the folder existed" in log and "CARD-TITLE-X" in log and "said after" in log
    assert "CARD-TITLE-X" in cards and runner.C2_PRODUCT in cards and "said" not in cards
    runner.CONSOLE.reset()


def test_the_questions_still_count_the_same_and_say_this_terminal():
    assert runner.ask_counts() == (4, 4, 2, 1) and all("your Terminal" not in a[0] for a in runner.ASKS)


@pytest.mark.realtime
@pytest.mark.skipif(tokens_unavailable := (sys.platform != "darwin" or shutil.which("security") is None), reason="needs the macOS Keychain")
def test_a_whole_stand_in_run_with_a_fake_token_gives_it_to_every_helper_and_leaves_it_in_no_file(tmp_path):
    import uuid
    tool = importlib.util.spec_from_file_location("tk_for_run_test", TOOLS / "claude_token.py")
    tk = importlib.util.module_from_spec(tool)
    tool.loader.exec_module(tk)
    service = f"relate-test-token-{uuid.uuid4().hex[:12]}"
    probe = tmp_path / "probe.sh"
    probe.write_text(f'''#!/bin/sh
S=$1; shift
case " $* " in *" -p "*)
  t=absent; [ "$CLAUDE_CODE_OAUTH_TOKEN" = "$EXPECT_TOKEN" ] && t=same
  a=absent; [ -n "$ANTHROPIC_API_KEY$ANTHROPIC_AUTH_TOKEN$CLAUDE_CODE_USE_BEDROCK$CLAUDE_CODE_USE_VERTEX" ] && a=present
  echo "token=$t others=$a" >> "{tmp_path}/probe.log" ;;
esac
exec python3 "$S" "$@"
''')
    run_dir, other, saved = tmp_path / "run", tmp_path / "other", tmp_path / "saved"
    try:
        assert tk.store_token(FAKE_TOKEN, service) == len(FAKE_TOKEN)
        out = subprocess.run([PY, str(RUN), str(run_dir), "--mode", "tell", "--signer", "stand-in", "--other", f"local:{other}",
                              "--time-scale", "0.05", "--rehearsal", "--claude-token", "keychain",
                              "--claude", f"sh {probe} {TOOLS / 'standin_claude.py'}"],
                             capture_output=True, text=True, timeout=1500,
                             env={**os.environ, "STANDIN_PAUSE": "3", "EXPECT_TOKEN": FAKE_TOKEN, "ANTHROPIC_API_KEY": "must-not-reach-a-helper",
                                  tk.SERVICE_ENV: service})
        assert out.returncode == 0, out.stdout[-3000:] + out.stderr[-2000:]
        seen = (tmp_path / "probe.log").read_text().split("\n")
        seen = [l for l in seen if l]
        assert len(seen) >= 4 and set(seen) == {"token=same others=absent"}, seen
        hits = [p for folder in (run_dir, other) for p in folder.rglob("*") if p.is_file() and not p.is_symlink()
                and FAKE_TOKEN.encode() in p.read_bytes()]
        assert not hits, hits
        assert FAKE_TOKEN not in out.stdout + out.stderr and "must-not-reach-a-helper" not in out.stdout
        assert "Making the two machines' folders." in (run_dir / "console.log").read_text() and (run_dir / "cards.txt").exists()
        assert "claude is logged in" not in out.stdout   # the stand-in skips the login check
        assert "--scrub-auth" not in json.dumps(json.loads((run_dir / "run.json").read_text())["claude_args"])
    finally:
        tk.forget_token(service)


# ---- one time zone on both machines (the sentence a helper hears carries a clock time in the hook machine's zone) ----

def test_the_macs_zone_is_tz_then_the_target_of_localtime(tmp_path):
    link = tmp_path / "localtime"
    (tmp_path / "usr" / "zoneinfo" / "America").mkdir(parents=True)
    (tmp_path / "usr" / "zoneinfo" / "America" / "Los_Angeles").write_text("x")
    link.symlink_to(tmp_path / "usr" / "zoneinfo" / "America" / "Los_Angeles")
    assert machines.mac_zone(str(link), {}) == "America/Los_Angeles"
    assert machines.mac_zone(str(link), {"TZ": "Asia/Tokyo"}) == "Asia/Tokyo"       # the Mac's programs follow TZ first
    assert machines.mac_zone(str(link), {"TZ": "a b;c"}) == "America/Los_Angeles"   # a TZ that is no zone name is ignored
    assert machines.mac_zone(str(tmp_path / "none"), {"TZ": "Europe/Paris"}) == "Europe/Paris"
    assert machines.mac_zone(str(tmp_path / "none"), {"TZ": "x; rm -rf /"}) is None
    assert machines.mac_zone(str(tmp_path / "none"), {}) is None


@needs_rsync
def test_every_command_and_program_on_the_ssh_machine_carries_tz(tmp_path, fake_ssh):
    m = machines.SshMachine("other", "me@fakehost", tmp_path / "base", tz="America/Los_Angeles")
    assert m.run(["sh", "-c", "echo $TZ"]).stdout.strip() == "America/Los_Angeles"
    assert m.run(["sh", "-c", "echo $TZ"], env={"TZ": "Asia/Tokyo"}).stdout.strip() == "Asia/Tokyo"
    log = m.base / "tz.out"
    m.mkdirs(m.base)
    pid = m.spawn(["sh", "-c", "echo spawned-$TZ"], m.base, {"K": "v"}, log)
    assert machines.wait_until(lambda: "spawned-America/Los_Angeles" in (m.read_text(log) or ""), 10), pid
    assert "TZ=America/Los_Angeles" in m.command(["p"], env=m.zoned({}))
    assert machines.SshMachine("o", "me@h", tmp_path, tz=None).zoned({"K": "1"}) == {"K": "1"}


def zone_runner(tmp_path, monkeypatch, mac_zone_name):
    monkeypatch.setenv("PATH", path_with_standin_rsync(tmp_path))
    monkeypatch.setenv("TZ", "America/Los_Angeles")           # the Mac's own clock, whatever this machine is on
    monkeypatch.setattr(runner, "mac_zone", lambda: mac_zone_name)
    args = runner.build_parser().parse_args([str(tmp_path / "run"), "--mode", "tell", "--signer", "stand-in", "--other",
                                             f"ssh:me@fakehost:{tmp_path / 'root'}", "--claude", f"python3 {TOOLS / 'standin_claude.py'}"])
    return runner.Runner(args)


def test_the_preflight_stops_when_the_two_machines_are_in_different_zones(tmp_path, monkeypatch, fake_ssh):
    r = zone_runner(tmp_path, monkeypatch, "Asia/Tokyo")      # the other machine is told Tokyo; the Mac is on Los Angeles
    with pytest.raises(runner.RunnerError) as e:
        r.preflight()
    text = str(e.value)
    assert "the other machine is on JST+0900, the Mac on P" in text and "tzdata" in text and "down" in text and "\n" not in text


def test_the_preflight_passes_and_prints_the_zone_when_they_agree(tmp_path, monkeypatch, fake_ssh, capsys):
    r = zone_runner(tmp_path, monkeypatch, "America/Los_Angeles")
    r.check_time_zones()
    out = capsys.readouterr().out
    assert "time zone: both machines are on P" in out and "(America/Los_Angeles)" in out
    assert r.other.tz == "America/Los_Angeles"


def test_removed_names_come_before_the_given_ones_in_an_ssh_command_line(tmp_path):
    """`env TZ=x -u NAME prog` runs a program called `-u` (env reads options only before the first NAME=value); the zone
    the runner adds to every ssh command made every removal of another way in fail there ("env: '-u': No such file")."""
    m = machines.SshMachine("other", "me@h", tmp_path / "base", tz="America/Los_Angeles")
    line = m.command(["sh", "-c", "echo [$TZ][$ANTHROPIC_API_KEY]"], env=m.zoned({"ANTHROPIC_API_KEY": None, "A": "1"}))
    assert line.index("-u ANTHROPIC_API_KEY") < line.index("TZ=America/Los_Angeles") < line.index("A=1")
    out = subprocess.run(["sh", "-c", line], capture_output=True, text=True, env={**os.environ, "ANTHROPIC_API_KEY": "x"})
    assert out.returncode == 0 and out.stdout.strip() == "[America/Los_Angeles][]", out.stderr


# ---- feature switches (`--switches`) -----------------------------------------------------------------------------

def test_an_unknown_or_badly_spelled_switch_is_refused_before_anything_is_made(tmp_path):
    out = run_py(*base_args(tmp_path), "--switches", "research,nonesuch")
    assert out.returncode == 1 and "nonesuch" in out.stderr and f"the known names are: {', '.join(json.loads(runner.SWITCHES_FILE.read_text()))}" in out.stderr
    assert nothing_made(tmp_path)
    out = run_py(*base_args(tmp_path), "--switches", "Research")
    assert out.returncode == 1 and "'Research' is not one" in out.stderr and nothing_made(tmp_path)


def test_an_unreadable_switches_file_refuses_any_switches_but_not_a_run_without(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(runner, "SWITCHES_FILE", tmp_path / "missing.json")
    assert runner.main([*map(str, base_args(tmp_path)), "--switches", "research", "--dry"]) == 1
    assert "cannot be read or is not an object" in capsys.readouterr().err
    (tmp_path / "list.json").write_text("[1]")
    monkeypatch.setattr(runner, "SWITCHES_FILE", tmp_path / "list.json")
    assert runner.main([*map(str, base_args(tmp_path)), "--switches", "research", "--dry"]) == 1
    assert runner.main([*map(str, base_args(tmp_path)), "--dry"]) == 0


def test_switch_names_drop_repeats_and_keep_order(monkeypatch, tmp_path):
    f = tmp_path / "s.json"
    f.write_text('{"wake": false, "talk": false, "research": true}')
    monkeypatch.setattr(runner, "SWITCHES_FILE", f)
    assert runner.parse_switches("talk,wake,talk") == ["talk", "wake"] and runner.parse_switches("") == []


def test_the_plan_line_says_which_switches_are_on_and_which_are_on_in_the_file(tmp_path):
    out = run_py(*base_args(tmp_path), "--dry", "--switches", "room,built,room")
    assert "Switches turned on for this run, on both machines: room, built\n" in out.stdout
    out = run_py(*base_args(tmp_path), "--dry")
    assert "Switches: none turned on by the run (on in the file itself: research, decided, wake, talk, demo_tests, invite, invite_talk, talk_answers, github_keep, overnight, runner_next, done_checks, orchestrator_decides, join_paths, team_calls, laptop_slots, work_list, no_double_take, judge_path, notes_writer, pins, product_drawn, fresh_helper, pins_options, app_setup, tabs_seven)\n" in out.stdout
    assert nothing_made(tmp_path)


def test_both_machines_carry_the_switches_in_a_local_env_and_an_ssh_line(tmp_path, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "inherited")
    args = runner.build_parser().parse_args([*map(str, base_args(tmp_path)), "--switches", "room,built"])
    r = runner.Runner(args)
    assert r.mac.switches == r.other.switches == ("room", "built")
    assert machines.merged_env(r.other.py_env())["RELATE_SWITCHES_ON"] == "room,built"
    ssh = machines.SshMachine("other", "me@h", tmp_path / "root", "run-a")
    ssh.switches = ("wake",)
    assert "RELATE_SWITCHES_ON=wake" in machines.SshMachine.command(["x"], env=ssh.py_env())


def test_with_none_an_inherited_switch_value_is_removed_on_both_machines(tmp_path, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "inherited")
    r = runner.Runner(runner.build_parser().parse_args(list(map(str, base_args(tmp_path)))))
    for m in (r.mac, r.other):
        assert "RELATE_SWITCHES_ON" not in machines.merged_env(m.py_env())
    ssh = machines.SshMachine("other", "me@h", tmp_path / "root", "run-a")
    line = machines.SshMachine.command(["x"], env=ssh.py_env())
    words = line.split()
    assert "-u RELATE_SWITCHES_ON" in line and words.index("RELATE_SWITCHES_ON") < min(i for i, w in enumerate(words) if "=" in w)


def test_a_started_local_program_gets_the_switches_or_loses_the_inherited_one(tmp_path, monkeypatch):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "inherited")
    for given, want in (("built", "built"), ("", "<none>")):
        extra = ["--switches", given] if given else []
        r = runner.Runner(runner.build_parser().parse_args([*map(str, base_args(tmp_path)), *extra]))
        out = r.mac.run(["sh", "-c", 'echo "${RELATE_SWITCHES_ON-<none>}"'], env=r.mac.py_env())
        assert out.stdout.strip() == want
        out = r.other.run(["sh", "-c", 'echo "${RELATE_SWITCHES_ON-<none>}"'], env={**r.other.py_env(), **r.helper_env()})
        assert out.stdout.strip() == want


def test_person_mode_import_sets_or_pops_the_name_in_os_environ(tmp_path, monkeypatch):
    for k in ("PYTHONPATH", "DO_NOT_TRACK", "RELATE_NO_BROWSER"):
        monkeypatch.setenv(k, os.environ.get(k, "x"))   # monkeypatch puts the old value back
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setenv("RELATE_SWITCHES_ON", "inherited")
    r = runner.Runner(runner.build_parser().parse_args([*map(str, base_args(tmp_path, "person"))]))
    r.import_gatekeeper()
    assert "RELATE_SWITCHES_ON" not in os.environ
    r = runner.Runner(runner.build_parser().parse_args([*map(str, base_args(tmp_path, "person")), "--switches", "room"]))
    r.import_gatekeeper()
    assert os.environ["RELATE_SWITCHES_ON"] == "room"
    seen = {}
    monkeypatch.setattr(runner.subprocess, "Popen", lambda argv, cwd, env: seen.update(env=env) or type("P", (), {})())
    r.attached(["x"], tmp_path)
    assert seen["env"]["RELATE_SWITCHES_ON"] == "room" and "RELATE_NO_BROWSER" not in seen["env"]


def test_the_switches_are_written_into_run_json(tmp_path):
    for given, want in (("room,built", ["room", "built"]), ("", [])):
        out = tmp_path / ("a" if given else "b")
        r = runner.Runner(runner.build_parser().parse_args([str(out / "run"), "--mode", "tell", "--signer", "stand-in", "--other",
                                                            f"local:{out / 'other'}", *(["--switches", given] if given else [])]))
        r.run_dir.mkdir(parents=True)
        r.infos, r.heard, r.arrivals, r.commit_text = {}, {"read": False, "items": []}, [], "abc"
        r.write_run_json()
        assert json.loads((r.run_dir / "run.json").read_text())["switches"] == want



# ---- the hooks step before any helper starts ---------------------------------------------------------------------

MAIN_STATUS = """/p/project: hooks installed (tell mode, copy /c, person ada, 5 entries)
/p/project-H3: no hooks
2 of 3 working folders have the hooks
Codex: 0 of 3 working folders have the hooks
"""
SHARED_STATUS = """/p/project: no hooks
/p/project-H3: no hooks
/p/project-H4: no hooks
0 of 3 working folders have the hooks
Codex: 0 of 3 working folders have the hooks
/p/project: covered by Claude Code: the shared files with this clone's kit file
/p/project-H3: covered by Claude Code: the shared files with this clone's kit file
/p/project-H4: not covered
this clone's kit file: yes (tell mode, copy /c, person ada)
"""


def test_hook_coverage_reads_main_status_and_the_shared_install_status():
    assert runner.hook_coverage(MAIN_STATUS) == {"/p/project": True, "/p/project-H3": False}
    assert runner.hook_coverage(SHARED_STATUS) == {"/p/project": True, "/p/project-H3": True, "/p/project-H4": False}
    nokit = "/p/x: no hooks\n/p/x: covered by Claude Code: the shared files are here but this clone has no kit file, so they do nothing\n"
    assert runner.hook_coverage(nokit) == {"/p/x": False}
    assert runner.hook_coverage("a line that names no folder\n") == {}


def hook_world(tmp_path, shared, kit=True):
    """A throwaway project with the runner's helper worktrees H1 and H2 on one machine, and (shared) a fake shared install: the
    two files, an edited CLAUDE.md that must stay uncommitted. `hooks status` is faked with a program that says what the files say."""
    r = runner.Runner(runner.build_parser().parse_args([*map(str, base_args(tmp_path))]))
    m = r.mac
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    m.project.mkdir(parents=True)
    (m.project / "CLAUDE.md").write_text("one\n")
    for c in ([*git, "init", "-q", "-b", "main"], [*git, "add", "-A"], [*git, "commit", "-q", "-m", "t"]):
        subprocess.run(c, cwd=m.project, check=True, capture_output=True)
    for h in ("H1", "H2"):
        subprocess.run([*git, "worktree", "add", "-q", "-b", f"helper-{h}", str(m.worktree(h))], cwd=m.project, check=True, capture_output=True)
    if shared:
        (m.project / ".claude").mkdir()
        (m.project / ".relate-hook").write_text("#!/bin/sh\n")
        (m.project / ".claude" / "settings.json").write_text("{}\n")
        (m.project / "CLAUDE.md").write_text("one\nedited by start\n")
    return r, m


def fake_status(monkeypatch, m, text_for):
    """`m.py("-m", "gatekeeper.hooks", "status", ...)` answers text_for(); anything else runs for real."""
    real = m.py

    def py(*argv, **kw):
        if argv[:3] == ("-m", "gatekeeper.hooks", "status"):
            return subprocess.CompletedProcess(argv, 0, stdout=text_for(), stderr="")
        return real(*argv, **kw)
    monkeypatch.setattr(m, "py", py)


def all_covered(m):
    return "".join(f"{os.path.realpath(p)}: covered by Claude Code: the shared files with this clone's kit file\n"
                   for p in (m.project, m.worktree("H1"), m.worktree("H2")))


def test_a_shared_install_is_committed_by_name_and_the_helper_folders_take_it(tmp_path, monkeypatch, capsys):
    r, m = hook_world(tmp_path, shared=True)
    fake_status(monkeypatch, m, lambda: all_covered(m))
    r.settle_hooks(m)
    shown = subprocess.run(["git", "show", "--name-only", "--format=%s%n%an", "main"], cwd=m.project, capture_output=True, text=True).stdout.split()
    assert shown[:4] == ["Relate", "hooks", "(shared", "install)"] and sorted(shown[-2:]) == [".claude/settings.json", ".relate-hook"]
    assert "runner" in shown
    assert (m.project / "CLAUDE.md").read_text() == "one\nedited by start\n"
    assert subprocess.run(["git", "status", "--porcelain"], cwd=m.project, capture_output=True, text=True).stdout.strip() == "M CLAUDE.md".strip()
    for h in ("H1", "H2"):
        assert (m.worktree(h) / ".relate-hook").exists() and (m.worktree(h) / "CLAUDE.md").read_text() == "one\n"
    assert "3 of 3 working folders covered (shared)" in capsys.readouterr().out
    before = subprocess.run(["git", "rev-parse", "main"], cwd=m.project, capture_output=True, text=True).stdout
    r.settle_hooks(m)   # nothing new to commit: no second commit
    assert subprocess.run(["git", "rev-parse", "main"], cwd=m.project, capture_output=True, text=True).stdout == before


def test_a_helper_folder_the_hooks_do_not_cover_stops_the_run_with_one_plain_line(tmp_path, monkeypatch, capsys):
    r, m = hook_world(tmp_path, shared=True)
    fake_status(monkeypatch, m, lambda: all_covered(m).replace(f"{os.path.realpath(m.worktree('H2'))}: covered by Claude Code: the shared files with this clone's kit file",
                                                              f"{os.path.realpath(m.worktree('H2'))}: not covered"))
    with pytest.raises(runner.HooksNotCovered) as e:
        r.settle_hooks(m)
    assert str(e.value) == "Stopped before any helper started: the hooks do not cover these helper folders: project-H2 (on the Mac)."


def test_without_a_shared_install_nothing_is_committed_and_main_status_wording_is_read(tmp_path, monkeypatch, capsys):
    r, m = hook_world(tmp_path, shared=False)
    before = subprocess.run(["git", "rev-parse", "main"], cwd=m.project, capture_output=True, text=True).stdout
    lines = "".join(f"{os.path.realpath(p)}: hooks installed (tell mode, copy /c, person ada, 5 entries)\n" for p in (m.project, m.worktree("H1"), m.worktree("H2")))
    fake_status(monkeypatch, m, lambda: lines)
    r.settle_hooks(m)
    assert subprocess.run(["git", "rev-parse", "main"], cwd=m.project, capture_output=True, text=True).stdout == before
    assert "3 of 3 working folders covered (local)" in capsys.readouterr().out
    fake_status(monkeypatch, m, lambda: lines.replace("hooks installed (tell mode, copy /c, person ada, 5 entries)", "no hooks", 1).replace(
        f"{os.path.realpath(m.worktree('H1'))}: hooks installed (tell mode, copy /c, person ada, 5 entries)", f"{os.path.realpath(m.worktree('H1'))}: no hooks"))
    with pytest.raises(runner.HooksNotCovered) as e:
        r.settle_hooks(m)
    assert "project-H1" in str(e.value)


def test_main_folder_ready_wait_ignores_the_helper_folders(tmp_path):
    proj = tmp_path / "project"
    proj.mkdir()
    rows = lambda main, h1: [{"folder": str(proj), "installed": main}, {"folder": str(tmp_path / "project-H1"), "installed": h1}]   # noqa: E731
    assert runner.main_folder_covered(rows(True, False), proj)   # the shared install: the main folder only
    assert runner.main_folder_covered(rows(True, True), proj)
    assert not runner.main_folder_covered(rows(False, True), proj) and not runner.main_folder_covered([], proj)
    link = tmp_path / "link"
    link.symlink_to(proj)
    assert runner.main_folder_covered(rows(True, False), link)


def test_a_failed_hooks_status_stops_the_run_with_its_own_line(tmp_path, monkeypatch):
    r, m = hook_world(tmp_path, shared=False)
    monkeypatch.setattr(m, "py", lambda *a, **k: subprocess.CompletedProcess(a, 1, stdout="", stderr="boom: no such module"))
    with pytest.raises(runner.RunnerError) as e:
        r.settle_hooks(m)
    assert "hooks status" in str(e.value) and "boom" in str(e.value) and not isinstance(e.value, runner.HooksNotCovered)


def test_helper_folders_are_compared_by_their_real_paths_on_the_machine_itself(tmp_path, monkeypatch):
    r, m = hook_world(tmp_path, shared=False)
    # the base sits behind a symlink: status names the real folders, the runner's own paths go through the link
    real = os.path.realpath(m.base)
    link = tmp_path / "via-link"
    link.symlink_to(real)
    text = "".join(f"{os.path.realpath(p)}: hooks installed (tell mode, copy /c, person ada, 5 entries)\n"
                   for p in (m.project, m.worktree("H1"), m.worktree("H2")))
    m.base = link
    fake_status(monkeypatch, m, lambda: text)
    r.settle_hooks(m)   # every helper counts as covered although its own path differs from the one status printed
    fake_status(monkeypatch, m, lambda: text.replace("H2: hooks installed", "H2: no hooks"))
    with pytest.raises(runner.HooksNotCovered):
        r.settle_hooks(m)


# ---- the optional extras of run 2 (--extras), after the last scored step ----------------------------------------------

def extras_runner(tmp_path, monkeypatch, *extra):
    """A Runner with the extras' code taken as present (this checkout may lack it)."""
    monkeypatch.setattr(runner, "extra_problem", lambda name: None)
    return runner.Runner(runner.build_parser().parse_args([str(tmp_path / "run"), "--mode", "tell", "--signer", "stand-in", "--other",
                                                           f"local:{tmp_path / 'other'}", *extra]))


@pytest.mark.parametrize("name, words", [("ask-team", "the ask-team extra needs the talk box's code, which is not in this checkout"),
                                         ("open-question", "the open-question extra needs the open-questions code, which is not in this checkout")])
def test_an_extra_whose_code_is_not_in_this_checkout_is_refused_with_one_line_and_nothing_is_made(tmp_path, name, words):  # noqa: E501
    if all(runner.extra_problem(n) is None for n in runner.EXTRAS):
        pytest.skip("this checkout has the extras' code")
    if runner.extra_problem(name) is None:
        pytest.skip(f"this checkout has the {name} code")
    out = run_py(*base_args(tmp_path), "--extras", name)
    assert out.returncode == 1 and words in out.stderr and len(out.stderr.strip().splitlines()) == 1 and nothing_made(tmp_path)


def test_an_unknown_extra_is_refused_and_extras_are_off_by_default(tmp_path):
    out = run_py(*base_args(tmp_path), "--extras", "ask-team,nonsense")
    assert out.returncode == 1 and "nonsense" in out.stderr and nothing_made(tmp_path)
    assert runner.build_parser().parse_args(["r", "--mode", "tell", "--signer", "stand-in", "--other", "local:/x"]).extras == ""
    assert runner.parse_extras("") == []


def test_the_extras_need_their_switch_in_switches_json_and_their_command_in_hooks_py(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "known_switches", lambda: {"research": True})
    assert "talk box's code" in runner.extra_problem("ask-team") and "open-questions code" in runner.extra_problem("open-question")
    monkeypatch.setattr(runner, "known_switches", lambda: {"talk": False, "questions": False})
    hooks = tmp_path / "hooks.py"
    hooks.write_text("nothing here")
    monkeypatch.setattr(runner, "HOOKS_FILE", hooks)
    assert runner.extra_problem("ask-team") and runner.extra_problem("open-question")
    hooks.write_text('sub.add_parser("ask-team")\nsb.add_argument("--clash")\n'.replace('"ask-team")', '"ask-team", help="x")'))
    assert runner.extra_problem("ask-team") is None and runner.extra_problem("open-question") is None


def test_extras_names_drop_repeats_keep_order_and_name_their_switches(monkeypatch):
    monkeypatch.setattr(runner, "extra_problem", lambda name: None)
    assert runner.parse_extras("open-question,ask-team,open-question") == ["open-question", "ask-team"]
    assert runner.extras_switches(["open-question", "ask-team"], ["room", "talk"]) == ["questions", "talk", "room"]


def test_without_extras_the_question_list_and_counts_are_exactly_todays():
    assert runner.asks_for(()) == runner.ASKS and runner.asks_for([]) == runner.ASKS
    assert runner.ask_counts() == runner.ask_counts(()) == (4, 4, 2, 1) and runner.typed_in_talk(()) == 0


def test_with_extras_his_steps_follow_the_scored_ones_in_order_and_the_count_line_stays_true(capsys):
    both = ["ask-team", "open-question"]
    asks = runner.asks_for(both)
    assert asks[:len(runner.ASKS)] == runner.ASKS
    tail = [a[1] for a in asks[len(runner.ASKS):]]
    assert "reload the page" in tail[0] and "answer" in tail[1] and "Ask the team" in tail[2] and "pick one option" in tail[3] and len(tail) == 4
    assert runner.ask_counts(both) == (6, 4, 2, 1) and runner.typed_in_talk(both) == 1
    assert runner.ask_counts(["ask-team"]) == (4, 4, 2, 1)
    runner.CONSOLE.reset()
    runner.print_questions(both)
    text = capsys.readouterr().out
    assert "In all: 6 Touch IDs, 4 passphrase typings, 2 yes answers, 1 no answer, 1 answer typed in Talk; nothing else is asked" in text
    assert f"  {len(runner.ASKS) + 1}. [the page] reload the page now" in text
    runner.print_questions(())
    assert "In all: 4 Touch IDs, 4 passphrase typings, 2 yes answers, 1 no answer; nothing else is asked" in capsys.readouterr().out


def test_the_dry_run_with_extras_says_what_they_add_and_without_them_says_nothing_of_them(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(runner, "extra_problem", lambda name: None)
    runner.CONSOLE.reset()
    assert runner.main([str(tmp_path / "run"), "--mode", "tell", "--signer", "person", "--other", f"local:{tmp_path / 'other'}",
                        "--extras", "ask-team", "--switches", "room", "--dry"]) == 0
    text = capsys.readouterr().out
    assert "Extras, after the last scored step: ask-team." in text and "with talk, room turned on" in text
    assert "Mac: H1, H2, H5;" in text and "fifth helper, H5" in text and runner.RELOAD_LINE in text and "RELATE_SWITCHES_ON=talk,room" in text
    assert "1 answer typed in Talk" in text and nothing_made(tmp_path)
    runner.CONSOLE.reset()
    assert runner.main([str(tmp_path / "run"), "--mode", "tell", "--signer", "person", "--other", f"local:{tmp_path / 'other'}", "--dry"]) == 0
    plain = capsys.readouterr().out
    assert "after the last scored step" not in plain and "H5" not in plain and "Talk" not in plain and runner.RELOAD_LINE not in plain


def test_h5_has_a_folder_only_with_extras_and_is_never_one_of_the_scored_helpers(tmp_path, monkeypatch):
    plain = runner.Runner(runner.build_parser().parse_args([str(tmp_path / "a" / "run"), "--mode", "tell", "--signer", "stand-in", "--other",
                                                            f"local:{tmp_path / 'a' / 'other'}"]))
    assert plain.helpers_on(plain.mac) == ["H1", "H2"] and "H5" not in plain.helper_sessions
    extra = extras_runner(tmp_path / "b", monkeypatch, "--extras", "ask-team")
    assert extra.helpers_on(extra.mac) == ["H1", "H2", "H5"] and extra.helpers_on(extra.other) == ["H3", "H4"]
    assert "H5" in extra.helper_sessions and "H5" not in runner.HELPERS
    assert (TOOLS / "prompts" / runner.EXTRA_PROMPT).exists()
    import score
    assert score.HELPERS == runner.HELPERS


def test_the_restart_environment_turns_the_extras_switches_on_and_puts_everything_back(tmp_path, monkeypatch):
    r = extras_runner(tmp_path, monkeypatch, "--extras", "ask-team")
    monkeypatch.setenv("RELATE_NO_BROWSER", "1")
    monkeypatch.delenv(runner.SWITCHES_ENV, raising=False)
    with r.restart_env(["talk", "room"]):
        assert os.environ[runner.SWITCHES_ENV] == "talk,room" and os.environ["RELATE_NO_BROWSER"] == "1"   # stand-in: no browser
    assert runner.SWITCHES_ENV not in os.environ and os.environ["RELATE_NO_BROWSER"] == "1"
    r.args.signer = "person"
    with r.restart_env(["talk"]):
        assert "RELATE_NO_BROWSER" not in os.environ and os.environ[runner.SWITCHES_ENV] == "talk"
    assert os.environ["RELATE_NO_BROWSER"] == "1"


def test_run_json_records_the_extras_and_when_the_scored_part_ended(tmp_path, monkeypatch):
    for names, want in (("ask-team", ["ask-team"]), ("", [])):
        out = tmp_path / ("a" if names else "b")
        r = extras_runner(out, monkeypatch, *(["--extras", names] if names else []))
        r.run_dir.mkdir(parents=True)
        r.infos, r.heard, r.arrivals, r.commit_text = {}, {"read": False, "items": []}, [], "abc"
        r.scored_end_at = "2026-12-07T21:00:00.000Z"
        if names:
            r.extras_detail = {"names": want, "notes": []}
        r.write_run_json()
        run = json.loads((r.run_dir / "run.json").read_text())
        assert run["extras"] == want and run["scored_end_at"] == r.scored_end_at and set(run["helpers"]) == {"H1", "H2", "H3", "H4"}
        assert ("extras_detail" in run) == bool(names)


# ---- one stand-in run that restarts `up` after the scored part and saves the session ----------------------------------
# The extras' own code may not be in this checkout, so the run is made through a small wrapper that takes the extras as present. The records
# made after the restart are H5's own (its hooks record its session start through the restarted `up`).

WRAPPER = '''
import importlib.util, sys
spec = importlib.util.spec_from_file_location("rs_run", sys.argv[1])
r = importlib.util.module_from_spec(spec); spec.loader.exec_module(r)
r.extra_problem = lambda name: None
sys.exit(r.main(sys.argv[2:]))
'''


@pytest.fixture(scope="module")
def extras_run(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("extras")
    (tmp / "wrap.py").write_text(WRAPPER)
    run_dir, other, saved = tmp / "run", tmp / "other", tmp / "saved-session"
    out = subprocess.run([PY, str(tmp / "wrap.py"), str(RUN), str(run_dir), "--mode", "tell", "--signer", "stand-in", "--other", f"local:{other}",
                          "--time-scale", "0.05", "--rehearsal", "--extras", "open-question", "--save-session", str(saved),
                          "--claude", f"python3 {TOOLS / 'standin_claude.py'}"],
                         capture_output=True, text=True, timeout=1500, env={**os.environ, "STANDIN_PAUSE": "3"})
    return {"out": out, "run": run_dir, "other": other, "saved": saved, "tmp": tmp}


@pytest.mark.realtime
def test_extras_run_restarts_up_after_the_scored_part_and_the_score_has_nothing_missing(extras_run):
    out, rd = extras_run["out"], extras_run["run"]
    assert out.returncode == 0, out.stdout[-3000:] + out.stderr[-2000:]
    assert not processes_naming([rd, extras_run["other"]])
    assert "missing (" not in out.stdout.lower(), out.stdout[-3000:]
    run = json.loads((rd / "run.json").read_text())
    assert run["extras"] == ["open-question"] and run["scored_end_at"] and set(run["helpers"]) == {"H1", "H2", "H3", "H4"}
    detail = run["extras_detail"]
    assert detail["switches"] == ["questions"] and detail["restarted_at"] and not [n for n in detail["notes"] if "stopped:" in n], detail
    up = detail["restart"]["up"]
    assert up["old_pid"] != up["new_pid"] and "page_server" not in detail["restart"]   # stand-in mode has no page server
    assert runner.parse_iso(run["scored_end_at"]) < runner.parse_iso(detail["restarted_at"])
    assert detail["helper"]["name"] == "H5" and detail["helper"]["end_reason"] == "finished"
    assert (rd / "extras" / "helpers" / "H5-1.json").exists() and (rd / "extras" / "events" / "H5.jsonl").exists()
    assert not (rd / "events" / "H5.jsonl").exists() and "H5" not in json.dumps(json.loads((rd / "score.json").read_text())["helpers"])


@pytest.mark.realtime
def test_extras_run_keeps_one_change_log_across_the_restart_and_saves_one_session_that_plays_back(extras_run):
    rd, saved = extras_run["run"], extras_run["saved"]
    detail = json.loads((rd / "run.json").read_text())["extras_detail"]
    lines = detail["mac_change_log_lines"]
    assert lines["before_restart"] > 0 and lines["after_restart"] == lines["before_restart"], lines   # nothing lost or doubled by the restart
    assert lines["at_end"] > lines["before_restart"], lines                                          # the records made after it are in the same log
    assert not detail["notes"], detail["notes"]
    # the saved session is one folder, holds the whole log, and plays back with every signature checked
    assert (saved / "session.toml").exists() and not [p for p in saved.rglob("*") if p.suffix == ".key"]
    played = extras_run["tmp"] / "played"
    env = {**os.environ, "PYTHONPATH": str(REPO / "src"), "DO_NOT_TRACK": "1", "RELATE_NO_BROWSER": "1"}
    out = subprocess.run([PY, "-m", "gatekeeper.session", "play", str(saved), "--into", str(played)], capture_output=True, text=True, env=env, timeout=600)
    assert out.returncode == 0, out.stdout[-2000:] + out.stderr[-2000:]
    mac_log = [l for l in (extras_run["run"] / "mac" / "home" / "copy" / "changes.jsonl").read_text().splitlines() if l.strip()]
    assert len(mac_log) == lines["at_end"]
    assert f"Played {lines['at_end']} of {lines['at_end']} saved records" in out.stdout and " 0 refused, 0 stopped" in out.stdout, out.stdout[-600:]
    assert "project-H5" in out.stdout       # H5's records come after the scored ones, in the one session


def test_the_refusal_names_what_is_actually_missing(tmp_path, monkeypatch):
    hooks = tmp_path / "hooks.py"
    hooks.write_text('sub.add_parser("ask-team", help="x")\n')
    monkeypatch.setattr(runner, "HOOKS_FILE", hooks)
    monkeypatch.setattr(runner, "known_switches", lambda: {"research": True})
    only_switch = runner.extra_problem("ask-team")
    assert "missing: the 'talk' switch in switches.json)" in only_switch and "command" not in only_switch
    monkeypatch.setattr(runner, "known_switches", lambda: {"talk": False})
    hooks.write_text("")
    only_command = runner.extra_problem("ask-team")
    assert "missing: its command in hooks.py)" in only_command and "switch" not in only_command


def test_a_run_without_extras_writes_no_scored_end_at(tmp_path, monkeypatch):
    r = extras_runner(tmp_path, monkeypatch)
    r.run_dir.mkdir(parents=True)
    r.infos, r.heard, r.arrivals, r.commit_text = {}, {"read": False, "items": []}, [], "abc"
    r.write_run_json()
    assert "scored_end_at" not in json.loads((r.run_dir / "run.json").read_text())


class GoStub(runner.Runner):
    """A Runner whose steps are stubs, to see the order of go()'s calls and what a failure does."""

    def __init__(self, args, fail_collect=False, fail_extras=False):
        super().__init__(args)
        self.calls, self.fail_collect, self.fail_extras = [], fail_collect, fail_extras
        self.commit_text = "abc"

    def _(self, name):
        self.calls.append(name)

    def import_gatekeeper(self): self._("import")
    def preflight(self): self._("preflight")
    def setup_machines(self): self.run_dir.mkdir(parents=True); runner.CONSOLE.attach(self.run_dir)
    def make_standin_copy(self): self._("copy")
    def start_bridge(self): self._("bridge")
    def join_other(self): self._("join")
    def settle_hooks(self, m): self._("hooks")
    def sign_first(self): self._("v1")
    def timeline(self): self._("timeline")
    def settle_seconds(self): return 0.0
    def stop_everything(self): self._("stop")
    def score(self): self._("score"); return 0

    def collect(self):
        self._("collect")
        if self.fail_collect:
            raise MachineError_("rsync failed")
        self.infos, self.heard, self.arrivals = {}, {"read": True, "items": []}, []

    def run_extras(self):
        self._("extras")
        if self.fail_extras:
            raise RuntimeError("never reached: run_extras itself never raises")


MachineError_ = machines.MachineError


def go_stub(tmp_path, *extra, **kw):
    args = runner.build_parser().parse_args([str(tmp_path / "run"), "--mode", "tell", "--signer", "stand-in", "--other",
                                             f"local:{tmp_path / 'other'}", *extra])
    r = GoStub(args, **kw)
    return r, r.go()


def test_collect_runs_once_and_a_failure_is_noted_and_the_run_still_scores(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "extra_problem", lambda name: None)
    r, code = go_stub(tmp_path / "a", fail_collect=True)
    assert code == 0 and r.calls.count("collect") == 1 and r.calls[-2:] == ["stop", "score"]
    run = json.loads((r.run_dir / "run.json").read_text())
    assert any(n.startswith("collecting stopped early: ") for n in run["notes"]) and "scored_end_at" not in run
    r, code = go_stub(tmp_path / "b")
    assert code == 0 and r.calls == ["import", "preflight", "copy", "bridge", "join", "hooks", "hooks", "v1", "timeline", "collect", "stop", "score"]


def test_with_extras_the_scored_end_is_taken_after_the_settle_wait_and_the_extras_run_after_collect(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "extra_problem", lambda name: None)
    r, code = go_stub(tmp_path, "--extras", "ask-team")
    assert code == 0 and r.settled and r.scored_end_at
    assert r.calls[r.calls.index("timeline"):] == ["timeline", "collect", "extras", "stop", "score"]
    assert "scored_end_at" in json.loads((r.run_dir / "run.json").read_text())


def test_a_start_error_in_the_extras_is_noted_and_the_run_still_collects_and_scores(tmp_path, monkeypatch):
    """The real run_extras, with a restart that raises what start.py raises (up slower than 180 s)."""
    monkeypatch.setattr(runner, "extra_problem", lambda name: None)

    class Real(GoStub):
        run_extras = runner.Runner.run_extras

        def change_log_lines(self): return 7

        def restart_for_extras(self, on):
            from gatekeeper.start import StartError
            raise StartError("`up` did not start (log: x): slow")

    args = runner.build_parser().parse_args([str(tmp_path / "run"), "--mode", "tell", "--signer", "stand-in", "--other",
                                             f"local:{tmp_path / 'other'}", "--extras", "ask-team"])
    r = Real(args)
    assert r.go() == 0 and r.calls[-2:] == ["stop", "score"]
    run = json.loads((r.run_dir / "run.json").read_text())
    assert run["extras_detail"]["restarted_at"] is None and "`up` did not start" in run["extras_detail"]["notes"][0]
    assert "scored_end_at" in run


def test_ctrl_c_inside_the_extras_still_saves_the_session_stops_everything_writes_run_json_and_ends_as_ctrl_c(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "extra_problem", lambda name: None)

    class Interrupted(GoStub):
        def write_run_json(self): self._("write_run_json")
        def save_session(self): self._("save_session")
        def run_extras(self): self._("extras"); raise KeyboardInterrupt

    args = runner.build_parser().parse_args([str(tmp_path / "run"), "--mode", "tell", "--signer", "stand-in", "--other",
                                             f"local:{tmp_path / 'other'}", "--extras", "ask-team", "--save-session", str(tmp_path / "saved")])
    r = Interrupted(args)
    with pytest.raises(KeyboardInterrupt):
        r.go()
    assert r.calls[r.calls.index("timeline"):] == ["timeline", "collect", "extras", "save_session", "stop", "write_run_json"]


def test_main_says_stopped_by_ctrl_c_when_the_extras_are_interrupted(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(runner, "extra_problem", lambda name: None)
    monkeypatch.setattr(runner, "Runner", lambda args: type("R", (), {"go": lambda self: (_ for _ in ()).throw(KeyboardInterrupt())})())
    runner.CONSOLE.reset()
    code = runner.main([str(tmp_path / "run"), "--mode", "tell", "--signer", "stand-in", "--other", f"local:{tmp_path / 'other'}", "--extras", "ask-team"])
    assert code == 1 and "stopped by Ctrl-C" in capsys.readouterr().err


def test_without_extras_the_calls_after_the_timeline_are_mains(tmp_path, monkeypatch):
    class Plain(GoStub):
        def write_run_json(self): self._("write_run_json")

    args = runner.build_parser().parse_args([str(tmp_path / "run"), "--mode", "tell", "--signer", "stand-in", "--other", f"local:{tmp_path / 'other'}"])
    r = Plain(args)
    assert r.go() == 0 and r.calls[r.calls.index("timeline"):] == ["timeline", "collect", "stop", "write_run_json", "score"]


def test_the_dry_plan_mentions_scored_end_at_only_with_extras(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(runner, "extra_problem", lambda name: None)
    for extra, want in (([], False), (["--extras", "ask-team"], True)):
        runner.CONSOLE.reset()
        assert runner.main([str(tmp_path / "run"), "--mode", "tell", "--signer", "stand-in", "--other", f"local:{tmp_path / 'other'}", *extra, "--dry"]) == 0
        assert ("record scored_end_at" in capsys.readouterr().out) is want


# ---- phase 2: the open-question flow's pieces and --extras-only ------------------------------------------------------

def test_extras_only_is_refused_with_a_person_signer_or_without_extras_and_makes_nothing(tmp_path):
    person = run_py(*base_args(tmp_path, "person"), "--extras-only", "--extras", "open-question")
    assert person.returncode == 1 and "--extras-only needs --signer stand-in" in person.stderr and nothing_made(tmp_path)
    bare = run_py(*base_args(tmp_path), "--extras-only")
    assert bare.returncode == 1 and "--extras-only needs --extras" in bare.stderr and nothing_made(tmp_path)


def test_extras_only_with_the_stand_in_and_an_extra_is_accepted_and_runs_no_scored_helper(tmp_path, monkeypatch):
    args = runner.build_parser().parse_args([*map(str, base_args(tmp_path)), "--extras-only", "--extras", "open-question"])
    assert runner.check_args(args) is None
    r = runner.Runner(args)
    assert r.extras_only and r.helpers_on(r.mac) == ["H5"] and r.helpers_on(r.other) == []
    plain = runner.Runner(runner.build_parser().parse_args([*map(str, base_args(tmp_path / "b"))]))
    assert not plain.extras_only and plain.helpers_on(plain.mac) == ["H1", "H2"]


def test_the_dry_plan_of_an_extras_only_run_says_so_and_a_plain_one_does_not(tmp_path, capsys):
    assert runner.main([*map(str, base_args(tmp_path)), "--extras-only", "--extras", "open-question", "--dry"]) == 0
    assert "EXTRAS-ONLY" in capsys.readouterr().out
    assert runner.main([*map(str, base_args(tmp_path / "p")), "--dry"]) == 0
    assert "EXTRAS-ONLY" not in capsys.readouterr().out


def test_h5s_prompts_name_a_task_and_no_switch_while_h1_to_h4_never_hear_of_a_clash():
    first_prompt = (TOOLS / "prompts" / "H5-extras.md").read_text()
    assert "{{CLAIM}}" in first_prompt and "shift texts" in first_prompt.lower() and "--clash" not in first_prompt
    assert (TOOLS / "prompts" / "H5-extras-2.md").read_text().count("Reply \"done\"") == 1
    for name in ("H1-1", "H2-0", "H2-1", "H3-1", "H4-1"):
        text = (TOOLS / "prompts" / f"{name}.md").read_text().lower()
        assert not any(w in text for w in ("clash", "questions", "talk switch", "switch"))


def test_h5_claims_part_a_under_its_own_task_title(tmp_path, monkeypatch):
    r = extras_runner(tmp_path, monkeypatch, "--extras", "open-question")
    r.part_ids = {"A": "choice-a"}
    line = r.claim_line(r.mac, "H5", runner.EXTRA_PART, runner.EXTRA_TASK)
    assert "--choice choice-a \"Shift texts\"" in line and "gatekeeper.hooks claim" in line


def test_hook_words_reads_only_what_the_hooks_added_in_order(tmp_path):
    def wrap(obj, at):
        return json.dumps({"read_at": at, "line": json.dumps(obj)})
    out = {"hookSpecificOutput": {"additionalContext": "A change is current: version v2, ..."}}
    lines = [wrap({"type": "system", "subtype": "hook_response", "hook_name": "SessionStart:startup", "stdout": json.dumps(out)}, "t1"),
             wrap({"type": "system", "subtype": "hook_response", "hook_name": "Stop", "stdout": ""}, "t2"),
             wrap({"type": "assistant", "message": {}}, "t3")]
    path = tmp_path / "H5-1.jsonl"
    path.write_text("\n".join(lines) + "\n")
    assert runner.Runner.hook_words(path) == [{"at": "t1", "hook": "SessionStart:startup", "words": "A change is current: version v2, ..."}]
    assert runner.Runner.hook_words(tmp_path / "none.jsonl") == []


def test_the_open_question_result_names_the_first_thing_that_is_wrong(tmp_path, monkeypatch):
    r = extras_runner(tmp_path, monkeypatch, "--extras", "open-question")
    words = {"H5-1": "run the same command with --clash", "H5-2": 'This change settles the question "x"'}
    ok = {"raised": {"id": "r"}, "asked": {"version": "v"}, "picked": {"version": "p"}}
    other = {"read": True, "items": {"raised": {"found": True}, "pick": {"found": True}}, "refused_during": 0}
    r.helper_pids[("H5", 2)] = 1
    monkeypatch.setattr(r, "helper_info", lambda h, n: {"end_reason": "finished"})
    assert r.oq_problem(ok, words, other) is None
    assert r.oq_problem({**ok, "raised": None}, words, other) == "H5 raised no clash"
    assert r.oq_problem({**ok, "picked": None}, words, other) == "the question was not picked"
    assert "was not told how to raise" in r.oq_problem(ok, {**words, "H5-1": ""}, other)
    assert "did not hear the pick" in r.oq_problem(ok, {**words, "H5-2": ""}, other)
    assert "lacks the pick record" in r.oq_problem(ok, words, {**other, "items": {"pick": {"found": False}}})
    assert "refused 2 request" in r.oq_problem(ok, words, {**other, "refused_during": 2})
    assert "could not be read" in r.oq_problem(ok, words, {"read": False})


def test_the_ask_team_flow_is_a_seam_that_fails_cleanly_until_the_talk_box_is_on_main(tmp_path, monkeypatch):
    r = extras_runner(tmp_path, monkeypatch, "--extras", "ask-team")
    with pytest.raises(runner.ExtraFailed, match="not built yet"):
        r.flow_ask_team()
    r.extras_detail = {"notes": []}
    r.run_extra_flows()
    assert r.extras_results["ask-team"] == (False, "the ask-team flow is not built yet")


def test_extras_results_print_one_line_each(tmp_path, monkeypatch, capsys):
    r = extras_runner(tmp_path, monkeypatch, "--extras", "open-question,ask-team")
    r.extras_results = {"open-question": (True, "")}
    r.say_extras_results()
    out = capsys.readouterr().out
    assert "open-question: passed" in out and "ask-team: failed: it did not run" in out


# ---- the review's fixes ------------------------------------------------------------------------------------------------

def test_a_stuck_h5_turn_is_stopped_by_its_pid_where_the_flow_waits_and_never_waited_for_again(tmp_path, monkeypatch):
    r = extras_runner(tmp_path, monkeypatch, "--extras", "open-question")
    r.extras_detail = {"notes": []}
    r.helper_pids[("H5", 1)] = 4242
    stopped, alive = [], {"on": True}
    monkeypatch.setattr(r.mac, "kill", lambda pid, what: stopped.append((pid, what)) or alive.update(on=False) or True)
    monkeypatch.setattr(r, "helper_ended", lambda h, n: None if alive["on"] else {"ended_at": "x"})
    with pytest.raises(runner.ExtraFailed, match="still running"):
        r.oq_wait_helper(1, 0.01)
    assert stopped == [(4242, "helper.py")] and any("stopped by its process id" in n for n in r.extras_detail["notes"])
    r.wait_extras_helper()          # the turn is already stopped: no second wait, no second kill
    assert stopped == [(4242, "helper.py")]


def test_the_flows_own_reason_is_kept_and_oq_problem_is_used_only_when_the_flow_got_through(tmp_path, monkeypatch):
    r = extras_runner(tmp_path, monkeypatch, "--extras", "open-question")
    (r.run_dir / "extras" / "transcripts").mkdir(parents=True)
    r.extras_detail = {"notes": []}
    monkeypatch.setattr(r, "evidence", lambda *a, **k: type("R", (), {"stdout": "{}"})())
    r.oq = {"raised": {"id": "r"}, "asked": None, "picked": None, "other_before": None}
    r.extras_results["open-question"] = (False, "H5-1 was still running after 60 s")
    r.conclude_open_question()
    assert r.extras_results["open-question"] == (False, "H5-1 was still running after 60 s")
    del r.extras_results["open-question"]
    r.conclude_open_question()
    assert r.extras_results["open-question"] == (False, "no question was asked from H5's clash")


def test_an_error_that_is_not_a_plain_extra_failure_still_collects_and_concludes_but_ctrl_c_does_not(tmp_path, monkeypatch):
    for boom, collected in ((runner.MachineError("ssh gone"), True), (KeyboardInterrupt(), False)):
        r = extras_runner(tmp_path / str(collected), monkeypatch, "--extras", "open-question")
        r.run_dir.mkdir(parents=True)
        calls = []
        monkeypatch.setattr(r, "change_log_lines", lambda: 0)
        monkeypatch.setattr(r, "restart_for_extras", lambda on: None)
        monkeypatch.setattr(r, "start_extras_helper", lambda on: r.helper_pids.__setitem__(("H5", 1), 1))
        monkeypatch.setattr(r, "run_extra_flows", lambda: (_ for _ in ()).throw(boom))
        monkeypatch.setattr(r, "wait_extras_helper", lambda: calls.append("wait"))
        monkeypatch.setattr(r, "collect_extras", lambda: calls.append("collect") or (_ for _ in ()).throw(OSError("disk")))
        monkeypatch.setattr(r, "conclude_extras", lambda: calls.append("conclude"))
        if collected:
            r.run_extras()
            assert calls == ["wait", "collect", "conclude"]       # the collect error is only noted
            assert any("failed: disk" in n for n in r.extras_detail["notes"])
            assert r.extras_results["open-question"][0] is False and "ssh gone" in r.extras_results["open-question"][1]
        else:
            with pytest.raises(KeyboardInterrupt):
                r.run_extras()
            assert calls == []


def test_the_raise_is_read_only_once_it_is_linked_to_h5s_line():
    assert "MATCH (r:Raised)-[:RAISES]->(s:SaidBack)" in runner.Q_RAISED and "OPTIONAL MATCH (r)-[:RAISES]" not in runner.Q_RAISED


def test_hook_words_reads_output_when_a_hook_event_has_no_stdout(tmp_path):
    out = json.dumps({"hookSpecificOutput": {"additionalContext": "words"}})
    path = tmp_path / "t.jsonl"
    path.write_text(json.dumps({"read_at": "t", "line": json.dumps({"type": "system", "subtype": "hook_response", "hook_name": "h", "output": out})}) + "\n")
    assert runner.Runner.hook_words(path)[0]["words"] == "words"


def test_the_extras_only_dry_plan_describes_what_it_does_not_the_timeline(tmp_path, capsys):
    assert runner.main([*map(str, base_args(tmp_path)), "--extras-only", "--extras", "open-question", "--dry"]) == 0
    out = capsys.readouterr().out
    assert "change 1 and change 2 at once" in out and "H5 only" in out
    for gone in ("t0:", "H2's second prompt", "up to that moment only", "CARD: change 1", "H3, H4"):
        assert gone not in out, gone
