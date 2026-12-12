"""Claude Code's hooks for a running gatekeeper (docs/hooks.md).

One program for every hook moment: Claude Code runs `python -m gatekeeper.hooks run --copy DIR
--mode MODE` with the hook's JSON on stdin. It talks to the running `up` only through
`client.call` and never opens the copy for writing; it reads the graph by asking the running `up`
(the `unheard`, `start` and `choice` operations, answered from the store `up` already holds) and
only when the copy's last change number has moved since it last looked. When no gatekeeper answers it lets the work through, notes what it
would have recorded (`client.note`) and tells nothing. A hook that fails lets the call through.

The other commands: `claim` (take a task), `install`, `uninstall` and `status` (the hook entries
in each working folder's `.claude/settings.local.json`, and with `--codex` its `.codex/hooks.json`).
`run --program codex` is the same program for Codex's hooks (docs/hooks.md).
"""

import argparse
import contextlib
import hashlib
import io
import json
import os
import re
import secrets
import shlex
import stat
import subprocess
import sys
import tempfile
import time
import tomllib
from datetime import datetime, timezone
from pathlib import Path

from . import actions, client, launcher_win, oscompat, saidback, switches
from .launcher import KIT_NAME, LAUNCHER, LAUNCHER_PATH
from .name import DISPLAY_NAME
from .client import GatekeeperDown, NoAnswer

MODES = ("record", "tell", "stop")
MODULE = "gatekeeper.hooks"
RUN_MARK = f"-m {MODULE} run"  # what marks a hook command as this program's own
WAIT_MARK = f"-m {MODULE} wait"  # what marks the waiting hook's command (`wake`) as this program's own
TOOL = "claude-code"
CODEX_TOOL = "codex"
OPENCODE_TOOL = "opencode"
PROGRAMS = (TOOL, CODEX_TOOL, OPENCODE_TOOL)  # the programs that have hooks: a person lists a helper of any other program (`docs/listed-helpers.md`)
CALL_WAIT = 5.0  # seconds to wait for the gatekeeper's answer
END_WAIT = 1.0  # the same at a session's end (two calls at most), which both programs cut short (Codex: 1 s by default, 3 s at most)
HOOK_TIMEOUT = 30  # seconds Claude Code lets a hook run
END_TIMEOUT = 3  # the limit installed for SessionEnd, in both programs
STATE_DIR = Path(".claude") / "relate-hooks"
SETTINGS = Path(".claude") / "settings.local.json"
EXCLUDES = ("/.claude/settings.local.json", "/.claude/relate-hooks/")
CODEX_STATE_DIR = Path(".codex") / "relate-hooks"
CODEX_SETTINGS = Path(".codex") / "hooks.json"
CODEX_EXCLUDES = ("/.codex/hooks.json", "/.codex/relate-hooks/")
RUN_PROGRAMS = PROGRAMS  # what `run` takes: every program that has hooks
OPENCODE_STATE_DIR = Path(".opencode") / "relate-hooks"
OPENCODE_EXCLUDES = ("/.opencode/relate-hooks/",)  # the plugin `.opencode/plugins/relate.ts` is committed with the project
OPENCODE_PLUGIN_PATH = Path(".opencode") / "plugins" / "relate.ts"  # the plugin `install --shared --opencode` writes (the person commits it)
OPENCODE_PLUGIN_SOURCE = Path(__file__).resolve().parent / "opencode" / "relate.ts"  # what that file is a byte copy of
OPENCODE_PLUGIN_MARK = "// Relate's OpenCode plugin:"  # the first words of `relate.ts`: how a file in `.opencode/plugins/` is known as ours
CODEX_EVENTS = ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop", "SessionEnd")
BASE_EVENTS = ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse")  # the moments installed with every switch off (with `SessionEnd`, and Codex's `Stop`)
PATCH_TOOLS = ("apply_patch", "Edit", "Write")  # the names Codex's file edits may arrive under


class lazy_re:
    """A regular expression compiled on first use, not at import: a session start never uses the command shapes."""

    def __init__(self, pattern: str, flags: int = 0):
        self._args = (pattern, flags)
        self._rx = None

    def __getattr__(self, name):
        if name.startswith("__") or name == "_rx" or name == "_args":
            raise AttributeError(name)
        if self._rx is None:
            self._rx = re.compile(*self._args)
        return getattr(self._rx, name)

PATCH_PATH = lazy_re(r"^[ \t]*\*\*\* (?:Add File|Update File|Delete File|Move to):[ \t]*(.+?)[ \t]*$", re.M)
SHARED_SETTINGS = Path(".claude") / "settings.json"  # the shared files `install --shared` merges into
SHARED_MARK = str(LAUNCHER_PATH)  # what marks a shared hook command as this program's own
SHARED_CLAUDE_COMMAND = f'"$CLAUDE_PROJECT_DIR"/{LAUNCHER_PATH} claude-code'
SHARED_CLAUDE_WAIT_COMMAND = SHARED_CLAUDE_COMMAND + " wait"  # the waiting hook (`wake`): the launcher passes the moment on
SHARED_CLAUDE_PRE_COMMAND = SHARED_CLAUDE_COMMAND + " pre-tool"  # the launcher starts Python for a shell or `mcp__` tool in every mode, for any tool in stop mode
SHARED_CODEX_COMMAND = f'"$(git rev-parse --show-toplevel)/{LAUNCHER_PATH}" codex'
SHARED_STATUSLINE_COMMAND = f'"$(git rev-parse --show-toplevel)/{LAUNCHER_PATH}" claude-code statusline'  # an earlier install's status line, still known as ours
STATUSLINE_MARK = f"-m {MODULE} statusline"  # what marks this laptop's status line command as ours
SWITCH_ROOM = "room"  # the switch for room readings, which needs the status line
SWITCH_WORK_LIST = "work_list"  # the switch for the shared work list: giving a part back, and a helper's sign-in (docs/work-list.md)
SIGNIN_TOOL = {TOOL: "claude", CODEX_TOOL: "codex", OPENCODE_TOOL: "opencode"}  # a program's name for `signins`
CODEX_APPROVE = ("Codex runs these hooks only after a person approves them: open Codex in this folder, trust "
                 "the folder when asked, then type /hooks and trust each Relate hook. A reinstall that changes "
                 "the mode, copy or person needs approving again.")
# stand-in words (picks page)
OPENCODE_NOTE = ("OpenCode loads a project's plugins when it starts, with no approval step: a session started in this "
                 "folder after {plugin} is there hears the team. The plugin reads this clone's kit file at "
                 "every moment, so a mode change needs no new copy of it.")  # `.format(plugin=OPENCODE_PLUGIN_PATH)`
SESSION_ENV = "RELATE_HOOKS_SESSION"
NAME_MAX = 40  # a choice, file or task name shown to a helper is cut here
SENTENCE_MAX = 1500  # a signed sentence longer than this is cut, and says so
LIVE_SHOWN = 12
SAID_MAX = saidback.SAID_MAX  # the most characters in a helper's own line about a change
CONTEXT_MAX = 9000  # the most characters one hook adds to a helper's context
SHELL_KEEP = 3600  # seconds a shell call's start time is kept in the session state
SHELL_FILES_MAX = 50  # the most files recorded for one shell call
SHARED_SHOWN = 5  # Codex: the most shared-file reasons shown for one version
GIT_WAIT = 5.0  # seconds a `git status` for a shell call's changed files may take
CODEX_CONTEXT_MAX = 6000  # Codex shows only about 2,500 tokens of one hook's text and cuts the rest
WRITE_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")
TALK_SWITCH = "talk"  # the talk box's switch (`app/switches.json`): the ask-team command and the delivery of its answers
ASK_TEAM_DONE = "Your question is recorded. The team's answer is shown to this helper at a later step, once someone answers."
ASK_TEAM_RECORD_ONLY = "Your question is recorded. This session only records, so the team's answer will not be shown here."
ASK_TEAM_RECORDED = "Your question is recorded."  # when the mode of this session cannot be read
# the one line a helper hears when the counted answer to its question is not the answer it heard before the sync
ANSWER_COUNTED_LINE = "{counted_by} answered first: “{counted_words}”. That answer counts; {later_by}'s “{later_words}” came later."
ASK_TEAM_OFF = "The talk box is switched off, so your question was not recorded."
MESSAGES_SHOWN = 5  # the most messages one step shows a helper
MESSAGES_VIEW = 200  # the most unheard messages the view carries (the hook cuts to MESSAGES_SHOWN after leaving out those it showed)
PINS_SWITCH = "pins"  # the pins' switch (docs/pins.md): a pin is heard, and the pin-reply command works, only with it on
PINS_SHOWN = 10  # the most pins one step shows a helper (one picture's pins come as one note)
PINS_VIEW = 200  # the most unheard pins the view carries
SESSION_ID_MAX = 500  # a session id kept in its Session item is cut here
FOLDER_MAX = 1000  # a folder path kept in its Session item is cut here
TOLD_KEPT = 200  # the most ids a session's state keeps of the hand-offs, pins and messages it was told (the oldest are dropped)
MESSAGE_TEXT_MAX = 500  # a message's words and a question shown with it are cut here (a message is at most 500 characters)
# the events this program is installed for, each in every mode
EVENTS = ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop", "SessionEnd", "SubagentStop")  # (`SubagentStop` is Claude Code's only: Codex has no sub-helper moment)
WAKE_EVENTS = ("SessionStart", "Stop")  # the moments that also arm the waiter: a session idle from its start is covered too
WAKE_TIMEOUT = 21600  # seconds Claude Code lets the waiter live (6 hours: past one working session's idle spell, and the next Stop arms it again)
WAKE_MARGIN = 60  # the waiter ends this long before Claude Code would cut it, and gives up its place
WAKE_POLL = 5.0  # seconds between the waiter's looks at the gatekeeper: a wake comes within about this long of the record, and a look is one small local call
SWITCH_ASK = "sayback_ask"  # the switch for the ask at a turn's end
SWITCH_DECIDED = "decided"  # the switch for the screens that show a helper's lines and a person's overturns of them (the say-back line about an overturn is shown there)
SWITCH_WAKE = "wake"  # the switch for waking an idle Claude Code session
SWITCH_PART_REPORTS = "part_reports"  # the switch for the report a helper writes when its part ends (`partreport`)
SWITCH_NO_DOUBLE = "no_double_take"  # the switch for turning away a claim on a part another live helper holds (`claimcheck`)
# what the queued message says by itself (`codexwake.TEXT`), for a session whose hook does not run (a reinstall still to be approved in
# `/hooks`): the facts and the command come from the hook, which ends its text with `WAKE_READ` or `WAKE_QUIET`. Kept here so a
# prompt's hook compares with it without importing `codexwake` (which imports `sessions` and `sorting`)
# stand-in words (picks page)
WAKE_PROMPT = ("All-Nighter: something for this session arrived from your team. Read what the hook adds to this message, "
               "write your one line about it, then stop. Do not start new work because of it. If the hook adds nothing, stop.")
WAKE_HOOKS = 1  # the version mark the hooks write in each session's state; a session's state without it was made by older hooks
CONFIRMING = ("UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop")  # the moments that show the session got a wake (not `SessionStart`: a resume is told again; not `SessionEnd`: it may be the close)
BUSY_EVENTS = ("UserPromptSubmit", "PreToolUse", "PostToolUse")  # the moments that mark a Claude Code session busy (its `Stop` marks it idle)
BUSY_STALE = 900  # seconds after which a busy mark counts for nothing (an interrupted turn runs no `Stop`; every tool call renews it)
KIT_ENV = "RELATE_KIT_FILE"  # the shared launcher names its kit file to the waiter, which re-reads the mode there
WAKE_START_GRACE = 20.0  # seconds a waiter armed at `SessionStart` leaves the session start hook to tell first, when that hook has not marked itself done


# the slip lines the laptop's helper needs for everything the hooks record; `hooks.SLIP_LINES` is
# these followed by `handoutheard.SLIP_LINES`, `research.SLIP_LINES`, `talkrecords.SLIP_LINES`, `demotests.SLIP_LINES`, `alreadybuilt.SLIP_LINES`, `room.SLIP_LINES`, `taking.SLIP_LINES`, `runchange.SLIP_LINES`, `signins.SLIP_LINES`, `giveback.SLIP_LINES`, `notesrecords.SLIP_LINES`, `pins.SLIP_LINES`, `productdrawing.SLIP_LINES`, `partreport.SLIP_LINES` and `design.SLIP_LINES` (worked out on first use:
# `research` imports this module)
_HOOK_SLIP_LINES = (
    "add Agent (name, tool)", "add Work (title)", "add File (path)", "add Heard (at)",
    "link Agent TOOK Work", "link Work SERVES Choice", "link Work SERVES Option", "link Work CHANGED File",
    "link Agent HEARD Heard", "link Heard OF Version", "link Agent WORKS_FOR Person",
    "add SaidBack (line, at)", "link Agent SAID SaidBack", "link SaidBack OF Version",
    "link SaidBack OF Overturn",
    "add Session (session, reach, folder)", "link Agent REGISTERED Session",
    "add Ended (at)", "link Agent ENDED Ended",
    "add Decided (chose, why, over, type, at)", "link Agent DECIDED Decided", "link Decided ABOUT Work",
    "add Ask (action, match, what, at)", "link Agent ASKED Ask", "link Ask ABOUT Work",
    "add Raised (options, at)", "link Raised RAISES SaidBack", "link Raised RAISED_ON Work")


def __getattr__(name):
    if name == "SLIP_LINES":
        from . import (alreadybuilt, demotests, design, giveback, handoutheard, notesrecords, partreport, pins, productdrawing,
                       research, room, runchange, signins, taking, talkrecords)
        lines = globals()["SLIP_LINES"] = (_HOOK_SLIP_LINES + handoutheard.SLIP_LINES + research.SLIP_LINES
                                           + talkrecords.SLIP_LINES + demotests.SLIP_LINES + alreadybuilt.SLIP_LINES
                                           + room.SLIP_LINES + taking.SLIP_LINES + runchange.SLIP_LINES
                                           + signins.SLIP_LINES + giveback.SLIP_LINES + notesrecords.SLIP_LINES
                                           + pins.SLIP_LINES + productdrawing.SLIP_LINES + partreport.SLIP_LINES + design.SLIP_LINES)
        return lines
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def events_for(copy_dir, codex: bool = False) -> tuple[str, ...]:
    """The moments installed for this copy now: `SessionEnd` always (both programs; a session's end is recorded whatever the
    switches say), and Claude Code's `SubagentStop` always (a sub-helper's end is recorded the same way), then main's. `wake` adds Claude Code's `Stop`; `sayback_ask` adds it too (its ask comes at a turn's end)."""
    wake = switches.is_on(SWITCH_WAKE, copy_dir)
    full = CODEX_EVENTS if codex else EVENTS
    return tuple(e for e in full if e in BASE_EVENTS or (e == "Stop" and (codex or wake or switches.is_on(SWITCH_ASK, copy_dir)))
                 or e in ("SessionEnd", "SubagentStop"))


def kinds_allow_say_back(kinds) -> bool:
    """True when the kinds file has the SaidBack kind with its two links."""
    return ("SaidBack" in kinds.fields and ("Agent", "SaidBack") in kinds.links.get("SAID", ())
            and ("SaidBack", "Version") in kinds.links.get("OF", ()))


def slip_allows_say_back(slip) -> bool:
    """True when the helper's slip grants the three lines the say-back command needs."""
    if slip is None:
        return False
    adds = any(g.verb == "add" and g.kind == "SaidBack" and {"line", "at"} <= set(g.fields) for g in slip.grants)
    links = {(g.from_kind, g.link, g.to_kind) for g in slip.grants if g.verb == "link"}
    return adds and {("Agent", "SAID", "SaidBack"), ("SaidBack", "OF", "Version")} <= links


def may_say_back(kinds, slip) -> bool:
    """Whether the laptop's helper identity may record a line: the copy's kinds have SaidBack and
    its slip grants `add SaidBack (line, at)`, `link Agent SAID SaidBack`, `link SaidBack OF Version`."""
    return kinds_allow_say_back(kinds) and slip_allows_say_back(slip)


def kinds_allow_say_back_overturn(kinds) -> bool:
    """True when a line can be said back about an overturn: the say-back kinds, and `Overturn` with the pair `OF` from
    SaidBack to it."""
    return (kinds_allow_say_back(kinds) and "Overturn" in kinds.fields
            and ("SaidBack", "Overturn") in kinds.links.get("OF", ()))


def may_say_back_overturn(kinds, slip) -> bool:
    """Whether the helper may record a line about an overturn: `may_say_back`, the kinds' pair, and the slip's
    `link SaidBack OF Overturn`."""
    if not (kinds_allow_say_back_overturn(kinds) and slip_allows_say_back(slip)):
        return False
    return any(g.verb == "link" and (g.from_kind, g.link, g.to_kind) == ("SaidBack", "OF", "Overturn") for g in slip.grants)


def kinds_allow_sessions(kinds) -> bool:
    """True when the kinds file has the Session and Ended kinds with their two links."""
    return ({"session", "reach", "folder"} <= set(kinds.fields.get("Session", ()))
            and "at" in kinds.fields.get("Ended", ())
            and ("Agent", "Session") in kinds.links.get("REGISTERED", ())
            and ("Agent", "Ended") in kinds.links.get("ENDED", ()))


def slip_allows_sessions(slip) -> bool:
    """True when the helper's slip grants the four lines registering a session and its end need."""
    if slip is None:
        return False
    adds = {g.kind: set(g.fields) for g in slip.grants if g.verb == "add"}
    links = {(g.from_kind, g.link, g.to_kind) for g in slip.grants if g.verb == "link"}
    return ({"session", "reach", "folder"} <= adds.get("Session", set()) and "at" in adds.get("Ended", set())
            and {("Agent", "REGISTERED", "Session"), ("Agent", "ENDED", "Ended")} <= links)


def may_register_sessions(kinds, slip) -> bool:
    """Whether the laptop's helper identity may record sessions and their ends: the copy's kinds
    in force have Session and Ended and its slip grants the four lines of `SLIP_LINES` for them."""
    return kinds_allow_sessions(kinds) and slip_allows_sessions(slip)


def sessions_allowed(copy_dir) -> bool:
    """`may_register_sessions` for the copy at `copy_dir`, read from its folder (the kinds in force
    from the change log, the newest slip of the helper `state.json` names); False when anything
    cannot be read, so a copy with older kinds or slip behaves as it did."""
    try:
        from .copy import Copy, load_slipbook
        copy = Copy.open(copy_dir)
        if not kinds_allow_sessions(copy.kinds):
            return False
        helper = json.loads(copy.state_path.read_text(encoding="utf-8")).get("helper")
        book, _ = load_slipbook(copy)
        return slip_allows_sessions(book.current(helper))
    except Exception:
        return False


def kinds_allow_decided(kinds) -> bool:
    """True when the kinds file has the Decided kind with its fields and its two links."""
    return ({"chose", "why", "over", "type"} <= set(kinds.fields.get("Decided", ()))
            and ("Agent", "Decided") in kinds.links.get("DECIDED", ())
            and ("Decided", "Work") in kinds.links.get("ABOUT", ()))


def slip_allows_decided(slip) -> bool:
    """True when the helper's slip grants the three lines the decide command needs."""
    if slip is None:
        return False
    adds = any(g.verb == "add" and g.kind == "Decided" and {"chose", "why", "over", "type"} <= set(g.fields)
               for g in slip.grants)
    links = {(g.from_kind, g.link, g.to_kind) for g in slip.grants if g.verb == "link"}
    return adds and {("Agent", "DECIDED", "Decided"), ("Decided", "ABOUT", "Work")} <= links


def may_decide(kinds, slip) -> bool:
    """Whether the laptop's helper identity may record a choice: the copy's kinds in force have Decided
    and its slip grants `add Decided (...)`, `link Agent DECIDED Decided` and `link Decided ABOUT Work`."""
    return kinds_allow_decided(kinds) and slip_allows_decided(slip)


def decide_allowed(copy_dir) -> bool:
    """`may_decide` for the copy at `copy_dir`, read from its folder (the kinds in force from the change
    log, the newest slip of the helper `state.json` names); False when anything cannot be read. The
    command uses it only when the running gatekeeper is too old to answer."""
    try:
        from .copy import Copy, load_slipbook
        copy = Copy.open(copy_dir)
        if not kinds_allow_decided(copy.kinds):
            return False
        helper = json.loads(copy.state_path.read_text(encoding="utf-8")).get("helper")
        book, _ = load_slipbook(copy)
        return slip_allows_decided(book.current(helper))
    except Exception:
        return False


OVERTURN_TARGETS = (("Decided", "DECIDED", "chose"), ("SaidBack", "SAID", "line"))  # a helper's line a person may overturn: kind, the link from its Agent, the field that holds the line


def overturn_targets(kinds) -> list[tuple]:
    """The helper's own lines this copy's kinds let a person overturn (`OVERTURN_TARGETS`): none unless
    the kinds hold Overturn (with `at` and `words`) and its RECORDED_BY pair; each target needs its own
    kind, the Agent's link to it and the OVERTURNS pair for it."""
    if not ({"at", "words"} <= set(kinds.fields.get("Overturn", ()))
            and ("Overturn", "Person") in kinds.links.get("RECORDED_BY", ())):
        return []
    return [t for t in OVERTURN_TARGETS
            if t[0] in kinds.fields and ("Overturn", t[0]) in kinds.links.get("OVERTURNS", ())
            and ("Agent", t[0]) in kinds.links.get(t[1], ())]


def answer_overturns_allowed(kinds) -> bool:
    """True when the kinds let a helper be told a person's overturn of the talk box's answer to its question (a
    `Decided` line that is `DECIDED_IN` the `TalkTurn` the helper `ASKED_TEAM`; docs/talk.md, "Talk answers")."""
    return ({"at", "words"} <= set(kinds.fields.get("Overturn", ()))
            and ("Overturn", "Person") in kinds.links.get("RECORDED_BY", ())
            and "Decided" in kinds.fields and "asked" in kinds.fields.get("TalkTurn", ())
            and ("Overturn", "Decided") in kinds.links.get("OVERTURNS", ())
            and ("Decided", "TalkTurn") in kinds.links.get("DECIDED_IN", ())
            and ("Agent", "TalkTurn") in kinds.links.get("ASKED_TEAM", ()))


def kinds_allow_overturns(kinds) -> bool:
    """True when a helper's line, or the talk box's answer to its question, can be overturned on a copy with these
    kinds: the helper can be told."""
    return bool(overturn_targets(kinds)) or answer_overturns_allowed(kinds)


def may_hear_messages(kinds, slip) -> bool:
    """Whether the laptop's helper identity may record a Message heard: the copy's kinds have Message and
    Heard with `Heard OF Message`, and its slip grants `add Heard (at)`, `link Agent HEARD Heard` and
    `link Heard OF Message`. Without it no message is shown (it could never be recorded heard)."""
    if slip is None or "Message" not in kinds.fields or "Heard" not in kinds.fields:
        return False
    if ("Heard", "Message") not in kinds.links.get("OF", ()) or ("Agent", "Heard") not in kinds.links.get("HEARD", ()):
        return False
    adds = any(g.verb == "add" and g.kind == "Heard" and "at" in g.fields for g in slip.grants)
    links = {(g.from_kind, g.link, g.to_kind) for g in slip.grants if g.verb == "link"}
    return adds and {("Agent", "HEARD", "Heard"), ("Heard", "OF", "Message")} <= links


def may_hear_pins(kinds, slip) -> bool:
    """Whether the laptop's helper identity may record a pin heard and a reply to it: the copy's kinds hold the pin
    kinds and `Heard OF Pin` with `Agent HEARD Heard`, and its slip grants `add Heard (at)`, `link Agent HEARD Heard`,
    `link Heard OF Pin`, `add PinReply`, `link PinReply OF Pin` and `link Agent REPLIED PinReply`. Without it no pin is
    shown (it could never be recorded heard, or answered)."""
    if slip is None:
        return False
    from . import pins
    if not pins._kinds_allow(kinds) or "Heard" not in kinds.fields:
        return False
    if ("Heard", "Pin") not in kinds.links.get("OF", ()) or ("Agent", "Heard") not in kinds.links.get("HEARD", ()):
        return False
    adds = {g.kind for g in slip.grants if g.verb == "add" and (g.kind != "Heard" or "at" in g.fields)}
    links = {(g.from_kind, g.link, g.to_kind) for g in slip.grants if g.verb == "link"}
    return ({"Heard", "PinReply"} <= adds
            and {("Agent", "HEARD", "Heard"), ("Heard", "OF", "Pin"), ("PinReply", "OF", "Pin"), ("Agent", "REPLIED", "PinReply")} <= links)


def may_hear_pins_here(copy_dir) -> bool:
    """`may_hear_pins` for the copy folder's own kinds and the slip its helper holds on disk, with the `pins` switch on
    (the wake's look, which has no gatekeeper's book in hand). False, never an error, when either cannot be read."""
    try:
        if not switches.is_on(PINS_SWITCH, copy_dir):
            return False
        from . import research, talkrecords
        from .copy import Copy, load_slipbook
        copy = Path(copy_dir)
        helper = talkrecords._helper_name(copy)
        if helper is None:
            return False
        book, _ = load_slipbook(Copy.open(copy))
        return may_hear_pins(research._kinds_in_force(copy), book.current(helper))
    except Exception:
        return False


UNKNOWN_OP = "unknown op"  # what a running `up` that predates the read operations answers


def restart_note(plain_opening: bool = False, overturns: bool = False) -> None:
    if overturns:
        print(f"hooks: the running {DISPLAY_NAME} is older than this code; restart `up` so helpers hear when a person "  # stand-in words (picks page)
              "overturns one of their lines", file=sys.stderr)
        return
    if plain_opening:
        print(f"hooks: the running {DISPLAY_NAME} is older than this code; restart `up` so helpers hear which task "  # stand-in words (picks page)
              "a change touches", file=sys.stderr)
        return
    print(f"hooks: the running {DISPLAY_NAME} is older than this code; restart `up` to make hooks fast",  # stand-in words (picks page)
          file=sys.stderr)


class HooksError(Exception):
    """A plain reason a command cannot go on."""


class Abandon(Exception):
    """The request was sent and no answer came: stop this run and let the call through."""


# ---- small helpers --------------------------------------------------------------------------

def sha16(*parts: str) -> str:
    return hashlib.sha256("\n".join(parts).encode("utf-8", "surrogatepass")).hexdigest()[:16]


def plain(text, n: int = NAME_MAX) -> str:
    """A name for a helper to read: one line, control characters gone, cut short."""
    text = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", str(text or ""))).strip()
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def quoted(text, n: int = NAME_MAX) -> str:
    return '"' + plain(text, n).replace('"', "'") + '"'


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def short_session(session: str, codex: bool = False) -> str:
    """The short form of a session id shown in an Agent's name: the first 8 characters (Claude
    Code), or the last 8 (Codex and OpenCode, whose ids are time-ordered; `codex` says which)."""
    return session[-8:] if codex else session[:8]


def agent_name(text) -> str:
    """The name a hook session gives its Agent. It always holds a space, and a name a person lists
    (`event.LISTED_NAME`) never does, so a hook session's name is never a listed helper's name
    (`docs/listed-helpers.md`)."""
    name = plain(text, 100)
    return name if " " in name else plain(f"session {name}", 100)


def agent_item_id(copy_name: str, session_id: str, agent_id: str = "") -> str:
    """The Agent's id, worked out from the session id (and the inner helper's id) the same way
    every time, carrying the copy's name: `agent-<copy>-<16 hex>`."""
    return f"{actions.id_prefix('Agent', copy_name)}{sha16(session_id, agent_id or '')}"


def heard_item_id(copy_name: str, agent_id: str, version_id: str) -> str:
    return f"{actions.id_prefix('Heard', copy_name)}{sha16(agent_id, version_id)}"


def said_item_id(copy_name: str, agent_id: str, version_id: str) -> str:
    """One line per helper per version: the id is worked out from both."""
    return f"{actions.id_prefix('SaidBack', copy_name)}{sha16(agent_id, version_id)}"


def decided_item_id(copy_name: str, agent_id: str, kind: str, chose: str, why: str, over: str) -> str:
    """One line per helper per content: the id is worked out from the helper and the cleaned texts and
    type, so the same line written twice is one line."""
    return f"{actions.id_prefix('Decided', copy_name)}{sha16(agent_id, kind, chose, why, over)}"


def session_item_id(copy_name: str, agent_id: str) -> str:
    """The session's record, worked out from its Agent: one per session."""
    return f"{actions.id_prefix('Session', copy_name)}{sha16(agent_id)}"


def ended_item_id(copy_name: str, agent_id: str, n: int = 0) -> str:
    """The end's record, worked out from its Agent; `n` is 0 for a first end and counts the later ends of a sub-helper
    that was resumed and ended again (each its own item, so the newest end is the later one)."""
    return f"{actions.id_prefix('Ended', copy_name)}{sha16(agent_id if not n else f'{agent_id}#{n}')}"


def resume_item_id(copy_name: str, agent_id: str, n: int) -> str:
    """The mark of a sub-helper resumed after its `n`th end: a `Heard` item with no `OF` link, one per end."""
    return f"{actions.id_prefix('Heard', copy_name)}{sha16(agent_id, f'resumed#{n}')}"


HEADLESS_WORDS = ("exec", "e", "review")  # the Codex subcommands that run without a person at a terminal (`codex exec`, its alias `e`, `codex review`)
VALUE_OPTIONS = {"-c", "--config", "-m", "--model", "-C", "--cd", "-p", "--profile", "-s", "--sandbox", "-a",
                 "--ask-for-approval", "-i", "--image", "--add-dir", "--local-provider", "--enable", "--disable",
                 "--remote", "--remote-auth-token-env", "--color"}  # Codex options that take their value as the next word


def subcommand_of(words: list[str]) -> str | None:
    """The Codex subcommand in a command line's words: the first word after the program that is not an option
    (nor the value of an option that takes one as the next word); None when there is none. The program is the first
    word whose file name starts with `codex` (so `node .../codex.js exec` counts)."""
    for i, w in enumerate(words):
        if os.path.basename(w).startswith("codex"):
            break
    else:
        return None
    rest = iter(words[i + 1:])
    for w in rest:
        if w.startswith("-"):
            if w in VALUE_OPTIONS:
                next(rest, None)
            continue
        return w
    return None


def codex_headless() -> bool:
    """Whether the Codex process that runs this hook is a headless run (`codex exec`): the hook's parent is
    that process, and its command line names the subcommand, in the subcommand's place only (the first word after
    the program that is not an option: a prompt that has the word `review` in it is not `codex review`). Nothing
    else tells them apart (the hook's input has the same fields in both, and `permission_mode` follows the flags,
    not the kind of run; the environment is the same; both have a terminal when a person starts `codex exec` in
    one), so a parent that cannot be read counts as interactive: the session keeps its reach, as before. Looked
    at once per process (docs/sessions.md, "Headless Codex")."""
    global _HEADLESS
    if _HEADLESS is None:
        _HEADLESS = False
        with contextlib.suppress(OSError, subprocess.SubprocessError, ValueError):
            if oscompat.IS_WINDOWS:   # no `ps`: the parent's command line from the platform layer
                args = (oscompat.process_command(os.getppid()) or "").split()
            else:
                args = subprocess.run(["ps", "-o", "args=", "-p", str(os.getppid())], capture_output=True, text=True,
                                      timeout=2).stdout.split()
            _HEADLESS = subcommand_of(args) in HEADLESS_WORDS
    return _HEADLESS


_HEADLESS: bool | None = None


def reach_of(program: str, session: str) -> str:
    """How a program on this laptop reaches the session. Claude Code: `uds:` and the messaging
    socket's path (Claude Code's session messaging takes a `uds:` address, across apps too), else the
    desktop app's session id (`CLAUDE_CODE_HOST_SESSION_ID`, also an address it takes), else empty. Codex: `codex-thread:` and the thread id
    (what `codex queue --thread` takes). It reads only these names, never the messaging token or any
    variable that may hold a key.

    A `claude -p` helper started from a session inherits that session's variables (checked on
    2026-12-05, `docs/sessions.md`, "Nested sessions"), so the address recorded is the one provably
    the session's own: `CLAUDE_CODE_SESSION_ID` must equal this hook's `session_id`; then the socket
    when its file name starts with this session's own `CLAUDE_PID`; only when there is no such
    socket, the host id, and only when `CLAUDE_CODE_SESSION_ATTENDED` is `1` (the helper's is `0`
    and its host id is its parent's)."""
    if program == OPENCODE_TOOL:  # the plugin wakes its own session; nothing outside reads this, and `up`'s Codex wake ignores it
        return f"opencode-plugin:{session}" if session else ""
    if program == CODEX_TOOL:  # a headless `codex exec` is never reached by `codex queue`: it has no reach
        return f"codex-thread:{session}" if session and not codex_headless() else ""
    env = os.environ
    if not session or env.get("CLAUDE_CODE_SESSION_ID") != session:
        return ""
    sock = env.get("CLAUDE_CODE_MESSAGING_SOCKET", "").strip()
    pid = env.get("CLAUDE_PID", "").strip()
    if sock and pid and os.path.basename(sock).split(".")[0] == pid:
        return clean_reach(sock if sock.startswith("uds:") else f"uds:{sock}")
    host = env.get("CLAUDE_CODE_HOST_SESSION_ID", "").strip()
    if host and env.get("CLAUDE_CODE_SESSION_ATTENDED") == "1":
        return clean_reach(host)
    return ""


def clean_reach(text: str) -> str:
    """One line of text for the graph: control characters become spaces, cut to 500 characters."""
    return re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", text)[:500].strip()


def said_line(text) -> str:
    """A helper's line on one line (`saidback.clean`)."""
    return saidback.clean(text)


def _kinds(copy_dir):
    from .kinds import load
    return load(Path(copy_dir) / "kinds.toml")


def named_id(copy_dir, kind: str, value: str) -> str:
    kinds = _kinds(copy_dir)
    return actions.named_item_id(kind, {kinds.named_by[kind]: value}, kinds)


def hook_command(copy_dir, mode: str, person: str, program: str = TOOL, launcher=None) -> str:
    """The shell line Claude Code (or Codex, with `program`) runs for every hook moment. `launcher` (environment
    words, python words) stands in for this program's own when a kit's Python runs the hook."""
    return " ".join(_hook_words(copy_dir, mode, person, program, RUN_MARK, launcher))


def _hook_words(copy_dir, mode: str, person: str, program: str, mark: str, launcher=None) -> list[str]:
    """The environment words and then the python command of a hook line, `mark` being `-m gatekeeper.hooks run` or `wait`."""
    if launcher:
        env, python = launcher
    else:
        src = Path(__file__).resolve().parents[1]
        env = [f"PYTHONPATH={shlex.quote(str(src))}", "DO_NOT_TRACK=1"]
        with contextlib.suppress(Exception):
            from .pagedata import relate_program
            env.append(f"RELATE_PROGRAM={shlex.quote(relate_program())}")
        python = shlex.quote(sys.executable)
    return [*env, python, mark, "--copy", shlex.quote(str(copy_dir)), "--mode", mode,
            "--person", shlex.quote(person)] + (["--program", program] if program != TOOL else [])


def wait_command(copy_dir, mode: str, person: str, launcher=None) -> str:
    """The shell line Claude Code runs for the waiting hook. A checkout whose `hooks.py` has no `wait` answers it
    with argparse's own exit code 2, which Claude Code reads as "wake the session", so the checkout is asked first
    (`wait --help`) and a line that fails the question ends 0, as the shared launcher does; a checkout that has it
    runs the waiter itself (`exec`: the waiter's own process is the hook's)."""
    words = _hook_words(copy_dir, mode, person, TOOL, WAIT_MARK, launcher)
    at = words.index(WAIT_MARK)
    probe = " ".join(words[:at + 1]) + " --help >/dev/null 2>&1 || exit 0"
    return f"{probe}; exec env {' '.join(words)}"


def wake_handler(command: str) -> dict:
    """The waiting hook's entry: it runs in the background and wakes Claude on exit code 2, with a long limit
    of its own (Claude Code enforces `timeout` on it too)."""
    return {"type": "command", "command": command, "timeout": WAKE_TIMEOUT, "asyncRewake": True}


def claim_command(copy_dir, session: str | None = None) -> str:
    """The command that takes a task; with `session` (Codex has no shell variable to carry it) the
    command names the session it records under."""
    src = Path(__file__).resolve().parents[1]
    named = f"--session {shlex.quote(session)} " if session else ""
    return (f"PYTHONPATH={shlex.quote(str(src))} {shlex.quote(sys.executable)} -m {MODULE} claim "
            f"--copy {shlex.quote(str(copy_dir))} {named}--choice PART_ID \"task title\"")


def say_back_command(copy_dir, version_id: str = "VERSION_ID", session: str = "SESSION_ID", overturn: bool = False) -> str:
    """The command that records a line about a version, or (`overturn`, with the overturn's id) about an overturn."""
    src = Path(__file__).resolve().parents[1]
    return (f"PYTHONPATH={shlex.quote(str(src))} {shlex.quote(sys.executable)} -m {MODULE} say-back "
            f"--copy {shlex.quote(str(copy_dir))} --{'overturn' if overturn else 'version'} {shlex.quote(version_id)} "
            f"--session {shlex.quote(session)} \"one line\"")


def ask_team_command(copy_dir, session: str = "SESSION_ID") -> str:
    src = Path(__file__).resolve().parents[1]
    return (f"PYTHONPATH={shlex.quote(str(src))} {shlex.quote(sys.executable)} -m {MODULE} ask-team "
            f"--copy {shlex.quote(str(copy_dir))} --session {shlex.quote(session)} \"your question\"")


def pin_reply_command(copy_dir, pin_id: str = "PIN_ID", session: str = "SESSION_ID") -> str:
    src = Path(__file__).resolve().parents[1]
    return (f"PYTHONPATH={shlex.quote(str(src))} {shlex.quote(sys.executable)} -m {MODULE} pin-reply "
            f"--copy {shlex.quote(str(copy_dir))} --pin {shlex.quote(pin_id)} --session {shlex.quote(session)} \"what you did\"")


def give_back_command(copy_dir, session: str = "SESSION_ID") -> str:
    src = Path(__file__).resolve().parents[1]
    return (f"PYTHONPATH={shlex.quote(str(src))} {shlex.quote(sys.executable)} -m {MODULE} give-back "
            f"--copy {shlex.quote(str(copy_dir))} --session {shlex.quote(session)} --reason near")


def decide_command(copy_dir, session: str = "SESSION_ID") -> str:
    src = Path(__file__).resolve().parents[1]
    return (f"PYTHONPATH={shlex.quote(str(src))} {shlex.quote(sys.executable)} -m {MODULE} decide "
            f"--copy {shlex.quote(str(copy_dir))} --session {shlex.quote(session)} "
            "--chose \"what it chose\" --why \"why\" --over \"what it chose over\"")


# ---- the state each session keeps in its working folder -------------------------------------

def state_dir_of(program: str) -> Path:
    """The folder, in a working folder, where this program's sessions keep their state."""
    return CODEX_STATE_DIR if program == CODEX_TOOL else OPENCODE_STATE_DIR if program == OPENCODE_TOOL else STATE_DIR


def find_folder(start) -> Path | None:
    """The working folder that holds `.claude/relate-hooks` (or `.codex/relate-hooks`, or
    `.opencode/relate-hooks`), looking upward from `start`."""
    p = Path(start).resolve()
    for d in (p, *p.parents):
        if any((d / sd).is_dir() for sd in (STATE_DIR, CODEX_STATE_DIR, OPENCODE_STATE_DIR)):
            return d
    return None


def git_top(start) -> Path:
    """The top of the git working tree that holds `start`: the first folder upward holding a `.git`
    file or folder (no subprocess), else `start` itself."""
    p = Path(start).resolve()
    for d in (p, *p.parents):
        if (d / ".git").exists():
            return d
    return p


def session_files(folder) -> list[Path]:
    """Every session state file in the folder, in every state folder (`install.json` is not one)."""
    return [f for d in (STATE_DIR, CODEX_STATE_DIR, OPENCODE_STATE_DIR) for f in (Path(folder) / d).glob("*.json")
            if f.name != "install.json"]


def program_of(folder, session: str) -> str:
    """Which program a session in this folder belongs to, by where its state file is; a session
    with none yet is Claude Code's (as `claim` has always treated it)."""
    name = f"{sha16(session)}.json"
    if not (Path(folder) / STATE_DIR / name).exists():
        for program in (CODEX_TOOL, OPENCODE_TOOL):
            if (Path(folder) / state_dir_of(program) / name).exists():
                return program
    return TOOL


class State:
    """One session's file in the working folder: its Agents, current Work, files recorded and
    what it was told. A lock file keeps two hooks of one session from writing it at once."""

    def __init__(self, folder, session_id: str, state_dir: Path = STATE_DIR):
        self.folder = Path(folder)
        self.dir = self.folder / state_dir
        self.id = sha16(session_id)
        self.path = self.dir / f"{self.id}.json"
        self.data: dict = {}
        self._lock = None

    def __enter__(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        self._lock = os.open(self.dir / f"{self.id}.lock", os.O_RDWR | os.O_CREAT, 0o600)
        oscompat.flock(self._lock, oscompat.LOCK_EX)
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}
        return self

    def __exit__(self, *exc):
        try:
            if exc[0] is None:
                self.save()
        finally:
            os.close(self._lock)

    def save(self) -> None:
        fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=".tmp-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=1)
        oscompat.replace(tmp, self.path)

    def agent(self, key: str) -> dict:
        return self.data.setdefault("agents", {}).setdefault(key, {})


def newest_session(folder) -> Path | None:
    files = sorted(session_files(folder), key=lambda p: p.stat().st_mtime)
    return files[-1] if files else None


# ---- talking to the gatekeeper -------------------------------------------------------------

class Gate:
    """`client.call` and `client.note` for the one copy. After a `GatekeeperDown` every recordable
    request is noted and nothing else is sent; after a `NoAnswer` the run is abandoned and the
    request is never noted (it may have been applied)."""

    def __init__(self, copy_dir, wait: float = CALL_WAIT):
        self.copy = Path(copy_dir)
        self.wait = wait
        self.down = False
        self.noted = 0

    def call(self, request: dict) -> dict | None:
        if self.down:
            return None
        try:
            return client.call(self.copy, request, timeout=self.wait)
        except GatekeeperDown:
            self.down = True
            return None
        except NoAnswer:
            raise Abandon from None

    def submit(self, request: dict, note: bool = True) -> dict | None:
        """The outcome dict, or None when the gatekeeper is down (the request is then noted)."""
        if not self.down:
            answer = self.call({"op": "submit", "request": request})
            if answer is not None:
                return answer.get("outcome") if answer.get("ok") else {
                    "outcome": "invalid", "reason": str(answer.get("error")), "headline": "not accepted"}
        if note:
            client.note(self.copy, {"op": "submit", "request": request})
            self.noted += 1
        return None


def settled(outcome: dict | None) -> bool:
    """True when the thing asked for is in the graph now: accepted, or already there."""
    if outcome is None:
        return False
    if outcome.get("outcome") == "accepted":
        return True
    return "already" in f"{outcome.get('reason', '')} {outcome.get('headline', '')}"


def add_item(gate, kind, item_id, fields):
    return gate.submit({"action": "add_item", "kind": kind, "item_id": item_id, "fields": fields})


def add_link(gate, link, from_id, to_id):
    return gate.submit({"action": "add_link", "link": link, "from_id": from_id, "to_id": to_id})


# ---- reading the graph ---------------------------------------------------------------------

def _dropped_root(below: dict, choice) -> str | None:
    """The part the version drops itself that `choice` is dropped under (its own title when the
    version drops it directly), or None when `choice` is not among the dropped parts."""
    if choice not in below:
        return None
    from . import sorting
    ids = sorting._up(below, choice)  # the part, the part above it, ..., the version
    return below[ids[-2]]["title"]


def _serves(works: list, why: dict | None) -> list[str]:
    """The titles of the parts the helper's work serves under one reason (`why` is None: under a
    carry-on answer), in order, each once."""
    titles = []
    for work in works:
        if (why in work["why"]) if why is not None else work["answer"] == "carry on":
            titles += [c["title"] for c in work["choices"]]
    return list(dict.fromkeys(titles))


def _named_here(works: list, why: dict, below: dict) -> dict:
    """What an opening may name for one warning reason: the parts the helper's work serves under
    it and the dropped parts it names, only when THIS version drops them (`below`); otherwise
    nothing, and the opening stays plain."""
    if why.get("way") == "needs":
        here = why.get("needed") in below
        return {"serves": [why["choice_title"]] if here and why.get("choice_title") else [], "dropped_here": []}
    if why.get("way") == "shared file":
        here = [d["title"] for d in why.get("dropped", []) if d.get("choice") in below]
        return {"serves": _serves(works, why) if here else [], "dropped_here": list(dict.fromkeys(here))}
    return {"serves": _serves(works, why), "dropped_here": []}


def version_entry(v: dict, heard: bool) -> dict:
    """One current version as a hook tells it, before the sorting's answer is put in."""
    return {"id": v["id"], "signer": v["signer"], "at": v["at"], "sentence": v["sentence"],
            "heard": heard, "answer": None, "why": [], "dropped": []}


def fill_entry(entry: dict, res: dict, below: dict, agent_id: str) -> dict:
    """Put the sorting's answer for one Agent (`res` is `sorting.sort_version`'s result, `below` is
    `sorting.dropped_under`) into a version's entry: what the version drops, and the Agent's answer
    and why. An Agent with no recorded work keeps the answer None."""
    me = next((a for a in res["agents"] if a["id"] == agent_id), None)
    entry["dropped"] = [{"id": d["id"], "title": d["title"]} for d in res["dropped"]]
    if me is not None:
        entry["answer"] = me["answer"]
        entry["why"] = [{"way": w.get("way"), "choice_title": w.get("choice_title"),
                         "dropped_root_title": _dropped_root(below, w.get("choice")),
                         "file": w.get("file"), "needed_title": w.get("needed_title"),
                         "dropped_titles": [d.get("title") for d in w.get("dropped", [])],
                         **_named_here(me["works"], w, below)}
                        for w in me["why"]]
        if not entry["why"] and me["answer"] == "carry on":  # the sorting gives a carried-on helper no reason
            entry["why"] = [{"way": "carries on", "serves": _serves(me["works"], None)}]
    return entry


def talk_on(copy_dir=None) -> bool:
    """Whether the `talk` switch is on, read through the one reader of the switches with the copy folder (so the
    names `up` writes in its `switches-on.json` count)."""
    return switches.on(TALK_SWITCH, copy_dir)


# the messages sent to one Agent with the talk turn each answers: one query on any Relate connection; `mine` is
# the turn's id when this same Agent asked it of the team (`ASKED_TEAM`), else null
_MESSAGES_TO = ("MATCH (m:Message)-[:SENT_TO]->(a:Agent {id: $a}) "
                "OPTIONAL MATCH (m)<-[:OF]-(h:Heard)<-[:HEARD]-(a) "
                "WITH m, a, h WHERE h IS NULL "
                "WITH m, a ORDER BY m.at, m.id LIMIT " + str(MESSAGES_VIEW) + " "
                "OPTIONAL MATCH (m)-[:ASKED_IN]->(t:TalkTurn) "
                "OPTIONAL MATCH (t)<-[:ASKED_TEAM]-(a2:Agent {id: $a}) "
                "RETURN m.id AS id, m.at AS at, m.by AS by, m.words AS words, "
                "t.id AS turn, t.asked AS asked, t.kind AS kind, a2.id AS mine "
                "ORDER BY m.at, m.id")


# every message sent to one Agent in one talk turn, to tell which of two answers counts
_COUNTED_ANSWER = ("MATCH (m:Message)-[:ASKED_IN]->(t:TalkTurn {id: $t}) MATCH (m)-[:SENT_TO]->(a:Agent {id: $a}) "
                   "RETURN m.id AS id, m.at AS at")


# the answers this Agent has already heard in one talk turn, other than the counted one, the most recently heard first
_HEARD_OTHER_ANSWERS = ("MATCH (m:Message)-[:ASKED_IN]->(t:TalkTurn {id: $t}) MATCH (m)-[:SENT_TO]->(a:Agent {id: $a}) "
                        "MATCH (m)<-[:OF]-(h:Heard)<-[:HEARD]-(a) WHERE m.id <> $c "
                        "RETURN m.id AS id, m.by AS by, m.words AS words, h.at AS heard_at, m.at AS at")


def messages_to(conn, agent_id: str) -> list[dict]:
    """The messages sent to this Agent that it has not heard, oldest first and at most `MESSAGES_VIEW`, each
    `{"id", "at", "by", "words", "turn", "asked"}`. `asked` is the words of the turn the message answers only when
    that is a `helper` turn this same Agent asked the team ("" for every other message, a message sent from a
    person's own talk turn among them). Of two answers to one question only the counted one (the earlier, a tie to
    the lower id) is given. A copy whose kinds lack Message gives []."""
    from . import sorting
    try:
        rows = sorting.run(conn, _MESSAGES_TO, {"a": agent_id})
    except Exception:   # a copy that cannot answer tells the helper nothing, and the rest of its view stands
        return []
    out, seen, counted = [], set(), {}
    for r in rows:   # the query leaves out heard messages and cuts to MESSAGES_VIEW; a message with two turns has two rows
        if r["id"] in seen:
            continue
        seen.add(r["id"])
        mine = r.get("mine") is not None and r.get("kind") == "helper"
        if mine:   # two answers to one question: the helper is shown the counted one (the earlier, a tie to the lower id)
            if r["turn"] not in counted:
                try:
                    found = sorting.run(conn, _COUNTED_ANSWER, {"a": agent_id, "t": r["turn"]})
                    counted[r["turn"]] = min((str(x.get("at") or ""), str(x["id"])) for x in found)[1]
                except Exception:
                    counted[r["turn"]] = str(r["id"])
            if counted[r["turn"]] != str(r["id"]):
                continue
        out.append({"id": str(r["id"]), "at": str(r.get("at") or ""), "by": str(r.get("by") or ""),
                    "words": str(r.get("words") or ""), "turn": str(r.get("turn") or ""),
                    "asked": str(r.get("asked") or "") if mine else ""})
        if mine:
            try:
                heard = sorting.run(conn, _HEARD_OTHER_ANSWERS, {"a": agent_id, "t": r["turn"], "c": str(r["id"])})
            except Exception:
                heard = []
            if heard:
                h = max(heard, key=lambda x: (str(x.get("heard_at") or ""), str(x.get("at") or ""), str(x["id"])))
                out[-1]["heard_other"] = {"by": str(h.get("by") or ""), "words": str(h.get("words") or "")}
    return out


# the pins, with the picture each is on and the demo step it shows, the parts each is about, who each is sent to, each
# one's states, and what this Agent has heard: read together by `pins_to`
_PINS_ALL = ("MATCH (p:Pin)-[:PINNED_ON]->(pic:Picture) OPTIONAL MATCH (pic)-[:OF]->(s:DemoStep) "
             "RETURN p.id AS id, p.at AS at, p.by AS by, p.n AS n, p.x AS x, p.y AS y, p.w AS w, p.h AS h, p.words AS words, "
             "p.drawn AS drawn, pic.id AS picture, pic.hash AS hash, pic.ext AS ext, s.title AS step ORDER BY p.at, p.id")
_PINS_PARTS = "MATCH (p:Pin)-[:ABOUT]->(c:Choice) RETURN p.id AS pin, c.id AS part, c.title AS title ORDER BY c.id"
_PINS_SENT = "MATCH (p:Pin)-[:SENT_TO]->(a:Agent) RETURN p.id AS pin, a.id AS agent"
_PINS_STATES = "MATCH (s:PinState)-[:OF]->(p:Pin) RETURN p.id AS pin, s.id AS id, s.at AS at, s.state AS state"
_PINS_HEARD = "MATCH (a:Agent {id: $a})-[:HEARD]->(:Heard)-[:OF]->(p:Pin) RETURN DISTINCT p.id AS id"
_PINS_AGENT = "MATCH (a:Agent {id: $a}) RETURN a.tool AS tool"
_PINS_ROUNDS = ("MATCH (r:DesignRound)-[:ROUND_ON]->(p:Pin) OPTIONAL MATCH (r)-[:ROUND_FOR]->(a:Agent) "
                "RETURN p.id AS pin, r.id AS id, r.count AS count, a.id AS owner")


def pins_to(conn, agent_id: str, copy_dir=None) -> list[dict]:
    """The open pins this Agent has not heard that are its to hear, oldest first and at most `PINS_VIEW`, each
    `{"id", "at", "by", "n", "x", "y", "w", "h", "words", "drawn", "picture", "hash", "ext", "step", "parts":
    [{"id", "title"}], "round": {"id", "count", "owner"} or None}`. A pin is its to hear when it is sent to this Agent, or when it is sent to no one and one of
    its parts is served by this Agent's current task (`pins.owners_of`, the reading the talk box uses). A pin whose
    newest state (`pins.newest`: the newest `at`, then the change-log order of `copy_dir` when two share a second, then the id) is
    `done` or `wont` is left out. A copy whose kinds lack Pin gives []."""
    from . import pagedata, pins as pinsmod, sorting
    try:
        rows = sorting.run(conn, _PINS_ALL)
        if not rows:
            return []
        heard = {r["id"] for r in sorting.run(conn, _PINS_HEARD, {"a": agent_id})}
        sent, parts = {}, {}
        for r in sorting.run(conn, _PINS_SENT):
            sent.setdefault(r["pin"], set()).add(r["agent"])
        for r in sorting.run(conn, _PINS_PARTS):
            parts.setdefault(r["pin"], {})[r["part"]] = str(r.get("title") or r["part"])
        states = sorting.run(conn, _PINS_STATES)
        entries = pagedata.log_entries_of(Path(copy_dir))[0] if copy_dir is not None and states else []
        latest = pinsmod.newest(states, pinsmod.tied_seqs(entries, states))
        works: dict = {}
        for r in sorting.run(conn, sorting.WORKS):
            if r["agent"] == agent_id and r["work"] is not None:
                w = works.setdefault(r["work"], {"id": r["work"], "at": None, "choices": []})
                if r["choice"] is not None:
                    w["choices"].append({"id": r["choice"]})
        for r in sorting.run(conn, pagedata.WORK_TIMES):
            if r["agent"] == agent_id and r["work"] in works:
                works[r["work"]]["at"] = r["at"]
        tool = (sorting.run(conn, _PINS_AGENT, {"a": agent_id}) or [{}])[0].get("tool")
        helper = {"id": agent_id, "tool": tool, "works": list(works.values())}
    except Exception:   # a copy that cannot answer tells the helper nothing, and the rest of its view stands
        return []
    try:   # the design round a pin started: a copy whose kinds have no DesignRound has none
        rounds = {r["pin"]: {"id": str(r["id"]), "count": str(r.get("count") or ""), "owner": r.get("owner")}
                  for r in sorting.run(conn, _PINS_ROUNDS)}
    except Exception:
        rounds = {}
    out, seen = [], set()
    for r in rows:
        pid = r["id"]
        if pid in seen or pid in heard or str((latest.get(pid) or {}).get("state") or "") in ("done", "wont"):
            continue
        seen.add(pid)
        mine = sent.get(pid)
        if mine is not None:
            if agent_id not in mine:
                continue
        elif agent_id not in pinsmod.owners_of([helper], set(), list(parts.get(pid, {}))):
            continue
        out.append({"id": str(pid), "at": str(r.get("at") or ""), "by": str(r.get("by") or ""), "n": str(r.get("n") or ""),
                    "x": str(r.get("x") or "0"), "y": str(r.get("y") or "0"), "w": str(r.get("w") or "0"),
                    "h": str(r.get("h") or "0"), "words": str(r.get("words") or ""), "drawn": str(r.get("drawn") or ""),
                    "picture": str(r.get("picture") or ""), "hash": str(r.get("hash") or ""), "ext": str(r.get("ext") or ""),
                    "step": str(r.get("step") or ""),
                    "parts": [{"id": i, "title": t} for i, t in parts.get(pid, {}).items()], "round": rounds.get(pid)})
        if len(out) == PINS_VIEW:
            break
    return out


def view_on(conn, agent_id: str, person_id: str | None, all_versions: bool, with_live: bool = True, kinds=None,
            messages: bool = True, copy_dir=None, handouts: bool = False, pins: bool = False) -> dict:
    """What this Agent needs to know from the graph, on any connection that `sorting.run` takes:
    each current version (signer, time, sentence, whether the Agent heard it, the sorting's answer
    for it and why, what the version drops), the choices that are live (when `with_live`), and
    whether the Person exists. Only unheard versions are sorted unless `all_versions` (stop mode
    needs every answer). With the copy's `kinds` that hold Overturn and its OVERTURNS pairs, also
    `overturns`: each person's overturn of one of this Agent's own Decided or SaidBack lines (a list, empty
    when there is none; no key at all otherwise). `messages` is false for a slip that cannot record `Heard` OF
    `Message`: none are read (nor with the `talk` switch off for `copy_dir`); `handouts` is the same for a hand-off (`Heard OF Handout`,
    `handoutheard.may_hear`) and is false unless the caller says it can be recorded; `pins` is the same for a pin (`may_hear_pins`) and
    is read only with the `pins` switch on. The running `up` answers from this on its own store connection."""
    from . import sorting
    have = {r["id"] for r in sorting.run(conn, "MATCH (a:Agent {id: $id}) RETURN a.id AS id", {"id": agent_id})}
    person = bool(person_id) and bool(sorting.run(
        conn, "MATCH (p:Person {id: $id}) RETURN p.id AS id", {"id": person_id}))
    versions = {}
    for v in sorting.current_versions(conn):
        mine = {r["agent"]: r for r in sorting.heard(conn, v["id"])}.get(agent_id)
        heard = bool(mine and mine["heard"])
        entry = version_entry(v, heard)
        if all_versions or not heard:
            res = sorting.sort_version(conn, v["id"])
            below = sorting.dropped_under(conn, v["id"])  # each dropped part and the part it is under
            fill_entry(entry, res, below, agent_id)
        versions[v["id"]] = entry
    view = {"agent_exists": agent_id in have, "person": person, "versions": versions}
    if with_live:
        view["live"] = [list(x) for x in sorted({(r["id"], r["title"]) for r in sorting.live_choices(conn)})]
    targets = overturn_targets(kinds) if kinds is not None else []
    answers = kinds is not None and answer_overturns_allowed(kinds)
    if targets or answers:
        view["overturns"] = overturns_on(conn, agent_id, targets, answers)
    from . import questionhooks  # nothing is added to the view of a copy with no Question
    asked = questionhooks.facts(conn, agent_id, list(versions))
    for vid, found in asked.pop("versions", {}).items():
        versions[vid].update(found)
    view.update(asked)
    if messages and talk_on(copy_dir):  # the team's messages to the helper (docs/hooks.md, "Asking the team"); nothing is read with the switch off
        sent = messages_to(conn, agent_id)
        if sent:
            view["messages"] = sent
    if handouts and talk_on(copy_dir):  # the hand-offs to the helper's laptop (docs/handout.md, "Hearing a hand-off"); nothing is read with the switch off
        from . import freshhelper, handoutheard  # a tired helper (switch `fresh_helper`) is told so once; nothing is read with the switch off
        wearied = freshhelper.tired(conn, copy_dir, agent_id)
        handed = handoutheard.handouts_to(conn, agent_id, copy_dir, wearied)
        if handed:
            view["handouts"] = handed
        if wearied:
            view["tired"] = wearied
    if pins and switches.is_on(PINS_SWITCH, copy_dir):  # the pins this helper is to hear (docs/pins.md, "The hook note"); nothing is read with the switch off
        pinned = pins_to(conn, agent_id, copy_dir)
        if pinned:
            view["pins"] = pinned
    return view


def overturns_on(conn, agent_id: str, targets: list[tuple], answers: bool = False) -> list[dict]:
    """Each person's overturn of a line this Agent wrote itself, newest first: the overturn's id, kind of
    line, line id, the line as the helper wrote it, the person's name, the record's UTC time and the
    person's words. With `answers`, also each overturn of a `Decided` line (the talk box's, whoever wrote it) that is
    `DECIDED_IN` a `TalkTurn` this Agent `ASKED_TEAM`: the same fields, `line` being the line's `why` (the plan line
    it quoted) and `asked` the helper's question (the one sign that it is an answer). Read-only."""
    from . import sorting
    out = []
    for kind, link, field in targets:
        for r in sorting.run(
                conn, f"MATCH (a:Agent {{id: $a}})-[:{link}]->(t:{kind})<-[:OVERTURNS]-(o:Overturn) "
                      "OPTIONAL MATCH (o)-[:RECORDED_BY]->(p:Person) "
                      f"RETURN o.id AS id, o.at AS at, o.words AS words, p.name AS who, t.id AS target, t.{field} AS line",
                {"a": agent_id}):
            out.append({"id": r["id"], "kind": kind, "target": r["target"], "line": r["line"], "who": r["who"],
                        "at": r["at"], "words": r["words"]})
    if answers:   # the read above starts from the Agent's own DECIDED/SAID link, so the talk box's line never matched
        for r in sorting.run(
                conn, "MATCH (a:Agent {id: $a})-[:ASKED_TEAM]->(q:TalkTurn)<-[:DECIDED_IN]-(t:Decided)<-[:OVERTURNS]-(o:Overturn) "
                      "OPTIONAL MATCH (o)-[:RECORDED_BY]->(p:Person) "
                      "RETURN o.id AS id, o.at AS at, o.words AS words, p.name AS who, t.id AS target, t.why AS line, "
                      "q.asked AS asked",
                {"a": agent_id}):
            out.append({"id": r["id"], "kind": "Decided", "target": r["target"], "line": r["line"] or "", "who": r["who"],
                        "at": r["at"], "words": r["words"], "asked": r["asked"] or ""})
    return sorted(out, key=lambda o: (o["at"] or "", o["id"]), reverse=True)


def read_choice(copy_dir, choice_id: str) -> bool:
    """Whether a Choice has this id, through Relate's read-only server."""
    from . import sorting
    from .pagedata import ReadOnlyConnection
    conn = ReadOnlyConnection(Path(copy_dir) / "graph")
    try:
        return bool(sorting.run(conn, "MATCH (c:Choice {id: $id}) RETURN c.id AS id", {"id": choice_id}))
    finally:
        conn.close()


def read_view(copy_dir, agent_id: str, person_id: str | None, all_versions: bool) -> dict:
    """`view_on` through Relate's live read-only server (`pagedata.ReadOnlyConnection`): the way
    the hooks read before they asked `up`. Kept so a test can compare the two."""
    from .pagedata import ReadOnlyConnection
    kinds = None
    with contextlib.suppress(Exception):
        from .copy import Copy
        kinds = Copy.open(copy_dir).kinds  # the kinds in force: the overturns are read only where they are held
    conn = ReadOnlyConnection(Path(copy_dir) / "graph")
    try:
        return view_on(conn, agent_id, person_id, all_versions, kinds=kinds, copy_dir=copy_dir)
    finally:
        conn.close()


# ---- what a helper is told -----------------------------------------------------------------

def why_text(why: list, shared_shown: int | None = None) -> str:
    """The sorting's reasons as one plain line. Every title and file path was written by a helper,
    so each is shown as a quoted name: one line, control characters gone, cut short."""
    parts, shared = [], 0
    for w in why:
        if w.get("way") == "shared file" and shared_shown is not None:
            shared += 1
            if shared > shared_shown:
                continue
        if w.get("way") == "dropped choice":
            parts.append(f"its work serves {quoted(w.get('choice_title'))}, which is no longer live")
        elif w.get("way") == "shared file":
            names = ", ".join(quoted(t) for t in (w.get("dropped_titles") or [])[:3])
            parts.append(f"its work changed {quoted(w.get('file'))}, which work for {names} also changed")
        else:
            parts.append(f"{quoted(w.get('choice_title'))} needs {quoted(w.get('needed_title'))}, "
                         "which is no longer live")
    if shared_shown is not None and shared > shared_shown:
        parts.append(f"and {shared - shared_shown} more shared files")
    return "; ".join(dict.fromkeys(parts))


def meaning(entry: dict, shared_shown: int | None = None) -> str:
    """What one version means for this Agent's work, from the sorting's fields."""
    answer = entry["answer"]
    if answer is None:
        return "this helper has no recorded work under a part, so the sorting has no answer for it."
    if answer == "carry on":
        return "nothing changes for this helper's work: its work serves a part the change keeps."
    return f"{answer}: {why_text(entry['why'], shared_shown)}."


def dropped_text(entry: dict) -> str:
    names = [quoted(d["title"]) for d in entry["dropped"]]
    if not names:
        return "This change drops no part."
    more = f" and {len(names) - 5} more" if len(names) > 5 else ""
    return f"This change drops: {', '.join(names[:5])}{more}."


def local_time(at) -> str | None:
    """A saved UTC time as HH:MM on this laptop's clock, or None when it is missing or unreadable."""
    try:
        return datetime.strptime(at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone().strftime("%H:%M")
    except (TypeError, ValueError):
        return None


def person_name(name) -> str:
    """A signer's name for a person to read: a name stored all in lower case starts with a capital."""
    name = plain(name or "someone", 60)
    return name[:1].upper() + name[1:] if name.islower() else name


def _list(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _some(names: list[str]) -> str:
    """Up to three names, then "and N more"."""
    return _list(names) if len(names) <= 3 else f"{', '.join(names[:3])} and {len(names) - 3} more"


def opening_text(entry: dict) -> str:
    """The first sentence a helper hears, built from the data only: the part its work serves, who
    made the change and when (the laptop's own time). A stopped helper is told to stop; the
    opening names a part only when this change drops it (directly or with the part it is under),
    otherwise it names none. A warned helper hears the part its work serves and the reason; a
    carried-on helper hears the part its work serves; with no part in the data both fall back to
    a plain sentence. Names are plain and cut short."""
    signer = person_name(entry["signer"])
    at = local_time(entry["at"])
    answer = entry["answer"]
    if answer == "stop":
        served, roots = [], []
        for w in entry["why"]:
            # a part counts only when this change drops it (directly or with the part it is under)
            if w.get("way") == "dropped choice" and w.get("dropped_root_title"):
                served.append(plain(w.get("choice_title")))
                roots.append(plain(w.get("dropped_root_title")))
        served, roots = list(dict.fromkeys(served)), list(dict.fromkeys(roots))
        if not served:
            return (f"{signer} made a change" + (f" at {at}." if at else ".")
                    + " The part your task serves is no longer in the product. Stop.")
        withs = [s for s in served if s not in roots]
        when = f"by {signer} at {at}" if at else f"by {signer}"
        first = f"{_list(roots)} {'was' if len(roots) == 1 else 'were'} dropped {when}"
        if withs:
            first += f", and {_list(withs)} with {'it' if len(roots) == 1 else 'them'}"
            task = f"{_list(served)} {'was' if len(served) == 1 else 'were'} your task{'' if len(served) == 1 else 's'}."
        else:
            task = "That was your task." if len(served) == 1 else "Those were your tasks."
        return f"{first}. {task} Stop."
    made = f"{signer} made a change at {at}." if at else f"{signer} made a change."
    plain_sentence = {"warning": f"{made} Your task may be affected.",
                      "carry on": f"{made} Your task carries on."}.get(answer, made)
    if answer == "carry on":
        parts = [plain(s) for w in entry["why"] for s in (w.get("serves") or []) if s]
        reason = None
    elif answer == "warning":
        parts, reason = [], None
        for w in entry["why"]:  # the first reason this change really stands behind is the one told
            serves = list(dict.fromkeys(plain(s) for s in (w.get("serves") or []) if s))
            if not serves:
                continue
            if w.get("way") == "needs" and w.get("needed_title"):
                parts, reason = serves, ("needs", plain(w["needed_title"]))
            elif w.get("way") == "shared file" and w.get("file"):
                names = list(dict.fromkeys(plain(s) for s in (w.get("dropped_here") or []) if s))
                if names:
                    parts, reason = serves, ("shares", quoted(w["file"]), names)
            if reason:
                break
    else:
        return made
    parts = list(dict.fromkeys(parts))
    if not parts:
        return plain_sentence
    one = len(parts) == 1
    shown = _some(parts)
    task = f"Your task, {shown}," if one else f"Your tasks, {shown},"
    if answer == "carry on":
        return f"{made} {task} {'carries' if one else 'carry'} on."
    if reason[0] == "needs":
        what = f"{'needs' if one else 'need'} {reason[1]}, which was dropped."
    else:
        names = reason[2]
        what = (f"{'shares' if one else 'share'} {reason[1]} with {_some(names)}, which "
                f"{'was' if len(names) == 1 else 'were'} dropped.")
    return f"{made} {task} {what} Check it still makes sense before you go on."


def sentence_text(sentence) -> str:
    """The signer's own words, on one line: line breaks and control characters shown as spaces."""
    text = re.sub(r"[\x00-\x1f\x7f\x85\u2028\u2029]+", " ", sentence or "")
    if len(text) > SENTENCE_MAX:
        return f"{text[:SENTENCE_MAX]} (the first {SENTENCE_MAX} of {len(text)} characters)"
    return text


def _question_lines(entry: dict, copy_dir, session: str, switch_copy=None) -> tuple[list[str], list[str]]:
    """What a version adds about open questions (`questionhooks.version_lines`): no lines for a
    version with no question in it."""
    if not (entry.get("asks") or entry.get("picks") or entry.get("mine")):
        return [], []
    from . import questionhooks
    return questionhooks.version_lines(entry, copy_dir, session, switch_copy)


def version_facts(entry: dict, agent_name: str, copy_dir=None, session: str = "SESSION_ID", codex: bool = False,
                  option_copy=None, clash: str | None = None, switch_copy=None) -> str:
    signer = person_name(entry["signer"])
    lead, extra = _question_lines(entry, option_copy, session, switch_copy)
    cap = CODEX_CONTEXT_MAX - sum(len(x) + 1 for x in lead + extra)
    lines = [opening_text(entry),
             f"A change is current: version {plain(entry['id'], 64)}, made by {signer} at {entry['at'] or 'an unknown time'}.",
             f"Sentence from {signer}, word for word: \"{sentence_text(entry['sentence'])}\"",
             dropped_text(entry),
             f"For this helper ({plain(agent_name, 60)}): {meaning(entry, SHARED_SHOWN if codex else None)}"]
    if copy_dir is not None:  # a fact about the command that records the helper's own reading
        lines.append("This helper's own reading of this change, one line in its own words for the people "
                     f"on the team, is recorded by running: {say_back_command(copy_dir, str(entry['id']), session)}")
    if clash and copy_dir is None:  # the sentence about `--clash` goes only after the say-back command
        clash = None
    if clash and codex and len("\n".join([*lines, clash])) > cap:  # Codex cuts it before the say-back fact itself
        clash = None
    if codex:  # Codex cuts a hook's text past its cap: cut the middle facts, never the first, the sentence or the last
        for drop in (3, 1):
            if len("\n".join(lines)) > cap:
                lines.pop(drop)
        over = len("\n".join(lines)) - cap
        if over > 0:  # still too long: the "what it means" line (just before the say-back statement) is cut short
            at = -2 if copy_dir is not None else -1
            lines[at] = plain(lines[at], max(60, len(lines[at]) - over))
    if extra:  # the asks and picks lines come before what the change means for this helper
        at = len(lines) - (2 if copy_dir is not None else 1)
        lines[at:at] = extra
    if lead:  # the first sentence for this helper's option replaces the opening when the sorting has no answer
        lines[0:0 if entry["answer"] is not None else 1] = lead
    if clash:  # the sentence on raising a clash: the last line, after the say-back command
        lines.append(clash)
    return "\n".join(lines)


def overturn_facts(o: dict, codex: bool = False, copy_dir=None, session: str = "SESSION_ID") -> str:
    """The facts of one overturn of this helper's own line: who overturned it and when (local time), the
    helper's own line quoted and cut short as the facts quote names, and the person's words word for word
    on their own marked line. Facts, never orders; nothing the helper wrote travels unquoted."""
    signer = person_name(o["who"])
    at = local_time(o["at"])
    what = "a choice you logged" if o["kind"] == "Decided" else "a line you said back"
    if o.get("asked"):   # stand-in words (picks page): the talk box's answer from the plan to this helper's question, overturned
        what = f"the talk box's answer from the plan to your question {quoted(o['asked'])}"
    first = f"{signer} overturned {what}" + (f" at {at}." if at else ".")
    earlier = o.get("replaces")
    if earlier:  # the helper was told an earlier overturn of this same line
        before = local_time(earlier["at"])
        first += f" This replaces {person_name(earlier['who'])}'s earlier overturn" + (f" at {before}." if before else ".")
    words = sentence_text(o["words"]).replace('"', "'")  # the person's own double quotes become single, as `quoted` does
    lines = [first,
             (f"What was overturned, the plan line it quoted: {quoted(o['line'])}" if o.get("asked")  # stand-in words (picks page)
              else f"What was overturned, your own line: {quoted(o['line'])}"),
             f"Words from {signer}, word for word: \"{words}\""]
    if copy_dir is not None:  # this helper may record its one line about it
        lines.append("Your one line about it is recorded by running: "
                     + say_back_command(copy_dir, str(o["id"]), session, overturn=True))
    return "\n".join(lines)


def deny_reason(entry: dict, shared_shown: int | None = None, switch_copy=None) -> str:
    signer = person_name(entry["signer"])
    lead, extra = _question_lines(entry, None, "SESSION_ID", switch_copy)
    opening = " ".join([*lead, *([] if lead and entry["answer"] is None else [opening_text(entry)])])
    return (f"{opening} {DISPLAY_NAME}'s sorting stops this helper. This change was made by {signer} "  # stand-in words (picks page)
            f"at {entry['at'] or 'an unknown time'}. Sentence from {signer}, word for word: "
            f"\"{sentence_text(entry['sentence'])}\" {dropped_text(entry)} {''.join(x + ' ' for x in extra)}"
            f"For this helper: {meaning(entry, shared_shown)}")


def intro_text(copy_dir, live: list, work: dict | None, session: str | None = None, options=None,
               decides: bool = False, session_id: str = "SESSION_ID") -> str:
    lines = [f"Work in this folder is recorded with {DISPLAY_NAME}, which keeps a shared record for the team. "  # stand-in words (picks page)
             f"A task is recorded by running: {claim_command(copy_dir, session)}"]
    if decides:  # a fact about the command that records the helper's own choices
        lines.append("This helper's own choices, one line each (what it chose, why, what over; and anything it "
                     "made smaller than asked, as left out, by adding --left-out), are recorded for the team by "
                     f"running: {decide_command(copy_dir, session_id)}")
    task = None
    if work and work.get("option"):  # a task on an option: the line says whether it is settled
        from . import questionhooks
        work, task = questionhooks.task_for_intro(work, options, copy_dir)
    if work:
        lines.append(task or f"This session's current task is {quoted(work.get('title'))}, serving the part "
                     f"{quoted(work.get('choice_title') or work.get('choice'))}.")
    if live:
        shown = "; ".join(f"{c} {quoted(t)}" for c, t in live[:LIVE_SHOWN])
        more = f" (and {len(live) - LIVE_SHOWN} more)" if len(live) > LIVE_SHOWN else ""
        lines.append(f"The parts that are live now ({min(len(live), LIVE_SHOWN)} of {len(live)} shown): {shown}{more}.")
    else:
        lines.append("No part is live yet (0 of 0).")
    return "\n".join(lines)


# stand-in words (picks page)
PIN_OPEN_DRAWN = "Open the picture with the numbered marks: {path}."
PIN_OPEN_PLAIN = "Open the picture: {path}."
PIN_NO_FILE = "The picture has not reached this laptop yet, so the spot is given in words only."
PIN_ASK = "Make the change in your work on {where}; when you have, reply with: {command}"
PIN_ASK_MANY = ("Make each change in your work on {where}; when you have, reply with this command, with the pin's id in place of "
                "PIN_ID: {command}")
WAKE_PINS = ("This came while you were idle: the note above asks for a change in your own work. Make it, then reply as the note "
             "says.")


def _percent(value) -> int:
    try:
        return max(0, min(100, round(float(value) * 100)))
    except (TypeError, ValueError):
        return 0


def _pin_spot(p: dict) -> str:
    spot = f"at {_percent(p.get('x'))}% across, {_percent(p.get('y'))}% down"
    if _percent(p.get("w")) or _percent(p.get("h")):
        spot += f" (a box {_percent(p.get('w'))}% wide, {_percent(p.get('h'))}% tall)"
    return spot


def pin_picture_path(copy_dir, group: list[dict]) -> tuple[str | None, bool]:
    """The file a helper opens for one picture's pins: (the absolute path, whether it is a drawn copy). The newest
    pin's drawn copy that is here, else the picture itself, else (None, False): the file has not arrived."""
    pictures = Path(copy_dir).resolve() / "pictures"
    for p in sorted(group, key=lambda x: (x["at"], x["id"]), reverse=True):
        if p.get("drawn") and pins_hash_ok(p["drawn"]) and (pictures / f"{p['drawn']}.png").is_file():
            return str(pictures / f"{p['drawn']}.png"), True
    first = group[0]
    if pins_hash_ok(first.get("hash")) and first.get("ext") in ("png", "jpg") and (pictures / f"{first['hash']}.{first['ext']}").is_file():
        return str(pictures / f"{first['hash']}.{first['ext']}"), False
    return None, False


def pins_hash_ok(value) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def pin_note(group: list[dict], copy_dir, session: str = "SESSION_ID", agent: str | None = None) -> str:
    """One picture's unheard pins as one note in a person's words: who pinned, on what picture and which part, each pin
    numbered as it is on the picture with its spot in words, the path to the picture to open, and the command that
    replies. With design options on, each pin whose design round this `agent` owns, or that has no owner yet (the pin's
    own reading gave it to this agent), adds the round's job lines."""
    group = sorted(group, key=lambda p: (int(p["n"]) if p["n"].isdigit() else 0, p["at"], p["id"]))
    who = list(dict.fromkeys(person_name(p["by"]) if plain(p["by"]) else "Someone" for p in group))
    many = len(group) > 1
    pic = f"the picture of the step “{plain(group[0]['step'], 100)}”" if group[0].get("step") else "a picture"
    parts = list(dict.fromkeys(plain(x["title"], 100) for p in group for x in p["parts"]))
    where = _list(parts) if parts else "your task"
    head = f"{_list(who)} pinned {f'{len(group)} notes' if many else 'a note'} on {pic}" + (f" ({_list(parts)})" if parts else "") + ":"
    lines = []
    for p in group:
        mark = f"{p['n']}. " if p["n"] else "- "
        by = f"{person_name(p['by'])}: " if len(who) > 1 else ""
        lines.append(f"{mark}{by}“{plain(p['words'], MESSAGE_TEXT_MAX).replace('“', '‘').replace('”', '’')}” {_pin_spot(p)}"
                     + (f" [pin {p['id']}]" if many else "") + ".")
    path, drawn = pin_picture_path(copy_dir, group)
    seen = PIN_NO_FILE if path is None else (PIN_OPEN_DRAWN if drawn else PIN_OPEN_PLAIN).format(path=path)
    if many:
        ask = PIN_ASK_MANY.format(where=where, command=pin_reply_command(copy_dir, "PIN_ID", session))
    else:
        ask = PIN_ASK.format(where=where, command=pin_reply_command(copy_dir, group[0]["id"], session))
    jobs = []
    if agent:
        from . import design, designhooks
        if design.switched_on(copy_dir):
            jobs = [line for p in group if p.get("round") and p["round"].get("owner") in (agent, None)
                    for line in designhooks.job_lines(copy_dir, p["round"], agent, session, p)]
    return "\n".join([head, *lines, seen, ask, *jobs])


def pin_groups(sent: list[dict], skip: set, limit: int, used: int) -> list[list[dict]]:
    """The unheard pins not in `skip`, grouped by picture (the oldest picture first): whole groups while they fit in
    `PINS_SHOWN` pins; every group is cut to `PINS_SHOWN` pins and the first is always shown. `limit` and `used` are not
    applied here: the caller keeps its own count of characters against `limit`."""
    groups: dict = {}
    for p in sent:
        if p["id"] not in skip:
            groups.setdefault(p["picture"] or p["hash"] or p["id"], []).append(p)
    out, count = [], 0
    for g in groups.values():
        g = g[:PINS_SHOWN]
        if out and count + len(g) > PINS_SHOWN:
            break
        out.append(g)
        count += len(g)
    return out


def message_text(m: dict) -> str:
    """One message to a helper in plain words: the answer to the question it was sent for, only when the message
    answers a question this helper asked the team (`asked` is "" for every other message), and who sent it
    (a person's name; none for a message the program wrote)."""
    words = quoted(m.get("words"), MESSAGE_TEXT_MAX)
    by = plain(m.get("by"), 60)
    other = m.get("heard_other")
    if m.get("asked") and other:
        return ANSWER_COUNTED_LINE.format(counted_by=by, counted_words=plain(m.get("words"), MESSAGE_TEXT_MAX),
                                          later_by=plain(other.get("by"), 60),
                                          later_words=plain(other.get("words"), MESSAGE_TEXT_MAX))
    sender = f" (sent by {by})" if by else ""
    if m.get("asked"):
        return f"The team answered this helper's question {quoted(m['asked'], MESSAGE_TEXT_MAX)}: {words}{sender}"
    return f"A message from the team for this helper: {words}{sender}"


def ask_team_statement(copy_dir, session: str) -> str:
    """The sentence of the session opening on the ask-team command: when to use it, and the command."""
    return ("A question for the team, one this helper cannot settle itself, is recorded by running the command below; "
            "the team's answer is shown to the helper at a later step, once someone answers: " + ask_team_command(copy_dir, session))


def give_back_statement(copy_dir, session: str, part: str | None = None) -> str:
    """The sentence of the session opening on the give-back command (the switch `work_list`): when to use it, where the
    state note goes, and the command."""
    from . import giveback
    path = giveback.note_path(part if isinstance(part, str) and part.startswith("choice-") else "PART_ID")   # a part of the plan, never an option
    return (f"If this helper cannot finish its part (its sign-in is near its limit, or it must stop), first write a short "   # stand-in words (picks page)
            f"state note at {path} (what is finished, what is left in order, and where the work is) and commit it on "   # stand-in words (picks page)
            "this branch, then give the part back to the team by running the command below (--reason near, ended or "   # stand-in words (picks page)
            "cap): " + give_back_command(copy_dir, session))   # stand-in words (picks page)


def part_report_statement(part: str | None = None) -> str:
    """The sentence of the session opening on the helper's own report (the switch `part_reports`): where it goes and what
    it holds."""
    from . import partreport
    path = partreport.report_path(part if isinstance(part, str) and part.startswith("choice-") else "PART_ID")   # a part of the plan, never an option
    return (f"Before this helper ends, it writes its report at {path} (what it did, what is left in order, where the work is, "   # stand-in words (picks page)
            "and the last test result) and commits it on this branch.")   # stand-in words (picks page)


NOTE_STATEMENT = ("Something read for this project (a page, a thread, a talk, another team's entry) is saved "
                  "for the whole team as a research note, with what it supports, contradicts or concerns, "
                  "by running the command below. Pasted or copied text is saved to a file first and the file passed "
                  "with --text-file FILE; for a web page, its web address goes in --address URL instead of "
                  "--text-file. An --address is a web address or a short label, never an id: ")


def with_note_statement(intro: str, copy_dir, session: str) -> str:
    """The session-start text with the statement of the note command after its first line (the one
    about how a task is recorded)."""
    from . import research
    first, _, rest = intro.partition("\n")
    return "\n".join([first, NOTE_STATEMENT + research.note_command(copy_dir, session), *([rest] if rest else [])])


# stand-in words (picks page)
WAKE_READ = ("This came while you were idle: write your one-line reading, then stop; do not start new work "
             "because of it.")
# stand-in words (picks page)
WAKE_QUIET = "This came while you were idle: do not start new work because of it."


# ---- one hook run --------------------------------------------------------------------------

class Run:
    """One hook call: its input, the copy, the mode and this session's state."""

    def __init__(self, copy_dir, mode: str, person: str, data: dict, program: str = TOOL):
        self.copy = Path(copy_dir)
        self.mode, self.person, self.data = mode, person, data
        self.told_now: tuple[list, list] = ([], [])  # what `hear` told last: versions, overturns
        self.program = program
        self.codex = program == CODEX_TOOL
        self.opencode = program == OPENCODE_TOOL
        self.late_ids = self.codex or self.opencode  # session ids that are time-ordered: their last characters tell them apart
        self.tool = CODEX_TOOL if self.codex else OPENCODE_TOOL if self.opencode else TOOL
        self.state_dir = state_dir_of(program)
        self.event = data.get("hook_event_name")
        self.session = str(data.get("session_id") or "")
        self.inner = str(data.get("agent_id") or "")
        if self.opencode and data.get("parent_session_id"):  # a task-tool child: an inner helper of its parent session
            self.session, self.inner = str(data["parent_session_id"]), self.session
        if self.late_ids:  # no CLAUDE_PROJECT_DIR: the top of the git tree that holds the session's cwd
            self.cwd = Path(data.get("cwd") or os.getcwd()).resolve()
            self.folder = git_top(self.cwd)
            workdir = (data.get("tool_input") or {}).get("workdir") if self.opencode and isinstance(data.get("tool_input"), dict) else None
            if isinstance(workdir, str) and workdir.strip() and data.get("tool_name") == "Bash":  # OpenCode's shell call runs there
                self.cwd = Path(self.cwd, os.path.expanduser(workdir)).resolve()
        else:
            self.folder = Path(os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or os.getcwd()).resolve()
            # where the shell is now (Claude Code keeps it inside its allowed folders), not always the project folder
            self.cwd = Path(data["cwd"]).resolve() if isinstance(data.get("cwd"), str) and data["cwd"] else self.folder
        self.gate = Gate(self.copy, END_WAIT if self.event == "SessionEnd" else CALL_WAIT)
        self.copy_name = client.copy_name(self.copy) or "copy"
        self.agent_id = agent_item_id(self.copy_name, self.session, self.inner)
        self.key = self.inner or "main"
        # Codex session ids are time-ordered, so their first characters repeat: its Agents use the last 8
        self.agent_name = agent_name(f"{self.folder.name} {short_session(self.session, self.late_ids)}" + (f" ({data.get('agent_type') or (self.inner[-6:] if self.opencode else self.inner[:6])})"
                                                                           if self.inner else ""))
        self.person_id = None
        with contextlib.suppress(Exception):
            self.person_id = named_id(self.copy, "Person", person)
        self.st: State | None = None
        self.shell_start: float | None = None
        self.sessions_flag: bool | None = None  # what the running gatekeeper says about taking session records
        self.decided_flag: bool | None = None  # what it says about taking a helper's choices
        self.told_now: tuple[list, list] = ([], [])  # what the last `hear` told: the versions, the overturns
        self.woke_pins = False  # whether the last waking `hear` told a pin
        self.answered = False  # whether the last `hear` got the gatekeeper's answer (a look with none has seen nothing)

    # -- registering the Agent and its Work
    def register(self) -> None:
        ag = self.st.agent(self.key)
        ag.setdefault("id", self.agent_id)
        if not ag.get("registered"):
            request = {"action": "add_item", "kind": "Agent", "item_id": self.agent_id,
                       "fields": {"name": self.agent_name, "tool": self.tool}}
            outcome = self.gate.submit(request, note=False)
            if settled(outcome) or (outcome and "taken" in outcome.get("reason", "")):
                ag["registered"] = True
            elif outcome is None and not ag.get("noted"):
                client.note(self.copy, {"op": "submit", "request": request})  # once per session
                self.gate.noted += 1
                ag["noted"] = True
        work = self.st.data.get("work")
        if self.inner and work and ag.get("registered") and work["id"] not in ag.setdefault("took", []):
            # an inner helper works on the session's current task, which several Agents may take
            add_link(self.gate, "TOOK", self.agent_id, work["id"])
            ag["took"].append(work["id"])  # when down it is noted, once

    def register_signin(self) -> None:
        """With the switch `work_list` on, once per session and only for a session's main Agent whose own record is in
        the plan: find the sign-in this session runs under (`signins.find`: the tool's folder in this session's own
        environment matched against the laptop's signins file, in the kit home, the copy folder's parent) and record the
        SignIn item and `RUNS_UNDER` from this Agent. A session that matches no sign-in records nothing and says
        nothing, and a failure (no kinds, no slip, the gatekeeper down, an unreadable file) never reaches the helper:
        it is tried again at the next `SessionStart` or claim. Nothing is read from a token or a key."""
        ag = self.st.agent(self.key)
        if self.inner or ag.get("signin") in ("done", "none") or not ag.get("registered"):
            return
        if not switches.is_on(SWITCH_WORK_LIST, self.copy):
            return
        tool = SIGNIN_TOOL.get(self.program)
        if tool is None:
            return
        try:
            from . import signins
            entry = signins.find(Path(self.copy).parent, tool, os.environ)
            if entry is None:
                ag["signin"] = "none"
                return
            signins.runs_under(self.copy, self.agent_id, signins.ensure(self.copy, tool, entry["label"]))
            ag["signin"] = "done"
        except Abandon:
            raise
        except Exception:  # a sign-in that cannot be recorded must never stop a helper
            return

    def register_session(self, ag: dict) -> None:
        """The session's own record (a Session item and the REGISTERED link), once per session and
        only for a session's main Agent, and only when the copy's kinds and the laptop's helper slip
        allow it; else nothing is written and the hooks work as they did. The running gatekeeper's
        `sessions` flag decides (the disk only when it is down or too old to send one). A session marked
        "no" is asked again at its next moment (in `record` mode only at SessionStart and
        UserPromptSubmit, so it adds no call per tool call)."""
        state = ag.get("session")
        if self.inner or state in ("done", "noted"):
            return
        if not (ag.get("registered") or ag.get("noted")):
            return  # the Agent is not in the graph (or noted) yet
        if state == "no" and self.mode == "record" and self.event not in ("SessionStart", "UserPromptSubmit"):
            return
        if state in (None, "no"):
            allowed = self.sessions_allowed_now(state is None or self.event == "SessionStart")
            if not allowed:
                ag["session"] = "no"
                return
            state = ag["session"] = "start"
        sid = session_item_id(self.copy_name, self.agent_id)
        add = {"action": "add_item", "kind": "Session", "item_id": sid,
               "fields": {"session": self.session[:SESSION_ID_MAX], "reach": reach_of(self.program, self.session),
                          "folder": str(self.folder)[:FOLDER_MAX]}}
        link = {"action": "add_link", "link": "REGISTERED", "from_id": self.agent_id, "to_id": sid}
        if state == "start":
            outcome = self.gate.submit(add, note=False)
            if settled(outcome) or (outcome and "taken" in outcome.get("reason", "")):
                state = ag["session"] = "item"
            elif outcome is None:  # the gatekeeper is down: both are noted, once
                client.note(self.copy, {"op": "submit", "request": add})
                client.note(self.copy, {"op": "submit", "request": link})
                self.gate.noted += 2
                ag["session"] = "noted"
                return
            else:
                ag["session"] = "no"  # refused: asked again at a later moment, as any "no" is
                return
        outcome = self.gate.submit(link, note=False)
        if settled(outcome):
            ag["session"] = "done"
        elif outcome is None:
            client.note(self.copy, {"op": "submit", "request": link})
            self.gate.noted += 1
            ag["session"] = "noted"
        else:
            ag["session"] = "no"

    def sessions_allowed_now(self, may_read_disk: bool) -> bool:
        """Whether session records may be written now. The running gatekeeper's own answer when it
        sends one (it checks against the slip it holds, which may be older than the one on disk, so a
        record it would refuse is never sent); else, when it is down or too old to send it, the copy's
        folder (`sessions_allowed`) at a session's first moment and at each session start."""
        if self.sessions_flag is None and not self.gate.down:
            self.view()  # one call, answered `unchanged` when nothing moved
        if self.sessions_flag is not None:
            return self.sessions_flag
        return may_read_disk and sessions_allowed(self.copy)

    def end_session(self) -> None:
        """A session's end: an Ended item and the ENDED link, only for a session whose own record was
        made (or noted); nothing else, and no output. Noted when the gatekeeper is down."""
        ag = self.st.agent(self.key)
        if self.inner or ag.get("session") not in ("item", "done", "noted") or ag.get("ended"):
            return
        self.write_ended(ag)

    def end_subhelper(self) -> None:
        """A sub-helper's end (Claude Code's `SubagentStop`, an OpenCode task child's `Stop`): the same Ended item
        and ENDED link from its inner Agent as a main agent's end, once, and only for an inner Agent that was
        registered (or noted) and where the session records are allowed. It has no Session item and no REGISTERED
        link: that is what tells a finished sub-helper from an ended session. No output, ever."""
        ag = self.st.agent(self.key)
        if not self.inner or ag.get("ended") or not (ag.get("registered") or ag.get("noted")):
            return
        if not self.sessions_allowed_now(True):
            return
        self.write_ended(ag)

    def resumed(self) -> None:
        """A sub-helper that had an end record has a moment again (it was resumed): its end no longer stands. The
        records are only ever added, so the resume is a dated mark: a `Heard` item with no version (`resume_item_id`),
        so its latest activity is later than its end until the next end, which writes a new `Ended` item. A repeated
        end with nothing in between still writes nothing. No output; noted like any record when the gatekeeper is down."""
        ag = self.st.agent(self.key)
        if not (self.inner and ag.get("ended")):
            return
        ag["ended"] = False
        hid = resume_item_id(self.copy_name, self.agent_id, ag.get("ends", 0))
        add_item(self.gate, "Heard", hid, {})
        add_link(self.gate, "HEARD", self.agent_id, hid)

    def write_ended(self, ag: dict) -> None:
        n = ag.get("ends", 0)   # how many ends of this Agent are written (a main session has one)
        eid = ended_item_id(self.copy_name, self.agent_id, n)
        add = {"action": "add_item", "kind": "Ended", "item_id": eid, "fields": {}}
        link = {"action": "add_link", "link": "ENDED", "from_id": self.agent_id, "to_id": eid}
        outcome = self.gate.submit(add, note=False)
        if outcome is None:
            client.note(self.copy, {"op": "submit", "request": add})
            client.note(self.copy, {"op": "submit", "request": link})
            self.gate.noted += 2
            ag["ended"] = True
            ag["ends"] = n + 1
            return
        if not (settled(outcome) or "taken" in outcome.get("reason", "")):
            return
        outcome = self.gate.submit(link, note=False)
        if outcome is None:
            client.note(self.copy, {"op": "submit", "request": link})
            self.gate.noted += 1
        if outcome is None or settled(outcome):
            ag["ended"] = True
            ag["ends"] = n + 1

    def link_person(self, view: dict) -> None:
        ag = self.st.agent(self.key)
        if ag.get("works_for") or not view["person"] or not view["agent_exists"] or not self.person_id:
            return
        add_link(self.gate, "WORKS_FOR", self.agent_id, self.person_id)
        if not self.gate.down:
            ag["works_for"] = True

    # -- reading, cached by the copy's last change number
    def view(self) -> dict | None:
        """The current view of the graph for this Agent, or None (the gatekeeper is down or the
        graph cannot be read: the call goes through, nothing is told). One call to `up`: it
        answers `unchanged` when the copy's last change number is the cached one."""
        ag = self.st.agent(self.key)
        all_versions = self.mode == "stop"
        start = self.event == "SessionStart"  # session start also needs the live choices
        cached = ag.get("view")
        usable = bool(cached) and cached.get("all") == all_versions and (not start or "live" in cached)

        def ask(since):
            return self.gate.call({"op": "start" if start else "unheard", "agent": self.agent_id,
                                   "person": self.person_id, "all": all_versions, "since": since})
        answer = ask(cached.get("last_change") if usable else None)
        if (usable and answer is not None and answer.get("ok") and answer.get("unchanged")
                and answer.get("overturns") is True and "overturns" not in cached):
            answer = ask(None)  # the saved view came from an older `up` that could not tell overturns: read it again
            usable = False
        if answer is not None and not answer.get("ok") and UNKNOWN_OP in str(answer.get("error")):
            return self.view_by_server(ag, all_versions)
        if answer is None or not answer.get("ok"):
            return None
        if isinstance(answer.get("sessions"), bool):
            self.sessions_flag = answer["sessions"]
        if isinstance(answer.get("decided"), bool):
            self.decided_flag = answer["decided"]
        if answer.get("unchanged") and usable:
            if isinstance(answer.get("asks"), bool):
                cached["asks"] = answer["asks"]
                ag["asks_at"] = time.time()
            return cached
        view = answer.get("view")
        if not isinstance(view, dict):
            return None
        if not isinstance(answer.get("overturns"), bool) and not ag.get("restart_noted"):
            # an older `up`: it cannot tell what a person overturned; the note and the copy's kinds are
            # kept in the session's state, so it prints once and the copy folder is opened once
            if "overturn_kinds" not in ag:
                ag["overturn_kinds"] = False
                with contextlib.suppress(Exception):
                    from .copy import Copy
                    ag["overturn_kinds"] = kinds_allow_overturns(Copy.open(self.copy).kinds)
            if ag["overturn_kinds"]:
                restart_note(overturns=True)
                ag["restart_noted"] = True
        if any(e.get("answer") in ("warning", "carry on") and (not e.get("why") or any("serves" not in w for w in e["why"]))
               for e in view.get("versions", {}).values()):
            restart_note(plain_opening=True)  # an older `up` answers without the part names: the opening stays plain
        view.update(last_change=answer.get("last_change"), all=all_versions,
                    say_back=answer.get("say_back") if isinstance(answer.get("say_back"), bool) else None,
                    say_back_overturn=answer.get("say_back_overturn") if isinstance(answer.get("say_back_overturn"), bool) else None,
                    notes=answer.get("notes") if isinstance(answer.get("notes"), bool) else None,
                    asks=answer.get("asks") if isinstance(answer.get("asks"), bool) else None,
                    **({"raise": answer["raise"]} if isinstance(answer.get("raise"), bool) else {}))
        ag["view"] = view
        if isinstance(view.get("asks"), bool):
            ag["asks_at"] = time.time()
        return view

    def view_by_server(self, ag: dict, all_versions: bool) -> dict | None:
        """A running `up` that does not know the read operations (it started before this code was
        installed): read through Relate's read-only server instead, so the helper is still told."""
        if not getattr(self, "restart_printed", False):
            self.restart_printed = True  # one run says it once, however often it looks again
            restart_note()
        status = self.gate.call({"op": "status"})
        if status is None or not status.get("ok"):
            return None
        try:
            view = read_view(self.copy, self.agent_id, self.person_id, all_versions)
        except Exception:
            return None
        view.pop("messages", None)  # an `up` that old has no word on whether a message can be recorded heard
        view.pop("handouts", None)  # nor on a hand-off
        view.pop("tired", None)
        view.pop("pins", None)  # nor on a pin
        view.update(last_change=status["status"].get("last_change"), all=all_versions, say_back=None, notes=None)
        ag["view"] = view
        return view

    def says_back(self, view: dict) -> bool:
        """Whether the statement of the say-back command is true here and for this helper: the
        running gatekeeper's answer when it sends one, else the copy's kinds file (no statement
        when that cannot be read). An inner helper is never told it: the command records under the
        session's main Agent."""
        if self.inner:
            return False
        flag = view.get("say_back")
        if isinstance(flag, bool):
            return flag
        try:
            return kinds_allow_say_back(_kinds(self.copy))
        except Exception:
            return False

    def can_say_back_overturn(self, view: dict) -> bool:
        """Whether a line about an overturn can be recorded now (and so told): never with the `decided` switch off; the running gatekeeper's `say_back_overturn` when it
        sends one (kinds and slip), else the copy's kinds file; never for an inner helper, and in `stop` mode not for
        a helper that is stopped."""
        if self.inner or self.stop_mode_stopped() or not switches.is_on(SWITCH_DECIDED, self.copy):
            return False
        flag = view.get("say_back_overturn")
        if isinstance(flag, bool):
            return flag
        try:
            return kinds_allow_say_back_overturn(_kinds(self.copy))
        except Exception:
            return False

    def decides(self) -> bool:
        """Whether the statement of the decide command is true here and for this helper: only when the
        running gatekeeper says its kinds in force and the slip it holds allow it (no flag, no statement:
        better none than an untrue one), never for an inner helper (the command records under the
        session's main Agent), and in `stop` mode not for a helper that is stopped (it is refused every call)."""
        if self.inner or not self.decided_flag:
            return False
        return not self.stop_mode_stopped()

    def may_ask_team(self) -> bool:
        """Whether the statement of the ask-team command is true here: the copy's kinds and this laptop's helper
        slip take `ASKED_TEAM` (no statement when that cannot be read: better none than an untrue one)."""
        try:
            from . import talkrecords
            return talkrecords.may_ask_team(self.copy)[0]
        except Exception:
            return False

    def may_note(self, view: dict) -> bool:
        """Whether the statement of the note command is true here: the running gatekeeper's answer
        when it sends one, else the copy's kinds file (no statement when that cannot be read). An
        inner helper is told it too: its notes record under the session's own Agent."""
        flag = view.get("notes")
        if isinstance(flag, bool):
            return flag
        try:
            from . import research
            return research.kinds_allow_notes(_kinds(self.copy))
        except Exception:
            return False

    def pending(self, view: dict, skip_woken: bool = False) -> list[dict]:
        ag = self.st.agent(self.key)
        told = set(ag.setdefault("told", []))
        if skip_woken:  # the waiter does not wake twice for what it has woken and no hook has confirmed yet
            told |= set(ag.get("woken") or [])
        return [e for e in view["versions"].values() if not e["heard"] and e["id"] not in told]

    def confirm_woken(self) -> None:
        """The session's next hook that is not `SessionStart` shows it is alive and got what the waiter woke it with:
        the versions the waiter printed are told now (and `Heard` is written, at this moment: the record has no other
        time), the overturns are told. Nothing is written when no wake is unconfirmed."""
        ag = (self.st.data.get("agents") or {}).get(self.key) or {}  # read only: nothing is made for a session with no wake
        woken, woken_o = ag.get("woken") or [], ag.get("woken_overturns") or []
        woken_h = ag.get("woken_handouts") or []
        if woken_h and not self.gate.down and talk_on(self.copy):  # the hand-offs the waiter printed: told now, recorded heard now
            kept = ag.setdefault("told_handouts", [])
            fresh = [i for i in dict.fromkeys(woken_h) if i not in kept]
            kept.extend(fresh)
            del kept[:-TOLD_KEPT]
            ag["woken_handouts"] = []
            self.record_handouts_heard([{"id": i} for i in fresh])
        woken_p = ag.get("woken_pins") or []
        if woken_p and not self.gate.down and switches.is_on(PINS_SWITCH, self.copy):  # the pins the waiter printed: told now, recorded heard now
            kept = ag.setdefault("told_pins", [])
            fresh = [i for i in dict.fromkeys(woken_p) if i not in kept]
            kept.extend(fresh)
            del kept[:-TOLD_KEPT]
            ag["woken_pins"] = []
            self.record_pins_heard([{"id": i} for i in fresh])
        if not woken and not woken_o:
            return
        if woken_o:
            ag.setdefault("told_overturns", []).extend(i for i in woken_o if i not in ag["told_overturns"])
            ag["woken_overturns"] = []
        if woken:
            if self.gate.down:
                return  # the versions stay unconfirmed until the gatekeeper is up
            told = set(ag.setdefault("told", []))
            self.record_heard([{"id": i} for i in dict.fromkeys(woken) if i not in told])
            ag["woken"] = []

    def record_heard(self, entries: list[dict]) -> None:
        ag = self.st.agent(self.key)
        for e in entries:
            hid = heard_item_id(self.copy_name, self.agent_id, e["id"])
            add_item(self.gate, "Heard", hid, {})
            add_link(self.gate, "OF", hid, e["id"])
            add_link(self.gate, "HEARD", self.agent_id, hid)
            ag.setdefault("told", []).append(e["id"])

    def hear(self, intro: bool = False, waking: bool = False, built: bool = True) -> str | None:
        """Everything this Agent has not heard, as facts; recorded as heard. None when there is
        nothing to say or the mode does not tell. With `waking` (the waiter's look, and Codex's woken prompt) what is
        told is only kept as woken, not told: no `Heard` is written until a later hook shows the session got it
        (`confirm_woken`), and the already-built block is left for the helper's next step."""
        if self.mode == "record" and self.st.agent(self.key).get("works_for"):
            return None
        self.woke_pins = False
        view = self.view()
        self.answered = view is not None
        if view is None:
            return None
        self.link_person(view)
        if self.mode == "record":
            return None
        told_ids = set(self.st.agent(self.key).setdefault("told_overturns", []))
        if waking and not intro:
            told_ids |= set(self.st.agent(self.key).get("woken_overturns") or [])
        overturns = []  # only the newest untold overturn of each line is told; the older untold ones are marked told with it
        for o in view.get("overturns") or []:  # newest first
            if o["id"] in told_ids or any(x["target"] == o["target"] for x in overturns):
                continue
            mine = [x for x in view["overturns"] if x["target"] == o["target"]]
            older = [x for x in mine if x is not o and (x["at"] or "", x["id"]) < (o["at"] or "", o["id"])]
            told_before = [x for x in older if x["id"] in told_ids]
            overturns.append({**o, "replaces": told_before[0] if told_before else None,
                              "superseded": [x["id"] for x in older if x["id"] not in told_ids]})
        # the unheard versions and the untold overturns together, newest first
        entries = sorted([(e["at"] or "", e["id"], e) for e in self.pending(view, skip_woken=not intro)]
                         + [(o["at"] or "", o["id"], o) for o in overturns], key=lambda x: x[:2], reverse=True)
        parts = [intro_text(self.copy, view["live"], self.st.data.get("work"),
                            self.session if self.codex else None, view.get("options"),
                            self.decides() if intro else False, self.session)] if intro else []
        # a helper that any current version stops (or whose option was set aside) is refused every
        # call in stop mode, so it cannot run a command and is told none, whichever version the facts are about
        stop_mode_stopped = self.stop_mode_stopped()
        if parts and not stop_mode_stopped and self.may_note(view):
            parts[0] = with_note_statement(parts[0], self.copy, self.session)
        if parts and view.get("open_questions"):  # after the live parts: what the team has not decided yet
            from . import questionhooks
            asked = questionhooks.open_questions_line(view["open_questions"], None if stop_mode_stopped else self.copy,
                                                      self.session, self.copy)
            parts[0] += f"\n{asked}" if asked else ""
        if parts and not self.inner and not stop_mode_stopped and talk_on(self.copy) and self.may_ask_team():  # one sentence on asking the team (the `talk` switch, and a copy and slip that take it)
            parts[0] += "\n" + ask_team_statement(self.copy, self.session)
        if parts and not self.inner and not stop_mode_stopped and switches.is_on(SWITCH_WORK_LIST, self.copy):
            parts[0] += "\n" + give_back_statement(self.copy, self.session, (self.st.data.get("work") or {}).get("choice"))
        if parts and not self.inner and not stop_mode_stopped and switches.is_on(SWITCH_PART_REPORTS, self.copy):
            parts[0] += "\n" + part_report_statement((self.st.data.get("work") or {}).get("choice"))
        used = len(parts[0]) if parts else 0
        told, told_o = [], []
        clash = None
        for _, _, e in entries:
            if "words" in e:  # an overturn of one of this helper's own lines
                facts = overturn_facts(e, self.codex, self.copy if self.can_say_back_overturn(view) else None, self.session)
            else:
                tell_command = self.says_back(view) and not stop_mode_stopped
                if tell_command and clash is None:  # one sentence on `--clash`, where the switch is on and the copy and slip take it
                    from . import questionhooks
                    clash = questionhooks.clash_sentence(view, self.copy) or ""
                facts = version_facts(e, self.agent_name, self.copy if tell_command else None, self.session, self.codex,
                                      None if stop_mode_stopped else self.copy, clash or None, self.copy)
            if used + len(facts) + 2 > (CODEX_CONTEXT_MAX if self.codex else CONTEXT_MAX) and (told or told_o or parts):
                break  # the rest follow at the next step
            parts.append(facts)
            (told_o if "words" in e else told).append(e)
            used += len(facts) + 2
        shown, again = [], []
        self.told_now = (told, told_o)
        ag = self.st.agent(self.key)
        if told_o:  # told once, kept in the session's state only: no graph record is written for it
            ids = [i for o in told_o for i in [o["id"], *o["superseded"]]]
            if waking:
                ag.setdefault("woken_overturns", []).extend(ids)
            else:
                ag["told_overturns"].extend(ids)
                if ag.get("woken_overturns"):
                    ag["woken_overturns"] = [i for i in ag["woken_overturns"] if i not in ids]
        if waking:  # the already-built news is never a reason to wake and is told at the helper's next step
            ag.setdefault("woken", []).extend(e["id"] for e in told)
            handed, _, line = self.handout_news(view, used, waking=True)  # a hand-off to this helper is a reason to wake it
            if handed:
                ag.setdefault("woken_handouts", []).extend(h["id"] for h in handed)
                parts.append(line)
                used += len(line) + 2
            pinned, _, note = self.pin_news(view, used, waking=True)  # so is a pin
            if pinned:
                ag.setdefault("woken_pins", []).extend(p["id"] for p in pinned)
                parts.append(note)
            self.woke_pins = bool(pinned)
            return "\n\n".join(parts) if told or told_o or handed or pinned else None
        handed, handed_again, line = self.handout_news(view, used)  # a hand-off to this helper: its own line, once
        if line:
            parts.append(line)
            used += len(line) + 2
        tired_note = self.tired_news(view)  # a tired helper's one line (switch `fresh_helper`)
        if tired_note:
            parts.append(tired_note)
            used += len(tired_note) + 2
        pinned, pinned_again, note = self.pin_news(view, used)  # the pins on pictures of this helper's parts: one note a picture
        if note:
            parts.append(note)
            used += len(note) + 2
        shown, again, news = self.message_news(view, used)  # the team's messages to this helper (not in a woken prompt: shown at the next step)
        if news:
            parts.append(news)
            used += len(news) + 2
        if built:  # not in a woken Codex prompt either: that one too leaves the already-built news to the next step
            from . import alreadybuilt  # what the team's other helpers set up: the last block
            news = alreadybuilt.hear(self, view, used, CODEX_CONTEXT_MAX if self.codex else CONTEXT_MAX, stop_mode_stopped)
            if news:
                parts.append(news)
        text = "\n\n".join(parts) if parts else None
        if told and not self.gate.down:
            try:  # the text is built first, so a Heard record that is lost never loses it
                self.record_heard(told)
                if ag.get("woken"):
                    ag["woken"] = [i for i in ag["woken"] if i not in {e["id"] for e in told}]
            except Abandon:
                pass
        if (shown or again) and not self.gate.down:
            try:
                self.record_messages_heard(shown + again)
            except Abandon:
                pass
        if (handed or handed_again) and not self.gate.down:
            try:
                self.record_handouts_heard(handed + handed_again)
            except Abandon:
                pass
        if (pinned or pinned_again) and not self.gate.down:
            try:
                self.record_pins_heard(pinned + pinned_again)
            except Abandon:
                pass
        return text

    def handout_news(self, view: dict, used: int, waking: bool = False) -> tuple[list[dict], list[dict], str | None]:
        """The hand-offs to this Agent that it has not been shown, as one line each (`handoutheard.line_text`) in one
        block: (the hand-offs shown, the hand-offs shown at an earlier step that the view still carries (their heard
        record is tried again, quietly), the block). At most `HANDOUTS_SHOWN` a step, the rest at the next. Each shown
        id is kept in the session state before anything is recorded, so a hand-off is never shown twice, even when the
        gatekeeper refuses or is slow; with `waking` (the waiter's look) the id is kept as woken instead, and the
        next hook that is not `SessionStart` tells it and records it. ([], [], None) when the view carries none, the
        `talk` switch is off here, or this is an inner helper (it never hears a hand-off). Nothing is read or kept
        with the switch off."""
        sent = view.get("handouts")
        if not sent or self.inner or not talk_on(self.copy):
            return [], [], None
        from . import handoutheard
        ag = self.st.agent(self.key)
        told = set(ag.get("told_handouts") or [])
        again = [] if waking else [h for h in sent if h["id"] in told][:handoutheard.HANDOUTS_SHOWN]
        if waking:
            told |= set(ag.get("woken_handouts") or [])
        limit = CODEX_CONTEXT_MAX if self.codex else CONTEXT_MAX
        shown, lines = [], []
        for h in sent:
            if h["id"] in told:
                continue
            if len(shown) == handoutheard.HANDOUTS_SHOWN:
                break
            line = handoutheard.line_text(h)
            if used + len(line) + 2 > limit and (shown or used):
                break  # the rest follow at the next step
            shown.append(h)
            lines.append(line)
            used += len(line) + 2
        if shown and not waking:
            kept = ag.setdefault("told_handouts", [])
            kept.extend(h["id"] for h in shown)
            del kept[:-TOLD_KEPT]
            if ag.get("woken_handouts"):
                ag["woken_handouts"] = [i for i in ag["woken_handouts"] if i not in {h["id"] for h in shown}]
        return shown, again, ("\n\n".join(lines) if lines else None)

    def tired_news(self, view: dict) -> str | None:
        """The one line a tired helper sees (`freshhelper.tired_line`), once for its session: kept in the session state and
        in the mark file `<copy>/context/<agent id>.told` (`freshhelper.mark_told`). None when the view says the helper is
        not tired (the switch `fresh_helper` is off, or it is not tired), for an inner helper, or once it has been told."""
        got = view.get("tired")
        if not got or self.inner or not talk_on(self.copy):
            return None
        from . import freshhelper
        ag = self.st.agent(self.key)
        if ag.get("told_tired") or freshhelper.was_told(self.copy, self.agent_id):
            return None
        ag["told_tired"] = True
        freshhelper.mark_told(self.copy, self.agent_id)
        return freshhelper.tired_line(got)

    def record_handouts_heard(self, handed: list[dict]) -> None:
        """Mark each hand-off heard the way a message is (a Heard item the Agent HEARD that is OF it). Its id is
        already in the session state, so a refused record shows it again to no one."""
        for h in handed:
            hid = heard_item_id(self.copy_name, self.agent_id, h["id"])
            add_item(self.gate, "Heard", hid, {})
            add_link(self.gate, "OF", hid, h["id"])
            add_link(self.gate, "HEARD", self.agent_id, hid)

    def pin_news(self, view: dict, used: int, waking: bool = False) -> tuple[list[dict], list[dict], str | None]:
        """The pins this Agent is to hear and has not been shown, one note for each picture (`pin_note`): (the pins shown
        now, the pins shown at an earlier step that the view still carries (their heard record is tried again,
        quietly), the notes). Each shown id is kept in the session state before anything is recorded, so a pin is
        never told twice; with `waking` (the waiter's look) the id is kept as woken instead, and the next hook that is
        not `SessionStart` tells it and records it. ([], [], None) with the `pins` switch off, for an inner helper,
        or when the view carries none. Nothing is read or kept with the switch off."""
        sent = view.get("pins")
        if not sent or self.inner or not switches.is_on(PINS_SWITCH, self.copy):
            return [], [], None
        ag = self.st.agent(self.key)
        told = set(ag.get("told_pins") or [])
        again = [] if waking else [p for p in sent if p["id"] in told][:PINS_SHOWN]
        skip = told | (set(ag.get("woken_pins") or []) if waking else set())
        limit = CODEX_CONTEXT_MAX if self.codex else CONTEXT_MAX
        shown, notes = [], []
        for group in pin_groups(sent, skip, limit, used):
            note = pin_note(group, self.copy, self.session, self.agent_id)
            if used + len(note) + 2 > limit and (shown or used):
                break  # the rest follow at the next step
            shown.extend(group)
            notes.append(note)
            used += len(note) + 2
        if shown and not waking:
            kept = ag.setdefault("told_pins", [])
            kept.extend(p["id"] for p in shown)
            del kept[:-TOLD_KEPT]
            if ag.get("woken_pins"):
                ag["woken_pins"] = [i for i in ag["woken_pins"] if i not in {p["id"] for p in shown}]
        return shown, again, ("\n\n".join(notes) if notes else None)

    def record_pins_heard(self, pinned: list[dict]) -> None:
        """Mark each pin heard the way a message is (a Heard item the Agent HEARD that is OF it). Its id is already in the
        session state, so a refused record shows it again to no one."""
        for p in pinned:
            hid = heard_item_id(self.copy_name, self.agent_id, p["id"])
            add_item(self.gate, "Heard", hid, {})
            add_link(self.gate, "OF", hid, p["id"])
            add_link(self.gate, "HEARD", self.agent_id, hid)

    def message_news(self, view: dict, used: int) -> tuple[list[dict], list[dict], str | None]:
        """The messages sent to this Agent that it has not been shown, as one block of plain words, in three parts:
        the messages shown now (at most `MESSAGES_SHOWN`, taken after leaving out those it was shown before, so the
        sixth is never hidden behind five already shown), the messages it was shown at an earlier step that the view
        still carries (their heard record is tried again, quietly), and the block. Each shown id is kept in the
        session state before anything is recorded, so a message is never shown twice, even when the gatekeeper
        refuses or is slow. ([], [], None) when the view carries none, the `talk` switch is off here, or all were
        shown. Nothing is read or kept with the switch off."""
        sent = view.get("messages")
        if not sent or not talk_on(self.copy):
            return [], [], None
        ag = self.st.agent(self.key)
        told = ag.get("told_messages") or []
        again = [m for m in sent if m["id"] in told][:MESSAGES_SHOWN]
        limit = CODEX_CONTEXT_MAX if self.codex else CONTEXT_MAX
        shown, lines = [], []
        for m in sent:
            if m["id"] in told:
                continue
            if len(shown) == MESSAGES_SHOWN:
                break
            line = message_text(m)
            if used + len(line) + 2 > limit and (shown or used):
                break  # the rest follow at the next step
            shown.append(m)
            lines.append(line)
            used += len(line) + 2
        if shown:
            kept = ag.setdefault("told_messages", [])
            kept.extend(m["id"] for m in shown)
            del kept[:-TOLD_KEPT]
        return shown, again, ("\n\n".join(lines) if lines else None)

    def record_messages_heard(self, messages: list[dict]) -> None:
        """Mark each message heard the way a version is (a Heard item the Agent HEARD that is OF it). Its id is
        already in the session state, so a refused record shows it again to no one."""
        for m in messages:
            hid = heard_item_id(self.copy_name, self.agent_id, m["id"])
            add_item(self.gate, "Heard", hid, {})
            add_link(self.gate, "OF", hid, m["id"])
            add_link(self.gate, "HEARD", self.agent_id, hid)

    def can_say_back(self, view: dict) -> bool:
        """Whether this helper can be asked for its line (or told to write it) now: the say-back command is true
        here, and in `stop` mode the helper is not stopped (it is refused every call, as `hear` decides it)."""
        return self.says_back(view) and not self.stop_mode_stopped()

    def ask_text(self) -> str | None:
        """The ask at a turn's end (`sayback_ask`): this session heard versions, has no line of its own for them
        and was not asked about them before. The ask is worded as the team's setup's, not as a fact; one ask names
        every such version (the newest first; fewer only when the text would pass the context limit, and the rest
        wait for the next turn's end), each version is asked about once, and whatever the helper does with it,
        never again. None when the switch is off, in `record` mode, for an inner helper, or when the helper cannot
        say it back here."""
        if self.inner or self.mode == "record" or not switches.is_on(SWITCH_ASK, self.copy):
            return None
        ag = self.st.agent(self.key)
        asked = ag.setdefault("asked", [])
        said = said_versions(self.folder, self.session)
        todo = [v for v in dict.fromkeys(reversed(ag.get("told", []))) if v not in asked and v not in said]
        if not todo:
            return None
        view = self.view()
        if view is None or not self.can_say_back(view):
            return None
        if len(todo) == 1:
            asked.extend(todo)
            return (f"Before you stop, the team's setup asks one thing: record in one line what version "
                    f"{plain(todo[0], 64)} means for your task, by running: "
                    f"{say_back_command(self.copy, str(todo[0]), self.session)}")
        head = ("Before you stop, the team's setup asks one thing for each of these versions: record in one line "
                "what it means for your task, by running this command with the version's id in place of VERSION_ID:\n"
                + say_back_command(self.copy, "VERSION_ID", self.session) + "\nThe versions:")
        limit = CODEX_CONTEXT_MAX if self.codex else CONTEXT_MAX
        names, used = [], len(head)
        for v in todo:
            line = f"\n- {plain(v, 64)}"
            if names and used + len(line) > limit:
                break
            names.append(v)
            used += len(line)
        asked.extend(names)
        return head + "".join(f"\n- {plain(v, 64)}" for v in names)

    def wake(self) -> str | None:
        """What an idle session is told when a record for it has come (`wake`): the same facts the other moments
        give, recorded as heard the same way, and what the record asks of a woken helper."""
        text = self.hear(waking=True)
        if not text:
            return None
        return text + "\n\n" + self.wake_end()

    def wake_end(self) -> str:
        """How a woken helper's text ends, the same for both programs: `WAKE_READ` when it was told a version and can
        say a line back, or was told an overturn of its own line and can say a line back about that (the command is
        in the facts); else `WAKE_QUIET`."""
        told, told_o = self.told_now
        view = self.st.agent(self.key).get("view") or {}
        if self.woke_pins:
            return WAKE_PINS
        return WAKE_READ if (told and self.can_say_back(view)) or (told_o and self.can_say_back_overturn(view)) else WAKE_QUIET

    def wake_ending(self, text: str | None) -> str | None:
        """Codex: the text of a prompt that is `codexwake.TEXT` (a woken session) ends with `WAKE_READ` when this hook
        told something, else with `WAKE_QUIET`; nothing is added in `record` mode, which tells nothing."""
        if self.mode == "record":
            return text
        return "\n\n".join(filter(None, [text, self.wake_end()]))

    # -- files
    def note_shell_start(self) -> None:
        """Codex and OpenCode: a shell call's start time, kept under its `tool_use_id` (older entries dropped)."""
        if self.data.get("tool_name") != "Bash" or not self.data.get("tool_use_id"):
            return
        t = time.time()
        starts = {k: v for k, v in self.st.data.get("shell", {}).items() if t - v < SHELL_KEEP}
        starts[str(self.data["tool_use_id"])] = t
        self.st.data["shell"] = starts

    def take_shell_start(self) -> float | None:
        starts = self.st.data.get("shell")
        if not isinstance(starts, dict) or self.data.get("tool_name") != "Bash":
            return None
        return starts.pop(str(self.data.get("tool_use_id")), None)

    def shell_changed(self, start: float | None) -> list[str]:
        """Files git reports as modified, added or untracked (not ignored) in the working folder whose
        modification time is at or after the call's start less a second. A deletion cannot be timed
        and is skipped; no start time, or no git repo, gives none."""
        if start is None:
            return []
        try:
            top = git_top(self.cwd) if self.opencode else self.folder  # OpenCode's shell call may have run in another repo (`workdir`)
            out = subprocess.run(["git", "--no-optional-locks", "-C", str(top), "status", "--porcelain=v1", "-z",
                                  "--untracked-files=all"],
                                 capture_output=True, timeout=GIT_WAIT).stdout.decode("utf-8", "surrogateescape")
        except (OSError, subprocess.SubprocessError):
            return []
        found, entries = [], iter(out.split("\0"))
        for entry in entries:
            if len(entry) < 4:
                continue
            code, path = entry[:2], entry[3:]
            if code[0] in "RC":
                next(entries, None)  # a rename's or copy's old path follows
            if "D" in code or path.startswith(self.state_dir.as_posix() + "/"):
                continue
            with contextlib.suppress(OSError):
                st = (top / path).stat()  # a nested repo or folder shows as `nested/`: not a file
                if stat.S_ISREG(st.st_mode) and st.st_mtime >= start - 1:
                    found.append(str(top / path))
        if len(found) > SHELL_FILES_MAX:
            print(f"hooks: {len(found) - SHELL_FILES_MAX} more files changed in this shell call than the "
                  f"{SHELL_FILES_MAX} recorded; the rest were skipped", file=sys.stderr)
        return found[:SHELL_FILES_MAX]

    def changed_paths(self) -> list[str]:
        tool, tin = self.data.get("tool_name"), self.data.get("tool_input") or {}
        raw: list[str] = []
        if self.codex or (self.opencode and tool in ("Bash", "apply_patch")):  # an apply_patch call: the paths in its patch text; a shell call: what git shows changed in it
            raw = patch_paths(tool, tin) if tool != "Bash" else self.shell_changed(self.shell_start)
        elif tool in WRITE_TOOLS:
            raw = [p for p in (tin.get("file_path"), tin.get("notebook_path")) if isinstance(p, str)]
        elif tool == "Bash":
            diff = (self.data.get("tool_response") or {}).get("bashEditDiff") if isinstance(
                self.data.get("tool_response"), dict) else None
            if isinstance(diff, dict) and isinstance(diff.get("changedFiles"), list):
                raw = [p for p in diff["changedFiles"] if isinstance(p, str)]
        out = []
        for p in raw:
            path = Path(p) if os.path.isabs(p) else self.cwd / p
            try:
                rel = oscompat.record_path(path, self.folder)
            except ValueError:
                continue
            if rel.startswith("..") or rel == "." or len(rel) > 1000 or rel.startswith(self.state_dir.as_posix()):
                continue  # outside the working folder (or our own state): not part of the work
            if rel not in out:
                out.append(rel)
        return out

    def record_files(self) -> None:
        work = self.st.data.get("work")
        if not work:
            return
        done = self.st.data.setdefault("files", {}).setdefault(work["id"], [])
        for rel in self.changed_paths():
            if rel in done:
                continue
            self.gate.submit({"action": "add_if_absent", "kind": "File", "fields": {"path": rel}})
            link = add_link(self.gate, "CHANGED", work["id"], named_id(self.copy, "File", rel))
            if self.gate.down or settled(link):  # down: both are noted and taken in later
                done.append(rel)

    # -- the stop and the guard
    def stopped(self) -> dict | None:
        view = self.view()
        if view is None:
            return None
        for e in view["versions"].values():
            if e["answer"] == "stop":
                return e
        return None

    def stop_mode_stopped(self) -> bool:
        """Whether this is `stop` mode and the helper is refused every call: a current version stops it, or its option
        was set aside. Such a helper is told no command, and asked for no line."""
        return self.mode == "stop" and (self.stopped() is not None or self.set_aside() is not None)

    def set_aside(self) -> dict | None:
        """In `stop` mode, the helper's Work on an option that was set aside (never in another mode,
        and never with the `questions` switch off): every tool call is refused (`questionhooks.set_aside`)."""
        from . import questionhooks
        if self.mode != "stop" or not questionhooks.on(self.copy):
            return None
        return questionhooks.set_aside(self.view(), self.copy)


def patch_paths(tool, tin) -> list[str]:
    """The paths a Codex file edit (an apply_patch call) names, from its patch text
    (`*** Add File: P`, `*** Update File: P`, `*** Delete File: P`, `*** Move to: P`), and a
    `file_path` if one is given. Any other tool names none."""
    if tool not in PATCH_TOOLS or not isinstance(tin, dict):
        return []
    out = []
    for key in ("command", "input", "patch", "patchText"):  # (`patchText`: OpenCode's apply_patch)
        if isinstance(tin.get(key), str):
            out += [m.strip() for m in PATCH_PATH.findall(tin[key])]
    if isinstance(tin.get("file_path"), str):
        out.append(tin["file_path"])
    return list(dict.fromkeys(p for p in out if p))


GUARD_WHY = (f"this call would change {DISPLAY_NAME}'s hook settings or the copy folder, "  # stand-in words (picks page)
             "which the hooks refuse while the switch is on stop")


def codex_guard_reason(run: Run) -> str | None:
    """`guard_reason` for Codex: a patch of `.codex/hooks.json`, `.codex/config.toml`, anything under
    `.codex/relate-hooks/` or the copy folder (names compared without regard to case), and a shell
    command that names the copy folder, any `.codex` folder, `hooks.json`,
    `relate-hooks`, `hooks install`, `hooks uninstall` or `dangerously-bypass-hook-trust`. One exact
    `claim` or `say-back` command passes."""
    tool, tin = run.data.get("tool_name"), run.data.get("tool_input") or {}
    copy_real = os.path.realpath(run.copy)
    why = GUARD_WHY
    if tool in PATCH_TOOLS:
        copy_low = copy_real.lower()  # the Mac's disk does not tell .Codex from .codex
        for p in patch_paths(tool, tin):
            path = os.path.realpath(p if os.path.isabs(p) else run.cwd / p).lower()
            parts = Path(path).parts
            if path == copy_low or path.startswith(copy_low + os.sep):
                return why
            if Path(path).parent.name == ".codex" and Path(path).name in ("hooks.json", "config.toml"):
                return why
            if ".codex" in parts and "relate-hooks" in parts:
                return why
    elif tool == "Bash":
        cmd = str(tin.get("command") or "")
        if len(cmd) <= FORM_MAX and helper_form(cmd, run.copy):
            return None
        miss = near_miss_why(cmd, run.copy)
        if miss:
            return miss
        low = cmd.lower()
        names = (str(run.copy).lower(), copy_real.lower(), ".codex", "hooks.json", "relate-hooks",
                 "hooks install", "hooks uninstall", "dangerously-bypass-hook-trust")
        if any(n in low for n in names):
            return why
    return None


def guard_reason(run: Run) -> str | None:
    """Why this tool call may not go ahead whatever the sorting says: it edits the hook settings,
    the hooks' own state, or the copy folder. A guard, not a wall."""
    tool, tin = run.data.get("tool_name"), run.data.get("tool_input") or {}
    copy_real = os.path.realpath(run.copy)
    why = GUARD_WHY
    if tool in WRITE_TOOLS:
        for p in (tin.get("file_path"), tin.get("notebook_path")):
            if not isinstance(p, str):
                continue
            path = os.path.realpath(p if os.path.isabs(p) else run.folder / p)
            parts = Path(path).parts
            if path == copy_real or path.startswith(copy_real + os.sep):
                return why
            if Path(path).parent.name == ".claude" and Path(path).name.startswith("settings"):
                return why
            if ".claude" in parts and "relate-hooks" in parts:
                return why
    elif tool == "Bash":
        cmd = str(tin.get("command") or "")
        if len(cmd) <= FORM_MAX and helper_form(cmd, run.copy):
            return None
        miss = near_miss_why(cmd, run.copy)
        if miss:
            return miss
        names = (str(run.copy), copy_real, "settings.local.json", ".claude/settings", "relate-hooks",
                 f"-m {MODULE} install", f"-m {MODULE} uninstall", "disableAllHooks")
        if any(n in cmd for n in names):
            return why
    return None


def opencode_guard_reason(run: Run) -> str | None:
    """`guard_reason` for OpenCode: Claude Code's guard, and besides it an edit (a file tool or an apply_patch) of anything
    under a `.opencode` folder (the plugin and the hooks' state) or of `opencode.json` or `opencode.jsonc`, or of the copy
    folder (names compared without regard to case), and a shell command that names `.opencode` or `opencode.json`
    (which also catches `opencode.jsonc`). One exact helper command passes."""
    reason = guard_reason(run)
    if reason:
        return reason
    tool, tin = run.data.get("tool_name"), run.data.get("tool_input") or {}
    if tool == "Bash":
        cmd = str(tin.get("command") or "")
        if len(cmd) <= FORM_MAX and helper_form(cmd, run.copy):
            return None
        low = cmd.lower()
        return GUARD_WHY if ".opencode" in low or "opencode.json" in low else None
    if tool in WRITE_TOOLS or tool in PATCH_TOOLS:
        copy_low = os.path.realpath(run.copy).lower()
        named = [p for p in (tin.get("file_path"), tin.get("notebook_path")) if isinstance(p, str)] + patch_paths(tool, tin)
        for p in named:
            path = os.path.realpath(p if os.path.isabs(p) else run.cwd / p).lower()
            if path == copy_low or path.startswith(copy_low + os.sep):
                return GUARD_WHY
            if ".opencode" in Path(path).parts or Path(path).name in ("opencode.json", "opencode.jsonc"):
                return GUARD_WHY
    return None


# What the guard lets through is one claim or say-back command and nothing else on the line. An
# assignment's value and the program path hold only path-safe characters or quoted strings with no
# `$`, backtick or backslash, so no `;`, `&`, `|`, `$( )` or redirection can ride in them.
_SAFE = r"[A-Za-z0-9_./:=+\-@,~]"
_QUOTED = r"""(?:'[^'$`\\\n]*'|"[^"$`\\\n]*")"""
_WORD = rf"(?:{_SAFE}|{_QUOTED})"
_PYTHON_IN_QUOTES = r"""(?:'[^'$`\\\n]*python[^'$`\\\n]*'|"[^"$`\\\n]*python[^"$`\\\n]*")"""
_PROGRAM = rf"(?:{_WORD}*python{_WORD}*|{_WORD}*{_PYTHON_IN_QUOTES}{_WORD}*)"
_START = (rf"\A[ \t]*(?:[A-Za-z_][A-Za-z0-9_]*={_WORD}*[ \t]+)*{_PROGRAM}[ \t]+"
          r"-m[ \t]+gatekeeper\.hooks[ \t]+")

# after `claim` or `say-back`: words of path-safe characters and quoted strings, so an argument (a
# copy path, a task title, the line) may be one single-quoted string (anything but `'`) or one
# double-quoted string (anything but `"`, `$`, backtick and backslash) with any punctuation inside
_LINE_WORD = rf"""(?:{_SAFE}|'[^']*'|"[^"$`\\]*")"""

# one claim command and nothing else on the line
CLAIM_FORM = lazy_re(_START + rf"claim(?:[ \t]+{_LINE_WORD}+)*[ \t]*\Z")

# one say-back command and nothing else on the line
SAY_BACK_FORM = lazy_re(_START + rf"say-back(?:[ \t]+{_LINE_WORD}+)*[ \t]*\Z")

# one decide command and nothing else on the line
DECIDE_FORM = lazy_re(_START + rf"decide(?:[ \t]+{_LINE_WORD}+)*[ \t]*\Z")

# one give-back command and nothing else on the line (a Codex helper's is done by the hook only with the switch `work_list` on)
GIVE_BACK_FORM = lazy_re(_START + rf"give-back(?:[ \t]+{_LINE_WORD}+)*[ \t]*\Z")

# one note or note-link command and nothing else on the line
NOTE_FORM = lazy_re(_START + rf"note(?:-link)?(?:[ \t]+{_LINE_WORD}+)*[ \t]*\Z")


# one ask-team command and nothing else on the line
ASK_TEAM_FORM = lazy_re(_START + rf"ask-team(?:[ \t]+{_LINE_WORD}+)*[ \t]*\Z")


# one pin-reply command and nothing else on the line
PIN_REPLY_FORM = lazy_re(_START + rf"pin-reply(?:[ \t]+{_LINE_WORD}+)*[ \t]*\Z")


# one design-start or design-done command and nothing else on the line: the flags `designhooks.job_lines` prints, each with
# path-safe words or quoted strings (design-done's titles and why may hold commas and apostrophes)
_DESIGN_FLAG = rf"(?:[ \t]+--(?:copy|round|session|repo|folder)[ \t]+{_LINE_WORD}+)"
DESIGN_START_FORM = lazy_re(_START + rf"design-start{_DESIGN_FLAG}*[ \t]*\Z")
DESIGN_DONE_FORM = lazy_re(_START + rf"design-done(?:{_DESIGN_FLAG}|[ \t]+--pick[ \t]+{_LINE_WORD}+|[ \t]+--why[ \t]+{_LINE_WORD}+"
                           rf"|[ \t]+--title[ \t]+{_LINE_WORD}+[ \t]+{_LINE_WORD}+)*[ \t]*\Z")


def design_on(copy_dir) -> bool:
    from . import design
    return design.switched_on(copy_dir)


def helper_form(cmd: str, copy_dir=None) -> bool:
    """Whether the command is exactly one `claim`, `say-back`, `decide`, `note` or `note-link` command (and
    `ask-team`, with the `talk` switch on, `pin-reply`, with the `pins` switch on, and `design-start` or `design-done`,
    with the design options switch on) and nothing else."""
    return bool(CLAIM_FORM.match(cmd) or SAY_BACK_FORM.match(cmd) or DECIDE_FORM.match(cmd)
                or NOTE_FORM.match(cmd) or (ASK_TEAM_FORM.match(cmd) and talk_on(copy_dir))
                or (PIN_REPLY_FORM.match(cmd) and switches.is_on(PINS_SWITCH, copy_dir))
                or ((DESIGN_START_FORM.match(cmd) or DESIGN_DONE_FORM.match(cmd)) and design_on(copy_dir))
                or (GIVE_BACK_FORM.match(cmd) and switches.is_on(SWITCH_WORK_LIST, copy_dir)))


# a longer command never matches the forms: the check stays quick at any length, and a hook that
# runs out of time lets the call through
FORM_MAX = 4000

# a command that starts like a claim or say-back but is not the strict form: its own refusal reason
NEAR_MISS = lazy_re(rf"\A[ \t]*[^\n;&|`<>()]*?-m[ \t]+{re.escape(MODULE)}[ \t]+(?:claim|say-back|decide|note-link|note)\b")
NEAR_MISS_ASK_TEAM = lazy_re(rf"\A[ \t]*[^\n;&|`<>()]*?-m[ \t]+{re.escape(MODULE)}[ \t]+ask-team\b")
NEAR_MISS_PIN_REPLY = lazy_re(rf"\A[ \t]*[^\n;&|`<>()]*?-m[ \t]+{re.escape(MODULE)}[ \t]+pin-reply\b")
NEAR_MISS_DESIGN = lazy_re(rf"\A[ \t]*[^\n;&|`<>()]*?-m[ \t]+{re.escape(MODULE)}[ \t]+design-(?:start|done)\b")
NEAR_MISS_WHY = ("this looks like a claim, say-back, decide, note or note-link command but is not one the hooks pass: it must be "
                 "that one command alone, at most 4000 characters, with each argument a plain word, "
                 "one double-quoted string with no \" $ ` or backslash inside, or one single-quoted "
                 "string with no ' inside, and nothing after it; say the line again in such a string "
                 "(leave out quotes, $ and backslashes)")
NEAR_MISS_REST = NEAR_MISS_WHY.split("this looks like a claim, say-back, decide, note or note-link ")[1]
NEAR_MISS_ASK_WHY = "this looks like a claim, say-back, decide, note, note-link or ask-team " + NEAR_MISS_REST   # the talk switch on
NEAR_MISS_PIN_WHY = "this looks like a claim, say-back, decide, note, note-link or pin-reply " + NEAR_MISS_REST   # the pins switch on, talk off
NEAR_MISS_DESIGN_WHY = "this looks like a design-start or design-done " + NEAR_MISS_REST   # the design options switch on
NEAR_MISS_BOTH_WHY = "this looks like a claim, say-back, decide, note, note-link, ask-team or pin-reply " + NEAR_MISS_REST


def near_miss_why(cmd: str, copy_dir=None) -> str | None:
    """The refusal reason for a command that starts like one of the helper's commands but is not the strict form,
    or None. `ask-team` is named only with the `talk` switch on, and `pin-reply` only with the `pins` switch on;
    `design-start` and `design-done` have their own reason, with the design options switch on; with them off the words
    are what they were."""
    if NEAR_MISS_DESIGN.match(cmd) and design_on(copy_dir):
        return NEAR_MISS_DESIGN_WHY
    talk, pinned = talk_on(copy_dir), switches.is_on(PINS_SWITCH, copy_dir)
    if (talk or pinned) and (NEAR_MISS.match(cmd) or (talk and NEAR_MISS_ASK_TEAM.match(cmd))
                             or (pinned and NEAR_MISS_PIN_REPLY.match(cmd))):  # a command whose switch is off is any other command
        return NEAR_MISS_BOTH_WHY if talk and pinned else NEAR_MISS_ASK_WHY if talk else NEAR_MISS_PIN_WHY
    return NEAR_MISS_WHY if NEAR_MISS.match(cmd) else None



class CommandParser(argparse.ArgumentParser):
    def error(self, message):
        raise HooksError(message)


def parse_helper_command(cmd: str):
    """The sub command (`claim`, `say-back`, `decide`, `note` or `note-link`) and its arguments from one
    command line that passed `helper_form`; None when it cannot be read."""
    try:
        words = shlex.split(cmd)
        i = next(n for n, w in enumerate(words[:-2]) if w == "-m" and words[n + 1] == MODULE)
        sub, rest = words[i + 2], words[i + 3:]
        if sub in ("note", "note-link"):
            from . import research
            top = CommandParser(prog="hooks", add_help=False)
            research.add_arguments(top.add_subparsers(dest="cmd", required=True))
            return sub, top.parse_args([sub, *rest])
        p = CommandParser(prog=sub, add_help=False)
        p.add_argument("--copy", required=True)
        p.add_argument("--session")
        p.add_argument("--folder")
        if sub == "claim":
            only = p.add_mutually_exclusive_group(required=True)
            only.add_argument("--choice")
            only.add_argument("--option")
            p.add_argument("title")
        elif sub == "say-back":
            which = p.add_mutually_exclusive_group(required=True)
            which.add_argument("--version")
            which.add_argument("--overturn")
            p.add_argument("--clash", action="store_true")
            p.add_argument("--option", action="append")
            p.add_argument("line")
        elif sub == "decide":
            p.add_argument("--chose", required=True)
            p.add_argument("--why", required=True)
            p.add_argument("--over", default="")
            p.add_argument("--left-out", action="store_true")
        elif sub == "ask-team":
            p.add_argument("words")
        elif sub == "pin-reply":
            p.add_argument("--pin", required=True)
            p.add_argument("line")
        elif sub == "give-back":
            p.add_argument("--reason", required=True, choices=("near", "ended", "cap"))
            p.add_argument("--note")
        else:
            return None
        return sub, p.parse_args(rest)
    except (ValueError, StopIteration, HooksError):
        return None


def helper_command(run: Run) -> bool:
    """Whether this call is exactly one `claim`, `say-back`, `decide`, `note`, `note-link` or `ask-team` command of a
    Codex helper (not an inner helper): Codex's sandbox keeps the helper's own shell from the state folder and the socket, so the
    hook, which runs outside it, does the work."""
    if not run.codex or run.inner or run.data.get("tool_name") != "Bash":
        return False
    cmd = str((run.data.get("tool_input") or {}).get("command") or "")
    return len(cmd) <= FORM_MAX and helper_form(cmd, run.copy)


def pre_tool(reason: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def perform_note(run: Run, sub: str, ns) -> list[str]:
    """A Codex helper's `note` or `note-link`, done here under this session's own Agent. The text
    file the helper names is read by the hook, outside the sandbox, so only a file inside the
    helper's working folder is read."""
    from . import research
    if ns.person:
        raise HooksError("a Codex helper's notes are recorded under its own helper, so --person was not run")
    common = dict(supports=ns.supports, contradicts=ns.contradicts, concerns=ns.concerns,
                  session=run.session, folder=run.folder)
    try:
        if sub == "note-link":
            return research.note_link(run.copy, note_id=ns.note, **common)
        if ns.text_file is not None:
            where = os.path.realpath(os.path.expanduser(ns.text_file))
            home = os.path.realpath(run.folder)
            if where != home and not where.startswith(home + os.sep):
                raise HooksError("the text file is outside this working folder, so no note was recorded; "
                                 "save the text inside the folder and name it there")
        return research.note(run.copy, title=ns.title, summary=ns.summary, address=ns.address,
                             text_file=ns.text_file, read=ns.read, replaces=ns.replaces, run=ns.run,
                             about_people=ns.about_people, **common)
    except research.ResearchError as e:
        raise HooksError(str(e)) from None


def perform_helper_command(run: Run) -> dict | None:
    """Do the helper's `claim`, `say-back`, `decide`, `note`, `note-link` or `ask-team` here, and answer allow with the command rewritten to
    print what really happened (`updatedInput`; Codex 0.172.0 runs the rewritten command)."""
    parsed = parse_helper_command(str(run.data["tool_input"]["command"]))
    if parsed is None:
        return None
    sub, ns = parsed
    if ns.session and ns.session != run.session:
        return pre_tool(f"this {sub} command names session {plain(ns.session, 60)}, but the hook runs for session "
                        f"{plain(run.session, 60)}, so it was not run")
    if os.path.realpath(os.path.expanduser(ns.copy)) != os.path.realpath(run.copy):
        return pre_tool(f"this {sub} command names a copy other than the one the hooks are set up for, so it was not run")
    if ns.folder and os.path.realpath(os.path.expanduser(ns.folder)) != os.path.realpath(run.folder):
        return pre_tool(f"this {sub} command names a working folder other than the one the hooks run in, so it was not run")
    code = 0
    try:
        if sub in ("note", "note-link"):
            lines = perform_note(run, sub, ns)
        elif sub == "claim":
            name = client.copy_name(run.copy)
            if name is None:
                raise HooksError(f"{run.copy} is not a copy folder")
            lines = claim_in(run.st, run.copy, name, ns.choice or ns.option, clean_title(ns.title), run.folder, run.session,
                             CODEX_TOOL, ns.option)
        elif sub == "decide":
            lines = decide(run.copy, ns.chose, ns.why, ns.over, ns.left_out, run.folder, run.session)
        elif sub == "ask-team":
            lines = ask_team(run.copy, ns.words, run.folder, run.session, run.mode)
        elif sub == "pin-reply":
            lines = pin_reply(run.copy, ns.pin, ns.line, run.folder, run.session, run.mode)
        elif sub == "give-back":
            lines = give_back(run.copy, ns.reason, ns.note, run.folder, run.session)
        else:
            lines = say_back(run.copy, ns.version, ns.line, run.folder, run.session, ns.overturn, ns.clash, ns.option, run.st)
    except HooksError as e:
        lines, code = [f"error: {e}"], 1
    command = "printf '%s\\n' " + " ".join(shlex.quote(line) for line in lines) + ("; exit 1" if code else "")
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow",
                                   "updatedInput": {"command": command}}}


# ---- the team's rights: the action classes the before-a-tool-call hook applies (docs/rights.md) ----

CLASS_ORDER = ("publish", "send", "spend", "delete")
STARTER_FILE = Path(__file__).resolve().parents[2] / "kinds" / "rights-starter.json"
SHELL_LOOK = 4000  # the first characters of a command that are looked at
HEREDOC_LOOK = 200_000  # the longest command whose heredoc bodies are taken out before that
MATCH_BUDGET = 0.2  # seconds of the hook's own processor time for all the matching of one call (a loaded laptop must not make a match)
RIGHTS_KEEP = 5.0  # seconds the rights are kept in the session state
ASKS_KEEP = 60.0  # seconds a look at the copy's kinds and slip is kept
GH_WAIT = 3.0  # seconds `gh` may take to say whether a repo is private
VISIBILITY_KEEP = 300.0  # seconds a repo's visibility is kept
ASK_WHAT_MAX = 100  # characters of `what` in a refusal
ACTION_PHRASE = {"publish": "publish something", "send": "send something to people",
                 "spend": "spend money or create an account", "delete": "delete something"}
WRAPPERS = ("sudo", "env", "command", "time", "nohup", "exec", "nice")
_WRAPPER_VALUED = {"sudo": ("-u", "-g", "-C", "-h", "-p"), "nice": ("-n",), "env": ("-u",)}
_XARGS_VALUED = ("-I", "-n", "-L", "-P", "-d", "-E", "-s", "-a")
_GIT_VALUED = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--super-prefix", "--config-env")
_ASSIGN = lazy_re(r"""\A[A-Za-z_][A-Za-z0-9_]*=(?:'[^']*'|"[^"]*"|\S)*(?:\s+|\Z)""")
_SECRET_NAME = lazy_re(r"""\b([A-Za-z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD)[A-Za-z0-9_]*)=(?:'[^']*'|"[^"]*"|\S*)""", re.I)
_BEARER = lazy_re(r"(\bBearer\s+)\S+", re.I)
_AUTH = lazy_re(r"(\bAuthorization:\s*)(?!\*\*\*)\S+", re.I)
_URL_PASS = lazy_re(r"://[^/\s:@]+:[^/\s@]+@")
_LONG_RUN = lazy_re(r"[A-Za-z0-9_-]{24,}")
_HEREDOC = lazy_re(r"(?<![<\w])<<(-?)[ \t]*(?:'([A-Za-z_]\w*)'|\"([A-Za-z_]\w*)\"|\\?([A-Za-z_]\w*))")
_TEMP_DIRS = ("/tmp", "/private/tmp", "/var/tmp", "/private/var/folders")
SUB_OPEN, SUB_CLOSE = "\x00(", "\x00)"  # around the commands of a subshell, a substitution or `bash -c`: a `cd` in them ends there
PIPED = "\x01"  # before a command that reads the output of the one before it (`find ... | xargs rm`)
_TOOL_NOUNS = ("chat", "chats", "message", "messages", "channel", "channels", "email", "emails", "mail", "conversations")
_TOOL_SHAPE = lazy_re(r"\A(.*__)\(\?:([A-Za-z_|]+)\)\\w\*\Z")  # `<server part>__(?:verb|verb)\w*`, the starter's tool patterns


class MatchTimeout(Exception):
    pass


class Cmd:
    """One simple command ready to match: the text (wrappers, runners and git's global options taken off),
    the folder it runs in (None when it cannot be told), and whether `xargs` feeds it more paths."""

    def __init__(self, text: str, cwd, xargs: bool = False, gitdir: str | None = None, source=None):
        self.text, self.cwd, self.xargs, self.gitdir, self.source = text, cwd, xargs, gitdir, source


SHELLS = ("bash", "sh", "zsh", "ksh", "dash")
_SHELL_VALUED = ("-o", "-O", "+o", "+O", "--rcfile", "--init-file")  # shell options that take a value


def _feeds_a_shell(line: str) -> bool:
    """Whether the line with a heredoc marker sends the body to `bash`, `sh` or `zsh` (the command itself, one
    it is piped to, or `-s`): the body is then commands. A shell given a script file or `-c` reads no body."""
    for cmd in raw_commands(line):
        words = normalise_command(cmd.lstrip(PIPED))[0].split(" ")
        if words[0] in SHELLS and "-c" not in words:
            script, i = None, 1
            while i < len(words):
                w = words[i]
                if w in _SHELL_VALUED:
                    i += 2
                    continue
                if w == "--":
                    i += 1
                    continue
                if w.startswith(("-", "+")) or re.match(r"\d*[<>]", w):
                    i += 1
                    continue
                script = w
                break
            if script is None or "-s" in words:
                return True
    return False


def strip_heredocs(text: str) -> str:
    """The shell text without the bodies of its heredocs (`<<'EOF' ... EOF`): a body is data (a commit
    message, a script fed to python), never commands, unless it is fed to a shell (`bash <<'EOF'`,
    `cat <<'EOF' | bash`), when it is kept and read as commands. A heredoc whose end line is not there is left."""
    lines = text.split("\n")
    out, i = [], 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        i += 1
        m = _HEREDOC.search(line)
        if m:
            word = m.group(2) or m.group(3) or m.group(4)
            dash = bool(m.group(1))
            end = next((j for j in range(i, len(lines)) if (lines[j].strip() if dash else lines[j]) == word), None)
            if end is not None and not _feeds_a_shell(line):
                i = end  # the end line is kept, the body is not
    return "\n".join(out)


def _closing(text: str, i: int, close: str) -> int:
    """The index of the `close` that ends what opens just before `i` (quotes inside are skipped);
    the end of the text when there is none."""
    depth, n, q = 1, len(text), None
    while i < n:
        c = text[i]
        if q:
            if c == "\\" and q == '"':
                i += 1
            elif c == q:
                q = None
        elif c == "\\":
            i += 1
        elif c in "'\"":
            q = c
        elif close == ")" and c == "(":
            depth += 1
        elif c == close:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return n


def raw_commands(text: str, depth: int = 0) -> list[str]:
    """The simple commands of a shell text, in order: split at `;`, `&&`, `||`, `|`, `&` and line breaks
    outside quotes; the insides of `$( )`, backticks and `( )` and the argument of `bash -c` (two levels)
    are scanned too. A quote scanner, not a shell."""
    out: list[str] = []
    buf: list[str] = []
    piped = [False]

    def flush():
        s = "".join(buf).strip()
        buf.clear()
        if s:
            out.append((PIPED if piped[0] else "") + s)
        piped[0] = False

    def inner(sub):
        return [SUB_OPEN, *raw_commands(sub, depth), SUB_CLOSE]

    i, n, q = 0, len(text), None
    while i < n:
        c = text[i]
        if q:
            buf.append(c)
            if c == "\\" and q == '"' and i + 1 < n:
                buf.append(text[i + 1])
                i += 2
                continue
            if c == q:
                q = None
            elif q == '"' and c == "$" and text[i + 1:i + 2] == "(":
                end = _closing(text, i + 2, ")")
                out.extend(inner(text[i + 2:end]))
            elif q == '"' and c == "`":
                end = text.find("`", i + 1)
                end = n if end < 0 else end
                out.extend(inner(text[i + 1:end]))
            i += 1
            continue
        if c == "\\" and i + 1 < n:
            buf.append(text[i:i + 2])
            i += 2
            continue
        if c in "'\"":
            q = c
            buf.append(c)
        elif c == "$" and text[i + 1:i + 2] == "(":
            end = _closing(text, i + 2, ")")
            out.extend(inner(text[i + 2:end]))
            buf.append(text[i:end + 1])
            i = end
        elif c == "`":
            end = text.find("`", i + 1)
            end = n if end < 0 else end
            out.extend(inner(text[i + 1:end]))
            buf.append(text[i:end + 1])
            i = end
        elif c == "(":
            end = _closing(text, i + 1, ")")
            out.extend(inner(text[i + 1:end]))
            flush()
            i = end
        elif c in ";\n|" or (c == "&" and text[i - 1:i] not in ("<", ">") and text[i + 1:i + 2] != ">"):
            flush()
            if c in "|&" and text[i + 1:i + 2] == c:
                i += 1
            elif c == "|":
                piped[0] = True
        else:
            buf.append(c)
        i += 1
    flush()
    found = []
    for cmd in out:
        found.append(cmd)
        if cmd in (SUB_OPEN, SUB_CLOSE):
            continue
        words = normalise_command(cmd.lstrip(PIPED))[0].split(" ")
        if depth < 2 and words[0] in SHELLS and "-c" in words:
            try:
                parts = shlex.split(cmd.lstrip(PIPED))
                arg = parts[parts.index("-c") + 1]
            except (ValueError, IndexError):
                continue
            found.extend([SUB_OPEN, *raw_commands(arg, depth + 1), SUB_CLOSE])
    return found


def _drop_options(cmd: str, valued=()) -> str:
    """`cmd` (what follows a wrapper) without the wrapper's own options, and the value some take."""
    while cmd.startswith("-"):
        opt, _, rest = cmd.partition(" ")
        cmd = rest.lstrip()
        if opt in valued:
            cmd = cmd.partition(" ")[2].lstrip()
        if opt == "--":
            break
    return cmd


def normalise_command(cmd: str):
    """One simple command with its leading `NAME=value` words dropped, then the wrappers (`sudo`, `env`, `command`,
    `time`, `nohup`, `exec`, `nice`, `xargs`), the package runners (`npx`, `bunx`, `pnpm dlx`, `yarn dlx`, `uvx`,
    `uv run`, `python -m`) and git's global options (`--no-pager`, `-C dir`, `-c k=v`, ...), a path to the program
    (`/usr/bin/git`) read as its name, and single spaces between words. Returns (text, xargs, git's `-C` folder)."""
    cmd = cmd.strip()
    xargs, gitdir = False, None
    for _ in range(12):
        m = _ASSIGN.match(cmd)
        if m:
            cmd = cmd[m.end():]
            continue
        word, _, rest = cmd.partition(" ")
        rest = rest.lstrip()
        if word.startswith("/") and "/" in word[1:]:
            cmd = word.rsplit("/", 1)[1] + (" " + rest if rest else "")
            continue
        if word in WRAPPERS:
            cmd = _drop_options(rest, _WRAPPER_VALUED.get(word, ()))
        elif word == "xargs":
            xargs, cmd = True, _drop_options(rest, _XARGS_VALUED)
        elif word in ("npx", "bunx", "uvx"):
            cmd = _drop_options(rest, ("-p", "--package", "--from", "-c"))
        elif word in ("pnpm", "yarn", "npm") and rest.split(" ", 1)[0] in ("dlx", "exec"):
            cmd = _drop_options(rest.partition(" ")[2].lstrip(), ("-p", "--package"))
        elif word == "uv" and rest.split(" ", 1)[0] == "run":
            cmd = _drop_options(rest.partition(" ")[2].lstrip(), ("--with", "-p", "--python"))
        elif re.fullmatch(r"python[0-9.]*", word) and rest.split(" ", 1)[0] == "-m":
            cmd = rest.partition(" ")[2].lstrip()
        elif word == "git":
            words, i = rest.split(" ") if rest else [], 0
            while i < len(words) and words[i].startswith("-") and words[i] != "--":
                if words[i] in _GIT_VALUED and i + 1 < len(words):
                    if words[i] == "-C":
                        gitdir = words[i + 1]
                    i += 2
                else:
                    i += 1
            cmd = " ".join(["git", *words[i:]])
            break
        else:
            break
    cmd = " ".join(cmd.split())
    if cmd.startswith("gh "):  # `--method=DELETE`, `-XDELETE`, `-X delete` read as `--method DELETE`
        cmd = re.sub(r"(?i)(?<=\s)(-X|--method)(?:=|\s+)?delete\b", r"\1 DELETE", cmd)
    return cmd, xargs, gitdir


def _resolve(target: str | None, cur):
    """A folder from a `cd` argument, or None when it cannot be told (`-`, a variable, a missing folder to start from)."""
    home = os.path.expanduser("~")
    if target is None:
        return home
    if target == "-" or "`" in target or re.search(r"\$(?!HOME\b|\{HOME\})", target):
        return None
    target = os.path.expanduser(target.replace("${HOME}", home).replace("$HOME", home))
    if os.path.isabs(target):
        return os.path.realpath(target)
    return os.path.realpath(os.path.join(cur, target)) if cur else None


def prepare(raws: list[str], base) -> list[Cmd]:
    """The commands ready to match, each with the folder it runs in: `cd`, `pushd` and `popd` earlier in the
    command move it (so `cd ~/Documents && rm -rf notes` is a delete outside the working folder). `gh pr merge
    --delete-branch` also stands for the branch delete it does."""
    cur, stack, out, subs, last = base, [], [], [], None
    for raw in raws:
        if raw == SUB_OPEN:  # a `cd` inside ends at the close
            subs.append((cur, list(stack)))
            continue
        if raw == SUB_CLOSE:
            if subs:
                cur, stack = subs.pop()
            continue
        piped = raw.startswith(PIPED)
        text, xargs, gitdir = normalise_command(raw.lstrip(PIPED))
        if not text:
            continue
        words = text.split(" ")
        if words[0] in ("cd", "pushd"):
            args = [w for w in words[1:] if w != "--" and not w.startswith("-")] if len(words) > 1 else []
            target = _resolve(args[0] if args else None, cur)
            if words[0] == "pushd":
                stack.append(cur)
            cur = target
            continue
        if words[0] == "popd":
            cur = stack.pop() if stack else None
            continue
        folder = _resolve(gitdir, cur) if gitdir else cur
        out.append(Cmd(text, folder, xargs, gitdir, last if piped else None))
        last = out[-1]
        if text.startswith("gh pr merge") and re.search(r"\s(?:--delete-branch|-d)\b", text):
            out.append(Cmd("gh api --method DELETE (the branch gh pr merge deletes)", folder))
    return out


def clean_what(text: str) -> str:
    """What an Ask holds: the text cleaned, secrets taken out, cut to 200 characters."""
    text = saidback.clean(text)
    text = _SECRET_NAME.sub(lambda m: m.group(1) + "=***", text)
    text = _BEARER.sub(lambda m: m.group(1) + "***", text)
    text = _AUTH.sub(lambda m: m.group(1) + "***", text)
    text = _URL_PASS.sub("://***@", text)
    text = _LONG_RUN.sub(lambda m: "***" if re.search(r"[A-Za-z]", m.group()) and re.search(r"\d", m.group()) else m.group(), text)
    return saidback.shown(text) or ""


def ask_item_id(copy_name: str, agent_id: str, action: str, match: str, what: str, generation: int) -> str:
    return f"{actions.id_prefix('Ask', copy_name)}{sha16(agent_id, action, match, what, str(generation))}"


def kinds_allow_asks(kinds) -> bool:
    """True when the kinds file has the Ask kind with its fields and its two links."""
    return ({"action", "match", "what"} <= set(kinds.fields.get("Ask", ()))
            and ("Agent", "Ask") in kinds.links.get("ASKED", ())
            and ("Ask", "Work") in kinds.links.get("ABOUT", ()))


def slip_allows_asks(slip) -> bool:
    """True when the helper's slip grants the three lines an Ask needs."""
    if slip is None:
        return False
    adds = any(g.verb == "add" and g.kind == "Ask" and {"action", "match", "what"} <= set(g.fields) for g in slip.grants)
    links = {(g.from_kind, g.link, g.to_kind) for g in slip.grants if g.verb == "link"}
    return adds and {("Agent", "ASKED", "Ask"), ("Ask", "ABOUT", "Work")} <= links


def asks_allowed(copy_dir) -> bool:
    """Whether this copy can take an Ask: its kinds in force have Ask and the newest slip of the helper
    `state.json` names grants the three lines, read from the copy's folder; False when anything cannot be read.
    A copy that cannot behaves as it did before the action classes: no check, no refusal, nothing said."""
    try:
        from .copy import Copy, load_slipbook
        copy = Copy.open(copy_dir)
        if not kinds_allow_asks(copy.kinds):
            return False
        helper = json.loads(copy.state_path.read_text(encoding="utf-8")).get("helper")
        book, _ = load_slipbook(copy)
        return slip_allows_asks(book.current(helper))
    except Exception:
        return False


def asks_here(run: Run) -> bool:
    """Whether this copy can take an Ask: the `asks` flag of the view `hear` saved (the running gatekeeper's answer, from the
    kinds and the slip it holds, so nothing is read from the copy's folder), while that flag was saved less than `ASKS_KEEP`
    (60 s) ago. An older flag counts as missing and is refreshed with one `run.view()` call (an `unchanged` answer is cheap),
    so a slip that gains the Ask lines mid-session is seen in record mode too. Only when that call gets no answer (`up` is
    down, or too old to send the flag) does it read the copy's folder, `asks_allowed`, kept a minute in the session state."""
    ag = run.st.agent(run.key)
    flag = (ag.get("view") or {}).get("asks")
    at = ag.get("asks_at")
    if isinstance(flag, bool) and isinstance(at, (int, float)) and time.time() - at < ASKS_KEEP:
        return flag
    with contextlib.suppress(Abandon):  # `up` running but silent: the folder read below, never a skipped rights check
        run.view()
    flag = (ag.get("view") or {}).get("asks")
    at = ag.get("asks_at")
    if isinstance(flag, bool) and isinstance(at, (int, float)) and time.time() - at < ASKS_KEEP:
        return flag
    kept = ag.get("asks_ok")
    if isinstance(kept, list) and time.time() - kept[0] < ASKS_KEEP:
        return bool(kept[1])
    ok = asks_allowed(run.copy)
    ag["asks_ok"] = [time.time(), ok]
    return ok


def starter_rights() -> dict | None:
    """The starter copy of the rights (`kinds/rights-starter.json`, read from the checkout this runs
    from), in the shape `up` answers with; None when it cannot be read."""
    try:
        data = json.loads(STARTER_FILE.read_text(encoding="utf-8"))
        return {"source": "starter", "id": None,
                "lines": {ln["key"]: ln for ln in data["lines"]},
                "classes": {c["key"]: c for c in data["classes"]}}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def table(value) -> dict:
    """`lines` or `classes` of the rights, as the `rights` operation gives them (a table keyed by the key);
    a list of entries that carry their own `key` is read too."""
    if isinstance(value, dict):
        return {k: v for k, v in value.items() if isinstance(v, dict)}
    if isinstance(value, list):
        return {e["key"]: e for e in value if isinstance(e, dict) and isinstance(e.get("key"), str)}
    return {}


def pattern_of(entry, is_bash: bool):
    """(name, test, regex) of a bash pattern or (name, "", regex) of a tool pattern, from the signed
    record's lists or the starter file's objects; None when it is neither."""
    try:
        if isinstance(entry, dict):
            name, test, regex = entry["name"], entry.get("test", ""), entry["regex"]
        elif is_bash:
            name, test, regex = entry
        else:
            (name, regex), test = entry, ""
        if isinstance(name, str) and isinstance(test, str) and isinstance(regex, str):
            return name, test, regex
    except (KeyError, TypeError, ValueError):
        pass
    return None


def ordered_patterns(rights: dict):
    """(class key, who, kind, name, test, regex) in the order the spec says: the classes in their order,
    in a class `bash` before `tools`."""
    classes = table(rights.get("classes"))
    for key in CLASS_ORDER:
        c = classes.get(key)
        if not c or c.get("who") not in ("person", "draft", "ai"):
            continue
        for kind, field in (("bash", "bash"), ("tool", "tools")):
            for entry in c.get(field) or []:
                p = pattern_of(entry, kind == "bash")
                if p:
                    yield key, c["who"], kind, *p


def git_out(cwd, *args, wait: float = 3.0) -> str | None:
    if not cwd:
        return None
    try:
        done = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, timeout=wait,
                              stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def github_repo(url: str) -> tuple[str, str] | None:
    m = re.match(r"\A(?:https?://(?:[^/@]+@)?github\.com/|(?:ssh://)?git@github\.com[:/])([^/\s]+)/([^/\s]+?)(?:\.git)?/?\Z", url)
    return (m.group(1), m.group(2)) if m else None


def is_local_url(url: str) -> bool:
    return url.startswith(("/", "./", "../", "~", "file://"))


def repo_is_private(run, owner: str, repo: str) -> bool:
    """Whether `gh` says the repo is private, within 3 seconds, with no prompts; kept 5 minutes."""
    key = f"{owner}/{repo}".lower()
    cache = run.st.data.setdefault("visibility", {})
    hit = cache.get(key)
    if isinstance(hit, list) and time.time() - hit[0] < VISIBILITY_KEEP:
        return bool(hit[1])
    private = False
    try:
        done = subprocess.run(["gh", "api", f"repos/{owner}/{repo}", "--jq", ".private"], capture_output=True, text=True,
                              timeout=GH_WAIT, stdin=subprocess.DEVNULL, cwd=str(run.cwd),
                              env={**os.environ, "GH_PROMPT_DISABLED": "1", "NO_COLOR": "1"})
        private = done.returncode == 0 and done.stdout.strip() == "true"
    except (OSError, subprocess.SubprocessError):
        private = False
    cache[key] = [time.time(), private]
    return private


_PUSH_VALUED = ("-o", "--push-option", "--repo", "--receive-pack", "--exec")


def test_remote_public(run, cmd: Cmd) -> bool:
    """`remote-public`: false when the push goes to a local path or a private GitHub repo."""
    try:
        words = shlex.split(cmd.text)
    except ValueError:
        return True
    if cmd.cwd is None:
        return True
    try:
        rest = words[words.index("push") + 1:]
    except ValueError:
        return True
    remote, repo_option, i = None, None, 0
    while i < len(rest):
        w = rest[i]
        if w in _PUSH_VALUED:
            if w == "--repo" and i + 1 < len(rest):
                repo_option = rest[i + 1]
            i += 2
            continue
        if w.startswith("--repo="):
            repo_option = w.split("=", 1)[1]
        elif not w.startswith("-") and remote is None:
            remote = w
        i += 1
    remote = remote or repo_option
    if remote is None:
        up = git_out(cmd.cwd, "rev-parse", "--abbrev-ref", "@{u}")
        remote = up.split("/", 1)[0] if up else "origin"
    url = remote if ("://" in remote or is_local_url(remote) or re.match(r"\A[^/\s]+@[^/\s]+:", remote)) \
        else git_out(cmd.cwd, "remote", "get-url", remote)
    if not url:
        return True
    if is_local_url(url):
        return False
    gh = github_repo(url)
    if gh is None:
        return True
    return not repo_is_private(run, *gh)


def test_other_repo(run, cmd: Cmd) -> bool:
    """`other-repo`: true when the command names a repo other than the folder's `origin`."""
    try:
        words = shlex.split(cmd.text)
    except ValueError:
        return True
    named = None
    for i, w in enumerate(words):
        if w in ("-R", "--repo") and i + 1 < len(words):
            named = words[i + 1]
        elif w.startswith("--repo="):
            named = w.split("=", 1)[1]
        elif named is None:
            m = re.match(r"https://github\.com/([^/\s]+)/([^/\s]+?)(?:\.git)?(?:/|\Z)", w)
            if m:
                named = f"{m.group(1)}/{m.group(2)}"
    if named is None:
        return False
    named = re.sub(r"\A(?:https?://)?github\.com/", "", named).removesuffix(".git").lower()
    origin = git_out(cmd.cwd, "remote", "get-url", "origin")
    gh = github_repo(origin) if origin else None
    if gh is None:
        return True
    return named != f"{gh[0]}/{gh[1]}".lower()


def _outside(run, args: list[str], cwd) -> bool:
    """Whether any of the path arguments is outside the working folder and the temporary folders."""
    home = os.path.expanduser("~")
    tmp = os.environ.get("TMPDIR")
    safe = [os.path.realpath(run.folder), *(os.path.realpath(d) for d in _TEMP_DIRS), *([os.path.realpath(tmp)] if tmp else [])]
    for a in args:
        if a.startswith("/dev/") or a == "/dev":
            continue
        if "`" in a or re.search(r"\$(?!HOME\b|TMPDIR\b|PWD\b|\{HOME\}|\{TMPDIR\}|\{PWD\})", a):
            return True
        here = str(cwd) if cwd else ""
        a = a.replace("${HOME}", home).replace("$HOME", home).replace("${TMPDIR}", tmp or "").replace("$TMPDIR", tmp or "")
        a = a.replace("${PWD}", here).replace("$PWD", here)
        a = os.path.expanduser(a)
        m = re.search(r"[*?\[]", a)
        if m:
            a = a[:m.start()].rsplit("/", 1)[0] or "."
        if not os.path.isabs(a) and not cwd:
            return True  # a folder `cd` went to that cannot be told
        path = os.path.realpath(a if os.path.isabs(a) else os.path.join(cwd, a))
        if not any(path == d or path.startswith(d.rstrip("/") + "/") for d in safe if d):
            return True
    return False


def _find_paths(words: list[str]) -> list[str]:
    """The paths a `find` starts from: after its leading options (`-H`, `-L`, `-P`, `-D x`, `-Olevel`),
    up to the first word of the expression."""
    paths, i = [], 1
    while i < len(words):
        w = words[i]
        if w in ("-H", "-L", "-P") or re.fullmatch(r"-O\d?", w):
            i += 1
        elif w == "-D":
            i += 2
        else:
            break
    for w in words[i:]:
        if w.startswith(("-", "(", "!")):
            break
        paths.append(w)
    return paths


def test_outside_folder(run, cmd: Cmd) -> bool:
    """`outside-folder`: true when a path argument is outside the working folder and the temporary folders
    (a path under `/dev/` is no file). A command `xargs` feeds paths to is outside unless the command before the
    pipe is a `find` whose own paths are inside."""
    try:
        words = shlex.split(cmd.text)
    except ValueError:
        return True
    if not words:
        return False
    if cmd.xargs:
        src = cmd.source
        try:
            src_words = shlex.split(src.text) if src is not None else []
        except ValueError:
            src_words = []
        if not src_words or src_words[0] != "find" or _outside(run, _find_paths(src_words) or ["."], src.cwd):
            return True
    args = _find_paths(words) if words[0] == "find" else [w for w in words[1:] if not w.startswith("-")]
    return _outside(run, args, cmd.cwd)


TESTS = {"remote-public": test_remote_public, "other-repo": test_other_repo, "outside-folder": test_outside_folder}


def _ordinary_branch_delete(text: str) -> bool:
    """`git branch -d` (a merged, local branch; also in a cluster such as `-vd`) is ordinary; `-D`, `-f`, `-F` or
    `--force` is not."""
    words = text.split(" ")
    if words[:2] != ["git", "branch"]:
        return False
    flags = [w for w in words[2:] if w.startswith("-")]
    letters = "".join(f[1:] for f in flags if not f.startswith("--"))
    delete = "d" in letters or "--delete" in flags
    force = any(c in letters for c in "DfF") or "--force" in flags
    return delete and not force


def _private_visibility(text: str) -> bool:
    return bool(re.search(r"--visibility[= ]private\b", text))


# forms a pattern's regex catches that are ordinary work, by the pattern's name
ORDINARY = {"git-delete-branch": _ordinary_branch_delete, "gh-visibility": _private_visibility}


def _alarm(_signum, _frame):
    raise MatchTimeout


def tool_matches(regex: str, name: str) -> bool:
    """A tool pattern against an `mcp__` tool name, case-insensitively and with `-` or `_`; the tool's verb is
    a whole word (`deployment_logs` is no `deploy`), and the server's own name leading the tool's
    (`mcp__slack__slack_post_message`) is dropped first."""
    canon = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower().replace("-", "_")
    server, _, tool = canon[len("mcp__"):].partition("__")
    server_words = set(server.split("_"))
    words = tool.split("_")
    while len(words) > 1 and words[0] in server_words:
        words = words[1:]
    variants = [f"mcp__{server}__{tool}", f"mcp__{server}__{'_'.join(words)}"]
    if len(words) > 1 and words[0] in _TOOL_NOUNS:  # `chat_post_message`: the verb follows the noun
        variants.append(f"mcp__{server}__{'_'.join(words[1:])}")
    shape = _TOOL_SHAPE.match(regex)
    if shape:
        head, verbs = shape.groups()
        verb = re.compile(rf"(?:{verbs})(?:_|\Z)")
        return any(re.fullmatch(head, f"mcp__{server}__") and verb.match(v.split("__", 2)[2]) for v in variants)
    return any(re.fullmatch(regex, v) for v in variants)


def find_matches(run, rights: dict, subject) -> list[tuple[str, str, str]]:
    """Every pattern the call matches whose test is true, as (class, who, pattern name), in the spec's order:
    the classes in their order, in a class `bash` before `tools`. `subject` is ("bash", [Cmd]) or ("tool", the
    tool name). The matching has 200 milliseconds of the hook's own processor time in all; a pattern still running
    when it runs out counts as a match."""
    import signal
    kind, value = subject
    deadline = time.process_time() + MATCH_BUDGET
    can_alarm = hasattr(signal, "setitimer")
    found = []
    for key, who, pkind, name, test, regex in ordered_patterns(rights):
        if pkind != kind or not 1 <= len(regex) <= 300:
            continue
        left = deadline - time.process_time()
        hits = []
        try:
            if left <= 0:
                raise MatchTimeout
            if can_alarm:
                old = signal.signal(signal.SIGVTALRM, _alarm)
                signal.setitimer(signal.ITIMER_VIRTUAL, left)
            try:
                if kind == "tool":
                    hits = [value] if tool_matches(regex, value) else []
                else:
                    rx = re.compile(regex)
                    hits = [c for c in value if rx.match(c.text)]
            finally:
                if can_alarm:
                    signal.setitimer(signal.ITIMER_VIRTUAL, 0)
                    signal.signal(signal.SIGVTALRM, old)
        except MatchTimeout:
            hits = [value] if kind == "tool" else value[:1]
        except re.error:
            continue
        for hit in hits:
            if kind == "bash" and name in ORDINARY and ORDINARY[name](hit.text):
                continue
            if test and test in TESTS and kind == "bash":
                try:
                    if not TESTS[test](run, hit):
                        continue
                except Exception:
                    pass  # a test that cannot be run counts as true
            found.append((key, who, name))
            break
    return found


def rights_subject(run: Run):
    """What the rights are applied to in this call: ("bash", [Cmd]) for a shell command that is not one of the
    helper's own commands, ("tool", name) for an `mcp__` tool, else None."""
    tool, tin = run.data.get("tool_name"), run.data.get("tool_input") or {}
    if tool == "Bash":
        cmd = str(tin.get("command") or "") if isinstance(tin, dict) else ""
        if not cmd.strip() or (len(cmd) <= FORM_MAX and helper_form(cmd, run.copy)):
            return None
        text = strip_heredocs(cmd[:HEREDOC_LOOK])[:SHELL_LOOK]
        return "bash", prepare(raw_commands(text), run.cwd)
    if isinstance(tool, str) and tool.startswith("mcp__"):
        return "tool", tool
    return None


def subject_what(run: Run, subject) -> str:
    if subject[0] == "tool":
        return str(subject[1])
    return clean_what(str((run.data.get("tool_input") or {}).get("command") or "")[:SHELL_LOOK])


def fetch_rights(run: Run) -> tuple[dict | None, list]:
    """The rights in force and the answers to this helper's asks, from the running gatekeeper (kept 5
    seconds); when `up` is down, too old to know the operation, or does not answer in time (then treated as
    down for the rest of this call, and an Ask is noted, not sent), the rights kept in the session state (else
    the starter copy) and the kept answers."""
    rights, answers, _ = fetch_rights_live(run)
    return rights, answers


def fetch_rights_live(run: Run) -> tuple[dict | None, list, bool]:
    """`fetch_rights` and whether the rights came from a running gatekeeper (just now or kept for 5 seconds), which
    is the only time they say what the team's rights are."""
    ag = run.st.agent(run.key)
    kept = ag.get("rights")
    has_kept = isinstance(kept, dict) and isinstance(kept.get("rights"), dict)
    if has_kept and time.time() - kept.get("at", 0) < RIGHTS_KEEP:
        return kept["rights"], kept.get("answers") or [], True
    try:
        answer = run.gate.call({"op": "rights", "agent": run.agent_id})
    except Abandon:
        run.gate.down = True
        answer = None
    if answer is not None and answer.get("ok") and isinstance(answer.get("rights"), dict):
        rights = answer["rights"]
        answers = [a for a in answer.get("answers") or [] if isinstance(a, dict) and isinstance(a.get("ask"), str)]
        ag["rights"] = {"at": time.time(), "rights": rights, "answers": answers}
        return rights, answers, True
    if has_kept:  # `up` is down or does not know the operation: what was last heard, not the starter
        return kept["rights"], kept.get("answers") or [], False
    return starter_rights(), [], False


def current_answer(answers: list, ask_id: str) -> dict | None:
    mine = [a for a in answers if a.get("ask") == ask_id and a.get("answer") in ("once", "always", "no")]
    return max(mine, key=lambda a: str(a.get("at") or "")) if mine else None


def answer_key(a: dict) -> str:
    return sha16(str(a.get("ask")), str(a.get("answer")), str(a.get("at")), str(a.get("words")))


def quoted_words(a: dict) -> str:
    words = saidback.clean(a.get("words") or "")
    return f' "{words}".' if words else ""


def write_ask(run: Run, ask_id: str, action: str, name: str, what: str) -> tuple[bool, str]:
    """Write the Ask and its links through the running gatekeeper (noted when it is down). (True, "")
    when it is in the graph or noted; (False, one plain reason) otherwise."""
    with contextlib.suppress(Abandon):
        run.register()
    steps = [{"action": "add_item", "kind": "Ask", "item_id": ask_id, "fields": {"action": action, "match": name, "what": what}},
             {"action": "add_link", "link": "ASKED", "from_id": run.agent_id, "to_id": ask_id}]
    work = run.st.data.get("work")
    if work:
        steps.append({"action": "add_link", "link": "ABOUT", "from_id": ask_id, "to_id": work["id"]})
    try:
        for n, request in enumerate(steps):
            outcome = run.gate.submit(request, note=False)
            if outcome is None:  # down: all the steps are noted, in order, and taken in at the next start
                for later in steps[n:]:
                    client.note(run.copy, {"op": "submit", "request": later})
                    run.gate.noted += 1
                return True, ""
            if n == 0 and not (settled(outcome) or "taken" in str(outcome.get("reason"))):
                return False, plain(outcome.get("reason") or outcome.get("headline") or f"{DISPLAY_NAME} did not take it", 120)  # stand-in words (picks page)
            if n and not settled(outcome):
                return False, plain(outcome.get("reason") or outcome.get("headline") or f"{DISPLAY_NAME} did not take it", 120)  # stand-in words (picks page)
    except Abandon:
        return False, f"{DISPLAY_NAME} did not answer in time"  # stand-in words (picks page)
    return True, ""


def ask_outcome(run: Run, ag: dict, answers: list, action: str, name: str, what: str, spent: list,
                carried: list | None = None) -> dict | None:
    """The spec's order of checks for one match a person keeps: None when the call passes it, else the refusal.
    The person's own `no` on this helper's ask for this very command comes first (the most specific answer
    wins over a team `always`). A `once` that lets the call pass is put in `spent`, to be marked used only when
    the whole call goes ahead."""
    asks = ag.setdefault("asks", {})
    phrase = ACTION_PHRASE[action]
    short = what[:ASK_WHAT_MAX]
    key = sha16(run.agent_id, action, name, what)
    chain = ag.setdefault("chains", {}).setdefault(key, [])  # this helper's asks for K, generation 0, 1, ...
    own = current_answer(answers, chain[-1]) if chain and chain[-1] in asks else None
    if own is not None and own["answer"] == "no":
        return pre_tool(f"A person answered No to: {short}.{quoted_words(own)} Do not run it. Carry on with other work, or say what else you need.")
    carry = carried is not None and carry_on(run.copy)
    turned = False  # an `always` skipped because a line resting on it was overturned (`carry_over`)
    for a in answers:  # an `always` is the team's: that class and pattern pass for any helper and any command
        if a.get("answer") == "always" and current_answer(answers, a["ask"]) is a:
            known = asks.get(a["ask"]) or {}
            if (a.get("action") or known.get("action"), a.get("match") or known.get("match")) == (action, name):
                if not carry:
                    return None
                got = carry_answer(run, ag, a)
                if got["overturned"]:
                    turned = True
                    continue
                carried.append((a, got, action, what))
                return None
    if chain and chain[-1] in asks:
        if own is None:
            return pre_tool(f"Still waiting for a person to answer the ask about: {short}. Carry on with other work.")
        if own["answer"] == "always":
            if not turned:
                return None
        else:  # once
            used = ag.setdefault("used", [])
            if answer_key(own) not in used:
                spent.append(answer_key(own))
                return None
    generation = len(chain)  # a try that could not be written is not in the chain, so its id is tried again
    ask_id = ask_item_id(run.copy_name, run.agent_id, action, name, what, generation)
    ok, reason = write_ask(run, ask_id, action, name, what)
    if ok:
        if ask_id not in chain:
            chain.append(ask_id)
        asks[ask_id] = {"action": action, "match": name, "what": what, "noted": run.gate.down}
        return pre_tool(f"This would {phrase}: {short}. The team's rights keep that for a person, so an ask was added to the "
                        "team's queue (Allow once, Always for this team, or No). Carry on with other work; you will hear the "
                        "answer at your next step. Do not run it again until then.")
    told = ag.setdefault("no_ask_told", [])
    if key in told:
        return pre_tool(f"This would {phrase}: {short}. The team's rights keep that for a person. Do not run it. Carry on with other work.")
    told.append(key)
    return pre_tool(f"This would {phrase}: {short}. The team's rights keep that for a person, but no ask could be added to the "
                    f"queue ({reason}). Do not run it. Carry on with other work.")


def check_rights(run: Run, subject) -> dict | None:
    """The before-a-tool-call check of the action classes, in every mode. Every match is gathered in the spec's
    order; an `ai` class goes on, an answer that lets a match pass goes on to the next, and the first match that
    still needs a person refuses the call (an Ask is written). Only when the whole call goes ahead are the
    `ai` classes' Decided lines logged and the `once` answers it used marked used. A copy that cannot take an Ask
    is not checked at all."""
    if subject[0] == "bash" and not subject[1]:
        return None
    if not asks_here(run):
        return None
    rights, answers = fetch_rights(run)
    if rights is None:
        return None
    found = find_matches(run, rights, subject)
    if not found:
        return None
    what = subject_what(run, subject)
    ag = run.st.agent(run.key)
    spent, went_ahead, carried = [], [], []
    for action, who, name in found:
        if who == "ai":
            went_ahead.append(action)
            continue
        denial = ask_outcome(run, ag, answers, action, name, what, spent, carried)
        if denial is not None:
            return denial
    ag.setdefault("used", []).extend(spent)
    for action in went_ahead:
        decided_line(run, action, what)
    for a, got, action, said in carried:
        carried_line(run, a, got, action, said)
    return None


def decided_line(run: Run, action: str, what: str) -> None:
    """The team's rights let the AI decide this action: the call goes through and one Decided line says so, under
    the Agent that ran the call (an inner helper's own)."""
    try:
        with contextlib.suppress(Abandon):
            run.register()
        decide(run.copy, f"went ahead with a {action} action: {what}"[:120], f"the team's rights let the AI decide {action}"[:120],
               "asking a person", False, run.folder, run.session, run.inner)
    except (HooksError, Abandon):
        pass


# `carry_over` (docs/rights.md, "A team's answer carries over"): the current answer to an Ask with the person who recorded it, and
# every Decided line that has an Overturn, with its helper; both read through Relate's read-only server, kept RIGHTS_KEEP seconds
CARRY_SWITCH = "carry_over"
CARRY_ANSWERS = ("MATCH (x:AskAnswer)-[:ANSWERS]->(k:Ask) WHERE NOT EXISTS { MATCH (:AskAnswer)-[:SUPERSEDES]->(x) } "
                 "OPTIONAL MATCH (x)-[:RECORDED_BY]->(p:Person) RETURN k.id AS ask, x.id AS id, x.at AS at, p.name AS who")
CARRY_TURNED = ("MATCH (a:Agent)-[:DECIDED]->(t:Decided)<-[:OVERTURNS]-(:Overturn) "
                "RETURN DISTINCT a.id AS agent, t.id AS id, t.type AS type, t.chose AS chose, t.over AS over")


def carry_on(copy_dir=None) -> bool:
    """Whether the `carry_over` switch is on, read through the one reader of the switches with the copy folder."""
    return switches.on(CARRY_SWITCH, copy_dir)


def carry_facts(run: Run, ag: dict) -> dict:
    """{"answers": [rows of CARRY_ANSWERS], "turned": [rows of CARRY_TURNED]}, kept RIGHTS_KEEP seconds in the session
    state; a part that cannot be read is empty (the call then passes as it did before the line)."""
    kept = ag.get("carry")
    if isinstance(kept, dict) and time.time() - kept.get("at", 0) < RIGHTS_KEEP:
        return kept
    from . import sorting
    from .pagedata import ReadOnlyConnection
    facts = {"at": time.time(), "answers": [], "turned": []}
    with contextlib.suppress(Exception):
        conn = ReadOnlyConnection(Path(run.copy) / "graph")
        try:
            for field, query in (("answers", CARRY_ANSWERS), ("turned", CARRY_TURNED)):
                with contextlib.suppress(Exception):
                    facts[field] = [dict(r) for r in sorting.run(conn, query, {})]
        finally:
            conn.close()
    ag["carry"] = facts
    return facts


def carry_answer(run: Run, ag: dict, a: dict) -> dict:
    """What a carried-over line rests on: `id`, the AskAnswer's own id (from the `rights` answer; `answer_key` only for a
    gatekeeper too old to send it), `who` (the person who recorded it, or None), `at`, and `overturned`: whether a line
    resting on that answer, from any helper, has an Overturn. A line's id ends in `sha16` of its helper, type, `chose`,
    the answer's id (in the `why` place) and `over`; the match is by that id, never by the line's words."""
    facts = carry_facts(run, ag)
    ident = a.get("id") or answer_key(a)  # the id the `rights` answer carries, so a failed second read cannot change it
    mine = [r for r in facts["answers"] if r.get("id") == ident]
    row = mine[0] if mine else {}
    turned = any(str(r["id"])[-16:] == sha16(r["agent"], r["type"], r["chose"], ident, r["over"] or "") for r in facts["turned"])
    return {"id": ident, "who": row.get("who"), "at": a.get("at") or row.get("at"), "overturned": turned}


CARRY_WHY = "the team chose “Always for this team” on {when}"   # docs/rights.md, "A team's answer carries over"
CARRY_WHO = " ({who})"
CARRY_WHEN_UNKNOWN = "an unknown date"
CARRY_OVER = "asking the team again"


def carried_line(run: Run, a: dict, got: dict, action: str, what: str) -> None:
    """A team `always` let this call pass instead of asking: one Decided line says so, naming the answer it rests on,
    under the Agent that ran the call. Written as the `ai` class's line is; a copy that cannot write it passes the call
    and says nothing."""
    try:
        when = datetime.strptime(got["at"], "%Y-%m-%dT%H:%M:%SZ").strftime("%Y-%m-%d %H:%M UTC")
    except (TypeError, ValueError):
        when = plain(got["at"], 40) if got["at"] else CARRY_WHEN_UNKNOWN
    why = CARRY_WHY.format(when=when) + (CARRY_WHO.format(who=person_name(got["who"])) if got["who"] else "")
    try:
        with contextlib.suppress(Abandon):
            run.register()
        decide(run.copy, f"went ahead with a {action} action: {what}"[:120], why[:120], CARRY_OVER, False,
               run.folder, run.session, run.inner, key=got["id"])
    except (HooksError, Abandon):
        pass


def rights_news(run: Run, look: bool) -> list[str]:
    """What the helper is told at a moment that speaks to it, in every mode: the answers to its asks it has not
    heard, and (at a session start, a prompt or the step after a tool call) that the team's rights changed since it last looked. Nothing in a
    copy that cannot take an Ask."""
    if not asks_here(run):
        return []
    lines = answer_lines(run)
    if look:
        rights, _, live = fetch_rights_live(run)
        if rights and live:  # rights that did not come from a running gatekeeper neither tell nor move the baseline
            ag = run.st.agent(run.key)
            now_who = {f"{kind}:{k}": e["who"] for kind, field in (("line", "lines"), ("class", "classes"))
                       for k, e in table(rights.get(field)).items() if e.get("who")}
            before = ag.get("rights_who")
            ag["rights_who"] = now_who
            if isinstance(before, dict):
                changed = [f"{k.split(':', 1)[1]}: {before[k]} to {now_who[k]}" for k in now_who if k in before and before[k] != now_who[k]]
                if changed:
                    lines.append("The team's rights changed: " + "; ".join(changed))
    return lines


def answer_lines(run: Run) -> list[str]:
    """One line for each answer to this helper's asks that it has not been told, once."""
    ag = run.st.agent(run.key)
    asks = ag.get("asks")
    if not asks:
        return []
    _, answers = fetch_rights(run)
    told = ag.setdefault("told_answers", [])
    lines = []
    for ask_id, info in asks.items():
        a = current_answer(answers, ask_id)
        if a is None or answer_key(a) in told:
            continue
        told.append(answer_key(a))
        what = f"({plain(info.get('what'), ASK_WHAT_MAX)})"
        if a["answer"] == "once":
            lines.append(f"A person answered your ask {what}: allow once. Run it again and it will pass, once.")
        elif a["answer"] == "always":
            lines.append(f"A person answered your ask {what}: always for this team. This kind of action "
                         f"({info.get('action')}, {info.get('match')}) now passes for every helper.")
        else:
            lines.append(f"A person answered your ask {what}: no.{quoted_words(a)} Do not run it.")
    return lines


def handle(run: Run) -> dict | None:
    """The hook's JSON answer, or None to say nothing."""
    ev = run.event
    if run.inner and not (ev in ("SubagentStop", "SessionEnd") or (ev == "Stop" and run.opencode)):  # a moment other than its end: a sub-helper with an end record is running again
        run.resumed()
    if ev in CONFIRMING and not run.inner:  # a wake the waiter printed is confirmed by the session's next moment
        with contextlib.suppress(Abandon):
            run.confirm_woken()
    if ev == "PreToolUse":
        if run.late_ids:
            run.note_shell_start()
        does = helper_command(run)  # Codex: a claim, say-back or decide is done here, in every mode
        subject = None if does else rights_subject(run)  # the action classes apply in every mode
        if run.mode != "stop" and not does and subject is None:
            return None
        reason = None
        if run.mode == "stop":
            reason = codex_guard_reason(run) if run.codex else opencode_guard_reason(run) if run.opencode else guard_reason(run)
            if reason is None:
                e = run.stopped()
                reason = deny_reason(e, SHARED_SHOWN if run.codex else None, run.copy) if e else None
                from . import questionhooks
                reason, carried = questionhooks.refusal(run, reason, e)  # an option set aside stops the helper too
                if carried:
                    with contextlib.suppress(Abandon):  # the refusal carried the sentences: they were heard
                        run.record_heard(carried)
        if reason is None:
            if not does:
                if subject is None:
                    return None
                with contextlib.suppress(Abandon):
                    return check_rights(run, subject)
                return None
            with contextlib.suppress(Abandon):
                return perform_helper_command(run)
            return None
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                       "permissionDecisionReason": reason}}
    if ev == "SessionEnd":  # nothing but the end record, and never any output; in every mode and whatever the switches say
        with contextlib.suppress(Abandon):
            run.end_session()
        return None
    if ev == "SubagentStop":  # a sub-helper ending: the end record only, and never any output (output would keep it going)
        with contextlib.suppress(Abandon):
            run.end_subhelper()
        return None
    if ev == "Stop" and run.opencode and run.inner:  # a task child going idle (its task is done): the end record; its parent session's own `Stop` tells
        with contextlib.suppress(Abandon):
            run.end_subhelper()
        return None
    if ev == "Stop" and not (run.codex or run.opencode):  # Claude Code: only the ask of `sayback_ask`; nothing else is done at a turn's end
        with contextlib.suppress(Abandon):
            reason = run.ask_text()
            return {"decision": "block", "reason": reason} if reason else None
        return None
    if ev not in ("SessionStart", "UserPromptSubmit", "PostToolUse", "Stop"):
        return None
    with contextlib.suppress(Abandon):
        run.register()
    if ev == "SessionStart":
        with contextlib.suppress(Abandon):
            run.register_signin()
    if ev == "PostToolUse":
        if run.late_ids:
            run.shell_start = run.take_shell_start()
        with contextlib.suppress(Abandon):
            run.record_files()
            from . import alreadybuilt  # files made and libraries added (the `built` switch)
            alreadybuilt.record(run)
    woken = run.codex and ev == "UserPromptSubmit" and not run.inner and run.data.get("prompt") == WAKE_PROMPT
    text = run.hear(intro=(ev == "SessionStart"), built=not woken)
    with contextlib.suppress(Abandon):
        news = rights_news(run, ev in ("SessionStart", "UserPromptSubmit", "PostToolUse"))
        if news:
            text = "\n\n".join(filter(None, [text, *news]))
    if not woken and ev != "Stop":   # at a Stop the text becomes the helper's reason to go on: the give-back line waits for the next hook
        line = signin_line_news(run)
        if line:
            text = "\n\n".join(filter(None, [text, line]))
    with contextlib.suppress(Abandon):
        run.register_session(run.st.agent(run.key))
    if woken:
        text = run.wake_ending(text)
    if ev == "Stop":  # Codex and OpenCode: what is not heard yet goes back to the helper as the reason to go on, else the ask
        if not text:
            with contextlib.suppress(Abandon):
                text = run.ask_text()
        return {"decision": "block", "reason": text} if text else None
    if ev == "SessionStart" and not run.late_ids:  # (OpenCode's plugin sets the variable itself in the helper's shell)
        env_file = os.environ.get("CLAUDE_ENV_FILE")
        if env_file:
            with contextlib.suppress(OSError), open(env_file, "a") as f:
                f.write(f"export {SESSION_ENV}={shlex.quote(run.session)}\n")
    if not text:
        return None
    return {"hookSpecificOutput": {"hookEventName": ev, "additionalContext": text}}


SIGNIN_READ_EVERY = 60  # seconds: a helper's own sign-in is read at most this often in one session (docs/work-list.md "Lines per sign-in")
SIGNIN_GIVE_BACK_TOLD = ("This sign-in is past its give-back line ({line}%): finish the step you are on, commit your state note at "   # stand-in words (picks page)
                         "{path} and give the part back with --reason near (the command is in your opening facts).")   # stand-in words (picks page)


def signin_line_news(run: Run) -> str | None:
    """With the switches `signin_lines`, `work_list` and `room` on, the one line a helper hears once its own sign-in is at or
    above its give-back line: the sign-in the helper's tool folder matches in the laptop's `signins.json`, read at most once
    in `SIGNIN_READ_EVERY` seconds for a session (kept in the session's state), told once for each crossing (again only after
    a reading below the line). None for an inner helper, a mode that tells nothing, no match, a reading that is not there or
    that is below the line; nothing is read with a switch off, and it never raises."""
    try:
        if run.inner or run.mode == "record" or run.program not in SIGNIN_TOOL:
            return None
        from . import signins
        if not signins.readings_on(run.copy):
            return None
        ag = run.st.agent(run.key)
        at = time.time()
        if at - ag.get("signin_read_at", 0) < SIGNIN_READ_EVERY and at >= ag.get("signin_read_at", 0):
            return None
        ag["signin_read_at"] = at
        home = Path(run.copy).parent
        tool = SIGNIN_TOOL[run.program]
        entry = signins.find(home, tool, os.environ)
        if entry is None:
            return None
        only_claude = sum(1 for e in signins.load(home) if e["tool"] == "claude") == 1
        reading = signins.read_now(entry, run.copy, run.folder, datetime.now(timezone.utc), only_claude)
        if signins.line_state(reading, entry) != "give_back":
            ag["signin_told"] = False
            return None
        if ag.get("signin_told"):
            return None
        ag["signin_told"] = True
        from . import giveback
        choice = (run.st.data.get("work") or {}).get("choice")
        part = choice if isinstance(choice, str) and choice.startswith("choice-") else "PART_ID"
        return SIGNIN_GIVE_BACK_TOLD.format(line=entry.get("give_back_at", signins.GIVE_BACK_AT), path=giveback.note_path(part))
    except Exception:  # a failed reading is silent
        return None


def mark_moment(run: Run, st: State, out: dict | None, before: bool) -> None:
    """What the waiter reads of the session (Claude Code only; kept in the session's state, where the hook is
    already running, so no process is added): busy from a prompt or a tool call until its `Stop`, the end of its
    session start (`start_done`) and the end of the session (`ended_at`). With the `wake` switch off only a Codex
    session's `mode` is written (in the save the run makes anyway), so a wake turned on later skips a `record` session."""
    if not switches.is_on(SWITCH_WAKE, run.copy):
        if run.codex and not run.inner:
            st.data["mode"] = run.mode
        return
    if before:
        st.data["wake_hooks"] = WAKE_HOOKS  # which hooks made this state: the wake reads marks only from hooks that write them
    ev, now = run.event, time.time()
    if run.codex:  # what `up`'s wake reads: the mode and the last moment (a turn that goes on after its `Stop` is mid-turn)
        if run.inner:
            return
        st.data["mode"] = run.mode
        if before:
            st.data["moment"] = {"event": ev, "at": now}
        elif ev == "Stop" and out:
            st.data["moment"] = {"event": "StopContinues", "at": now}
        return
    if before and ev in BUSY_EVENTS:
        st.data["busy"] = now
    elif before and ev == "SessionEnd" and not run.inner:
        st.data["ended_at"] = now
    elif not before and ev == "Stop" and not run.inner:
        if out:
            st.data["busy"] = now  # the turn goes on (the ask came back as its reason): not idle yet
        else:
            st.data.pop("busy", None)
    elif not before and ev == "SessionStart" and not run.inner:
        st.data["start_done"] = now
        if switches.is_on(SWITCH_NO_DOUBLE, run.copy):  # the program that runs this session, kept on this laptop (`holders`)
            with contextlib.suppress(Exception):
                from . import holders
                holders.remember_process(run.copy, run.agent_id, holders.program_process())


def run_hook(copy_dir, mode: str, person: str, stdin_text: str, program: str = TOOL) -> dict | None:
    try:
        data = json.loads(stdin_text)
        if not isinstance(data, dict) or not data.get("session_id"):
            return None
        run = Run(copy_dir, mode, person, data, program)
        with State(run.folder, run.session, run.state_dir) as st:
            run.st = st
            st.data.setdefault("person", person)
            st.data["copy"] = str(copy_dir)
            st.data["session_id"] = run.session
            mark_moment(run, st, None, True)
            out = handle(run)
            mark_moment(run, st, out, False)
            return out
    except Abandon:
        return None
    except Exception as e:  # a failing hook never stops the work
        print(f"hooks: {type(e).__name__}: {str(e)[:200]}", file=sys.stderr)
        return None


# ---- the waiting hook (`wake`) -------------------------------------------------------------

class Replaced(Exception):
    """Another waiter took this session's place: this one ends."""


def pid_alive(pid) -> bool:
    if oscompat.IS_WINDOWS:   # `os.kill(pid, 0)` would end the process there; None (cannot tell) counts as alive
        try:
            return oscompat.pid_alive(int(pid)) is not False
        except (ValueError, TypeError):
            return True
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except (OSError, ValueError, TypeError):
        return True  # not ours to signal, or odd: treat as alive rather than start a second waiter
    return True


def command_of(pid) -> str | None:
    """The command line of a process, or None when it cannot be read."""
    if oscompat.IS_WINDOWS:
        try:
            return oscompat.process_command(int(pid))
        except (ValueError, TypeError):
            return None
    try:
        done = subprocess.run(["ps", "-o", "command=", "-p", str(int(pid))], capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.SubprocessError, ValueError, TypeError):
        return None
    return done.stdout.strip() if done.returncode in (0, 1) else None


def holds_place(held, ppid: int) -> bool:
    """Whether the place a waiter keeps is really kept: its process runs, that process is still a waiting hook (a
    process number can be given to another command), it was started by the same program as the one asking, and its
    own time has not passed. Anything else counts as free."""
    if not isinstance(held, dict) or held.get("pid") == os.getpid():
        return False
    try:
        if float(held.get("until") or 0) <= time.time():
            return False
    except (TypeError, ValueError):
        return False
    if not pid_alive(held.get("pid")):
        return False
    cmd = command_of(held.get("pid"))
    if cmd is not None and (not cmd or WAIT_MARK not in cmd):
        return False
    return held.get("ppid") in (None, ppid)


def take_waiter(run: Run, timeout: float, ppid: int) -> bool:
    """One waiter per session: a place in the session's state, kept by the process number, its parent and the time
    it ends. Taken when nobody keeps it (`holds_place`)."""
    with State(run.folder, run.session, run.state_dir) as st:
        if holds_place(st.data.get("waiter"), ppid):
            return False
        st.data["waiter"] = {"pid": os.getpid(), "ppid": ppid, "until": time.time() + timeout}
        return True


def drop_waiter(run: Run) -> None:
    with contextlib.suppress(Exception), State(run.folder, run.session, run.state_dir) as st:
        held = st.data.get("waiter")
        if isinstance(held, dict) and held.get("pid") == os.getpid():
            del st.data["waiter"]


LOOK, SKIP, END = "look", "skip", "end"


def mode_in_force(run: Run) -> str | None:
    """The mode the hooks are set up with now, as the waiter re-reads it at each look: from the kit file the shared
    launcher names (`KIT_ENV`), else from this folder's own waiting entry for this copy. None when it cannot be read."""
    kit = os.environ.get(KIT_ENV)
    try:
        if kit:
            found = re.search(r"^RELATE_MODE='([^']*)'$", Path(kit).read_text(encoding="utf-8"), re.M)
            return found.group(1) if found else None
        data, _ = read_settings(run.folder / SETTINGS)
        for groups in data.get("hooks", {}).values():
            for g in groups if isinstance(groups, list) else []:
                for h in g.get("hooks", []) if isinstance(g, dict) else []:
                    if is_wait(h) and f"--copy {shlex.quote(str(run.copy))} " in h["command"]:
                        return parse_entry(h).get("mode")
    except (OSError, ValueError, HooksError, AttributeError, TypeError):
        pass
    return None


def waiter_verdict(run: Run, began: float, ppid: int) -> str:
    """Whether the waiter looks now, waits, or ends, read from the session's state (and the switch) at each turn:
    it ends when its session has ended since it began, its parent process is gone or changed, the `wake` switch
    is off, or the hooks it was started by are gone or set up with another mode; it waits while the session is busy, and, armed at the session's start, while the session start hook has
    not told (until that hook marks itself done, or `WAKE_START_GRACE` has passed)."""
    with State(run.folder, run.session, run.state_dir) as st:
        held = st.data.get("waiter")
        if not isinstance(held, dict) or held.get("pid") != os.getpid():
            raise Replaced
        ended = st.data.get("ended_at")
        if (isinstance(ended, (int, float)) and ended >= began) or os.getppid() != ppid or not switches.is_on(SWITCH_WAKE, run.copy):
            return END
        now_mode = mode_in_force(run)
        if now_mode != run.mode:
            return END  # the hooks were taken out (the kit file or this folder's entry is gone) or the mode was changed since this waiter began: its own is no longer in force
        now = time.time()
        busy = st.data.get("busy")
        if isinstance(busy, (int, float)) and now - busy < BUSY_STALE:
            return SKIP
        if run.event == "SessionStart":
            done = st.data.get("start_done")
            if not (isinstance(done, (int, float)) and done >= began - 5) and now - began < WAKE_START_GRACE:
                return SKIP
        return LOOK


def wake_look(run: Run) -> tuple[str | None, bool]:
    """One look for the waiter, under the session's state lock: what the session has not heard, as facts, and whether
    the look got the gatekeeper's answer (one that got none has seen nothing)."""
    with State(run.folder, run.session, run.state_dir) as st:
        held = st.data.get("waiter")
        if not isinstance(held, dict) or held.get("pid") != os.getpid():
            raise Replaced
        run.st = st
        run.answered = False
        with contextlib.suppress(Abandon):
            run.register()
        with contextlib.suppress(Abandon):
            return run.wake(), run.answered
    return None, False


def wait_for(copy_dir, mode: str, person: str, data: dict, timeout: float | None = None,
             poll: float | None = None, program: str = TOOL) -> str | None:
    """The waiting hook (docs/hooks.md, "Waking an idle session"): with the `wake` switch on, ask the running
    gatekeeper every `WAKE_POLL` seconds whether this session has a record it has not heard, and return what the
    other moments would have told it (and the line `WAKE_READ` or `WAKE_QUIET`). Nothing is recorded as heard here: the
    session's next hook (not `SessionStart`) confirms the wake and writes `Heard` (`Run.confirm_woken`).
    It looks only while the session is idle (`waiter_verdict`). None after `timeout` (the limit minus a margin), at
    once when the switch is off, the mode is `record`, or the session is an inner helper, a headless one or not
    this moment's, when another waiter holds the session's place, and when the session ends, its parent process is
    gone, the switch goes off or the mode in force is no longer this waiter's."""
    timeout = WAKE_TIMEOUT if timeout is None else timeout
    poll = WAKE_POLL if poll is None else poll
    if not switches.is_on(SWITCH_WAKE, copy_dir) or mode == "record" or not isinstance(data, dict):
        return None
    opencode = program == OPENCODE_TOOL  # its plugin starts no waiter where it cannot deliver; a task child has none
    if (data.get("hook_event_name") not in WAKE_EVENTS or not data.get("session_id")
            or data.get("agent_id") or (opencode and data.get("parent_session_id"))
            or (not opencode and os.environ.get("CLAUDE_CODE_SESSION_ATTENDED") == "0")):
        return None
    run = Run(copy_dir, mode, person, data, program)
    margin = WAKE_MARGIN if timeout > 10 * WAKE_MARGIN else 0
    began, ppid = time.time(), os.getppid()
    deadline = time.monotonic() + timeout - margin
    if not take_waiter(run, timeout, ppid):
        return None
    seen = None
    try:
        while True:
            verdict = waiter_verdict(run, began, ppid)
            if verdict == END:
                return None
            if verdict == LOOK:
                run.gate = Gate(run.copy)  # a gatekeeper that was down at one look may be up at the next
                try:
                    with contextlib.redirect_stderr(io.StringIO()):  # notes of an older `up` are not the helper's to read
                        answer = run.gate.call({"op": "status"})
                        change = (answer.get("status") or {}).get("last_change") if answer and answer.get("ok") else None
                        if answer is not None and (change is None or change != seen):
                            text, answered = wake_look(run)
                            if text:
                                return text
                            if answered:  # a look that got no answer has seen nothing: the same change is looked at again
                                seen = change
                except Abandon:
                    pass
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            time.sleep(min(poll, left))
    except Replaced:
        return None
    finally:
        drop_waiter(run)


def wait_main(args) -> int:
    """`python -m gatekeeper.hooks wait`: exit code 2 with the facts on stderr wakes Claude (`asyncRewake`); any
    other end says nothing and exits 0. Only the waiter's own decision ever exits 2: a failing waiter never wakes
    the session and never stops the work."""
    try:
        stdin_text = sys.stdin.read()
        try:
            data = json.loads(stdin_text)
        except ValueError:
            return 0
        if args.via_shared:
            event = data.get("hook_event_name") if isinstance(data, dict) else None
            if local_entries_work(args.via_shared, args.program, event if isinstance(event, str) else None, wait=True):
                return 0
        text = wait_for(args.copy, args.mode, args.person, data, program=args.program)
        if text:
            print(text, file=sys.stderr, flush=True)
            return 2
    except BaseException:  # a hook never fails the work, whatever happens
        pass
    return 0


# ---- taking a task -------------------------------------------------------------------------

def find_session(folder, session: str | None, what: str, strict: bool = False) -> tuple[Path, str]:
    """The working folder and the session a command records under: `--session`, else the variable
    the session-start hook sets, else the newest session in the working folder. With `strict` (the
    say-back command) the last step needs the folder to hold exactly one session."""
    base = Path(folder).resolve() if folder else find_folder(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    if base is None:
        raise HooksError(f"no session has started in this working folder yet, so there is no helper to record {what} under")
    session = session or os.environ.get(SESSION_ENV)
    if not session:
        if strict:
            count = len(session_files(base))
            if count > 1:
                raise HooksError(f"this working folder has {count} sessions and the command was not told which one is "
                                 f"speaking (no --session and no {SESSION_ENV}), so no line was recorded.")
        newest = newest_session(base)
        if newest is None:
            raise HooksError("no session has started in this working folder yet")
        session = json.loads(newest.read_text(encoding="utf-8")).get("session_id")
    return base, session


def clean_title(title: str) -> str:
    title = title.strip()
    if not title or len(title) > 200:
        raise HooksError("the task title is empty or longer than 200 characters")
    return title


def claim(copy_dir, choice: str, title: str, folder=None, session: str | None = None,
          option: str | None = None) -> list[str]:
    """Add a Work that SERVES `choice` (or, with `option`, that Option: `choice` is then the option's
    id too) and that this session's Agent TOOK. Returns the plain lines to print; raises HooksError
    when it could not."""
    title = clean_title(title)
    base, session = find_session(folder, session, "the task")
    copy = Path(copy_dir)
    name = client.copy_name(copy)
    if name is None:
        raise HooksError(f"{copy} is not a copy folder")
    program = program_of(base, session)
    with State(base, session, state_dir_of(program)) as st:
        return claim_in(st, copy, name, choice, title, base, session, program, option)


def claim_in(st, copy: Path, name: str, choice: str, title: str, base: Path, session: str, program: str,
             option: str | None = None) -> list[str]:
    """`claim`'s work on a session state that is already open (the hook holds it while it claims
    for a Codex helper, whose own shell may not write there)."""
    gate = Gate(copy)
    person = st.data.get("person") or ""
    run = Run(copy, "record", person, {"session_id": session, "hook_event_name": "claim"}, program)
    run.folder, run.st = base, st
    run.agent_name = agent_name(f"{base.name} {short_session(session, program in (CODEX_TOOL, OPENCODE_TOOL))}")
    run.gate = gate
    try:
        if option is not None:  # a task on an option: refused unless the option is open
            from . import questionhooks
            try:
                questionhooks.check_option(gate, copy, option, session)
            except questionhooks.hooks.HooksError as e:  # run as `-m gatekeeper.hooks` this file is `__main__`, with its own class
                raise HooksError(str(e)) from None
        elif not gate.down:
            answer = gate.call({"op": "choice", "id": choice})
            if answer is not None and not answer.get("ok") and UNKNOWN_OP in str(answer.get("error")):
                restart_note()
                found = read_choice(copy, choice)
            elif answer is not None and not answer.get("ok"):
                raise HooksError(f"{DISPLAY_NAME} could not look for the part: {answer.get('error')}")  # stand-in words (picks page)
            else:
                found = answer is None or bool(answer.get("found"))
            if not found:
                raise HooksError(f"no part has the id {choice}; the task was not recorded")
        double = option is None and switches.is_on(SWITCH_NO_DOUBLE, copy)
        if double:
            turned = _turned_away(gate, copy, name, run, choice, st, session, program)
            if turned is not None:
                raise turned
        run.register()
        run.register_signin()
        work_id = f"{actions.id_prefix('Work', name)}{secrets.token_hex(4)}"
        outcomes = [add_item(gate, "Work", work_id, {"title": title}),
                    add_link(gate, "SERVES", work_id, choice),
                    add_link(gate, "TOOK", run.agent_id, work_id)]
    except Abandon:
        raise HooksError(f"{DISPLAY_NAME} was asked but did not answer in time; the task may or may not be "  # stand-in words (picks page)
                         "recorded, and nothing was noted. Check again before asking twice") from None
    if gate.down:
        lines = [f"{DISPLAY_NAME} is not running. The task {quoted(title)} was written down "  # stand-in words (picks page)
                 f"({gate.noted} notes) and {DISPLAY_NAME} takes it in the next time it starts."]  # stand-in words (picks page)
    else:
        bad = [o for o in outcomes if not settled(o)]
        if bad:
            raise HooksError(f"{DISPLAY_NAME} did not take the task: {bad[0].get('headline')}: {bad[0].get('reason')}")  # stand-in words (picks page)
        lines = [f"Recorded the task {quoted(title)} under {choice} (3 of 3 steps accepted)."]
    st.data["work"] = {"id": work_id, "title": plain(title, 200), "choice": choice, **({"option": option} if option else {})}
    st.agent("main").pop("view", None)
    if double:  # the branch it claimed on, and (when no session start kept one) its known program's process
        with contextlib.suppress(Exception):
            from . import holdernote, holders
            holders.remember_branch(copy, run.agent_id, choice, holdernote.branch_of(base))
            holders.remember_process(copy, run.agent_id, holders.program_process(known_only=True), replace=False)
    return lines


class TurnedAway(HooksError):
    """A claim on a part another live helper holds (switch `no_double_take`): the message is what the helper hears."""


def _turned_away(gate, copy: Path, name: str, run, choice: str, st, session: str, program: str) -> TurnedAway | None:
    """The claim check (`claimcheck`): None to go on, else the TurnedAway to raise, with its one line recorded. A check
    that cannot read the graph lets the claim go on: it never blocks work on an error."""
    from . import claimcheck
    own = [st.data["work"]["id"]] if isinstance(st.data.get("work"), dict) and st.data["work"].get("id") else []
    try:
        found = claimcheck.check(copy, name, run.agent_id, choice, gate, own)
    except Abandon:
        raise
    except Exception:
        return None
    if found is None:
        return None
    named = session if program in (CODEX_TOOL, OPENCODE_TOOL) else None
    words = claimcheck.statement(found, found.get("title") or "", copy, named)
    with contextlib.suppress(Abandon, Exception):
        run.register()
        claimcheck.record_turn_away(gate, copy, name, run.agent_id, found, choice, found.get("title") or "")
    return TurnedAway(words)


# ---- saying it back ------------------------------------------------------------------------

def read_heard(copy_dir, agent_id: str, version_id: str, hid: str) -> bool:
    """Whether the Agent has heard the version, through Relate's read-only server."""
    from . import sorting
    from .pagedata import ReadOnlyConnection
    conn = ReadOnlyConnection(Path(copy_dir) / "graph")
    try:
        return bool(sorting.run(conn, HEARD_QUERY, {"a": agent_id, "h": hid, "v": version_id}))
    finally:
        conn.close()


# the one question both paths ask: a Heard item the Agent HEARD that is OF the version
HEARD_QUERY = ("MATCH (a:Agent {id: $a})-[:HEARD]->(h:Heard {id: $h})-[:OF]->(v:Version {id: $v}) "
               "RETURN h.id AS id")


def said_path(base, session: str) -> Path:
    """The file of the versions this session has recorded a line for, next to its state file (no lock: lines are
    only appended, and `sayback_ask` only reads it)."""
    state_dir = state_dir_of(program_of(base, session))
    return Path(base) / state_dir / f"{sha16(session)}.said"


def mark_said(base, session: str, version: str) -> None:
    with contextlib.suppress(OSError):
        said_path(base, session).parent.mkdir(parents=True, exist_ok=True)
        with open(said_path(base, session), "a", encoding="utf-8") as f:
            f.write(version.replace("\n", " ") + "\n")


def said_versions(base, session: str) -> set[str]:
    try:
        return set(said_path(base, session).read_text(encoding="utf-8").splitlines())
    except OSError:
        return set()


def submit_say_back(gate, agent: str, sid: str, target: str, text: str, down: str, on_taken=None) -> tuple[bool, list[str]]:
    """The three steps of a say-back line, for a version or an overturn (`target`): the SaidBack item, the SAID link from
    the Agent and the OF link to the target. Returns whether the item was there already and which links this run made;
    raises HooksError when a step is not taken. `on_taken` is called when the item was there already, before the links."""
    steps = (lambda: gate.submit({"action": "add_item", "kind": "SaidBack", "item_id": sid,
                                  "fields": {"line": text}}, note=False),
             lambda: gate.submit({"action": "add_link", "link": "SAID", "from_id": agent, "to_id": sid}, note=False),
             lambda: gate.submit({"action": "add_link", "link": "OF", "from_id": sid, "to_id": target}, note=False))
    item_there, made = False, []  # the item was there already; the links this run made
    for n, step in enumerate(steps):
        outcome = step()
        if outcome is None:
            raise HooksError(down if n == 0 else
                             f"{DISPLAY_NAME} stopped answering part way, so the line may be only partly recorded; nothing was noted. "  # stand-in words (picks page)
                             "Run the command again to finish it")
        if outcome.get("outcome") == "accepted":
            if n:
                made.append(("SAID", "OF")[n - 1])
        elif n == 0 and "taken" in str(outcome.get("reason")):
            item_there = True  # an earlier run made the item; the links are made below if missing
            if on_taken is not None:
                on_taken()
        elif not (n and settled(outcome)):  # a link that is already there counts as done
            raise HooksError(f"{DISPLAY_NAME} did not take the line: {outcome.get('headline')}: {outcome.get('reason')}")  # stand-in words (picks page)
    return item_there, made


def say_back(copy_dir, version: str | None, line: str, folder=None, session: str | None = None,
             overturn: str | None = None, clash: bool = False, options=None, st=None) -> list[str]:
    """Record this session's Agent's own line about a version it has heard: a SaidBack item, the
    SAID link from the Agent and the OF link to the version. With `overturn` (and no version) the line is about
    a person's overturn of one of this Agent's own lines: the same item and SAID link, and the OF link to the
    Overturn (no `Heard` record: an overturn has none). Returns the plain lines to print;
    raises HooksError when nothing was recorded. Nothing is noted when the gatekeeper is down. With `clash`
    the raise follows (`questionhooks.record_raise`); `st` is the session's open state when the caller holds it."""
    if overturn is not None:
        if clash or options:
            raise HooksError("--clash and --option go with --version only, so no line was recorded")
        return say_back_overturn(copy_dir, overturn, line, folder, session)
    text = said_line(line)
    if not text:
        raise HooksError("the line is empty, so no line was recorded")
    ways = _raise_ways(clash, options, copy_dir)
    if len(text) > SAID_MAX:
        raise HooksError(f"the line is {len(text)} characters, longer than the {SAID_MAX} allowed, so no line was recorded")
    base, session = find_session(folder, session, "the line", strict=True)
    copy = Path(copy_dir)
    name = client.copy_name(copy)
    if name is None:
        raise HooksError(f"{copy} is not a copy folder")
    agent = agent_item_id(name, session)
    hid, sid = heard_item_id(name, agent, version), said_item_id(name, agent, version)
    gate = Gate(copy)
    down = f"{DISPLAY_NAME} is not running, so the line was not recorded."  # stand-in words (picks page)
    try:
        answer = gate.call({"op": "heard", "agent": agent, "version": version})
        if gate.down:
            raise HooksError(down)
        if answer is not None and not answer.get("ok") and UNKNOWN_OP in str(answer.get("error")):
            restart_note()
            heard = read_heard(copy, agent, version, hid)
        elif answer is None or not answer.get("ok"):
            raise HooksError(f"{DISPLAY_NAME} could not look for what this helper heard: {(answer or {}).get('error')}")  # stand-in words (picks page)
        else:
            heard = bool(answer.get("heard"))
        if not heard:
            raise HooksError(f"This helper has not heard {version}, so no line was recorded for it.")
        work = _raise_ready(clash, copy, base, session, st)
        item_there, made = submit_say_back(gate, agent, sid, version, text, down,
                                           (lambda: _same_line(copy, sid, text, version)) if clash else None)
        mark_said(base, session, version)  # the line is in the graph now: `sayback_ask` need not ask for it
        if item_there and not made and not clash:
            raise HooksError(f"A line for {version} is already recorded for this helper; it stays as it was.")
        if clash:
            said = ([f'Recorded for {version}: "{text}" (3 of 3 steps accepted)'] if not item_there else
                    [f"Finished the line for {version} that was only partly recorded: the {' and '.join(made)} link "
                     "was missing and is made now; the line already there stays as it was"] if made else [])
            return said + _record_raise(gate, copy, name, agent, sid, version, ways, work, down)
        if item_there:
            return [f"Finished the line for {version} that was only partly recorded: the {' and '.join(made)} link "
                    "was missing and is made now; the line already there stays as it was"]
    except Abandon:
        raise HooksError(f"{DISPLAY_NAME} was asked but did not answer in time; the line may or may not be "  # stand-in words (picks page)
                         "recorded, and nothing was noted. Check again before asking twice") from None
    return [f'Recorded for {version}: "{text}" (3 of 3 steps accepted)']


def say_back_overturn(copy_dir, overturn: str, line: str, folder=None, session: str | None = None) -> list[str]:
    """`say_back` for an overturn: the helper's one line about what a person wrote instead of one of its own lines."""
    text = said_line(line)
    if not text:
        raise HooksError("the line is empty, so no line was recorded")
    if len(text) > SAID_MAX:
        raise HooksError(f"the line is {len(text)} characters, longer than the {SAID_MAX} allowed, so no line was recorded")
    base, session = find_session(folder, session, "the line", strict=True)
    copy = Path(copy_dir)
    name = client.copy_name(copy)
    if name is None:
        raise HooksError(f"{copy} is not a copy folder")
    agent = agent_item_id(name, session)
    sid = said_item_id(name, agent, overturn)
    gate = Gate(copy)
    down = f"{DISPLAY_NAME} is not running, so the line was not recorded."  # stand-in words (picks page)
    try:
        answer = gate.call({"op": "unheard", "agent": agent})
        if gate.down:
            raise HooksError(down)
        if answer is None or not answer.get("ok"):
            raise HooksError(f"{DISPLAY_NAME} could not look for the overturns of this helper's lines: "  # stand-in words (picks page)
                             f"{(answer or {}).get('error')}")
        if not answer.get("say_back_overturn"):
            raise HooksError("This copy cannot record a line about an overturn yet (its kinds or this laptop's helper slip "
                             "lack the pair), so no line was recorded.")
        if overturn not in {o.get("id") for o in (answer.get("view") or {}).get("overturns") or []}:
            raise HooksError(f"{overturn} is not an overturn of a line this helper wrote, so no line was recorded for it.")
        item_there, made = submit_say_back(gate, agent, sid, overturn, text, down)
        if item_there and not made:
            raise HooksError(f"A line for {overturn} is already recorded for this helper; it stays as it was.")
        if item_there:
            return [f"Finished the line for {overturn} that was only partly recorded: the {' and '.join(made)} link "
                    "was missing and is made now; the line already there stays as it was"]
    except Abandon:
        raise HooksError(f"{DISPLAY_NAME} was asked but did not answer in time; the line may or may not be "  # stand-in words (picks page)
                         "recorded, and nothing was noted. Check again before asking twice") from None
    return [f'Recorded for {overturn}: "{text}" (3 of 3 steps accepted)']


# ---- logging a choice ----------------------------------------------------------------------

def session_work(base, session: str) -> str | None:
    """The id of the session's current Work (its latest claim), read from the session's state file;
    None when it has taken no task."""
    try:
        data = json.loads((Path(base) / state_dir_of(program_of(base, session))
                           / f"{sha16(session)}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    work = data.get("work") if isinstance(data, dict) else None
    return work["id"] if isinstance(work, dict) and isinstance(work.get("id"), str) and work["id"] else None


def decide(copy_dir, chose: str, why: str, over: str = "", left_out: bool = False, folder=None,
           session: str | None = None, inner: str = "", key: str | None = None) -> list[str]:
    """Record this session's Agent's own account of one choice: a Decided item, the DECIDED link from the
    Agent and, when the session has a task, the ABOUT link to its Work. Returns the plain lines to print;
    raises HooksError when nothing was recorded. Nothing is noted when the gatekeeper is down."""
    from . import decided
    try:
        chose, why, over = decided.clean_texts(chose, why, over)
    except decided.DecidedError as e:
        raise HooksError(str(e)) from None
    base, session = find_session(folder, session, "the choice", strict=True)
    copy = Path(copy_dir)
    name = client.copy_name(copy)
    if name is None:
        raise HooksError(f"{copy} is not a copy folder")
    agent = agent_item_id(name, session, inner)
    kind = decided.LEFT_OUT if left_out else decided.CHOICE
    did = decided_item_id(name, agent, kind, chose, why if key is None else key, over)  # `key` stands for the why in the id
    work = session_work(base, session)
    gate = Gate(copy)
    down = f"{DISPLAY_NAME} is not running, so the choice was not recorded."  # stand-in words (picks page)
    try:
        answer = gate.call({"op": "may_decide", "agent": agent})
        if gate.down:
            raise HooksError(down)
        if answer is not None and not answer.get("ok") and UNKNOWN_OP in str(answer.get("error")):
            restart_note()
            allowed = decide_allowed(copy)
        elif answer is None or not answer.get("ok"):
            raise HooksError(f"{DISPLAY_NAME} could not say whether a choice may be recorded: {(answer or {}).get('error')}")  # stand-in words (picks page)
        else:
            allowed = bool(answer.get("decided"))
            if allowed and answer.get("agent_exists") is False:
                raise HooksError(f"This helper is not in the team's record yet (no hook has run for session "
                                 f"{plain(session, 60)} here), so no choice was recorded.")
        if not allowed:
            raise HooksError("This copy cannot record a choice yet (its kinds or this laptop's helper slip lack the "
                             "Decided lines), so no choice was recorded.")
        steps = [lambda: gate.submit({"action": "add_item", "kind": "Decided", "item_id": did,
                                      "fields": {"chose": chose, "why": why, "over": over, "type": kind}}, note=False),
                 lambda: gate.submit({"action": "add_link", "link": "DECIDED", "from_id": agent, "to_id": did}, note=False)]
        names = ["DECIDED"]
        if work:
            steps.append(lambda: gate.submit({"action": "add_link", "link": "ABOUT", "from_id": did, "to_id": work}, note=False))
            names.append("ABOUT")
        item_there, made = False, []  # the item was there already; the links this run made
        for n, step in enumerate(steps):
            outcome = step()
            if outcome is None:
                raise HooksError(down if n == 0 else
                                 f"{DISPLAY_NAME} stopped answering part way, so the choice may be only partly recorded; nothing was noted. "  # stand-in words (picks page)
                                 "Run the command again to finish it")
            if outcome.get("outcome") == "accepted":
                if n:
                    made.append(names[n - 1])
            elif n == 0 and "taken" in str(outcome.get("reason")):
                item_there = True  # an earlier run made the item; the links are made below if missing
            elif not (n and settled(outcome)):  # a link that is already there counts as done
                raise HooksError(f"{DISPLAY_NAME} did not take the choice: {outcome.get('headline')}: {outcome.get('reason')}")  # stand-in words (picks page)
        if item_there and not made:
            return ["This choice is already recorded for this helper; it stays as it was (nothing new was recorded)."]
        if item_there and made == ["ABOUT"]:  # the same line again under a later task: the normal case
            return ["This choice is already recorded for this helper; it is now also linked to its current task."]
        if item_there:
            return [f"Finished the choice that was only partly recorded: the {' and '.join(made)} link was missing "
                    "and is made now; the choice already there stays as it was"]
    except Abandon:
        raise HooksError(f"{DISPLAY_NAME} was asked but did not answer in time; the choice may or may not be "  # stand-in words (picks page)
                         "recorded, and nothing was noted. Check again before asking twice") from None
    said = f'"{chose}" because "{why}"' + (f', over "{over}"' if over else "")
    return [f"Recorded {'what was left out' if left_out else 'the choice'}: {said} ({len(steps)} of {len(steps)} steps accepted)"]


def session_choice(base, session: str) -> str | None:
    """The id of the part the session's current task serves (`work.choice` in its state file); None when it has taken no
    task or the task is on an option rather than a part."""
    try:
        data = json.loads((Path(base) / state_dir_of(program_of(base, session))
                           / f"{sha16(session)}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    work = data.get("work") if isinstance(data, dict) else None
    if not isinstance(work, dict) or work.get("option"):
        return None
    choice = work.get("choice")
    return choice if isinstance(choice, str) and choice else None


GIVE_BACK_OFF = "The shared work list is switched off, so the part was not given back."   # stand-in words (picks page)
GIVE_BACK_NO_TASK = "This helper has no current task on a part, so there is no part to give back."   # stand-in words (picks page)
GIVE_BACK_NO_BRANCH = "This working folder is not on a branch, so the part was not given back."   # stand-in words (picks page)
GIVE_BACK_NOTE_AT = "The note must be at {path} in this working folder."   # stand-in words (picks page)
GIVE_BACK_NO_NOTE = ("The state note is not committed on {branch} yet. Write what is finished, what is left in order "   # stand-in words (picks page)
                     "and where the work is at {path}, commit it on this branch, then run the command again.")   # stand-in words (picks page)


def give_back(copy_dir, reason: str, note: str | None = None, folder=None, session: str | None = None) -> list[str]:
    """A helper gives its current part back to the open list (`giveback.record`, by `helper`): the state note it wrote at
    `giveback.note_path(part)` must already be committed on the branch checked out in its working folder. Returns the
    one plain line to print; raises HooksError with one plain line, nothing recorded, when the switch `work_list` is
    off, the session has no task on a part, the folder is not on a branch, the note is missing or not committed, or the
    give-back could not be recorded."""
    from . import giveback
    if not switches.is_on(SWITCH_WORK_LIST, copy_dir):
        raise HooksError(GIVE_BACK_OFF)
    if reason not in giveback.REASONS:
        raise HooksError(f"the reason is one of {', '.join(giveback.REASONS)}")   # stand-in words (picks page)
    base, session = find_session(folder, session, "the give-back", strict=True)
    copy = Path(copy_dir)
    name = client.copy_name(copy)
    if name is None:
        raise HooksError(f"{copy} is not a copy folder")
    part = session_choice(base, session)
    if part is None:
        raise HooksError(GIVE_BACK_NO_TASK)
    path = giveback.note_path(part)
    if note is not None:
        named = Path(os.path.realpath(os.path.expanduser(note) if os.path.isabs(os.path.expanduser(note))
                                      else Path(base) / note))
        if named != Path(os.path.realpath(Path(base) / path)):
            raise HooksError(GIVE_BACK_NOTE_AT.format(path=path))
    branch = git_out(base, "rev-parse", "--abbrev-ref", "HEAD")
    commit = git_out(base, "rev-parse", "HEAD")
    if not branch or branch == "HEAD" or not commit:
        raise HooksError(GIVE_BACK_NO_BRANCH)
    if not giveback.note_on_branch(base, branch, part):
        raise HooksError(GIVE_BACK_NO_NOTE.format(branch=branch, path=path))
    agent = agent_item_id(name, session)
    try:
        if not giveback.agent_holds(copy, agent, part):   # the session's own file says the part; the plan must agree
            raise HooksError(giveback.NOT_HELD)
        gid = giveback.record(copy, part, reason, path, branch, commit, "", by="helper", agent=agent)
    except giveback.GiveBackError as e:
        raise HooksError(str(e)) from None
    except Abandon:
        raise HooksError(f"{DISPLAY_NAME} was asked but did not answer in time; the part may or may not be "  # stand-in words (picks page)
                         "given back, and nothing was noted. Check again before asking twice") from None
    lines = [f"The part {part} is given back to the open list with its note at {path} on {branch}."]   # stand-in words (picks page)
    if switches.is_on(SWITCH_PART_REPORTS, copy):   # the part reports: the note is the report; one that cannot be recorded never undoes the give-back
        from . import partreport
        try:
            text = partreport.read_on_branch(base, branch, path)
            if not text:
                raise partreport.PartReportError("the note could not be read from the branch")   # stand-in words (picks page)
            partreport.record(copy, part, "given-back", text, branch, commit, "", by="helper", agent=agent, giveback_id=gid, note=path)
        except Exception as e:
            lines.append(f"The report of the part was not recorded: {e}")   # stand-in words (picks page)
    return lines


def installed_mode(base, program: str) -> str | None:
    """The mode this working folder's hooks really run in, by the launcher's own rule: the program's local
    entries when they would run `UserPromptSubmit` (`local_entries_work`), else this clone's kit file when the
    shared files are in the folder (`shared_present`); None when neither is there or it cannot be read."""
    try:
        if program == OPENCODE_TOOL:  # no settings file of its own: the plugin reads the kit file at every moment
            found = (read_kit(base) or {}).get("RELATE_MODE")
            return found if found in MODES else None
        codex = program == CODEX_TOOL
        if local_entries_work(base, program, "UserPromptSubmit"):
            found = status_in(base, CODEX_SETTINGS if codex else SETTINGS).get("mode")
        elif shared_present(Path(base), CODEX_SETTINGS if codex else SHARED_SETTINGS):
            found = (read_kit(base) or {}).get("RELATE_MODE")
        else:
            return None
        return found if found in MODES else None
    except Exception:
        return None


def ask_team(copy_dir, words: str, folder=None, session: str | None = None, mode: str | None = None) -> list[str]:
    """Record this session's Agent's question to the team (`talkrecords.record_helper_question`, which holds every
    check) and return the one line to print; raises HooksError with one plain line, nothing recorded, when the
    `talk` switch is off, the session or the gatekeeper is not there, or the copy's kinds or this laptop's slip
    cannot take it. The line says whether the team's answer will be shown: not in `record` mode, which tells a
    helper nothing (`mode` is the hook's own when a hook runs it, else read from the install)."""
    if not talk_on(copy_dir):
        raise HooksError(ASK_TEAM_OFF)
    base, session = find_session(folder, session, "the question", strict=True)
    copy = Path(copy_dir)
    name = client.copy_name(copy)
    if name is None:
        raise HooksError(f"{copy} is not a copy folder")
    from . import talkrecords
    try:
        talkrecords.record_helper_question(copy, agent_item_id(name, session), words, session)
    except talkrecords.TalkRecordError as e:
        raise HooksError(str(e)) from None
    except Abandon:
        raise HooksError(f"{DISPLAY_NAME} was asked but did not answer in time; nothing was recorded") from None  # stand-in words (picks page)
    except Exception as e:  # an older copy or gatekeeper never crashes the helper's command
        raise HooksError(f"the question could not be recorded here ({type(e).__name__}); nothing was recorded") from None
    mode = mode or installed_mode(base, program_of(base, session))
    return [ASK_TEAM_RECORD_ONLY if mode == "record" else ASK_TEAM_DONE if mode else ASK_TEAM_RECORDED]


PIN_REPLY_OFF = "Pins are switched off, so your reply was not recorded."  # stand-in words (picks page)
PIN_REPLY_DONE = "Your reply is recorded. The team sees it with the pin."  # stand-in words (picks page)
PIN_REPLY_RECORD_ONLY = "Your reply is recorded. Nothing is shown back to this session."  # stand-in words (picks page)


def pin_reply(copy_dir, pin: str, line: str, folder=None, session: str | None = None, mode: str | None = None) -> list[str]:
    """Record this session's Agent's reply to a pin it has heard (`pins.record_reply` with the Agent, which holds every
    check on the reply itself): a PinReply item `OF` the pin and a `REPLIED` link from the Agent. Returns the one line to
    print; raises HooksError with one plain line, nothing recorded, when the `pins` switch is off, the reply is empty or
    over 500 characters, the pin was not heard by this helper, or the session or the gatekeeper is not there. In `record`
    mode the line says nothing is shown back (`mode` is the hook's own when a hook runs it, else read from the install)."""
    from . import pins, research
    if not switches.is_on(PINS_SWITCH, copy_dir):
        raise HooksError(PIN_REPLY_OFF)
    text = said_line(line)
    if not text:
        raise HooksError("the reply is empty, so no reply was recorded")
    if len(text) > pins.WORDS_MAX:
        raise HooksError(f"the reply is {len(text)} characters, longer than the {pins.WORDS_MAX} allowed, so no reply was recorded")
    base, session = find_session(folder, session, "the reply", strict=True)
    copy = Path(copy_dir)
    name = client.copy_name(copy)
    if name is None:
        raise HooksError(f"{copy} is not a copy folder")
    agent = agent_item_id(name, session)
    gate = Gate(copy)
    try:
        answer = gate.call({"op": "pin_heard", "agent": agent, "pin": pin})
        if gate.down:
            raise HooksError(f"{DISPLAY_NAME} is not running, so the reply was not recorded.")  # stand-in words (picks page)
        if answer is not None and not answer.get("ok") and UNKNOWN_OP in str(answer.get("error")):
            raise HooksError(f"The running {DISPLAY_NAME} is older than this code; restart `up` so replies to pins can be recorded.")  # stand-in words (picks page)
        if answer is None or not answer.get("ok"):
            raise HooksError(f"{DISPLAY_NAME} could not look for what this helper heard: {(answer or {}).get('error')}")  # stand-in words (picks page)
        if not answer.get("heard"):
            raise HooksError(f"This helper has not heard {plain(pin, 80)}, so no reply was recorded for it.")
    except Abandon:
        raise HooksError(f"{DISPLAY_NAME} was asked but did not answer in time; nothing was recorded") from None  # stand-in words (picks page)
    try:
        found = research.read_items(copy, [agent])
        pins.record_reply(copy, pin=pin, words=text, by=found.get(agent, ("", "helper"))[1] or "helper", agent=agent)
    except pins.PinsError as e:
        raise HooksError(str(e)) from None
    except Exception as e:  # an older copy or gatekeeper never crashes the helper's command
        raise HooksError(f"the reply could not be recorded here ({type(e).__name__}); nothing was recorded") from None
    mode = mode or installed_mode(base, program_of(base, session))
    return [PIN_REPLY_RECORD_ONLY if mode == "record" else PIN_REPLY_DONE]


def _same_line(copy, said_id: str, text: str, version: str) -> None:
    """With `clash` and a line already recorded: refuse, before anything more is recorded, a line that differs."""
    from . import questionhooks
    try:
        questionhooks.check_same_line(copy, said_id, text, version)
    except questionhooks.RaiseError as e:
        raise HooksError(str(e)) from None


def _raise_ways(clash: bool, options, copy_dir) -> list[str]:
    """The cleaned ways of a raise (`questionhooks.clean_options`), checked before anything is recorded."""
    from . import questionhooks
    try:
        return questionhooks.clean_options(clash, options, copy_dir)
    except questionhooks.RaiseError as e:
        raise HooksError(str(e)) from None


def _raise_ready(clash: bool, copy, base, session: str, st) -> str | None:
    """With `clash`: refuse, naming what is missing, when the copy or the slip cannot take a raise; the
    id of this session's Work (None when it has no task). Without it, None."""
    if not clash:
        return None
    from . import questionhooks
    work = questionhooks.session_work(base, session, st)
    try:
        questionhooks.check_raise(copy, work is not None)
    except questionhooks.RaiseError as e:
        raise HooksError(str(e)) from None
    return work


def _record_raise(gate, copy, name: str, agent: str, said_id: str, version: str, ways: list[str], work, down: str) -> list[str]:
    from . import questionhooks
    try:
        return questionhooks.record_raise(gate, copy, name, agent, said_id, version, ways, work, down)
    except questionhooks.RaiseError as e:
        raise HooksError(str(e)) from None


# ---- the hook entries in each working folder's settings file -------------------------------

def worktrees(folder) -> list[Path]:
    """Every working folder of the repo that holds `folder` (just `folder` when it is no repo)."""
    folder = Path(folder).resolve()
    try:
        out = subprocess.run(["git", "-C", str(folder), "worktree", "list", "--porcelain"],
                             capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return [folder]
    found = [Path(line[len("worktree "):]) for line in out.splitlines() if line.startswith("worktree ")]
    found = [p.resolve() for p in found if p.is_dir()]
    return found or [folder]


def exclude_file(folder) -> Path | None:
    try:
        out = subprocess.run(["git", "-C", str(folder), "rev-parse", "--path-format=absolute", "--git-path",
                              "info/exclude"], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None
    return Path(out) if out else None


def read_settings(path: Path) -> tuple[dict, str | None]:
    if not path.exists():
        return {}, None
    text = path.read_text(encoding="utf-8")
    try:
        data = json.loads(text)
    except ValueError:
        raise HooksError(f"{path} is not valid JSON; nothing was changed") from None
    if not isinstance(data, dict):
        raise HooksError(f"{path} is not a JSON object; nothing was changed")
    if not isinstance(data.get("hooks", {}), dict):
        raise HooksError(f"{path} has a hooks entry that is not an object; nothing was changed")
    return data, text


def detect_format(text: str | None) -> tuple:
    """The indent (a number of spaces, a tab, or None for a one-line file) and whether the file
    ended with a newline, so a rewrite keeps the file's own look. A new file gets 2 and a newline."""
    if text is None or text.strip() in ("", "{}"):
        return 2, True if text is None else text.endswith("\n")
    m = re.search(r"\n([ \t]+)\S", text)
    indent = None if m is None else ("\t" if m.group(1).startswith("\t") else len(m.group(1)))
    return indent, text.endswith("\n")


def write_settings(path: Path, data: dict, text: str | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    indent, newline = detect_format(text)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(data, indent=indent) + ("\n" if newline else ""))
    oscompat.replace(tmp, path)


def is_run(handler) -> bool:
    return isinstance(handler, dict) and RUN_MARK in str(handler.get("command", ""))


def is_wait(handler) -> bool:
    return isinstance(handler, dict) and WAIT_MARK in str(handler.get("command", ""))


def is_ours(handler) -> bool:
    return is_run(handler) or is_wait(handler)


def is_shared_ours(handler) -> bool:
    return isinstance(handler, dict) and SHARED_MARK in str(handler.get("command", ""))


def strip_ours(hooks: dict, copy_dir: str | None = None, ours=None) -> int:
    """Remove this program's handlers from a `hooks` object, leaving every other handler, group
    and event as it was. Returns how many handlers went. `ours` says which handlers are ours
    (`is_ours`, the local entries, unless the shared ones are meant: `is_shared_ours`)."""
    ours = ours or is_ours
    removed = 0
    for event in list(hooks):
        groups = hooks[event]
        if not isinstance(groups, list):
            continue
        changed = False
        for group in list(groups):
            handlers = group.get("hooks") if isinstance(group, dict) else None
            if not isinstance(handlers, list):
                continue
            keep = [h for h in handlers if not (ours(h) and (copy_dir is None or f"--copy {shlex.quote(copy_dir)} " in h["command"]))]
            if len(keep) != len(handlers):
                removed += len(handlers) - len(keep)
                changed = True
                if keep:
                    group["hooks"] = keep
                else:
                    groups.remove(group)
        if changed and not groups:
            del hooks[event]  # only an event whose last group we took out; another's empty list stays
    return removed


def claude_hooks(copy_dir, mode: str, person: str, launcher=None) -> dict:
    """The `hooks` entries of a per-folder Claude Code install: the moments, groups, matchers, limits and wake handling.
    `install_one` writes them; the All-Nighter's helpers get them with their own `launcher` (see `hook_command`)."""
    command = hook_command(copy_dir, mode, person, launcher=launcher)
    wake = switches.is_on(SWITCH_WAKE, copy_dir)
    out: dict = {}
    for event in events_for(copy_dir):
        # PreToolUse in every mode (the action classes); outside stop it is asked only for shell and `mcp__` tools
        matcher = "Bash|mcp__.*" if event == "PreToolUse" and mode != "stop" else "*"
        group = {"matcher": matcher, "hooks": [{"type": "command", "command": command, "timeout": event_timeout(event)}]}
        if event in ("SessionStart", "UserPromptSubmit", "Stop", "SessionEnd", "SubagentStop"):
            group = {"hooks": group["hooks"]}
        if wake and event in WAKE_EVENTS:  # in every mode; only with the `wake` switch on, so the switch off adds no launch at a turn's end
            group["hooks"].append(wake_handler(wait_command(copy_dir, mode, person, launcher)))
        out.setdefault(event, []).append(group)
    return out


def install_one(folder: Path, copy_dir, person: str, mode: str) -> str:
    path = folder / SETTINGS
    data, text = read_settings(path)
    marker = folder / STATE_DIR / "install.json"
    if not marker.exists():  # whether the file had a hooks entry before we came, so uninstall can tell
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps({"had_hooks_entry": "hooks" in data}), encoding="utf-8")
    hooks = data.setdefault("hooks", {})
    strip_ours(hooks)
    for event, groups in claude_hooks(copy_dir, mode, person).items():
        hooks.setdefault(event, []).extend(groups)
    write_settings(path, data, text)
    add_excludes(folder, EXCLUDES)
    return f"{folder}: hooks installed ({mode} mode)"


def event_timeout(event: str) -> int:
    """The limit installed for a moment: a session's end is cut short by both programs."""
    return END_TIMEOUT if event == "SessionEnd" else HOOK_TIMEOUT


def add_excludes(folder: Path, lines) -> None:
    ex = exclude_file(folder)
    if ex is not None:
        ex.parent.mkdir(parents=True, exist_ok=True)
        have = ex.read_text(encoding="utf-8").splitlines() if ex.exists() else []
        add = [line for line in lines if line not in have]
        if add:
            with open(ex, "a", encoding="utf-8") as f:
                if have and not ex.read_text(encoding="utf-8").endswith("\n"):
                    f.write("\n")
                f.write("\n".join(add) + "\n")


def excludes_present(folder: Path, lines) -> bool:
    """Whether every one of LINES is in FOLDER's git exclude file."""
    ex = exclude_file(folder)
    if ex is None:
        return True   # no exclude file to hold them (not a git folder): nothing to be missing
    have = ex.read_text(encoding="utf-8").splitlines() if ex.exists() else []
    return all(line in have for line in lines)


def opencode_state_excludes(folder) -> tuple:
    """The exclude line for `.opencode/relate-hooks/` when FOLDER has a file at the plugin's path (committed
    by the owner or written here), whatever switches this run has: a plugin that arrives by `git pull` still
    makes state files there."""
    return OPENCODE_EXCLUDES if opencode_plugin_state(folder) != "absent" else ()


def tracked(folder: Path, rel: Path) -> bool:
    """Whether git tracks this file in this working folder."""
    try:
        return subprocess.run(["git", "-C", str(folder), "ls-files", "--error-unmatch", str(rel)],
                              capture_output=True, text=True).returncode == 0
    except OSError:
        return False


def install_codex_one(folder: Path, copy_dir, person: str, mode: str) -> list[str]:
    """Our entries in `FOLDER/.codex/hooks.json`, merged the way the Claude Code settings are: no
    matcher on any group (Codex runs them for every call)."""
    path = folder / CODEX_SETTINGS
    data, text = read_settings(path)
    marker = folder / CODEX_STATE_DIR / "install.json"
    if not marker.exists():
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps({"had_hooks_entry": "hooks" in data}), encoding="utf-8")
    hooks = data.setdefault("hooks", {})
    strip_ours(hooks)
    command = hook_command(copy_dir, mode, person, CODEX_TOOL)
    for event in events_for(copy_dir, True):  # PreToolUse in every mode: it runs the helper's claim and say-back
        hooks.setdefault(event, []).append(
            {"hooks": [{"type": "command", "command": command, "timeout": event_timeout(event)}]})
    write_settings(path, data, text)
    add_excludes(folder, CODEX_EXCLUDES)
    lines = [f"{folder}: Codex hooks installed ({mode} mode)"]
    if tracked(folder, CODEX_SETTINGS):
        lines.append(f"{folder}: {CODEX_SETTINGS} is tracked by git here, so our entries will show in `git status` there")
    return lines


def uninstall_one(folder: Path, settings: Path = SETTINGS, state_dir: Path = STATE_DIR) -> str:
    """Take out our entries and nothing else. The file is never deleted, an entry or an empty list
    that is not ours is never touched, and the file keeps its own indentation."""
    path = folder / settings
    if not path.exists():
        return f"{folder}: no settings file; nothing to remove"
    data, text = read_settings(path)
    hooks = data.get("hooks", {})
    removed = strip_ours(hooks)
    if removed:
        had = True
        with contextlib.suppress(OSError, ValueError):
            had = json.loads((folder / state_dir / "install.json").read_text(encoding="utf-8"))["had_hooks_entry"]
        if not hooks and not had:
            del data["hooks"]  # we made the entry, so it goes with our last handler
        write_settings(path, data, text)
        (folder / state_dir / "install.json").unlink(missing_ok=True)
    return f"{folder}: removed {removed} hook entries" if removed else f"{folder}: no hook entries of ours"


def parse_entry(handler: dict) -> dict:
    """The copy, mode and person a hook command of ours was installed with."""
    try:
        words = shlex.split(handler["command"])
    except ValueError:
        return {}
    out = {}
    for flag in ("--copy", "--mode", "--person"):
        if flag in words and words.index(flag) + 1 < len(words):
            out[flag[2:]] = words[words.index(flag) + 1]
    return out


def status_in(folder: Path, settings: Path) -> dict:
    try:
        data, _ = read_settings(folder / settings)
    except HooksError:
        return {"folder": str(folder), "installed": False, "problem": "its settings file cannot be read"}
    found = [h for groups in data.get("hooks", {}).values() if isinstance(groups, list)
             for g in groups if isinstance(g, dict) for h in g.get("hooks", []) if is_run(h)]
    if not found:
        return {"folder": str(folder), "installed": False}
    return {"folder": str(folder), "installed": True, **parse_entry(found[0]), "entries": len(found)}


def status_of(folder: Path) -> dict:
    """The Claude Code entries' status (the keys it has always had), under `codex` the same for
    `.codex/hooks.json`, and under `opencode` whether our committed plugin file is there (`installed`) and the
    current copy (`current`)."""
    row = status_in(folder, SETTINGS)
    row["codex"] = {k: v for k, v in status_in(folder, CODEX_SETTINGS).items() if k != "folder"}
    row["opencode"] = opencode_status(folder)
    return row


# ---- the shared hook files and the kit file (`install --shared`) ----------------------------

def git_out(folder, *args) -> str | None:
    try:
        out = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return out.stdout.strip() or None


def common_dir(folder) -> Path | None:
    """The clone's git common folder: shared by every working folder of the clone, made later ones
    included, and never committed."""
    out = git_out(folder, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return Path(out).resolve() if out else None


def kit_quote(value: str) -> str:
    return "'" + value.replace("'", "'\\''") + "'"


def kit_text(copy_dir, mode: str, person: str) -> str:
    """This laptop's kit for this clone, as the lines the launcher reads: RELATE_NAME='value'."""
    src = Path(__file__).resolve().parents[1]
    program = ""
    with contextlib.suppress(Exception):
        from .pagedata import relate_program
        program = str(relate_program())
    values = {"RELATE_PY": sys.executable, "RELATE_SRC": str(src), "RELATE_PROGRAM": program,
              "RELATE_COPY": str(copy_dir), "RELATE_MODE": mode, "RELATE_PERSON": person}
    for name, value in values.items():
        if re.search(r"[\x00-\x1f\x7f]", value):
            raise HooksError(f"{name} holds a control character or a line break; the kit file cannot hold it")
    return ("# This laptop's Relate kit for this clone, written by `python -m gatekeeper.hooks install --shared`.\n"
            "# It stays inside the git folder and is never committed; .relate-hook reads it.\n"
            + "".join(f"{name}={kit_quote(value)}\n" for name, value in values.items()))


def read_kit(folder) -> dict | None:
    """The values in this clone's kit file, or None when it has none (or it cannot be read)."""
    common = common_dir(folder)
    if common is None or not (common / KIT_NAME).is_file():
        return None
    out = {}
    try:
        for line in (common / KIT_NAME).read_text(encoding="utf-8").splitlines():
            if line.startswith("RELATE_") and "=" in line:
                name, raw = line.split("=", 1)
                out[name] = shlex.split(raw)[0] if raw != "''" else ""
    except (OSError, ValueError, IndexError):
        return {}
    return out


def shared_groups(codex: bool, copy_dir=None) -> list[tuple[str, dict]]:
    """Our entries for the shared file: one command each, the same bytes on every laptop and in
    every mode (Claude Code's PreToolUse is always there; the launcher starts Python for it only for a shell or `mcp__` tool outside `stop`)."""
    out = []
    wake = switches.is_on(SWITCH_WAKE, copy_dir)
    for event in events_for(copy_dir, codex):
        command = SHARED_CODEX_COMMAND if codex else (SHARED_CLAUDE_PRE_COMMAND if event == "PreToolUse" else SHARED_CLAUDE_COMMAND)
        handler = {"type": "command", "command": command, "timeout": event_timeout(event)}
        group = {"matcher": "*", "hooks": [dict(handler)]}
        if codex or event in ("SessionStart", "UserPromptSubmit", "Stop", "SessionEnd", "SubagentStop"):
            group = {"hooks": [dict(handler)]}
        if wake and not codex and event in WAKE_EVENTS:
            group["hooks"].append(wake_handler(SHARED_CLAUDE_WAIT_COMMAND))
        out.append((event, group))
    return out


def is_our_statusline(value) -> bool:
    command = str(value.get("command", "")) if isinstance(value, dict) else ""
    return SHARED_MARK in command or STATUSLINE_MARK in command


def statusline_command(copy_dir) -> str:
    """This laptop's status line command (Claude Code, `room`): this kit's own Python started directly, so no launcher
    and no probe runs at each refresh. It names this laptop's paths, which is why it lives only in the local file."""
    src = Path(__file__).resolve().parents[1]
    return (f"PYTHONPATH={shlex.quote(str(src))} DO_NOT_TRACK=1 {shlex.quote(sys.executable)} "
            f"{STATUSLINE_MARK} --copy {shlex.quote(str(copy_dir))}")


def own_status_files(folder: Path) -> list[Path]:
    """The files that can hold a status line of the person's own: the working folder's committed settings, the person's
    `~/.claude/settings.json` and, when Claude Code is pointed at another folder, `$CLAUDE_CONFIG_DIR/settings.json`."""
    found = [folder / SHARED_SETTINGS, Path.home() / ".claude" / "settings.json"]
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        found.append(Path(os.environ["CLAUDE_CONFIG_DIR"]).expanduser() / "settings.json")
    unique = []
    for path in found:
        if path not in unique:
            unique.append(path)
    return unique


def statusline_entry(folder: Path, copy_dir) -> str | None:
    """Our status line in FOLDER's `.claude/settings.local.json` (Claude Code's local project settings, never
    committed; the file is added to the repo's `.git/info/exclude` unless git already ignores it). It goes in only
    when the switch `room` is on, git does not track that file (an exclude line does nothing for a tracked file, so
    ours would be committed over a teammate's own), and neither that file, the shared `.claude/settings.json`, the
    person's own `~/.claude/settings.json` nor `$CLAUDE_CONFIG_DIR/settings.json` has a `statusLine` of its own (a
    file that cannot be read counts as having one); a status line that exists is never replaced or wrapped. With the
    switch off ours is taken out, except from a tracked file, which is never rewritten or deleted. Returns the one
    line to say when something made it skip, else None."""
    path = folder / SETTINGS
    on = switches.is_on(SWITCH_ROOM, copy_dir)
    if tracked(folder, SETTINGS):
        return f"left the status line alone: git tracks {SETTINGS}; room readings from Claude Code stay unknown" if on else None
    try:
        data, text = read_settings(path)
    except (HooksError, OSError):
        return f"left the status line alone: {SETTINGS} cannot be read; room readings from Claude Code stay unknown" if on else None
    if not on:
        if is_our_statusline(data.get("statusLine")):
            statusline_entry_remove(path, data, text)
        return None
    if "statusLine" in data and not is_our_statusline(data["statusLine"]):
        return f"left the status line in {SETTINGS} as it was; room readings from Claude Code need ours, so they stay unknown"
    for other in own_status_files(folder):
        try:
            theirs = json.loads(other.read_text(encoding="utf-8")) if other.exists() else {}
            has = not isinstance(theirs, dict) or "statusLine" in theirs
        except (OSError, ValueError):
            has = True
        if has:
            if is_our_statusline(data.get("statusLine")):
                return statusline_entry_remove(path, data, text)
            return f"left the status line alone: {other} has one (or cannot be read); room readings from Claude Code stay unknown"
    if not ignored(folder, SETTINGS):
        add_excludes(folder, (str(Path("/") / SETTINGS),))
        if not ignored(folder, SETTINGS):  # e.g. a `!.claude/settings.local.json` line in .gitignore wins over our exclude
            return f"left the status line alone: git would not ignore {SETTINGS} here (it holds this laptop's paths); room readings from Claude Code stay unknown"
    entry = {"type": "command", "command": statusline_command(copy_dir)}
    if data.get("statusLine") != entry:
        data["statusLine"] = entry
        write_settings(path, data, text)
    return None


def statusline_sync(project, copy_dir) -> list[str]:
    """Run on every `start` and `join`, whatever else is in place: `statusline_entry` for each working folder of
    PROJECT (ours in when the switch `room` is on and nothing else holds a status line, out when it is off). Returns
    one line for each folder where it changed something or skipped for a reason, none otherwise."""
    out = []
    for f in worktrees(project):
        path = f / SETTINGS
        before = path.read_bytes() if path.exists() else None
        try:
            skipped = statusline_entry(f, copy_dir)
        except OSError as e:
            skipped = f"left the status line alone: {type(e).__name__} on {SETTINGS}"
        after = path.read_bytes() if path.exists() else None
        if skipped:
            out.append(f"{f}: {skipped}")
        elif before != after:
            out.append(f"{f}: {'put our status line in' if switches.is_on(SWITCH_ROOM, copy_dir) else 'took our status line out of'} {SETTINGS}")
    return out


def statusline_entry_remove(path: Path, data: dict, text) -> None:
    """Ours out of the local file when another status line has appeared since (the file goes if nothing else is in it)."""
    del data["statusLine"]
    if data:
        write_settings(path, data, text)
    else:
        path.unlink()
    return None


def merge_shared(path: Path, data: dict, text: str | None, codex: bool, copy_dir=None) -> bool:
    """Our shared entries merged into the file as the local ones are (others kept, ours replaced,
    its own indentation); a Codex file also loses our local entries, which are in the same file.
    Writes only when the file's bytes change; True when it did."""
    hooks = data.setdefault("hooks", {})
    strip_ours(hooks, ours=is_shared_ours)
    if codex:
        strip_ours(hooks)
    for event, group in shared_groups(codex, copy_dir):
        hooks.setdefault(event, []).append(group)
    indent, newline = detect_format(text)
    if text is not None and json.dumps(data, indent=indent) + ("\n" if newline else "") == text:
        return False
    write_settings(path, data, text)
    return True


def remove_excludes(folder: Path, lines) -> None:
    ex = exclude_file(folder)
    if ex is not None and ex.exists():
        have = ex.read_text(encoding="utf-8").splitlines()
        keep = [line for line in have if line not in lines]
        if keep != have:
            ex.write_text("".join(line + "\n" for line in keep), encoding="utf-8")


def remove_local_codex(folder: Path) -> str | None:
    """Our local entries out of `FOLDER/.codex/hooks.json`; the file goes when nothing else is left in it
    and git does not track it. None when it held none of ours (or cannot be read)."""
    path = folder / CODEX_SETTINGS
    if not path.exists():
        return None
    try:
        data, text = read_settings(path)
    except HooksError:
        return None
    hooks = data.get("hooks", {})
    removed = strip_ours(hooks)
    if not removed:
        return None
    marker = folder / CODEX_STATE_DIR / "install.json"
    had = True
    with contextlib.suppress(OSError, ValueError):
        had = bool(json.loads(marker.read_text(encoding="utf-8"))["had_hooks_entry"])
    if not hooks and not had:
        del data["hooks"]
    marker.unlink(missing_ok=True)
    if data in ({}, {"hooks": {}}) and not tracked(folder, CODEX_SETTINGS):
        path.unlink()  # nothing of anyone's is left in it, and an untracked copy would block a merge
        return f"{folder}: removed {removed} local Codex entries and deleted {CODEX_SETTINGS} (nothing else was in it)"
    write_settings(path, data, text)
    return f"{folder}: removed {removed} local Codex entries"


def ignored(folder: Path, rel: Path) -> bool:
    try:
        return subprocess.run(["git", "-C", str(folder), "check-ignore", "-q", str(rel)],
                              capture_output=True).returncode == 0
    except OSError:
        return False


def opencode_plugin_state(folder) -> str:
    """The committed OpenCode plugin in FOLDER: `current` (the bytes of `opencode/relate.ts`), `older` (ours, by its
    first line, but other bytes), `foreign` (a file of that name that is not ours) or `absent`."""
    path = Path(folder) / OPENCODE_PLUGIN_PATH
    try:
        have = path.read_bytes()
    except OSError:
        return "foreign" if path.exists() else "absent"
    if have == OPENCODE_PLUGIN_SOURCE.read_bytes():
        return "current"
    return "older" if have.startswith(OPENCODE_PLUGIN_MARK.encode("utf-8")) else "foreign"


def opencode_plugin_current(folder) -> bool:
    """Whether FOLDER holds our OpenCode plugin and it is the current copy (what `install --shared --opencode` writes)."""
    return opencode_plugin_state(folder) == "current"


def opencode_status(folder: Path) -> dict:
    """The OpenCode plugin's row for `status_of`: `installed` (ours is there, current or not), `current`, and its path."""
    state = opencode_plugin_state(folder)
    return {"installed": state in ("current", "older"), "current": state == "current", "path": str(OPENCODE_PLUGIN_PATH)}


def uninstall_opencode(folder: Path) -> list[str]:
    """Our OpenCode plugin file (only when it is ours) and our exclude line out of FOLDER; every other file in
    `.opencode/` stays, and a folder that is empty once ours is gone goes too."""
    out = []
    if opencode_plugin_state(folder) in ("current", "older"):
        (folder / OPENCODE_PLUGIN_PATH).unlink()
        for d in (folder / OPENCODE_PLUGIN_PATH.parent, folder / OPENCODE_PLUGIN_PATH.parent.parent):
            with contextlib.suppress(OSError):
                d.rmdir()  # only when nothing else is in it
        # stand-in words (picks page)
        out.append(f"{folder}: deleted {OPENCODE_PLUGIN_PATH}")
    elif opencode_plugin_state(folder) == "foreign":
        # stand-in words (picks page)
        out.append(f"{folder}: left {OPENCODE_PLUGIN_PATH} (it is not ours)")
    remove_excludes(folder, OPENCODE_EXCLUDES)
    return out


def write_opencode_plugin(folder) -> list[str]:
    """Only the OpenCode plugin file (a byte copy of `opencode/relate.ts`, when it is not the current copy) and
    our exclude line in FOLDER, nothing of the shared Claude Code files; what `join` writes where the project
    has no plugin. A file there that is not ours is refused."""
    folder = Path(folder)
    if opencode_plugin_state(folder) == "foreign":
        # stand-in words (picks page)
        raise HooksError(f"{folder / OPENCODE_PLUGIN_PATH} is a file that is not ours; move it away or delete it first")
    out = []
    if opencode_plugin_state(folder) != "current":
        plugin = folder / OPENCODE_PLUGIN_PATH
        plugin.parent.mkdir(parents=True, exist_ok=True)
        plugin.write_bytes(OPENCODE_PLUGIN_SOURCE.read_bytes())
        # stand-in words (picks page)
        out.append(f"{folder}: wrote {OPENCODE_PLUGIN_PATH}")
    add_excludes(folder, OPENCODE_EXCLUDES)
    return out


def install_shared(folder, copy_dir, person: str, mode: str, codex: bool, opencode: bool = False) -> list[str]:
    """`install --shared`: the launcher and the shared settings files in FOLDER (the person commits
    them), this clone's kit file in the git common folder, and our local entries out of every
    existing working folder, so no moment runs twice. With `opencode`, the OpenCode plugin
    `.opencode/plugins/relate.ts` is one more committed file (a byte copy of `opencode/relate.ts`); OpenCode
    loads a project's plugins with no approval step, and the plugin reads this clone's kit file."""
    folder, copy_dir = Path(folder).resolve(), Path(copy_dir).resolve()
    top = git_out(folder, "rev-parse", "--show-toplevel")
    common = common_dir(folder)
    if top is None or common is None:
        raise HooksError(f"{folder} is not in a git repo; the shared hook files need one")
    if Path(top).resolve() != folder:
        raise HooksError(f"{folder} is not the top of a working folder (that is {top}); run it there")
    kit = kit_text(copy_dir, mode, person)
    claude_data, claude_text = read_settings(folder / SHARED_SETTINGS)  # refuse before changing anything
    codex_data, codex_text = read_settings(folder / CODEX_SETTINGS) if codex else ({}, None)
    if opencode and opencode_plugin_state(folder) == "foreign":
        # stand-in words (picks page)
        raise HooksError(f"{folder / OPENCODE_PLUGIN_PATH} is a file that is not ours; move it away or delete it first")
    out = []
    launcher = folder / LAUNCHER_PATH
    launcher.parent.mkdir(parents=True, exist_ok=True)
    if not launcher.exists() or launcher.read_bytes() != LAUNCHER.encode("utf-8"):
        launcher.write_bytes(LAUNCHER.encode("utf-8"))
        out.append(f"{folder}: wrote {LAUNCHER_PATH}")
    launcher.chmod(0o755)
    # the line endings git keeps for the launchers go in on every system (a Windows teammate clones what a Mac owner
    # committed); the .cmd form only on Windows
    extras = launcher_win.write_extras(folder) if oscompat.IS_WINDOWS else launcher_win.write_attribute_lines(folder)
    out += extras[0]
    if is_our_statusline(claude_data.get("statusLine")):
        del claude_data["statusLine"]  # an earlier install put it in the committed file; it lives in the local file now
    if merge_shared(folder / SHARED_SETTINGS, claude_data, claude_text, False, copy_dir):
        out.append(f"{folder}: merged our entries into {SHARED_SETTINGS}")
    for f in worktrees(folder):
        try:
            skipped = statusline_entry(f, copy_dir)
        except OSError as e:  # the status line is extra: never stop the install for it
            skipped = f"left the status line alone: {type(e).__name__} on {SETTINGS}"
        if skipped:
            out.append(f"{f}: {skipped}")
    if codex and merge_shared(folder / CODEX_SETTINGS, codex_data, codex_text, True, copy_dir):
        out.append(f"{folder}: merged our entries into {CODEX_SETTINGS}")
    if codex:
        (folder / CODEX_STATE_DIR / "install.json").unlink(missing_ok=True)
    kit_file = common / KIT_NAME
    changed = not kit_file.exists() or kit_file.read_text(encoding="utf-8") != kit
    fd, tmp = tempfile.mkstemp(dir=common, prefix=".tmp-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(kit)
    oscompat.replace(tmp, kit_file)
    out.append(f"{folder}: {'wrote' if changed else 'kept'} this clone's kit file {kit_file} ({mode} mode)")
    if opencode:
        out += write_opencode_plugin(folder)
    add_excludes(folder, (str(Path("/") / STATE_DIR) + "/",) + ((str(Path("/") / CODEX_STATE_DIR) + "/",) if codex else ())
                 + opencode_state_excludes(folder))
    if codex:
        remove_excludes(folder, ("/.codex/hooks.json",))
    for f in worktrees(folder):
        # our local Claude Code entries go only where the shared file is there to take over: a working
        # folder on an older commit keeps them (they never block a merge, and they win over the launcher)
        try:
            if (f / SETTINGS).exists() and (f == folder or shared_present(f, SHARED_SETTINGS)):
                line = uninstall_one(f)
                if "no hook entries" not in line:
                    out.append(line)
        except (HooksError, OSError) as e:  # a file that cannot be read is left; the install carries on
            out.append(f"{f}: left {SETTINGS} as it was ({e})")
        if codex and f != folder:
            line = remove_local_codex(f)
            if line:
                out.append(line)
            if (f / CODEX_SETTINGS).exists() and not tracked(f, CODEX_SETTINGS):
                out.append(f"warning: {f}/{CODEX_SETTINGS} stays here, untracked, with entries that are not ours; "
                           "a merge of the committed file will be refused there until they move their entries")
    files = [str(LAUNCHER_PATH), str(SHARED_SETTINGS)] + ([str(CODEX_SETTINGS)] if codex else []) \
        + ([str(OPENCODE_PLUGIN_PATH)] if opencode else [])
    files += extras[1]
    for rel in files:
        if ignored(folder, Path(rel)):
            out.append(f"warning: git ignores {rel} here, so it cannot be committed; take it out of the ignore list")
    # stand-in words (picks page)
    out.append(f"commit these {len(files)} files: {', '.join(files)}")
    # stand-in words (picks page)
    out.append("then get them onto the remote's default branch (for example main): a working folder Claude Code makes "
               "with --worktree starts from the remote's default branch, so until the files are there it has no hooks")
    out.append("Every working folder made from a commit that has them gets the hooks with nothing else done; "
               "a working folder on an older commit gets them when it merges that commit. A teammate without "
               "this kit is not affected: the launcher does nothing where no kit file is.")
    out.append(f"installed shared hooks for {mode} mode; a mode change rewrites only this clone's kit file, "
               "never the shared files")
    if codex:
        out.append("Codex runs these hooks only after a person approves them: open Codex in this folder, trust "
                   "the folder when asked, then type /hooks and trust each Relate hook. The command line is the "
                   "same in every mode, so a mode change needs no new approval.")
    if opencode:
        # stand-in words (picks page)
        out.append(OPENCODE_NOTE.format(plugin=OPENCODE_PLUGIN_PATH))
    return out


def refuse_below_top(folder) -> None:
    """A shared install is undone at the top of its working folder: from a subfolder the kit file
    would go and the committed entries stay, so say so and change nothing."""
    top = git_out(folder, "rev-parse", "--show-toplevel")
    common = common_dir(folder)
    if top is None or Path(top).resolve() == Path(folder).resolve():
        return
    if (common is not None and (common / KIT_NAME).exists()) or (Path(top) / LAUNCHER_PATH).exists():
        raise HooksError(f"{Path(folder).resolve()} is not the top of a working folder (that is {top}); "
                         "undo the shared hooks there")


def uninstall_shared(folder) -> list[str]:
    """Our entries out of FOLDER's shared files (a file left with nothing in it goes), `.relate-hook`
    when its bytes are what install wrote, and this clone's kit file."""
    folder = Path(folder).resolve()
    out = []
    for rel in (SHARED_SETTINGS, CODEX_SETTINGS):
        path = folder / rel
        if not path.exists():
            continue
        try:
            data, text = read_settings(path)
        except HooksError as e:  # a file that cannot be read is not known to hold ours: leave it
            out.append(f"{folder}: left {rel} as it was ({e})")
            continue
        hooks = data.get("hooks", {})
        removed = strip_ours(hooks, ours=is_shared_ours)
        if is_our_statusline(data.get("statusLine")):
            del data["statusLine"]
            removed += 1
        if not removed:
            continue
        if not hooks:
            data.pop("hooks", None)
        if data:
            write_settings(path, data, text)
            out.append(f"{folder}: removed {removed} shared entries from {rel}")
        else:
            path.unlink()
            out.append(f"{folder}: removed {removed} shared entries and deleted {rel} (nothing else was in it)")
    for f in worktrees(folder):  # our status line in each working folder's local file
        local = f / SETTINGS
        if tracked(f, SETTINGS):
            continue  # a file git tracks is never rewritten or deleted
        try:
            data, text = read_settings(local) if local.exists() else ({}, None)
        except (HooksError, OSError):
            continue
        if is_our_statusline(data.get("statusLine")):
            statusline_entry_remove(local, data, text)
            out.append(f"{f}: removed our status line from {SETTINGS}")
    launcher = folder / LAUNCHER_PATH
    if launcher.exists():
        text = launcher.read_bytes()
        if oscompat.IS_WINDOWS:
            text = text.replace(b"\r\n", b"\n")  # a Windows checkout may hold CRLF
        if text == LAUNCHER.encode("utf-8"):
            launcher.unlink()
            out.append(f"{folder}: deleted {LAUNCHER_PATH}")
        else:
            out.append(f"{folder}: left {LAUNCHER_PATH} (its text is not what install wrote)")
    if oscompat.IS_WINDOWS:
        out += launcher_win.remove_extras(folder)
    plugin_there = opencode_plugin_state(folder) in ("current", "older")
    out += uninstall_opencode(folder)
    common = common_dir(folder)
    if common is not None and (common / KIT_NAME).exists():
        (common / KIT_NAME).unlink()
        out.append(f"{folder}: removed this clone's kit file {common / KIT_NAME}")
    if out and any("deleted" in line or "removed" in line for line in out):
        # stand-in words (picks page)
        out.append("commit the removal: " + ", ".join(str(r) for r in (LAUNCHER_PATH, SHARED_SETTINGS, CODEX_SETTINGS)
                                                       + ((OPENCODE_PLUGIN_PATH,) if plugin_there else ())))
    return out


def local_entries_work(folder, program: str, event: str | None = None, wait: bool = False) -> bool:
    """Whether the folder's own local entries for this program would run this moment (`event`; any moment
    when none is given): one of ours under that event whose python and `src` folder are there. The launcher
    steps aside only then, so a broken local entry (a removed checkout), or an older local install that has no
    entry for this moment (no before-a-tool-call entry in `record` or `tell`), never leaves the moment with
    nobody running it."""
    try:
        data, _ = read_settings(Path(folder) / (CODEX_SETTINGS if program == CODEX_TOOL else SETTINGS))
    except (HooksError, OSError):
        return False
    for name, groups in data.get("hooks", {}).items():
        if event is not None and name != event:
            continue
        for g in groups if isinstance(groups, list) else []:
            for h in g.get("hooks", []) if isinstance(g, dict) and isinstance(g.get("hooks"), list) else []:
                if not (is_wait(h) if wait else is_run(h)):
                    continue
                try:
                    words = shlex.split(h["command"])
                except ValueError:
                    continue
                src = next((w[len("PYTHONPATH="):] for w in words if w.startswith("PYTHONPATH=")), "")
                rest = [w for w in words if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", w)]
                if rest and src and os.access(rest[0], os.X_OK) and (Path(src) / "gatekeeper").is_dir():
                    return True
    return False


def shared_present(folder: Path, settings: Path) -> bool:
    try:
        data, _ = read_settings(folder / settings)
    except HooksError:
        return False
    return any(is_shared_ours(h) for groups in data.get("hooks", {}).values() if isinstance(groups, list)
               for g in groups if isinstance(g, dict) for h in g.get("hooks", []))


def write_kit(folder, copy_dir, person: str, mode: str) -> str:
    """Only this clone's kit file (the git common folder's `relate-kit.env`), as `install_shared` writes it,
    and the state folder's exclude line; the shared files are left as they are. The kit file's path."""
    folder, copy_dir = Path(folder).resolve(), Path(copy_dir).resolve()
    common = common_dir(folder)
    if common is None:
        raise HooksError(f"{folder} is not in a git repo; the kit file needs one")
    kit = kit_text(copy_dir, mode, person)
    kit_file = common / KIT_NAME
    fd, tmp = tempfile.mkstemp(dir=common, prefix=".tmp-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(kit)
    oscompat.replace(tmp, kit_file)
    add_excludes(folder, (str(Path("/") / STATE_DIR) + "/",) + opencode_state_excludes(folder))
    return str(kit_file)


def shared_current(folder: Path, settings: Path, codex: bool, copy_dir=None) -> bool:
    """Whether the shared settings file holds exactly our current groups for every moment (what
    `shared_groups` writes, timeouts included) and no other group of ours."""
    try:
        data, _ = read_settings(folder / settings)
    except HooksError:
        return False
    hooks = data.get("hooks", {})
    want: dict[str, list] = {}
    for event, group in shared_groups(codex, copy_dir):
        want.setdefault(event, []).append(group)
    for event in set(hooks) | set(want):
        groups = hooks.get(event, [])
        ours = [g for g in groups if isinstance(g, dict) and any(is_shared_ours(h) for h in g.get("hooks", []))] \
            if isinstance(groups, list) else []
        if ours != want.get(event, []):
            return False
    return True


def shared_status(folders: list[Path]) -> list[str]:
    """Per working folder: covered by local entries, by the shared files with this clone's kit file,
    or not at all (OpenCode: by its committed plugin with the kit file). Nothing when the repo has no
    shared files, no plugin and no kit file."""
    kit = read_kit(folders[0]) if folders else None
    rows = []
    for f in folders:
        local = status_of(f)
        rows.append((f, ((local["installed"], shared_present(f, SHARED_SETTINGS)),
                         (local["codex"]["installed"], shared_present(f, CODEX_SETTINGS))),
                     local["opencode"]["installed"]))
    if kit is None and not any(sh or oc for _, pair, oc in rows for _, sh in pair):
        return []
    out = []
    for f, pair, oc in rows:
        parts = []
        for name, (loc, sh) in zip(("Claude Code", "Codex"), pair):
            if loc and sh:
                parts.append(f"{name}: local entries run (the shared files are here too; the launcher steps aside)")
            elif loc:
                parts.append(f"{name}: local entries")
            elif sh and kit is not None:
                parts.append(f"{name}: the shared files with this clone's kit file")
            elif sh:
                parts.append(f"{name}: the shared files are here but this clone has no kit file, so they do nothing")
        if oc and kit is not None:
            # stand-in words (picks page)
            parts.append("OpenCode: the plugin with this clone's kit file")
        elif oc:
            # stand-in words (picks page)
            parts.append("OpenCode: the plugin is here but this clone has no kit file, so it does nothing")
        out.append(f"{f}: covered by " + "; ".join(parts) if parts else f"{f}: not covered")
    out.append("this clone's kit file: " + (f"yes ({kit.get('RELATE_MODE')} mode, copy {kit.get('RELATE_COPY')}, "
                                             f"person {kit.get('RELATE_PERSON')})" if kit else "none"))
    return out


# ---- the command line ----------------------------------------------------------------------

def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog=f"python -m {MODULE}")
    sub = p.add_subparsers(dest="cmd", required=True)
    sl = sub.add_parser("statusline", help="Claude Code's status line command: its JSON on stdin; writes the room file, prints one line")
    sl.add_argument("--copy", required=True)
    r = sub.add_parser("run", help="one hook moment, the hook's JSON on stdin")
    r.add_argument("--copy", required=True)
    r.add_argument("--mode", choices=MODES, required=True)
    r.add_argument("--person", default="")
    r.add_argument("--program", choices=RUN_PROGRAMS, default=TOOL)
    r.add_argument("--via-shared", metavar="FOLDER",
                   help="run by the shared launcher: do nothing when FOLDER's local entries work and run this moment")
    w = sub.add_parser("wait", help="the waiting hook of `wake`: wakes an idle Claude Code session (exit code 2) when a record for it comes")
    w.add_argument("--copy", required=True)
    w.add_argument("--mode", choices=MODES, required=True)
    w.add_argument("--person", default="")
    w.add_argument("--program", choices=(TOOL, OPENCODE_TOOL), default=TOOL)
    w.add_argument("--via-shared", metavar="FOLDER", help="run by the shared launcher: do nothing when FOLDER's local entries run the waiter")
    c = sub.add_parser("claim", help="take a task: a Work that serves a part")
    c.add_argument("--copy", required=True)
    only = c.add_mutually_exclusive_group(required=True)
    only.add_argument("--choice")
    only.add_argument("--option", help="an option of an open question, instead of a part")
    c.add_argument("--session")
    c.add_argument("--folder")
    c.add_argument("title")
    sb = sub.add_parser("say-back", help="record this helper's own line about a version it has heard")
    sb.add_argument("--copy", required=True)
    which = sb.add_mutually_exclusive_group(required=True)
    which.add_argument("--version")
    which.add_argument("--overturn", help="a person's overturn of one of this helper's own lines, by its id")
    sb.add_argument("--session")
    sb.add_argument("--folder")
    sb.add_argument("--clash", action="store_true", help="also raise a clash: this change clashes with this helper's work")
    sb.add_argument("--option", action="append", help="a way the team could go (up to 3, with --clash)")
    sb.add_argument("line")
    d = sub.add_parser("decide", help="record this helper's own one-line account of a choice it made")
    d.add_argument("--copy", required=True)
    d.add_argument("--chose", required=True)
    d.add_argument("--why", required=True)
    d.add_argument("--over", default="")
    d.add_argument("--left-out", action="store_true", help="the choice is something made smaller than what was asked")
    d.add_argument("--session")
    d.add_argument("--folder")
    from . import research
    a = sub.add_parser("ask-team", help="ask the team a question; the answer is shown to this helper at a later step, once someone answers")
    a.add_argument("--copy", required=True)
    a.add_argument("--session")
    a.add_argument("--folder")
    a.add_argument("words")
    pr = sub.add_parser("pin-reply", help="reply to a pin this helper has heard")
    pr.add_argument("--copy", required=True)
    pr.add_argument("--pin", required=True)
    pr.add_argument("--session")
    pr.add_argument("--folder")
    pr.add_argument("line")
    from . import designhooks
    designhooks.add_arguments(sub)
    gb = sub.add_parser("give-back", help="give this helper's part back to the open list, with its committed state note (switch work_list)")  # stand-in words (picks page)
    gb.add_argument("--copy", required=True)
    gb.add_argument("--reason", required=True, choices=("near", "ended", "cap"))
    gb.add_argument("--note", help="the state note's path (it must be the part's note path in this working folder)")  # stand-in words (picks page)
    gb.add_argument("--session")
    gb.add_argument("--folder")
    research.add_arguments(sub)
    i = sub.add_parser("install", help="write the hook entries into each working folder of the repo")
    i.add_argument("folder")
    i.add_argument("--copy", required=True)
    i.add_argument("--person", required=True)
    i.add_argument("--mode", choices=MODES, required=True)
    i.add_argument("--codex", action="store_true", help="also write the entries into .codex/hooks.json")
    # stand-in words (picks page)
    i.add_argument("--opencode", action="store_true",
                   help="with --shared: also write the OpenCode plugin .opencode/plugins/relate.ts (the person commits it)")
    i.add_argument("--shared", action="store_true",
                   help="shared files the person commits (.relate-hook, .claude/settings.json) and this clone's kit file")
    u = sub.add_parser("uninstall", help="remove this program's entries only")
    u.add_argument("folder")
    s = sub.add_parser("status", help="which working folders of the repo have the hooks")
    s.add_argument("folder")
    words = list(sys.argv[1:] if argv is None else argv)
    if words[:1] == ["wait"]:  # argparse ends a wrong command line with code 2, which Claude Code reads as "wake": the waiter's never do
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                args = p.parse_args(words)
        except BaseException:
            return 0
    else:
        args = p.parse_args(argv)
    if args.cmd == "run":
        try:
            stdin_text = sys.stdin.read()
            if args.via_shared:
                try:
                    event = json.loads(stdin_text).get("hook_event_name")
                except (ValueError, AttributeError):
                    event = None
                if local_entries_work(args.via_shared, args.program, event if isinstance(event, str) else None):
                    return 0
            out = run_hook(args.copy, args.mode, args.person, stdin_text, args.program)
            if out:
                print(json.dumps(out))
        except BaseException as e:  # a hook never fails the work, whatever happens
            print(f"hooks: {type(e).__name__}", file=sys.stderr)
        return 0
    if args.cmd == "statusline":
        from . import room
        try:
            if not switches.is_on(SWITCH_ROOM, args.copy):
                return 0  # the switch is off: nothing is written and nothing is printed
            print(room.statusline(sys.stdin.read(), args.copy))
        except BaseException as e:  # a status line never fails the work
            print(f"hooks: {type(e).__name__}", file=sys.stderr)
        return 0
    if args.cmd == "wait":
        return wait_main(args)
    if args.cmd in ("note", "note-link"):
        return research.run_command(args)
    try:
        if args.cmd == "claim":
            for line in claim(args.copy, args.choice or args.option, args.title, args.folder, args.session, args.option):
                print(line)
            return 0
        if args.cmd == "say-back":
            for out_line in say_back(args.copy, args.version, args.line, args.folder, args.session,
                                      args.overturn, args.clash, args.option):
                print(out_line)
            return 0
        if args.cmd == "ask-team":
            for out_line in ask_team(args.copy, args.words, args.folder, args.session):
                print(out_line)
            return 0
        if args.cmd == "pin-reply":
            for out_line in pin_reply(args.copy, args.pin, args.line, args.folder, args.session):
                print(out_line)
            return 0
        if args.cmd in ("design-start", "design-done"):
            from . import designhooks
            return designhooks.cli(args.cmd, args)
        if args.cmd == "give-back":
            for out_line in give_back(args.copy, args.reason, args.note, args.folder, args.session):
                print(out_line)
            return 0
        if args.cmd == "decide":
            for out_line in decide(args.copy, args.chose, args.why, args.over, args.left_out, args.folder, args.session):
                print(out_line)
            return 0
        folders = worktrees(args.folder)
        if args.cmd == "install":
            if not (Path(args.copy) / "copy.toml").is_file():
                raise HooksError(f"{args.copy} is not a copy folder")
            if args.opencode and not args.shared:
                # stand-in words (picks page)
                raise HooksError("--opencode needs --shared: the OpenCode plugin reads only this clone's kit file, "
                                 "which `install --shared` writes")
            if args.shared:
                for line in install_shared(args.folder, args.copy, args.person, args.mode, args.codex, args.opencode):
                    print(line)
                return 0
            for f in folders:
                read_settings(f / SETTINGS)  # refuse before changing anything
                if args.codex:
                    read_settings(f / CODEX_SETTINGS)
            for f in folders:
                print(install_one(f, Path(args.copy).resolve(), args.person, args.mode))
                if args.codex:
                    for line in install_codex_one(f, Path(args.copy).resolve(), args.person, args.mode):
                        print(line)
            print(f"installed in {len(folders)} of {len(folders)} working folders")
            if args.codex:
                print(CODEX_APPROVE)
        elif args.cmd == "uninstall":
            refuse_below_top(args.folder)
            for f in folders:
                read_settings(f / SETTINGS)
            for line in uninstall_shared(args.folder):
                print(line)
            for f in folders:
                print(uninstall_one(f))
                if (f / CODEX_SETTINGS).exists():
                    try:
                        print("Codex " + uninstall_one(f, CODEX_SETTINGS, CODEX_STATE_DIR))
                    except HooksError as e:  # a file that cannot be read is not known to hold ours: leave it
                        print(f"Codex {f}: {e}")
            print(f"checked {len(folders)} of {len(folders)} working folders")
        else:
            rows = [status_of(f) for f in folders]
            for row in rows:
                if row["installed"]:
                    print(f"{row['folder']}: hooks installed ({row.get('mode')} mode, copy {row.get('copy')}, "
                          f"person {row.get('person')}, {row['entries']} entries)")
                else:
                    print(f"{row['folder']}: no hooks" + (f" ({row['problem']})" if row.get("problem") else ""))
            for row in rows:
                cx = row["codex"]
                if cx["installed"]:
                    print(f"{row['folder']}: Codex hooks installed ({cx.get('mode')} mode, copy {cx.get('copy')}, "
                          f"person {cx.get('person')}, {cx['entries']} entries)")
            for row in rows:
                oc = row["opencode"]
                if oc["installed"]:
                    # stand-in words (picks page)
                    print(f"{row['folder']}: OpenCode plugin installed ({'current' if oc['current'] else 'an older copy'})")
            print(f"{sum(1 for r_ in rows if r_['installed'])} of {len(rows)} working folders have the hooks")
            print(f"Codex: {sum(1 for r_ in rows if r_['codex']['installed'])} of {len(rows)} working folders have the hooks")
            # stand-in words (picks page)
            print(f"OpenCode: {sum(1 for r_ in rows if r_['opencode']['installed'])} of {len(rows)} working folders have the plugin")
            for line in shared_status(folders):
                print(line)
        return 0
    except HooksError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
