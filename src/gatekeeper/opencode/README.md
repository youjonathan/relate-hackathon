# The OpenCode listener: `relate.ts` and its contract with `hooks.py`

OpenCode (sst/opencode, `opencode-ai` on npm) is a coding agent. `relate.ts` is a plugin that makes an OpenCode session hear the team the way a Claude Code or Codex session does. It holds no logic of its own: at each moment it runs the hook program and turns its JSON answer into what OpenCode understands. Checked on OpenCode **1.19.6** (npm `latest`, published 2026-11-17) on Modal, with a stand-in model (`tools/opencode-check/`); the evidence is in the vault, `Projects/Relate Hackathon/Evidence/OpenCode listener 2026-12-06/`.

## What OpenCode 1.19.6 loads
A file `.opencode/plugins/*.ts` (project) or `~/.config/opencode/plugins/` (global), loaded with no config. The form it loads is the **older one**: a module whose default export is `{ id, server: async (ctx) => hooks }`, or a bare exported function. The newer `@opencode-ai/plugin/v2` form (`define({ id, setup })`) exists in 1.19.6's package but its context has only agent, catalog, command, integration, skill, reference and aisdk parts: no session, tool or permission hooks. The docs page that shows `ctx.session.prompt` and `ctx.permission.hook("evaluate")` describes a later version than 1.19.6 and was not run.

The hooks 1.19.6 has, names exactly: `event`, `config`, `tool`, `auth`, `provider`, `chat.message`, `chat.params`, `chat.headers`, `permission.ask`, `command.execute.before`, `tool.execute.before`, `tool.execute.after`, `shell.env`, `experimental.chat.messages.transform`, `experimental.chat.system.transform`, `experimental.provider.small_model`, `experimental.session.compacting`, `experimental.compaction.autocontinue`, `experimental.text.complete`, `tool.definition`, `dispose`. The plugin gets `ctx = { client, project, directory, worktree, serverUrl, $, experimental_workspace }`; `ctx.client` is the SDK client (`client.session.prompt`, `client.session.promptAsync`).

## The moments

| Relate moment | OpenCode hook | Hook JSON `hook_event_name` |
| --- | --- | --- |
| Session start | first `chat.message` of a session id | `SessionStart` |
| Submitted prompt | `chat.message` | `UserPromptSubmit` |
| Before a tool call | `tool.execute.before` | `PreToolUse` |
| After a tool call | `tool.execute.after` | `PostToolUse` |
| Idle (end of a turn) | `event` with `session.idle` | `Stop` |
| Session end | `dispose` (the plugin is unloaded: the server or `run` ends), for each session it saw | `SessionEnd` |

## What the plugin runs
`<python> -m gatekeeper.hooks run --copy DIR --mode MODE --person NAME --program opencode`, working folder = OpenCode's project directory, `PYTHONPATH=<src>`, `DO_NOT_TRACK=1`, `RELATE_PROGRAM` when the kit has it, the hook's JSON on stdin, a 30-second limit (3 seconds for `SessionEnd`). It reads the kit file `relate-kit.env` at every call (so `start` switching the mode, or a kit made later, is met at the next call; shown in `review-kit-made-late`), not the launcher `.relate-hook`, whose program list has no `opencode`, and takes the values from it in the git common folder (`git rev-parse --git-common-dir`), the same file and the same `RELATE_NAME='value'` form `.relate-hook` reads (`RELATE_PY`, `RELATE_SRC`, `RELATE_PROGRAM`, `RELATE_COPY`, `RELATE_MODE`, `RELATE_PERSON`). With no kit, or a kit whose python or `src` is missing, the plugin returns no hooks and does nothing. A failed, silent or slow hook run lets the work through. Phase 2 may instead make `.relate-hook` accept `opencode` and have the plugin call `.relate-hook opencode`; the stdin and the answer below stay the same.

## Input shapes (stdin, one JSON object)
All have `hook_event_name`, `session_id` (OpenCode's `ses_...`), `cwd` (the project directory).
- `SessionStart`: nothing more.
- `UserPromptSubmit`: `prompt` (the text parts of the user's message that are not synthetic, joined with newlines). OpenCode's `run` wraps a command-line message in double quotes; that is OpenCode's, not the plugin's.
- `PreToolUse`: `tool_name`, `tool_input`, `tool_use_id` (OpenCode's `callID`).
- `PostToolUse`: the same, and `tool_response` = `{ title, output, metadata }` as OpenCode gives them.
- `Stop`: `stop_hook_active` (true when the idle follows a wake-up this plugin sent for a Stop answer).
- All: `parent_session_id` when the session is a task-tool child (from OpenCode's own `session.created` event, no extra request; shown in `review-task-parent-session`).
- `SessionEnd`: nothing more.

`tool_name` is Claude Code's name for OpenCode's tool so `hooks.py`'s existing code reads it: `bash` -> `Bash`, `write` -> `Write`, `edit` -> `Edit`, `multiedit` -> `MultiEdit`, `patch` and `apply_patch` -> `Edit`, `read` -> `Read`, `glob` -> `Glob`, `grep` -> `Grep`, `list` -> `LS`, `webfetch` -> `WebFetch`, `task` -> `Task`; any other name (OpenCode's `todowrite`, `skill`, an MCP server's `<server>_<tool>`) passes unchanged. `tool_input` is OpenCode's own arguments (`write`: `filePath`, `content`; `edit`: `filePath`, `oldString`, `newString`; `bash`: `command`, `description`) with `file_path` added: the absolute path (`filePath` resolved against the project directory). A file edit through the `apply_patch` tool (OpenCode offers it to some models) carries the patch text in its own argument, which `hooks.py` reads as it does for Codex (`patch_paths`).

## Answer mapping (stdout, as Claude Code's answers)
- `{"hookSpecificOutput": {"additionalContext": TEXT}}` after `SessionStart` or `UserPromptSubmit`: TEXT becomes a synthetic text part of the user's message, so it is saved in the session and the model reads it at every later step. After `PostToolUse`: TEXT is appended to the tool's result, so it stays in the conversation.
- `{"hookSpecificOutput": {"permissionDecision": "deny", "permissionDecisionReason": R}}` after `PreToolUse`: the plugin throws `Error(R)`; the tool does not run and the model's next request carries R as the tool's result.
- `{"decision": "block", "reason": R}` after `Stop`: the plugin sends R to the idle session as a new user message (`client.session.promptAsync`); the model answers it. At most 8 wakes in a row per session (a prompt that is not the plugin's own wake-up starts the count again); `stop_hook_active` is true from the second Stop on; an idle after the person aborted (`session.error` `MessageAbortedError`) is not woken (written, not shown). Shown with a hook that always blocks: 9 model requests, 8 Stop calls (`review-wake-cap-8`).
- A deny with an empty reason refuses with the reason `refused` (`review-deny-empty-reason`).
- Anything else, empty output or a non-JSON line: nothing.

## What phase 2 must add to `hooks.py` (not done here)
1. `--program opencode` in `PROGRAMS`: tool name `opencode`, state folder (for example `.opencode/relate-hooks/`, added to the git excludes), the folder found like Codex's (the top of the git tree that holds `cwd`), session names (OpenCode ids `ses_` plus time-ordered characters, so the last 8 as Codex).
2. The events `SessionStart`, `UserPromptSubmit`, `PreToolUse`, `PostToolUse`, `Stop`, `SessionEnd` handled as for Codex: the `Stop` answer as Codex's end-of-turn block; the helper's `claim`, `say-back`, `decide`, `note` commands: OpenCode's `bash` tool runs a shell in the project and OpenCode has no sandbox, so the helper can run them itself (the hook need not do them), but the guard in `stop` mode must read OpenCode's `Bash` input and the `.opencode` folder and `opencode.json` as it reads `.codex` for Codex.
3. Files: the `Write` and `Edit` inputs carry `file_path`, so `changed_paths` works; a `Bash` call has no changed-file list (OpenCode's `file.edited` event is for its own write and edit tools only), so use the Codex `git status` path for `Bash`.
4. The text limit: OpenCode adds no per-message limit that was seen; keep the 9,000 characters of Claude Code's.
5. The install: `.opencode/plugins/relate.ts` committed with the project (a copy of this file), `.relate-hook` taking `opencode` if the plugin is to call it, `status`/`uninstall` listing it. The plugin needs no package install: it imports only Node's own modules. OpenCode itself writes `.opencode/package.json`, `package-lock.json` and `.gitignore` into the folder the first time it runs there.
6. Agent `tool` value `opencode` (the saved example team's `maya-opencode`).

## What was shown (OpenCode 1.19.6, Modal, stand-in model, stand-in hook program; evidence in the vault folder named at the top, subfolder per case)
- **Tell (shown), `e2e-tell-and-files`.** `SessionStart` and `UserPromptSubmit` text, added as synthetic text parts of the user message, is in the model's request at every step (requests 2 to 5). `PostToolUse` text is appended to that tool's result (`output.output` in `tool.execute.after`); OpenCode 1.19.6 keeps that change in the saved conversation, so requests 3, 4 and 5 each hold it once, inside the first tool result (`review-after-tool-words-persist`). A system-text version (the first try) reached request 3 only. The title request (a separate request with no tools, sent before the first reply) also carries the user-message parts.
- **Files (shown for `write` and `edit`), same case.** `PostToolUse` for `Write` and `Edit` carries `tool_input.file_path` (absolute). A `Bash` call carries no file list (the `git status` path in `hooks.py` is needed).
- **Refuse (shown), `e2e-refuse`, `refuse-probe`.** A `PreToolUse` deny makes `tool.execute.before` throw: the shell command did not run (no `ran-bash.txt`), no `PostToolUse` followed, the tool part is an error, and the model's next request holds the reason word for word as the tool result (`FAKE-DENY-REASON: this helper was stopped by a signed change`). Nothing is added to it: no prefix.
- **Wake from the plugin (shown), `e2e-wake-from-plugin-on-stop`.** `session.idle` fires after every finished turn, also after the turn the plugin itself woke; a `Stop` block calls `client.session.promptAsync`, the model's next request ends with the reason as a user message, and the following `Stop` says `stop_hook_active: true`. `client.session.prompt` from the probe plugin also works (`wake-from-plugin-probe`). Needs a server that stays up: `opencode run --attach` to an `opencode serve`.
- **Wake from outside (shown), `wake-from-outside-http`.** `POST /session/{id}/prompt_async` with `{"parts":[{"type":"text","text":...}]}` answers 204 and the idle session answers it.
- **`permission.ask` (not usable).** Run without `--auto`, a write outside the project is rejected by OpenCode itself ("The user rejected permission to use this specific tool call") and `permission.ask` is never called, so it is not a way to refuse or approve. `tool.execute.before` runs before the permission check and is the way to refuse.
- **`SessionEnd` (shown for `opencode run`, not for a server stop).** `dispose` runs when `opencode run` ends: the fake hook log ends with `SessionEnd`. When a lasting `opencode serve` is stopped, `SessionEnd` was not shown (the server was killed by `kill`).

## Limits found
- The first start of OpenCode in a fresh folder stalls for about 3 minutes before any plugin loads (its background dependency install fails after "process terminated"; the run goes on afterwards). A test needs a wait of several minutes; real use pays it once per folder.
- `opencode run "text"` wraps the message in double quotes; the prompt the hook sees is `"text"`.
- Hooks run with a 30-second limit each; a slow hook delays the tool call or turn it belongs to.
- Only what was run on the stand-in model is shown: a real model's tool names (`apply_patch` for some models) were not tried.

## Phase 2: what `hooks.py` must add for `--program opencode`
The list above ("What phase 2 must add") stands. Confirmed by the runs: the six hook events and the input and answer shapes above; the `Stop` answer must be a block with `reason` to wake, and must answer nothing when the stop is clean (the plugin wakes on any block, and `stop_hook_active` is true on the turn after a wake); `PreToolUse` deny reasons reach the model unchanged, so the reason text is the instruction; `PostToolUse` answers appear once.

More for `hooks.py` (found in review):
7. The state-folder lookups (`find_folder`, `session_files`, `program_of`, `hooks.py` lines 362 to 399, and the folder `claim` chooses, about line 2478) know only `.claude` and `.codex`; they need `.opencode` (the state folder of item 1).
8. How the session id reaches the helper's own commands: Claude Code uses `CLAUDE_ENV_FILE`, Codex uses `--session`. For OpenCode the plugin's `shell.env` hook can set `RELATE_HOOKS_SESSION` (it is called with the session id before each shell command); the plugin does not do this yet.
9. `helper_command` (the allow-with-rewrite, `hooks.py` about line 1431) stays off for OpenCode: the plugin ignores a rewritten command.
10. OpenCode names an MCP server's tools `<server>_<tool>`, so `rights_subject` (`hooks.py` about line 2144, `mcp__` only) and the starter patterns never match them.
11. The shell tool's `workdir` argument must be read for the other-repo, outside-folder and `git status` checks.
12. `reach_of` (`hooks.py` about line 277) needs an OpenCode reach (the plugin can pass `ctx.serverUrl`).
13. Task-tool children: the hook JSON of a child session carries `parent_session_id` (taken from OpenCode's own `session.created` event, no extra request), so `hooks.py` can treat it as an inner helper.
14. The patch tool's argument name is not yet seen (the stand-in never used it).
15. A `Stop` block under a lone `opencode run` (no lasting server) is recorded as heard but never delivered: the process ends at the idle. The plugin should tell `hooks.py` whether a lasting server is attached, or skip `Stop` there.
16. `SessionStart` does not rerun after compaction (Claude Code reruns it).
17. Python starts before every tool call; the shared launcher skips Python for non-shell tools outside stop mode (`pre-tool`): the plugin could do the same by tool name and the mode of the kit file.
18. A test file fed with the captured inputs in `fake-hook-logs` (as `test_codex_hooks.py`).
19. `docs/hooks.md` line 185 ("OpenCode has no hooks here") changes, and `start` offers the OpenCode install.
