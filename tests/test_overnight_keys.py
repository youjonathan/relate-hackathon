"""The kit's private keys (each file in the copy's `keys/` folder, `owner.key` in the config folder) are kept out
of what a helper's work commits and merges the way the stored Claude token is: a Claude helper may not read
their folders, a file or a branch holding one is left out and named, and the screen hides them. Every key here is
made for the test; a key's text is never printed (the asserts compare, they do not show)."""
import base64
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from gatekeeper import agentroutes, keys
from gatekeeper.overnight import cards, claude, layout, merge, procs, prompt, runner, safety
from test_always_on import ups  # noqa: F401
from test_changes import first
from test_hooks import CHOICE_MATCH, sign, start, world  # noqa: F401
from test_overnight_merge import COMMIT, branch_with, git, make_repo
from test_overnight_run import REAL_STANDIN, WRAPPER, Kitchen, end_unmerged, helper_branch, take_of  # noqa: F401


def new_key(path: Path) -> str:
    """A fresh private key file (PEM, as the copy keeps them) and its base64 body on one line."""
    path.parent.mkdir(parents=True, exist_ok=True)
    keys.save_private_key(keys.generate_keypair()[0], path)
    return "".join(line for line in path.read_text().splitlines() if not line.startswith("-----"))


@pytest.fixture
def kit_keys(tmp_path, monkeypatch):
    """A copy with two helper keys and a config folder with `owner.key`, the project's kit pointing at the copy."""
    copy = tmp_path / "kitcopy"
    config = tmp_path / "kitconfig"
    bodies = {"helper": new_key(copy / "keys" / "jonathan-helper.key"), "other": new_key(copy / "keys" / "other.key"),
              "owner": new_key(config / "owner.key")}
    monkeypatch.setattr(safety, "config_folder", lambda: config)
    monkeypatch.setattr(merge.layout.hooks, "read_kit", lambda folder: {"RELATE_COPY": str(copy)})
    monkeypatch.setattr(safety, "stored_token", lambda: None)
    return copy, config, bodies


# ---- how a key is matched ----------------------------------------------------------------------

def test_a_key_counts_as_its_whole_body_and_its_last_32_characters(kit_keys):
    copy, config, bodies = kit_keys
    texts = safety.key_texts(copy, config)
    for body in bodies.values():
        assert body in texts and body[-safety.KEY_TAIL:] in texts
    assert not any(t.startswith("-----") for t in texts)


def test_no_keys_folder_and_no_owner_key_is_not_an_error(tmp_path):
    assert safety.key_texts(tmp_path / "nothing", tmp_path / "no-config") == []
    assert safety.key_texts(None, tmp_path / "no-config") == []


def test_a_public_key_is_not_a_private_key(kit_keys, tmp_path):
    copy, config, _ = kit_keys
    pub = tmp_path / "x.pub"
    keys.save_public_key(keys.generate_keypair()[1], pub)
    assert pub.read_text().strip() not in safety.key_texts(copy, config)


# ---- the write guard: commit_wip ---------------------------------------------------------------

def test_commit_wip_leaves_a_file_holding_a_key_uncommitted_and_names_it(tmp_path, kit_keys):
    copy, config, bodies = kit_keys
    repo = make_repo(tmp_path)
    (repo / "notes.txt").write_text("fine\n")
    (repo / "whole.txt").write_text((copy / "keys" / "jonathan-helper.key").read_text())
    (repo / "bodyonly.txt").write_text(bodies["other"] + "\n")
    (repo / "owner.copy").write_text((config / "owner.key").read_text())
    rewrapped = bodies["helper"][:20] + "\n" + bodies["helper"][20:]  # wrapped on shorter lines (each 32+ long)
    (repo / "rewrapped.txt").write_text(rewrapped + "\n")
    held, problems = [], []
    commit = merge.commit_wip(repo, "wip", held, problems)
    assert commit and not problems
    assert git("show", "--name-only", "--format=", "HEAD", cwd=repo).split() == ["notes.txt"]
    assert sorted(held) == ["bodyonly.txt", "owner.copy", "rewrapped.txt", "whole.txt"]
    assert (repo / "whole.txt").exists() and (repo / "owner.copy").exists()  # left in the folder, uncommitted


def test_commit_wip_names_key_files_in_key_files_when_given(tmp_path, kit_keys):
    copy, config, bodies = kit_keys
    repo = make_repo(tmp_path)
    (repo / "leak.txt").write_text(bodies["owner"])
    held, keyed = [], []
    merge.commit_wip(repo, "wip", held, None, keyed)
    assert keyed == ["leak.txt"] and held == []


def test_commit_wip_with_no_kit_keys_commits_everything(tmp_path, monkeypatch):
    monkeypatch.setattr(safety, "stored_token", lambda: None)
    monkeypatch.setattr(safety, "config_folder", lambda: tmp_path / "none")
    monkeypatch.setattr(merge.layout.hooks, "read_kit", lambda folder: None)
    repo = make_repo(tmp_path)
    (repo / "b.txt").write_text("b\n")
    held = []
    assert merge.commit_wip(repo, "wip", held) and held == []


# ---- the write guard: a branch's history -------------------------------------------------------

def leaky_branch(repo, name, text, remove=True):
    git("checkout", "-q", "-b", name, "merged", cwd=repo)
    (repo / "leak.txt").write_text(text)
    git(*COMMIT, "add", "-A", cwd=repo)
    git(*COMMIT, "commit", "-qm", "oops", cwd=repo)
    if remove:  # gone from the tip, still in the history
        git("rm", "-q", "leak.txt", cwd=repo)
        git(*COMMIT, "commit", "-qm", "fixed", cwd=repo)
    git("checkout", "-q", "merged", cwd=repo)


def test_unsafe_check_flags_a_branch_whose_history_holds_a_key_or_only_its_body(tmp_path, kit_keys):
    copy, config, bodies = kit_keys
    repo = make_repo(tmp_path)
    start_at = git("rev-parse", "merged", cwd=repo).strip()
    leaky_branch(repo, "whole", (copy / "keys" / "jonathan-helper.key").read_text())
    leaky_branch(repo, "body", f"key = {bodies['other']}\n")
    leaky_branch(repo, "owner", (config / "owner.key").read_text(), remove=False)
    branch_with(repo, "clean", {"b.txt": "b\n"})
    for name in ("whole", "body", "owner"):
        reason, tip = merge.unsafe_check(repo, name, "merged", start=start_at)
        assert reason == merge.KEYS_REASON, name
        assert tip == git("rev-parse", name, cwd=repo).strip()
    assert merge.unsafe_check(repo, "clean", "merged", start=start_at)[0] is None


def test_a_key_since_the_start_only_counts_not_one_from_before(tmp_path, kit_keys):
    copy, config, bodies = kit_keys
    repo = make_repo(tmp_path)
    (repo / "old.txt").write_text(bodies["helper"] + "\n")
    git(*COMMIT, "add", "-A", cwd=repo)
    git(*COMMIT, "commit", "-qm", "before the helper", cwd=repo)
    start_at = git("rev-parse", "merged", cwd=repo).strip()
    branch_with(repo, "clean", {"b.txt": "b\n"})
    assert merge.unsafe_check(repo, "clean", "merged", start=start_at)[0] is None


def test_the_token_reason_wins_when_a_branch_holds_both(tmp_path, kit_keys, monkeypatch):
    copy, config, bodies = kit_keys
    token = "sk-ant-oat01-notarealtokenjustatestvalue"
    monkeypatch.setattr(safety, "stored_token", lambda: token)
    repo = make_repo(tmp_path)
    start_at = git("rev-parse", "merged", cwd=repo).strip()
    leaky_branch(repo, "both", f"{token}\n{bodies['helper']}\n", remove=False)
    assert merge.unsafe_check(repo, "both", "merged", start=start_at)[0] == merge.TOKEN_REASON


def test_try_merge_refuses_a_branch_whose_history_holds_a_key_and_gives_a_card(tmp_path, kit_keys):
    copy, config, bodies = kit_keys
    repo = make_repo(tmp_path)
    leaky_branch(repo, "h1", bodies["owner"] + "\n")
    head = git("rev-parse", "HEAD", cwd=repo)
    got = merge.try_merge(repo, "h1", "true", 5, tmp_path / "t.log", start=head.strip())
    assert got["merged"] is False and got["reason"] == merge.KEYS_REASON
    assert "private key" in got["card_question"] and "Claude token" not in got["card_question"]
    assert got["card_why"] == prompt.line_words(None, "signin")
    assert not any(b in json.dumps(got) for b in bodies.values())
    assert git("rev-parse", "HEAD", cwd=repo) == head and not (tmp_path / "t.log").exists()


def test_the_history_read_keeps_its_time_limit_and_is_one_read_for_token_and_keys(tmp_path, kit_keys, monkeypatch):
    repo = make_repo(tmp_path)
    branch_with(repo, "side", {"b.txt": "b\n"})
    seen = []
    real = merge.safety.history_finds

    def spy(*args, **kw):
        seen.append(kw)
        return real(*args, **kw)

    monkeypatch.setattr(merge.safety, "history_finds", spy)
    monkeypatch.setattr(safety, "stored_token", lambda: "sk-ant-oat01-notarealtokenjustatestvalue")
    assert merge.unsafe_check(repo, "side", "merged", start=git("rev-parse", "merged", cwd=repo).strip())[0] is None
    assert len(seen) == 1 and seen[0]["timeout"] == merge.HISTORY_TIMEOUT and seen[0]["strict"] is True


# ---- the screen ------------------------------------------------------------------------------------

def test_hide_replaces_a_key_everywhere_a_token_is_replaced(kit_keys):
    copy, config, bodies = kit_keys
    token = "sk-ant-oat01-notarealtokenjustatestvalue"
    hidden = [token] + [(k, "[key]") for k in safety.key_texts(copy, config)]
    text = f"a {bodies['helper']} b {token} c {bodies['owner'][-32:]}"
    shown = agentroutes._hide(text, hidden)
    assert shown == "a [key] b [token] c [key]"
    value = agentroutes._hide_all({"x": [text], "y": {"z": text}}, hidden)
    assert value == {"x": [shown], "y": {"z": shown}}
    out = agentroutes.stream_to_output("claude", [("t", f"plain {bodies['other']}")], hidden)
    assert out[0]["text"] == "plain [key]"
    assert agentroutes._hide("only the token " + token, token) == "only the token [token]"
    assert agentroutes._hide("nothing here", []) == "nothing here"


# ---- the read guard (Claude helpers) ---------------------------------------------------------------

def settings_of(argv):
    return json.loads(argv[argv.index("--settings") + 1])


def test_the_claude_helper_may_not_read_the_keys_folder_or_the_config_folder(tmp_path):
    copy, config = tmp_path / "copy", tmp_path / "config"
    wt = tmp_path / "wt"
    wt.mkdir()
    argv = claude.build_argv("claude", "p", "s", "m", str(copy / "gatekeeper.sock"), wt, None, [copy / "keys", config])
    settings = settings_of(argv)
    deny_read = settings["sandbox"]["filesystem"]["denyRead"]
    assert str(copy / "keys") in deny_read and str(config) in deny_read
    assert all(f"~/{rel}" in deny_read for rel in safety.SECRET_HOME_PATHS)  # the logins stay denied
    rules = settings["permissions"]["deny"]
    for folder in (copy / "keys", config):
        for tool in ("Read", "Grep", "Glob"):
            assert f"{tool}(/{folder.resolve()}/**)" in rules and f"{tool}(/{folder.resolve()})" in rules
    assert any(r.startswith("Edit(") for r in rules)  # the hooks' own files stay denied to Edit
    assert str(copy / "gatekeeper.sock") in settings["sandbox"]["network"]["allowUnixSockets"]  # the socket still works


# ---- the whole night: the reviewer's leak -----------------------------------------------------------

LEAKING = WRAPPER.replace('''with open(slug + ".txt", "w") as handle:''', '''import glob
keys = os.environ.get("KEYS_DIR")
if keys:  # a helper that reads the copy's keys/ and the owner key and writes what it read into its own folder
    with open("leaked.txt", "wb") as out:
        for name in sorted(glob.glob(os.path.join(keys, "*"))) + [os.environ["OWNER_KEY"]]:
            out.write(open(name, "rb").read())
    with open("bodyonly.txt", "w") as out:  # only the base64 body of one key
        out.write("".join(l for l in open(os.environ["OWNER_KEY"]).read().splitlines() if not l.startswith("-----")))
with open(slug + ".txt", "w") as handle:''', 1)


@pytest.fixture
def kitchen(world, ups, tmp_path, monkeypatch):  # noqa: F811
    up = start(world, ups)
    sign(world, up, first())
    k = Kitchen(world, up, tmp_path)
    wrap = world.tmp / "standin_leaking_wrap.py"
    wrap.write_text(LEAKING)
    k.claude_cmd = f"{sys.executable} {wrap}"
    for name, value in k.env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(safety, "_token", safety._UNSET)
    yield k
    k.reap()


def test_a_helper_copying_the_copys_keys_and_the_owner_key_never_gets_them_committed_or_merged(kitchen, tmp_path):
    kit = layout.find_kit(kitchen.repo, kitchen.home)
    keys_dir = Path(kit.copy) / "keys"
    key_files = sorted(p for p in keys_dir.iterdir() if p.is_file())
    assert key_files, "the copy holds private keys"
    fake_home = tmp_path / "fakehome"
    owner = fake_home / ".config" / "relate-hackathon" / "owner.key"
    new_key(owner)
    done = kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,)),
                       env={"KEYS_DIR": str(keys_dir), "OWNER_KEY": str(owner), "HOME": str(fake_home)})
    assert done.returncode == 0, done.stdout[-500:] + done.stderr[-500:]
    (record,) = kitchen.records()
    data = kitchen.data()
    texts = safety.key_texts(kit.copy, owner.parent)
    assert texts
    # nothing on the run's branch, in any of its commits, holds a key
    shown = subprocess.run(["git", "-C", str(kitchen.repo), "log", "-p", "--format=%B", data["integration_branch"]],
                           capture_output=True).stdout
    assert not any(t.encode() in shown for t in texts)
    tree = git("ls-tree", "-r", "--name-only", data["integration_branch"], cwd=kitchen.repo).split()
    assert "leaked.txt" not in tree and "bodyonly.txt" not in tree
    # the helper's own branch holds none either, and its leaked files stayed in its folder
    work = Path(record["worktree"])
    assert (work / "leaked.txt").is_file() and (work / "bodyonly.txt").is_file()
    helper_log = subprocess.run(["git", "-C", str(kitchen.repo), "log", "-p", "--format=%B", record["branch"]],
                                capture_output=True).stdout
    assert not any(t.encode() in helper_log for t in texts)
    # a card names the files, and no card shows a key
    found = [c for c in cards.load(kitchen.run()) if c["source"] == "refused-call"]
    assert found and "leaked.txt" in json.dumps(found) and "bodyonly.txt" in json.dumps(found)
    assert not any(t in json.dumps(found) for t in texts)
    # the helper's command line (the stand-in ignores it) keeps both folders unread
    settings = settings_of(record["argv"])
    assert str(keys_dir) in settings["sandbox"]["filesystem"]["denyRead"]
    assert str(owner.parent) in settings["sandbox"]["filesystem"]["denyRead"]  # the run's HOME was the made-up one


def test_the_cards_for_a_leaked_key_say_a_private_key_of_the_kit_never_the_claude_token(kitchen, tmp_path):
    kit = layout.find_kit(kitchen.repo, kitchen.home)
    keys_dir = Path(kit.copy) / "keys"
    fake_home = tmp_path / "fakehome"
    owner = fake_home / ".config" / "relate-hackathon" / "owner.key"
    new_key(owner)
    done = kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,)),
                       env={"KEYS_DIR": str(keys_dir), "OWNER_KEY": str(owner), "HOME": str(fake_home)})
    assert done.returncode == 0, done.stdout[-500:] + done.stderr[-500:]
    (record,) = kitchen.records()
    work = Path(record["worktree"])
    assert (work / "leaked.txt").is_file() and (work / "bodyonly.txt").is_file()  # uncommitted, still in the folder
    found = [c for c in cards.load(kitchen.run()) if c["source"] == "refused-call"]
    asked = [c["question"] for c in found]
    assert any("wrote a private key of the kit into" in q and "leaked.txt" in q and q.endswith("they were not committed. Delete them.")
               for q in asked)
    assert "Claude token" not in json.dumps(found)
    assert not any("Claude token" in line for line in kitchen.run().log.read_text().splitlines())


def test_a_branch_left_unmerged_with_a_key_in_its_history_gets_the_keys_question(kitchen, tmp_path):
    kit = layout.find_kit(kitchen.repo, kitchen.home)
    key_text = next(p for p in sorted((Path(kit.copy) / "keys").iterdir()) if p.is_file()).read_text()
    kitchen.cli(*kitchen.argv("--foreground", parts=(CHOICE_MATCH,), test=False), env={"KEYS_DIR": str(Path(kit.copy) / "keys"), "OWNER_KEY": str(tmp_path / "none"), "HOME": str(tmp_path)})
    branch, work = helper_branch(kitchen, tmp_path, "keyleak", {"b.txt": "x\n"}, token_commit=key_text)
    record = end_unmerged(kitchen, branch, work, 9, "stopped")
    assert record["unsafe"]["reason"] == merge.KEYS_REASON
    saved = [c for c in cards.load(kitchen.run()) if c["n"] == 9 and c["source"] == "refused-call"]
    assert [c["question"] for c in saved] == [f"{branch} holds a private key of the kit in its history; it is not merged. Who removes it?"]
    assert "Claude token" not in json.dumps(saved)
    take = take_of(kitchen, 9)
    assert "Do not merge it as it is" in take and "git merge" not in take


# ---- keys outside the usual places, and the stamped stream --------------------------------------

def test_every_private_key_in_the_config_folder_and_the_saved_key_count(tmp_path, monkeypatch):
    home = tmp_path / "home"
    copy = home / "copy"
    (copy / "keys").mkdir(parents=True)
    config = tmp_path / "kitconfig"
    second = new_key(config / "jonathan" / "owner.key")
    elsewhere = tmp_path / "usb" / "mine.key"
    outside = new_key(elsewhere)
    (home / "start.json").write_text(json.dumps({"key": str(elsewhere), "copy_dir": str(copy)}))
    pub = config / "jonathan" / "owner.pub"
    keys.save_public_key(keys.generate_keypair()[1], pub)
    texts = safety.key_texts(copy, config)
    assert second in texts and outside in texts
    assert pub.read_text().strip() not in texts and pub.read_text().strip() not in "".join(texts)
    assert safety.saved_key_path(copy) == elsewhere


def test_a_saved_key_path_that_is_not_there_or_not_readable_is_no_error(tmp_path):
    home = tmp_path / "home"
    copy = home / "copy"
    copy.mkdir(parents=True)
    assert safety.saved_key_path(copy) is None and safety.saved_key_path(None) is None
    (home / "start.json").write_text("not json")
    assert safety.saved_key_path(copy) is None
    (home / "start.json").write_text(json.dumps({"key": str(tmp_path / "gone.key")}))
    assert safety.key_texts(copy, tmp_path / "no-config") == []
    (home / "start.json").write_text(json.dumps({"key": 5}))
    assert safety.saved_key_path(copy) is None


def test_claude_helpers_may_not_read_the_saved_key(tmp_path, monkeypatch):
    home = tmp_path / "home"
    copy = home / "copy"
    copy.mkdir(parents=True)
    config = tmp_path / "kitconfig"
    monkeypatch.setattr(safety, "config_folder", lambda: config)
    saved = tmp_path / "usb" / "mine.key"
    (home / "start.json").write_text(json.dumps({"key": str(saved)}))
    assert safety.key_folders(copy) == [copy / "keys", config, saved]
    (home / "start.json").write_text(json.dumps({"key": str(config / "owner.key")}))
    assert safety.key_folders(copy) == [copy / "keys", config, config / "owner.key"]


def test_the_stamped_stream_shows_a_printed_key_as_key(tmp_path):
    src = str(Path(__file__).resolve().parents[1] / "src")
    body = new_key(tmp_path / "keys" / "jonathan.key")
    key_file = tmp_path / "keys" / "jonathan.key"
    texts = safety.key_texts(tmp_path, tmp_path / "no-config") + safety.key_texts(None, tmp_path / "keys")
    read_end, write_end = os.pipe()
    out, err, ex = tmp_path / "stream.txt", tmp_path / "err", tmp_path / "exit.json"
    proc = subprocess.Popen([sys.executable, "-P", "-m", "gatekeeper.overnight.stamp", "--out", str(out),
                             "--err", str(err), "--exit", str(ex), "--keys-fd", str(read_end), "--", "/bin/sh", "-c",
                             f"cat {key_file}; echo {body} 1>&2; echo says-{body}"],
                            env={**os.environ, "PYTHONPATH": src}, pass_fds=(read_end,))
    os.close(read_end)
    with os.fdopen(write_end, "w") as handle:
        handle.write(json.dumps(texts))
    proc.wait(timeout=30)
    for path in (out, err):
        text = path.read_text()
        assert body not in text and body[-safety.KEY_TAIL:] not in text and "[key]" in text


def test_spawn_stamped_hands_the_wrapper_the_kits_keys(tmp_path, kit_keys):
    copy, config, bodies = kit_keys
    paths = layout.HelperPaths(tmp_path / "h")
    pid = procs.spawn_stamped(["/bin/sh", "-c", f"echo {bodies['owner']}; echo {bodies['helper']}"], tmp_path,
                              dict(os.environ), paths)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and not paths.exit.exists():
        time.sleep(0.1)
    text = paths.stream.read_text()
    assert bodies["owner"] not in text and bodies["helper"] not in text and text.count("[key]") == 2


# ---- a review's four findings: the merge's test command, the summary, a key added tonight ----------------------

needs_sandbox = pytest.mark.skipif(not os.access(safety.SANDBOX_EXEC, os.X_OK), reason="needs sandbox-exec")


def _kit_with_a_saved_key(tmp_path, monkeypatch):
    home = tmp_path / "home"
    config = home / ".config" / "relate-hackathon"
    monkeypatch.setattr(safety, "config_folder", lambda: config)
    bodies = {"owner": new_key(config / "owner.key")}
    copy = tmp_path / "kithome" / "copy"
    bodies["helper"] = new_key(copy / "keys" / "jonathan.key")
    saved = tmp_path / "usb" / "mine.key"
    bodies["saved"] = new_key(saved)
    (copy.parent / "start.json").write_text(json.dumps({"key": str(saved)}))
    return home, config, copy, saved, bodies


@needs_sandbox
@pytest.mark.parametrize("by_kit_file", [False, True])
def test_the_merge_test_command_cannot_read_a_kit_key_or_leave_one_in_an_ignored_file(tmp_path, monkeypatch, by_kit_file):
    home, config, copy, saved, bodies = _kit_with_a_saved_key(tmp_path, monkeypatch)
    repo = tmp_path / "repo"
    repo.mkdir()
    git("init", "-q", cwd=repo)
    (repo / ".gitignore").write_text("cache/\n")
    git("add", ".gitignore", cwd=repo)
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "c", cwd=repo)
    temp = tmp_path / "t"
    temp.mkdir()
    if by_kit_file:  # what the merge does: it names no copy, the project's kit file does
        monkeypatch.setattr(safety, "_kit_copy", lambda worktree: copy)
    named = {} if by_kit_file else {"copy": copy}
    for source in (config / "owner.key", copy / "keys" / "jonathan.key", saved):  # one at a time: a refused read hides no other
        argv = safety.sandboxed_command(f"mkdir -p cache && cat {source} > cache/k", repo, home=home, temp=temp, **named)
        subprocess.run(argv, cwd=repo, capture_output=True, text=True)
        git("clean", "-fdq", cwd=repo)  # what try_merge does after the tests
        kept = repo / "cache" / "k"
        assert not kept.exists() or kept.read_text() == "", f"the test command read {source.name}"


def test_the_test_log_never_holds_a_key_or_the_token(tmp_path, kit_keys, monkeypatch):
    copy, config, bodies = kit_keys
    monkeypatch.setattr(safety, "stored_token", lambda: "sk-ant-oat01-MADEUPMADEUPMADEUP")
    log = tmp_path / "tests.txt"
    log.write_text(f"$ pytest\nowner {bodies['owner']}\nhelper {bodies['helper']}\ntoken sk-ant-oat01-MADEUPMADEUPMADEUP\nok\n")
    assert safety.hide_in_file(log, copy) is True
    text = log.read_text()
    for body in bodies.values():
        assert body not in text and body[-safety.KEY_TAIL:] not in text
    assert "sk-ant-oat01" not in text and text.count("[key]") == 2 and "[token]" in text and text.endswith("ok\n")
    assert safety.hide_in_file(log, copy) is False  # nothing left to hide
    assert safety.hide_in_file(tmp_path / "none.txt", copy) is False


def test_the_summary_hides_keys_and_the_token_in_decided_lines_and_left_out_cards(tmp_path, kit_keys, monkeypatch):
    import test_overnight_summary as ts
    copy, config, bodies = kit_keys
    secret_token = "sk-ant-oat01-MADEUPMADEUPMADEUP"
    monkeypatch.setattr(safety, "stored_token", lambda: secret_token)
    run = ts.make_run(tmp_path, copy=str(copy))
    ts.add_helper(run, 1, ts.CAL)
    hot = ts.line(f"used {bodies['owner']} here", "calendar view", kind="left out", over=f"{secret_token} or {bodies['helper']}")
    hot["why"] = f"kept {bodies['other']}"
    monkeypatch.setattr(ts.power, "sleep_report", lambda run, now=None, end=None: {"last_heartbeat": ts.STOP, "gaps": [], "restarted": False, "pmset": []})
    monkeypatch.setattr(ts.decided, "show", lambda c, since=None: {"copy": "c", "since": ts.START, "count": 1, "left_out": 1,
                                                                    "note": "", "no_choices_logged": [], "decided": [hot]})
    monkeypatch.setattr(ts.cards, "from_left_out", lambda lines, by_work: [
        {"id": "c2", "part": ts.CAL, "n": 1, "question": f"Is leaving out {bodies['owner']} fine?", "evidence": "",
         "call": None, "why_person": "smaller", "source": "left-out", "at": ts.STOP}])
    monkeypatch.setattr(ts.merge, "branch_state", lambda wt: None)
    monkeypatch.setattr(ts.merge, "unsafe_reason", lambda *a, **k: None)
    monkeypatch.setattr(ts, "demo_snapshot", lambda kit, idea: {"steps": [], "note": ""}, raising=False)
    monkeypatch.setattr(ts.summary, "demo_snapshot", lambda kit, idea: {"steps": [], "note": ""})
    summary = ts.summary.write(run)
    everything = json.dumps(summary) + ts.summary.as_text(summary) + run.summary_txt.read_text() + run.summary_json.read_text()
    for body in bodies.values():
        assert body not in everything and body[-safety.KEY_TAIL:] not in everything
    assert secret_token not in everything and "[key]" in everything and "[token]" in everything


def test_a_key_added_during_the_night_is_hidden_in_the_stream_within_the_refresh_time(tmp_path):
    src = str(Path(__file__).resolve().parents[1] / "src")
    copy, config = tmp_path / "copy", tmp_path / "config"
    first = new_key(copy / "keys" / "first.key")
    out, err, ex = tmp_path / "stream.txt", tmp_path / "err", tmp_path / "exit.json"
    later = tmp_path / "later.txt"
    proc = subprocess.Popen(
        [sys.executable, "-P", "-m", "gatekeeper.overnight.stamp", "--out", str(out), "--err", str(err), "--exit", str(ex),
         "--keys-copy", str(copy), "--keys-config", str(config), "--keys-every", "0.3", "--",
         sys.executable, "-c",
         f"import time, pathlib; print('a', '{first}', flush=True); time.sleep(1.5); "
         f"print('b', pathlib.Path('{later}').read_text().strip(), flush=True)"],
        env={**os.environ, "PYTHONPATH": src})
    time.sleep(0.4)
    added = new_key(copy / "keys" / "added-tonight.key")
    later.write_text(added)
    proc.wait(timeout=30)
    text = out.read_text()
    assert first not in text and added not in text and added[-safety.KEY_TAIL:] not in text and text.count("[key]") == 2


def test_the_wrapper_is_given_paths_only_never_a_key_in_its_arguments_or_environment(tmp_path, kit_keys):
    copy, config, bodies = kit_keys
    paths = layout.HelperPaths(tmp_path / "h")
    pid = procs.spawn_stamped(["/bin/sh", "-c", "sleep 2"], tmp_path, dict(os.environ), paths)
    try:
        command = procs.command_of(pid)
        assert "--keys-copy" in command and str(copy) in command
        assert not any(body in command or body[-safety.KEY_TAIL:] in command for body in bodies.values())
    finally:
        procs.stop_group(pid, "gatekeeper.overnight.stamp", grace=1)


@pytest.mark.parametrize("named", [True, False])
def test_the_merge_tests_log_shows_a_key_the_test_command_printed_as_key(tmp_path, kit_keys, named):
    copy, config, bodies = kit_keys
    repo = make_repo(tmp_path)
    head = git("rev-parse", "HEAD", cwd=repo).strip()
    branch_with(repo, "h1", {"b.txt": "two\n"})
    log = tmp_path / "t.log"
    got = merge.try_merge(repo, "h1", f"cat {copy / 'keys' / 'jonathan-helper.key'}; echo {bodies['other']}", 5, log,
                          start=head, copy=copy if named else None)
    text = log.read_text()
    assert got["merged"] is True
    assert "[key]" in text
    for body in bodies.values():
        assert body not in text and body[-safety.KEY_TAIL:] not in text
