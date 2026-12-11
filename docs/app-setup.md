# Setup in the app (switch `app_setup`)

With the switch `app_setup` on, a Mac with no team copy opens `desktop/pages/setup.html` instead of `none.html`. With it off every screen is as before. This file covers the Claude Code check and the setup screens; other parts of the setup have their own sections.

## The Claude Code check

`python -m gatekeeper.claudecheck` prints one JSON line: `{installed, path, signed_in, step, line}`. `step` is `install` (Claude Code is not here), `signin` (it is here, not signed in) or `ready`.

- **Installed.** `claudecode.command()` finds it: the program named by `RELATE_ASSISTANT_CLAUDE` (tests only), then the `PATH`, then the places a page server started from the Dock would miss: `~/.local/bin/claude`, `~/.claude/local/claude`, `/opt/homebrew/bin`, `/usr/local/bin`, nvm (`~/.nvm/versions/node/*/bin`), fnm (both its folders), volta (`~/.volta/bin`), npm's global folder (`NPM_CONFIG_PREFIX`, a `prefix=` line in `~/.npmrc`, `~/.npm-global`), and on Windows `%USERPROFILE%\.local\bin\claude.exe` and `%APPDATA%\npm\claude.cmd`. npm itself is never run.
- **Signed in.** Asked of Claude Code itself: `claude auth status` asks no model, prints JSON with `loggedIn` and exits 0 when signed in, 1 when not ([CLI reference](https://code.claude.com/docs/en/cli-reference)). It gets 10 seconds. A program that is missing, an older Claude Code with no such command, an answer that is not that JSON, or no answer in time all count as not signed in (the way `claudecode.py` always told them apart).
- **Talk follows the same check.** `claudecode.signed_in()` uses the same `auth_signed_in`, and a "not signed in" answer is trusted for only 3 seconds: a read after that asks again (and waits up to 2 seconds for the answer), so a person who has just signed in is never told to sign in.
- The words (stand-in words, picks page): not installed, "Claude Code isn't installed. Open Terminal and paste this line" and `curl -fsSL https://claude.ai/install.sh | bash`; not signed in, "Claude Code is installed but not signed in. Open Terminal, type `claude` and sign in once".

## The setup screens

`desktop/setupflow.js` answers four channels, each only to one of the app's own pages and only while `app_setup` is on: `relate:setup-flow-state`, `relate:setup-claude-check` (runs the check with the kit's python, 20 seconds, answers only the five fields), `relate:setup-copy` (puts the one fixed install line on the clipboard, nothing else) and `relate:setup-go` (moves between `claude`, `signin`, `choose`, `join`, `start-folder`, `start-empty`).

One screen at a time, all in `setup.html`:

1. **Claude Code.** The check runs again every 3 seconds; the page moves on by itself when it passes. A Copy button holds the install line. "Skip for now" moves on.
2. **Sign in.** `go('signin')` shows the existing GitHub sign-in page when nobody is signed in, and the person comes back to the choice screen; when someone is already signed in it goes straight to the choice screen.
3. **Start or join.** "Try this out if you're a Relate judge" on top; "Start a project" opens a second choice ("A folder that already has a project", "An empty project, walked through" (`pages/start-empty.html`), and the judge button again); "Join with a code" loads `none.html?mode=join`, which shows only the join ways and a "Back to setup" button.

The File menu's "Start a project…" and "Join with a code…" open the same page at `?step=choose` and `?step=join`.
