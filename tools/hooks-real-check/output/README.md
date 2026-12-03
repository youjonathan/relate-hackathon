# What `real-check.txt` is

`real-check.txt` is the saved output of one run of `tools/hooks-real-check/run.sh` (the `claude -p` version of the real Claude Code check), made on 2026-11-28 on the build Mac. It says `OVERALL: FAIL: 0 of 2 working folders showed a real helper hearing a signed change`. Its first three lines are a note added the same day; the rest is the run's output as recorded. Running `run.sh` again overwrites it.

Why it failed, from the file itself: the run started the gatekeeper, signed version 1, installed the hooks in two working folders and started a real Claude Code helper (haiku) in each. In both folders `claude -p` answered `Failed to authenticate: OAuth session expired and could not be refreshed`, so no helper took a task or ran a tool. The failure was Claude Code's login, not the hooks. The file's own note says the same.

Which later run passed: `checks/output/hooks-real-check-2026-11-28/check.txt` (the same day, made with `tools/hooks-real-check/desktop_check.py`, Claude Code in the desktop app, haiku). It ends `RESULT: PASS: 1 claude-code Agent(s); task taken; one.txt recorded; Heard item for version-laptop-v2 exists`. Its other files (`session-events.txt`, `signed.json`, `settings.local.json`) are in the same folder. The run on 2026-12-03 with four real helpers is in `say-back-*.txt` here. All of it is listed in `docs/evidence.md`.
