# The desktop app: install guide

This installs the All-Nighter desktop app on a Mac. The app is built on your own Mac from this project's files, so macOS shows no "unidentified developer" warning. A computer that is not a Mac has no app: Windows has its own page (`docs/windows.md`), and Linux uses `git clone`, `./setup` and `./try` (the README's "Setup and run").

The line installs the newest release of All-Nighter (`docs/releases.md`), or `main` when the project has no release. When it installs `main`, one line says so.

You need: a Mac (macOS 13 or newer, and macOS 13.5 or newer if the Mac has no Node.js 22.12 or newer of its own, because the Node.js the script downloads needs it; it was run on macOS 26.6.2 only), an internet connection, and about 2 GB of free space. You do not need to know how to code. No password is asked.

## Install, step by step

1. **Open Terminal.** Press the Command key and the space bar together, type `Terminal`, and press Return. A window with a line of text and a blinking cursor opens. This is where you type; it is safe.
2. **Paste this one line and press Return:**

   ```
   curl -fsSL https://raw.githubusercontent.com/youjonathan/relate-hackathon/main/install.sh | bash
   ```

   (To paste: Command and V together. If you were given the project's folder instead, type `bash ` (with a space after it) in Terminal, drag the folder's `install.sh` file into the Terminal window, and press Return. The script then uses that folder as it is, so nothing is downloaded from GitHub.)
3. **Watch the lines scroll by.** The script prints "Step 1 of 9" and so on ("of 10" when the line has `--join`, below), each with a plain sentence of what it is doing and how many seconds have passed. You do not type anything. In steps 3 to 8 no window and no password appears.
4. **A window from macOS may appear, only if your Mac does not have git yet** (git is a tool that downloads the project's files). It says it needs the command line developer tools. Click **Install**, then **Agree**, and wait: it takes several minutes. The Terminal window waits for it (up to 30 minutes) and carries on by itself. Most Macs that have been used for anything else already have it, and then no window appears.
5. **Wait.** The slow parts are the downloads and the build. Nothing needs a click. If the Terminal window looks stuck for a minute or two during "Building the app", it is working.
6. **Read the last lines.** They say "The app is at ..." with the place. If a line starts with "Stopped:", it says what went wrong and what to do (usually: check the internet and paste the same line again).
7. **Open the app.** Open the Applications folder (in Finder: Go, then Applications; or press Command and space and type the app's name). The app is called All-Nighter. Double-click it. macOS shows no warning, because the app was made on this Mac and not downloaded.

If the Applications folder is not writable for your user (a Mac set up as a "standard" user), the app goes into a folder called Applications inside your home folder instead, and the last line says where.

### How long it takes

Measured on one Mac with a fast connection and git already there, on a fresh home folder: 36 seconds in all (the project 1 s, uv 2 s, Python and `./setup` 10 s, Node.js 5 s, the building blocks and the build 18 s, the copy under 1 s). Run a second time it took 13 seconds and replaced the app. If the developer tools window (step 4) appears, add several minutes (an estimate, not measured). A slow connection adds more.

### Prompts you may see

- The macOS developer tools window (step 4): only if git is missing. Click Install, then Agree.
- No password prompt. The script never uses `sudo` and writes nothing outside the places listed under "Remove" below.
- No window and no password appears in steps 3 to 8 (the project, uv, Python, Node.js, the build, the copy).

## After installing

Opened from the Dock, the app's Talk and Notes assistant use your own Claude Code on this Mac: it must be installed and signed in once. To install it, paste `curl -fsSL https://claude.ai/install.sh | bash` in Terminal, then run `claude` and sign in. The app starts its page server with `--claude-code`, and each answer is one `claude -p` run of your Claude Code, on your own login. The app reads and stores no login or key.

### Trying it as a judge

On a Mac with no All-Nighter project yet, the app opens on its welcome screen with "Try the example"; on a Mac that already has one and is not signed in, it opens on "Sign in with GitHub", whose judge box has the same "Try the example" button. Sign in first to make changes in the example; without a sign-in the copy is for looking around. Pressing it without signing in skips the sign-in; once the Clipboard project is made the app remembers that, so the next launch does not ask for the sign-in again (File, then Sign in with GitHub, turns it back). With no team copy on the Mac the page after it, "No team copy on this Mac yet", has the same button. Press it, keep the folder it offers (`All-Nighter Clipboard` in your home folder) or pick another, and wait: about ten seconds for a look-only copy, a minute or two for a copy of your own (macOS first asks for Touch ID and your login password to keep its signing key in your Keychain). The app makes a copy of Clipboard, the example project, in that folder, plays the example's story into it, and opens it on Product with a short tour of the main screens. Everything shown is marked "From the example's story". If something is missing (git, or a free folder name), the page says what in one line and gives the one step that fixes it. `docs/judge-path.md` has the details.

The app is where you confirm changes. Three things happen once, in this order: you sign in to the app with GitHub, the project is started (by the owner) or joined (by a teammate, in one of three ways), and the owner checks your key with you. Terminal is the window where you type commands; the lines below are pasted into it, never typed by hand.

### 1. Sign in to the app with GitHub, once

1. Open the app (the Applications folder, as in step 7 above). The first time on this Mac it says "Sign in with GitHub" and shows a code of 8 characters.
2. Click the button to open GitHub's page (github.com/login/device), type the 8 characters there, and click Authorize. GitHub asks this once, to let the app add a signing key to your account.
3. The app makes a key that only this app can use, adds it to your GitHub account (it shows up there as a signing key whose name starts with `Relate`), and keeps the private half locked on this Mac. It then says "Signed in as @LOGIN" and shows the key's fingerprint: four groups of four letters and digits, such as `1a2b 3c4d 5e6f 7a8b`. LOGIN is your GitHub user name (the name in the address of your GitHub page, for example `jonathan-gh`). Leave the app open.

When the project's switch `github_keep` is on, sign-in adds a signing key to your GitHub account and nothing more: the permission the app asks for is `write:ssh_signing_key`, and the app cannot read or change your repositories. The app keeps that permission in your Mac's login Keychain (the same place the `gh` command keeps its own), so you sign in once for this Mac, not once per project. Reopening the app, or joining a second project, needs no new sign-in. If your team's GitHub organisation limits apps, an owner of the organisation may have to approve All-Nighter first. Any program running as you on this Mac can read the kept permission, so keep your Mac's password to yourself and sign out (see Remove) before you give the Mac to anyone else.

The project's OAuth app client id is filled in `desktop/github-oauth.json`, so sign-in works in the app as it is. The app asks GitHub only for the right to add a signing key. It does not give git any access to your repositories: a team's records travel with the git sign-in your own Mac already has (below).

### 2. Start the project (the owner) or join it (a teammate)

**The owner of the project** (the person who started it) first gets Terminal into the project's folder: type `cd ` (with a space after it), drag the project folder from Finder onto the Terminal window (it types the folder's path), and press Return. Then paste this, with their own GitHub user name in place of `LOGIN`, and press Return:

```
~/All-Nighter/start --github LOGIN
```

It keeps the team's page and its helper program running in the background (the app shows the page). It asks for a new passphrase twice (a password only for this team; keep it somewhere safe), then shows your key's fingerprint and asks whether it is the same as the one in your app. Compare them on your own screen, and type `yes`. For each teammate the owner then runs `~/All-Nighter/join invite --github LOGIN --person NAME` in the same folder, with the teammate's GitHub user name and the short name the team will know them by; it prints the line to send (and, under it, the install line) and waits for the teammate.

**A teammate on their own Mac** starts in one of three ways. Each one is complete by itself and each ends in the same check by the owner (step 3). With a project that has a GitHub repository (git mode, the default), the owner first adds your GitHub login to that repository (Settings, then Collaborators), and your Mac needs its own git sign-in to GitHub: if it has none, `join` stops and says so; sign in to git on your Mac once, for example with `gh auth login` (GitHub's `gh` is at https://cli.github.com), then run the same line again. With no repository, each way needs the shared folder kept in step between the two Macs (the owner sets that up; the join page shows its path on your Mac). Ways 1 and 2 need the app installed and signed in with GitHub as the login the owner invited (step 1 above).

1. **A code in the app.** The owner sends you the line (or the install line under it) directly, in a message or by voice. Open the app. It says "No team copy on this Mac yet". Under "Join with a code" paste it into "The line or code your owner sent you", then press "Join". "Choose your project folder" is optional: pick the folder your agents work in if you have one; with none, you join with no project. With a project folder the app then asks, once, whether to add the OpenCode plugin and the standing sentences to the project: press "Yes" or "No" for each (the plugin, the sentences for `CLAUDE.md`, and the sentences for `AGENTS.md` when it has one), then "Done". The app then lists what it wrote and where (everything the join wrote, also by an earlier round of answers or before you closed the app), which you commit yourself, and "Open your team page" opens the team page. If the line has no GitHub login in it, or is for another login than the one the app is signed in as, the app says so in one line (and offers "Sign in with GitHub" when you are not signed in).
2. **GitHub sign-in alone.** Open the app, signed in with GitHub. In git mode, type the team's repository (OWNER/NAME or its address) or choose your project folder, and press "Look for my invite"; with a shared folder, the app looks by itself every few seconds. When the owner has invited your login, the app shows "An invite for you" with "Your owner invited you as NAME." Press "Join". Nothing is pasted or typed. The app joins with no project.
3. **The install line.** In Terminal, paste the line the owner's `join invite` printed under the first one, which starts like the install line at the top of this page and ends in `--join CODE --github LOGIN --person NAME` (if you were given the project's folder, run `bash install.sh --join CODE --github LOGIN --person NAME` from it, which joins with no project; to join with a project, run it from your own project's folder with the path to `install.sh` in front). It installs the app as above, opens it so you can sign in with GitHub as LOGIN, then joins on its own as step 10 (in the project's folder if you ran it from one, else with no project). Paste the same line again if it stops: it carries on.

In all three the app (or Terminal) then shows a **key id** of four groups of four letters and digits. In ways 1 and 3 you read it to the owner by voice or video: "Read this key id to the owner by voice or video." In way 2 the page says "Ask the owner to read you the key id they see. Press a button once they have said it." with two buttons: press **"It matches"** only after the owner has said the same key id (the owner's key and invite are part of the id, so an invite someone else put in the shared folder shows a different one); press "It does not match" if it differs, and the app puts that attempt aside and asks you to get the owner's join line instead. Only after "It matches" does the app wait for the owner's slips. Then it says "Waiting for the owner to say yes. This can take a few minutes." and, when the owner has finished, "The owner said yes. Starting your team page…" and "Done. Opening your team page…". If the wait runs out the page offers "Wait again".

(If you installed from a folder you were given instead of `~/All-Nighter`, type that folder's path in place of `~/All-Nighter`. If your project is in `~/Relate`, the install line makes `~/All-Nighter` a link to it, so either path works.)

### 3. The owner checks your key with you

When a teammate joins, the owner's Terminal first asks whether the joining Mac shows the key id (the owner types `yes` only when it does), then reads the teammate's new key from GitHub and shows its fingerprint. The owner and the teammate compare it: the owner reads it out, and the teammate checks that it is the one their app shows. The owner's tool only looks at keys made in the last 30 minutes; if you signed in to the app longer ago, the owner's Terminal says so and the owner adds `--key-fingerprint` with the fingerprint your app shows, which you read out by voice, video or in person. **This is done by voice, by video call or in person, never by a text message or an email**: a helper working on a computer could send a message of its own. If the two match, the owner types `yes`. If they do not match, the owner types `no` and nothing is admitted. When the owner has typed the passphrase, in ways 1 and 2 the app moves on by itself; after way 3 press "Check again" in your app (until then it says "You are signed in, but not admitted yet" and shows what the owner has to do). The owner's passphrase is typed in the owner's Terminal only, never in the app.

### 4. Confirming a change

From then on, a change you make in the app's page (a new change, a new part, a demo step) is confirmed with one click. The app opens its own small window named "Confirm", which lists every field of the change in plain lines and then the exact text that will be signed. Scroll to the end; the Confirm button turns on after you have scrolled down and a second has passed. Click Confirm to sign, or Cancel (or press Escape) to sign nothing. After a Cancel, the app refuses to confirm anything for 5 seconds. Reading the window is the check: if it shows something you did not mean, press Cancel.

Every other copy of the team checks your signature on its own, without going to GitHub. The app's own how-to, for people who code, is `desktop/README.md`; the checks behind GitHub signing are in `docs/github-signin.md`.

### Setting up in the app (the switch `app_setup`)

With the switch `app_setup` on, a Mac with no team copy opens the setup screens in place of the "No team copy" page, one screen at a time: first a check that Claude Code is installed and signed in (with the one line to paste in Terminal when it is not), then the GitHub sign-in, then a choice between starting a project (a folder that already has one, or an empty one the app walks you through) and joining with a code, with the judge's button on top. Skipping the sign-in brings you back to that choice, and the app remembers it: the next launch goes through the Claude Code check and then to the choice, not to the sign-in page. "Sign in with GitHub" is on that choice while nobody is signed in, and on "Start a project" too. If the project's repo is public or the app cannot tell, the app asks first whether the team's plan may be pushed there ("Yes, go on" or "No"); on No nothing is made. The empty project's repo box says that making the repo asks GitHub for permission to make and push to private repos and that this Mac's git must be signed in to GitHub (once, with GitHub's gh tool: https://cli.github.com, then `gh auth login`); the page shows the run's progress lines and warnings, and pressing Start again with the same name reuses the folder and the repo already made. If the judge's button cannot use an owner key on this Mac, the judge gets the viewer copy with a note that it is for looking around. A project started this way keeps its owner key in the Mac's login Keychain: the app makes it, never shows it and never asks for a passphrase, and macOS asks for Touch ID or your Mac's password whenever the key is used. An owner key you already made with a passphrase keeps the Terminal way, and the app shows you the one line to paste. The owner also confirms a teammate in the app (a window with the key id and the fingerprint, then macOS's prompt) instead of in Terminal. With the switch off the app is as described in the rest of this page. `docs/app-setup.md` has the pieces.

## Setting up GitHub sign-in, once (the repo's owner only)

This is done one time, by the person who owns the project's repository on GitHub, so that the app can ask GitHub for the sign-in code. Nobody else can do it, and nothing here is secret: the Client ID you copy is public.

1. On github.com, click your picture at the top right, then **Settings**, then (at the bottom of the left list) **Developer settings**, then **OAuth Apps**, then **New OAuth App**.
2. Fill in: **Application name** (for example the project's name), **Homepage URL** (the project's GitHub address), and **Authorization callback URL**: `http://127.0.0.1/` (the app's sign-in does not use it, but GitHub wants one).
3. Tick **Enable Device Flow**.
4. Click **Register application**. GitHub shows the app's page with a **Client ID** (a short line of letters and digits). Copy it. Do **not** click "Generate a new client secret": the app has no secret and needs none.
5. In the project's folder in the All-Nighter folder (`~/All-Nighter`), open `desktop/github-oauth.json` in any text editor. It holds `{"client_id": ""}`. Paste the Client ID between the empty quotes, save, then commit and push the change as you do any other change to the project.
6. Everyone who uses the app pastes the install line from the top of this page again. That updates `~/All-Nighter` and rebuilds the app with the Client ID in it. Quit the app first if it is open.

If the app later says GitHub does not know its client id, or that sign-in is switched off, step 2 or 3 was missed: fix it on the OAuth app's page on GitHub (no rebuild is needed for step 3).

## Update

Paste the same line again. It updates the project in `~/All-Nighter` to the newest release (or to `main` when there is none), rebuilds the app and replaces the old one (the copy step also removes `relate-hackathon.app` of ours from the same Applications folder, so there is one app); nothing else changes. Quit the app first if it is open. A teammate whose app is on another version than the owner's sees "Your team is on ..." with an Update button: it rebuilds the app onto the owner's version and runs the same join again (`docs/join.md`, "Joining on another release"). If you changed files in `~/All-Nighter` yourself, the script stops and says so rather than overwrite them. If you installed from a folder you were given, update that folder yourself (`git pull` in it), then run `bash install.sh` from it again.

To install a given release, older or newer than the one you have, add `--release` and its name to the line: `curl -fsSL https://raw.githubusercontent.com/youjonathan/relate-hackathon/main/install.sh | bash -s -- --release v1.2.0`. A name the project does not have stops with one line.

## Remove

If the switch `github_keep` is on, first choose File, then "Sign out of GitHub…" in the app: it removes the kept permission and the app's signing key from this Mac. It does not take the permission back on GitHub; do that under GitHub's Settings, then Applications, and revoke All-Nighter there (GitHub's page says revoking an app deletes the SSH keys the application generated; it does not say what happens to the signing key the app added, so look under Settings, then SSH and GPG keys, and remove the key whose name starts with `Relate` yourself if it is still there).

1. Quit the app, then drag it from Applications to the Trash.
2. Drag the folder `All-Nighter` in your home folder to the Trash (or the folder you installed from; if `Relate` is also there, it is your earlier install that `All-Nighter` links to, so drag it too). That removes the project, its Python packages, the Node.js copy the script downloaded, and the build's caches (npm, Electron and uv's, all under its `.tools` folder).
3. Your team's data is kept outside both (under `~/.local/share/relate-hackathon`, made by `./start` or `join`; a Mac that joined with no project keeps its copy in `no-project/` there), so removing the app does not touch it.
4. The script also put a few things outside the project and outside Applications. To remove exactly those, paste this in Terminal:

   ```
   rm -f ~/.local/bin/uv ~/.local/bin/uvx ~/.local/bin/python3.12
   rm -rf ~/.local/share/uv/python ~/.config/uv/uv-receipt.json
   ```

   Do this only if the script installed uv for you (the step 4 line said "Installing uv"). If it said "uv is already there", uv was yours and these lines would remove things that are not the script's; skip this step. Nothing of Electron or the npm cache is outside the project folder.

## For people who code: what `install.sh` does

It refuses, with one line, a folder that is a git worktree or whose `.venv` or `.tools` is a link. Run it with `curl ... | bash` or from a clone with `bash install.sh [--dry] [--stop-after N] [--release REF] [--join CODE [--github LOGIN --person NAME]]` (`curl ... | bash -s -- --join CODE ...` for the same with the curl line). Run as a file from inside a git checkout of this project with `RELATE_DIR` not set, it uses that checkout as `RELATE_DIR`: step 3 downloads nothing, fetches nothing and moves nothing (so a private repository asks no password), and a checkout with local changes is built as it is, with a line saying so. `--dry` prints every step and does nothing. `--stop-after N` stops after step N (for trying the first steps without the build). It never uses `sudo`.

1. Checks this is macOS 13 or newer on arm64 or x86_64; on macOS 13.0 to 13.4 with no Node 22.12 or newer on the PATH it stops, because Node 24 needs macOS 13.5.
2. git: if `xcode-select -p` or `git --version` fails, runs `xcode-select --install` and checks every 10 seconds, for up to 30 minutes.
3. The project: in a local checkout (above) uses it as it is. Otherwise, with `RELATE_DIR` not set and no `~/All-Nighter`, an earlier install of this repo in `~/Relate` (a git checkout whose `origin` is `RELATE_REPO_URL`) is kept where it is and `~/All-Nighter` is made a symbolic link to it (one line says so; `~/Relate` is never moved or deleted). Otherwise clones into `RELATE_DIR` if absent. If present and its `origin` is `RELATE_REPO_URL`, fetches (with tags), refusing if tracked files have local changes (untracked files such as build output do not count). If present and not this repo, stops. Then it checks out, detached, the newest release tag (`vMAJOR.MINOR.PATCH`, the highest version); with `--release REF` exactly that tag or commit, older or newer than what the folder has (a REF the remote does not have stops with one line); with `RELATE_REF` that branch (fast-forward only), tag or commit; with no release tag on the remote, `main`, and one line says so.
4. uv: if none is on the PATH or in `~/.local/bin`, installs Astral's with its official installer (`UV_NO_MODIFY_PATH=1`, so your shell files are left alone).
5. `uv python install 3.12` (uv's output goes to `RELATE_DIR/.tools/uv.log`, named if it fails), then `./setup` in `RELATE_DIR`. `./setup` uses `--no-python-downloads`, and finds uv's own Python 3.12 because uv looks in its own folder first.
6. Node: uses `node` on the PATH if it is 22.12 or newer (with `npm`; Electron 45 and its packager need `node >= 22.12.0`). Otherwise downloads the pinned Node.js release (v24.23.0, the 24 LTS line) for this Mac from nodejs.org, checks it against that release's `SHASUMS256.txt`, and unpacks it into `RELATE_DIR/.tools/node/`, for the build only. A mismatch deletes the download and leaves nothing unpacked.
7. Build, with `npm_config_cache` and `electron_config_cache` set to folders under `RELATE_DIR/.tools/` (and `UV_CACHE_DIR` to `RELATE_DIR/.tools/uv-cache` for steps 4 and 5): `npm --prefix desktop ci`, then `npm --prefix desktop run build`, expecting exactly one `*.app` in `desktop/out/`. It deletes the old `desktop/out/` first. If the checked-out version has no `desktop/`, it stops.
8. Copies the app into `RELATE_APPS_DIR` with `ditto` (to a temporary name, then renames it). An app of the same name is replaced only if its bundle id (`local.<name>.desktop`) is the built app's; otherwise it stops. The built app is `All-Nighter.app`; an app `<name>.app` (the bundle id's own name, `relate-hackathon.app`) with the same bundle id is removed from the same folder after the copy.
9. Prints where the app is and the total time.
10. Only with `--join CODE` (the total is then "of 10"): runs `$RELATE_DIR/join CODE` in the folder the line was run from when that is a git project other than the kit itself (its input is the terminal when one can be opened), else with `--no-project`; with `--github LOGIN --person NAME` it adds them, says "Open the app and sign in with GitHub as LOGIN first." and opens the app. `--join` checks the code's shape (`rj1.` and letters, digits, dots, underscores, hyphens), that `--github` and `--person` come together, the login and the name, before step 1; `--github` or `--person` without `--join` is refused. If `join` stops, the script says "Joining stopped. Read the line above, fix what it says, then paste the same line again: it carries on from here." and exits 1.

It writes only in `RELATE_DIR` (including `.tools/` with Node, the npm, Electron and uv caches and `uv.log`), `RELATE_APPS_DIR`, `~/.local/bin` (uv, and the `python3.12` link `uv python install` makes there), and uv's own folders (`~/.local/share/uv/python`, `~/.config/uv/uv-receipt.json`); step 10 (`join`) also writes the team's home under `~/.local/share/relate-hackathon/` and, in a project folder, the hooks `join` installs there (`docs/join.md`). The build's npm, Electron and uv caches are in `RELATE_DIR/.tools/`; nothing of Electron is outside.

| Variable | Default | Meaning |
| --- | --- | --- |
| `RELATE_REPO_URL` | `https://github.com/youjonathan/relate-hackathon.git` | where the project comes from |
| `RELATE_REF` | unset | branch, tag or commit to build; unset means the newest release tag (`--release REF` is the same for a tag or commit, detached) |
| `RELATE_DIR` | `$HOME/All-Nighter` | where the project goes |
| `RELATE_APPS_DIR` | `/Applications` if writable, else `$HOME/Applications` | where the app goes |
| `RELATE_NODE_DIST` | `https://nodejs.org/dist` | where Node's releases are read from (tests) |
| `RELATE_NODE_VERSION` | `v24.23.0` | the Node release to download (tests) |
| `RELATE_CLT_POLL` | `10` | seconds between looks for git (tests) |
| `RELATE_INSTALL_TTY` | `/dev/tty` | where `join` reads its input from in step 10 (tests) |
| `RELATE_NO_BROWSER` | unset | `1`: step 10 does not open the app (tests) |

`bash install.sh --update [--dry]` is for the app's updater, which has already put the kit folder at a release: it runs five steps (uv, Python and `./setup`, Node, the build, the copy) with no download of the project and no terminal, and ends with one line `UPDATE DONE <ref> <app path>` (`docs/releases.md`).

Tests: `.venv/bin/python -m pytest -m quick tests/test_install_sh.py tests/test_release.py`. They run in a temporary `HOME` and download nothing.
