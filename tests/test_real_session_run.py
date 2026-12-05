"""The real-session runner (tools/real-session/run.py, machines.py): its refusals, its dry run, the words it
signs against PROTOCOL.md, the ssh machine's command lines, and one whole run with stand-in helpers.

The whole run (`test_whole_run_*`) is marked `realtime`, so no run of `-m quick` and no plain `pytest` run
includes it; run it with `.venv/bin/python -m pytest -m realtime tests/test_real_session_run.py` (it takes a
few minutes: it makes two copies, a bridge, four stand-in helpers and two signed changes). No model is called:
the helpers are `tools/real-session/standin_claude.py`. Every process the run starts is stopped by its process id."""

import importlib.util
import json
import os
import subprocess
import sys
import time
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
                  runner.C1_PRODUCT, runner.C2_REASON, runner.C2_A_DESC, *(runner.PARTS[k][1] for k in "ABCD")):
        assert words in text
    assert text.count("CARD:") == 3 and "Save the session" in text and "score.py" in text
    assert ("start --key" in text) == (signer == "person")


def test_dry_notes_the_time_scale(tmp_path):
    out = run_py(*base_args(tmp_path), "--dry", "--time-scale", "0.5")
    assert out.returncode == 0 and "multiplied by 0.5" in out.stdout


# ---- the words, and the machines -----------------------------------------------------------------------------

def test_the_words_are_the_protocols_word_for_word():
    for words in (runner.IDEA_TITLE, runner.V1_SENTENCE, runner.V1_PRODUCT, runner.C1_SENTENCE, runner.C1_REASON,
                  runner.C1_DROP_REASON, runner.C1_PRODUCT, runner.C2_REASON, runner.C2_A_DESC,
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
    for bad in ("local:rel", "ssh:host:/x", "ssh:me@host:rel", "nope"):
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
    assert "missing" not in score_text.lower().replace("nothing missing", ""), score_text[-3000:]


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
    filled = (rd / "prompts" / "H3-1.md").read_text()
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
    after_hearing = [e for e in c_writes if t(e["t"]) > t(heard[0]["at"])]
    assert not after_hearing, after_hearing
    assert t(heard[0]["at"]) - offset > t(c1)


@pytest.mark.realtime
def test_whole_run_saved_session_has_no_private_key(whole_run):
    saved = whole_run["saved"]
    assert (saved / "session.toml").exists()
    assert not [p for p in saved.rglob("*") if p.suffix == ".key"]
