# claude-wake-check: does an idle Claude Code hear a signed change by itself?

The switch `wake` (`src/gatekeeper/app/switches.json`, on since this check) installs a background "waiting hook" on Claude Code's `Stop` and `SessionStart` (`python -m gatekeeper.hooks wait`, `"asyncRewake": true`, `"timeout": 21600`). When the idle session has a change it has not heard, the waiter prints the facts on stderr and exits 2, which starts a turn in the idle session (shown below). `docs/hooks.md`, "Waking an idle session". This check runs that against a **real Claude Code** with a **stand-in model**: no model use, no key, no token. Codex's half was shown with the real `codex` on 2026-12-06 (`docs/always-on.md`, "The wake (Codex)").

It runs on Modal only. Never start Claude Code on the laptop for this.

## Run it

    /opt/miniconda3/bin/modal run tools/claude-wake-check/modal_app.py --case all --out EVIDENCE_DIR
    /opt/miniconda3/bin/modal run tools/claude-wake-check/modal_app.py --case prompt-idle --out EVIDENCE_DIR
    /opt/miniconda3/bin/modal run tools/claude-wake-check/modal_app.py --cmd 'claude --help'   # one shell line in the same container

`--case` is `prompt-idle`, `start-idle`, `stop-mode`, `wake-off` or `all` (those four), or one of the three worktree cases below (not part of `all`). EVIDENCE_DIR must be outside the repo (the last run's evidence is kept outside the repo). The container ends by itself; the first run builds the image (a few minutes: Node 22, Claude Code `@anthropic-ai/claude-code@2.1.314` (the laptop's version), the repo's tracked files with `./setup`, `pyte`), later runs reuse it unless a tracked file of the repo changed.

## What is in the container

- `modal_app.py`: the image and the function; copies the repo's tracked files (not this folder), runs `./setup` (`.venv` from `requirements.txt`, the Linux `relate` 1.3.0 program checked against its `SHA256SUMS`), adds `pyte`.
- `standin_anthropic.py`: the stand-in for Anthropic's Messages API on 127.0.0.1 (server-sent events with `tool_use` blocks, as Claude Code reads them). Saves every request body; answers from rules (the helper's Bash call that runs the `claim` command, then a short text so the turn ends; a short text for a request that carries a wake ending).
- `check.py`: the driver. Per case: a throwaway git project, a fresh world (owner key without a passphrase, slips, `up`, version 1 signed, as `tools/codex-check/real_check.py` and `tests/test_wake_joint.py` make it), `hooks install --shared`, a scratch `HOME` and `CLAUDE_CONFIG_DIR` (onboarding, workspace trust and the made-up key pre-accepted), `ANTHROPIC_BASE_URL` at the stand-in, `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1`, Claude Code interactive in a pseudo-terminal (`tools/codex-check/pty_drive.py`).

## The cases

| case | what it shows |
|---|---|
| `prompt-idle` | `tell` mode, `wake` on. One prompt; the helper takes its task (`claim`) and answers, so the turn ends and `Stop` arms the waiter. While idle, version 2 (which drops the helper's part) is signed. Does the stand-in get a request with no keystroke; seconds from the accepted signature; does it carry the facts and `WAKE_READ`; a `Heard` for version 2 after the session's next hook; the first waiter process gone. |
| `start-idle` | `tell` mode, `wake` on, no prompt at all: the waiter armed by `SessionStart`. Version 2 signed while the session sits at its empty input line. Same questions. |
| `stop-mode` | `stop` mode; the ending must be `WAKE_QUIET`. |
| `wake-off` | `wake` off: no `Stop` and no waiting entry installed, nothing wakes; a control keystroke afterwards shows version 2 reaching the helper at its next step. |
| `worktree` | The shared install (version 1 signed), the shared files committed, then `git worktree add` on a new branch; Claude Code started in the new folder; version 2 signed while it sits idle. Passes only if the session's own Agent has a `Heard` for version 2, the text reached the model, and the new folder has no per-folder `settings.local.json` hook entries (the shared files did it). |
| `cc-worktree` | The throwaway project has a local bare repo as `origin` (`origin/HEAD` set) with the shared-files commit pushed. Claude Code makes the worktree itself (`claude --worktree NAME`) after setup; same judging, and the session's folder must be the worktree Claude Code made. Saves the path Claude Code made, its branch and which commit it was based on (against local HEAD and `origin/HEAD`). |
| `cc-worktree-unpushed` | As `cc-worktree`, but the shared-files commit is local only (origin has the commit before it). A finding, not a pass/fail: whether the new worktree has the shared files and whether the session heard; printed as `cc-worktree-unpushed INFO {...}`. |
| `cc-worktree-branch` | The local bare `origin` has `main` (`origin/HEAD` set) without the shared files. The person is on branch `clipboard-feature`, whose shared-files commit is pushed to `origin/clipboard-feature` with its upstream set; then `claude --worktree later-helper`. A finding, not a pass/fail, printed as `cc-worktree-branch INFO {...}`: which commit the new worktree was based on (against local HEAD, `origin/clipboard-feature` and `origin/HEAD`), whether the new folder has `.relate-hook` and the shared settings, and whether version 2 was heard. Shorter waits, as in `cc-worktree-unpushed`. |

Worktree results on `build/worktree-hearing`, evidence in `~/Projects/relate-hackathon-wt/.evidence/worktree-hearing/`:

- `worktree`: PASS (`worktree-ev/`)
- `cc-worktree`: PASS (`cc-worktree-ev/`)
- `cc-worktree-unpushed`: INFO, no hooks in the new folder and never heard (`cc-worktree-unpushed-ev/`)
- `cc-worktree-branch`: INFO, the worktree was based on `origin/HEAD` (main), not `origin/clipboard-feature`; no hooks; version 2 not heard (`cc-worktree-branch-ev/`)
- `cc-worktree` rerun: PASS, `session_folder_is_the_new_worktree` true (`cc-worktree2-ev/`)

Saved per case in `EVIDENCE_DIR/<case>/`: `result.json` (the answers above), `timeline.json`, `standin/requests/NNN.json` (every request body, key header left out) and `standin/requests.jsonl`, `state-*.json` (the session's hook state: waiter place, woken, told), `screen-*.txt` (the terminal at each step), `installed-settings.json`, `relate-kit.env`, `claude-debug.log`, `up.log`, `pty-driver.log`.

## Cost

No model use. Modal: one container of 2 CPUs and 4 GB for the run (about 12 to 20 minutes for `all`, billed per second) plus the image build; cents.

## What it showed (run of 2026-12-09, Claude Code 2.1.314, stand-in model)

Evidence: kept outside the repo, under `final/out/<case>/` (and `run4/`, the first full `prompt-idle` run).

| case | woke with no keystroke | seconds, accepted signature to the stand-in's request | ending | `Heard` for version 2 | first waiter gone |
|---|---|---|---|---|---|
| `prompt-idle` | yes | 5.1 (2.4 in `run4`) | `WAKE_READ` | yes | yes |
| `start-idle` | yes | 2.4 | `WAKE_READ` | yes | yes |
| `stop-mode` | yes | 1.5 | `WAKE_QUIET` | yes | yes |
| `wake-off` | no (waited 45 s) | none | none | not until a keystroke (control: "go on" brought version 2 and `Heard`) | no waiter was ever started |

The woken text reaches the model inside the user message as "Stop hook blocking error from command "Stop": ..." with the version's facts and the ending. The wait is up to the waiter's 5-second look. After the woken turn's `Stop` a new waiter is armed (it finds nothing unheard and stays); no second wake came in the 20 seconds after.
