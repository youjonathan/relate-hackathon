# Try the app as a team member

Three one-line commands for the Terminal. They put the newest `main` on a Mac, start the Clipboard example the judge's button makes (`~/All-Nighter Clipboard`, see `docs/judge-path.md`) as your own team member, and pick up a later change. Paste one line at a time.

## (a) Install the newest main

```
S=$(git ls-remote https://github.com/youjonathan/relate-hackathon.git refs/heads/main | cut -f1); A=$(ls -d /Applications/All-Nighter.app ~/Applications/All-Nighter.app 2>/dev/null | head -1); R=$(sed -n 's/.*"repo": *"\([^"]*\)".*/\1/p' "$A/Contents/Resources/build-info.json" 2>/dev/null); osascript -e 'quit app "All-Nighter"' 2>/dev/null; if [ -n "$R" ]; then bash "$R/install.sh" --release "$S"; else curl -fsSL https://raw.githubusercontent.com/youjonathan/relate-hackathon/main/install.sh | bash -s -- --release "$S"; fi
```

It reads the newest commit of `main`, quits the app, and installs that exact commit. With an app on the Mac it reuses the checkout the app was built from (its build record names it); with none it downloads the project into `~/All-Nighter`. Either way it then runs `./setup`, builds the app, copies it into Applications and opens it. It stops if that checkout has changes of your own; the app has already been quit by then, so open it again from Applications. It cannot update an app built from a git worktree (install.sh refuses linked checkouts): build from the main checkout, or paste the curl line (the last part of line (a)) by itself.

## (b) Start the Clipboard example as yourself

```
A=$(ls -d /Applications/All-Nighter.app ~/Applications/All-Nighter.app 2>/dev/null | head -1); R=$(sed -n 's/.*"repo": *"\([^"]*\)".*/\1/p' "$A/Contents/Resources/build-info.json" 2>/dev/null); [ -n "$R" ] || { echo "No All-Nighter app found: paste line (a) first."; false; } && cd ~/"All-Nighter Clipboard" && "$R/start" --port 8780 --key ~/.config/all-nighter-member-test/owner.key --person jonathan
```

If no app is found it says `No All-Nighter app found: paste line (a) first.` and stops. It runs `start` from the app's own checkout inside the Clipboard folder, with a new owner key in a folder of its own, so your real owner key in `~/.config/relate-hackathon` is never near it. The folder gets its own team home, which never meets the judge's copy.

It asks, in this order:

1. A passphrase for the new owner key, typed twice. Nothing shows as you type.
2. Only if it finds an AI coding helper working in the folder: "Carry on anyway? (yes/no)". It stops them for you only by asking you to.
3. It opens `http://localhost:8780/#/new` in your browser. Press "Make a passkey for this laptop" there and use Touch ID. The Terminal waits for it (up to twenty minutes).
4. "Does the page show the same fingerprint? (yes/no)". Compare it with the page, then type `yes`.
5. The owner key passphrase once more, to sign your person and your helper into the copy.
6. Only if it finds a `.codex` folder or Codex running there: whether to install the Codex hooks. The same for OpenCode.
7. "Create the file and add these sentences to .../CLAUDE.md? (yes/no)". The Clipboard template has no `CLAUDE.md`, so `yes` creates one holding three standing sentences (say back a signed change, record a decision, save a research note). `no` leaves the folder without one.

It writes:

- The owner key and `owner.pub` in `~/.config/all-nighter-member-test/`.
- The team home `~/.local/share/relate-hackathon/All-Nighter-Clipboard-<8 hex>/` with the copy, `shared/`, logs and `start.json`. Its port is 8780 for good.
- In the Clipboard folder, as new uncommitted files: `.relate-hook`, `.claude/settings.json` (our hook entries) and `.gitattributes`. It also adds the line `/.claude/relate-hooks/` to `.git/info/exclude` and writes `.git/relate-kit.env`, which stays inside the git folder.
- `CLAUDE.md` in the Clipboard folder, only if you answered `yes` to question 7.

It leaves a page server on port 8780 and `up` running, and prints the command that stops them.

## (c) Pick up a later change

```
A=$(ls -d /Applications/All-Nighter.app ~/Applications/All-Nighter.app 2>/dev/null | head -1); R=$(sed -n 's/.*"repo": *"\([^"]*\)".*/\1/p' "$A/Contents/Resources/build-info.json" 2>/dev/null); O=$(sed -n 's/.*"commit": *"\([^"]*\)".*/\1/p' "$A/Contents/Resources/build-info.json" 2>/dev/null); [ -n "$R" ] || { echo "No All-Nighter app found: paste line (a) first."; false; } && git -C "$R" fetch -q origin && if git -C "$R" diff --quiet "$O" origin/main -- desktop setup requirements.txt pyproject.toml install.sh src/gatekeeper/name.py; then osascript -e 'quit app "All-Nighter"' 2>/dev/null; git -C "$R" checkout -q --detach origin/main && cd ~/"All-Nighter Clipboard" && { "$R/start" --stop; "$R/start" --port 8780 --key ~/.config/all-nighter-member-test/owner.key --person jonathan --no-open && open -a All-Nighter; }; else echo "The app itself changed: paste line (a) again."; fi
```

The rule:

- A landing that changed `desktop/`, `setup`, `requirements.txt`, `pyproject.toml`, `install.sh` or `src/gatekeeper/name.py` needs line (a) again. The line compares against the commit the app was built from (its build record), so a line (a) that moved the checkout but failed to build still says so. It then changes nothing but the fetch.
- A landing that changed only `src/` (or any other file outside those) needs a quit and reopen. The line does it: quits the app, moves the checkout to the newest `main`, stops the page server and `up`, starts them again (even if a restart of the Mac left them dead) with the same port, key and name, and opens the app.

The second `start` asks nothing, because the passkey and the slips are already in the copy. The one exception is a landing that adds to `kinds/team.toml`: it then asks "Put these kinds in force in this copy? (yes/no)" and the owner key passphrase.

## Notes for agents (from CLAUDE.md)

- Trying the app by hand as a team member on the judge's Clipboard example: `docs/try-as-member.md` holds the three Terminal lines (install the newest `main`, `start` in `~/All-Nighter Clipboard` on port 8780 with a key of its own in `~/.config/all-nighter-member-test/`, pick up a later landing). `/opt/miniconda3/bin/modal run checks/member_lines_modal.py --out FILE` (`--round2` adds the restart, half-finished-install and no-app cases) runs all three in one container with a throwaway HOME (Linux stops `install.sh` at its Mac check; stubs stand in for `osascript` and `open`).
