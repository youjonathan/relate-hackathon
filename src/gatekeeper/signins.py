"""Sign-ins: more than one sign-in of a tool per person per laptop (switch `work_list`, docs/work-list.md).

Room is read and handed out per sign-in, not per laptop and tool: two Claude Code sign-ins on one Mac and a Codex
sign-in beside them are three rows. A person names each sign-in with a label ("personal", "school") and says which
folder the tool keeps that sign-in in (Claude Code's `CLAUDE_CONFIG_DIR`, Codex's `CODEX_HOME`, OpenCode's data folder).

What lives where:
- The laptop's own signins file, `<kit home>/signins.json` (mode 600, never synced, never committed): a list of
  `{"tool", "label", "folder", "helpers"}` (`helpers`: how many helpers may run under it at once, 1 to 8, default 1).
  Only this laptop ever reads a folder.
- The plan: one `SignIn` item per sign-in (`tool`, `label`, `at`; id `signin-<copy>-<16 hex>` from `signin_id`), the
  link `RUNS_UNDER` from each helper's Agent to the sign-in it runs under, `READ_ROOM` from the SignIn to each of its
  `Room` readings, and `TO_SIGNIN` from a Handout to the sign-in it hands the part to. No token, key or path.

A label is the person's own name for a sign-in, never read from a token or key. A helper finds its sign-in by the
tool's folder in its own environment (`folder_of`) matched against the signins file; a helper whose folder is not in
the file runs under no named sign-in, and the laptop counts as one taker as before.

This module imports nothing heavy at load: a hook run imports `hooks`, which reads `SLIP_LINES` from here.
Everything else is imported inside the functions that need it."""

from __future__ import annotations

import hashlib
import re

KIND = "SignIn"
FIELDS = ("tool", "label", "at")
TOOLS = ("claude", "codex", "opencode")
LABEL_MAX = 40
LABEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,39}")
FILE_NAME = "signins.json"

# the slip lines the laptop's helper needs: the SignIn item, a helper running under it, its room readings, and a
# Handout naming it
SLIP_LINES = (
    f"add {KIND} ({', '.join(FIELDS)})",
    f"link Agent RUNS_UNDER {KIND}",
    f"link {KIND} READ_ROOM Room",
    f"link Handout TO_SIGNIN {KIND}")

# the environment variable each tool reads its sign-in's folder from, and the folder it uses without one (under HOME)
FOLDER_ENV = {"claude": "CLAUDE_CONFIG_DIR", "codex": "CODEX_HOME", "opencode": "OPENCODE_DATA_DIR"}
DEFAULT_FOLDER = {"claude": ".claude", "codex": ".codex", "opencode": ".local/share/opencode"}

BAD_LABEL = ("A sign-in's label is 1 to 40 letters, digits, spaces, dots, hyphens or underscores, "   # stand-in words (picks page)
             "starting with a letter or digit.")
BAD_TOOL = "A sign-in's tool is claude, codex or opencode."   # stand-in words (picks page)
TWICE = "This laptop already has a sign-in with that tool and label."   # stand-in words (picks page)


class SignInError(Exception):
    """A plain reason a sign-in cannot be added, read or recorded."""


def signin_id(copy: str, tool: str, label: str) -> str:
    """The SignIn's id: `signin-<copy>-<first 16 hex of sha256("<tool>\\n<label>")>`, so the same sign-in is the same
    item on every run and the laptop is in the id."""
    digest = hashlib.sha256(f"{tool}\n{label}".encode()).hexdigest()[:16]
    return f"signin-{copy}-{digest}"


def laptop_of(signin: str) -> str | None:
    """The copy name a SignIn's id carries, or None for an id that is not one."""
    m = re.fullmatch(r"signin-(.+)-[0-9a-f]{16}", signin or "")
    return m.group(1) if m else None


def check_label(label) -> str:
    """The label trimmed, or SignInError(BAD_LABEL)."""
    if not isinstance(label, str) or not LABEL_RE.fullmatch(label.strip()):
        raise SignInError(BAD_LABEL)
    return label.strip()


def load(home) -> list[dict]:
    """The laptop's sign-ins from `<home>/signins.json`, each `{"tool", "label", "folder", "helpers"}` (`helpers` 1 when
    the entry has none); [] when there is no file.
    A file that cannot be read or has a bad entry raises SignInError with one plain line (nothing is guessed)."""
    raise NotImplementedError


def add(home, tool: str, label: str, folder: str, helpers: int = 1) -> dict:
    """Add one sign-in to the laptop's file (written atomically, mode 600). The folder must be an absolute path to a
    folder that exists. Refuses a bad tool or label, or one already there (`TWICE`)."""
    raise NotImplementedError


def drop(home, tool: str, label: str) -> bool:
    """Remove one sign-in from the file; False when it was not there."""
    raise NotImplementedError


def folder_of(tool: str, environ=None) -> str:
    """The folder `tool` uses in this environment: its `FOLDER_ENV` variable when set, else `DEFAULT_FOLDER` under HOME,
    as an absolute path with `~` expanded and the path resolved."""
    raise NotImplementedError


def find(home, tool: str, environ=None) -> dict | None:
    """The laptop's sign-in this environment runs under: the entry of `load(home)` for `tool` whose folder resolves to
    `folder_of(tool, environ)`, else None."""
    raise NotImplementedError


def environ_for(entry: dict) -> dict:
    """The environment a helper started under `entry` needs: `{FOLDER_ENV[tool]: folder}`."""
    return {FOLDER_ENV[entry["tool"]]: entry["folder"]}


def kinds_allow(kinds) -> bool:
    """Whether the kinds in force hold `SignIn` with its fields and `RUNS_UNDER`, `READ_ROOM` (SignIn-Room) and
    `TO_SIGNIN`."""
    raise NotImplementedError


def ensure(copy_dir, tool: str, label: str) -> str:
    """Make sure the SignIn item for this laptop's `tool`/`label` is in the plan (written through the running
    gatekeeper as the laptop's helper when missing; an item that is there already counts as done). Returns its id.
    Raises SignInError, one plain line, when it cannot (kinds, slip, gatekeeper down, bad label)."""
    raise NotImplementedError


def record_room(copy_dir, signin: str, reading: str, left) -> str | None:
    """Record one coarse reading of a sign-in of this laptop: a `Room` item (`tool` the sign-in's, `reading`, `left` as
    digits or "") and `signin READ_ROOM room`, through the gatekeeper as the laptop's helper, only when it differs from
    the sign-in's newest reading in the plan. Returns the Room's id, or None when nothing changed. Raises SignInError."""
    raise NotImplementedError


def runs_under(copy_dir, agent: str, signin: str) -> None:
    """Record `agent RUNS_UNDER signin` through the gatekeeper (a link that is there already counts as done)."""
    raise NotImplementedError


SIGNINS = "MATCH (s:SignIn) RETURN s.id AS id, s.tool AS tool, s.label AS label, s.at AS at ORDER BY s.id"
RUNNING = "MATCH (a:Agent)-[:RUNS_UNDER]->(s:SignIn) RETURN a.id AS agent, s.id AS signin"
ROOMS = ("MATCH (s:SignIn)-[:READ_ROOM]->(r:Room) RETURN s.id AS signin, r.reading AS reading, r.left AS left, "
         "r.at AS at ORDER BY r.at DESC, r.id DESC")


def rows(data) -> list[dict]:
    """Every SignIn in the plan with its newest room reading: `{"id", "copy", "tool", "label", "reading", "left", "at"}`
    (`reading` "unknown" and `left` None when it has none; `at` the reading's time or None), sorted by copy, tool, label.
    [] when the kinds have no SignIn. Reads through `data`'s read-only connection."""
    raise NotImplementedError


def agents(data) -> dict:
    """{Agent id: SignIn id} from `RUNS_UNDER` (an Agent with two, the larger SignIn id wins)."""
    raise NotImplementedError


def for_assign(signin_rows: list[dict]) -> dict:
    """`handout.assign`'s `laptops` input keyed by SignIn id: `{id: {"room", "left", "holds": [], "lent": False}}`, the
    reading from the row ("unknown"/None when none). Pure."""
    raise NotImplementedError
