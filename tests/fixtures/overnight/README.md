# Fixtures for the All-Nighter usage and cards tests

Each file is a helper stream in the stamped form (`<UTC ms>` tab `<raw line>`), cut to a few lines.

- `claude-readings.txt`: `rate_limit_event` lines copied in shape from the real Claude Code run in
  `Evidence/Say it back real check 2026-12-03` (status `allowed_warning`, `seven_day`, `surpassedThreshold` 0.75);
  the utilization numbers are changed; ids and the `uuid` field are left out. One non-JSON line.
- `claude-rejected.txt`: the same shape with status `rejected` and a `five_hour` line. No real rejected
  line was found; the status word is invented to match the field.
- `claude-limit-result.txt`: a made-up error `result` line (429, "usage limit reached"). No real one was found.
- `claude-denials.txt`: a `result` line in the real field order (`permission_denials`, `result`, `usage`),
  with two denial entries in Claude Code's documented shape (`tool_name`, `tool_use_id`, `tool_input`).
  Real runs had an empty list, so the entries are made up.
- `claude-clean.txt`: a real-shaped `result` with no denials.
- `codex-refused.txt`: Codex `--json` events as in `Evidence/Codex listeners 2026-12-05/real-check`
  (`item.completed` for an error warning, a failed `command_execution`, an `agent_message`, `turn.completed`).
  The "Operation not permitted" and "declined" commands and the NEEDS A PERSON line are made up; no real refusal was found.
- `codex-ok.txt`: a Codex run with only the startup warning and a finished turn.
- `codex-limit.txt`: a made-up `turn.failed` about a usage limit. No real one was found.
- `claude-stopped.txt`: a Claude stream with no `result` line (a helper the run stopped): a NEEDS A PERSON line in an
  early assistant message, a `tool_use` of `git push` and its `tool_result` with `is_error` and the documented
  "Claude requested permissions to use Bash, but you haven't granted it yet." text (made up; no real denial seen), and a
  plain failed `npm test` result (not a card). Shapes follow the real `assistant` and `user` lines of `standin_claude.py`.
- `claude-denied-twice.txt`: the same stream with a `result` line whose `permission_denials` names the same `tool_use_id`.
- `codex-early-needs.txt`: Codex events with a NEEDS A PERSON line in the first of two agent messages (made up).
