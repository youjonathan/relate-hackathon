"""Someone already built that: what a helper hears of the team's other helpers' libraries and files.

The pure part (no graph, no Relate): the switch, the dependency names in a project's manifests and
which ones one edit added, the five categories ("the same kind of thing"), which created files count
as shared, and the text a helper hears. A hook run imports this module, so it stays light: it
imports `hooks` and nothing that reads the graph (`builtstate` does that).
"""

import fnmatch
import hashlib
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

from . import hooks

SWITCH = "built"
SWITCHES_FILE = Path(__file__).parent / "app" / "switches.json"
SWITCHES_ENV = "RELATE_SWITCHES_ON"

# the slip lines the laptop's helper needs to record a library and the file a piece of work made
SLIP_LINES = ("add Dependency (name)", "link Work ADDED Dependency", "link Work CREATED File")

NAMES_MAX = 200  # the most dependency names read from one manifest
GIT_WAIT = 5.0   # seconds `git show` may take


def switched_on() -> bool:
    """Whether the `built` switch is on: the file's line, or the name in `RELATE_SWITCHES_ON`; a file
    that cannot be read, or is not an object, switches nothing on (the rule of `pageserver.switches`)."""
    on = False
    try:
        found = json.loads(SWITCHES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        found = {}
    if isinstance(found, dict):
        on = found.get(SWITCH) is True
    for name in os.environ.get(SWITCHES_ENV, "").split(","):
        if name.strip() == SWITCH:
            on = True
    return on


# ---- manifests and dependency names ----------------------------------------------------------

def manifest_kind(path) -> str | None:
    """`requirements`, `pyproject` or `package` for a manifest's path, else None. A requirements file
    is `requirements*.txt` in any folder, or a `.txt` directly in a `requirements/` folder at the top of
    the working folder (`path` is relative to it)."""
    parts = [p for p in str(path).replace("\\", "/").split("/") if p]
    if not parts:
        return None
    base = parts[-1].lower()
    if base == "pyproject.toml":
        return "pyproject"
    if base == "package.json":
        return "package"
    if base.endswith(".txt") and (base.startswith("requirements") or (len(parts) == 2 and parts[0].lower() == "requirements")):
        return "requirements"
    return None


def normalise(manager: str, name: str) -> str:
    """`pypi:flask-login` for `Flask_Login` (PEP 503: runs of `-`, `_` and `.` become one `-`);
    npm names are only lower-cased."""
    name = name.strip().lower()
    if manager == "pypi":
        name = re.sub(r"[-_.]+", "-", name)
    return f"{manager}:{name}"


_PEP508_NAME = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)\s*(.*)$")
# after the name only extras, a version operator, `;`, `@`, `#`, a continuation, an option or the end may follow
_AFTER_NAME = re.compile(r"^(\[[^\]]*\]\s*)?($|[=<>!~;@#(\\]|--)")


def _requirement_name(spec) -> str | None:
    """The package name of one requirement line (`Flask[async]>=2 ; python_version>'3'`), or None for
    anything that is not a plain name: options (`-r`, `-e`), URLs, paths, `name @ url`."""
    if not isinstance(spec, str):
        return None
    line = re.sub(r"(^|\s)#.*$", "", spec).strip()
    if not line or line.startswith(("-", ".", "/", "~")) or "://" in line.split(";")[0]:
        return None
    found = _PEP508_NAME.match(line)
    if not found:
        return None
    name, rest = found.groups()
    if not _AFTER_NAME.match(rest):  # a line of prose, not a requirement
        return None
    if rest.startswith("@") or re.match(r"^\[[^\]]*\]\s*@", rest) or "/" in name:
        return None
    return name


def _from_requirements(text: str) -> list[str]:
    return [n for n in (_requirement_name(line) for line in text.splitlines()) if n]


def _from_pyproject(text: str) -> list[str]:
    data = tomllib.loads(text)
    names: list = []
    project = data.get("project") if isinstance(data.get("project"), dict) else {}
    for spec in project.get("dependencies") or []:
        names.append(_requirement_name(spec))
    optional = project.get("optional-dependencies")
    for group in (optional.values() if isinstance(optional, dict) else ()):
        for spec in group if isinstance(group, list) else ():
            names.append(_requirement_name(spec))
    groups = data.get("dependency-groups")
    for group in (groups.values() if isinstance(groups, dict) else ()):
        for spec in group if isinstance(group, list) else ():
            names.append(_requirement_name(spec))
    tool = data.get("tool") if isinstance(data.get("tool"), dict) else {}
    poetry = tool.get("poetry") if isinstance(tool.get("poetry"), dict) else {}
    tables = [poetry.get("dependencies"), poetry.get("dev-dependencies")]
    poetry_groups = poetry.get("group")
    for group in (poetry_groups.values() if isinstance(poetry_groups, dict) else ()):
        tables.append(group.get("dependencies") if isinstance(group, dict) else None)
    for table in tables:
        if not isinstance(table, dict):
            continue
        for name, value in table.items():
            if name.lower() == "python":
                continue
            if isinstance(value, dict) and any(k in value for k in ("path", "git", "url")):
                continue
            names.append(name)
    return [n for n in names if n]


_NPM_SECTIONS = ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies")
_NPM_NOT_A_NAME = ("file:", "link:", "git+", "git:", "http:", "https:", "github:", "gitlab:", "bitbucket:",
                   "./", "../", "/", "~/")


def _from_package(text: str) -> list[str]:
    data = json.loads(text)
    names: list = []
    for section in _NPM_SECTIONS if isinstance(data, dict) else ():
        table = data.get(section)
        if not isinstance(table, dict):
            continue
        for name, value in table.items():
            if isinstance(value, str) and value.strip().startswith(_NPM_NOT_A_NAME):
                continue
            names.append(name)
    return names


def dependency_names(path, text) -> list[str]:
    """The dependencies a manifest names, as `<manager>:<name>` in the order found (each once, at most
    200). A path that is not a manifest, or text that cannot be parsed, gives no names, never an error."""
    kind = manifest_kind(path)
    if kind is None or not isinstance(text, str):
        return []
    manager = "npm" if kind == "package" else "pypi"
    try:
        raw = {"requirements": _from_requirements, "pyproject": _from_pyproject, "package": _from_package}[kind](text)
    except Exception:  # a manifest that does not parse names nothing
        return []
    out: list[str] = []
    for name in raw:
        if not isinstance(name, str) or not name.strip():
            continue
        full = normalise(manager, name)
        if full not in out:
            out.append(full)
        if len(out) >= NAMES_MAX:
            break
    return out


def _undo(text: str, old, new, replace_all: bool) -> str | None:
    """`text` with one edit taken back (`new` put back to `old`), or None when it cannot be told."""
    if not isinstance(old, str) or not isinstance(new, str) or not new or new not in text:
        return None
    return text.replace(new, old) if replace_all else text.replace(new, old, 1)


def before_text(tool_name, tool_input, tool_response, current_text) -> str | None:
    """The manifest's text before the call, where the hook's input says it exactly (Claude Code's
    Edit, MultiEdit and Write); None when it does not (the caller then uses a baseline)."""
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    tool_response = tool_response if isinstance(tool_response, dict) else {}
    if not isinstance(current_text, str):
        return None
    if tool_name == "Edit":
        return _undo(current_text, tool_input.get("old_string"), tool_input.get("new_string"),
                     tool_input.get("replace_all") is True)
    if tool_name == "MultiEdit":
        edits = tool_input.get("edits")
        if not isinstance(edits, list) or not edits:
            return None
        text = current_text
        for edit in reversed(edits):
            if not isinstance(edit, dict):
                return None
            text = _undo(text, edit.get("old_string"), edit.get("new_string"), edit.get("replace_all") is True)
            if text is None:
                return None
        return text
    if tool_name == "Write":
        if tool_response.get("type") == "create":
            return ""
        original = tool_response.get("originalFile")
        return original if isinstance(original, str) else None
    return None


def added_dependencies(path, tool_name, tool_input, tool_response, current_text, baseline=None) -> list[str]:
    """The dependency names one call added to a manifest: the names in `current_text` minus the names
    before the call, sorted. The text before is exact where the hook's input carries it (see
    `before_text`); otherwise `baseline` (an iterable of names: git's HEAD version of the file plus the
    names this session last saw in it) stands in, best effort. A path that is not a manifest gives []."""
    if manifest_kind(path) is None or not isinstance(current_text, str):
        return []
    before = before_text(tool_name, tool_input, tool_response, current_text)
    now = set(dependency_names(path, current_text))
    if before is not None:
        return sorted(now - set(dependency_names(path, before)))
    return sorted(now - set(baseline or ()))


def git_head_text(folder, rel) -> str | None:
    """The text of `rel` (relative to `folder`, which may be below the repo's top) at git's HEAD, or None on any failure (no git, no repo, no such
    file at HEAD, longer than a few seconds)."""
    try:
        done = subprocess.run(["git", "--no-optional-locks", "-C", str(folder), "show", f"HEAD:./{rel}"],
                              capture_output=True, text=True, timeout=GIT_WAIT)
    except Exception:
        return None
    return done.stdout if done.returncode == 0 else None


# ---- the five categories ---------------------------------------------------------------------

# category -> its helper words (one library, several libraries), its person words, the dependency names
# in it (`manager:name`; a name ending in `*` is a prefix) and the file words
CATEGORIES = {
    "database": {
        "helper": "a database library", "plural": "database libraries", "person": "the database",
        "deps": ("pypi:sqlalchemy", "pypi:sqlmodel", "pypi:peewee", "pypi:pony", "pypi:tortoise-orm", "pypi:psycopg",
                 "pypi:psycopg2", "pypi:psycopg2-binary", "pypi:asyncpg", "pypi:pymysql", "pypi:mysqlclient",
                 "pypi:mysql-connector-python", "pypi:pymongo", "pypi:motor", "pypi:mongoengine", "pypi:beanie",
                 "pypi:redis", "pypi:aiosqlite", "pypi:duckdb", "pypi:supabase", "pypi:neo4j", "pypi:relate-db",
                 "npm:pg", "npm:mysql2", "npm:mysql", "npm:better-sqlite3", "npm:sqlite3", "npm:sqlite",
                 "npm:mongodb", "npm:mongoose", "npm:prisma", "npm:@prisma/client", "npm:drizzle-orm",
                 "npm:typeorm", "npm:sequelize", "npm:knex", "npm:kysely", "npm:@supabase/supabase-js",
                 "npm:redis", "npm:ioredis", "npm:neo4j-driver", "npm:@libsql/client",
                 "npm:@neondatabase/serverless", "npm:dexie"),
        "files": ("db", "database", "schema", "migrations")},
    "sign-in": {
        "helper": "a sign-in library", "plural": "sign-in libraries", "person": "sign-in",
        "deps": ("pypi:authlib", "pypi:flask-login", "pypi:flask-security", "pypi:flask-jwt-extended",
                 "pypi:django-allauth", "pypi:social-auth-app-django", "pypi:python-social-auth",
                 "pypi:fastapi-users", "pypi:oauthlib", "pypi:requests-oauthlib", "pypi:msal",
                 "npm:next-auth", "npm:@auth/core", "npm:passport", "npm:passport-*", "npm:@clerk/*",
                 "npm:@auth0/*", "npm:lucia", "npm:better-auth", "npm:supertokens-*", "npm:@kinde-oss/*"),
        "files": ("auth", "login", "signin", "oauth", "authentication")},
    "web framework": {
        "helper": "a web framework", "plural": "web frameworks", "person": "the web server",
        "deps": ("pypi:flask", "pypi:fastapi", "pypi:django", "pypi:starlette", "pypi:quart", "pypi:sanic",
                 "pypi:tornado", "pypi:bottle", "pypi:litestar", "pypi:falcon",
                 "npm:express", "npm:koa", "npm:fastify", "npm:hono", "npm:@nestjs/core"),
        "files": ()},
    "http client": {
        "helper": "an HTTP client", "plural": "HTTP clients", "person": "calling other services",
        "deps": ("pypi:requests", "pypi:httpx", "pypi:aiohttp",
                 "npm:axios", "npm:got", "npm:node-fetch", "npm:ky", "npm:superagent", "npm:undici"),
        "files": ()},
    "charts": {
        "helper": "a chart library", "plural": "chart libraries", "person": "charts",
        "deps": ("pypi:matplotlib", "pypi:plotly", "pypi:altair", "pypi:bokeh",
                 "npm:recharts", "npm:chart.js", "npm:react-chartjs-2", "npm:d3", "npm:plotly.js", "npm:echarts",
                 "npm:apexcharts", "npm:victory", "npm:@nivo/*"),
        "files": ()},
}

_EXACT = {name: cat for cat, row in CATEGORIES.items() for name in row["deps"] if not name.endswith("*")}
_PREFIXES = tuple((name[:-1], cat) for cat, row in CATEGORIES.items() for name in row["deps"] if name.endswith("*"))
_FILE_WORDS = tuple((word, cat) for cat, row in CATEGORIES.items() for word in row["files"])
UNKNOWN_WORDS = {"pypi": "a Python package", "npm": "an npm package"}


def category_of_dependency(name) -> str | None:
    """The category of a dependency written `<manager>:<name>`, or None."""
    name = str(name or "").strip().lower()
    if name in _EXACT:
        return _EXACT[name]
    for prefix, cat in _PREFIXES:
        if name.startswith(prefix):
            return cat
    return None


def _squash(word: str) -> str:
    return re.sub(r"[-_.\s]+", "", word.lower())


def _stem_and_parent(path) -> tuple[str, str]:
    parts = [p for p in str(path).replace("\\", "/").split("/") if p]
    base = parts[-1] if parts else ""
    stem = base.rsplit(".", 1)[0] if "." in base.lstrip(".") else base
    return _squash(stem), _squash(parts[-2]) if len(parts) > 1 else ""


def category_of_file(path, folder: bool = True) -> str | None:
    """The category of a file: its name without the extension, or (with `folder`) its parent folder's
    name, is one of the category's file words (lower case, with `-`, `_`, `.` and spaces removed).
    Pairing two helpers' files asks with `folder` false: only the file's own name says what it is."""
    stem, parent = _stem_and_parent(path)
    for word, cat in _FILE_WORDS:
        if word in (stem, parent if folder else stem):
            return cat
    return None


# ---- which created files count as shared -----------------------------------------------------

COMMON_WORDS = ("config", "settings", "constants", "utils", "util", "helpers", "common", "shared", "lib",
                "core", "types")
COMMON_FILES = ("Dockerfile", "docker-compose.yml", "docker-compose.yaml", "compose.yaml", "compose.yml",
                "Makefile", ".env.example", "tsconfig.json")
COMMON_PATTERNS = ("vite.config.*", "next.config.*", "tailwind.config.*")


def is_common_file(path) -> bool:
    base = str(path).replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    if base in COMMON_FILES or any(fnmatch.fnmatchcase(base, p) for p in COMMON_PATTERNS):
        return True
    stem, parent = _stem_and_parent(path)
    return stem in COMMON_WORDS or parent in COMMON_WORDS


def shared_why(path, same_part: bool) -> str | None:
    """Why a file another helper created is told to this helper: `same part` (their work serves a part
    this helper's work serves), `category` (the file has a category), `common` (a config-like file),
    or None (not told)."""
    if same_part:
        return "same part"
    if category_of_file(path):
        return "category"
    if is_common_file(path):
        return "common"
    return None


# ---- what a helper hears ---------------------------------------------------------------------

HEADING = "From the team's other helpers since this helper last heard:"
MORE_WORDS = {"same_kind": ("pair", "pairs"), "same_file": ("shared file", "shared files"),
              "dependencies": ("library", "libraries"), "files": ("file", "files")}
ORDER = ("same_kind", "same_file", "dependencies", "files")


def _list(words: list[str]) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def _titles(parts) -> list[str]:
    return [t for t in (hooks.plain(p) for p in (parts or [])) if t]


def _who(agent_name, person) -> str:
    if person:
        return f"{hooks.person_name(person)}'s helper {hooks.quoted(agent_name)}"
    return f"the helper {hooks.quoted(agent_name)}"


def _for(parts) -> str:
    titles = _titles(parts)
    return f" for {_list(titles)}" if titles else ""


def _paren_for(parts) -> str:
    titles = _titles(parts)
    return f" (for {_list(titles)})" if titles else ""


def _mine(parts, verb_one: str, verb_many: str) -> str:
    """`Your task, Shift tables, changes`, `Your tasks, A and B, change`, `Your work changes`."""
    titles = _titles(parts)
    if not titles:
        return f"Your work {verb_one}"
    if len(titles) == 1:
        return f"Your task, {titles[0]}, {verb_one}"
    return f"Your tasks, {_list(titles)}, {verb_many}"


def _thing_is_file(thing: dict) -> bool:
    kind = thing.get("kind")
    if kind in ("file", "dependency"):
        return kind == "file"
    return str(thing.get("thing", "")).startswith("file")


NAMES_SHOWN = 2  # the most things named on one side of a same-kind line


def _things(side: dict) -> str:
    """`added "a" and created "b"` for one side of a same-kind entry: the verb follows the kind of
    thing, at most two things are named, then `and N more`."""
    things = side.get("things") or []
    shown, rest = things[:NAMES_SHOWN], things[NAMES_SHOWN:]
    parts: list[tuple[str, list[str]]] = []
    for t in shown:
        verb = "created" if _thing_is_file(t) else "added"
        if parts and parts[-1][0] == verb:
            parts[-1][1].append(hooks.quoted(t.get("name")))
        else:
            parts.append((verb, [hooks.quoted(t.get("name"))]))
    text = " and ".join(f"{verb} {' and '.join(names)}" for verb, names in parts)
    return f"{text} and {len(rest)} more" if rest else text


def _dependency_line(fact: dict) -> str:
    manager = fact.get("manager") or "pypi"
    cat = category_of_dependency(f"{manager}:{str(fact.get('name', '')).lower()}")
    words = CATEGORIES[cat]["helper"] if cat else UNKNOWN_WORDS.get(manager, "a package")
    return (f"{hooks.quoted(fact.get('name'))}, {words}, was added by "
            f"{_who(fact.get('agent_name'), fact.get('person'))}{_for(fact.get('parts'))}.")


def _file_line(fact: dict) -> str:
    return (f"{hooks.quoted(fact.get('path'))} was created by "
            f"{_who(fact.get('agent_name'), fact.get('person'))}{_for(fact.get('parts'))}.")


def _same_file_line(fact: dict) -> str:
    return (f"{_mine(fact.get('mine'), 'changes', 'change')} {hooks.quoted(fact.get('path'))}, which "
            f"{_who(fact.get('agent_name'), fact.get('person'))}{_paren_for(fact.get('parts'))} also changes.")


def _same_kind_line(fact: dict) -> str:
    mine, theirs = fact.get("mine") or {}, fact.get("theirs") or {}
    row = CATEGORIES.get(fact.get("category"))
    every = [t for side in (mine, theirs) for t in side.get("things") or []]
    if row and every and not any(_thing_is_file(t) for t in every):
        ending = f"both are {row['plural']}"
    elif row:
        ending = f"both are about {row['person']}"
    else:
        ending = "both are the same kind of thing"
    return (f"{_mine(mine.get('parts'), _things(mine), _things(mine))}, and "
            f"{_who(theirs.get('agent_name'), theirs.get('person'))}{_paren_for(theirs.get('parts'))} "
            f"{_things(theirs)}: {ending}. "
            f"A person on the team is asked whether they are the same thing.")


_LINES = {"same_kind": _same_kind_line, "same_file": _same_file_line,
          "dependencies": _dependency_line, "files": _file_line}


def _covered_keys(fact: dict) -> list[str]:
    """The keys of the `dependencies` and `files` facts about the things a same-kind line names on the
    other side (at most `NAMES_SHOWN`); the others are said in lines of their own."""
    theirs = fact.get("theirs") or {}
    out = []
    for t in (theirs.get("things") or [])[:NAMES_SHOWN]:
        if _thing_is_file(t):
            out.append(f"new:{t.get('thing')}")
        else:
            out.append(f"dep:{t.get('thing')}:{theirs.get('agent')}")
    return out


def block(facts, told, max_lines: int = 4) -> tuple[str | None, list[str]]:
    """The text a helper hears, and the keys it counts (shown or in "And N more", to be marked told).
    `facts` is what `builtstate.facts_for` returns; `told` the keys already told. Order: same kind, same
    file, dependencies, files, each as given (newest first). A heading, at most `max_lines` fact lines,
    then one "And N more: ..." line with counts by kind. No new facts: `(None, [])`."""
    told = set(told or ())
    seen = set(told)
    fresh: list[tuple[str, dict]] = []
    covered: list[str] = []
    for name in ORDER:
        for fact in (facts or {}).get(name) or []:
            key = fact.get("key")
            if key is None or key in seen:
                continue
            seen.add(key)
            fresh.append((name, fact))
            # the things this line names are said in it: no line of their own (a pair that only lands
            # in "And N more" names nothing, so it covers nothing)
            if name == "same_kind" and len(fresh) <= max_lines:
                for key in _covered_keys(fact):
                    if key not in seen:
                        seen.add(key)
                        covered.append(key)
    if not fresh:
        return None, []
    shown, rest = fresh[:max_lines], fresh[max_lines:]
    lines = [f"- {_LINES[name](fact)}" for name, fact in shown]
    if rest:
        counts = []
        for name in ORDER:
            n = sum(1 for kind, _ in rest if kind == name)
            if n:
                one, many = MORE_WORDS[name]
                counts.append(f"{n} {one if n == 1 else many}")
        lines.append(f"- And {len(rest)} more: {_list(counts)}.")
    return "\n".join([HEADING, *lines]), [fact["key"] for _, fact in fresh] + covered


# ---- the hook side: recording what a helper set up, hearing what the others did --------------

BUILT_KEEP = 2000        # the most told keys kept for one Agent
TEXT_MAX = 1_000_000     # the most characters read from one manifest
MANIFESTS_KEPT = 100     # the most manifests whose names a session remembers
ADD_FILE = re.compile(r"^[ \t]*\*\*\* Add File:[ \t]*(.+?)[ \t]*$", re.M)


def kinds_allow_built(kinds) -> bool:
    """True when the kinds in force have Dependency, `ADDED` from Work to it and `CREATED` from Work to File."""
    return ("Dependency" in kinds.fields and ("Work", "Dependency") in kinds.links.get("ADDED", ())
            and ("Work", "File") in kinds.links.get("CREATED", ()))


def slip_allows_built(slip) -> bool:
    """True when the helper's slip grants the three lines in `SLIP_LINES`."""
    if slip is None:
        return False
    adds = any(g.verb == "add" and g.kind == "Dependency" and "name" in g.fields for g in slip.grants)
    links = {(g.from_kind, g.link, g.to_kind) for g in slip.grants if g.verb == "link"}
    return adds and {("Work", "ADDED", "Dependency"), ("Work", "CREATED", "File")} <= links


def may_record(kinds, slip) -> bool:
    """Whether the laptop's helper identity may record a library and a created file."""
    return kinds_allow_built(kinds) and slip_allows_built(slip)


def dependency_id(name: str) -> str:
    """The id of the one Dependency with this name (`dependency-` and 16 hex of the name's sha256), worked
    out here because a copy's own kinds file may predate the kind."""
    return "dependency-" + hashlib.sha256(name.encode("utf-8", "surrogatepass")).hexdigest()[:16]


def _ask(run, facts: bool = True) -> dict | None:
    """The newest `built` answer kept for this Agent after one question to `up`: `{last_change, facts,
    record}`, or None when nothing answered (down, an older `up`, an error). The question carries the
    change number kept, and an `unchanged` answer keeps the facts kept. A hook run asks once: the answer
    is kept on the run for `record` and `hear`; `facts` false asks for the `record` flag alone. A lost
    answer (`Abandon`) is raised again, without a second wait, to whoever asks next."""
    asked = getattr(run, "built_asked", None)
    if asked is not None and (asked["facts"] or not facts):
        if asked["abandoned"]:
            raise hooks.Abandon
        return asked["kept"]
    asked = run.built_asked = {"facts": facts, "kept": None, "abandoned": False}
    ag = run.st.agent(run.key)
    kept = ag.get("built") if isinstance(ag.get("built"), dict) else {}
    request = {"op": "built", "agent": run.agent_id}
    if facts:
        request["since"] = kept.get("last_change") if "facts" in kept else None
    else:
        request["facts"] = False
    try:
        answer = run.gate.call(request)
    except hooks.Abandon:
        asked["abandoned"] = True
        raise
    if answer is None:
        return None
    if not answer.get("ok"):
        if hooks.UNKNOWN_OP in str(answer.get("error")) and not getattr(run, "built_noted", False):
            run.built_noted = True
            hooks.restart_note()
        if hooks.UNKNOWN_OP in str(answer.get("error")):
            kept["record"] = False  # an `up` that does not know the question records nothing
            ag["built"] = kept
        return None
    if isinstance(answer.get("record"), bool):
        kept["record"] = answer["record"]
    if answer.get("unchanged") and "facts" in kept:
        kept["last_change"] = answer.get("last_change")
    elif isinstance(answer.get("facts"), dict):
        kept.update(last_change=answer.get("last_change"), facts=answer["facts"])
    ag["built"] = kept
    asked["kept"] = kept
    return kept


def hear(run, view, used: int, limit: int, stopped: bool = False) -> str | None:
    """What the team's other helpers set up since this helper last heard, as the block `block` makes, or
    None: the switch is off (no question is asked), the mode does not tell, the helper is stopped,
    Codex's `Stop` moment, nothing new, or the block does not fit in `limit` after the `used`
    characters already there. The keys are marked told only when the block is used."""
    try:
        if not switched_on() or run.mode == "record" or stopped or run.event == "Stop":
            return None
        kept = _ask(run)
        facts = (kept or {}).get("facts")
        if not facts:
            return None
        told = run.st.agent(run.key).setdefault("told_built", [])
        text, keys = block(facts, told)
        if text is None or (used and used + len(text) + 2 > limit):
            return None
        told.extend(keys)
        del told[:-BUILT_KEEP]
        return text
    except hooks.Abandon:  # a lost answer costs the hook nothing else: nothing is added or marked told
        return None
    except Exception as e:  # a failing read never stops the helper's call
        print(f"hooks: {type(e).__name__}: {str(e)[:200]}", file=sys.stderr)
        return None


def _in_git(folder) -> bool:
    p = Path(folder).resolve()
    return any((d / ".git").exists() for d in (p, *p.parents))


def _relative(run, raw: str) -> str | None:
    path = Path(raw) if os.path.isabs(raw) else run.cwd / raw
    try:
        return os.path.relpath(os.path.realpath(path), os.path.realpath(run.folder))
    except ValueError:
        return None


def _patch_added(run) -> list[str]:
    """Codex: the paths of the `*** Add File:` lines of this call's patch, relative to the folder."""
    tin = run.data.get("tool_input")
    if not run.codex or not isinstance(tin, dict) or run.data.get("tool_name") not in hooks.PATCH_TOOLS:
        return []
    found = []
    for key in ("command", "input", "patch"):
        if isinstance(tin.get(key), str):
            found += [m.strip() for m in ADD_FILE.findall(tin[key])]
    return [r for r in (_relative(run, p) for p in found if p) if r]


def _prefix(run) -> str | None:
    """The folder's path below its git repo's top (`app/`, or empty at the top), or None on a failure."""
    try:
        done = subprocess.run(["git", "--no-optional-locks", "-C", str(run.folder), "rev-parse", "--show-prefix"],
                              capture_output=True, text=True, timeout=GIT_WAIT)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _untracked(run, rels: list[str]) -> list[str]:
    """Of these files, the ones git shows untracked (`??`): asked only for these paths. Git's porcelain
    paths start at the repo's top, so a folder below it has its prefix taken off."""
    if not rels:
        return []
    prefix = _prefix(run)
    if prefix is None:
        return []
    try:
        out = subprocess.run(["git", "--no-optional-locks", "-C", str(run.folder), "status", "--porcelain=v1", "-z",
                              "--untracked-files=all", "--", *rels],
                             capture_output=True, timeout=GIT_WAIT).stdout.decode("utf-8", "surrogateescape")
    except (OSError, subprocess.SubprocessError):
        return []
    found = [e[3:] for e in out.split("\0") if e.startswith("?? ") and e[3:].startswith(prefix)]
    return [e[len(prefix):] for e in found if e[len(prefix):] in rels]


def _created(run, rels: list[str]) -> list[str]:
    """The files of `rels` this call made: Claude Code's `Write` that says it created the file, a Codex
    patch's `Add File`, and a shell call's file that git shows untracked."""
    tool, response = run.data.get("tool_name"), run.data.get("tool_response")
    if tool == "Write" and not run.codex:
        return rels if isinstance(response, dict) and response.get("type") == "create" else []
    if run.codex and tool in hooks.PATCH_TOOLS:
        added = set(_patch_added(run))
        return [r for r in rels if r in added]
    if tool == "Bash":
        return _untracked(run, rels)
    return []


def _baseline(run, rel: str, kept: dict) -> set[str] | None:
    """The names a manifest had before a call that does not say it: git's HEAD version plus what this
    session last saw. In a folder without git, the first sight has no baseline (None)."""
    seen = kept.get(rel)
    if not _in_git(run.folder):
        return set(seen) if seen is not None else None
    head = git_head_text(run.folder, rel)
    return set(dependency_names(rel, head) if head else ()) | set(seen or ())


def _added_to(run, rel: str, kept: dict) -> list[str]:
    """The dependencies this call added to the manifest `rel` (read as it is now), and the names the
    session sees there now are kept for the next look."""
    try:
        with open(run.folder / rel, encoding="utf-8", errors="replace") as f:
            text = f.read(TEXT_MAX + 1)  # never the whole file first
    except OSError:
        return []
    if len(text) > TEXT_MAX:
        return []
    tool, tin, response = run.data.get("tool_name"), run.data.get("tool_input"), run.data.get("tool_response")
    names = dependency_names(rel, text)
    skip = False
    if run.codex and rel in _patch_added(run):
        baseline = set()  # a file the patch added had nothing before
    elif before_text(tool, tin, response, text) is not None:
        baseline = None  # the hook's input says exactly what was there
    else:
        baseline = _baseline(run, rel, kept)
        skip = baseline is None  # a first sight in a folder without git: nothing to compare with
    kept.pop(rel, None)
    kept[rel] = names
    while len(kept) > MANIFESTS_KEPT:
        kept.pop(next(iter(kept)))
    if skip:
        return []
    return added_dependencies(rel, tool, tin, response, text, baseline)


PENDING_MAX = 500  # the most marks kept waiting for one Work


def record(run) -> None:
    """After a tool call (and after `record_files`): the files this call made get `CREATED` from the
    session's Work and each library it added to a manifest gets a Dependency and `ADDED`. Only with the
    switch on and when the last `built` answer said the copy and the slip allow it; each once per Work;
    a gatekeeper that is down is noted as the files are. While the answer is not yet known (nothing has
    answered since the session began) what is found waits in the session state under the Work, and is
    recorded at the first step where the answer is known true, or dropped when it is known false. A lost
    answer adds nothing and never raises."""
    try:
        if not switched_on():
            return
        work = run.st.data.get("work")
        if not work:
            return
        rels = run.changed_paths()
        waiting = run.st.data.get("built_pending")
        if not isinstance(waiting, dict):
            waiting = {}
        if not rels and not any(waiting.values()):
            return
        try:
            _ask(run, facts=run.mode != "record")  # learns whether this copy and slip allow it
        except hooks.Abandon:
            pass  # the flag kept from earlier, if any, stands
        kept = run.st.agent(run.key).get("built")
        flag = kept.get("record") if isinstance(kept, dict) else None
        manifests = run.st.data.setdefault("manifests", {})
        todo: list[str] = []
        if flag is not False:
            todo += [f"created:{rel}" for rel in _created(run, rels)]
        for rel in rels:
            if manifest_kind(rel):
                found = _added_to(run, rel, manifests)
                if flag is not False:
                    todo += [f"added:{name}" for name in found]
        if flag is None:  # not known yet: keep what was found
            pending = waiting.get(work["id"]) or []
            for mark in todo:
                if mark not in pending and len(pending) < PENDING_MAX:
                    pending.append(mark)
            if pending:
                waiting[work["id"]] = pending
                run.st.data["built_pending"] = waiting
            return
        if flag is False:
            run.st.data.pop("built_pending", None)
            return
        # every Work's waiting marks are recorded under that Work's own id, this call's under the current one
        marks_of = {w: list(m) for w, m in waiting.items() if isinstance(m, list) and m}
        marks_of[work["id"]] = list(dict.fromkeys(marks_of.get(work["id"], []) + todo))
        run.st.data["built_pending"] = {w: m for w, m in marks_of.items() if m}  # kept until all are taken in
        for wid, marks in marks_of.items():
            done = run.st.data.setdefault("built_done", {}).setdefault(wid, [])
            for mark in marks:
                if mark in done:
                    continue
                what, value = mark.split(":", 1)
                if what == "created":
                    link = hooks.add_link(run.gate, "CREATED", wid, hooks.named_id(run.copy, "File", value))
                else:
                    run.gate.submit({"action": "add_if_absent", "kind": "Dependency", "fields": {"name": value}})
                    link = hooks.add_link(run.gate, "ADDED", wid, dependency_id(value))
                if run.gate.down or hooks.settled(link):  # down: both are noted and taken in later
                    done.append(mark)
                    run.built_asked = None  # the graph changed: what `hear` reads next must show it
        run.st.data.pop("built_pending", None)
    except hooks.Abandon:
        return
    except Exception as e:  # a failing record never stops the helper's call
        print(f"hooks: {type(e).__name__}: {str(e)[:200]}", file=sys.stderr)
