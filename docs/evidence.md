# Evidence: what was tested, and what was not

"Tested by us" holds only what a test or a recorded check shows, with where the evidence is. "Not yet" holds what is not built or has not been tested.

## Tested by us

| What | Evidence |
| --- | --- |
| `./setup` then `./try` from a fresh `git clone`: on macOS arm64 and in `python:3.12-slim` containers (Linux x86_64 and Linux arm64), all on 2026-11-28; a second `./setup` changed nothing; `./try` output identical to the main checkout's | `checks/fresh_clone.sh`, `checks/output/fresh-clone-mac.txt`, `checks/output/fresh-clone-linux.txt`, `docs/install.md` |
| A wrong download is caught: a wrong SHA256 leaves no `.tools/relate` | `tests/test_setup_script.py` |
| Relate: a reader beside the writer, a second writer's "storage locked" error, a read-only live server that follows a writer (within about 0.25 s), the seven write shapes in Cypher (relate-db and `relate` 1.3.0) | `checks/output/a_writer_and_readers.txt`, `b_write_conflict.txt`, `c_mcp_follows_writer.txt`, `e_cypher_shapes.txt` (`checks/README.md`) |
| `./try`, `./try whatif` (saves nothing), `./try --pace` | `tests/test_try.py` (the message), `tests/test_sorting.py::test_what_if_leaves_the_graph_exactly_as_it_was` (the store is unchanged), `tests/test_session.py`; each command was also run by hand on 2026-11-28 |
| The sorting: stop, warned, carry on, heard, with the path for each | `tests/test_sorting.py`, `tests/test_try.py` |
| The signed change: every check on the laptop, on arrival and on replay; a helper cannot sign one | `tests/test_changes.py` (with software passkeys) |
| The passkey signature check: each step of `verify_assertion`, with one changed character refused | `tests/test_passkeys.py` (software passkeys) |
| Syncing, the waiting rule, three copies reaching the same graph and the same labels in 24 arrival orders | `tests/test_sync.py`, `tests/test_three_copies.py` |
| Clashes and settling | `tests/test_clashes.py`, `tests/test_clash_convergence.py`, `tests/test_clash_wiring.py` |
| The three labels | `tests/test_labels.py` |
| `up`: serving the hooks, heard records surviving a kill (5 times), a graph that differs after a kill rebuilt from the log | `tests/test_always_on.py` |
| The hooks, fed Claude Code's hook JSON against a real running `up`: `record`, `tell` and `stop` settings, guarded settings, work noted while the gatekeeper is down | `tests/test_hooks.py` |
| The dark line, both kinds (a helper's program ended, the gatekeeper killed), five runs each in fresh folders, with every process the scene started gone afterwards | `tests/test_darkline.py` |
| The page's data layer and server, answering through Relate's real read-only server | `tests/test_pagedata.py`, `tests/test_pageserver.py` |
| The app's write routes, with a software passkey: draft, preview, challenge, sign, admission, each refusal, and that the page server holds no key and no file open for writing | `tests/test_app_writes.py` |
| The Notes assistant's suggestions, with a stand-in for Anthropic: the rules every suggestion must pass (on shared fixtures), the request's shape, each failure ending as one plain line without the key, the page server's four routes and the suggestions folder, the key, relay and none sources, and that the relay's copy of the contract is byte-identical. No real model is called | `tests/test_assistant.py`, `tests/fixtures/assistant/`, `docs/assistant.md` |
| The relay (`relay/`), run locally in `node` with a stand-in for Anthropic and a fake Cloudflare environment: what it accepts and refuses, its limits (100 a day, 10 an hour per address), the same rules on the same fixtures, and that no key reaches a log or an answer. It needs `node`; it is not part of pytest or Modal | `relay/test/relay.test.mjs` (`node --test relay/test/*.test.mjs`), `relay/README.md` |
| The app's frame, five screens (Product, the page for one change, AI helpers, New change, Notes) and the Graph's links to other screens, run in `node` against made-up answers that hold the saved example's values. They need `node` and skip without it, so they run on the Mac, not on Modal | `tests/test_pageserver.py` (the frame), `tests/test_screen_product.py`, `tests/test_screen_change.py`, `tests/test_screen_helpers.py`, `tests/test_screen_new.py`, `tests/test_screen_notes.py`, `tests/test_screen_graph_links.py` |
| Writing and signing in the app, in headless Chromium with Chromium's virtual authenticator in place of a fingerprint reader: a passkey made through the page, the owner's three commands, three versions signed in New change, and `/api/changes` agreeing with what was written. The tool prints one `ok:` line for each check and exits 0 only when all pass. The run on `main` at e933d85 on 2026-12-01 passed every check and exited 0 | `tools/app-check/sign_check.py` (`tools/app-check/README.md`), `checks/output/app-check-2026-12-01.txt` |
| A still picture of each screen on the saved example, 48 seconds after the signing (Product, a part, a change, AI helpers, Graph, Notes, New change, and Product before the change), taken by the app's own pages in headless Chromium; the tool exits 0 only when all eight are taken and the page console has no error. It does not compare them with the design; pictures taken with this tool are in `docs/screens/`. The run on `main` at e933d85 on 2026-12-01 took the first seven (New change was added after it), had no page console error, exited 0 and left nothing running | `tools/screen-stills/stills.py` (`tools/screen-stills/README.md`), `checks/output/screen-stills-2026-12-01.txt` |
| **A real Claude Code helper heard a signed change.** Claude Code in the desktop app, Haiku model, one helper in one working folder on one Mac, hooks in the `tell` setting, on 2026-11-28. The helper took a task, wrote `one.txt`, and a watcher script (not a person) signed version 2 in Maya's name, with a software passkey held in memory, the moment `one.txt` appeared (`tools/hooks-real-check/desktop_check.py`). The helper heard Maya's sentence word for word and its Heard record was made. | The saved files `check.txt`, `session-events.txt`, `signed.json` and `settings.local.json` in `checks/output/hooks-real-check-2026-11-28/`. `tools/hooks-real-check/desktop_check.py` makes the same check again. |
| Time in that real check: **about 5 seconds** from signing (22:18:27 UTC; `signed.json` shows the same moment as 14:18:27 Pacific time) to the Heard record (22:18:32 UTC). Of the 5 seconds, 4.5 were the hook itself running. The hooks themselves took 13.2 seconds at the session's start and 4.5 seconds after a tool call. | `checks/output/hooks-real-check-2026-11-28/` |

How much each covers: the real hooks check covers 1 helper, in the `tell` setting, so the helper heard and chose to stop; the hooks did not block it. The `stop` setting, which refuses a tool call, is tested with hook JSON in `tests/test_hooks.py`, not with a real Claude Code session. The tests of the whole example use scripted helpers.

The tests above are in `tests/`. Three runs, each with the commit it belongs to:

- **Quick set, on the Mac, at commit `f75f53b` (the same code as `ada7392`):** `.venv/bin/python -m pytest -m quick` passed 1004 tests in 87.9 seconds (`checks/output/quick-2026-12-02.txt`); the Mac is busy, so expect 90 to 160 seconds. It covers the core safety checks: signatures, permission slips, refusals, replay and rebuild, sync arrival.
- **Whole suite, on Modal (Linux x86_64, 6 containers, each with `./setup` and the real Linux `relate` program), at commit `15fa4d1`:** 1536 passed, 227 skipped, 0 failed, 1 deselected (the one `realtime` test), across 51 test files, in `checks/output/full-suite-modal-2026-12-02-201108Z.txt`. The 227 skipped are tests that need `node`, which Modal's machines lack; they run on the Mac. The `realtime` tests measure the real clock and run on a quiet machine: `.venv/bin/python -m pytest -m realtime`.
- **Whole suite, on Modal, at the earlier commit `0706f87`:** 1302 passed, 1 deselected, in `checks/output/full-suite-modal-2026-11-29-021831Z.txt`; the same count passed on the Mac then. That figure belongs to that commit only: the suite has grown since. `checks/README.md` lists the Linux differences the first Modal runs found.

The Modal output files saved so far, including the one at `15fa4d1`, contain two lines near the top: `Error in sitecustomize; set PYTHONVERBOSE for traceback:` and `PermissionError: [Errno 13] Permission denied: '/pkg/sitecustomize.py'`. Modal's container sets `PYTHONPATH=/pkg/:/root/`, and `/pkg/sitecustomize.py` is readable only by root, while the tests run as a plain user, so each Python process prints that line. It changes no test result. `checks/modal_tests.py` now runs the tests without that `PYTHONPATH`, so outputs made after that change do not have the line.

## Not yet

| What | Where it is stated |
| --- | --- |
| Windows | `docs/install.md` |
| An Intel Mac (macOS x86_64): the release file is listed in `./setup` but was never run | `docs/install.md` |
| Linux on real hardware (the Linux runs were in containers on an Apple silicon Mac); Linux other than Debian | `docs/install.md` |
| The release's signature file (`SHA256SUMS.sig`) is not checked: `SHA256SUMS` catches a damaged or swapped download, not who published the release | `docs/install.md` |
| Codex's and OpenCode's hooks: there are none here; those helpers show as Agents only when something else records them | `docs/hooks.md` |
| Syncing through a private git repository: the copies swap records through a shared folder | `docs/sync.md` |
| Two real laptops: the tests and the scene run several copies on one Mac | `tests/test_three_copies.py`, `tests/test_darkline.py` |
| Signing in the app with a real fingerprint reader: a run on one is not recorded; the app has been checked only with Chromium's virtual authenticator | `tools/app-check/README.md`, `docs/passkeys.md` |
| A real model call: no Anthropic key was on the build Mac, so the assistant has only answered through a stand-in. How Claude answers (quality, whether its quotes are exact, time, cost) and the request against the real service are untested | `docs/assistant.md` |
| The relay deployed: it has run only in tests; nothing has touched Cloudflare. The steps are written for the owner | `relay/README.md`, `docs/assistant.md` |
| Notes' own unsigned sections ("Who it is for", "Not decided yet"), a suggestion's edits shown as added lines like a code editor, the assistant's chat and "Add a picture": not built. Notes shows what has been signed | `docs/app-screens.md` |
| Pictures on Product: the screen draws none | `docs/app-screens.md` |
| The Graph with a part pressed (pressing a part draws nothing different) and the Graph before a change is signed (it shows only "No change signed yet.") | `docs/app-screens.md` |
| A picture of the AI helpers screen six minutes after the signing, when theo-codex-1 hears: no picture is taken then. `tests/test_screen_helpers.py` runs the screen on made-up answers in which every helper has heard (theo-codex-1 at 360 seconds) and checks the Not heard chip is then empty | `tests/test_screen_helpers.py` |
| Everything the app draws that does nothing when pressed: search (the box and the side bar's button), the side bar's pencil button, the braces button, the Graph's filter chips and zoom box, "Show me around", "Command menu", "Copy a message for ...", "See how it came to this version", "See what it reaches", the change page's three-dot button, Parts tab and "All N parts", and the keyboard labels ("C" on every "New change" button, "↵" on "Open <helper>" and on the Graph's "Open change" and "Open helper", "G G" on "See it in the Graph") | `docs/app-screens.md`, "Drawn but does nothing yet" |
| A real Touch ID (or other device) passkey: only software passkeys are tested. The device check page `tools/passkey-check/` exists but a run on a real fingerprint reader is not recorded | `docs/passkeys.md` |
| A real Claude Code helper in the `stop` setting, and real helpers on two laptops | `checks/README.md` row (g) |
| `tools/hooks-real-check/run.sh` (the `claude -p` version): its last run failed at login before any helper ran a step, so it shows nothing | `tools/hooks-real-check/output/real-check.txt` |
| A run with no network after the first `./setup` | `docs/install.md` |
