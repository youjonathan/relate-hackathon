# Setup in detail

## The Mac install line

On a Mac, paste this in Terminal. It builds the app on your own Mac and opens it on the welcome screen. Sign in with GitHub before you press "Try the example", because only a copy made while you are signed in lets you confirm changes. To sign in, press "Start a project", then "Open github.com/login/device", type the code it shows and click Authorize on GitHub; the app comes back to Start a project, where you press Back. "Try the example" with no sign-in is for looking around. The app asks where to save the example (the default, `~/All-Nighter Clipboard`, is fine), then opens it with a short tour.

```
curl -fsSL https://raw.githubusercontent.com/youjonathan/relate-hackathon/main/install.sh | bash
```

That line installs the newest release. To install exactly release v1.0.0: <!-- waits on landing: release v1.0.0 -->

```
curl -fsSL https://raw.githubusercontent.com/youjonathan/relate-hackathon/v1.0.0/install.sh | bash -s -- --release v1.0.0
```

Stuck? Open an issue on this repo's GitHub page.

## `./setup` and `./try`

Needs `curl` and Python 3.11 to 3.13 (`uv` is optional). No sudo. On a Mac the install line above needs macOS 13.5 or newer (13.0 to 13.4 need Node.js 22.12 installed first).

`./setup` makes a `.venv` folder and a `.tools/` folder inside the clone, installs the pinned Python packages and downloads the `relate` 1.3.0 program, checking it against the release's `SHA256SUMS`. Machines it was run on and the steps: [install.md](install.md).

`./try` plays a saved example session (Jonathan, Matthew and Emma's weekend) into a temporary copy, prints what Jonathan's signed change means for each agent, and removes the copy. It takes a few seconds. The start of its output:

```
Version 2 (the current version of Clipboard), made by Jonathan: "You paste earlier copies from the keyboard, not from an app."
It drops: Account sign-in, Background saver, Copy alerts.

STOP: 2 of 5 helpers
  emma-claude (work: "Copy alerts"): its work serves "Copy alerts", dropped by version 2
    version 2 -DROPS-> part "Background saver" <-PART_OF- part "Copy alerts" <-SERVES- work "Copy alerts" <-TOOK- emma-claude
  matthew-codex-1 (work: "Account sign-in", "Sign-in button"): its work serves "Account sign-in", dropped by version 2
    version 2 -DROPS-> part "Account sign-in" <-SERVES- work "Account sign-in" <-TOOK- matthew-codex-1
```

The coverage line reads `5 of 5 helpers with work sorted; 4 of 5 have heard version 2; 1 cannot hear`. The one that cannot hear is jonathan-opencode: it is listed by hand, and its laptop has no OpenCode plugin ([listed-helpers.md](listed-helpers.md)). The whole output, with the warned, carry-on, not-heard, heard-late and said-back answers: [example.md](example.md). `KEEP=1 ./try` leaves the Relate store on disk to query yourself. Other ways to run it: [try-more.md](try-more.md).

## The Mac app

The install line builds `All-Nighter.app` on your own Mac, so macOS shows no warning. It installs git (through Apple's Command Line Tools window, only if missing), uv, Python 3.12, the project's packages, the `relate` program and Node.js for the build, and takes [36 seconds](desktop.md#how-long-it-takes) on a fast connection with git already there. It installs the newest release; with no release yet it installs `main` as it stands. It opens the app at the end, on the welcome screen: "Try the example", "Start a project" and "Join with a code". Step by step: [desktop.md](desktop.md) and [app-setup.md](app-setup.md).

The app's GitHub sign-in asks for one permission, `write:ssh_signing_key`, the right to add a signing key to your account. It gives git no access and cannot read or change your repositories.

The judge's button, "Try the example", sits on the welcome screen and needs no GitHub sign-in. The copy it makes is the judge's own when the app can use the owner key in the Mac's Keychain; when it cannot, the copy is a viewer of the saved example, for looking around, and the app says so ([judge-path.md](judge-path.md)).

## Your own team

To use All-Nighter on your own project, the owner presses "Start a project" on the welcome screen, signs in with GitHub, and picks the project folder (or an empty project, walked through). To invite a teammate, the owner presses Invite on the team page, compares the fingerprint with them by voice or video, and confirms on one sheet and the Mac's own prompt. The teammate presses "Join with a code" and pastes the owner's line. [app-setup.md](app-setup.md) has the screens. An owner key already locked with a passphrase keeps the Terminal way: `~/All-Nighter/start --github LOGIN` and `~/All-Nighter/join invite --github TEAMMATE --person NAME` in the project folder ([start.md](start.md), [join.md](join.md)).

If joining fails, the owner adds the teammate to the repository on GitHub, and the teammate signs in to git on their Mac once, with GitHub's `gh` tool ([cli.github.com](https://cli.github.com), then `gh auth login`) or with an SSH key they already have on GitHub. The app's GitHub sign-in only adds a signing key, so it does not do this.

## Windows

A one-line PowerShell install exists (`irm https://raw.githubusercontent.com/youjonathan/relate-hackathon/main/install.ps1 | iex`, [windows.md](windows.md)). It installs the kit and, from release v1.0.0, the Windows app. <!-- waits on landing: release v1.0.0 --> No person has clicked through Windows yet. Linux and an Intel Mac were not run on real hardware.

## Talk, Claude Code and your own key

Talk (the app's chat with Claude about your plan) also drafts a change from what the team says or pastes into it. Talk, drafting a change, the news lines and the Event fill-in ("Suggest from this page") use Claude: Claude Code installed and signed in on that laptop (install with `curl -fsSL https://claude.ai/install.sh | bash`, then run `claude` once), or your own Anthropic key. When both are there, the key wins. The Research screen needs Claude Code signed in on that laptop, and the Design versions and the overnight run need Claude Code or Codex on that laptop; they never use the key. The app reads and stores no login or key. Without either, everything else works. Talk sends what a person says or pastes, with the product's signed state, to Anthropic.

To run them with your own key, open a new Terminal window, type this (it asks for the key and shows nothing as you paste, and the key stays out of your shell history).

In the Mac's Terminal:

```
read -rs "ANTHROPIC_API_KEY?Paste your Anthropic key, then press Return: "; export ANTHROPIC_API_KEY
```

Then, in the same window, from the repo folder, play the example into a new folder and start its page server:

```
ROOT="${TMPDIR:-/tmp}/relate-app"
PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.session play demo/sessions/example --into "$ROOT"
PYTHONPATH=src DO_NOT_TRACK=1 .venv/bin/python -m gatekeeper.pageserver "$ROOT/jonathan" --person jonathan
```

Open http://localhost:8770/. When you are done, press Ctrl-C and close that Terminal window, which drops the key. The app opened from the Dock uses your Claude Code login instead. More: [assistant.md](assistant.md).
