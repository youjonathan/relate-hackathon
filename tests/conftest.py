import atexit
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

# No test, and no process a test starts, may open a browser on the machine (start.open_in_browser).
os.environ["RELATE_NO_BROWSER"] = "1"
# a stand-in load reading for the switch laptop_slots: a busy test machine never makes a run take nothing; a test of the
# load line gives its own reading (tests/test_laptop_slots.py)
os.environ["RELATE_TEST_LOAD"] = "0"

# No test, and no process a test starts, may write the demo tests' lock files into the real home: one temporary
# folder for the whole session, set here so every `up` a test starts inherits it (test_always_on.ENV copies this
# environment).
_LOCK_DIR = Path(tempfile.mkdtemp(prefix="demo-tests-locks-"))
atexit.register(shutil.rmtree, _LOCK_DIR, ignore_errors=True)
os.environ["RELATE_DEMO_TESTS_DIR"] = str(_LOCK_DIR / "demo-tests")


# No test, and no process a test starts, may run the real `codex` (it would read ~/.codex): a stub `codex`
# that does nothing is first on the PATH of every test and of every program a test starts (test_always_on.ENV
# copies this environment). A test that needs a recording `codex` puts its own in front.
_STUB_DIR = Path(tempfile.mkdtemp(prefix="stub-codex-"))
atexit.register(shutil.rmtree, _STUB_DIR, ignore_errors=True)
if os.name == "nt":  # a .cmd is what a PATH lookup finds on Windows (PATHEXT)
    (_STUB_DIR / "codex.cmd").write_text("@echo stub codex: no test runs the real codex 1>&2\r\n@exit /b 0\r\n")
else:
    (_STUB_DIR / "codex").write_text("#!/bin/sh\necho 'stub codex: no test runs the real codex' >&2\nexit 0\n")
    (_STUB_DIR / "codex").chmod(0o755)
os.environ["PATH"] = f"{_STUB_DIR}{os.pathsep}{os.environ.get('PATH', '')}"


# No test, and no process a test starts, may run the real `claude` for an answer (src/gatekeeper/claudecode.py): the
# command it runs is a stub that says `auth status` is not signed in and fails anything else. A test that needs Claude
# Code puts tests/claude_standin.py there instead (RELATE_ASSISTANT_CLAUDE).
_STUB_CLAUDE = _STUB_DIR / "claude-stub"
if os.name == "nt":  # no shell script runs there: a Python stub, named with forward slashes because the command is split like a POSIX line
    _STUB_CLAUDE = _STUB_DIR / "claude-stub.py"
    _STUB_CLAUDE.write_text("import sys\n"
                            "if sys.argv[1:2] == ['auth']:\n    print('{\"loggedIn\": false}')\n    sys.exit(1)\n"
                            "print('stub claude: no test runs the real claude', file=sys.stderr)\nsys.exit(1)\n")
    os.environ["RELATE_ASSISTANT_CLAUDE"] = f'"{Path(sys.executable).as_posix()}" "{_STUB_CLAUDE.as_posix()}"'
else:
    _STUB_CLAUDE.write_text("#!/bin/sh\n"
                            "if [ \"$1\" = \"auth\" ]; then echo '{\"loggedIn\": false}'; exit 1; fi\n"
                            "echo 'stub claude: no test runs the real claude' >&2\nexit 1\n")
    _STUB_CLAUDE.chmod(0o755)
    os.environ["RELATE_ASSISTANT_CLAUDE"] = str(_STUB_CLAUDE)

# No test may post to the real Anthropic address: the default is a closed local port. A test that wants a server sets
# its own `RELATE_ANTHROPIC_URL` (monkeypatch), which wins.
os.environ.setdefault("RELATE_ANTHROPIC_URL", "http://127.0.0.1:9/")


@pytest.fixture(autouse=True)
def _no_held_key(monkeypatch):
    """A page server built in the test process moves its made-up key into `assistant._HELD_KEY` (`hold_key`); no later
    test may see it. Every test starts with none, and monkeypatch puts the old value back."""
    from gatekeeper import assistant
    monkeypatch.setattr(assistant, "_HELD_KEY", "")


@pytest.fixture
def store(tmp_path):
    from gatekeeper.store import Store  # not at the top: a module that is not Windows-ready must not stop every test file from loading
    s = Store.open(tmp_path / "store")
    try:
        yield s
    finally:
        s.close()


@pytest.fixture
def make_store(tmp_path):
    """Open any number of fresh stores; all are closed at the end."""
    from gatekeeper.store import Store
    opened = []

    def make():
        s = Store.open(tmp_path / f"store{len(opened)}")
        opened.append(s)
        return s

    yield make
    for s in opened:
        s.close()


def _switches_off(monkeypatch, tmp_path_factory, *names):
    from test_always_on import ENV

    from gatekeeper import switches
    folder = tmp_path_factory.mktemp("switches-off")
    shipped = json.loads(switches.FILE.read_text(encoding="utf-8"))
    (folder / "switches.json").write_text(json.dumps({**shipped, **{n: False for n in names}}), encoding="utf-8")
    (folder / "sitecustomize.py").write_text(
        "import pathlib\nfrom gatekeeper import switches\n"
        f"switches.FILE = pathlib.Path({str(folder / 'switches.json')!r})\n", encoding="utf-8")
    monkeypatch.setitem(ENV, "PYTHONPATH", f"{folder}{os.pathsep}{ENV['PYTHONPATH']}")
    monkeypatch.setitem(ENV, "RELATE_SWITCHES_ON", "")
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    monkeypatch.setattr(switches, "FILE", folder / "switches.json")


@pytest.fixture
def off(monkeypatch, tmp_path_factory):
    """The `talk` switch off, every other switch as the shipped file has it, for this process and for every `up`,
    hook and command a test starts through `test_always_on.ENV`: a `sitecustomize` first on their PYTHONPATH reads the
    switches from a file of the test's own. A test that checks the off case of `talk` uses this and does not rely on
    the shipped file; one that needs another switch off too uses `decided_off` or says so itself."""
    _switches_off(monkeypatch, tmp_path_factory, "talk")


@pytest.fixture
def options_off(monkeypatch, tmp_path_factory):
    """The `pins_options` switch off, every other switch as the shipped file has it, the same way as `off` does for `talk`.
    A test that checks the off case of the design options uses this and does not rely on the shipped file."""
    _switches_off(monkeypatch, tmp_path_factory, "pins_options")


@pytest.fixture
def options_off_later(monkeypatch, tmp_path_factory):
    """The same as `options_off`, as a function a test calls part way through (after it checked the on case)."""
    return lambda: _switches_off(monkeypatch, tmp_path_factory, "pins_options")


@pytest.fixture
def decided_off(monkeypatch, tmp_path_factory):
    """The `decided` switch off, every other switch as the shipped file has it, the same way as `off` does for `talk`.
    A test that needs both off asks for `off` and `decided_off` together (the second file wins, so it sets both)."""
    _switches_off(monkeypatch, tmp_path_factory, "decided")


@pytest.fixture
def invite_off(monkeypatch, tmp_path_factory):
    """The `invite` switch off, every other switch as the shipped file has it, the same way as `off` does for `talk`."""
    _switches_off(monkeypatch, tmp_path_factory, "invite")


@pytest.fixture
def join_paths_off(monkeypatch, tmp_path_factory):
    """The `join_paths` switch off, every other switch as the shipped file has it, the same way as `off` does for `talk`."""
    _switches_off(monkeypatch, tmp_path_factory, "join_paths")


@pytest.fixture
def team_calls_off(monkeypatch, tmp_path_factory):
    """The `team_calls` switch off, every other switch as the shipped file has it, the same way as `off` does for `talk`."""
    _switches_off(monkeypatch, tmp_path_factory, "team_calls")


@pytest.fixture
def pins_off(monkeypatch, tmp_path_factory):
    """The `pins` switch off, every other switch as the shipped file has it, the same way as `off` does for `talk`."""
    _switches_off(monkeypatch, tmp_path_factory, "pins")


@pytest.fixture
def product_drawn_off(monkeypatch, tmp_path_factory):
    """The `product_drawn` switch off, every other switch as the shipped file has it, the same way as `pins_off` does for `pins`."""
    _switches_off(monkeypatch, tmp_path_factory, "product_drawn")


@pytest.fixture
def tabs_seven_off(monkeypatch, tmp_path_factory):
    """The `tabs_seven` switch off, every other switch as the shipped file has it, the same way as `product_drawn_off` does for `product_drawn`."""
    _switches_off(monkeypatch, tmp_path_factory, "tabs_seven")


@pytest.fixture
def product_live_off(monkeypatch, tmp_path_factory):
    """The `product_live` switch off, every other switch as the shipped file has it, the same way as `product_drawn_off` does for `product_drawn`."""
    _switches_off(monkeypatch, tmp_path_factory, "product_live")


@pytest.fixture
def invite_talk_off(monkeypatch, tmp_path_factory):
    """The `invite_talk` switch off, every other switch as the shipped file has it, the same way as `off` does for `talk`."""
    _switches_off(monkeypatch, tmp_path_factory, "invite_talk")


@pytest.fixture
def demo_tests_off(monkeypatch, tmp_path_factory):
    """The `demo_tests` switch off, every other switch as the shipped file has it, the same way as `off` does for `talk`."""
    _switches_off(monkeypatch, tmp_path_factory, "demo_tests")


@pytest.fixture
def overnight_off(monkeypatch, tmp_path_factory):
    """The `overnight` switch off, every other switch as the shipped file has it, the same way as `off` does for `talk`."""
    _switches_off(monkeypatch, tmp_path_factory, "overnight")


@pytest.fixture
def laptop_slots_off(monkeypatch, tmp_path_factory):
    """The `laptop_slots` switch off (no slots, no load line, no clean-up after a crash), every other switch as shipped."""
    _switches_off(monkeypatch, tmp_path_factory, "laptop_slots")


@pytest.fixture
def orchestrator_decides_off(monkeypatch, tmp_path_factory):
    """The `orchestrator_decides` switch off (the settings form, "Who takes <part>?" and the Agents screen as before), every other switch as the shipped file has it."""
    _switches_off(monkeypatch, tmp_path_factory, "orchestrator_decides")


@pytest.fixture
def runner_next_off(monkeypatch, tmp_path_factory):
    """The `runner_next` switch off (a missing `--parts` is an error again), every other switch as the shipped file has it."""
    _switches_off(monkeypatch, tmp_path_factory, "runner_next")


@pytest.fixture
def done_checks_off(monkeypatch, tmp_path_factory):
    """The `done_checks` switch off, every other switch as the shipped file has it, the same way as `off` does for `talk`."""
    _switches_off(monkeypatch, tmp_path_factory, "done_checks")


@pytest.fixture
def notes_writer_off(monkeypatch, tmp_path_factory):
    """The `notes_writer` switch off, every other switch as the shipped file has it, the same way as `off` does for `talk`."""
    _switches_off(monkeypatch, tmp_path_factory, "notes_writer")


@pytest.fixture
def fresh_helper_off(monkeypatch, tmp_path_factory):
    """The `fresh_helper` switch off, every other switch as the shipped file has it, the same way as `off` does for `talk`."""
    _switches_off(monkeypatch, tmp_path_factory, "fresh_helper")


def needs_overnight_on(module_name: str) -> bool:
    """The All-Nighter's own test modules (every one but `test_overnight_switch`, which sets the switch itself) work with the
    `overnight` switch on, whatever the shipped file says."""
    return (module_name.startswith("test_overnight_") and module_name != "test_overnight_switch") \
        or module_name in ("test_agentroutes", "test_screen_agents")


@pytest.fixture(autouse=True)
def all_nighter_tests_have_the_switch_on(request, monkeypatch):
    """In an All-Nighter test module `overnight` is added to `RELATE_SWITCHES_ON` in this process and in
    `test_always_on.ENV` (for the programs a test starts), so the tests pass whether the shipped file says false or true."""
    if not needs_overnight_on(request.module.__name__.rsplit(".", 1)[-1]):
        return
    from test_always_on import ENV
    for env in (ENV, os.environ):
        names = [n for n in env.get("RELATE_SWITCHES_ON", "").split(",") if n.strip()]
        monkeypatch.setitem(env, "RELATE_SWITCHES_ON", ",".join(names + ["overnight"]))


def reads_the_real_keychain_item(module_name: str) -> bool:
    """The All-Nighter's test modules never read the real Keychain item: `tests/test_overnight_*.py` and `tests/test_agentroutes.py`."""
    return module_name.startswith("test_overnight_") or module_name == "test_agentroutes"


def never_asked_for_the_default(asked: list) -> None:
    from gatekeeper.overnight import safety
    assert safety.claude_token.SERVICE not in asked, "a test read the real Keychain item (the default service)"


@pytest.fixture(autouse=True)
def all_nighter_tests_never_read_the_real_keychain(request, monkeypatch):
    """In an All-Nighter test module the stored-token service is a made-up name that holds nothing, and a read
    of the real default service fails the test that made it. Other modules are left as they are."""
    if not reads_the_real_keychain_item(request.module.__name__.rsplit(".", 1)[-1]):
        yield None
        return
    from gatekeeper.overnight import safety
    claude_token = safety.claude_token
    monkeypatch.setenv(claude_token.SERVICE_ENV, "relate-all-nighter-test-holds-nothing")
    monkeypatch.setattr(safety, "_token", safety._UNSET)
    asked, real_name = [], claude_token.service_name

    def guarded_service_name(service=None):
        found = real_name(service)
        asked.append(found)
        if found == claude_token.SERVICE:  # raised here, before `security find-generic-password` can run
            raise AssertionError("a test is about to read the real Keychain item (the default service)")
        return found

    monkeypatch.setattr(claude_token, "service_name", guarded_service_name)
    yield asked  # the guard's own test reads and clears it
    never_asked_for_the_default(asked)


@pytest.fixture
def no_double_take_off(monkeypatch, tmp_path_factory):
    """The `no_double_take` switch off (a second claim on a held part is recorded as before), every other switch as the
    shipped file has it, the same way as `off` does for `talk`."""
    _switches_off(monkeypatch, tmp_path_factory, "no_double_take")


@pytest.fixture
def wake_off(monkeypatch, tmp_path_factory):
    """The `wake` switch off, every other switch as the shipped file has it, the same way as `off` does for `talk`."""
    _switches_off(monkeypatch, tmp_path_factory, "wake")


_TEAM_FILE = Path(__file__).resolve().parent.parent / "kinds" / "team.toml"
_UNSIGNED_DIR = Path(tempfile.mkdtemp(prefix="unsigned-team-"))
atexit.register(shutil.rmtree, _UNSIGNED_DIR, ignore_errors=True)


def unsigned_team_kinds() -> Path:
    """A copy of kinds/team.toml without its [signed] table, so tests of other rules (add-only,
    ids, named kinds, sync) can still add Ideas, Versions and their links through a slip.
    Tests of the [signed] table itself use kinds/team.toml."""
    text = _TEAM_FILE.read_text()
    cut = text.index("\n# what only a person's signed change of mind may write")
    path = _UNSIGNED_DIR / "team.toml"
    path.write_text(text[:cut] + "\n")
    return path


# The quick set: whole test modules, listed by file name. A builder runs `pytest -m quick` plus its own
# test files at every merge (a test file named on the command line also counts as quick); the default `pytest` run is still every test.
# The list is the core safety checks: signatures, permission slips, refusals, replay at start and rebuild,
# and sync arrival.
QUICK_MODULES = {
    "test_actions.py", "test_assistant.py", "test_changes.py", "test_clashes.py", "test_committed_store.py", "test_copy.py", "test_cypher.py",
    "test_demo_statements.py",
    "test_gatekeeper.py", "test_github_sign.py", "test_github_slips.py", "test_githubkeys.py",
    "test_keys.py", "test_kinds.py", "test_kinds_files.py", "test_labels.py",
    "test_name.py", "test_passkeys.py", "test_permissions.py", "test_permissions_fixes.py",
    "test_records.py", "test_refusal_graph.py", "test_schema.py", "test_slips.py", "test_store.py",
    "test_slip_sharing.py", "test_sync.py", "test_team_records.py",
    "test_webreplay.py", "test_web_answers.py", "test_web_event.py",
}


def _named_test_files(config):
    """The test files named on the command line (`x.py`, `./x.py`, an absolute path or `x.py::name`)."""
    base = Path(config.invocation_params.dir)
    named = set()
    for arg in config.invocation_params.args:
        if str(arg).startswith("-"):
            continue
        path = (base / str(arg).split("::", 1)[0]).resolve()
        if path.is_file():
            named.add(path)
    return named


def pytest_configure(config):
    # A file named on the command line limits what pytest collects, so with `-m quick` the quick modules
    # are added to the arguments next to it.
    named = _named_test_files(config)
    if named and "quick" in (config.option.markexpr or ""):
        here = Path(__file__).resolve().parent
        for module in sorted(QUICK_MODULES):
            if here / module not in named:
                config.args.append(str(here / module))


def pytest_collection_modifyitems(config, items):
    named = _named_test_files(config)
    for item in items:
        if item.path.name in QUICK_MODULES or item.path.resolve() in named:
            item.add_marker(pytest.mark.quick)
    # `realtime` tests stay out of every run that does not name them in its -m expression. (pyproject.toml
    # has no default -m, because a second `-m quick` on the command line would replace it.)
    if "realtime" in (config.option.markexpr or ""):
        return
    kept = [i for i in items if i.get_closest_marker("realtime") is None]
    if len(kept) != len(items):
        config.hook.pytest_deselected(items=[i for i in items if i not in kept])
        items[:] = kept


@pytest.fixture
def judge_path_off(monkeypatch, tmp_path_factory):
    """The `judge_path` switch off, every other switch as the shipped file has it, the same way as `off` does for `talk`."""
    _switches_off(monkeypatch, tmp_path_factory, "judge_path")


@pytest.fixture
def work_list_off(monkeypatch, tmp_path_factory):
    """The `work_list` switch off, every other switch as the shipped file has it, the same way as `off` does for `talk`."""
    _switches_off(monkeypatch, tmp_path_factory, "work_list")


@pytest.fixture
def part_reports_off(monkeypatch, tmp_path_factory):
    """The `part_reports` switch off, every other switch as the shipped file has it, the same way as `off` does for `talk`."""
    _switches_off(monkeypatch, tmp_path_factory, "part_reports")
