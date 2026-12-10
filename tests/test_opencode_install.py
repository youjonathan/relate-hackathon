"""The OpenCode plugin's install (`install --shared --opencode`, docs/hooks.md): `.opencode/plugins/relate.ts` is a
byte copy of `src/gatekeeper/opencode/relate.ts`, a file the person commits like `.relate-hook`; the clone's kit file
(which the plugin reads) is written as for the other programs. No OpenCode runs here and no model is called."""

import json
from pathlib import Path

from gatekeeper import hooks
from test_hooks import cli, git, world  # noqa: F401  (the `world` fixture)
from test_shared_hooks import commit_all, install, repo_with_commit

SOURCE = Path(hooks.__file__).resolve().parent / "opencode" / "relate.ts"
PLUGIN = ".opencode/plugins/relate.ts"
EXCLUDE = "/.opencode/relate-hooks/"


def excludes(repo):
    f = repo / ".git" / "info" / "exclude"
    return f.read_text().splitlines() if f.exists() else []


def status(repo):
    return hooks.status_of(repo)["opencode"]


def test_a_shared_install_with_opencode_writes_the_plugin_and_the_exclude_line(world):
    repo = repo_with_commit(world.tmp)
    done = install(repo, world, "tell", "--shared", "--opencode")
    assert done.returncode == 0, done.stderr
    assert (repo / PLUGIN).read_bytes() == SOURCE.read_bytes()
    assert excludes(repo).count(EXCLUDE) == 1
    assert f"wrote {PLUGIN}" in done.stdout
    assert PLUGIN in done.stdout.split("commit these")[1].splitlines()[0]  # the person is told to commit it
    assert "no approval step" in done.stdout
    kit = hooks.read_kit(repo)
    assert kit["RELATE_MODE"] == "tell" and kit["RELATE_COPY"] == str(world.laptop.resolve())  # the plugin reads this


def test_installing_twice_changes_nothing(world):
    repo = repo_with_commit(world.tmp)
    install(repo, world, "tell", "--shared", "--opencode")
    commit_all(repo)
    before = (repo / PLUGIN).read_bytes(), excludes(repo)
    again = install(repo, world, "tell", "--shared", "--opencode")
    assert again.returncode == 0, again.stderr
    assert ((repo / PLUGIN).read_bytes(), excludes(repo)) == before
    assert f"wrote {PLUGIN}" not in again.stdout
    assert git("status", "--porcelain", cwd=repo) == ""


def test_status_says_current_then_an_older_copy_then_not_installed(world):
    repo = repo_with_commit(world.tmp)
    assert status(repo) == {"installed": False, "current": False, "path": PLUGIN}
    install(repo, world, "tell", "--shared", "--opencode")
    assert status(repo) == {"installed": True, "current": True, "path": PLUGIN}
    assert hooks.opencode_plugin_current(repo) is True
    (repo / PLUGIN).write_text((repo / PLUGIN).read_text() + "// edited\n")
    assert status(repo) == {"installed": True, "current": False, "path": PLUGIN}
    assert hooks.opencode_plugin_current(repo) is False
    out = cli("status", str(repo), cwd=repo).stdout
    assert "OpenCode plugin installed (an older copy)" in out and "OpenCode: 1 of 1 working folders have the plugin" in out
    install(repo, world, "tell", "--shared", "--opencode")  # a new install brings the older copy up to date
    assert status(repo)["current"] is True
    assert "OpenCode plugin installed (current)" in cli("status", str(repo), cwd=repo).stdout
    cli("uninstall", str(repo), cwd=repo)
    assert status(repo) == {"installed": False, "current": False, "path": PLUGIN}


def test_uninstall_removes_ours_and_leaves_opencodes_own_files(world):
    repo = repo_with_commit(world.tmp)
    install(repo, world, "tell", "--shared", "--opencode")
    own = {".opencode/package.json": '{"dependencies": {}}\n', ".opencode/package-lock.json": "{}\n",
           ".opencode/.gitignore": "node_modules\n", ".opencode/plugins/mine.ts": "// mine\n"}
    for rel, text in own.items():
        (repo / rel).write_text(text)
    done = cli("uninstall", str(repo), cwd=repo)
    assert done.returncode == 0, done.stderr
    assert not (repo / PLUGIN).exists() and EXCLUDE not in excludes(repo)
    assert f"deleted {PLUGIN}" in done.stdout and PLUGIN in done.stdout.split("commit the removal:")[1]
    assert {rel: (repo / rel).read_text() for rel in own} == own  # nothing of OpenCode's or the person's own is touched
    assert hooks.read_kit(repo) is None


def test_uninstall_takes_out_the_folders_it_made_when_nothing_else_is_there(world):
    repo = repo_with_commit(world.tmp)
    install(repo, world, "tell", "--shared", "--opencode")
    cli("uninstall", str(repo), cwd=repo)
    assert not (repo / ".opencode").exists()


def test_a_plugin_file_that_is_not_ours_is_never_replaced_or_deleted(world):
    repo = repo_with_commit(world.tmp)
    (repo / ".opencode" / "plugins").mkdir(parents=True)
    (repo / PLUGIN).write_text("export default {}\n")
    refused = install(repo, world, "tell", "--shared", "--opencode")
    assert refused.returncode == 1 and "not ours" in refused.stderr
    assert (repo / PLUGIN).read_text() == "export default {}\n"
    assert not (repo / ".claude" / "settings.json").exists() and hooks.read_kit(repo) is None  # nothing else was changed
    assert status(repo)["installed"] is False
    done = cli("uninstall", str(repo), cwd=repo)
    assert (repo / PLUGIN).read_text() == "export default {}\n" and f"left {PLUGIN} (it is not ours)" in done.stdout


def test_without_opencode_nothing_in_dot_opencode_is_written(world):
    repo = repo_with_commit(world.tmp)
    done = install(repo, world, "tell", "--shared")
    assert done.returncode == 0, done.stderr
    assert not (repo / ".opencode").exists() and EXCLUDE not in excludes(repo)
    assert status(repo)["installed"] is False
    assert "OpenCode" not in done.stdout


def test_install_with_opencode_but_not_shared_is_refused_and_changes_nothing(world):
    repo = repo_with_commit(world.tmp)
    done = install(repo, world, "tell", "--opencode")
    assert done.returncode == 1 and "--shared" in done.stderr and "kit file" in done.stderr
    assert not (repo / ".opencode").exists() and not (repo / ".claude").exists()
    assert hooks.read_kit(repo) is None


def test_claude_codes_and_codexs_shared_files_are_the_same_with_and_without_opencode(world):
    plain = repo_with_commit(world.tmp, "plain")
    withit = repo_with_commit(world.tmp, "withit")
    install(plain, world, "tell", "--shared", "--codex")
    install(withit, world, "tell", "--shared", "--codex", "--opencode")
    for rel in (".relate-hook", ".claude/settings.json", ".codex/hooks.json"):
        assert (plain / rel).read_bytes() == (withit / rel).read_bytes(), rel
    assert json.loads((withit / ".claude/settings.json").read_text()) == json.loads((plain / ".claude/settings.json").read_text())
    assert [x for x in excludes(withit) if x != EXCLUDE] == excludes(plain)


def test_the_programs_with_hooks_include_opencode_and_run_takes_the_same_ones():
    assert hooks.PROGRAMS == ("claude-code", "codex", "opencode") and hooks.RUN_PROGRAMS == hooks.PROGRAMS


def test_the_shared_status_line_names_the_plugin(world):
    repo = repo_with_commit(world.tmp)
    install(repo, world, "tell", "--shared", "--opencode")
    lines = hooks.shared_status([repo])
    assert any("OpenCode: the plugin with this clone's kit file" in line for line in lines)
    (hooks.common_dir(repo) / hooks.KIT_NAME).unlink()
    assert any("OpenCode: the plugin is here but this clone has no kit file" in line for line in hooks.shared_status([repo]))


# ---- the two gaps the `--program opencode` build found ---------------------------------------------

def test_session_work_reads_an_opencode_sessions_state_folder(tmp_path):
    from gatekeeper import questionhooks
    state = tmp_path / ".opencode" / "relate-hooks"
    state.mkdir(parents=True)
    (state / f"{hooks.sha16('ses_x')}.json").write_text(json.dumps({"work": {"id": "work-laptop-1"}}))
    assert questionhooks.session_work(tmp_path, "ses_x") == "work-laptop-1"
    assert questionhooks.session_work(tmp_path, "ses_other") is None


def test_an_opencode_patch_that_adds_a_file_counts_as_a_file_it_made(tmp_path):
    from types import SimpleNamespace
    from gatekeeper import alreadybuilt
    patch = "*** Begin Patch\n*** Add File: src/new.py\n+x = 1\n*** End Patch\n"
    for program, codex, opencode in (("opencode", False, True), ("codex", True, False)):
        for key in ("patch", "patchText"):   # OpenCode's apply_patch names its text `patchText`
            run = SimpleNamespace(codex=codex, opencode=opencode, folder=tmp_path, cwd=tmp_path,
                                  data={"tool_name": "apply_patch", "tool_input": {key: patch}})
            assert alreadybuilt._patch_added(run) == ["src/new.py"], (program, key)
            assert alreadybuilt._created(run, ["src/new.py", "src/old.py"]) == ["src/new.py"], (program, key)
    claude = SimpleNamespace(codex=False, opencode=False, folder=tmp_path, cwd=tmp_path,
                             data={"tool_name": "apply_patch", "tool_input": {"patch": patch}})
    assert alreadybuilt._patch_added(claude) == []
