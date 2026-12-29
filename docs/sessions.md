# Sessions: which AI coding sessions are running, and how to reach each one

The hooks (`docs/hooks.md`) already make each Claude Code, Codex or OpenCode session an Agent in the team's graph. This adds a record of the session itself, so a program on the same laptop can ask the graph which sessions are running, where, on what, and which address reaches each one. It is registration and one read. **Nothing is delivered to any session yet**: the graph can say which sessions a signed change touches and how to reach them, and a later piece would do the reaching.

```
python -m gatekeeper.sessions DIR [--version VERSION_ID] [--all] [--json] [--show-query]
```

## What is recorded
Two kinds in `kinds/team.toml` (added only; `start` offers the kinds upgrade to a copy made earlier, `docs/kinds.md`):

- `Session` (fields `session`, `reach`, `folder`), linked `REGISTERED` from the Agent. `session` is the program's own session id (Claude Code's `session_id`, Codex's thread id). `folder` is the working folder's absolute path on that laptop. `reach` is how a program on that laptop reaches the session:
  - Claude Code: `uds:` and the path in `CLAUDE_CODE_MESSAGING_SOCKET` (Claude Code's session messaging takes a `uds:` address, across apps too), else the `CLAUDE_CODE_HOST_SESSION_ID` of the hook's environment (the desktop app's session id, also an address it takes), else empty; each only when it belongs to this session ("Nested sessions", below).
  - Codex: `codex-thread:<session id>`, the id `codex queue --thread` takes.
- `Ended` (field `at`, set by the gatekeeper as `Heard`'s is), linked `ENDED` from the Agent.

The ids are worked out from the Agent (`hooks.session_item_id`, `hooks.ended_item_id`), so a repeat adds nothing. The hooks never read `CLAUDE_CODE_MESSAGING_TOKEN` or any variable that may hold a token or key (`hooks.reach_of` names the two it reads), so no token is in the graph, the state files, the notes or any output; `tests/test_sessions.py` checks that with a made-up token.

## When it is written
- **Registration** at a session's first moment, right after its Agent is added, once per session, in every mode. It is written again nowhere: later moments see it is done. An inner helper (a hook input with an `agent_id`) gets no Session item, because it cannot be messaged on its own; its end is recorded without one ("A sub-helper's end", below).
- **End**: the new `SessionEnd` moment adds the `Ended` item and the `ENDED` link and does nothing else, and prints nothing. It is installed in every mode and whatever the switches say (`wake` included), for Claude Code (local and shared) and for Codex, with a limit of 3 seconds (Codex runs `SessionEnd` with 1 second by default and 3 at most). Only a session whose own record was made, or noted, gets an end. The hook waits at most 1 second for each of its (at most two) calls to the gatekeeper.
- **Only when allowed.** The hooks write these records only when the copy's kinds in force have `Session` and `Ended` with their links AND the laptop's helper slip grants the four lines (`add Session (session, reach, folder)`, `link Agent REGISTERED Session`, `add Ended (at)`, `link Agent ENDED Ended`, all in `hooks.SLIP_LINES`), the same way say-back is only offered when the kinds and the slip allow it (`hooks.may_register_sessions`). Otherwise they behave exactly as before: no record, no refusal, no output. The running `up` answers it: its `start` and `unheard` answers (the unchanged one too) carry `sessions`, true only when the kinds in force and the slip `up` itself holds allow the four lines (`docs/always-on.md`). That matters when a newer slip is on disk that `up` has not read yet: the hooks do not write what `up` would refuse. A session marked "no" is asked again at its next moment, so it is registered once `up`'s next round reads the new slip. Only when `up` is down or too old to send the flag do the hooks read the copy folder (the kinds in force from the change log, the newest slip of the helper named in `state.json`), at a session's first moment and at each session start.
- **When the gatekeeper is down** the Session item, its link and the Ended item and link are noted like the other records (`docs/hooks.md`, "When the gatekeeper is down") and taken in at the next `up`. An item noted this way gets its `at` (the end time of an `Ended`) when it is taken in, not when the session ended, so the time can be late by as long as the gatekeeper was down.
- **A sub-helper's end.** Claude Code's `SubagentStop` moment (its input carries `agent_id` and `agent_type`; the hook prints nothing, because output would keep the sub-helper going) and an OpenCode task child's `Stop` (its task is done; the parent's own `Stop` still tells) add the `Ended` item and the `ENDED` link from the sub-helper's inner Agent, once, under the same permission as a main end. They add no `Session` item and no `REGISTERED` link: an Agent with an `Ended` and no `Session` is a finished sub-helper, not an ended session. Only an inner Agent that was registered (or noted) gets one. A sub-helper that is resumed after its end (a moment of its own other than its end; a `SessionEnd` is never one) is running again. The records are only ever added (`remove_link` is invalid for everyone, so a hook cannot take the `ENDED` link away), so the hook writes one dated mark, a `Heard` item with no `OF` link and a `HEARD` link from the Agent (`hooks.resume_item_id`, one per end; both lines are already granted), clears its end mark and prints nothing; the Graph does not draw such a Heard. The next end adds a new `Ended` item (`hooks.ended_item_id` with the count of its ends), and a sub-helper counts as finished only while its latest `Ended` time is not before its latest `Work` or `Heard` time (`endings.finished_in`; times are whole seconds and the same second counts as finished, and an end with no time is finished only when the Agent has no dated activity). When the gatekeeper is down the end and the mark are noted in order and take their times when they are taken in, so a resume noted and taken in in the same second as its end shows as finished until its next end. A repeated end with nothing in between writes nothing. It is installed in every mode and whatever the switches say, for Claude Code only (Codex has no such moment); a project's shared files get it at the next `start`. The screens and `./try` read it as one rule (`endings.finished_in`, `endings.finished_out`): a finished sub-helper is out of the counts of a change it has not heard (the agents list gives it `finished` with the time and the versions it is out of, and shows "Finished"), one that heard the change stays in as heard, and a running sub-helper or an ended main session is counted as before.
- **The end is quick.** `SessionEnd` makes at most two calls to the gatekeeper, each waiting at most 1 second, so it stays inside the 3 seconds it is installed with (Codex's cap).
- **Installing it.** `SessionEnd` is a new entry in the shared files. A project whose shared hooks were installed before gets it at the next `start`, which finds the files not current (`start.hooks_in_place` compares every moment's group, timeouts included, with what the code writes now), installs them and prints the commit note again. **Codex users approve it again:** Codex runs a project's hooks only after a person trusts them in `/hooks` (`docs/hooks.md`, "Codex"), and the new `SessionEnd` entry is a new hook. Until it is approved a Codex session has a Session item and never an Ended item.

## The wake
With the switch `wake` on (it is on by default), the running `up` uses these records to wake an idle Codex session: for each Codex Agent made on its own copy with a `reach` of `codex-thread:<id>` and no `Ended` record that has something unheard, it runs `codex queue --thread <id> --message "..."` once per session per round, covering every record it has not heard that was not woken before (no `--resume`, so an ended or closed thread is never started). What counts, the text, the limits and the state it keeps: `docs/always-on.md`, "The wake (Codex)". Claude Code and OpenCode sessions are not woken by this (each has a waiter of its own: `docs/hooks.md`, "Waking an idle session" and "OpenCode").

## The read
`python -m gatekeeper.sessions DIR` reads the copy's graph through Relate's read-only server (`pagedata.ReadOnlyConnection`). It takes no copy lock and works while `up` runs. One line per session that has a `Session` item and no `Ended` item:

- its name, program (`claude-code` or `codex`), laptop (the copy that made it), folder and reach;
- its current task: the latest Work its Agent TOOK, and the part (or parts) it SERVES;
- which current versions it has not heard;
- for a session made on this laptop (this copy) whose reach is `uds:PATH`: whether that socket file still exists (best effort: the file's presence, not that anything listens).

Flags:
- `--version VERSION_ID`: only the sessions that current version touches (the sorting, `docs/sorting.md`, says `stop` or `warning` for the session's Agent), each with the answer and whether it has heard it. A version that is not current is refused with one line (exit 1).
- `--all`: also the ended sessions, each with its end time.
- `--json`: the same as one JSON object (`copy`, `version`, `current_versions`, `sessions`, `note`; with `--show-query` also `queries`), for a program to read.
- `--show-query`: the Cypher of each read (the `--version` sorting's queries are `sorting.sort_version`'s).

The last line says that a session that crashed leaves no `Ended` record. A copy whose kinds have no `Session` says so in one line and exits 0.

## Headless Codex
A headless `codex exec` run is never reached by `codex queue`: its Session item has an empty `reach`. It records `Ended` at its `SessionEnd` exactly as an interactive session does. The hook tells it from the interactive terminal program by its **parent process**: the hook looks at the command line of the Codex process that runs it, takes the program (the first word whose file name starts with `codex`) and then the first word after it that is not an option (an option that takes its value as the next word, such as `-c`, `-m`, `-C`, `-p`, `-s`, `-a`, `-i`, `--config`, `--model`, `--cd`, `--profile`, `--sandbox`, `--ask-for-approval`, `--image` and `--add-dir`, takes that word with it), and that word is the subcommand: `exec`, its alias `e` or `review` is headless. A word later in the line is never looked at, so `codex fix the review comments` is interactive (`hooks.subcommand_of` and `hooks.codex_headless`, one `ps` call per hook process; `ps` cuts a path with a space in it, which can put a later word in the subcommand's place). The hook's input, its flags and a terminal are not used: a person can start `codex exec` in a terminal, and no saved output shows the input differing between the two kinds of run. If the parent's command line cannot be read, the run counts as interactive and keeps its reach, as before. Not told apart: a Codex run in the desktop app (`codex app-server` is the parent) counts as interactive.

## Nested sessions
A `claude -p` helper started from inside another Claude Code session inherits that session's environment, so a variable can name the parent. Checked on 2026-12-05 (Claude Code 2.1.314, `claude -p --model haiku "reply with the word ok"` run from a desktop-app session, in a throwaway git folder with a project `SessionStart` hook that wrote only true or false to a file; the token variable was never read). The hook's file, verbatim:

```
{"event": "SessionStart", "SESSION_ID_set": true, "SESSION_ID_equals_input_session_id": true, "SESSION_ID_equals_OUTER_SESSION": false, "input_session_id_equals_OUTER_SESSION": false, "HOST_SESSION_ID_set": true, "HOST_equals_OUTER_HOST": true, "SOCKET_set": true, "SOCKET_equals_OUTER_SOCKET": false, "SOCKET_basename_contains_CLAUDE_PID": true, "CLAUDE_PID_set": true, "CLAUDE_PID_equals_hook_parent_pid": true, "CLAUDE_PID_equals_OUTER_PID": false, "CHILD_SESSION_set": true}
```

(`OUTER_*` are the outer session's values, passed in by the test.) A second run added: `"ENTRYPOINT": "claude-desktop"` (the outer session's is the same), `"CHILD_SESSION_value": "1"`, `"DESKTOP_APP_VERSION_set": true`, `"ATTENDED": "0"` (the outer session's `CLAUDE_CODE_SESSION_ATTENDED` is `1`), and `HOST_equals_OUTER_HOST` was true again.

So in the nested helper: `CLAUDE_CODE_SESSION_ID` is its own and equals the hook input's `session_id`; `CLAUDE_CODE_MESSAGING_SOCKET` is its own (different from the parent's, named for its own `CLAUDE_PID`, which is the hook's parent process); but `CLAUDE_CODE_HOST_SESSION_ID` is the parent's. The entry point and child flag do not tell them apart; `CLAUDE_CODE_SESSION_ATTENDED` does. The rule in `hooks.reach_of` prefers the address that is provably the session's own: no reach unless `CLAUDE_CODE_SESSION_ID` equals the hook's `session_id`; then `uds:` and the socket when its file name's first part (before the first dot) is this session's own `CLAUDE_PID`; only when there is no such socket, the host id, and only when `CLAUDE_CODE_SESSION_ATTENDED` is `1`; else empty. **Why the socket comes first:** it can be checked against the session itself (its name carries the session's own process id, which is the hook's parent), so it is the same for an outer session and a nested helper and never names the parent. The host id cannot be checked that way (a nested helper's is its parent's), so it is used only as a fallback, and then only on the one sign seen, `CLAUDE_CODE_SESSION_ATTENDED`, which rests on a single pair of values (outer `1`, nested `0`, two runs). A nested helper therefore records its own socket, never its parent's address; with no socket of its own and `ATTENDED` `0` it records nothing.

## A laptop admitted before this change
`join invite` signs a helper slip once, when it admits a machine, and never again; `start` re-signs only the owner laptop's own helper slip. So a laptop admitted with `join` before this change keeps a helper slip without the four session lines, and the hooks there write no Session or Ended item (they work as before, "Only when allowed"). The fix is a newer version of that machine's helper slip, signed by the owner and installed in the owner's copy; the machine gets it through the shared folder (its running `up` installs the slips others published). On the owner's laptop, in the repo, with `NAME-helper` the machine's helper name and `COPY` the owner's copy folder:

```
PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python - <<'PYEOF'
from pathlib import Path
from gatekeeper import copy, hooks, keys, start
cp = copy.Copy.open("COPY")
book, _ = copy.load_slipbook(cp)
cur = book.current("NAME-helper")
Path("NAME-helper.toml").write_bytes(start.helper_slip_text(
    cur.helper, keys.public_key_b64(cur.key), cur.copy, hooks.SLIP_LINES, cur.version + 1))
PYEOF
PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper slip-sign NAME-helper.toml --kinds kinds/team.toml
PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper slip-install COPY NAME-helper.toml
```

`slip-sign` asks the owner key's passphrase. The owner's copy must hold the newer kinds first (`start` offers the upgrade), and the machine's copy too, or the slip is refused there. `join invite` was not changed to do this itself. `tests/test_sessions.py` runs the first step against a test copy.

## Limits
- **A crashed session leaves no Ended record**, so it shows as running until something ends it. A session that is closed by killing the program, or whose computer loses power, never runs its `SessionEnd` moment. Both programs cut `SessionEnd` short, so a slow gatekeeper can lose the end.
- **A resumed session keeps its end.** An Ended item is never removed (the kinds are add-only), so a session id that ends and is later resumed under the same id still shows as ended.
- **Reach works only on that laptop.** An address such as a desktop app session id or a socket path means something only on the laptop that made it. A session made on another copy shows its reach as recorded and no socket check; nothing says that address can be used from here.
- **Codex reach needs `codex queue`**, run by the same user with the same `CODEX_HOME`; `up` runs it when the switch `wake` is on (its default; see "The wake"), and a program of your own may run it too.
- **Delivery is the wake's, and only for Codex.** The records are registration and one read; with the switch `wake` on, `up` uses them to wake an idle Codex session ("The wake"), and nothing is delivered to a Claude Code or OpenCode session through them (Claude Code's waiting hook is `docs/hooks.md`, "Waking an idle session"; OpenCode's plugin runs the same program, "OpenCode").
- **The graph is the truth about what the hooks saw**, which is only the sessions that have the hooks installed and a copy and slip that allow the records. A session with no hooks is not listed.
- **A record names a laptop, not a person's check of it.** The laptop's one helper identity signs every Session and Ended item (`docs/hooks.md`), so the records show which laptop wrote them, and a program that can reach the socket can write a false one.

## Tests
`tests/test_sessions.py` runs the hooks against a real running `up` (registration with each reach form and for Codex, no Session for an inner helper, an older slip and older kinds behaving as before, the end, the down case, the token never recorded, the kinds file only adding) and the read as a subprocess while `up` runs (default, `--version`, `--all`, `--json`, `--show-query`).

## Notes for agents (from CLAUDE.md)

- `python -m gatekeeper.sessions DIR [--version VERSION_ID] [--all] [--json] [--show-query]`: which AI coding sessions are running (the sessions the hooks registered that have no `Ended` record): name, program, laptop, folder, reach (how a program on that laptop reaches it: a desktop app session id, `uds:` and a socket path, or `codex-thread:` and the thread id; for a session on this laptop with a `uds:` reach, whether the socket file still exists), its current task and the part it serves, and the current versions it has not heard; `--version` lists only the sessions that current version touches (the sorting says stop or warning) and whether each has heard it, `--all` adds the ended ones with their end time, `--json` the same as JSON. Read-only through Relate's read-only server, no copy lock, works while `up` runs; its last line says a session that crashed leaves no `Ended` record. The wake (`docs/sessions.md`, "The wake") is what delivers to a Codex session.
