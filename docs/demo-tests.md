# The demo tests

Each step of a demo (`docs/demo.md`) can have a test, kept in the team's own project folder. This laptop runs it on its own checkout and records the result in the graph as a `TestRun` item `OF` the `DemoStep`. Only results travel between laptops, never commands. The runner is `src/gatekeeper/demotests.py`; the command (`src/gatekeeper/demotestscmd.py`) is `python -m gatekeeper demo test`. It is behind the switch `demo_tests` (`src/gatekeeper/app/switches.json`, off): with it off every form of the command refuses with `error: the demo tests are switched off here (the switch demo_tests in src/gatekeeper/app/switches.json)` and nothing runs.

## The tests file
`demo-tests/tests.toml` in the checkout's top folder (`git rev-parse --show-toplevel`, else the folder itself):

```toml
# one table per demo step, by the step's id (as `python -m gatekeeper demo DIR` shows it)
[steps."demostep-maya-s1"]
run = "pytest -q demo-tests/test_texts.py"   # run by /bin/sh -c from the checkout's top folder
limit = 60                                    # seconds; default 120, at most 900
```

`demotests.load_tests(checkout)` answers `{step id: Test(step, run, limit)}`, or raises `DemoTestsError` with one plain line for each of these:
- no file: `no demo tests in this checkout: demo-tests/tests.toml is missing`
- a file that cannot be read, or is not valid TOML
- a top-level key other than `steps`
- a step key that is not a DemoStep id (`demostep-` and then the id rules of `schema.ITEM_ID`)
- `run` missing, not text, empty, over one line, or over 2000 characters
- `limit` that is not a whole number from 1 to 900 (a true/false is not one)
- any other key in a step's table (the step and the key are named)

A file with every table commented out is valid and holds no test.

## The command
`python -m gatekeeper demo test DIR [--project FOLDER] [--idea ID] [--step ID ...] [--list] [--init]`

DIR is the copy folder; `--project` is the project folder (default: the current folder), whose git top folder is the checkout. The steps are those of the copy's current demo (`demo.current_demo`), in the demo's order, read from the copy's graph read-only as `demo` reads it. No demo, no such idea, or more than one idea without `--idea`: one `error:` line, exit 1. Every handled error is one `error:` line on stderr and exit 1.

- `--init` writes `demo-tests/tests.toml` only if there is none (else `error: demo-tests/tests.toml already exists in ...: not overwritten`): a header saying what the file is, then for each current step a comment with its number and words and its table, commented out, with `# run = "..."` and `# limit = 120`. It copies the template (below) to `demo-tests/web_step.py` if that is not there (else `kept ...`). It prints what it wrote, and runs and records nothing.
- `--list` prints each step (`step N: words`) and under it `run: COMMAND (limit N s)` or `no test`. It runs and records nothing.
- Otherwise it first asks the gatekeeper to answer (`ping`). If none does: `error: the gatekeeper is not running, so no test was run (start it with ./start)`. Then it loads the tests file (an error is one line and nothing runs), refuses `--step` ids that are not steps of the current demo (`no such step in the current demo: ID; nothing was run`), and goes through the steps in order, or only the `--step` ones, one test at a time, never two at once. For each step it prints one line:
  - `step N: no test` (nothing is recorded)
  - `step N: passed in 3.2 s on commit abc1234`
  - `step N: failed (exit 1) in 0.4 s on commit abc1234; last line: TEXT` (the last non-empty line of the output, at most 200 characters)
  - `step N: timed out after 60 s on commit abc1234`

  with ` with uncommitted changes` after the commit when the checkout was dirty, and `outside git` in place of `on commit ...` when there is no commit. The last line is `N tests: P passed, F failed, T timed out; S steps have no test.` Exit 0 when at least one test ran and every one passed, else 1. If the gatekeeper does not take a result, the command stops there with one `error:` line.

## Running one test
`demotests.run_test(test, checkout)` starts `/bin/sh -c RUN` in the checkout's top folder with no input, its output and error together on one pipe, in a process group of its own. It answers `result` (`passed` for exit 0, `failed`, `timed out`), `exit_code` (text, empty when timed out), `seconds` (one decimal), `output`, `commit` and `dirty`. The commit (`git rev-parse HEAD`, empty outside git or with no commit) and `dirty` (`yes` when a tracked file differs from it, `git status --porcelain --untracked-files=no`; `no` otherwise and outside git) are read before the test runs.

**Environment.** Only these variables are passed on, from this program's own: `PATH HOME USER LOGNAME SHELL LANG LC_ALL LC_CTYPE TMPDIR TERM`; plus `CI=1`, `RELATE_NO_BROWSER=1`, `DEMO_TEST_STEP` (the step's id) and `DEMO_TEST_CHECKOUT` (the checkout's folder). Nothing else goes through: no API keys, tokens, `CLAUDE_CODE_*`, `RELATE_*`, nothing read from the Keychain.

**Output.** Read on a thread into a buffer that keeps only the last 64 KB, so a chatty test cannot fill memory. What the record keeps is the last whole lines that fit 2000 characters (`OUTPUT_MAX`), after: decoding as UTF-8 (a bad byte becomes a replacement mark); dropping colour codes and every control character except newline and tab; replacing anything shaped like a secret with `[hidden]` (`sk-ant-...`, `ghp_...` and the other GitHub token forms, `github_pat_...`, `xox?-...`, `AKIA` and 16 more characters) and the value of any variable of this program's environment whose name has KEY, TOKEN, SECRET, PASSWORD or AUTH in it and whose value is 8 or more characters. If one line alone is longer than the cap, its last 2000 characters are kept.

**Time limit.** At `limit` seconds the child's own process group gets SIGTERM (`os.killpg`; the child is the leader of its group), 5 seconds later SIGKILL. A test's helpers that stay in the group go with it. Nothing is stopped by name or pattern. The result is `timed out`.

## What a `TestRun` record holds
`demotests.testrun_actions(copy_name, step_id, result)` makes two requests: `add_item` of kind `TestRun` (id `testrun-<copy>-<8 hex>`) with the fields `result, commit, dirty, seconds, exit_code, output`, and `add_link OF` from it to the step. It never sets `at`: the gatekeeper sets that from the record's own time, so the time is the time the record was made, and a request that sets it is invalid. The test's `run` command, its limit and the environment are never in a record. `demotests.record_result(copy_dir, step_id, result)` sends them through the running gatekeeper's socket (`client.call` with `submit`), each of which must come back accepted, and answers the new id. It never writes a note for later (`client.note`): a noted record would carry the time it was taken in, not the time the test ran. The laptop's helper identity signs them; its slip needs `demotests.SLIP_LINES` (`add TestRun (...)`, `link TestRun OF DemoStep`).

## Only results travel
A record that arrives from another laptop holds a result and never a command. A runner runs only the commands in its own checkout's `demo-tests/tests.toml`, a file in the team's project folder that people change by the project's own review. So nothing that comes in through the shared folder can make this laptop run anything. The environment list means that whatever a test does not need (keys, tokens) is not there for it to leak into the output either, and the hiding above catches what does show up.

## The template
`src/gatekeeper/demotests_templates/web_step.py` is a data file `--init` copies; the repo's code and tests never import it. It is a short script an AI helper fills in for a web step: it reads `DEMO_URL` (default `http://localhost:3000`), starts Chromium headless only, goes to the page, has three marked example steps (click by role, wait for text, click a link and check the address), gives up after a total time limit, prints what it checked, exits 0 on success and 1 with the page's visible text (capped) on a failure. It uses `playwright.sync_api` only.

## What the reads show
(written with the reads)

## Running again after a change
(written with the re-run in `up`)

## Tests
- `tests/test_demo_tests_runner.py`: the tests file and every refusal, passed / failed / timed out (and the whole group gone), the output cap and hiding, the environment, commit and dirty, the record's shape.
- `tests/test_demo_tests_cli.py`: the command through a real `up` (two results recorded OF their steps, `at` set by the gatekeeper, no command in the change log), the switch off, `up` stopped, bad step ids and tests files, `--list`, `--init`.
