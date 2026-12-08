"""Room readings: how much room each laptop's own Claude Code and Codex sign-ins have left (docs/room.md).

The contract between the pieces, written as stubs by the seam build and filled in by the builders:

- the readers (`read_codex`, `read_claude`, `coarse`, `status_file`, `statusline`) read local files on the
  laptop and nothing else;
- `up` writes `coarse`'s records as `Room` items through the gatekeeper (`always_on.room_tick`), only when a
  reading changes and at most every `EVERY_SECONDS`;
- `for_assign` turns the plan's readings into the `laptops` input of `handout.assign`.

Only a coarse reading ever leaves the laptop: `tool`, `reading`, `left` and `at`. No sign-in, token, key, path
or file content is read into a record, written to the plan or put in a message. `resets_at` stays on the laptop
(it is a reader's output for `coarse`, never a field of a `Room`).

A reading is a dict `{"tool": "claude" | "codex", "reading": "room" | "near" | "unknown", "left": 0 to 100 or
None, "at": UTC time text, "resets_at": UTC time text or None}`. `at` of a written `Room` is the gatekeeper's own time (a writer cannot set it), so it is the time of writing. Times are `2026-12-08T17:00:00Z` text, the
form every `at` in the plan has; `now` is a timezone-aware `datetime` in UTC.

This module imports nothing heavy at load: a hook run imports `hooks`, which reads `SLIP_LINES` from here
(tests/test_fast_hooks.py). Everything else is imported inside the functions that need it."""

KIND = "Room"
FIELDS = ("tool", "reading", "left", "at")
LINK = "READ_ROOM"

# the slip lines the laptop's helper needs to record a reading
SLIP_LINES = (
    f"add {KIND} ({', '.join(FIELDS)})",
    f"link Agent {LINK} {KIND}")

TOOLS = ("claude", "codex")
READINGS = ("room", "near", "unknown")

NEAR_BELOW = 10      # a percent left below this is "near"
STALE_HOURS = 12     # a source written longer ago than this reads "unknown"
EVERY_SECONDS = 300  # `up` looks at most this often, and writes only a changed reading

NO_KINDS = "This copy's kinds have no room readings yet; ./start offers the upgrade."
NO_SLIP = "This laptop's helper slip does not allow room readings yet; ./start offers a newer one."


def read_codex(codex_home, now) -> dict:
    """Codex's room from its own session files under `codex_home` (`CODEX_HOME`, default `~/.codex`):
    the newest `token_count` event in `sessions/**/rollout-*.jsonl` carries `rate_limits.primary` and
    `.secondary` with `used_percent`, `window_minutes` and `resets_at`, and `rate_limit_reached_type` /
    `spend_control_reached`. Returns `{"tool": "codex", "reading", "left", "at", "resets_at"}`:
    `left` is 100 minus the highest `used_percent` of a window that has not yet reset (a window whose
    `resets_at` is before `now` counts as reset and is left out), `at` the time that event was written,
    `resets_at` the time the limiting window resets (UTC text) or None. `near` when `left` is below
    `NEAR_BELOW` or a limit was reached and has not reset; `unknown` (left None, `resets_at` None) when there
    is no file, no event, nothing readable or the event is older than `STALE_HOURS`. Reads nothing but those
    numbers and times: no message text, path or account is kept. Never raises on a missing or bad file."""
    raise NotImplementedError


def read_claude(status_file, transcripts_dirs, now) -> dict:
    """Claude Code's room: the file `status_file` (where `statusline` wrote the last status line's
    `rate_limits.five_hour` and `.seven_day` `used_percentage` and `resets_at`) and, for a limit hit, the
    "You've hit your ... limit - resets 3:20pm" error entries (`isApiErrorMessage`) in the transcripts under
    `transcripts_dirs` (a list of folders, usually `~/.claude/projects`; the time has no date and is the local
    clock). Returns `{"tool": "claude", "reading", "left", "at", "resets_at"}` as `read_codex` does: `left` from
    the file (100 minus the highest `used_percentage` of a window not yet reset), `near` when below `NEAR_BELOW`
    or when a limit-hit entry is newer than the file and its reset time has not come, `unknown` when neither
    source gives a reading or the file is older than `STALE_HOURS` (a limit hit alone has `left` 0 and
    `near`). `at` is when the source was written, not `now`. Never raises on a missing or bad file."""
    raise NotImplementedError


def coarse(readings: list[dict]) -> list[dict]:
    """The records to write: one `{"tool", "reading", "left", "at"}` per tool in `readings` (no `resets_at`),
    `left` rounded down to a multiple of 10 (or None), `reading` one of `READINGS`, `at` the reading's own time.
    A reading whose `left` is below `NEAR_BELOW` is `near`; a tool with no reading is not listed. A dict
    with any other key has the key left out; nothing but those four fields ever goes on."""
    raise NotImplementedError


def status_file(copy_dir):
    """Where Claude Code's status line command writes what it is given: a file inside the laptop's kit folder
    (`copy_dir`'s own folder, the one that is never synced), as a `pathlib.Path`. The path only; nothing is read
    or made here."""
    raise NotImplementedError


def statusline(stdin_json, copy_dir) -> str:
    """The status line command: `stdin_json` is the text Claude Code gives a status line command. Writes
    `rate_limits` (`five_hour` and `seven_day`, each `used_percentage` and `resets_at`) and the time to
    `status_file(copy_dir)` atomically, and nothing else of the input (no path, session or account), and
    returns the one short line for Claude Code to print (empty when the input has no limits). Never raises: bad
    input writes nothing and returns an empty line."""
    raise NotImplementedError


def for_assign(rows: list[dict]) -> dict:
    """The plan's readings as `handout.assign`'s `laptops` input. `rows` are what `PageData.rooms()` returns,
    `{"copy", "tool", "reading", "left", "at"}` (the newest per laptop and tool). Returns
    `{copy: {"room": "room" | "near" | "unknown", "left": 0 to 100 or None, "holds": [], "lent": []}}` for every
    copy named in `rows`: the laptop's `room` is `room` when any of its tools reads `room`, else `unknown` when
    any reads `unknown`, else `near`; `left` is the most `left` among the tools that give the laptop's `room`
    (None when none does); `holds` and `lent` are empty lists for the caller to fill (the parts the laptop has
    and the parts it lent). Pure: reads and writes nothing."""
    raise NotImplementedError
