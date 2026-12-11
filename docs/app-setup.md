# Setup in the app (switch `app_setup`)

With the switch `app_setup` on, a Mac with no team copy opens `desktop/pages/setup.html` instead of `none.html`. With it off every screen is as before. This file covers the Claude Code check and the setup screens; other parts of the setup have their own sections.

## The Claude Code check

`python -m gatekeeper.claudecheck` prints one JSON line: `{installed, path, signed_in, step, line}`. `step` is `install` (Claude Code is not here), `signin` (it is here, not signed in) or `ready`.

- **Installed.** `claudecode.command()` finds it: the program named by `RELATE_ASSISTANT_CLAUDE` (tests only), then the `PATH`, then the places a page server started from the Dock would miss: `~/.local/bin/claude`, `~/.claude/local/claude`, `/opt/homebrew/bin`, `/usr/local/bin`, nvm (`~/.nvm/versions/node/*/bin`), fnm (both its folders), volta (`~/.volta/bin`), npm's global folder (`NPM_CONFIG_PREFIX`, a `prefix=` line in `~/.npmrc`, `~/.npm-global`), and on Windows `%USERPROFILE%\.local\bin\claude.exe` and `%APPDATA%\npm\claude.cmd`. npm itself is never run.
- **Signed in.** Asked of Claude Code itself: `claude auth status` asks no model, prints JSON with `loggedIn` and exits 0 when signed in, 1 when not ([CLI reference](https://code.claude.com/docs/en/cli-reference)). It gets 10 seconds. A program that is missing, an older Claude Code with no such command, an answer that is not that JSON, or no answer in time all count as not signed in (the way `claudecode.py` always told them apart).
- **Talk follows the same check.** `claudecode.signed_in()` uses the same `auth_signed_in`, and a "not signed in" answer is trusted for only 3 seconds: a read after that asks again (and waits up to 2 seconds for the answer), so a person who has just signed in is never told to sign in.
- The words for each step (`line`) are in `src/gatekeeper/claudecheck.py`, marked `stand-in words (picks page)`. The install step carries the one fixed install line, `curl -fsSL https://claude.ai/install.sh | bash`; the sign-in step says to type claude in Terminal and sign in once, or, when `claude` is not on the PATH yet (a fresh install may not be, in a new Terminal), `run /full/path/claude once and sign in` with the full path the check found. No line a person reads holds a backtick, and the install line ends with a colon where it introduces the pasted line.

## The setup screens

`desktop/setupflow.js` answers four channels, each only to one of the app's own pages and only while `app_setup` is on: `relate:setup-flow-state`, `relate:setup-claude-check` (runs the check with the kit's python, 20 seconds, answers only the five fields), `relate:setup-copy` (puts the one fixed install line on the clipboard, nothing else) and `relate:setup-go` (moves between `claude`, `signin`, `choose`, `join`, `start-folder`, `start-empty`).

One screen at a time, all in `setup.html`:

1. **Claude Code.** The check runs again every 3 seconds; the page moves on by itself when it passes. A Copy button holds the install line. "Skip for now" moves on.
2. **Sign in.** `go('signin')` shows the existing GitHub sign-in page when nobody is signed in, and the person comes back to the choice screen; when someone is already signed in it goes straight to the choice screen.
3. **Start or join.** The judge button is on top (`docs/judge-path.md`); starting a project opens a second choice: a folder that already has a project, an empty project walked through (`pages/start-empty.html`), and the judge button again (`docs/start.md`, "Starting in the app"; the empty walk ends on `#/first-plan`, `docs/first-plan.md`, a folder on `#/product`); joining with a code loads `none.html?mode=join`, which shows only the join ways and a way back to setup (`docs/join.md`). Starting a project and joining both need the app signed in with GitHub.

The File menu's two entries for starting a project and joining with a code open the same page at `?step=choose` and `?step=join`. The labels in this file name the screens; the words a person reads are in the code, marked `stand-in words (picks page)`.

## The pieces

- **Start a project.** `desktop/startrun.js` runs `python -m gatekeeper.start --events --owner-key-stdin --github LOGIN --key-fingerprint FP --person NAME --no-open` (`docs/start.md`), with `--answer publish=yes|no` once the person has answered the public-repo question: with the repo public or unknown and no answer, `start` prints one `ask` event (key `publish`) and exits with code 3. The repo's own owner is not checked as a collaborator, and a collaborator check that cannot be made goes on with one say line. `desktop/README.md`, "Setup in the app", has the channels and their answers.
- **Invite and confirm a teammate.** The team page's Invite control runs `join invite --events --owner-key-stdin` through `desktop/inviterun.js`; the owner confirms on one sheet and macOS's own prompt (`docs/join.md`, "Confirming in the app"). A collaborator check that cannot be made goes on to the sheet with a say line. In the app the invite list drops the older "If it matches, finish in Terminal:" row (`src/gatekeeper/app/invite.js`); with `app_setup` off it stays.
- **The owner key.** One login Keychain item, never a file (`docs/owner-key-keychain.md`). An existing owner key locked with a passphrase keeps the Terminal way; the app never asks for a passphrase.
- **The judge's copy.** With the switch on the judge owns the copy (`docs/judge-path.md`, "With `app_setup` on").
- **The first plan.** `docs/first-plan.md`.
