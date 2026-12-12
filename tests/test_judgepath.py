"""The judge's path (switch `judge_path`, docs/judge-path.md): `python -m gatekeeper.judgepath` makes a Clipboard
project from `templates/clipboard/` and plays the saved example into a team copy of its own, and the page server
answers `GET /api/judge` and `POST /api/judge/tour-seen` for that copy. HOME is a temporary folder in every test, so
nothing is made in `~/.local/share/relate-hackathon/`; no test starts `claude`."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from gatekeeper import assistant, desktop, githubkeys, judgepath, keys, pageserver, start, switches
from gatekeeper.invitecodes import Home
from test_talk_routes import Live

REPO = judgepath.REPO
ENV_KEYS = ("RELATE_SWITCHES_ON",)


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """One judge project made end to end in a temporary HOME: (home folder, answer)."""
    home = tmp_path_factory.mktemp("judge-home")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("HOME", str(home))
        mp.delenv("RELATE_SWITCHES_ON", raising=False)
        mp.setattr(judgepath, "claude_found", lambda: False)
        answer = judgepath.make(home / "All-Nighter Clipboard")
        listed = desktop.homes()
    return home, answer, listed


def test_the_switch_is_shipped_on():
    assert json.loads(switches.FILE.read_text(encoding="utf-8"))["judge_path"] is True


def test_the_default_folder_is_all_nighter_clipboard_in_the_home_folder(tmp_path):
    assert judgepath.default_folder(tmp_path) == tmp_path / "All-Nighter Clipboard"


def test_make_copies_the_template_makes_one_commit_and_plays_the_example(made):
    home, answer, _ = made
    assert answer["ok"] is True, answer
    project = home / "All-Nighter Clipboard"
    assert answer["project"] == str(project)
    for name in ("App.tsx", "clipboard.py", "README.md", "dist/index.html", "demo-tests/tests.toml"):
        assert (project / name).is_file(), name
    assert not (project / "node_modules").exists()
    log = subprocess.run(["git", "log", "--oneline"], cwd=project, capture_output=True, text=True, check=True).stdout
    assert len(log.strip().splitlines()) == 1
    assert subprocess.run(["git", "status", "--porcelain"], cwd=project, capture_output=True, text=True).stdout == ""
    copy = home / ".local" / "share" / "relate-hackathon" / answer["home"].rsplit("/", 1)[1] / "copy"
    assert answer["copy_dir"] == str(copy) and (copy / "copy.toml").is_file()
    assert not (copy.parent / judgepath.PLAYED).exists()
    assert answer["home"].rsplit("/", 1)[1].startswith("judge-All-Nighter-Clipboard-")
    state = json.loads((copy.parent / "start.json").read_text())
    assert state["judge"] is True and state["person"] == judgepath.PERSON == "judge" and state["project"] == str(project)
    assert json.loads((copy.parent / "judge.json").read_text())["tour_seen"] is False
    assert not list(copy.glob("keys/*.key"))   # a played copy holds no private key


def test_the_app_finds_it_as_a_judge_home_apart_from_starts_own(made):
    home, answer, listed = made
    assert [h["kind"] for h in listed] == ["judge"]
    assert listed[0]["copy_dir"] == answer["copy_dir"] and listed[0]["person"] == "judge" and listed[0]["port"] is None
    assert listed[0]["owned"] is False   # the viewer's copy: the app keeps starting it as before
    with pytest.MonkeyPatch.context() as mp:   # a later ./start in the same folder makes its own home, never this one
        mp.setenv("HOME", str(home))
        from gatekeeper.start import default_home
        assert default_home(home / "All-Nighter Clipboard").parent == judgepath.home_for(home / "All-Nighter Clipboard").parent
        assert default_home(home / "All-Nighter Clipboard") != judgepath.home_for(home / "All-Nighter Clipboard")


def test_claude_code_missing_is_a_note_with_its_one_step_not_a_stop(made):
    _, answer, _ = made
    assert answer["notes"] == [judgepath.item("no_claude")]
    assert "curl -fsSL https://claude.ai/install.sh | bash" in answer["notes"][0]["fix"]


def test_a_folder_that_exists_is_refused_in_plain_words(made):
    home, _, _ = made
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("HOME", str(home))
        again = judgepath.make(home / "All-Nighter Clipboard")
    assert again["ok"] is False
    lines = [p["line"] for p in again["problems"]]
    assert f"There is already something at {home / 'All-Nighter Clipboard'}." in lines
    assert all(p["fix"] for p in again["problems"])


@pytest.fixture
def fresh(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    monkeypatch.setattr(judgepath, "claude_found", lambda: True)
    return tmp_path


def test_no_git_stops_with_the_one_step_and_makes_nothing(fresh, monkeypatch):
    monkeypatch.setattr(judgepath, "git_works", lambda: False)
    answer = judgepath.make(fresh / "Clip")
    assert answer == {"ok": False, "problems": [judgepath.item("no_git")], "notes": []}
    assert "xcode-select --install" in answer["problems"][0]["fix"]
    assert not (fresh / "Clip").exists() and not (fresh / ".local").exists()


def test_a_folder_whose_parent_is_missing_or_not_a_full_path_is_refused(fresh):
    assert judgepath.check(fresh / "nowhere" / "Clip")["problems"] == [judgepath.item("no_parent", parent=fresh / "nowhere")]
    assert judgepath.check("relative/Clip")["problems"] == [judgepath.item("not_absolute")]


def test_a_failed_play_removes_what_was_made(fresh, monkeypatch):
    def broken(home):
        raise judgepath.JudgeError("play_failed")
    monkeypatch.setattr(judgepath, "play_example", broken)
    answer = judgepath.make(fresh / "Clip")
    assert answer["ok"] is False and answer["problems"] == [judgepath.item("play_failed", folder=fresh / "Clip")]
    assert not (fresh / "Clip").exists() and not judgepath.home_for(fresh / "Clip").exists()


def test_switched_off_it_makes_nothing(fresh, judge_path_off):
    answer = judgepath.make(fresh / "Clip")
    assert answer["problems"] == [judgepath.item("switched_off")]
    assert not (fresh / "Clip").exists()


def test_the_command_line_prints_one_json_answer_and_never_a_trace(fresh):
    env = {"HOME": str(fresh), "PYTHONPATH": str(REPO / "src"), "DO_NOT_TRACK": "1", "PATH": "/usr/bin:/bin"}
    out = subprocess.run([sys.executable, "-m", "gatekeeper.judgepath", "check", "relative"], capture_output=True, text=True, env=env, cwd=REPO)
    assert out.returncode == 0 and json.loads(out.stdout)["problems"] == [judgepath.item("not_absolute")]
    out = subprocess.run([sys.executable, "-m", "gatekeeper.judgepath", "default"], capture_output=True, text=True, env=env, cwd=REPO)
    assert json.loads(out.stdout) == {"folder": str(fresh / "All-Nighter Clipboard")}
    out = subprocess.run([sys.executable, "-m", "gatekeeper.judgepath"], capture_output=True, text=True, env=env, cwd=REPO)
    assert out.returncode == 2 and "Traceback" not in out.stderr


def test_every_line_and_fix_is_plain_and_marked_stand_in():
    text = " ".join(" ".join(pair) for pair in judgepath.WORDS.values())
    assert "Traceback" not in text
    source = (REPO / "src" / "gatekeeper" / "judgepath.py").read_text(encoding="utf-8")
    assert source.count("stand-in words (picks page)") >= len(judgepath.WORDS)


# ---- the page server ------------------------------------------------------------------------------------------------

def test_the_routes_are_listed():
    assert "/api/judge" in pageserver.ADDRESSES and "/api/judge/tour-seen" in pageserver.WRITE_ADDRESSES
    assert pageserver.APP_FILES["tour.js"] == "text/javascript"
    assert '<script src="/app/tour.js"></script>' in (pageserver.APP_DIR / "index.html").read_text(encoding="utf-8")


def test_on_a_judge_copy_the_page_reads_the_mark_and_marks_the_tour_seen_once(made, monkeypatch):
    _, answer, _ = made
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    page = Live(answer["copy_dir"], person=None)
    try:
        code, got = page.get("/api/judge")
        assert code == 200
        assert got == {"judge": True, "tour_seen": False, "mark": "From the example's story", "notes": [judgepath.item("no_claude")]}
        assert page.get("/app/tour.js")[0] == 200
        assert page.request("POST", "/api/judge/tour-seen", {})[:2] == (200, {"ok": True})
        assert page.get("/api/judge")[1]["tour_seen"] is True
    finally:
        page.stop()
        judgepath._judge_file(answer["copy_dir"]).write_text(json.dumps({"tour_seen": False, "notes": answer["notes"]}))


def test_the_judge_is_a_person_of_their_own_in_their_copy(made, monkeypatch):
    """Talk answers for `judge` as for anyone: the plain Claude Code line (never the developer line), the dock says who sees it,
    the laptop is the judge's own; and the copy holds no key and no slip for the judge."""
    from gatekeeper import talkchat
    _, answer, _ = made
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(assistant, "connected", lambda: False)   # no Claude Code, no key
    copy = Path(answer["copy_dir"])
    page = Live(copy, person=judgepath.PERSON)
    try:
        code, got = page.get("/api/talk/chat")
        assert code == 200 and got["person"] == "judge" and got["can_ask"] is False
        assert got["cannot_ask"] == talkchat.NO_KEY and got["cannot_ask"].startswith("Talk needs Claude Code on this laptop.")
        assert "--person" not in got["cannot_ask"] and got["team"]["who"] == "Judge sees this"
        assert page.get("/api/copies")[1]["laptop"] == "judge" and page.get("/api/copies")[1]["person"] == "judge"
        assert "owned" not in page.get("/api/copies")[1]   # a viewer copy is not the judge's own
    finally:
        page.stop()
    assert not list(copy.glob("keys/*")) and not list(copy.glob("slips/judge*"))   # nothing signs for the judge


def test_on_any_other_copy_there_is_no_judge_laptop_and_no_judge_in_who_sees_it(tmp_path):
    from test_talk_routes import played_until, AFTER_JONATHAN_BEFORE_MATTHEW
    copy = played_until(tmp_path / "x", AFTER_JONATHAN_BEFORE_MATTHEW)
    page = Live(copy, person="jonathan")
    try:
        assert "laptop" not in page.get("/api/copies")[1]
        assert "Judge" not in page.get("/api/talk/chat")[1]["team"]["who"]
    finally:
        page.stop()


def test_on_any_other_copy_it_says_not_a_judge_and_writes_nothing(tmp_path):
    from test_talk_routes import played_until, AFTER_JONATHAN_BEFORE_MATTHEW
    copy = played_until(tmp_path / "x", AFTER_JONATHAN_BEFORE_MATTHEW)
    page = Live(copy, person=None)
    try:
        assert page.get("/api/judge") == (200, {"judge": False})
        assert page.request("POST", "/api/judge/tour-seen", {})[0] == 404
        assert not (copy.parent / judgepath.JUDGE_FILE).exists()
    finally:
        page.stop()


def test_off_the_routes_answer_like_unknown_addresses(made, judge_path_off):
    _, answer, _ = made
    page = Live(answer["copy_dir"], person=None)
    try:
        got, want = page.request("GET", "/api/judge"), page.request("GET", "/api/nothing-here")
        assert got[0] == want[0] == 404 and got[2] == want[2]
        assert page.request("POST", "/api/judge/tour-seen", {})[0] == page.request("POST", "/api/nothing-here", {})[0]
        assert json.loads(judgepath._judge_file(answer["copy_dir"]).read_text())["tour_seen"] is False
    finally:
        page.stop()


# ---- the judge owns the copy (switch `app_setup`, `make --owner-key-stdin`) ----------------------------------------

def owner_line(private) -> str:
    from cryptography.hazmat.primitives import serialization
    pem = private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    return json.dumps({"owner_key_pem": pem.decode()}) + "\n"


def tree_text(*roots) -> str:
    """Every readable file under the folders, joined, for a search for a key that must not be there."""
    out = []
    for root in roots:
        for path in Path(root).rglob("*"):
            if path.is_file() and not path.is_symlink() and ".git" not in path.parts:
                try:
                    out.append(path.read_text(encoding="utf-8"))
                except (OSError, UnicodeDecodeError):
                    pass
    return "\n".join(out)


@pytest.fixture(scope="module")
def owned(tmp_path_factory):
    """One project made with the judge as owner (the app_setup switch on): (home folder, owner key, answer, the maker's seconds)."""
    import time
    home = tmp_path_factory.mktemp("owned-home")
    private, _ = keys.generate_keypair()
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("HOME", str(home))
        mp.setenv("RELATE_SWITCHES_ON", "app_setup")
        mp.setattr(judgepath, "claude_found", lambda: True)
        began = time.monotonic()
        answer = judgepath.make(home / "Mine", owner_key=private)
        took = time.monotonic() - began
        try:
            yield home, private, answer, took
        finally:
            if answer.get("ok"):
                judgepath.stop_team(Path(answer["home"]))


def test_the_judge_owns_the_copy_every_slip_is_signed_by_their_key(owned):
    home, private, answer, took = owned
    assert answer["ok"] is True and answer["owned"] is True, answer
    print(f"owned make took {took:.1f} s")
    copy = Path(answer["copy_dir"])
    judge_pub = private.public_key()
    assert keys.public_key_b64(keys.load_public_key(copy / "owner.pub")) == keys.public_key_b64(judge_pub)
    example_pub = keys.load_public_key(judgepath.EXAMPLE / "owner.pub")
    slips = sorted(p for p in (copy / "slips").iterdir() if p.name.endswith(".toml"))
    assert len(slips) >= 5
    for path in slips:
        sig = path.with_name(path.name + ".sig").read_text(encoding="utf-8").strip()
        assert keys.verify(judge_pub, path.read_bytes(), sig), path.name
        assert not keys.verify(example_pub, path.read_bytes(), sig), path.name


def test_the_story_is_in_the_copy_and_its_three_people_are_teammates(owned):
    _, _, answer, _ = owned
    copy = Path(answer["copy_dir"])
    names = {p.name.split(".v")[0] for p in (copy / "slips").iterdir() if p.name.endswith(".toml")}
    assert {"jonathan", "jonathan-helper", "matthew-helper", "emma-helper", "judge-laptop-helper"} <= names
    lines = [json.loads(l) for l in (copy / "changes.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    assert sum(1 for l in lines if l.get("kind") == "received") >= 200
    heads = {l["record"]["copy"] for l in lines if l.get("kind") == "received"}
    assert heads == {"jonathan", "matthew", "emma"}
    assert [p["person"] for p in desktop.people(str(copy))] == ["jonathan"]
    assert Path(copy / "copy.toml").read_text(encoding="utf-8").count('name = "judge-laptop"') == 1
    state = json.loads((copy.parent / "start.json").read_text())
    assert state["judge"] is True and state["owned"] is True and state["person"] == "judge" and state["copy"] == "judge-laptop"
    assert state["helper"] == "judge-laptop-helper" and "key" not in state


def test_the_judge_laptop_is_a_running_team_with_hooks_in_the_project(owned):
    home, _, answer, _ = owned
    h = Home(Path(answer["home"]))
    assert start.up_pid(h.copy) is not None
    assert (h.copy / "keys" / "judge-laptop-helper.key").is_file() and (h.copy / "slips").is_dir()
    project = home / "Mine"
    assert (project / ".claude" / "settings.json").is_file()
    log = subprocess.run(["git", "log", "--oneline"], cwd=project, capture_output=True, text=True, check=True).stdout
    assert len(log.strip().splitlines()) == 2
    assert subprocess.run(["git", "status", "--porcelain"], cwd=project, capture_output=True, text=True).stdout == ""


def test_the_owner_key_is_never_written_anywhere(owned):
    home, private, answer, _ = owned
    from cryptography.hazmat.primitives import serialization
    pem = private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    body = "".join(pem.splitlines()[1:-1])
    assert body not in tree_text(home).replace("\n", "")
    assert not list(home.rglob("owner.key"))


def test_the_page_says_it_is_owned_and_names_the_stories_copies(owned, monkeypatch):
    _, _, answer, _ = owned
    monkeypatch.setenv("RELATE_SWITCHES_ON", "app_setup")
    got = judgepath.page_state(answer["copy_dir"])
    assert got["owned"] is True and got["story"] == {"copies": ["jonathan", "matthew", "emma"], "people": ["jonathan", "matthew", "emma"]}
    assert got["mark"] == "From the example's story" and got["judge"] is True and got["tour_seen"] is False


def test_an_owned_copy_with_no_github_person_has_no_person_and_stays_a_viewer_to_talk(owned, monkeypatch):
    _, _, answer, _ = owned
    mine = [h for h in desktop.homes() if h["home"] == answer["home"]]
    assert judgepath.is_owned_copy(answer["copy_dir"]) and judgepath.owned_person(answer["copy_dir"]) is None
    assert [(h["owned"], h["person"]) for h in mine] == [(True, None)]
    page = Live(Path(answer["copy_dir"]), person=judgepath.PERSON)   # a page server told a person anyway: the viewer's one-person team
    try:
        assert page.get("/api/copies")[1]["laptop"] == "judge-laptop" and page.get("/api/copies")[1]["owned"] is True   # the page says how to confirm
        assert page.server.talk_chat._team_people() == ["judge"]
    finally:
        page.stop()


def test_the_saved_example_is_unchanged_by_the_maker_taking_a_key():
    import importlib.util
    spec = importlib.util.spec_from_file_location("make_example_check", judgepath.MAKE_EXAMPLE)
    maker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(maker)
    _, pub = maker.fixed_ed25519("owner")
    assert keys.public_key_b64(pub) == keys.public_key_b64(keys.load_public_key(judgepath.EXAMPLE / "owner.pub"))
    assert maker._fixed("owner") == maker._fixed("owner", "") != maker._fixed("owner", "x")


@pytest.mark.parametrize("line", ["", "not json\n", '{"owner_key_pem": 5}\n', '{"owner_key_pem": "nope"}\n', '{"other": 1}\n'])
def test_a_bad_owner_key_line_is_one_plain_problem_and_makes_nothing(fresh, monkeypatch, line):
    monkeypatch.setenv("RELATE_SWITCHES_ON", "app_setup")
    env = {"HOME": str(fresh), "PYTHONPATH": str(REPO / "src"), "DO_NOT_TRACK": "1", "PATH": "/usr/bin:/bin", "RELATE_SWITCHES_ON": "app_setup"}
    out = subprocess.run([sys.executable, "-m", "gatekeeper.judgepath", "make", str(fresh / "Clip"), "--owner-key-stdin"],
                         input=line, capture_output=True, text=True, env=env, cwd=REPO)
    answer = json.loads(out.stdout)
    assert out.returncode == 0 and answer["ok"] is False and len(answer["problems"]) == 1 and "Traceback" not in out.stderr
    assert "nope" not in out.stdout
    assert not (fresh / "Clip").exists() and not (fresh / ".local").exists()


def test_off_the_flag_is_not_accepted_and_a_key_makes_the_viewer_as_before(fresh, monkeypatch, tmp_path):
    off = tmp_path / "switches-off.json"   # the switch file itself has app_setup on, so this test brings its own file with it off
    off.write_text(json.dumps({"judge_path": True, "app_setup": False}), encoding="utf-8")
    monkeypatch.setattr(switches, "FILE", off)
    env = {"HOME": str(fresh), "PYTHONPATH": str(REPO / "src"), "DO_NOT_TRACK": "1", "PATH": "/usr/bin:/bin"}
    runner = ("import runpy, sys; from pathlib import Path; from gatekeeper import switches; switches.FILE = Path(sys.argv[1]); "
              "sys.argv = ['judgepath'] + sys.argv[2:]; runpy.run_module('gatekeeper.judgepath', run_name='__main__')")
    out = subprocess.run([sys.executable, "-c", runner, str(off), "make", str(fresh / "Clip"), "--owner-key-stdin"],
                         input="{}\n", capture_output=True, text=True, env=env, cwd=REPO)
    assert out.returncode == 2 and not (fresh / "Clip").exists()
    private, _ = keys.generate_keypair()
    answer = judgepath.make(fresh / "Clip", owner_key=private)   # switch off: the key is not used
    assert answer["ok"] is True and "owned" not in answer
    copy = Path(answer["copy_dir"])
    assert keys.public_key_b64(keys.load_public_key(copy / "owner.pub")) != keys.public_key_b64(private.public_key())
    assert "judge-laptop" not in (copy / "copy.toml").read_text(encoding="utf-8")
    assert json.loads((copy.parent / "judge.json").read_text()).get("owned") is None
    assert judgepath.page_state(copy) == {"judge": True, "tour_seen": False, "mark": "From the example's story", "notes": []}


def test_with_github_the_judge_person_is_the_apps_key(tmp_path, monkeypatch):
    from test_githubkeys import iso, new_ssh_key
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("RELATE_SWITCHES_ON", "app_setup")
    monkeypatch.setattr(judgepath, "claude_found", lambda: True)
    _, text = new_ssh_key()
    found = githubkeys.RelateKey(1, text, "All-Nighter", iso(2), githubkeys.key_fingerprint(text))
    monkeypatch.setattr(githubkeys, "read_user", lambda login: githubkeys.GitHubUser("Octo", "123"))
    monkeypatch.setattr(githubkeys, "read_relate_keys", lambda login: [found])
    private, _ = keys.generate_keypair()
    answer = judgepath.make(tmp_path / "Gh", owner_key=private, github="octo")
    try:
        assert answer["ok"] is True, answer
        who = {p["person"]: p for p in desktop.people(answer["copy_dir"])}
        assert who["judge"]["form"] == "github" and who["judge"]["github"] == "Octo" and who["judge"]["github_key"] == text
        assert json.loads((Path(answer["home"]) / "judge.json").read_text())["github"] == "octo"
        # the app asks `homes`: an owned copy with a GitHub person slip runs as that person
        mine = [h for h in desktop.homes() if h["home"] == answer["home"]]
        assert [(h["kind"], h["owned"], h["person"]) for h in mine] == [("judge", True, "judge")]
        assert judgepath.owned_person(answer["copy_dir"]) == "judge" and judgepath.is_owned_copy(answer["copy_dir"])
        # the page server as the real judge: the laptop is the real laptop copy, Talk lists the copy's own people and lets the owner ask
        page = Live(Path(answer["copy_dir"]), person=judgepath.PERSON)
        try:
            assert page.get("/api/copies")[1]["laptop"] == "judge-laptop"
            people = page.server.talk_chat._team_people()
            assert "judge" in people and people != ["judge"]
            monkeypatch.setattr(assistant, "connected", lambda: True)
            assert page.get("/api/talk/chat")[1]["can_ask"] is True
        finally:
            page.stop()
    finally:
        if answer.get("ok"):
            judgepath.stop_team(Path(answer["home"]))


def test_a_github_failure_is_one_plain_problem_and_removes_everything(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("RELATE_SWITCHES_ON", "app_setup")
    monkeypatch.setattr(judgepath, "claude_found", lambda: True)
    monkeypatch.setattr(githubkeys, "read_user", lambda login: githubkeys.GitHubUser("Octo", "123"))
    monkeypatch.setattr(githubkeys, "read_relate_keys", lambda login: [])
    private, _ = keys.generate_keypair()
    answer = judgepath.make(tmp_path / "Gh", owner_key=private, github="octo")
    assert answer["ok"] is False and len(answer["problems"]) == 1 and "octo" in answer["problems"][0]["line"]
    assert not (tmp_path / "Gh").exists() and not judgepath.home_for(tmp_path / "Gh").exists()


def test_the_owned_make_keeps_stdout_for_its_one_json_answer(tmp_path):
    """Hooks that print a warning (as a global ignore of .claude/ makes them) must not put it on stdout."""
    import textwrap
    runner = tmp_path / "run.py"
    runner.write_text(textwrap.dedent(f"""
        import io, json, sys
        from gatekeeper import judgepath, start
        start.start_up = lambda *a, **k: 4242424
        def hooks(*a, **k):
            start.say("warning: git ignores .claude/settings.json here")
            print("and a second line", flush=True)
            return []
        start.install_hooks = hooks
        judgepath.claude_found = lambda: True
        sys.exit(judgepath.main(["make", sys.argv[1], "--owner-key-stdin"]))
    """))
    private, _ = keys.generate_keypair()
    env = {"HOME": str(tmp_path), "PYTHONPATH": str(REPO / "src"), "DO_NOT_TRACK": "1", "PATH": "/usr/bin:/bin",
           "RELATE_SWITCHES_ON": "app_setup"}
    out = subprocess.run([sys.executable, str(runner), str(tmp_path / "Clip")], input=owner_line(private),
                         capture_output=True, text=True, env=env, cwd=REPO)
    answer = json.loads(out.stdout)   # the whole stdout is one JSON value
    assert out.returncode == 0 and answer["ok"] is True and len(out.stdout.splitlines()) == 1
    assert "git ignores" in out.stderr
