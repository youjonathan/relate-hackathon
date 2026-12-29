# The demo tests

Each step of a demo (`docs/demo.md`) can have a test, kept in the team's own project folder. This laptop runs it on its own checkout and records the result in the graph as a `TestRun` item `OF` the `DemoStep`. Only results travel between laptops, never commands. The runner is `src/gatekeeper/demotests.py`; the command (`src/gatekeeper/demotestscmd.py`) is `python -m gatekeeper demo test`. It is behind the switch `demo_tests`, which is on (`src/gatekeeper/app/switches.json`). To turn it off, set `demo_tests` to `false` in that file; the environment variable `RELATE_SWITCHES_ON` (read by `switches.py`) can only turn a switch on, so it cannot turn this one off. With it off every form of the command refuses with `error: the demo tests are switched off here (the switch demo_tests in src/gatekeeper/app/switches.json)` and nothing runs.

## The tests file
`demo-tests/tests.toml` in the checkout's top folder (`git rev-parse --show-toplevel`, else the folder itself):

```toml
# one table per demo step, by the step's id (as `python -m gatekeeper demo DIR` shows it)
[steps."demostep-jonathan-s1"]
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

**Any step.** One more table, `[steps."*"]`, is the test of every step that has no table of its own (a step a person writes in the app gets a made-up id, so no table can name it). It takes the same `run` and `limit` and the same checks; `"*"` is the only key that is not a step id. `demotests.test_for(tests, step_id)` is the one lookup: the step's own table, else the `"*"` table with the real step id filled in, else None. `demo test --list` marks a step served by it with `[the test for any step]`. The Clipboard template's `"*"` test is `demo-tests/shoot.py`, which opens the app's `dist/` at 393 x 852 and saves a picture to `DEMO_TEST_STILL`; when the app's source changed since `dist/` was built (git history decides), it rebuilds `dist/` first, and if it cannot it says so in one line and photographs the last build.

## The command
`python -m gatekeeper demo test DIR [--project FOLDER] [--idea ID] [--step ID ...] [--list] [--init]`

DIR is the copy folder; `--project` is the project folder (default: the current folder), whose git top folder is the checkout. The steps are those of the copy's current demo (`demo.current_demo`), in the demo's order, read from the copy's graph read-only as `demo` reads it. No demo, no such idea, or more than one idea without `--idea`: one `error:` line, exit 1. Every handled error is one `error:` line on stderr and exit 1.

- `--init` writes `demo-tests/tests.toml` only if there is none (else `error: demo-tests/tests.toml already exists in ...: not overwritten`): a header saying what the file is, then for each current step a comment with its number and words and its table, commented out, with `# run = "..."` and `# limit = 120`. It copies the template (below) to `demo-tests/web_step.py` if that is not there (else `kept ...`). It prints what it wrote, and runs and records nothing.
- `--list` prints each step (`step N: words`) and under it `run: COMMAND (limit N s)` or `no test`. It runs and records nothing.
- Otherwise it first asks the gatekeeper to answer (`ping`). If none does: `error: All-Nighter is not running, so no test was run (start it with ./start)`. Then it loads the tests file (an error is one line and nothing runs), refuses `--step` ids that are not steps of the current demo (`no such step in the current demo: ID; nothing was run`), and goes through the steps in order, or only the `--step` ones, one test at a time, never two at once. For each step it prints one line:
  - `step N: no test` (nothing is recorded)
  - `step N: passed in 3.2 s on commit abc1234`
  - `step N: failed (exit 1) in 0.4 s on commit abc1234; last line: TEXT` (the last non-empty line of the output, at most 200 characters)
  - `step N: timed out after 60 s on commit abc1234`

  with ` with uncommitted changes` after the commit when the checkout was dirty, and `outside git` in place of `on commit ...` when there is no commit. The last line is `N tests: P passed, F failed, T timed out; S steps have no test.` Exit 0 when at least one test ran and every one passed, else 1. If the gatekeeper does not take a result, the command stops there with one `error:` line.

## Running one test
`demotests.run_test(test, checkout)` starts `/bin/sh -c RUN` in the checkout's top folder with no input, its output and error together on one pipe, in a process group of its own. It answers `result` (`passed` for exit 0, `failed`, `timed out`), `exit_code` (text, empty when timed out), `seconds` (one decimal), `output`, `commit` and `dirty`. The commit (`git rev-parse HEAD`, empty outside git or with no commit) and `dirty` (`yes` when a tracked file differs from it, `git status --porcelain --untracked-files=no`; `no` otherwise and outside git) are read before the test runs. Every git command the runner runs sets `GIT_OPTIONAL_LOCKS=0`, so it never takes `.git/index.lock`.

**Environment.** Only these variables are passed on, from this program's own: `PATH HOME USER LOGNAME SHELL LANG LC_ALL LC_CTYPE TMPDIR TERM`; plus `CI=1`, `RELATE_NO_BROWSER=1`, `DEMO_TEST_STEP` (the step's id) and `DEMO_TEST_CHECKOUT` (the checkout's folder). Nothing else goes through: no API keys, tokens, `CLAUDE_CODE_*`, `RELATE_*`, nothing read from the Keychain.

**Output.** Read on a thread into a buffer that keeps only the last 64 KB, so a chatty test cannot fill memory. What the record keeps is the last whole lines that fit 2000 characters (`OUTPUT_MAX`), after: decoding as UTF-8 (a bad byte becomes a replacement mark); dropping colour codes and every control character except newline and tab; replacing anything shaped like a secret with `[hidden]` (`sk-ant-...`, `ghp_...` and the other GitHub token forms, `github_pat_...`, `xox?-...`, `AKIA` and 16 more characters) and the value of any variable of this program's environment whose name has KEY, TOKEN, SECRET, PASSWORD or AUTH in it and whose value is 8 or more characters. It also hides `sk-` keys of 20 or more characters, Google `AIza` keys, Stripe `sk_`/`rk_` `live`/`test` keys, whole private-key blocks, `-----BEGIN PGP PRIVATE KEY BLOCK-----` blocks, Hugging Face `hf_` tokens of 30 or more characters, the password of a `scheme://user:password@host` address (only the password), and the values in the checkout's own `.env` and `.env.*` files at its top folder, read when the test starts and never stored or printed. Those values are read as dotenv reads them: single quotes are literal; double quotes take `\"`, `\\` and `\n`; an unquoted value ends at a ` #` comment. The decoded value is hidden and, when it has several lines, each of its lines of 8 or more characters. `.env.example`, `.env.sample`, `.env.template` and `.env.dist` (and any `.env.*.example` and the like) are never read: they hold placeholders. Not hidden: a value shorter than 8 characters (a port, a mode), wherever it comes from. If one line alone is longer than the cap, its last 2000 characters are kept.

**Time limit.** At `limit` seconds the child's own process group gets SIGTERM (`os.killpg`; the child is the leader of its group), 5 seconds later SIGKILL. A test's helpers that stay in the group go with it. Nothing is stopped by name or pattern. The result is `timed out`.

Ctrl-C on `demo test` (or any error while a test runs) stops the test's whole process group, with SIGTERM and then SIGKILL after the grace time, before the command ends; the command exits with code 130 and records nothing for that step.

One test runs at a time per checkout: `run_test` takes an exclusive lock on a file (named by a hash of the checkout's real path) before the test starts, and lets it go when the test's process group is gone. The files are in one folder of the user's own that does not depend on `TMPDIR`, so a Terminal, `up` under launchd, ssh or cron all take the same lock: `~/Library/Caches/relate-hackathon/demo-tests/` on macOS, `$XDG_CACHE_HOME/relate-hackathon/demo-tests/` (else `~/.cache/...`) elsewhere, the home being the account's own, not `$HOME`. The folder is made with mode 0700 and is refused (the test does not run, and says why) when it is a symlink, not this user's own, or open to group or others; the lock file is opened without following a symlink, mode 0600. Only tests set `RELATE_DEMO_TESTS_DIR` to put the folder elsewhere. A second caller (`demo test` or `up`'s re-run) waits, honouring its stop signal; `demo test` prints one line saying it is waiting, waits with no time limit, and Ctrl-C ends the wait.

## What a `TestRun` record holds
`demotests.testrun_actions(copy_name, step_id, result)` makes two requests: `add_item` of kind `TestRun` (id `testrun-<copy>-<8 hex>`) with the fields `result, commit, dirty, seconds, exit_code, output`, and `add_link OF` from it to the step. It never sets `at`: the gatekeeper sets that from the record's own time, so the time is the time the record was made, and a request that sets it is invalid. The test's `run` command, its limit and the environment are never in a record. `demotests.record_result(copy_dir, step_id, result)` sends them through the running gatekeeper's socket (`client.call` with `submit`), each of which must come back accepted, and answers the new id. It never writes a note for later (`client.note`): a noted record would carry the time it was taken in, not the time the test ran. The laptop's helper identity signs them; its slip needs `demotests.SLIP_LINES` (`add TestRun (...)`, `link TestRun OF DemoStep`).

## Only results travel
A record that arrives from another laptop holds a result and never a command. A runner runs only the commands in its own checkout's `demo-tests/tests.toml`, a file in the team's project folder that people change by the project's own review. So nothing that comes in through the shared folder can make this laptop run anything. The environment list means that whatever a test does not need (keys, tokens) is not there for it to leak into the output either, and the hiding above catches what does show up.

A result's laptop, and whether it is this laptop's own, come from the `copy` of the change-log records that added the `TestRun` and linked it `OF` the step, never from its id; a link written by any other copy does not count (`docs/demo-check.md`, "Test results").

## The template
`src/gatekeeper/demotests_templates/web_step.py` is a data file `--init` copies; the repo's code and tests never import it. It is a short script an agent fills in for a web step: it reads `DEMO_URL` (default `http://localhost:3000`), starts Chromium headless only, goes to the page, has three marked example steps (click by role, wait for text, click a link and check the address), gives up after a total time limit, prints what it checked, exits 0 on success and 1 with the page's visible text (capped) on a failure. It uses `playwright.sync_api` only.

## A test's picture
With the switch `pins` on, the runner gives a test's command `DEMO_TEST_STILL`, a path in the run's own temporary folder. A test that saves a PNG there leaves the step's picture: `up` stores it and records it as a Picture of the step (`demotests.record_still`, source `demo-step`) after the result is recorded. It never changes the result and never raises; with the switch off the variable is not given and nothing is recorded. The web step template saves a picture of the whole window there (`docs/pins.md`, "Demo step stills"). `tests/test_pins_demo_still.py` checks it.

## What the reads show
With the switch on, each step's newest result (`test`, with its one-sentence `line`) and the reasons to test it again (`test_again`) are read from the graph, and a step whose newest test failed or timed out is "broken (test failed)". A passing test never makes a step "worked": that stays a person's confirmed "I ran it and it worked". Where they show:
- The Demo section of Event ("Can we demo right now?"): each step's test line, the reasons to test again and the test's output one click away.
- The home screen (Event): the test line in each required item's row and under "Shown by".
- The commands `demo` and `event`, and `./try`: a line under each step and one "To test again" line for each reason.
- The shared agent in Talk: facts about each step's test and each reason to test again (`docs/talk.md`, "Demo test facts").

The shapes of `test` and `test_again`, the new state and what the reads cannot see are in `docs/demo-check.md` ("Test results"), the home screen's in `docs/event-check.md`.

## Running again after a change
`python -m gatekeeper up DIR ... --project FOLDER` (`start` passes the project it runs in; the folder comes only from this laptop's own command line, never from a record) runs a step's test again by itself, with the switch `demo_tests` on. With the switch off, or with no `--project`, nothing runs, no thread is made and `state.json` has no `demo_tests` part.

**When.** After each sync round and after each change the gatekeeper accepts, the `gatekeeper-demo-tests` thread asks `demostate.runner_view` (on its own read-only connection, not the writer thread's: `docs/always-on.md`) and picks each step where all three hold: this laptop's own newest result exists (`test` is not None: a step this laptop never tested, or that only another laptop tested, is never run here); `test_again` is not empty; and this checkout's own `demo-tests/tests.toml` has a test for the step. The command comes only from that file (`demotests.load_tests`): nothing in a record is used as or in a command, a path, an argument or an environment value; the only record-derived value a test sees is the step id in `DEMO_TEST_STEP`. A tests file that cannot be loaded runs nothing and is said once on stderr and in `state.json` (`demo_tests.error`).

**How.** One test at a time, on that thread, steps in the demo's order; never two at once. Each result is recorded on the writer thread through the gatekeeper's `_submit` with `demotests.testrun_actions` (not through the socket), signed by this laptop's helper as the command's results are, and shared at once. A failing or timed-out test is a result like any other.

**No loop.** What was run is remembered for each step as the newest result's id together with the reasons then given. The same pair is never run again: a re-run that is recorded makes a newer result whose own record clears the reasons, and a re-run that could not be recorded (the slip refuses a `TestRun`, say) leaves the same pair, so the test is not run over and over until a new reason arrives. A result's own record is never a reason, and nothing but a new reason makes a step run again.

**Stopping.** `demotests.run_test(test, checkout, stop)` takes an optional `threading.Event`; with none it behaves as before. When it is set while the test runs, the test's whole process group gets SIGTERM and, after `GRACE` seconds, SIGKILL, and `TestStopped` is raised: a stopped test has no result and records nothing. `up` passes its own stop event, so stopping `up` stops a running test and leaves no process of its group.

**The state.** `state.json` gains `demo_tests` (only with the switch on and a project given): `{"on", "project", "running", "last", "error"}` (`docs/always-on.md`, "The state file").

`up` reads the demo steps on its own read-only connection and only when the change log has grown or the checkout's HEAD has moved since its last look; it covers every idea that has a current demo, and a read that fails is shown in `state.json` as `demo_tests.error` instead of the re-runs stopping without a word.

## Tests
- `tests/test_demo_tests_runner.py`: the tests file and every refusal, passed / failed / timed out (and the whole group gone), the output cap and hiding, the environment, commit and dirty, the record's shape.
- `tests/test_demo_tests_up.py`: the re-run through a real `up` (switch off, no project, a signed change under a tested step runs its test once and records it with no command in the record or the log, a step only another laptop tested or with no test in the local file is not run, no loop, a failing test is not a reason, a change signed while `up` runs, a result that cannot be recorded does not loop, stopping `up` leaves no process of the test's group, `state.json`'s `demo_tests` part, `start` passes `--project`); the stop signal of `run_test` is tested in `tests/test_demo_tests_runner.py`.
- `tests/test_demo_tests_cli.py`: the command through a real `up` (two results recorded OF their steps, `at` set by the gatekeeper, no command in the change log), the switch off, `up` stopped, bad step ids and tests files, `--list`, `--init`.
- `tests/test_demo_test_state.py`: the reads in `demostate` (`docs/demo-check.md`, "Test results").
- `tests/test_demo_tests_trust.py`: a teammate's malformed or misleading records: every read survives, the laptop and ownership come from the records.
- `tests/test_screen_demo_tests.py`: the Demo screen with the switch on, and its switch-off output pinned by SHA-256 hashes.
- `tests/test_event_demo_tests.py`: `event_state(..., tests=True)`, `GET /api/event`, the `event` command and `./try` (`docs/event-check.md`).
- `tests/test_screen_event_demo_tests.py`: the home screen with the switch on, and its switch-off output pinned by hashes.
- `tests/test_talk_demo_tests.py`: the shared agent's demo test facts (`docs/talk.md`).

## Notes for agents (from CLAUDE.md)

- The demo tests (`docs/demo-tests.md`, switch `demo_tests`): `src/gatekeeper/demotests.py` (the runner and the record shapes; `hooks` and `always_on` import it, so it never imports `cli`), `demotestscmd.py` (the `demo test` command) and `demotests_templates/web_step.py` (the web step's template, a data file that `--init` copies; no code or test imports it). The test files: `tests/test_demo_tests_runner.py`, `test_demo_tests_cli.py`, `test_demo_tests_up.py`, `test_demo_tests_any_step.py`, `test_demo_test_state.py`, `test_screen_demo_tests.py`, `test_event_demo_tests.py`, `test_screen_event_demo_tests.py`, `test_web_shim_switch.py` (with `tests/js/web_shim_switch_check.mjs`), `test_talk_demo_tests.py`, and the parity cases in `test_web_event.py`. `tests.toml` may hold one catch-all table `[steps."*"]`, the test of any step with no table of its own (`demotests.test_for` is the one lookup; the Clipboard template's `demo-tests/shoot.py` takes a picture for any step). `run_test` is the one place a demo test runs: it holds the per-checkout lock, stops its process group on any exception, and hides secrets; callers never start a test's command themselves. Every git command it runs goes through `_git` in `src/gatekeeper/demotests.py`, which sets `GIT_OPTIONAL_LOCKS=0`. A test result's laptop and ownership come from the `copy` of the change-log records that added the `TestRun` and linked it `OF` the step, never from the id; any field of a `TestRun` can hold any value, so the reads treat each field as untrusted text and never let one break a read or reach a terminal (`tests/test_demo_tests_trust.py`). `up`'s demo-tests thread never reads on the writer thread: it uses its own read-only connection (`pagedata.ReadOnlyConnection`) and looks only after the change log grew or HEAD moved.
- `event_state(..., tests=False)`: with `tests` on, each `steps` entry also has `state`, `test` and `test_again`, and the answer has `tests`. Every caller passes `switches.is_on("demo_tests", <copy folder>)`.
- `demo test DIR [--project FOLDER] [--idea ID] [--step ID ...] [--list] [--init]`: runs each current demo step's test (the checkout's `demo-tests/tests.toml`) on this laptop and records each result as a `TestRun` OF the step; `--list` shows the tests, `--init` writes a starter file; refuses while the switch `demo_tests` is off (`docs/demo-tests.md`).
