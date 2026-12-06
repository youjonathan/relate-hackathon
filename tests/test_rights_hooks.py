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

from gatekeeper import client, hooks
from gatekeeper import kinds as kinds_mod
import test_changes
from test_always_on import ENV, ups, wait_for  # noqa: F401
from test_changes import first
from test_codex_hooks import CS, bash, chook, project
from test_decided import install_slip_without
from test_hooks import (CHOICE_MATCH, SESSION, agent_id, claim, folder_of, hook, rows, sign, start,  # noqa: F401
                        started, world)

ASK_LINES = ("add Ask (action, match, what, at)", "link Agent ASKED Ask", "link Ask ABOUT Work")
STARTER = json.loads((Path(__file__).resolve().parent.parent / "kinds" / "rights-starter.json").read_text())
BEFORE_RIGHTS = Path(__file__).resolve().parent / "fixtures" / "team-before-rights.toml"
OTHER = "22222222-aaaa-bbbb-cccc-333333333333"


class Fake:
    """What the fake `rights` operation answers: the starter copy, and the answers a test puts in."""

    def __init__(self):
        self.who = {}
        self.answers = []
        self.unknown = False

    def rights(self):
        classes = [dict(c, who=self.who.get(c["key"], c["who"])) for c in STARTER["classes"]]
        return {"source": "signed", "id": "rights-laptop-r1", "lines": STARTER["lines"], "classes": classes}

    def answer(self, ask_id, answer, words="", at="2026-12-06T10:00:00Z", **more):
        self.answers = [a for a in self.answers if a["ask"] != ask_id] + [
            {"ask": ask_id, "answer": answer, "words": words, "at": at, **more}]


@pytest.fixture
def fake(monkeypatch):
    f = Fake()
    real = client.call

    def call(copy_dir, request, timeout=2.0):
        if request.get("op") == "rights":
            if f.unknown:
                return {"ok": False, "error": "unknown op 'rights'"}
            return {"ok": True, "rights": f.rights(), "answers": list(f.answers)}
        return real(copy_dir, request, timeout=timeout)
    monkeypatch.setattr(hooks.client, "call", call)
    monkeypatch.setattr(hooks, "RIGHTS_KEEP", 0)  # the rights are read at every call here
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    return f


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
    return hooks.run_hook(world.laptop, mode, test_changes.MAYA, json.dumps(data), program)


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
    for line in (f"{base} claim --copy {world.laptop} --session {SESSION} --choice choice-laptop-matching 'publish the release notes'",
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
                 "git push origin --delete old", "git push origin :old", "git branch -d old"):
        assert "delete something" in denied(cmd(world, text, cwd=repo)), text
    assert {a["action"] for a in asks(world)} == {"delete"}


def test_commenting_on_the_teams_own_repo_is_ordinary_but_on_another_repo_is_send(world, ups, fake):
    started(world, ups)
    repo = repo_with_remote(world, "git@github.com:Team/Mine.git")
    assert cmd(world, "gh pr comment 4 --body ok", cwd=repo) is None
    assert cmd(world, "gh pr comment 4 -R team/mine --body ok", cwd=repo) is None
    assert cmd(world, "gh issue comment https://github.com/TEAM/mine/issues/2 --body ok", cwd=repo) is None
    assert "send something to people" in denied(cmd(world, "gh pr comment 4 -R someone/else --body ok", cwd=repo))


def test_a_path_outside_the_working_folder_is_what_makes_rm_a_delete(world, ups, fake):
    started(world, ups)
    work = folder_of(world)
    for text in (f"rm -rf {work}/a b", "rm -rf ./x y/z", "rm -f /tmp/x /private/tmp/y", "find . -name '*.pyc' -delete", "rm"):
        assert cmd(world, text) is None, text
    for text in (f"rm -rf {work}/..", "rm -rf ~/stuff", "rm -rf /usr/local/x", "rm -rf $SOMEWHERE/x", "rm -rf ../elsewhere",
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
    fake.answer(ask, "always", "fine by me")
    assert ("always for this team. This kind of action (publish, pkg-publish) now passes for every helper."
            in told(post(world)))
    assert cmd(world, "npm publish") is None and cmd(world, "cargo publish --dry-run=no") is None
    fake.answers[0]["action"], fake.answers[0]["match"] = "publish", "pkg-publish"  # the answer names what it covers
    assert cmd(world, "npm publish", session=OTHER) is None  # for the team
    assert "send something" in denied(cmd(world, "mail x@y.z"))  # another class still asks
    assert len(asks(world)) == 2
    fake.answer(ask, "no", "stop that")  # a later answer to the same ask ends it
    fake.answers[0]["action"], fake.answers[0]["match"] = "publish", "pkg-publish"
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
    assert "publish something" in denied(cmd(world, "npm publish"))  # no answers are read from an older `up`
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


def test_a_slip_without_the_ask_lines_refuses_with_the_reason_and_writes_nothing(world, ups, fake):
    install_slip_without(world, ASK_LINES)
    started(world, ups)
    reason = denied(cmd(world, "npm publish"))
    assert "The team's rights keep that for a person, but no ask could be added to the queue (" in reason
    assert reason.endswith("Do not run it. Carry on with other work.")
    assert asks(world) == []
    again = denied(cmd(world, "npm publish"))  # said once
    assert "no ask could be added" not in again and again.startswith("This would publish something")
    assert asks(world) == []


def test_kinds_without_ask_refuse_the_same_way(tmp_path, monkeypatch, ups, fake):
    monkeypatch.setattr(test_changes, "TEAM_FILE", BEFORE_RIGHTS)
    assert "Ask" not in kinds_mod.load(BEFORE_RIGHTS).fields
    w = test_changes.World(tmp_path)
    try:
        install_slip_without(w, ASK_LINES, version=2)
        up = start(w, ups)
        sign(w, up, first())
        hook(w, "SessionStart", extra={"source": "startup"})
        assert "no ask could be added to the queue" in denied(cmd(w, "npm publish"))
        assert cmd(w, "ls") is None
        up.stop()
    finally:
        w.close_all()
