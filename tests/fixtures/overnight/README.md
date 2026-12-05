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
