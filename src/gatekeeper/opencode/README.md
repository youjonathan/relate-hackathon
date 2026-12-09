# The OpenCode listener: `relate.ts` and its contract with `hooks.py`

OpenCode (npm `@opencode/cli`, "V2") is a coding agent. `relate.ts` is a plugin that makes an OpenCode session hear the team the way a Claude Code or Codex session does. It holds no logic of its own: at each moment it runs the hook program and turns its JSON answer into what OpenCode understands. Install it as `.opencode/plugins/relate.ts` (or `~/.config/opencode/plugins/`); it needs no package install and does nothing without a Relate kit file.

**Targeted and shown: `@opencode/cli` 2.5.0** (npm `latest`, published 2026-12-09), on Modal, with a stand-in model and a stand-in hook program (`tools/opencode-check/`, which holds the case scripts; the evidence of 2026-12-09 is in `/Users/jonathanyou/Projects/relate-hearing-evidence-2026-12-09/opencode-plugin/`, one folder per script, one subfolder per case). OpenCode 1.x (`opencode-ai`, 1.19.6) is the old line; the same file also carries its own `server` form for it (see the last section for what was and was not run).

## One file, two forms
`export default { id, setup, server }`. OpenCode 2.x calls `setup(ctx)` (the V2 API of `@opencode/plugin`: `ctx.session.hook`, `ctx.tool.hook`, `ctx.shell.hook`, `ctx.event.subscribe`; no import is needed because `Plugin.define` returns its argument). OpenCode 1.x calls `server(ctx)` with its own hook names. The docs say V1 hooks are not translated into V2 hooks, so each form is written on its own API and shares only the kit reader, the hook runner and the tool-name map.

## The moments (2.x)
| Relate moment | V2 hook | Hook JSON `hook_event_name` |
| --- | --- | --- |
| Session start | first `session.hook("prompt")` of a session id (a child session's own first prompt too), or its first `tool.hook("execute.before")` if no prompt came first | `SessionStart` (`source` `startup`, or `resume` when the session already holds messages) |
| Submitted prompt | `session.hook("prompt")` | `UserPromptSubmit` |
| Before a tool call | `tool.hook("execute.before")` | `PreToolUse` |
| After a tool call | `tool.hook("execute.after")`, only when `status` is `completed` | `PostToolUse` |
| Idle | `session.hook("experimental.idle")` | `Stop` |
| Session end | event `session.deleted`, and the plugin's cleanup (the server unloads it) for every session it saw | `SessionEnd` |

A hook never throws except the deliberate refusal. A kit file is read at every call (`relate-kit.env` in the git common folder, `RELATE_PY`, `RELATE_SRC`, `RELATE_PROGRAM`, `RELATE_COPY`, `RELATE_MODE`, `RELATE_PERSON`); no kit, or a kit whose python or `src` is missing: nothing is run. The hook program runs as `<RELATE_PY> -m gatekeeper.hooks run --copy DIR --mode MODE --person NAME --program opencode`, working folder = the project directory, env `PYTHONPATH`, `DO_NOT_TRACK=1`, `RELATE_KIT_FILE`, `RELATE_PROGRAM` when set, the JSON on stdin, 30 seconds (3 for `SessionEnd`); a failed, silent or slow run lets the work through.

## Input shapes (stdin)
All: `hook_event_name`, `session_id`, `cwd`, and `parent_session_id` when the session is a task child (`ctx.session.get` -> `parentID`, asked once per session). `UserPromptSubmit`: `prompt` (the person's text as it was before the plugin added words). `PreToolUse`: `tool_name`, `tool_input`, `tool_use_id`. `PostToolUse`: the same and `tool_response` = `{title, output, metadata}`; `title` is always empty (V2 has none) and `output` is the tool's text parts joined. `Stop`: `stop_hook_active` (true when this idle follows a message the plugin sent). `SessionEnd`: nothing more.

`tool_name` is Claude Code's name: `shell` (V2's name for the shell tool; 1.x `bash`) -> `Bash`, `write` -> `Write`, `edit` -> `Edit`, `multiedit` -> `MultiEdit`, `patch`/`apply_patch` -> `apply_patch`, `read` -> `Read`, `glob` -> `Glob`, `grep` -> `Grep`, `list` -> `LS`, `webfetch` -> `WebFetch`, `subagent` (1.x `task`) -> `Task`; anything else unchanged (`websearch`, `skill`, `question`, `execute`, an MCP tool's own name). `tool_input` is OpenCode's own arguments (V2: `write`/`edit`/`read` take `path`; the shell tool takes `command`, `workdir`) plus `file_path`, absolute, when they name a file. 2.x has no `list` or `apply_patch` tool in the stand-in's list; they are mapped in case a model's tool set offers them.

## Answer mapping (2.x)
- `additionalContext` TEXT after `SessionStart` or `UserPromptSubmit`: TEXT is added after the person's text in the same user message (`prompt.text = text + "\n\n" + TEXT`), so it is in the conversation at every later request. Shown, `e2e-a` / `e2e-tell`: all four model requests carry both texts in the first user message. A `SessionStart` answer that comes from a tool hook (a session whose first sight was a tool call) is kept and added to that tool's result.
- `additionalContext` TEXT after `PostToolUse`: TEXT is added as one more text part of the tool's `content`, which is what the model reads. Shown, `e2e-tell`: the first tool result in requests 3, 4 and 5 holds it once.
- `permissionDecision: "deny"` with reason R after `PreToolUse`: `execute.before` throws `Error(R)`. The tool does not run (shown, `e2e-b` / `e2e-refuse`: no file made, no `PostToolUse`). **What the model reads is OpenCode's error wrapper with R inside, not R alone:** `{"error":{"type":"unknown","message":"R"},"content":[]}`. V2 cannot give a refused call a plain result: `execute.after` cannot turn an error into a completed result (tried, `probe4-a`), and the `permission.hook("evaluate")` route gives the same wrapper with `"type":"permission.rejected"` (tried, `probe3-b`) and runs only for tools that ask permission, so the throw is used (it covers every tool, also the calls inside `execute`'s code). An empty R gives `refused` (shown, `e2e-refuse-empty`).
- `{"decision": "block", "reason": R}` after `Stop`: the plugin sends R to the session as a new user message with `ctx.session.prompt`, at most 8 in a row per session (a prompt that is not one of the plugin's own texts starts the count again); the next `Stop` has `stop_hook_active: true`. V2's idle hook does not run after an interruption or failure, so an aborted turn is not woken. Shown in a lone `opencode run --standalone` (`e2e-c` / `e2e-stop-standalone`): the idle hook may admit a prompt and the run goes on instead of ending, so the lone `run` that could not be woken on 1.19.6 now can. Not shown: with the background service the same send did not reach the model in `e2e-stop-service` (see "Not finished").
- The helper's own shell commands: `shell.hook("create.before")` sets `RELATE_HOOKS_SESSION=<session id>` in the command's `env`. The hook has no session id of its own, so the plugin remembers the command text and session at `execute.before` and matches on the command; with one session known and no match it uses that one. Shown, `e2e-e` / `e2e-env` (the file `envseen.txt` holds the session id).
- Anything else, empty output or a non-JSON line: nothing.

## Waking an idle session
At `Stop` and at `SessionStart` the plugin starts one background `<RELATE_PY> -m gatekeeper.hooks wait --copy ... --program opencode` per session (stdin `{hook_event_name, session_id, cwd}`, the same env), and a new one at the next `Stop` when the last has ended. When it exits 2 its stderr text is sent to the session with `ctx.session.prompt` (that prompt then runs `UserPromptSubmit` as any prompt); any other exit does nothing. Every waiter is killed when the plugin unloads. Shown with the background service up (`e2e-d` / `e2e-wake-service`): the stand-in waiter exits 2 after 5 seconds while the session is idle, the model's next request is the session's conversation plus that text, and `UserPromptSubmit` ran for it.

**Where the session can be reached once idle:** OpenCode 2.x's `opencode run` and the terminal screen use the background service by default (process `serve --service`), which outlives a turn. `opencode run --standalone` starts a private server (`serve --stdio --port 0`) as its child and ends with the run. The plugin starts no waiter when it is that server (its argv has `--stdio` and its parent's command line says `run`; shown in `e2e-wake-standalone`, where no waiter was started). A `Stop` block is still sent there, because the idle hook can admit a prompt before the run ends.

## What V2 cannot do, and what OpenCode does instead
- Refuse with a bare result: the model reads the reason inside an error object (above).
- `PostToolUse` `title`: none; it is sent empty.
- `SessionStart` on compaction (`source: compact`): not sent. A session resumed from OpenCode's own history gets `source: resume`.
- MCP tools as `mcp__<server>__<tool>`: not done (OpenCode's own name is passed). Not looked at in a run; see "Not finished".
- A session that began before the kit file existed gets no `SessionStart` (the plugin marks it started at its first sight and the kit is read at each call).
- The person's message is changed: the added words follow their text in the same message, so a person who scrolls up sees them.

## Words the plugin adds (helper-facing)
None beyond the blank line that separates added text from the person's text (`"\n\n"`) and the text of a Stop reason or a waiter's stderr passed through unchanged. A deny with an empty reason says `refused` (`relate.ts` line 84), an empty Stop reason is sent as `stop` (lines 271 and 390), and the blank lines between added texts are line 220. All are marked `stand-in words (picks page)` in the code.

## OpenCode 1.19.6
The `server` form is the 12/6 plugin with the tool-name map shared (`patch`/`apply_patch` now map to `apply_patch`). Its 12/6 evidence (tell, refuse, wake with `promptAsync`, no waiter, no `RELATE_HOOKS_SESSION`, no `parent_session_id` beyond events) stands for 1.19.6 only. It was **not rerun with this file** (`v1-check.sh` is written; its first run failed on a wrong log-level flag, fixed in `case.sh`, not rerun). Say plainly that 1.19.6 is not covered by the 2026-12-09 evidence.

## Not finished (see the hand-off note)
- `e2e-c` service case: the Stop block did not reach the model with the background service up; `probe5-a` is the run that tests whether the delay of the hook program's run is the cause.
- Cases `e2e-wake-cap` (h) ran: 8 wakes, 9 model requests with tools; its Stop count was not read out of the fake log.
- `tools/opencode-check/v1-check.sh` rerun, and an MCP server probe for tool names.
