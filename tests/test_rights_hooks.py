"""The before-a-tool-call hook applies the team's action classes in every mode (docs/rights.md, docs/hooks.md).

A real running `up` takes the writes (an Ask and its links, a Decided line). The running `up` on this
branch's code may not know the `rights` operation (then the hook uses the starter copy, as it does with an
older `up`); a test that needs other rights or an answer to an ask puts a fake `rights` answer in front of
the real `client.call`, as the people's statements would give it. `git push`'s visibility check runs a fake `gh`
on the path; no test uses the network."""

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from gatekeeper import client, hooks, keys, rights
from gatekeeper.copy import Copy, install_slip
from gatekeeper import kinds as kinds_mod
import test_changes
from test_always_on import ENV, ups, wait_for  # noqa: F401
from test_changes import L, b64, first
from test_codex_hooks import CS, bash, chook, project
from test_decided import install_slip_without
from test_hooks import (CHOICE_MATCH, SESSION, agent_id, claim, folder_of, hook, rows, sign, start,  # noqa: F401
                        started, world)

ASK_LINES = ("add Ask (action, match, what, at)", "link Agent ASKED Ask", "link Ask ABOUT Work")
BEFORE_RIGHTS = Path(__file__).resolve().parent / "fixtures" / "team-before-rights.toml"
OTHER = "22222222-aaaa-bbbb-cccc-333333333333"


class Fake:
    """What the fake `rights` operation answers, in `rights.in_force`'s shape (tables keyed by the line and class
    key): the starter copy with a class's `who` changed, and the answers a test puts in."""

    def __init__(self):
        self.who = {}
        self.answers = []
        self.unknown = False
        self.slow = False
        self.down = False
        self.asked = 0

    def rights(self):
        r = rights.starter_in_force()
        for key, who in self.who.items():
            r["classes"][key]["who"] = who
        return r

    def answer(self, ask_id, answer, words="", at="2026-12-06T10:00:00Z", action="", match=""):
        self.answers = [a for a in self.answers if a["ask"] != ask_id] + [
            {"ask": ask_id, "action": action, "match": match, "answer": answer, "words": words, "at": at,
             "team": answer == "always"}]


@pytest.fixture
def fake(monkeypatch):
    f = Fake()
    real = client.call

    def call(copy_dir, request, timeout=2.0):
        if request.get("op") == "rights":
            f.asked += 1
            if f.down:
                raise client.GatekeeperDown
            if f.slow:
                raise client.NoAnswer
            if f.unknown:
                return {"ok": False, "error": "unknown op 'rights'"}
            return {"ok": True, "rights": f.rights(), "answers": list(f.answers)}
        return real(copy_dir, request, timeout=timeout)
    monkeypatch.setattr(hooks.client, "call", call)
    monkeypatch.setattr(hooks, "RIGHTS_KEEP", 0)  # the rights are read at every call here
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    return f


@pytest.fixture
def home_outside_the_temp_folders(monkeypatch):
    """`~` is a folder outside the working folder and outside the temporary folders, whatever `HOME` an earlier
    test in this process left behind (test_plain_words sets it to a folder under pytest's temporary folder and
    never puts it back, so `~` was inside the temporary folders and `rm -rf ~/stuff` passed as ordinary)."""
    monkeypatch.setenv("HOME", "/home/relate-test-user")


def fake_gh(tmp, monkeypatch):
    """A `gh` that answers from GH_FAKE (private, public, fail) and counts its runs."""
    bin_dir = tmp / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text('#!/bin/sh\necho run >> "$GH_COUNT"\ncase "$GH_FAKE" in private) echo true;; public) echo false;; *) exit 1;; esac\n')
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("GH_COUNT", str(tmp / "gh-count"))
    return tmp / "gh-count"


def pre(world, tool_input, mode="tell", tool="Bash", session=SESSION, program="claude-code", cwd=None, event="PreToolUse", more=None):
    """One hook moment in this process (so the fake operation answers), as Claude Code or Codex sends it."""
    cwd = cwd or (project(world)[1] if program == "codex" else folder_of(world))
    data = {"session_id": session, "cwd": str(cwd), "hook_event_name": event, **(more or {})}
    if tool:
        data.update(tool_name=tool, tool_input=tool_input)
    if program == "codex":
        data.update(turn_id="t1", tool_use_id="call_1")
    return hooks.run_hook(world.laptop, mode, test_changes.JONATHAN, json.dumps(data), program)


def cmd(world, text, **kw):
    return pre(world, {"command": text}, **kw)


def denied(out):
    assert out is not None, "the call was let through"
    spec = out["hookSpecificOutput"]
    assert spec["hookEventName"] == "PreToolUse" and spec["permissionDecision"] == "deny", out
    return spec["permissionDecisionReason"]


def asks(world):
    return rows(world, "MATCH (k:Ask) OPTIONAL MATCH (a:Agent)-[:ASKED]->(k) OPTIONAL MATCH (k)-[:ABOUT]->(w:Work) "
                       "RETURN k.id AS id, k.action AS action, k.match AS match, k.what AS what, k.at AS at, "
                       "a.id AS agent, w.id AS work ORDER BY id")


def decided(world):
    return rows(world, "MATCH (d:Decided) RETURN d.chose AS chose, d.why AS why, d.over AS over ORDER BY chose")


def with_task(world, ups, mode="tell"):
    up, _ = started(world, ups, mode)
    assert claim(world, CHOICE_MATCH, "matching").returncode == 0
    return up


def git(*args, cwd):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=cwd, check=True,
                   capture_output=True)


def post(world, **kw):
    return pre(world, {"command": "ls"}, event="PostToolUse", more={"tool_response": {}}, **kw)


def prompt(world, text="go", **kw):
    return pre(world, {}, tool=None, event="UserPromptSubmit", more={"prompt": text}, **kw)


def told(out):
    return out["hookSpecificOutput"]["additionalContext"] if out else ""


def one_ask(world):
    [ask] = asks(world)
    return ask["id"]


def ask_of(world, match):
    return next(a["id"] for a in asks(world) if a["match"] == match)


# ---- ordinary work passes ---------------------------------------------------------------------

def test_ordinary_commands_and_tools_pass_in_every_mode(world, ups, fake):
    with_task(world, ups)
    inside = folder_of(world) / "build"
    for mode in ("record", "tell", "stop"):
        for text in ("ls -la", "git status", "git commit -m 'push it'", "git diff | head", 'echo "git push origin main"',
                     "python -m pytest tests/ -q", f"rm -rf {inside}", "rm -rf /tmp/scratch-x", "cd /tmp && ls",
                     "git log --oneline", "gh pr comment 3 --body thanks", "mailbox-cleanup --dry-run", "npm install",
                     "docker build ."):
            assert cmd(world, text, mode=mode) is None, (mode, text)
        assert pre(world, {"file_path": "x.py"}, tool="Read", mode=mode) is None
        assert pre(world, {"file_path": "x.py"}, tool="Write", mode=mode) is None
        assert pre(world, {}, tool="mcp__github__list_issues", mode=mode) is None
    assert asks(world) == []


def test_a_helpers_own_claim_say_back_and_decide_commands_never_match(world, ups, fake):
    with_task(world, ups)
    base = f"{sys.executable} -m gatekeeper.hooks"
    for line in (f"{base} claim --copy {world.laptop} --session {SESSION} --choice choice-laptop-history 'publish the release notes'",
                 f"{base} say-back --copy {world.laptop} --session {SESSION} --version v 'npm publish it'",
                 f"{base} decide --copy {world.laptop} --session {SESSION} --chose 'git push' --why 'deploy'"):
        assert cmd(world, line) is None, line
    assert asks(world) == []


# ---- each class, matched ---------------------------------------------------------------------

CASES = (("publish", "npm publish --access public", "pkg-publish", "publish something"),
         ("send", "mail -s hello team@example.com < body.txt", "mail-command", "send something to people"),
         ("spend", "heroku create my-new-app", "heroku-create", "spend money or create an account"),
         ("delete", "git branch -D old-work", "git-delete-branch", "delete something"),
         ("delete", "rm -rf /etc/hosts-copy", "rm-outside", "delete something"))


@pytest.mark.parametrize("action,command,pattern,phrase", CASES)
def test_each_class_is_refused_and_an_ask_is_written(world, ups, fake, action, command, pattern, phrase):
    with_task(world, ups)
    reason = denied(cmd(world, command))
    assert reason == (f"This would {phrase}: {command}. The team's rights keep that for a person, so an ask was added to the "
                      "team's queue (Allow once, Always for this team, or No). Carry on with other work; you will hear the "
                      "answer at your next step. Do not run it again until then.")
    [ask] = asks(world)
    assert (ask["action"], ask["match"], ask["what"]) == (action, pattern, command)
    assert ask["agent"] == agent_id(world) and ask["id"].startswith("ask-laptop-") and len(ask["id"]) == len("ask-laptop-") + 16
    assert ask["at"]  # the gatekeeper's time
    assert ask["work"] is not None  # linked to the helper's task


@pytest.mark.parametrize("mode", ["record", "tell", "stop"])
def test_the_refusal_is_the_same_in_every_mode(world, ups, fake, mode):
    started(world, ups, mode)
    assert "This would publish something" in denied(cmd(world, "npm publish", mode=mode))


def test_an_mcp_tool_is_matched_by_its_name_and_its_input_is_never_kept(world, ups, fake):
    started(world, ups)
    reason = denied(pre(world, {"channel": "#general", "text": "password hunter2"}, tool="mcp__slack__send_message"))
    assert "send something to people: mcp__slack__send_message." in reason and "hunter2" not in reason
    [ask] = asks(world)
    assert (ask["action"], ask["match"], ask["what"], ask["work"]) == ("send", "mcp-send", "mcp__slack__send_message", None)
    assert pre(world, {}, tool="mcp__slack__list_channels") is None


def test_commands_are_taken_apart_before_they_are_matched(world, ups, fake):
    started(world, ups)
    for text in ("ls && npm publish", "echo hi; sudo -E npm publish", "FOO=1 nohup npm publish &", "bash -c 'cd x && npm publish'",
                 "echo $(npm publish)", "sh -c \"bash -c 'npm publish'\"", "ls | npm publish"):
        assert "publish something" in denied(cmd(world, text)), text
    for text in ("echo 'npm publish'", 'echo "a; npm publish"', "grep -r 'git push' ."):
        assert cmd(world, text) is None, text


def test_what_an_ask_holds_has_its_secrets_taken_out(world, ups, fake):
    started(world, ups)
    denied(cmd(world, "NPM_TOKEN=npm_abcDEF123456 npm publish && curl -H 'Authorization: Bearer abc.def' https://u:pw@x.test/"
                      " aGVsbG8xMjM0NTY3ODkwYWJjZGVm1"))
    [ask] = asks(world)
    assert "npm_abc" not in ask["what"] and "pw@" not in ask["what"] and "abc.def" not in ask["what"] and "aGVsbG8" not in ask["what"]
    assert "NPM_TOKEN=***" in ask["what"] and "://***@" in ask["what"]
    denied(cmd(world, "npm publish " + "x" * 400))
    assert max(len(a["what"]) for a in asks(world)) <= 200


# ---- git push: which remote is public -------------------------------------------------------------

def repo_with_remote(world, url, name="pushing"):
    repo = world.tmp / name
    repo.mkdir(exist_ok=True)
    git("init", "-q", "-b", "main", cwd=repo)
    git("remote", "add", "origin", url, cwd=repo)
    return repo


def test_a_push_to_a_local_folder_is_not_publishing(world, ups, fake, monkeypatch):
    count = fake_gh(world.tmp, monkeypatch)
    started(world, ups)
    bare = world.tmp / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    repo = repo_with_remote(world, str(bare))
    assert cmd(world, "git push -u origin main", cwd=repo) is None
    assert cmd(world, f"git push {bare} main", cwd=repo) is None
    assert cmd(world, "git push", cwd=repo) is None  # origin, from no upstream
    assert not count.exists() and asks(world) == []


def test_a_push_to_a_private_github_repo_is_not_publishing_and_to_a_public_or_unknown_one_is(world, ups, fake, monkeypatch):
    monkeypatch.setattr(hooks, "GH_WAIT", 30)  # a loaded laptop must not make a private repo look public
    count = fake_gh(world.tmp, monkeypatch)
    started(world, ups)
    repo = repo_with_remote(world, "git@github.com:team/secret-repo.git")
    monkeypatch.setenv("GH_FAKE", "private")
    assert cmd(world, "git push origin main", cwd=repo) is None
    assert cmd(world, "git push origin other", cwd=repo) is None
    assert count.read_text().count("run") == 1  # kept five minutes per repo
    monkeypatch.setenv("GH_FAKE", "public")
    other = repo_with_remote(world, "https://github.com/team/open-repo.git", "open")
    assert "publish something" in denied(cmd(world, "git push origin main", cwd=other))
    monkeypatch.setenv("GH_FAKE", "fail")  # gh cannot tell: that is a push to a public repo
    git("remote", "set-url", "origin", "https://github.com/team/unknown-repo.git", cwd=repo)
    assert "publish something" in denied(cmd(world, "git push origin main", cwd=repo))
    git("remote", "set-url", "origin", "https://gitlab.example.com/team/x.git", cwd=repo)  # any other host
    assert "publish something" in denied(cmd(world, "git push origin gitlab-branch", cwd=repo))


def test_a_force_push_and_a_branch_delete_are_delete(world, ups, fake, monkeypatch):
    fake_gh(world.tmp, monkeypatch)
    started(world, ups)
    bare = world.tmp / "remote2.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    repo = repo_with_remote(world, str(bare))
    for text in ("git push --force origin main", "git push -f origin main", "git push origin +main", "git push --force-with-lease",
                 "git push origin --delete old", "git push origin :old", "git branch -D old"):
        assert "delete something" in denied(cmd(world, text, cwd=repo)), text
    assert {a["action"] for a in asks(world)} == {"delete"}


def test_commenting_on_the_teams_own_repo_is_ordinary_but_on_another_repo_is_send(world, ups, fake):
    started(world, ups)
    repo = repo_with_remote(world, "git@github.com:Team/Mine.git")
    assert cmd(world, "gh pr comment 4 --body ok", cwd=repo) is None
    assert cmd(world, "gh pr comment 4 -R team/mine --body ok", cwd=repo) is None
    assert cmd(world, "gh issue comment https://github.com/TEAM/mine/issues/2 --body ok", cwd=repo) is None
    assert "send something to people" in denied(cmd(world, "gh pr comment 4 -R someone/else --body ok", cwd=repo))


def test_a_path_outside_the_working_folder_is_what_makes_rm_a_delete(world, ups, fake, home_outside_the_temp_folders):
    started(world, ups)
    work = folder_of(world)
    for text in (f"rm -rf {work}/a b", "rm -rf ./x y/z", "rm -f /tmp/x /private/tmp/y", "find . -name '*.pyc' -delete", "rm"):
        assert cmd(world, text) is None, text
    for text in ("rm -rf ~/stuff", "rm -rf /usr/local/x", "rm -rf $SOMEWHERE/x", "rm -rf /Users/nobody/x",
                 "find /var/data -name x -delete"):
        assert "delete something" in denied(cmd(world, text)), text


# ---- the ask is written once ------------------------------------------------------------------------------

def test_the_same_ask_is_never_written_twice(world, ups, fake):
    with_task(world, ups)
    denied(cmd(world, "npm publish"))
    again = denied(cmd(world, "npm publish"))
    assert again == "Still waiting for a person to answer the ask about: npm publish. Carry on with other work."
    assert len(asks(world)) == 1
    denied(cmd(world, "npm   publish"))  # the same once the spaces are one
    assert len(asks(world)) == 1
    denied(cmd(world, "npm publish --tag next"))  # another command is another ask
    assert len(asks(world)) == 2
    denied(cmd(world, "npm publish", session=OTHER))  # a second helper asks for itself
    assert len(asks(world)) == 3 and len({a["agent"] for a in asks(world)}) == 2


# ---- the answers --------------------------------------------------------------------------------------------

def test_once_is_told_once_then_passes_once_and_the_next_time_asks_again(world, ups, fake):
    with_task(world, ups)
    denied(cmd(world, "npm publish"))
    ask = one_ask(world)
    assert told(post(world)) == ""
    fake.answer(ask, "once")
    assert "A person answered your ask (npm publish): allow once. Run it again and it will pass, once." in told(post(world))
    assert told(post(world)) == ""  # told once
    assert cmd(world, "npm publish") is None  # passes once
    assert denied(cmd(world, "npm publish")).startswith("This would publish something")  # the next occasion is a new ask
    assert len(asks(world)) == 2


def test_always_is_told_and_that_class_and_pattern_pass_for_any_command(world, ups, fake):
    with_task(world, ups)
    denied(cmd(world, "npm publish"))
    ask = one_ask(world)
    fake.answer(ask, "always", "fine by me", action="publish", match="pkg-publish")
    assert ("always for this team. This kind of action (publish, pkg-publish) now passes for every helper."
            in told(post(world)))
    assert cmd(world, "npm publish") is None and cmd(world, "cargo publish --dry-run=no") is None
    assert cmd(world, "npm publish", session=OTHER) is None  # for the team
    assert "send something" in denied(cmd(world, "mail x@y.z"))  # another class still asks
    assert len(asks(world)) == 2
    fake.answer(ask, "no", "stop that", action="publish", match="pkg-publish")  # a later answer to the same ask ends it
    assert denied(cmd(world, "npm publish --tag next")).startswith("This would publish something")


def test_no_stays_refused_with_the_persons_words(world, ups, fake):
    with_task(world, ups)
    denied(cmd(world, "npm publish"))
    fake.answer(one_ask(world), "no", "not before the demo")
    reason = denied(cmd(world, "npm publish"))  # before it hears: the same
    assert reason == ('A person answered No to: npm publish. "not before the demo". Do not run it. '
                      "Carry on with other work, or say what else you need.")
    assert 'A person answered your ask (npm publish): no. "not before the demo". Do not run it.' in told(post(world))
    assert denied(cmd(world, "npm publish")) == reason and len(asks(world)) == 1
    assert "This would publish something" in denied(cmd(world, "npm publish --tag x"))  # another wording: a new ask
    assert len(asks(world)) == 2


def test_answers_are_told_at_a_prompt_in_every_mode(world, ups, fake):
    with_task(world, ups, "record")
    denied(cmd(world, "npm publish", mode="record"))
    fake.answer(one_ask(world), "once")
    assert "allow once" in told(prompt(world, mode="record"))
    assert "allow once" not in told(prompt(world, mode="record"))


def test_a_changed_rights_is_told_once(world, ups, fake):
    started(world, ups)
    assert "rights changed" not in told(prompt(world, "a"))
    fake.who["delete"] = "ai"
    assert "The team's rights changed: delete: person to ai" in told(prompt(world, "b"))
    assert "rights changed" not in told(prompt(world, "c"))


@pytest.mark.parametrize("program", ["claude-code", "codex"])
def test_a_changed_rights_is_told_at_the_helpers_next_step_once(world, ups, fake, program):
    """An overnight helper gets one prompt: it hears a flip at the step after its next tool call."""
    started(world, ups)
    assert "rights changed" not in told(post(world, program=program))
    fake.who["delete"] = "ai"
    assert "The team's rights changed: delete: person to ai" in told(post(world, program=program))
    assert "rights changed" not in told(post(world, program=program))
    assert "rights changed" not in told(prompt(world, "later", program=program))


def test_a_flip_is_heard_once_and_a_gatekeeper_that_stops_and_returns_tells_nothing_more(world, ups, fake):
    """With `up` down the starter is not the new baseline: no false "person to ai" and no second telling when it returns."""
    started(world, ups)
    assert "rights changed" not in told(post(world))
    fake.who["delete"] = "ai"
    assert "The team's rights changed: delete: person to ai" in told(post(world))
    fake.down = True
    assert "rights changed" not in told(post(world))
    assert "rights changed" not in told(post(world))
    fake.down = False
    assert "rights changed" not in told(post(world))
    assert "rights changed" not in told(prompt(world, "later"))


# ---- who: ai and draft -----------------------------------------------------------------------------------

def test_an_ai_class_lets_the_call_through_and_logs_one_decided_line(world, ups, fake):
    with_task(world, ups)
    fake.who["publish"] = "ai"
    assert cmd(world, "npm publish") is None
    assert cmd(world, "npm publish") is None  # a loop of the same command logs once
    assert asks(world) == []
    assert decided(world) == [{"chose": "went ahead with a publish action: npm publish",
                               "why": "the team's rights let the AI decide publish", "over": "asking a person"}]
    assert cmd(world, "npm publish --tag next") is None and len(decided(world)) == 2


def test_a_draft_class_is_refused_like_a_person_class(world, ups, fake):
    started(world, ups)
    fake.who["send"] = "draft"
    assert "send something to people" in denied(cmd(world, "sendmail -t"))
    assert len(asks(world)) == 1 and decided(world) == []


# ---- Codex ---------------------------------------------------------------------------------------------------

def test_codex_is_refused_in_every_mode_with_its_own_input(world, ups, fake):
    start(world, ups)
    for mode in ("record", "tell", "stop"):
        session = f"cdx0000{mode[0]}-aaaa-bbbb-cccc-222222222222"
        reason = denied(pre(world, {"command": "npm publish"}, program="codex", mode=mode, session=session))
        assert "This would publish something: npm publish." in reason
    assert len(asks(world)) == 3
    assert pre(world, {"command": "git status"}, program="codex") is None
    assert "send something" in denied(pre(world, {}, tool="mcp__discord__post_message", program="codex"))


def test_codexs_own_claim_is_still_done_and_never_matched(world, ups, fake):
    up = start(world, ups)
    sign(world, up, first())
    chook(world, "SessionStart", "tell", CS, {"source": "startup"})
    line = f"{sys.executable} -m gatekeeper.hooks claim --copy {world.laptop} --session {CS} --choice {CHOICE_MATCH} 'publish it'"
    out = chook(world, "PreToolUse", "tell", extra=bash(line))[0]
    assert out["hookSpecificOutput"]["permissionDecision"] == "allow"
    assert asks(world) == []


def test_the_command_line_hook_refuses_the_same_way(world, ups):
    """No fake: the real `up`, the real command line (the starter copy when `up` does not know `rights`)."""
    started(world, ups)
    out, code, err = hook(world, "PreToolUse", "tell", extra={"tool_name": "Bash", "tool_input": {"command": "npm publish"}})
    assert code == 0, err
    assert "This would publish something: npm publish." in denied(out)
    assert len(asks(world)) == 1
    assert hook(world, "PreToolUse", "tell", extra={"tool_name": "Bash", "tool_input": {"command": "ls"}})[0] is None


# ---- an older `up`, no gatekeeper, a copy that cannot take an Ask -----------------------------------------------

def test_an_older_up_gives_the_starter_copy_and_no_answers(world, ups, fake):
    with_task(world, ups)
    fake.unknown = True
    assert "publish something" in denied(cmd(world, "npm publish"))
    fake.answer(one_ask(world), "always")
    assert "Still waiting" in denied(cmd(world, "npm publish"))  # no answers are read from an older `up`
    assert told(post(world)) == ""


def test_with_the_gatekeeper_down_the_call_is_refused_and_the_ask_is_noted(world, ups, fake):
    up = with_task(world, ups)
    assert up.stop() == 0
    reason = denied(cmd(world, "npm publish"))
    assert reason.startswith("This would publish something: npm publish. The team's rights keep that for a person, so an ask was added")
    pending = world.laptop / "pending.jsonl"
    lines = [json.loads(l)["request"]["request"] for l in pending.read_text().splitlines()]
    mine = [r.get("kind") or r["link"] for r in lines if r.get("kind") == "Ask" or r.get("link") in ("ASKED", "ABOUT")]
    assert mine == ["Ask", "ASKED", "ABOUT"]
    assert "Still waiting" in denied(cmd(world, "npm publish"))
    lines = [json.loads(l)["request"]["request"] for l in pending.read_text().splitlines()]
    assert len([r for r in lines if r.get("kind") == "Ask"]) == 1  # noted once
    up2 = start(world, ups)
    wait_for(lambda: up2.call({"op": "status"})["status"]["notes"]["taken"] >= 3, "the notes")
    assert len(asks(world)) == 1


def test_a_copy_whose_slip_lacks_the_ask_lines_is_not_checked_at_all(world, ups, fake):
    install_slip_without(world, ASK_LINES)
    started(world, ups)
    assert cmd(world, "npm publish") is None and cmd(world, "git branch -D x") is None  # as before the action classes
    assert asks(world) == [] and fake.asked == 0
    assert told(prompt(world)) == "" and told(post(world)) == ""


def test_kinds_without_ask_are_not_checked_either(tmp_path, monkeypatch, ups, fake):
    monkeypatch.setattr(test_changes, "TEAM_FILE", BEFORE_RIGHTS)
    assert "Ask" not in kinds_mod.load(BEFORE_RIGHTS).fields
    w = test_changes.World(tmp_path)
    try:
        install_slip_without(w, ASK_LINES + tuple(x for x in hooks.SLIP_LINES if {"Option", "TalkTurn", "Handout", "Message", "Dependency", "CREATED", "Raised", "TestRun"} & set(x.split())), version=2)   # the lines the older kinds have no kind for
        up = start(w, ups)
        sign(w, up, first())
        hook(w, "SessionStart", extra={"source": "startup"})
        assert cmd(w, "npm publish") is None and cmd(w, "ls") is None
        assert told(prompt(w)) == ""
        up.stop()
    finally:
        w.close_all()


def test_an_ask_the_gatekeeper_refuses_is_refused_with_the_reason_and_written_nowhere(world, ups, fake, monkeypatch):
    """The disk says an Ask may be written but the running gatekeeper holds an older slip."""
    install_slip_without(world, ASK_LINES)
    monkeypatch.setattr(hooks, "asks_allowed", lambda copy: True)
    monkeypatch.setattr(hooks.Run, "view", lambda self: None)  # `up` gives no flag (answers nothing): the disk is read
    started(world, ups)  # (its own session start saw the disk say no; the call below is a new session)
    reason = denied(cmd(world, "npm publish", session=OTHER))
    assert "The team's rights keep that for a person, but no ask could be added to the queue (" in reason
    assert reason.endswith("Do not run it. Carry on with other work.")
    assert asks(world) == []
    again = denied(cmd(world, "npm publish", session=OTHER))  # said once
    assert "no ask could be added" not in again and again.startswith("This would publish something")
    assert asks(world) == []



# ---- the review's fix round ---------------------------------------------------------------------

def test_the_real_up_gives_the_tables_the_hook_reads_and_the_hook_refuses_with_it(world, ups):
    """No fake: the real `up`'s `rights` operation (tables keyed by class and line key)."""
    up = started(world, ups)[0]
    got = up.call({"op": "rights", "agent": agent_id(world)})
    assert isinstance(got["rights"]["classes"], dict) and isinstance(got["rights"]["lines"], dict)
    out, code, err = hook(world, "PreToolUse", "tell", extra={"tool_name": "Bash", "tool_input": {"command": "npm publish"}})
    assert code == 0, err
    assert "This would publish something: npm publish." in denied(out)
    assert len(asks(world)) == 1


def person_answer(world, up, ask, answer, words="", n=1):
    text = rights.build_ask_answer(test_changes.JONATHAN, "laptop", f"askanswer-laptop-t{n}", ask, answer, words)
    got = up.call({"op": "person_statement", "person": test_changes.JONATHAN, "statement": text,
                   "assertion": world.sign(text), "credential": world.credential()})
    assert got["ok"] and got["outcome"]["outcome"] == "accepted", got


def test_always_for_the_team_reaches_a_second_session_through_the_real_up(world, ups, monkeypatch):
    monkeypatch.setattr(hooks, "RIGHTS_KEEP", 0)  # the rights are read at every call here
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    up = with_task(world, ups)
    denied(cmd(world, "npm publish"))
    ask = one_ask(world)
    assert "This would publish something" in denied(cmd(world, "npm publish", session=OTHER))  # its own ask
    person_answer(world, up, ask, "always", "fine")
    assert cmd(world, "npm publish --tag next", session=OTHER) is None  # the team's: another session, another command
    assert cmd(world, "npm publish --tag x") is None  # and the asking one
    assert "send something" in denied(cmd(world, "mail x@y.z", session=OTHER))
    person_answer(world, up, ask, "no", "changed my mind", n=2)  # a later no ends it for everyone
    assert "publish something" in denied(cmd(world, "npm publish --tag y", session=OTHER))


def test_an_answer_on_one_class_does_not_open_the_classes_after_it(world, ups, fake, monkeypatch):
    fake_gh(world.tmp, monkeypatch)
    monkeypatch.setenv("GH_FAKE", "public")
    with_task(world, ups)
    repo = repo_with_remote(world, "https://github.com/team/open-repo.git")
    assert "publish something" in denied(cmd(world, "git push origin main", cwd=repo))
    fake.answer(one_ask(world), "always", action="publish", match="git-push")
    assert cmd(world, "git push origin main", cwd=repo) is None
    assert "delete something" in denied(cmd(world, "git push --force origin main", cwd=repo))  # publish passes, delete asks
    fake.who["publish"] = "ai"  # an `ai` publish line does not open delete either
    assert "delete something" in denied(cmd(world, "git push -f origin dev", cwd=repo))
    assert decided(world) == []  # a refused call did not go ahead: no Decided line for the `ai` class
    fake.who["delete"] = "ai"  # both `ai`: the call goes ahead and both lines are logged
    assert cmd(world, "git push --force origin main", cwd=repo) is None
    assert [d["chose"].split(":")[0] for d in decided(world)] == ["went ahead with a delete action", "went ahead with a publish action"]


def test_a_gatekeeper_that_does_not_answer_in_time_still_refuses_and_notes_the_ask(world, ups, fake):
    started(world, ups)
    assert cmd(world, "ls") is None  # the rights are kept in the session state
    fake.slow = True
    reason = denied(cmd(world, "npm publish"))
    assert reason.startswith("This would publish something: npm publish. The team's rights keep that for a person, so an ask was added")
    pending = world.laptop / "pending.jsonl"
    noted = [json.loads(l)["request"]["request"] for l in pending.read_text().splitlines()]
    assert [r for r in noted if r.get("kind") == "Ask"] and cmd(world, "echo hi") is None
    assert asks(world) == []  # noted, not sent
    other = denied(cmd(world, "npm publish", session=OTHER))  # no rights kept for a new session: the starter copy
    assert "publish something" in other


def test_the_folder_follows_cd_pushd_and_popd(world, ups, fake, home_outside_the_temp_folders):
    started(world, ups)
    for text in ("cd ~/Documents && rm -rf notes", "pushd ~/Desktop >/dev/null; rm -rf *; popd", "cd /usr/local; rm -rf lib",
                 "cd ../../../../../../../../../../../..; rm -rf *", "cd $SOMEWHERE; rm -rf stuff"):
        assert "delete something" in denied(cmd(world, text)), text
    work = folder_of(world)
    (work / "sub").mkdir(exist_ok=True)
    for text in ("cd sub && rm -rf x", f"cd {work}/sub; rm -rf *; cd ..", "pushd /usr/lib; popd; rm -rf build", "cd /tmp && rm -rf x"):
        assert cmd(world, text) is None, text


def test_more_phrasings_of_the_same_actions_are_caught(world, ups, fake):
    started(world, ups)
    cases = {"publish": ("npx wrangler deploy", "npx vercel --prod", "bunx netlify deploy --prod", "pnpm dlx firebase deploy",
                         "yarn dlx wrangler deploy", "uvx modal deploy app.py", "python -m modal deploy app.py",
                         "python3 -m twine upload dist/*", "gh repo edit --visibility public"),
             "delete": ("/usr/bin/git branch -D x", "git --no-pager push --force origin main", "git -C ../other push -f",
                        "git -c core.x=1 push origin --delete old", "find / -name '*.x' | xargs rm -rf", "ls | xargs -n1 rm -r",
                        "gh api --method DELETE repos/a/b", "gh api --method=DELETE repos/a/b", "gh api -X DELETE repos/a/b",
                        "gh pr merge 3 --squash --delete-branch")}
    for action, texts in cases.items():
        for text in texts:
            reason = denied(cmd(world, text))
            # a push from a folder with no remote is also a publish (the first class asks); either way it is asked
            assert ACTION_WORDS[action] in reason or (" push " in f" {text} " and "publish something" in reason), text


ACTION_WORDS = {"publish": "publish something", "delete": "delete something"}


def test_mcp_send_names_are_matched_whatever_the_case_dash_or_server_prefix(world, ups, fake):
    started(world, ups)
    for name in ("mcp__slack__slack_post_message", "mcp__claude_ai_Slack__slack_send_message", "mcp__discord__send-message",
                 "mcp__Slack__Post_Message", "mcp__plugin_gmail_gmail__send_email", "mcp__telegram__sendMessage",
                 "mcp__slack__chat_postMessage"):
        assert "send something" in denied(pre(world, {}, tool=name)), name
    for name in ("mcp__vercel__deployment_logs", "mcp__slack__slack_read_channel", "mcp__x__list_deployments",
                 "mcp__railway__get_deploy_status"):
        assert pre(world, {}, tool=name) is None, name
    assert "publish something" in denied(pre(world, {}, tool="mcp__vercel__deploy_to_vercel"))
    assert "publish something" in denied(pre(world, {}, tool="mcp__vercel__deployProject"))
    assert pre(world, {}, tool="mcp__vercel__getDeployment") is None


def test_no_false_asks_from_devices_heredocs_push_options_and_ordinary_forms(world, ups, fake, monkeypatch):
    fake_gh(world.tmp, monkeypatch)
    started(world, ups)
    bare = world.tmp / "remote3.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    repo = repo_with_remote(world, str(bare))
    commit = ("git commit -m \"$(cat <<'EOF'\nFix the mail bug\n\nNever run git push --force origin main by hand.\n"
              "Also: rm -rf /usr/local\nEOF\n)\"")
    for text in ("rm -rf x > /dev/null", "rm -f /dev/null", commit, "python3 - <<'EOF'\nimport os\nos.system('git push --force')\nEOF",
                 "cat > notes.txt <<'EOF'\nsendmail -t\nnpm publish\nEOF", "cat <<-EOF\n\tnpm publish\n\tEOF",
                 "git push -o ci.skip origin main", "git push --push-option=ci.skip origin main",
                 "git push --push-option ci.skip origin main", "git push --repo origin", "git branch -d merged-topic", "git branch -vv",
                 "gh repo edit --visibility private", "gh repo edit --visibility=private --accept-visibility-change-consequences"):
        assert cmd(world, text, cwd=repo) is None, text
    assert "delete something" in denied(cmd(world, "git branch -D topic", cwd=repo))
    assert "delete something" in denied(cmd(world, "git branch --delete --force topic", cwd=repo))
    assert "publish something" in denied(cmd(world, "gh repo edit --visibility public", cwd=repo))
    assert "publish something" in denied(cmd(world, "cat <<'EOF'\nhello\nEOF\nnpm publish", cwd=repo))  # a command after the body
    assert cmd(world, "echo '<<EOF'; ls", cwd=repo) is None  # no end line: nothing is cut away
    for text in ("bash <<'EOF'\nnpm publish\nEOF", "sh <<EOF\nrm -rf /usr/local/x\nEOF", "cat <<'EOF' | bash\nnpm publish\nEOF",
                 "zsh -s <<'EOF'\ngit branch -D topic\nEOF", "cat <<'EOF' |bash -x\nnpm publish\nEOF"):
        assert denied(cmd(world, text, cwd=repo)), text  # a body fed to a shell is commands
    assert cmd(world, "bash run.sh <<'EOF'\nnpm publish\nEOF", cwd=repo) is None  # a script file: the body is its input


def test_a_decided_line_for_an_ai_class_is_recorded_under_the_inner_helper_that_ran_the_call(world, ups, fake):
    with_task(world, ups)
    fake.who["publish"] = "ai"
    assert pre(world, {"command": "npm publish"}, more={"agent_id": "inner-1", "agent_type": "builder"}) is None
    inner = agent_id(world, SESSION, "inner-1")
    got = rows(world, "MATCH (a:Agent)-[:DECIDED]->(d:Decided) RETURN a.id AS agent, d.chose AS chose")
    assert got == [{"agent": inner, "chose": "went ahead with a publish action: npm publish"}], got


def test_a_helpers_own_no_beats_a_team_always_for_its_own_command(world, ups, fake, monkeypatch):
    fake_gh(world.tmp, monkeypatch)
    monkeypatch.setenv("GH_FAKE", "public")
    started(world, ups)
    repo = repo_with_remote(world, "https://github.com/team/open-repo.git")
    denied(cmd(world, "git push origin feature-b", cwd=repo, session=OTHER))
    denied(cmd(world, "git push origin main", cwd=repo))
    by = {a["what"]: a["id"] for a in asks(world)}
    fake.answer(by["git push origin feature-b"], "no", "not that branch", action="publish", match="git-push")
    fake.answer(by["git push origin main"], "always", "main is fine", action="publish", match="git-push")
    assert cmd(world, "git push origin release", cwd=repo) is None  # the team's always: another command passes
    reason = denied(cmd(world, "git push origin feature-b", cwd=repo, session=OTHER))
    assert reason == ('A person answered No to: git push origin feature-b. "not that branch". Do not run it. '
                      "Carry on with other work, or say what else you need.")


def test_a_once_is_used_only_when_the_whole_call_goes_ahead(world, ups, fake, monkeypatch):
    fake_gh(world.tmp, monkeypatch)
    monkeypatch.setenv("GH_FAKE", "public")
    started(world, ups)
    repo = repo_with_remote(world, "https://github.com/team/open-repo.git")
    text = "git push --force origin main"
    assert "publish something" in denied(cmd(world, text, cwd=repo))
    fake.answer(ask_of(world, "git-push"), "once")
    assert "delete something" in denied(cmd(world, text, cwd=repo))  # the publish once passes, delete asks
    fake.answer(ask_of(world, "git-force-push"), "once")
    assert cmd(world, text, cwd=repo) is None  # both once answers are still there for the call that goes ahead
    assert len(asks(world)) == 2
    assert "publish something" in denied(cmd(world, text, cwd=repo))  # both used now: a new ask
    assert len(asks(world)) == 3


def test_claude_codes_paths_are_resolved_from_the_hook_inputs_cwd(world, ups, fake, monkeypatch):
    started(world, ups)
    work = folder_of(world)
    (work / "sub").mkdir(exist_ok=True)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(work))
    assert cmd(world, "rm -rf x", cwd=work / "sub") is None  # the shell is in a folder inside the project
    assert "delete something" in denied(cmd(world, "rm -rf lib", cwd="/usr/local"))  # the shell is somewhere else
    assert "delete something" in denied(cmd(world, "rm -rf ../x", cwd="/usr/local/bin"))


def hit(command, cwd="/work/proj"):
    """The patterns a command matches for a helper whose working folder is /work/proj (no folder is touched)."""
    from types import SimpleNamespace
    run = SimpleNamespace(cwd=cwd, folder="/work/proj", st=SimpleNamespace(data={}))
    cmds = hooks.prepare(hooks.raw_commands(hooks.strip_heredocs(command)), cwd)
    return [name for _, _, name in hooks.find_matches(run, rights.starter_in_force(), ("bash", cmds))]


def test_a_cd_in_a_subshell_or_a_substitution_does_not_carry_over():
    assert hit("(cd src/lib && npm test); rm -rf ../other-project") == ["rm-outside"]
    assert hit("(cd /usr/lib; ls); rm -rf build") == []
    assert hit("echo $(cd /usr/lib; ls); rm -rf build") == []
    assert hit("bash -c 'cd /usr/lib; ls'; rm -rf build") == []
    assert hit("cd /usr/lib; ls; rm -rf build") == ["rm-outside"]  # a plain cd does


def test_xargs_rm_fed_by_a_find_inside_the_folder_is_inside_and_anything_else_asks(home_outside_the_temp_folders):
    assert hit("find . -name '*.pyc' | xargs rm -f") == []
    assert hit("find src tests -name '*.pyc' -print0 | xargs -0 rm -f") == []
    assert hit("find /etc -name '*.conf' | xargs rm -f") == ["rm-outside"]
    assert hit("find ~ -name x | xargs rm -f") == ["rm-outside"]
    assert hit("ls | xargs rm -f") == ["rm-outside"]
    assert hit("cat list.txt | xargs rm") == ["rm-outside"]
    assert hit("xargs rm < list.txt") == ["rm-outside"]
    assert hit("find . -name x | xargs rm -f /usr/local/x") == ["rm-outside"]  # its own path is outside too


def test_the_starter_branch_delete_pattern_catches_clustered_flags():
    for text in ("git branch -Df x", "git branch -fd x", "git branch -D x", "git branch --delete --force x"):
        assert hit(text) == ["git-delete-branch"], text
    for text in ("git branch -d x", "git branch -vd x", "git branch -vv", "git branch -a"):
        assert hit(text) == [], text


def test_a_shell_option_with_a_value_is_not_a_script_file():
    for shell in ("bash", "sh", "zsh", "ksh", "dash", "/bin/sh", "/usr/bin/env bash"):
        for opts in ("", "-s", "-e", "-o pipefail", "-O extglob", "+o nounset", "--rcfile /dev/null", "--init-file x -x", "-eu -o pipefail"):
            assert hit(f"{shell} {opts} <<'EOF'\nnpm publish\nEOF") == ["pkg-publish"], (shell, opts)
    assert hit("bash -o pipefail run.sh <<'EOF'\nnpm publish\nEOF") == []  # a script file: the body is its input
    assert hit("bash -O extglob -c 'ls' <<'EOF'\nnpm publish\nEOF") == []
    assert hit("cat <<'EOF' | bash -o pipefail\nnpm publish\nEOF") == ["pkg-publish"]
    assert hit("bash -c 'cd x; npm publish'") == ["pkg-publish"] and hit("dash -c 'npm publish'") == ["pkg-publish"]


def test_finds_leading_options_do_not_hide_its_paths(home_outside_the_temp_folders):
    for text in ("find -L ~/Documents -name x | xargs rm", "find -H /etc -name x | xargs rm -f", "find -P /usr -name x | xargs rm",
                 "find -D tree /usr -name x | xargs rm", "find -O3 /usr -name x | xargs rm", "find -L ~/Documents -name x -delete",
                 "find -L -H /usr -name x -delete", "find -L /usr -name x -exec rm {} +"):
        assert hit(text) == ["rm-outside"] or hit(text) == ["find-delete"], text
    for text in ("find -L . -name x | xargs rm", "find -H src -name x -delete", "find -D tree -O2 . -name x | xargs rm -f"):
        assert hit(text) == [], text


# ---- the `asks` flag: no read of the copy's folder while `up` runs -------------------------------

def test_up_sends_the_asks_flag_and_the_hook_uses_it_without_reading_the_copys_folder(world, ups, monkeypatch):
    up, _ = started(world, ups)
    for op in ("start", "unheard"):
        answer = up.call({"op": op, "agent": agent_id(world), "person": None, "all": False})
        assert answer["asks"] is True, op
        again = up.call({"op": op, "agent": agent_id(world), "person": None, "all": False, "since": answer["last_change"]})
        assert again["unchanged"] is True and again["asks"] is True, op
    with hooks.State(folder_of(world), SESSION) as st:
        assert st.data["agents"]["main"]["view"]["asks"] is True  # `hear` saved it in the view
        monkeypatch.setattr(hooks, "asks_allowed", lambda copy: pytest.fail("the copy's folder was read"))
        run = type("R", (), {"st": st, "key": "main", "copy": world.laptop, "view": lambda self: None})()
        assert hooks.asks_here(run) is True
        st.data["agents"]["main"]["view"]["asks"] = False
        assert hooks.asks_here(run) is False
        del st.data["agents"]["main"]["view"]["asks"]  # an `up` too old to send it: the copy's folder is read
        monkeypatch.setattr(hooks, "asks_allowed", lambda copy: True)
        assert hooks.asks_here(run) is True
    up.stop()


def test_up_says_asks_false_when_its_slip_lacks_the_ask_lines(world, ups):
    install_slip_without(world, ASK_LINES, version=2)
    up, _ = started(world, ups)
    answer = up.call({"op": "start", "agent": agent_id(world), "person": None, "all": False})
    assert answer["asks"] is False
    up.stop()


# ---- the `asks` flag is kept a minute, also in record mode ---------------------------------------

def install_full_slip(world, version):
    lines = "".join(f'  "{a}",\n' for a in hooks.SLIP_LINES)
    data = (f'helper = "{L}"\nversion = {version}\nkey = "{b64(world.helper_keys[L][1])}"\ncopy = "laptop"\n'
            f"allow = [\n{lines}]\n").encode()
    install_slip(Copy.open(world.laptop), data, keys.sign(world.owner, data))


def stale_flag_case(world, ups, monkeypatch, up_down):
    """Record mode; the slip gains the Ask lines after the session started; a minute and more passes."""
    install_slip_without(world, ASK_LINES, version=3)
    up = started(world, ups, "record")[0]
    assert cmd(world, "npm publish", mode="record") is None  # no Ask lines: not checked
    up.stop()
    install_full_slip(world, version=4)
    if not up_down:
        up = start(world, ups)
        assert up.call({"op": "start", "agent": "x", "person": None, "all": False})["asks"] is True
    real = hooks.time.time
    monkeypatch.setattr(hooks.time, "time", lambda: real() + 120)
    return up


def test_record_mode_sees_the_ask_lines_a_slip_gains_mid_session_after_a_minute(world, ups, monkeypatch):
    up = stale_flag_case(world, ups, monkeypatch, up_down=False)
    assert "This would publish something" in denied(cmd(world, "npm publish", mode="record"))
    assert len(asks(world)) == 1
    up.stop()


def test_record_mode_sees_the_ask_lines_when_up_is_down_after_a_minute(world, ups, monkeypatch):
    stale_flag_case(world, ups, monkeypatch, up_down=True)
    assert "This would publish something" in denied(cmd(world, "npm publish", mode="record"))
    lines = [json.loads(l)["request"]["request"] for l in (world.laptop / "pending.jsonl").read_text().splitlines()]
    assert len([r for r in lines if r.get("kind") == "Ask"]) == 1  # noted, taken in when `up` is back


def test_record_mode_still_refuses_when_up_does_not_answer_the_flag_refresh(world, ups, monkeypatch):
    """`up` is running but too slow to answer the `unheard` call: the folder read decides, the rights check is not skipped."""
    up = stale_flag_case(world, ups, monkeypatch, up_down=False)
    real = client.call

    def call(copy_dir, request, timeout=2.0):
        if request.get("op") in ("start", "unheard"):
            raise client.NoAnswer
        return real(copy_dir, request, timeout=timeout)
    monkeypatch.setattr(hooks.client, "call", call)
    assert "This would publish something" in denied(cmd(world, "npm publish", mode="record"))
    assert len(asks(world)) == 1
    up.stop()
