# Code sweep, 2026-12-11

One whole-codebase review of All-Nighter at commit `83eda22d` (the tip of `main` when the sweep
started), against what Alex Deeb (founding engineer at Butter) said he checks in AI-written
code, against published engineering practice, and against the repo's own rules.

How it was done: eight reviewers each read one area (the gatekeeper's core; the hooks; the page
server; setup, join and install; the overnight run, crew and video; the app's screens; the
desktop app and relay; tests, docs and switches), two more gathered the practice checklist, and
the top findings were then re-checked by hand against the code. Nothing was run. Each reviewer
said which files it read in full and which only by search; that list is at the end.

- **Raw findings: 198** across the eight areas. Merged where several areas reported the same
  thing: **112 findings** below.
- **List A, safe tidying that cannot change behaviour: 38.** These are the ones applied on the
  branch `claude/code-sweep-f925bd`.
- **List B, changes that could change what the app does: 74.** None applied. They wait for
  Jonathan to choose.

---

## 1. The checklist (one page)

Marked **Alex** (his words, with the line of
`Recruiting/Butter Interview Transcript 2026-12-10.md` in the vault), a **named source**, or
**own judgement**. The web sources were opened on 2026-12-11; the quotes come from a fetched
digest of each page, so check a quote against the page before reprinting it.

**Comments and docs**
1. Comments are few and say why, not what or when. **Alex**, line 219: "it just creates like half the file's comments. Like, that's not, that's not what you should do in coding." Also Google's code review guide: comments "should not be explaining what some code is doing".
2. A comment or doc that no longer matches the code is fixed or removed. **PEP 8**: "Comments that contradict the code are worse than no comments."
3. Instruction files for agents stay short. **Anthropic, Claude Code best practices**: "Keep CLAUDE.md short". Also the vault's saved reel on pruning CLAUDE.md (`Resources/Saved Reels/Saved Reels.md`, line 81; the note says its claims were not checked).

**Numbers, names, readability**
4. No unexplained numbers or strings. **Alex**, line 219: "no magic numbers, right? They just put like 25 times 3. Like, where's, where's this coming from, right? So store those in a constant."
5. Code is split so a person can read it. **Alex**, line 225: "in one line it'll throw like 20 statements, but that's really hard for a human to read. So how do we split it up". Also **Google's Python guide**: "Prefer small and focused functions."
6. Names say what the thing is. **Alex**, line 225: "storing very generic variable names and like I need to know what this means". Also Google's code review guide: "Did the developer pick good names for everything?"
7. A true/false value reads as one. **Alex**, line 225: "if it's a Boolean, it should start with like is or has or was".
8. Types are visible at a glance. **Alex**, line 225: "at a quick glance know, like, what is this ... We use TypeScript, so it's easy to know the types." For Python: **Google's Python guide**, "You are strongly encouraged to enable Python type analysis".

**Structure**
9. One pattern for one job, across files. **Alex**, lines 225 to 231: "the code base has a very good strong patterns to follow" against "AI is coding everything. It can just create a whole mess ... Each file is basically like its own router, its own this, its own that."
10. No dead code, and a finished feature loses its on/off switch. **Own judgement**, and Jonathan's own shipping rule 3 ("Remove a flag once its feature is fully on").
11. A module's private names (leading underscore) are used only inside it. **Own judgement** (PEP 8's naming convention).

**HTTP**
12. The method fits the act. **Alex**, line 219: "it's using the wrong type of HTTP request instead of using like a DELETE, it's using an HTTP PUT or like a POST." **MDN, HTTP request methods**: GET "should only retrieve data".

**Errors and safety**
13. Never a catch-all that hides a failure. **PEP 8**: "mention specific exceptions whenever possible".
14. A person never sees a traceback, raw exception text or a file path. **Own judgement.**
15. Every child process has a time limit and is called with an argument list, never a shell. **Python `subprocess` docs**: "it is recommended to pass args as a sequence".
16. Decisions are made on types and codes, never on the wording of a message. **Own judgement.**
17. Electron: context isolation on, sandbox on, every IPC sender checked, navigation limited, a Content Security Policy set. **Electron security checklist**: "Enable Context Isolation", "Validate the sender of all IPC messages", "Define a Content Security Policy".
18. Untrusted text reaches a page as text, not HTML. **OWASP XSS Prevention Cheat Sheet**: "remove references to unsafe sinks like innerHTML."
19. A download that will be run is checked against a hash that did not come from the same place. **Own judgement.**

**Tests, tooling, review**
20. Software work is more than code: linters and automatic tests on every pull request. **Alex**, line 159: "There's tooling, there's Git, there's Linters, as you mentioned, there's CI/CD." **GitHub, reviewing AI-generated code**: "Always run automated tests and static analysis tools first."
21. A test must be able to fail, and its name says what it checks. **Google's code review guide**: "Tests do not test themselves". The vault's saved reel (line 38): ask which test would fail if the code were wrong.
22. Each correction to an agent becomes an automatic check, not another instruction line. Vault, `Resources/Saved Reels/Saved Reels.md` line 40 (a reel about Lauren Tan; the note says it was not checked).
23. A person reads all the code. **Alex**, line 219: "I'm the only engineer on the team, so I review all the code." **Simon Willison**: "Your job is to deliver code you have proven to work."
24. A foundation built by hand first. **Alex**, lines 231 to 237: "I've always built the structure and foundation ... by hand and then use AI to after that." (Not something a sweep can apply; it explains why items 9 and 10 score worst here.)

**How the codebase scores against it**

| Item | Verdict |
|---|---|
| 1 Comments | Mixed. Docstrings are careful, but one marker comment, `# stand-in words (picks page)`, appears about 1,750 times, and a few comments narrate how the code was built. |
| 2 Docs match code | Mostly true; 14 places found that do not (B and A lists). |
| 3 Short instruction file | No. `CLAUDE.md` is 233,702 bytes. |
| 4 Numbers | Mixed. Many limits are named with units; about 80 bare numbers remain. |
| 5 Readable | Weakest point. `hooks.py` is 5,830 lines, `runner.py` 2,667; about 1,000 lines are over 140 characters. |
| 6, 7 Names | Mixed. Good module and function names; many one-letter locals and true/false names without is/has. |
| 8 Types | Python return types mostly present, parameters often not; JavaScript has no JSDoc at all. |
| 9 One pattern | Weakest point with 5. Six ways of routing, about 30 atomic file writers, 7 ways to stop a process group. |
| 10 Dead code, switches | 25 of 36 switches are on and still carry an off path; a few dead functions. |
| 11 Private names | About 400 calls into other modules' underscore names. |
| 12 HTTP | One clear wrong method, three GETs that start work. |
| 13, 14 Errors | Raw error text reaches screens in about 40 places. |
| 15 Child processes | Good (no `shell=True` anywhere), except a few calls with no time limit. |
| 17, 18 Electron and pages | Strong. This is the best-kept part of the repo. |
| 19 Downloads | Partly: Python's hash is pinned on Windows; others are checked against a hash from the same place. |
| 20 Tooling | No linter, no formatter, and no automatic test run on a pull request outside Windows. |
| 21 Tests | 8,389 tests and careful fencing from the real machine; a few tests cannot fail. |

---

## 2. Done well (brief)

- **Every write to the graph is a parameterised statement**, and names enter a statement only after the kinds file vouches for them (`src/gatekeeper/cypher.py:19`, `store.py:239`).
- **Signatures have exactly one valid spelling**; the owner key is encrypted with scrypt and AES-GCM with bounds checks (`keys.py:53`, `:121`, `:172`).
- **Arrival and replay share one pure decision**, so a rebuilt copy reaches the same graph as a live one (`ledger.py:144`).
- **Slips fail closed**: two different signed slips at one version block the helper (`slips.py:447`).
- **The Electron app follows the security checklist**: context isolation, sandbox, no node integration, every permission request denied, every IPC sender checked, a strict Content Security Policy, and no `innerHTML` in any of its pages (`desktop/main.js:253`, `:833`, `desktop/lib.js:73`).
- **Secrets travel only on standard input**, never in an argument, environment variable or log; the owner-key buffers are zeroed (`desktop/startrun.js:256`, `overnight/procs.py:54`).
- **No `shell=True` anywhere** in the page server's area; every child process gets an argument list.
- **The page server has one gate and one body reader** for every request (Host, Origin, JSON type, size) and serves app files only by name from a fixed table (`pageserver.py:205`, `:224`, `:357`).
- **Screens escape server values at the last step** before `innerHTML`, and signing checks the statement and its hash before asking for the passkey (`app/app.js:519`).
- **Tests are fenced off from the real machine**: stub `claude` and `codex` first on the PATH, a closed port for Anthropic, a guard that fails any test that reads the real Keychain item (`tests/conftest.py:11`, `:264`).
- **Processes are stopped by id with checks** that the id still belongs to the same program (`overnight/procs.py`, `overnight/stamp.py`).
- **`install.sh`** uses `set -eu` with `pipefail`, quotes consistently, checks the join code's shape before anything runs, and refuses a worktree (`install.sh:128`, `:383`).
- **The README's "What has not been tested" section** is plain and honest, and almost every path the docs name exists.

---

## 3. List A: safe tidying that cannot change behaviour (38, applied on the branch)

Grouped the way they are applied: each group touches its own files and is one commit. "Tests"
says what already covers the code touched. Every item's risk to behaviour is **none** unless it
says low.

### Group 1: docs that contradict the code (Markdown only)
| # | Where | What is wrong | Fix |
|---|---|---|---|
| A1 | `CLAUDE.md` "The app_setup switch" (first sentence, and "tests of the off case leave it unset"); `docs/judge-path.md:22`; `docs/app-screens.md:32` | Say `app_setup` ships off; `switches.json` ships it `true`. The lists in `app-screens.md` leave out `app_setup`, `tabs_seven`, `part_reports`, `product_live`. | Say what the file says; off-case tests use a switches file of their own. |
| A2 | `CLAUDE.md:16`, `:27`, `:192`; `docs/evidence.md:29` | Say the Modal image has no `node`. It has had node 22 since `5ffb9cc2` (`checks/modal_tests.py:68-80`), so sessions run about 1,500 screen tests on the laptop for no reason. | Say the node-backed tests run on Modal. |
| A3 | `CLAUDE.md:18` | Gives `RELATE_DIR`'s default as both `~/All-Nighter` and `~/Relate` in one bullet; `install.sh:20` uses `~/All-Nighter`. | One default. |
| A4 | `CLAUDE.md:127` | Says the invite line shows `~/Relate/join`; the code shows `~/All-Nighter/join` (`invitecodes.py:292`). | Match the code. |
| A5 | `CLAUDE.md:19` | "four more ... subcommands", then lists five. | "five". |
| A6 | `CLAUDE.md:66`, `:70`; `docs/questions.md:135`; `docs/already-built.md:110` | Name three test files deleted in `b711cdef` and `64d98077`. | Drop the names. |
| A7 | `CLAUDE.md` "The README" | Names `try-more.md`, `limits.md`, `evidence.md`, `screens/README.md`; the README links `evidence-and-checks.md`, `relate-in-detail.md`, `screens-in-detail.md`, `setup-in-detail.md`. | List the files the README links. |
| A8 | `DISCLOSURES.md:10` | "One package is copied into the repository"; a second, `@xterm/xterm` 6.0.0 (MIT), is in `src/gatekeeper/app/vendor/xterm/` since `f62845a0`. The contest rule asks for reused code to be listed. | Add it, pointing at its `SOURCE.md`. **Flagged for Jonathan: this is the contest's disclosure file.** |
| A9 | `desktop/README.md:26` | Says the window title is the code name; the code uses the display name (`desktop/main.js:345`). | Match the code. |

Tests: none cover docs.

### Group 2: the gatekeeper's core (docstrings, unused imports, comments)
| # | Where | What is wrong | Fix |
|---|---|---|---|
| A10 | `actions.py:1`, `:88`; `demo.py:1`, `:112`, `:200`; `event.py:1`, `:474`, `:761`; `cypher.py:1`; `gatekeeper.py:751` | Docstrings give old counts ("six typed write actions" for eight, "the two statements" for six or ten, "exactly one statement" for lists). | Describe what each covers now, without a count. |
| A11 | `cli.py:8` (`base64`), `event.py:29` (`ITEM_ID`), `store.py:26` (`DemoSteps`) | Imported and never used. | Remove, after a grep shows no other file imports them from there. |
| A12 | `store.py:24`, `always_on.py:39` | A comment sits above the wrong line. | Move each to the line it describes. |
| A13 | `gatekeeper.py:1447` (`need =tuple(`), `sorting.py:28-30`, re-imports at `gatekeeper.py:570`, `:1672`, `always_on.py:921`, `:958`, `event.py:1036` | Spacing slip, three blank lines, a module imported again inside a function that already has it. | Tidy. |
| A14 | `kindsupgrade.py:27-52`, `:162` | `from_sha256` is checked and never used afterwards, with no word on why. | One docstring sentence: the field is carried by signed records and is informational. |
| A15 | `cli.py:1006`, `:1088`; `sync.py:356`; `trycmd.py:135` | Dense one-liners (a conditional inside an f-string; a chained `if ... if ... else`). | Name the intermediate value on its own line; same result. Risk low. |

Tests: the quick list (`pytest -m quick`) covers all of these files.

### Group 3: the overnight run, crew and video
| # | Where | What is wrong | Fix |
|---|---|---|---|
| A16 | `overnight/stamp.py:146` `time_up`, `overnight/checks.py:308` `last_round`, `overnight/usage.py:502` `_last_stamp` | No caller anywhere in `src/`. | Delete each one that no test calls either. |
| A17 | `overnight/merge.py:184` (`3`), `runner.py:1572` (`5`), `runner.py:1615` and `slots.py:405` (`10.0`, `5.0`), `stamp.py:46` (`20`) | Waits and sizes as bare numbers. | Named constants with the same values. |
| A18 | `runner.py:534`, `:1042`, `:1755`; `checks.py:395`; `__main__.py:60` (20 minutes); `runner.py:974` and `__main__.py:63` (4 helpers) | One default typed in five places. | One constant each in `overnight/layout.py`. |
| A19 | `video/check.py:273`, `:280`, `:310` | The messages say "500 MB" beside the constant `MAX_DOWNLOAD`. | Build the text from the constant (same words today). |
| A20 | `overnight/safety.py:21-26` comment | "`tools/real-session` is Monday's": a note about the build week, not the code. | Say what the import is for. |
| A21 | `crewchoice.py:106` | `# noqa: A001 (the brief's name)` points at a brief no reader has. | Drop the bracket. |

Tests: `tests/test_overnight_*.py`, `tests/test_crewchoice.py`, `tests/test_video_check.py`.

### Group 4: the hooks and their helper modules
| # | Where | What is wrong | Fix |
|---|---|---|---|
| A22 | `handoutauto.py:18` `CONFIRM`, `:33` `HANDED`; `signins.py:37` `LABEL_MAX` | Constants nothing reads. | Delete each one no test reads. |
| A23 | `hooks.py:1896`, `:1904`, `:2099`, `:2154`, `:2198` (`del kept[:-200]`); `:1636-1637` (`500`, `1000`); `designhooks.py:65`, `:178`, `:193`, `:203` (`4`); `giveback.py:268` and `partreport.py:283` (`10 * TESTS_MAX`) | Bare numbers. | Named constants with the same values. |
| A24 | `hooks.py:1975`, `:4625` (`"part_reports"`); `claimcheck.py:47`, `:92` (`"fresh_helper"`); `holders.py:29` | A switch's name typed as a literal where a constant for it already exists. | Use the constant. |
| A25 | `hooks.py:1436` `pin_groups` | Its docstring claims a character limit the function does not apply. | Make the docstring true. |

Tests: `tests/test_hooks.py`, `test_codex_hooks.py`, `test_handout_auto.py`, `test_design_hooks.py`, `test_giveback.py`, `test_partreport.py`.

### Group 5: the page server's modules
| # | Where | What is wrong | Fix |
|---|---|---|---|
| A26 | `agentroutes.py:839` (`60`), `liveterm.py:293` (`2`), `:643`, `:675`, `:696` (`5`), `pageserver.py:832` and `talkheadsup.py:301` (`30`) | Time limits as bare numbers. | Named constants. |
| A27 | `talkwrites.py:720`, `talkchatwrites.py:569`, `:646`, `talkrun.py:285` | `[:200]` four times. | One named limit per module, same value. |
| A28 | `video/routes.py:772-775` | `datetime` and `secrets` imported inside a method. | Import at the top. |
| A29 | `pinroutes.py:5-7` docstring | Describes a "not built yet" state that is gone. | Say what the module does now. |

Tests: `tests/test_agentroutes.py`, `test_talk*.py`, `test_product_live_term.py`, `test_video_routes.py`.

### Group 6: setup, join and install
| # | Where | What is wrong | Fix |
|---|---|---|---|
| A30 | `oscompat.py:1-108` | A 110-line module docstring that is a survey from the Windows port, with file:line references that have rotted (`hooks.py:1964` is now `:2324`). | Keep what the module is for; drop the survey. |
| A31 | `start.py:567`, `:2104`, `:2130`; `join.py:1321` | The 90-second stop wait as a bare `90`; `start.py:278` uses `15` for SIGTERM. | One named constant; `signal.SIGTERM` (the same number). |
| A32 | `start.py:2237`, `join.py:1089`, `join.py:197-199` | An f-string with nothing in it; an alias that renames nothing; an empty section header. | Tidy. |
| A33 | `start.py:2499`, `join.py:1422` | The "Stopped. ..." sentence typed out beside `WORDS["stopped"]`. | Use the table entry where the text is byte-identical. |

Tests: `tests/test_start.py`, `test_join.py`, `test_win_*.py`.

### Group 7: the app's screens and `web/`
| # | Where | What is wrong | Fix |
|---|---|---|---|
| A34 | `app/app.js:1090` (`1000` beside `CHANGES_EVERY_MS`), `:151` (`2000`), `:72` (`28`); `screen-agents.js:402` (`700`); `screen-video.js:186-187` (`6000`); `screen-helpers.js:208`, `:303` (`24 * 3600 * 1000` twice) | Timers as bare numbers beside 53 named ones. | Named constants, same values. |
| A35 | `app/app.js:964` | `if (!state.switches) state.switches = {}` can never run (`state.switches` starts as `{}` at `:187`). | Delete. |
| A36 | `web/page.js:1`, `web/answers/event.js:1` | Call `web/` "the judges' no-install page"; `CLAUDE.md` says it is not part of the judges' path. | Reword the two header comments. |

Tests: the screen tests (`tests/test_screen_*.py`, `tests/test_pageserver.py`), which pin the drawn HTML.

### Group 8: the desktop app and tests
| # | Where | What is wrong | Fix |
|---|---|---|---|
| A37 | `desktop/setupflow.js:3`, `:67`; `startrun.js:3`; `judgemain.js:2-3`; `setupmain.js:2-3`; `inviterun.js:2`; `build-win.js:4`; `confirm.js:2-3`, `preload.js:8` | Comments about how the code was built ("Piece P6 owns this file", "so no two builders edit the same file"), and two that say "native dialog" for what is a sandboxed window. | Say what each file does. |
| A38 | `tests/test_notes_routes.py:72-73`, `tests/test_notes_writes.py:295`; `tests/test_join_paths_seam.py:540`; `tests/test_screen_firstplan.py:3`; `tests/test_screen_demo_tests.py:218` | Two asserts end in `or True` and one accepts either of two answers, so none can fail; a stale comment says `app_setup` is off; a docstring says Modal has no node; a comment narrates how hashes were re-pinned. | Delete the three asserts (the real checks follow them); fix the comments. |

Tests: `node --test desktop/test/*.test.js` (several match `main.js`'s source text, so `main.js` is left alone in this group).

---

## 4. List B: changes that could change what the app does (74, none applied)

Ranked most valuable first. Risk is the risk to behaviour of making the fix.

### Bugs found (do these first)
| # | Where | What is wrong | Fix | Risk | Tests cover it |
|---|---|---|---|---|---|
| B1 (fixed in the release, commit `c1f5aa5d`, after this sweep reported it) | `desktop/build-win.js:37`; `desktop/main.js:805` | **The Windows app could not start.** The Windows build copies a fixed list of files and leaves out seven the app loads at launch (`setupmain.js`, `setupflow.js`, `startrun.js`, `inviterun.js`, `judgemain.js`, `ownerkey.js`, `preload-admit.js`). CI builds the installer and never opens it. Re-checked by hand. | Add the seven names (better: one list both build scripts share), and make the test at `desktop/test/main.test.js:61` follow every `require` for both scripts. | low | no |
| B2 | `talk.py:181`; `talknext.py:355`, `:853` | **Talk rewrites "signed" inside other words.** `re.sub(r"(?i)signed", "confirmed", ...)` has no word boundary, so "Redesigned login" shows as "Redeconfirmed login" and "assigned" as "asconfirmed". Re-checked by running the expression. | One helper that matches whole words and keeps the capital; a test with "redesigned". | low | no |
| B3 | `hooks.py:3173` and `:5031` | **`git_out` is defined twice**; the second replaces the first, so the rights check before a tool call (`:3242`, `:3275`) and `give_back` (`:4608`) run git with no time limit. A hung git would hang a helper's hook. | Two names, or one function with the time limit. | low | partly |
| B4 | `always_on.py:99`, `:109` | `_started_at` is set twice; the second makes `state.json`'s `started_at` a number where `docs/always-on.md:96` promises a UTC time. | Two fields: text for the file, a number for the let-go cut-off. | low | no |
| B5 | `desktop/main.js:808`; `desktop/ownerkey.js:40-50`; `join.py:1315`; `tools/shared-bridge/bridge.py:264`, `:1481` | Four more Windows-only faults: setup's Python path is the Mac's (`.venv/bin/python`) where every other call uses `lib.kitPython`; the owner-key module tries `/usr/bin/security`; `join --stop` kills only the launcher (it skips `start.stop_process`); the bridge calls `os.getuid()`, which Windows lacks. Inferred from the code, not run. | Use the platform-aware helper in each place. | low | no |
| B6 | `desktop/inviterun.js:84` against `joinrun.js:90` | Stopping an invite on Windows leaves its child processes running (one copy of the stop code uses the process-tree kill, the other does not). | One shared stop helper. | needs care | partly |
| B7 | `hooks.py:2415` against `:2450` | The stop-mode guard for Claude Code compares paths case-sensitively where Codex's lower-cases, so a write to `.Claude/settings.local.json` on the Mac's case-insensitive disk passes the guard. | One guard, compared without regard to case. | needs care | yes |
| B8 | `crew.py:677`, `:620` | Crew jobs (and the video helpers that reuse the class) are not started in their own process group, so stopping a job can leave what it started running. | Start with `oscompat.popen_group`, stop the group. | low | partly |
| B9 | `overnight/workspace.py:35`; `procs.py:87`, `:138`; `runner.py:749`, `:1585`; `slots.py:370` | `git` and `ps` run with no time limit on the run's main loop; one hung git at a helper's end would freeze the night without a word. | A named time limit that raises the run's own error. | low | no |
| B10 | `overnight/codex.py:121`; `stamp.py:43` | A Codex helper's `stream.txt` on disk is never cleaned of the stored token (the screen and summary clean it only when shown). | Pass the token to every wrapper on the pipe that already carries the keys. | low | partly |

### Tooling and tests
| # | Where | What is wrong | Fix | Risk | Tests |
|---|---|---|---|---|---|
| B11 | `.github/workflows/` | **No pull request is tested** outside Windows: no job runs the Python tests or a linter, so "never merge on red" depends on someone running Modal by hand. | An `ubuntu-latest` job on every pull request: `ruff check`, `pytest -m quick`, `node --test`. Costs GitHub minutes, so Jonathan's call. | low | n/a |
| B12 | `pyproject.toml`; no ESLint file | No linter, formatter or type checker, yet 839 `# noqa` comments. A linter would have caught B3 (ruff F811) and A11. | `[tool.ruff]` (rules F, E9, B) and a small ESLint config; fix what they report. | low | n/a |
| B13 | `desktop/test/main.test.js` (about 30 of 35 tests), 71 places in `tests/` | Tests that only match source text with a regular expression: they pass for code that never runs and break on a reformat. | Move the join handlers into a module called with fakes, as setup, invite and judge already are. | needs care | these are the tests |
| B14 | `tests/` (340 `from test_x import` lines; 60 pasted `world` fixtures; switch fixtures written three ways) | Test modules are used as a helper library, and the three ways of turning a switch on differ in whether a child process sees it. | A `tests/support/` package and one switch fixture factory. | needs care | yes |
| B15 | `tests/test_screen_demo_tests.py:218`, `test_screen_event_demo_tests.py:12` | Screen output pinned by SHA-256: a failure shows two hex strings and no difference. | Store the HTML as a fixture file and compare text. | low | these are the tests |
| B16 | `tests/` (327 bare-number sleeps, 65 of them `time.sleep(1.1)`) | About 70 seconds of waiting tied to one-second timestamps. | A clock the tests can step. | low | n/a |
| B17 | `tests/test_research_reads.py:457-474` and three more | Tests pin the whole switches file or its key order, so each new switch edits five test files. | One test for the file's shape; each feature checks its own key. | low | these are the tests |
| B18 | `tests/test_runchange.py:63`, `test_screen_scorecard.py:90`, `:96`, `test_demo_seed.py:25`, `test_codex_hooks.py:199` | Names that claim more than the body checks; an assert whose second half makes the first pointless. | Rename or add the missing check. | none | these are the tests |
| B19 | `tests/test_changes.py:80-86` and three more | The shared test world's close swallows every error, so a gatekeeper that fails to close goes unseen in about 140 modules. | Collect the errors and fail after closing. | low (may reveal leaks) | n/a |
| B20 | `checks/output/` | 308 test-run logs are committed and 5 are cited. | Keep the cited ones; ignore the rest. | low | no |

### Structure: one pattern for one job
| # | Where | What is wrong | Fix | Risk | Tests |
|---|---|---|---|---|---|
| B21 | `hooks.py` (5,830 lines; `Run` 864; `main` 213) | One file does ten jobs. Running it with `-m gatekeeper.hooks` also loads it twice, so there are two `HooksError` classes and four wrappers that exist to convert between them (`:4237`, `:4732-4764`). | A package `gatekeeper/hooks/` of about 14 modules following the file's own section headers, with `__main__.py`; the installed command line does not change. One module per pull request. | needs care | yes, heavily (129 test files import it) |
| B22 | `overnight/runner.py` (2,667 lines; `Night` 1,537 with about 90 methods) | One class is the run's state and nine features. | Ten modules whose functions take `night` first, as `checks.more_for(self, record)` already does. | needs care | partly |
| B23 | `pageserver.py:275-355`, `:463-493`, `:685-802`; the four `*routes.py`; `agentroutes.py:1257`; `video/routes.py:345` | **No route table: six ways of routing.** A new POST route edits three lists nothing checks against each other; the test-only address list already misses every pins, design, drawing, live and video route. | One table of (method, pattern, switch, handler). | needs care | yes |
| B24 | `desktop/main.js:449-685` | `main.js` is also the join router (240 lines of handlers), which is why its tests can only match text. | Extract `joinmain.js` with `register(ctx)`. | needs care | text tests only |
| B25 | about 30 places (`start.py:195`, `join.py:60`, `sync.py:42`, `always_on.py:54`, `switches.py:69`, `overnight/slots.py:123`, `crew.py:738`, `desktop/main.js:138` ...) | The "write a temporary file, then rename" helper is rewritten about 30 times. Some skip the Windows-safe replace, two use a fixed temporary name two writers can share, and `desktop/main.js`'s omits the 0600 mode the others set. | One helper in Python, one in the desktop app. | low | partly |
| B26 | `runner.py:1555-1624`, `slots.py:369-412`, `procs.py:112`, `merge.py:176`, `safety.py:156`, `demotests.py:302`, `crew.py:620` | "Stop a process group" is written seven ways; `slots` nearly repeats `runner` line for line. | `procs.py` owns it. | needs care | partly |
| B27 | `start.py:235`, `darkline.py:62`, `hooks.py:3969`, `overnight/procs.py:74`, `crew.py:761`, `invitecodes.py:90` | "Is this process alive, what is its command line" is rewritten beside `oscompat.pid_alive` and `process_command`, with different rules; the stop rule depends on them agreeing. | Use `oscompat`. | needs care | partly |
| B28 | `changes.py:205`, `demo.py:204`, `event.py:535`, `rights.py:286` (and the person check, `_list`, the kinds-check loop) | The statement-parsing opening is copied into four modules, and the copies have drifted (`event._oneline` rejects line separators, `demo._line` does not). | One shared module. | needs care | yes, they pin the messages |
| B29 | `store.py:585`, `:724`, `:757`, `:848`, `:929`, `:1013`; `permissions.py:184`; `sorting.py:587` | The transaction wrapper is written out eight times. | One `transaction(conn)` context manager. | needs care | yes (quick list) |
| B30 | `research.py:322`, `hooks.py:4346`, `:4525`, `decided.py:146`; `handout.py:149`, `taking.py:67`, `runchange.py:111`, `giveback.py:99`, `partreport.py:180` | The "send the steps" loop exists four times and `may_record` about ten, with the "is not running" refusal worded two ways. | One of each. | low | yes |
| B31 | `hooks.py:187-380`, `:3062-3091` | Nineteen permission checks written by hand; three have identical bodies. | One `allowed(kinds, slip, lines)`. | low | yes |
| B32 | `app/app.js:494-544` and `screen-new.js:1092-1141` | **The passkey signing steps are written twice**, and the copies have drifted. This is the code that decides what a person signs. | New change calls `App.signDraft`. | needs care | partly |
| B33 | 11 copies of `refusal`, 8 of `oneLine` with three different rules, 6 of `esc` (two weaker), 15 hand-rolled "redraw only if changed" loops across `app/screen-*.js` | Each screen rolls its own helpers; because the `oneLine` copies differ, a U+2028 character is cleaned on some screens and not others. | Export them from `App.util`. | low to needs care | partly |
| B34 | `start.py:122-167` and `join.py:158-195`; `start.py:799`, `:853`, `:1004`, `install.sh:397`, `share.py:65`, `hooks.py:3184`, `bridge.py:505` | The `--events` writer is byte-identical in two files; GitHub addresses are parsed by five to seven different functions, so an ssh alias counts as GitHub for one check and not another. | One of each. | needs care | partly |
| B35 | `desktop/startrun.js:262`, `inviterun.js:211`, `joinrun.js:174`, `update.js:51`, `follow.js:165`; `keep.js:54` and `keepwin.js:30`; `main.js:702` and `inviterun.js:253` | The desktop app's child-process line reader exists five times, the Keychain runner twice, and the guarded confirm window twice with its one-second guard as a bare `1000` in four places. | One of each. | needs care | yes |
| B36 | 73 scripts in `tools/` | `pick_browser` 15 copies, `free_port` 18, five stand-in servers for Anthropic. | `tools/_common.py`; one stand-in with a hook per use. | low | no |
| B37 | about 400 calls (`data._read` 45, `research._kinds_in_force` 47, `gk._call`, `cards._card`, `talkrecords._slip_allows` ...) | Modules call each other's underscore-private functions, so a reader cannot tell which names are safe to change. | Make the shared ones public. | low | yes |
| B38 | `app/app.js:360-401`, `:822-844`; `app/tour.js:79-90` | Which address opens which screen under which switch is spread over three places, and the tour scrapes the side bar's HTML with a regular expression. | One route table. | needs care | yes |
| B39 | `demo.py`, `store.py:673`, `gatekeeper.py:1224`, `event.py`, `session.py:518` | Choosing by statement kind is about a dozen if/elif chains in five files. | One lookup table keyed by `what`. | needs care | yes |
| B40 | `safety.py:21-26`, `claude.py:18-21` | Code in `src/` imports from `tools/real-session` by editing `sys.path` when it loads; the code that reads the stored token lives in a test-tool folder. | Move it into `src/gatekeeper/`. | needs care | partly |

### HTTP methods
| # | Where | What is wrong | Fix | Risk | Tests |
|---|---|---|---|---|---|
| B41 | `appwrites.py:503`; `pageserver.py:353`; `app/screen-helpers.js:293` | **`POST /api/drafts/<id>/drop` deletes a file**: Alex's own example. The server and the page's `App` know only GET and POST. | `DELETE /api/drafts/<id>`, an `App.del`, a DELETE branch in the gate. | low | yes |
| B42 | `talknextwrites.py:249`, `:105`, `:151`; `drawingroutes.py:63`; `liveroutes.py:145` | **Three GET routes write or start work**: reading Talk's next item writes a file and can start a model call; reading the drawing can start a model drawing; reading the live frame starts a hidden browser. All three are polled every few seconds. | Move the starts to the background threads or an explicit POST. | needs care | partly |
| B43 | `video/routes.py:728`; `queuestate.py:397`; about seven "set one value" POSTs (`/api/notes/seen`, `/api/pins/<id>/state`, `/api/product/drawing/frame` ...) | Verbs carried in the body (a rule is dropped by `POST` with `action: drop`); PUT or PATCH would be exact for the setters. | Split by method once B41 adds them. | low | yes |
| B44 | `pageserver.py:270-272` | Any other method gets 405 with "this address answers only GET" and `Allow: GET`, which is wrong for addresses that take POST. | List the methods each address takes. | low | yes |
| B45 | `pageserver.py:349`; `questionbranches.py` | `POST /api/questions/<id>/build` always answers 501 "not built yet". | Leave it out until it is built. | low | yes (pins the stub) |
| B46 | `pageserver.py:851`; `appwrites.py:61-62` | The server handles one request at a time, so a confirm that waits up to 60 seconds stalls every screen's polling. | A threading server after a lock check, or 202-and-poll for the long waits. | needs care | no |

### Errors a person can see, and decisions made on wording
| # | Where | What is wrong | Fix | Risk | Tests |
|---|---|---|---|---|---|
| B47 | "the read-only server could not answer: {e}" 27 times in 8 files (`pageserver.py:799`, `appwrites.py:264` ...); `agentroutes.py:450`, `:1113`; `pincapture.py:115`; `crewwrites.py:248` | Raw exception text and file paths reach the screen. | Copy `livemeasure._first_line`: the module's own errors as they are, a fixed line otherwise, details to the log. | low | partly |
| B48 | `desktop/main.js:154`, shown at `:312`, `:333`, `:349` | A Python traceback is shown on the app's "Could not open the page". | One plain line and the log's path. | low | no |
| B49 | `start.py:2507`, `join.py:1430`, `runner.py:2428`, `cli.py:1010`, `app/app.js:506` and 15 more | `KeyError: 'port'`-style text reaches the desktop app, the morning summary and the passkey panel. | Plain lines; details logged. | low | partly |
| B50 | `"taken" in reason` in 24 places; `cli.py:391` and three more match "another running All-Nighter"; `desktop/follow.js:84`, `:149`; `start.py:2158`; `share.py:123` | Behaviour keyed on the wording of a message that is marked as not final. Rewording silently changes which branch runs. | A code field or an exception type. | needs care | partly |
| B51 | `rights.py:714`, `:743`, `:759`; `hooks.py:3439`; `research.py:256`; `holders.py:224`, `:283`; `talkchatwrites.py:647` | Catch-alls that change an answer: any read error makes the hooks enforce the starter rights; a rights test that crashes "counts as true"; a failed save of a Talk reply is lost without a word. | Catch the expected error; say one line when one is swallowed. | needs care | partly |
| B52 | `event.py:781` | A refusal a person can read names an internal build ("arrives with the listeners build"). | Say the present fact and the way out. | low | yes, pinned |

### Security and supply chain
| # | Where | What is wrong | Fix | Risk | Tests |
|---|---|---|---|---|---|
| B53 | `install.sh:237`; `setup:77`; `install.sh:301`; `install.ps1:257`; `desktop/update.js:150` | uv's installer runs unpinned through `curl | sh`; `relate`, Node and the Windows app are checked only against a checksum fetched from the same place; the Windows updater runs a downloaded installer with no check at all. | Pin the hashes in the scripts (as `install.ps1:23` does for Python); verify the update against the owner-signed release marker. | needs care | partly |
| B54 | `desktop/main.js:153`, `:220`; `startrun.js:236`; `inviterun.js:185` | A packaged app refuses its own test variables but hands `RELATE_GITHUB_API`, `RELATE_ANTHROPIC_URL` and the rest to Python, which honours them. | Strip the test names from every child's environment when packaged. | low | partly |
| B55 | `app/talk-chat.js:121` | `safeHref` lets `//example.com` through (it starts with `/`). The links come from the page server's own answers, so the risk is small. | `/^(#|\/(?!\/)|https?:\/\/)/`. | low | unknown |
| B56 | `liveroutes.py:156` | The terminal token rides in every five-second poll. | Hand it out once. | low | yes |
| B57 | `app/` (68 `<span class="btn">` with no role) | Controls a keyboard cannot reach. | Real buttons. | needs care (markup is pinned) | yes |

### Dead or doubled code that is the owner's to decide
| # | Where | What is wrong | Fix | Risk | Tests |
|---|---|---|---|---|---|
| B58 | `src/gatekeeper/app/switches.json` (table in the tests-and-docs review) | **25 of 36 switches are on, none is dead, and most are finished features** that still carry an off path, an off fixture and off-case tests. With `orchestrator_decides` and `tabs_seven` on, the Agents settings form, the Work list screen and the old side bar cannot be reached. `product_lead` is off and superseded. | Retire one switch per pull request, largest off path first; decide whether `questions`, `video` and `built` ship or go; delete `product_lead`. | needs care | yes, including hashes |
| B59 | `web/` (4,586 lines of JavaScript, 6.7 MB of vendored WebAssembly) | Kept only for its own tests; every change to five Python modules must be copied into JavaScript by hand. | Retire it with its tests, or say why it stays. | needs care | yes |
| B60 | `tools/shared-bridge/github_credential.py`; `start.py:1113-1198`; `join.py:940-975`; `tests/test_git_permission.py` (952 lines) | The "app permission" path for records: about 350 lines of security-sensitive code no command switches on. `join --app-permission`'s help still promises it (`join.py:1374`). | Delete it with its tests, or put it behind a switch something turns on. | needs care | only itself |
| B61 | `relay/` (about 1,100 lines) | Not deployed, never used, a second copy of the Python validator; its README says "only from the page server", which nothing enforces. | Remove, or correct the README. | low | yes, not in CI |
| B62 | `pageserver.py:413`, `:424`, `:610`, `:638`; `video/routes.py:863`; HEAD checks at `pageserver.py:579`, `:622`, `:651` | Branches for "not built yet" and for HEAD that can never run. | Remove with the one test that forces them. | low | one test |
| B63 | `cli.py:231-254` | Old private names kept "as they always did" for one test. | Point the test at `githubadmit`. | low | yes |
| B64 | `app/app.js:109` `U.topRight` | Called with `'Search'` in eight screens and always returns `''`; a reader sees a search control that is never drawn. | Drop the calls and the function. | low | two tests use the function |

### Readability, names, types (large, mechanical, worth doing with a linter in place)
| # | Where | What is wrong | Fix | Risk | Tests |
|---|---|---|---|---|---|
| B65 | about 1,750 places in 196 files | The marker comment `# stand-in words (picks page)`, often on every line of a string. It marks wording that is not final; only two docs explain it, and three tests count it. | One marker per words table. Left for Jonathan because the marker is his working list of wording still to choose. | none to low | three tests count it |
| B66 | `CLAUDE.md` (233,702 bytes, lines up to 19,319 characters) | Every session loads about 60,000 tokens of it, and errors hide in it (A1 to A7). | Cut to about 15 KB: a table of suites, one line per module pointing at its doc, each switch section moved into its feature doc, test lists into one `tests/suites.toml`. | low | no |
| B67 | `sorting.py:389` (170 lines), `appwrites.py:982` (152), `summary.py:1019` (159), `start.py:2198` (247), `join.py:1022` (220), `bloom.js:1937` (207) and about 25 more | Very long functions. | Split along the phases their own comments name. | low | yes |
| B68 | about 1,000 lines over 140 characters (`share.py:32` is 348; `app.js:1066` is 378) | No line-length rule. | A formatter, in its own commit. | none | yes |
| B69 | fields `own`, `blocked`, `settled`, `gone`; parameters `tests=False`, `live`, `fresh`; 74 of 86 true/false functions in the overnight area | True/false names without is/has. Some are stored in the graph or are JSON fields the screens read, so those stay. | Rename the private ones. | low to needs care | yes |
| B70 | `r` 170 times, `p` 109, `m` 95 in the page server's area; `h`, `o`, `j` in the screens; `ok` for the owner-key module (`desktop/judgemain.js:39`) | Generic names. | Rename where the thing has a real meaning. | none | n/a |
| B71 | 410 of 579 public functions in the hooks area with an untyped parameter; zero JSDoc in 60 JavaScript files | Shapes are bare dicts described in prose. | `TypedDict`s for the answers the screens read; one comment-only typedef file for `ctx` and the API answers; `// @ts-check` on the pure modules. | none | n/a |
| B72 | `name.py` against about 70 typed copies of "All-Nighter" in the core, and six in the screens | The repo's rule is that the product's names live only in `name.py`. | Use the constant. | low | partly |
| B73 | the UTC format `"%Y-%m-%dT%H:%M:%SZ"` typed in 54 files; `_now()` defined about 15 times; the end reasons `"finished"`, `"needs-person"` ... as bare strings in about 60 places | Repeated strings. | One constant and one function; a `StrEnum` with the same values. | low | yes |
| B74 | `install.ps1:17` against `install.sh:15`; `requirements.txt` | The Windows installer takes `main` while the Mac's takes the newest release; `pytest` ships as a runtime dependency. | Same default; split the test requirements. | needs care | partly |

---

## 5. What was read and what was not

- **Read in full:** the 32 core files (`gatekeeper.py`, `store.py`, `records.py`, `keys.py`, `slips.py`, `sync.py`, `ledger.py`, `cli.py`, `always_on.py` and the rest); `hooks.py` and 13 modules beside it; `pageserver.py` and the four small routers; `overnight/runner.py`, `procs.py`; `install.sh`, `install.ps1`, `setup`, both workflows; every top-level file of `desktop/`; `app/app.js`; `tests/conftest.py`; `switches.py`.
- **Read in part or by search only:** `start.py` (about a quarter), `join.py` (about half), `bridge.py` (about a quarter), most `talk*.py`, most screens other than `app.js`, `bloom.js`'s drawing maths, most of `overnight/` other than the runner, `crew.py` lines 140 to 600, `video/`.
- **Tests:** all 475 files searched for patterns; `conftest.py` and five sampled files read in full. The 15 largest were profiled, not read.
- **Not checked by running:** everything in List B. B1 and B2 were re-checked by hand; B5's Windows faults are read from the code.
- One reviewer's brief was wrong and its review corrected it: the Modal image does have `node` (A2).

---

## 6. Look habits (findings only, nothing applied)

Asked for by Jonathan on 2026-12-11 after a website auditor's video on how she can tell a site
was made with Claude (vault: `Resources/Saved Reels/Posts/7717805079071345951 superlunardesign/`).
Three of her visual habits carry over to an app's screens. Changing how a screen looks is
Jonathan's taste, so none of this is in the tidy commits. The welcome screen is included.

**The app's own style, which the alternatives stay inside:** a night-navy workspace (`--bg:#070B15`)
with frosted panels over a sky; one colour of its own, ice blue (`--light:#8FE3FF`), for "new" and
"lit"; a pale main button with dark words; red, amber and green for stopped, waiting and fine;
names and headings in PT Serif Caption, reading text in Atkinson Hyperlegible Next.

**What was read:** `look.css`, `sky.css`, `talk-dock.css`, `talk-chat.css`, `judge-cards.css`,
`pin-layer.css`, `desktop/pages/app.css` and the top of `setup.html` in full; every other
stylesheet and screen by pattern search, each hit then read. Eight stills in `docs/screens/` were
opened. Two cautions about the stills: `product.png`, `helpers.png`, `change.png`, `notes.png`,
`new-change.png` and `graph.png` are from 2 to 5 December and show the app before the night sky;
`readme-talk.png`, `readme-agents.png` and `readme-design.png` show round outlined reply buttons
in the chat that today's Talk no longer draws.

### Habit 1: the small outlined rounded label ("pill")
7 CSS rules draw a true pill (rounded, tiny text, an outline); 6 more draw the same with square
corners. The main `.pill` class is used in about 34 places in 12 files; `.tag` in about 43.

| CSS rule | Class | Used at | Looks like | One-line alternative |
|---|---|---|---|---|
| `look.css:38` (`:39`, `:40` dashed) | `.pill` | `app.js:90-92` (shared helper), `screen-agents.js:113`, `screen-helpers.js:167`, `screen-change.js:194`, `screen-graph.js:166`, `screen-demo.js:124-129`, `:380`, `screen-work.js:74`, `screen-pins.js:254`, `screen-notes.js:109`, `screen-product.js:171` | A dot, then 11 px bold words in a thin rounded outline | Drop the outline and padding; keep the dot and set the words in the state's own colour at the row's size, as `screen-review.css:30` (`.rv-pill`) already does. |
| `look.css:38` | `.pill` on the judge's tour strip | `tour.js:121` | "From the example's story" in a pill, on every screen for a judge | Drop the pill; set the words in PT Serif Caption italic in ice blue as the start of the strip's sentence. |
| `look.css:230` | `.gwrap .gtag` | `bloom.js:2127` | An outlined tag on a Graph line ("needs", "shares clipboard.py") | 11 px grey italic text on the navy plate `sky.css:4` already gives Graph labels. |
| `talk-dock.css:61` | `.td-opener` | `talk-dock.js:410` | The "Talk" opener in the top bar: an outlined pill with an amber dot | A plain top-bar button with the corners and height of "New change", the amber dot after the word. |
| `talk-dock.css:68` | `.td-chip` | `talk-dock.js:242` | An outlined chip with a cross for each part picked into Talk | 6 px corners, filled with the raised panel colour, no outline. |
| `compare-view.css:11`, `screen-pins.css:42` | `.cv-badge`, `.pn-num` | `compare-view.js:79`, `screen-design.js:281`, `screen-pins.js:253` | Outlined round number badges | A filled ice-blue circle with dark figures, as the pin marks in `pin-layer.css` already are. |
| `screen-pins.css:49`, `look.css:392` | `.pn-chip`, `.chipf` | `screen-pins.js`, `screen-notes.js:356` | Outlined grey chips | Fill, no outline, 6 px corners. |
| `look.css:33`, `:280`, `:381`, `:382` | `.tag`, `.ref`, `.src`, `.sg` | `bloom.js:2081`, `screen-new.js:429`, `screen-event.js:175`, `screen-notes.js:100` | Square 11 px boxes: "v2", "yours", footnote numbers | Keep: these are ordinary small labels. |

### Habit 2: a thin line with words, or vertical words beside a line
No vertical or rotated text anywhere (every `rotate(` is an arrow or a spinner), and no eyebrow
drawn with its own rule. What there is: 4 spaced-capitals headings in the app, 4 in the desktop
pages, and 3 small labels with a hairline.

| CSS rule | Class | Used at | Looks like | One-line alternative |
|---|---|---|---|---|
| `screen-research.css:6` | `.rs-sh` | `screen-research.js:96` ("REPORTS") | 12 px grey spaced capitals | Normal case in PT Serif Caption 15 px with more space above, as Event's `.ev-sec` heads are. |
| `screen-research.css:48` | `.rs-k` | `screen-research.js:240` ("THE SHORT VERSION") | Ice-blue spaced capitals above the serif summary | Drop it; the 19 px serif summary already says what it is. |
| `screen-question.css:28` | `.qu-sub` | `screen-question.js:190` | 11 px uppercase spaced grey heads | Same as "REPORTS". |
| `screen-product-drawn.css:12` | `.pd-lab` | `screen-product-drawn.js:218` ("IN IT", word at `:22`), `:234` | A spaced label in capitals while its siblings are not | "In it now" in PT Serif Caption 17 px, matching "Underneath" and "Dropped". |
| `desktop/pages/app.css:39` | `.stepno` | `start-empty.html:18`, `:25`, `:32`, `:42`, `:52`; `setup.html:84`; `signin.html:37` | "QUESTION 1 OF 5" in spaced grey capitals above each heading | Normal case, 14 px grey, under the heading. |
| `desktop/pages/admit.html:17`, `confirm.html:13` | `.card h2`, `h2` | `admit.html:35-36`, `confirm.html:23` | Uppercase spaced grey heads (the second in the Mac system font) | Normal case; move `confirm.html` onto `app.css` so it uses the serif heading. |
| `desktop/pages/setup.html:32-35` | `.quiet` with `.dot` | `setup.html:79` (the welcome screen) | A hairline, a glowing dot, small grey "Claude Code is ready for Talk." | Drop the hairline and the dot; one grey line, with an amber dot only when something needs doing. |
| `look.css:173` | `.gcard .l` | `bloom.js:2081` | A tiny grey "Change" label and a "v2" tag above the Graph card's sentence | Drop the label; "v2" as plain grey text after the sentence. |
| `look.css:154` | `.thd` | `screen-helpers.js:456`, `screen-change.js:156` | A table group head under a hairline | Keep: ordinary table grouping. |

### Habit 3: one font and one style everywhere
- **Fonts:** Atkinson Hyperlegible Next (126 references in 22 files), PT Serif Caption (39 in 14 files), Doto in one rule that shows only with `product_lead` on, a monospace stack for codes. Three desktop pages (`confirm.html:7`, `signout.html:6`, `updating.html:6`) have the opposite fault: the Mac system font with dark-on-light text, none of the app's style.
- **Type sizes:** 27 different pixel sizes in the app's CSS, five of them half-pixels (10.5 to 14.5); 12 px is 171 of about 395 declarations. Less one scale than "12 px grey everywhere". Alternative: a scale of six sizes as `look.css` variables.
- **Cards:** 33 rules draw the same bordered, rounded, padded box in 14 files, with five corner radii (8, 9, 10, 12, 14 px) for one idea. Alternative: one radius variable and one card class.
- **Screens with a character of their own:** Event (big serif figures, the dusk countdown band), Graph, Product as drawn, the Research report, Talk, the welcome screen.
- **Screens that are interchangeable:** Agents, Change, Notes, Demo, Work, Rights, Settings, Review of a part, Question, the Pins list: hairline rows, 12 px grey heads, outlined state pills, one bordered card.

### The five most visible
1. **State pills on Agents, Change and Demo** (`look.css:38`, `app.js:90`; still `readme-agents.png`): a dot and the state in its own colour, no outline.
2. **The judge's tour strip, "From the example's story"** (`tour.js:121`; no still): the words in ice-blue serif italic, no pill.
3. **Product's "IN IT" label** (`screen-product-drawn.css:12`; no current still): "In it now" in the serif face at 17 px.
4. **Graph tags and the card's "Change" label** (`look.css:230`, `:173`; still `readme-graph.png`): grey italic text on the navy plate; drop the label.
5. **The welcome screen's bottom row** (`desktop/pages/setup.html:32-35`; still `readme-signin.png`): drop the hairline and the dot. The rest of the welcome screen (the mark, the serif name, three choices with one lit) shows none of the three habits.

### Where a habit is not a problem here
- A state mark per row in a dense list of helpers, demo steps or work items carries real information; only the outline is the giveaway.
- `.tag`, `.kbd`, `.ref`, `.src` and the `.thd` group heads are ordinary labels and table grouping.
- Dots in people's colours in the side bar and the amber unread dot carry meaning.
- The side bar and the open Talk panel show none of the habits.
- Sameness across the table screens partly suits a work tool; character matters most on the screens people land on, and those have it.

---

## 7. What was applied, and the test result

Everything here is on the local branch `claude/code-sweep-f925bd`, which sits on `c1f5aa5d`
(the release v1.0.0). Nothing was pushed: Devpost allows no push to the repository during
judging (2026-12-12 to 2026-12-16), so the pull request waits until Jonathan says judging is over.

**Applied: 36 of List A's 38 in full, 2 in part.** Eight commits, one per group, each built by
one builder and checked by a reviewer who had not seen it built.
- A22 in part: `signins.LABEL_MAX` is gone; `handoutauto.CONFIRM` stays because
  `demo/stories/make_try.py` and `tools/orchestrator-check/world.py` read it; `handoutauto.HANDED`
  stays because its line carries a wording marker.
- A24 in part: `hooks.py` and `claimcheck.py` use a constant; `holders.SWITCH` stays as it is
  because `always_on.py` and tests read it.

**What the reviews found, and what happened to each:**
- `oscompat.py`'s shortened module docstring had three inaccuracies (a sentence untrue of some
  functions, an unclear "both raise", three caller contracts dropped). Fixed in commit `67830a3c`.
- `app.js`'s new constant for the "Copied" label sat where `tests/js/frame_copy.test.cjs`, which
  runs a slice of the file, could not see it; the test would fail though the app was fine. The
  first full run confirmed it. Fixed in commit `2f6156af` by declaring it beside its function.
- Six groups passed with only nitpicks, which were left.

**One test fixed that the sweep did not break:** `tests/test_crew_routes.py` expected a
30-minute research run; the app shortens a run once the event's deadline is near or past, and
the test world's deadline was 6:00 PM on 2026-12-11. It fails the same way on the released
commit. Commit `ef21052c` makes the test hold on either side of the deadline (test only).

**The full test set on Modal, on commit `ef21052c`: 459 of 459 test files, 11,541 passed,
98 skipped, 0 failed.** It took two full runs: the first (on `2e92ef0a`) had the two failures
above; the second was split differently between its launches and covered 426 files in twelve
parts, so the remaining 33 were run by name. The skips are the tests that need a Mac, the real
`codex`, or Windows. The `realtime` tests are not part of this set. The run's output files are
in `checks/output/full-suite-modal-2026-12-12-02*.txt`, left uncommitted.

**Not applied:** all 74 of List B (B1 was fixed in the release itself) and everything in
section 6.
