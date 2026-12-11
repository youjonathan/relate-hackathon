"""Someone already built that, the pure part (`alreadybuilt`): the switch, the manifests and the names in
them, what one edit added, the categories, which created files count as shared and the text a helper
hears. No graph here; the reads are in `tests/test_built_reads.py`."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from gatekeeper import alreadybuilt as ab
from gatekeeper import hooks, pins, room, runchange, switches, taking

ROOT = Path(__file__).resolve().parent.parent


# ---- the slip lines and the kinds ------------------------------------------------------------

def test_the_slip_lines_are_the_three_and_hooks_carries_them():
    assert ab.SLIP_LINES == ("add Dependency (name)", "link Work ADDED Dependency", "link Work CREATED File")
    from gatekeeper import giveback, notesrecords, design, partreport, productdrawing, runchange, signins
    tail = (len(room.SLIP_LINES) + len(taking.SLIP_LINES) + len(runchange.SLIP_LINES) + len(signins.SLIP_LINES) + len(giveback.SLIP_LINES)
            + len(notesrecords.SLIP_LINES) + len(pins.SLIP_LINES) + len(productdrawing.SLIP_LINES) + len(partreport.SLIP_LINES) + len(design.SLIP_LINES))
    assert hooks.SLIP_LINES[-3 - tail:-tail] == ab.SLIP_LINES   # room's lines, then taking's, the work list's, the Notes lines, pins' and the product drawing's, come last
    assert set(hooks._HOOK_SLIP_LINES) <= set(hooks.SLIP_LINES)


def test_the_team_kinds_have_the_dependency_and_its_two_links_outside_signed():
    from gatekeeper.kinds import load
    kinds = load(ROOT / "kinds" / "team.toml")
    assert kinds.fields["Dependency"] == ("name",) or list(kinds.fields["Dependency"]) == ["name"]
    assert kinds.named_by["Dependency"] == "name"
    assert ("Work", "Dependency") in kinds.links["ADDED"] and ("Work", "File") in kinds.links["CREATED"]
    assert "Dependency" not in kinds.signed_kinds


def test_the_old_team_file_upgrades_to_the_new_one_by_adding_only():
    from gatekeeper import kindsupgrade
    from gatekeeper.kinds import load
    old = load(ROOT / "tests" / "fixtures" / "team-before-already-built.toml")
    new = load(ROOT / "kinds" / "team.toml")
    assert kindsupgrade.problems(old, new) == []
    # the fixture is the team file before already-built alone; other builds merged since (Decided, Session, Ask, Rights, ...)
    # add their own lines on top, so only the lines of this build are counted
    added = [line for line in kindsupgrade.additions(old, new)
             if line.startswith(("new kind Dependency", "new link ADDED", "new link CREATED"))]
    assert len(added) == 3 and "Dependency" in added[0]
    assert any("ADDED" in line for line in added) and any("CREATED" in line for line in added)
    assert kindsupgrade.problems(new, old) != []


# ---- the switch ------------------------------------------------------------------------------

@pytest.fixture
def switch_file(tmp_path, monkeypatch):
    path = tmp_path / "switches.json"
    monkeypatch.setattr(switches, "FILE", path)
    monkeypatch.delenv("RELATE_SWITCHES_ON", raising=False)
    return path


def test_the_shipped_file_has_the_switch_off():
    assert json.loads((ROOT / "src" / "gatekeeper" / "app" / "switches.json").read_text())["built"] is False
    assert switches.FILE == ROOT / "src" / "gatekeeper" / "app" / "switches.json"


def test_off_in_the_file_and_no_env_is_off(switch_file):
    switch_file.write_text('{"research": false, "built": false}')
    assert ab.switched_on() is False


def test_the_file_can_switch_it_on(switch_file):
    switch_file.write_text('{"built": true}')
    assert ab.switched_on() is True


@pytest.mark.parametrize("value", ["built", "queue,built", " queue , built ", "built,"])
def test_the_env_names_it(switch_file, monkeypatch, value):
    switch_file.write_text('{"built": false}')
    monkeypatch.setenv("RELATE_SWITCHES_ON", value)
    assert ab.switched_on() is True


@pytest.mark.parametrize("value", ["queue", "", "builtin", "queue,decided"])
def test_the_env_naming_others_leaves_it_off(switch_file, monkeypatch, value):
    switch_file.write_text('{"built": false}')
    monkeypatch.setenv("RELATE_SWITCHES_ON", value)
    assert ab.switched_on() is False


@pytest.mark.parametrize("content", [None, "not json", "[1, 2]", '"built"', '{"built": "true"}'])
def test_a_file_that_cannot_be_read_or_is_no_object_is_off_unless_the_env_names_it(switch_file, monkeypatch, content):
    if content is not None:
        switch_file.write_text(content)
    assert ab.switched_on() is False
    monkeypatch.setenv("RELATE_SWITCHES_ON", "built")
    assert ab.switched_on() is True


# ---- manifests -------------------------------------------------------------------------------

@pytest.mark.parametrize("path,kind", [
    ("requirements.txt", "requirements"), ("api/requirements-dev.txt", "requirements"),
    ("requirements/base.txt", "requirements"), ("Requirements/dev.txt", "requirements"),
        ("a/Requirements/dev.txt", None), ("docs/requirements/judging.txt", None), ("requirements/a/b.txt", None),
    ("pyproject.toml", "pyproject"), ("web/package.json", "package"),
    ("notes.txt", None), ("requirements.md", None), ("package-lock.json", None), ("src/db.py", None), ("", None)])
def test_which_files_are_manifests(path, kind):
    assert ab.manifest_kind(path) == kind


REQS = """\
# the app
Flask==2.3.1  # the web part
flask_login>=0.6,<1 ; python_version >= "3.9"
requests[security]~=2.31
-r other.txt
-e ./local-package
--index-url https://example.com/simple
git+https://github.com/x/y.git#egg=y
https://example.com/pkg.whl
./vendored/thing
pkg @ https://example.com/pkg.tar.gz
Pillow
   SQLAlchemy[asyncio]   
"""


def test_requirements_text_gives_names_without_versions_extras_markers_or_options():
    assert ab.dependency_names("requirements.txt", REQS) == [
        "pypi:flask", "pypi:flask-login", "pypi:requests", "pypi:pillow", "pypi:sqlalchemy"]


def test_names_are_normalised():
    assert ab.dependency_names("requirements.txt", "Flask_Login\nZope.Interface\nA__b--c\n") == [
        "pypi:flask-login", "pypi:zope-interface", "pypi:a-b-c"]
    assert ab.normalise("pypi", "Flask_Login") == "pypi:flask-login"
    assert ab.normalise("npm", "@Clerk/NextJS") == "npm:@clerk/nextjs"


PYPROJECT = """\
[project]
name = "shop"
dependencies = ["Flask>=2", "requests[socks]; python_version<'3.13'", "mylib @ https://x/y.whl"]
[project.optional-dependencies]
dev = ["pytest>=8", "Black"]
docs = ["mkdocs"]
[dependency-groups]
lint = ["ruff"]
[tool.poetry.dependencies]
python = "^3.11"
django = "^5"
local = {path = "../local"}
gitdep = {git = "https://x/y.git"}
extra = {version = "^1", optional = true}
[tool.poetry.group.test.dependencies]
Hypothesis = "*"
[tool.poetry.dev-dependencies]
mypy = "*"
"""


def test_pyproject_gives_project_and_poetry_names():
    names = ab.dependency_names("pyproject.toml", PYPROJECT)
    assert set(names) == {"pypi:flask", "pypi:requests", "pypi:pytest", "pypi:black", "pypi:mkdocs", "pypi:ruff",
                          "pypi:django", "pypi:extra", "pypi:hypothesis", "pypi:mypy"}
    assert names[:2] == ["pypi:flask", "pypi:requests"]


PACKAGE = json.dumps({
    "name": "web", "dependencies": {"express": "^4", "@Clerk/nextjs": "^5", "local": "file:../local",
                                    "fork": "git+https://x/y.git", "gh": "github:a/b", "ws": "workspace:*"},
    "devDependencies": {"typescript": "^5"}, "peerDependencies": {"react": "*"},
    "optionalDependencies": {"fsevents": "*"}, "scripts": {"build": "tsc"}})


def test_package_json_gives_npm_names_from_the_four_tables():
    assert ab.dependency_names("web/package.json", PACKAGE) == [
        "npm:express", "npm:@clerk/nextjs", "npm:ws", "npm:typescript", "npm:react", "npm:fsevents"]


@pytest.mark.parametrize("path,text", [
    ("package.json", "{not json"), ("package.json", "[1,2]"), ("package.json", '{"dependencies": ["a"]}'),
    ("pyproject.toml", "[project\nname="), ("pyproject.toml", "project = 3"), ("pyproject.toml", "[project]\ndependencies = 5"),
    ("requirements.txt", ""), ("src/clipboard.py", "flask"), ("requirements.txt", None), ("package.json", 5)])
def test_a_file_that_cannot_be_read_gives_no_names_and_no_error(path, text):
    assert ab.dependency_names(path, text) == []


def test_more_than_200_names_are_cut_to_200():
    text = "".join(f"pkg{i}\n" for i in range(250))
    names = ab.dependency_names("requirements.txt", text)
    assert len(names) == 200 and names[0] == "pypi:pkg0" and names[-1] == "pypi:pkg199"
    big = json.dumps({"dependencies": {f"p{i}": "1" for i in range(300)}})
    assert len(ab.dependency_names("package.json", big)) == 200


# ---- what one edit added ---------------------------------------------------------------------

def edit(path="requirements.txt", **kw):
    return ab.added_dependencies(path, kw.pop("tool", "Edit"), kw.pop("tool_input", {}), kw.pop("tool_response", {}),
                                 kw.pop("current"), kw.pop("baseline", None))


def test_an_edit_adds_what_its_new_text_names():
    now = "flask\nsqlalchemy\nrequests\n"
    out = edit(tool_input={"old_string": "flask\n", "new_string": "flask\nsqlalchemy\n"}, current=now)
    assert out == ["pypi:sqlalchemy"]


def test_an_edit_that_changes_only_a_version_adds_nothing():
    now = "flask==3.0\nrequests\n"
    assert edit(tool_input={"old_string": "flask==2.0", "new_string": "flask==3.0"}, current=now) == []


def test_replace_all_puts_every_one_back():
    # two copies of the new text, both undone
    now = "flask\nredis\nredis\n"
    assert edit(tool_input={"old_string": "", "new_string": "redis\n", "replace_all": True}, current=now) == ["pypi:redis"]
    # undoing once leaves the other copy in "before", so it is not "added"
    assert edit(tool_input={"old_string": "", "new_string": "redis\n"}, current=now) == []


def test_multiedit_undoes_each_edit_in_reverse_order():
    step2 = "flask\nsqlalchemy\nrequests\npeewee\n"
    edits = [{"old_string": "flask\n", "new_string": "flask\nsqlalchemy\n"},
             {"old_string": "requests\n", "new_string": "requests\npeewee\n"}]
    assert edit(tool="MultiEdit", tool_input={"edits": edits}, current=step2) == ["pypi:peewee", "pypi:sqlalchemy"]
    # a later edit that works on the text an earlier one made
    chain = [{"old_string": "flask\n", "new_string": "flask\nfoo\n"}, {"old_string": "foo", "new_string": "bar"}]
    assert edit(tool="MultiEdit", tool_input={"edits": chain}, current="flask\nbar\n") == ["pypi:bar"]


def test_write_with_the_original_file_compares_with_it():
    out = edit(tool="Write", tool_input={"content": "x"}, tool_response={"type": "update", "originalFile": "flask\n"},
               current="flask\nredis\n")
    assert out == ["pypi:redis"]


def test_write_creating_a_file_adds_every_name_in_it():
    out = edit(tool="Write", tool_response={"type": "create", "originalFile": None}, current="flask\nredis\n")
    assert out == ["pypi:flask", "pypi:redis"]


def test_a_manifest_in_pyproject_and_package_json_works_the_same_way():
    now = json.dumps({"dependencies": {"pg": "^8", "express": "^4"}}, indent=2)
    out = ab.added_dependencies("package.json", "Write", {}, {"type": "update", "originalFile": json.dumps({"dependencies": {"express": "^4"}})}, now)
    assert out == ["npm:pg"]


def test_without_exact_input_the_baseline_stands_in():
    now = "flask\nsqlalchemy\n"
    assert edit(tool="Bash", current=now, baseline={"pypi:flask"}) == ["pypi:sqlalchemy"]
    assert edit(tool="Write", tool_response={}, current=now, baseline=["pypi:flask", "pypi:sqlalchemy"]) == []
    assert edit(tool="Bash", current=now) == ["pypi:flask", "pypi:sqlalchemy"]
    # an edit whose text cannot be found in the file falls back too
    out = edit(tool_input={"old_string": "a", "new_string": "gone"}, current=now, baseline={"pypi:flask"})
    assert out == ["pypi:sqlalchemy"]


def test_a_file_that_is_no_manifest_or_has_no_text_adds_nothing():
    assert ab.added_dependencies("src/clipboard.py", "Write", {}, {"type": "create"}, "flask") == []
    assert ab.added_dependencies("requirements.txt", "Write", {}, {"type": "create"}, None) == []


def test_git_head_text(tmp_path):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@e", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@e"}
    run = lambda *a: subprocess.run(["git", "-C", str(tmp_path), *a], check=True, capture_output=True, env=env)
    run("init", "-q")
    (tmp_path / "requirements.txt").write_text("flask\n")
    run("add", "."), run("commit", "-qm", "one")
    (tmp_path / "requirements.txt").write_text("flask\nredis\n")
    assert ab.git_head_text(tmp_path, "requirements.txt") == "flask\n"
    assert ab.git_head_text(tmp_path, "nothing.txt") is None
    assert ab.git_head_text(tmp_path / "missing", "requirements.txt") is None
    no_repo = tmp_path.parent / (tmp_path.name + "-no-repo")
    no_repo.mkdir()
    assert ab.git_head_text(no_repo, "requirements.txt") is None


# ---- categories ------------------------------------------------------------------------------

@pytest.mark.parametrize("name,category", [
    ("pypi:sqlalchemy", "database"), ("pypi:peewee", "database"), ("npm:@prisma/client", "database"),
    ("npm:pg", "database"), ("pypi:flask-login", "sign-in"), ("npm:passport", "sign-in"),
    ("npm:passport-google-oauth20", "sign-in"), ("npm:@clerk/nextjs", "sign-in"), ("npm:@auth0/auth0-react", "sign-in"),
    ("npm:supertokens-node", "sign-in"), ("npm:@kinde-oss/kinde-auth-nextjs", "sign-in"),
    ("pypi:flask", "web framework"), ("npm:express", "web framework"), ("pypi:httpx", "http client"),
    ("npm:axios", "http client"), ("pypi:plotly", "charts"), ("npm:@nivo/core", "charts"), ("npm:recharts", "charts"),
    ("pypi:pytest", None), ("npm:left-pad", None), ("npm:pg", "database"), ("pypi:pg", None), ("npm:passportx", None)])
def test_the_category_of_a_dependency(name, category):
    assert ab.category_of_dependency(name) == category


def test_the_table_has_five_categories_with_both_wordings():
    assert list(ab.CATEGORIES) == ["database", "sign-in", "web framework", "http client", "charts"]
    assert ab.CATEGORIES["database"]["helper"] == "a database library"
    assert ab.CATEGORIES["database"]["person"] == "the database"
    assert ab.CATEGORIES["sign-in"]["helper"] == "a sign-in library"
    assert ab.CATEGORIES["web framework"]["person"] == "the web server"
    assert ab.CATEGORIES["http client"]["helper"] == "an HTTP client"
    assert ab.CATEGORIES["charts"]["person"] == "charts"
    assert ab.UNKNOWN_WORDS == {"pypi": "a Python package", "npm": "an npm package"}


@pytest.mark.parametrize("path,category", [
    ("src/auth/login.py", "sign-in"), ("app/sign_in.tsx", "sign-in"), ("app/Sign-Up.tsx", None),
    ("src/oauth.py", "sign-in"), ("src/db.py", "database"), ("lib/Database.ts", "database"),
    ("db/seed.sql", "database"), ("src/migrations/0001.py", "database"), ("schema.sql", "database"),
    ("src/db_helpers.py", None), ("src/background_saver.py", None), ("src/clipboard.py", None), ("README.md", None),
    ("src/authors.py", None), ("src/server/http.py", None)])
def test_the_category_of_a_file(path, category):
    assert ab.category_of_file(path) == category


@pytest.mark.parametrize("path,same_part,why", [
    ("src/laptop_link_view.py", False, None), ("src/laptop_link_view.py", True, "same part"),
    ("src/db.py", False, "category"), ("src/db.py", True, "same part"),
    ("src/config.py", False, "common"), ("src/utils/strings.py", False, "common"), ("settings.py", False, "common"),
    ("src/shared/x.ts", False, "common"), ("Dockerfile", False, "common"), ("docker-compose.yml", False, "common"),
    ("web/vite.config.ts", False, "common"), ("next.config.mjs", False, "common"), ("tailwind.config.js", False, "common"),
    ("app/.env.example", False, "common"), ("tsconfig.json", False, "common"), ("Makefile", False, "common"),
    ("src/configuration.py", False, None), ("src/background_saver.py", False, None), ("src/auth/login.py", False, "category")])
def test_which_created_files_count_as_shared(path, same_part, why):
    assert ab.shared_why(path, same_part) == why


# ---- the text --------------------------------------------------------------------------------

EMMA = {"agent": "agent-laptop-a", "agent_name": "shop-1a2b3c4d", "person": "Emma"}


def dep(name="sqlalchemy", key=None, manager="pypi", parts=("Laptop link",), **who):
    return {"key": key or f"dep:dependency-{name}:agent-laptop-a", "dep": f"dependency-{name}", "name": name,
            "manager": manager, **{**EMMA, **who}, "parts": list(parts), "at": "2026-12-06T10:00:00Z"}


def new_file(path="src/db.py", key=None, parts=("Laptop link",), **who):
    return {"key": key or f"new:file-{path}", "file": f"file-{path}", "path": path, **{**EMMA, **who},
            "parts": list(parts), "at": "2026-12-06T10:01:00Z", "why": "category"}


def same_file(path="src/clipboard.py", key=None, mine=("History",), parts=("Laptop link",), **who):
    return {"key": key or f"file:file-{path}:agent-laptop-a", "file": f"file-{path}", "path": path, "mine": list(mine),
            **{**EMMA, **who}, "parts": list(parts), "at": "2026-12-06T10:02:00Z"}


def thing(name, kind="dependency"):
    return {"thing": f"{kind}-{name}", "name": name, "kind": kind}


def same_kind(key="same:database:work-a|work-b", cat="database", mine=None, theirs=None):
    mine = mine or {"work": "work-b", "things": [thing("peewee")], "parts": ["History"]}
    theirs = theirs or {"work": "work-a", "things": [thing("sqlalchemy")], **EMMA, "parts": ["Laptop link"]}
    return {"key": key, "category": cat, "mine": mine, "theirs": theirs, "at": "2026-12-06T10:03:00Z"}


def facts(**kw):
    return {"dependencies": [], "files": [], "same_file": [], "same_kind": [], **kw}


def test_the_designs_example_block_exactly():
    f2 = facts(same_kind=[same_kind()], same_file=[same_file()], dependencies=[dep()], files=[new_file()])
    text, keys = ab.block(f2, [])
    assert text == (
        "From the team's other helpers since this helper last heard:\n"
        '- Your task, History, added "peewee", and Emma\'s helper "shop-1a2b3c4d" (for Laptop link) added '
        '"sqlalchemy": both are database libraries. A person on the team is asked whether they are the same thing.\n'
        '- Your task, History, changes "src/clipboard.py", which Emma\'s helper "shop-1a2b3c4d" (for Laptop link) also changes.\n'
        '- "src/db.py" was created by Emma\'s helper "shop-1a2b3c4d" for Laptop link.')
    # the library is said in the same-kind line, so its own fact is counted as told, with no line
    assert keys == [same_kind()["key"], same_file()["key"], new_file()["key"], dep()["key"]]


def test_the_cap_shows_four_and_counts_the_rest_by_kind():
    f = facts(dependencies=[dep(f"lib{i}", key=f"dep:{i}") for i in range(4)],
              files=[new_file(f"src/f{i}.py", key=f"new:{i}") for i in range(5)])
    text, keys = ab.block(f, [])
    lines = text.splitlines()
    assert len(lines) == 1 + 4 + 1
    assert lines[-1] == "- And 5 more: 5 files."
    assert len(keys) == 9 and set(keys) == {f"dep:{i}" for i in range(4)} | {f"new:{i}" for i in range(5)}
    mixed = facts(same_kind=[same_kind(key="s1"), same_kind(key="s2"), same_kind(key="s3")],
                  same_file=[same_file(key="f1"), same_file(key="f2"), same_file(key="f3")],
                  dependencies=[dep(key="d1")], files=[new_file(key="n1"), new_file("src/b.py", key="n2")])
    text, keys = ab.block(mixed, [])
    assert text.splitlines()[-1] == "- And 5 more: 2 shared files, 1 library and 2 files."
    one = ab.block(facts(dependencies=[dep(key=f"d{i}") for i in range(5)]), [])[0]
    assert one.splitlines()[-1] == "- And 1 more: 1 library."


def test_nine_facts_are_four_lines_and_and_5_more():
    f = facts(dependencies=[dep(f"l{i}", key=f"d{i}") for i in range(6)], files=[new_file(f"s/{i}.py", key=f"n{i}") for i in range(3)])
    text, keys = ab.block(f, [])
    assert len(text.splitlines()) == 6 and text.splitlines()[-1].startswith("- And 5 more: ")
    assert len(keys) == 9


def test_told_keys_are_left_out_and_nothing_new_is_no_block():
    f = facts(dependencies=[dep(key="d1"), dep("other", key="d2")], files=[new_file(key="n1")])
    text, keys = ab.block(f, ["d1", "n1"])
    assert keys == ["d2"] and '"other"' in text and '"sqlalchemy"' not in text
    assert ab.block(f, ["d1", "d2", "n1"]) == (None, [])
    assert ab.block(facts(), []) == (None, [])
    assert ab.block({}, []) == (None, [])
    text, keys = ab.block(facts(dependencies=[dep(key="same"), dep("again", key="same")]), set())
    assert keys == ["same"]


def test_max_lines_can_be_set():
    f = facts(dependencies=[dep(f"l{i}", key=f"d{i}") for i in range(3)])
    text, keys = ab.block(f, [], max_lines=2)
    assert len(text.splitlines()) == 1 + 2 + 1 and text.splitlines()[-1] == "- And 1 more: 1 library."


def test_a_long_path_is_cut_by_quoted_and_a_title_passes_through_plain():
    path = "src/" + "deep/" * 60 + "file.py"
    text, _ = ab.block(facts(files=[new_file(path)]), [])
    line = text.splitlines()[1]
    assert hooks.quoted(path) in line and len(hooks.quoted(path)) <= 44 and "…" in line
    nasty = new_file(parts=("Re\nmind\x00ers",), agent_name='sh"op\n-1', person="Pri\tya")
    text, _ = ab.block(facts(files=[nasty]), [])
    assert "\n" not in text.splitlines()[1] and "Re mind ers" in text and 'helper "sh\'op -1"' in text and "Pri ya's helper" in text


def test_variants_no_person_no_parts_several_parts():
    text, _ = ab.block(facts(dependencies=[dep(person=None, parts=())]), [])
    assert text.splitlines()[1] == '- "sqlalchemy", a database library, was added by the helper "shop-1a2b3c4d".'
    text, _ = ab.block(facts(dependencies=[dep(parts=("Laptop link", "History"))]), [])
    assert text.splitlines()[1].endswith('"shop-1a2b3c4d" for Laptop link and History.')
    text, _ = ab.block(facts(dependencies=[dep(parts=("A", "B", "C"))]), [])
    assert text.splitlines()[1].endswith("for A, B and C.")
    text, _ = ab.block(facts(same_file=[same_file(mine=("A", "B"), person=None, parts=())]), [])
    assert text.splitlines()[1] == '- Your tasks, A and B, change "src/clipboard.py", which the helper "shop-1a2b3c4d" also changes.'
    text, _ = ab.block(facts(same_file=[same_file(mine=())]), [])
    assert text.splitlines()[1].startswith('- Your work changes "src/clipboard.py", which Emma')


def test_a_name_stored_in_lower_case_starts_with_a_capital():
    text, _ = ab.block(facts(dependencies=[dep(person="emma")]), [])
    assert text.splitlines()[1] == '- "sqlalchemy", a database library, was added by Emma\'s helper "shop-1a2b3c4d" for Laptop link.'
    text, _ = ab.block(facts(dependencies=[dep(person="McKay")]), [])
    assert "McKay's helper" in text


def test_unknown_libraries_get_the_managers_words():
    text, _ = ab.block(facts(dependencies=[dep("left-pad", manager="npm"), dep("tiny", key="k2")]), [])
    assert '"left-pad", an npm package, was added' in text and '"tiny", a Python package, was added' in text


def test_a_created_file_in_an_entry_and_a_library_and_file_entry():
    mine = {"work": "w1", "things": [thing("src/auth/login.py", "file")], "parts": ["History"]}
    theirs = {"work": "w2", "things": [thing("src/signin.tsx", "file")], **EMMA, "parts": []}
    line = ab.block(facts(same_kind=[same_kind(cat="sign-in", mine=mine, theirs=theirs)]), [])[0].splitlines()[1]
    assert line.startswith('- Your task, History, created "src/auth/login.py", and Emma\'s helper "shop-1a2b3c4d" '
                           'created "src/signin.tsx": both are about sign-in.')
    lib = {"work": "w2", "things": [thing("flask-login")], **EMMA, "parts": ["Laptop link"]}
    line = ab.block(facts(same_kind=[same_kind(cat="sign-in", mine=mine, theirs=lib)]), [])[0].splitlines()[1]
    assert ('created "src/auth/login.py", and Emma\'s helper "shop-1a2b3c4d" (for Laptop link) added "flask-login": '
            'both are about sign-in.') in line
    db = same_kind(cat="database")
    assert "both are database libraries" in ab.block(facts(same_kind=[db]), [])[0]
    assert "both are about the database" in ab.block(facts(same_kind=[same_kind(
        cat="database", mine={**db["mine"], "things": [thing("src/db.py", "file")]})]), [])[0]
    several = same_kind(mine={**db["mine"], "parts": ["A", "B"]})
    assert "Your tasks, A and B, added " in ab.block(facts(same_kind=[several]), [])[0]


def test_one_side_with_several_things_names_two_then_and_n_more():
    mine = {"work": "w1", "things": [thing("peewee"), thing("src/db.py", "file")], "parts": ["History"]}
    theirs = {"work": "w2", "things": [thing("sqlalchemy"), thing("alembic"), thing("pymongo"), thing("redis")],
              **EMMA, "parts": ["Laptop link"]}
    line = ab.block(facts(same_kind=[same_kind(mine=mine, theirs=theirs)]), [])[0].splitlines()[1]
    assert line == ('- Your task, History, added "peewee" and created "src/db.py", and Emma\'s helper '
                    '"shop-1a2b3c4d" (for Laptop link) added "sqlalchemy" and "alembic" and 2 more: both are about the database. '
                    'A person on the team is asked whether they are the same thing.')


# ---- light imports ---------------------------------------------------------------------------

def test_importing_the_module_pulls_in_nothing_that_reads_the_graph():
    code = ("import sys; import gatekeeper.alreadybuilt; "
            "print(sorted(m for m in sys.modules if m.split('.')[-1] in ('pagedata','mcp','sorting','builtstate')))")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT,
                          env={**os.environ, "PYTHONPATH": str(ROOT / "src")})
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "[]"


# ---- review round 1 --------------------------------------------------------------------------

def test_a_prose_line_in_a_requirements_file_gives_no_name():
    prose = "Teams must demo live\nProjects use Relate\nSubmit by Friday.\n"
    assert ab.dependency_names("requirements/judging.txt", prose) == []
    assert ab.dependency_names("requirements.txt", prose) == []
    real = "flask>=2\nrequests [socks] >= 2\nsqlalchemy\nattrs ; python_version>'3'\nold (>=1.0)\nfoo @ https://x/y.whl\n"
    assert ab.dependency_names("requirements/dev.txt", real) == ["pypi:flask", "pypi:requests", "pypi:sqlalchemy",
                                                                 "pypi:attrs", "pypi:old"]
    assert ab.dependency_names("docs/requirements/dev.txt", real) == []


def test_git_head_text_reads_a_folder_below_the_repos_top(tmp_path):
    top = tmp_path / "repo"
    (top / "app").mkdir(parents=True)
    (top / "app" / "requirements.txt").write_text("flask\n")
    (top / "requirements.txt").write_text("top\n")
    subprocess.run(["git", "init", "-q", "-b", "main", str(top)], check=True)
    subprocess.run(["git", "-C", str(top), "add", "."], check=True)
    subprocess.run(["git", "-C", str(top), "-c", "user.name=t", "-c", "user.email=t@e.x", "commit", "-qm", "x"], check=True)
    assert ab.git_head_text(top / "app", "requirements.txt") == "flask\n"
    assert ab.git_head_text(top, "requirements.txt") == "top\n"


def test_a_manifest_is_read_up_to_the_cap_only(tmp_path, monkeypatch):
    big = tmp_path / "requirements.txt"
    big.write_text("flask\n" + "x" * 50)
    monkeypatch.setattr(ab, "TEXT_MAX", 20)
    reads = []
    real_open = open

    def spy(*a, **k):
        f = real_open(*a, **k)
        if str(a[0]).endswith("requirements.txt"):
            orig = f.read
            f.read = lambda n=-1: (reads.append(n), orig(n))[1]
        return f
    monkeypatch.setattr("builtins.open", spy)

    class R:
        folder = tmp_path
        data = {}
        codex = False
    assert ab._added_to(R, "requirements.txt", {}) == []
    assert reads and all(isinstance(n, int) and 0 < n <= 21 for n in reads), reads


def test_the_things_on_the_other_side_of_a_same_kind_line_have_no_line_of_their_own():
    sk = same_kind()
    their_dep = dep("sqlalchemy", key="dep:dependency-sqlalchemy:agent-laptop-a")
    other = dep("redis", key="dep:dependency-redis:agent-laptop-a")
    text, keys = ab.block(facts(same_kind=[sk], dependencies=[their_dep, other]), [])
    assert text.count("sqlalchemy") == 1 and '"redis", ' in text
    assert their_dep["key"] in keys and other["key"] in keys and sk["key"] in keys
    # the next step says nothing more about it
    assert ab.block(facts(same_kind=[sk], dependencies=[their_dep]), keys) == (None, [])
    # also when the same-kind entry is only counted in "And N more"
    many = [same_kind(key=f"s{i}", theirs={"work": "w", "things": [thing(f"lib{i}")], **EMMA, "parts": []})
            for i in range(5)]
    deps = [dep("lib4", key="dep:dependency-lib4:agent-laptop-a")]
    text, keys = ab.block(facts(same_kind=many, dependencies=deps), [])
    # that pair names nothing, so its library is not covered: it is counted in "And N more" with the pair
    assert "And 2 more: 1 pair and 1 library." in text and deps[0]["key"] in keys and "was added by" not in text
    # a created file is covered by its `new:` key
    f = new_file("src/db.py", key="new:file-src/db.py")
    sk = same_kind(theirs={"work": "w", "things": [{"thing": "file-src/db.py", "name": "src/db.py", "kind": "file"}], **EMMA,
                           "parts": []})
    text, keys = ab.block(facts(same_kind=[sk], files=[f]), [])
    assert "was created by" not in text and f["key"] in keys


def test_a_same_kind_line_marks_told_only_the_things_it_names_and_the_rest_are_said_in_their_own_lines():
    theirs_things = [thing("psycopg"), thing("pymongo"), thing("sqlalchemy"), thing("src/db.py", "file")]
    sk = same_kind(theirs={"work": "w", "things": theirs_things, **EMMA, "parts": ["Laptop link"]})
    deps = [dep(n, key=f"dep:dependency-{n}:agent-laptop-a") for n in ("psycopg", "pymongo", "sqlalchemy")]
    f = new_file("src/db.py", key="new:file-src/db.py")
    every = facts(same_kind=[sk], dependencies=deps, files=[f])
    text, keys = ab.block(every, [])
    lines = text.splitlines()[1:]
    assert len(lines) == 3 and 'added "psycopg" and "pymongo" and 2 more' in lines[0]
    assert lines[1].startswith('- "sqlalchemy", a database library, was added by')
    assert lines[2].startswith('- "src/db.py" was created by')
    assert deps[0]["key"] in keys and deps[1]["key"] in keys     # named in the line: told
    assert ab.block(every, keys) == (None, [])                   # each once
    # the named two are marked told by the line, the others are not
    assert ab._covered_keys(sk) == [deps[0]["key"], deps[1]["key"]]
    # a pair only in "And N more" marks none of its things told: they are said in their own lines later
    many = [same_kind(key=f"s{i}", theirs={"work": "w", "things": [thing(f"lib{i}")], **EMMA, "parts": []})
            for i in range(5)]
    d = dep("lib4", key="dep:dependency-lib4:agent-laptop-a")
    text, keys = ab.block(facts(same_kind=many, dependencies=[d]), [], max_lines=4)
    assert "And 2 more" in text and d["key"] in keys
    shown_text, shown_keys = ab.block(facts(same_kind=many[:1] + [many[4]], dependencies=[d]), [], max_lines=1)
    assert "lib4" not in shown_text.split("And")[0] and d["key"] in shown_keys
    assert ab._covered_keys(many[4]) == [d["key"]]  # it would cover it only if its line were shown


def test_a_signup_file_is_no_file_word_and_pairing_asks_the_files_own_name_only():
    assert ab.category_of_file("app/Sign-Up.tsx") is None and ab.category_of_file("src/auth/signup.py") == "sign-in"
    assert ab.category_of_file("src/db/pins.py") == "database"          # folder rule: told as shared
    assert ab.category_of_file("src/db/pins.py", folder=False) is None  # pairing: own name only
    assert ab.category_of_file("src/auth.py", folder=False) == "sign-in"
    assert ab.shared_why("src/db/pins.py", False) == "category"
