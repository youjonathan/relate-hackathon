# The desktop app: install guide

This installs the Relate desktop app on a Mac. It is optional: the browser way in the README ("Setup and run", then `./start`) does everything the app does today. The app is built on your own Mac from this project's files, so macOS shows no "unidentified developer" warning.

You need: a Mac (macOS 13 or newer, and macOS 13.5 or newer if the Mac has no Node.js 22.12 or newer of its own, because the Node.js the script downloads needs it; it was run on macOS 26.6.2 only), an internet connection, and about 2 GB of free space. You do not need to know how to code. No password is asked.

## Install, step by step

1. **Open Terminal.** Press the Command key and the space bar together, type `Terminal`, and press Return. A window with a line of text and a blinking cursor opens. This is where you type; it is safe.
2. **Paste this one line and press Return:**

   ```
   curl -fsSL https://raw.githubusercontent.com/youjonathan/relate-hackathon/main/install.sh | bash
   ```

   (To paste: Command and V together. This line only works once the project's page on GitHub is public. Until then, whoever sent you this guide gives you the project's folder: in Terminal type `bash ` (with a space after it), drag the folder's `install.sh` file into the Terminal window, and press Return. The script then uses that folder as it is, so nothing is downloaded from GitHub and no GitHub password is asked.)
3. **Watch the lines scroll by.** The script prints "Step 1 of 9" and so on, each with a plain sentence of what it is doing and how many seconds have passed. You do not type anything. In steps 3 to 8 no window and no password appears.
4. **A window from macOS may appear, only if your Mac does not have git yet** (git is a tool that downloads the project's files). It says it needs the command line developer tools. Click **Install**, then **Agree**, and wait: it takes several minutes. The Terminal window waits for it (up to 30 minutes) and carries on by itself. Most Macs that have been used for anything else already have it, and then no window appears.
5. **Wait.** The slow parts are the downloads and the build. Nothing needs a click. If the Terminal window looks stuck for a minute or two during "Building the app", it is working.
6. **Read the last lines.** They say "The app is at ..." with the place. If a line starts with "Stopped:", it says what went wrong and what to do (usually: check the internet and paste the same line again).
7. **Open the app.** Open the Applications folder (in Finder: Go, then Applications; or press Command and space and type the app's name). The app is named after the project (today `relate-hackathon`). Double-click it. macOS shows no warning, because the app was made on this Mac and not downloaded.

If the Applications folder is not writable for your user (a Mac set up as a "standard" user), the app goes into a folder called Applications inside your home folder instead, and the last line says where.

### How long it takes

Measured on one Mac with a fast connection and git already there, on a fresh home folder: 36 seconds in all (the project 1 s, uv 2 s, Python and `./setup` 10 s, Node.js 5 s, the building blocks and the build 18 s, the copy under 1 s). Run a second time it took 13 seconds and replaced the app. If the developer tools window (step 4) appears, add several minutes (an estimate, not measured). A slow connection adds more.

### Prompts you may see

- The macOS developer tools window (step 4): only if git is missing. Click Install, then Agree.
- No password prompt. The script never uses `sudo` and writes nothing outside the places listed under "Remove" below.
- No window and no password appears in steps 3 to 8 (the project, uv, Python, Node.js, the build, the copy).

## After installing

Opened from the Dock, the app's Talk and Notes assistant use your own Claude Code on this Mac: it must be installed and signed in once (open Terminal, run `claude`, sign in). The app starts its page server with `--claude-code`, and each answer is one `claude -p` run of your Claude Code, on your own login. The app reads and stores no login or key.

The app is where you confirm changes. Three things happen once, in this order: you sign in to the app with GitHub, the project is started or joined in Terminal, and the owner checks your key with you. Terminal is the window where you type commands; the lines below are pasted into it, never typed by hand.

### 1. Sign in to the app with GitHub, once

1. Open the app (the Applications folder, as in step 7 above). The first time on this Mac it says "Sign in with GitHub" and shows a code of 8 characters.
2. Click the button to open GitHub's page (github.com/login/device), type the 8 characters there, and click Authorize. GitHub asks this once, to let the app add a signing key to your account.
3. The app makes a key that only this app can use, adds it to your GitHub account (it shows up there as a signing key whose name starts with `Relate`), and keeps the private half locked on this Mac. It then says "Signed in as @LOGIN" and shows the key's fingerprint: four groups of four letters and digits, such as `1a2b 3c4d 5e6f 7a8b`. LOGIN is your GitHub user name (the name in the address of your GitHub page, for example `jonathan-gh`). Leave the app open.

When the project's switch `github_keep` is on, step 2 asks for more: GitHub's documentation describes the permission the app asks for (`repo`) as "full access to public and private repositories", which means the app can read and change every repository your GitHub account can reach. It cannot be limited to one. The app keeps that permission in your Mac's login Keychain (the same place the `gh` command keeps its own), so you sign in once for this Mac, not once per project. Reopening the app, or joining a second project, needs no new sign-in. If your team's GitHub organisation limits apps, an owner of the organisation may have to approve All-Nighter first. Any program running as you on this Mac can read the kept permission, so keep your Mac's password to yourself and sign out (see Remove) before you give the Mac to anyone else.

GitHub sign-in in the app works only once the project's OAuth app client id is in `desktop/github-oauth.json` (a short file in the Relate folder, `~/Relate`, empty until the repo's owner has done the one-time setup at the end of this page). Until then the app says it is not set up, and the browser page that `./start` opens, with passkeys (the fingerprint or the Mac's lock sign-in), works as before: run `./start` without `--github` and sign in the browser. A passkey is tied to that page's address, so it cannot be used inside the app.

### 2. Start or join the project

`start` and `join` run inside your own project's folder (the folder your AI helpers work in), by the path of the script in `~/Relate`. First get Terminal into that folder: type `cd ` (with a space after it), drag your project folder from Finder onto the Terminal window (it types the folder's path), and press Return. Do this within 30 minutes of signing in above: the owner's tool only looks at keys made in the last 30 minutes.

- **The owner of the project** (the person who started it) pastes this, with their own GitHub user name in place of `LOGIN`, and presses Return:

  ```
  ~/Relate/start --github LOGIN
  ```

  It keeps the team's page and its helper program running in the background (the app shows the page). It asks for a new passphrase twice (a password only for this team; keep it somewhere safe), then shows your key's fingerprint and asks whether it is the same as the one in your app. Compare them on your own screen, and type `yes`.
- **A teammate on their own Mac** does the same `cd ` and drag into their own copy of the project's folder, then pastes `~/Relate/join CODE --github LOGIN --person NAME` (your own Relate folder). `CODE` comes from the `join` line the owner sent (the path in front of it is the owner's own and does not exist on your Mac; paste the code exactly as sent), `LOGIN` is your GitHub user name and `NAME` is a short name for yourself (letters and digits, the one your team knows you by, such as `jonathan`). The owner sends the code to you directly, in a message or by voice, and nobody else's.

(If you installed from a folder you were given instead of `~/Relate`, type that folder's path in place of `~/Relate`.)

### 3. The owner checks your key with you

When a teammate joins, the owner's Terminal reads the teammate's new key from GitHub and shows its fingerprint. The owner and the teammate compare it: the owner reads it out, and the teammate checks that it is the one their app shows. **This is done by voice, by video call or in person, never by a text message or an email**: a helper working on a computer could send a message of its own. If the two match, the owner types `yes`. If they do not match, the owner types `no` and nothing is admitted. When the owner says you are in, press "Check again" in your app (until then it says "You are signed in, but not admitted yet" and shows what the owner has to do).

### 4. Confirming a change

From then on, a change you make in the app's page (a new change, a new part, a demo step) is confirmed with one click. The app opens its own small window named "Confirm", which lists every field of the change in plain lines and then the exact text that will be signed. Scroll to the end; the Confirm button turns on after you have scrolled down and a second has passed. Click Confirm to sign, or Cancel (or press Escape) to sign nothing. After a Cancel, the app refuses to confirm anything for 5 seconds. Reading the window is the check: if it shows something you did not mean, press Cancel.

Every other copy of the team checks your signature on its own, without going to GitHub. The app's own how-to, for people who code, is `desktop/README.md`; the checks behind GitHub signing are in `docs/github-signin.md`.

## Setting up GitHub sign-in, once (the repo's owner only)

This is done one time, by the person who owns the project's repository on GitHub, so that the app can ask GitHub for the sign-in code. Nobody else can do it, and nothing here is secret: the Client ID you copy is public.

1. On github.com, click your picture at the top right, then **Settings**, then (at the bottom of the left list) **Developer settings**, then **OAuth Apps**, then **New OAuth App**.
2. Fill in: **Application name** (for example the project's name), **Homepage URL** (the project's GitHub address), and **Authorization callback URL**: `http://127.0.0.1/` (the app's sign-in does not use it, but GitHub wants one).
3. Tick **Enable Device Flow**.
4. Click **Register application**. GitHub shows the app's page with a **Client ID** (a short line of letters and digits). Copy it. Do **not** click "Generate a new client secret": the app has no secret and needs none.
5. In the project's folder in the Relate folder (`~/Relate`), open `desktop/github-oauth.json` in any text editor. It holds `{"client_id": ""}`. Paste the Client ID between the empty quotes, save, then commit and push the change as you do any other change to the project.
6. Everyone who uses the app pastes the install line from the top of this page again. That updates `~/Relate` and rebuilds the app with the Client ID in it. Quit the app first if it is open.

If the app later says GitHub does not know its client id, or that sign-in is switched off, step 2 or 3 was missed: fix it on the OAuth app's page on GitHub (no rebuild is needed for step 3).

## Update

Paste the same line again. It updates the project in `~/Relate`, rebuilds the app and replaces the old one; nothing else changes. Quit the app first if it is open. If you changed files in `~/Relate` yourself, the script stops and says so rather than overwrite them. If you installed from a folder you were given, update that folder yourself (`git pull` in it), then run `bash install.sh` from it again.

## Remove

If the switch `github_keep` is on, first choose File, then "Sign out of GitHub…" in the app: it removes the kept permission and the app's signing key from this Mac. It does not take the permission back on GitHub; do that under GitHub's Settings, then Applications, and revoke All-Nighter there (GitHub's page says revoking an app deletes the SSH keys the application generated; it does not say what happens to the signing key the app added, so look under Settings, then SSH and GPG keys, and remove the key whose name starts with `Relate` yourself if it is still there).

1. Quit the app, then drag it from Applications to the Trash.
2. Drag the folder `Relate` in your home folder to the Trash (or the folder you installed from). That removes the project, its Python packages, the Node.js copy the script downloaded, and the build's caches (npm, Electron and uv's, all under its `.tools` folder).
3. Your team's data is kept outside both (under `~/.local/share/relate-hackathon`, made by `./start`), so removing the app does not touch it.
4. The script also put a few things outside the project and outside Applications. To remove exactly those, paste this in Terminal:

   ```
   rm -f ~/.local/bin/uv ~/.local/bin/uvx ~/.local/bin/python3.12
   rm -rf ~/.local/share/uv/python ~/.config/uv/uv-receipt.json
   ```

   Do this only if the script installed uv for you (the step 4 line said "Installing uv"). If it said "uv is already there", uv was yours and these lines would remove things that are not the script's; skip this step. Nothing of Electron or the npm cache is outside the project folder.

## For people who code: what `install.sh` does

It refuses, with one line, a folder that is a git worktree or whose `.venv` or `.tools` is a link. Run it with `curl ... | bash` or from a clone with `bash install.sh [--dry] [--stop-after N]`. Run as a file from inside a git checkout of this project with `RELATE_DIR` not set, it uses that checkout as `RELATE_DIR`: step 3 downloads nothing, fetches nothing and moves nothing (so a private repository asks no password), and a checkout with local changes is built as it is, with a line saying so. `--dry` prints every step and does nothing. `--stop-after N` stops after step N (for trying the first steps without the build). It never uses `sudo`.

1. Checks this is macOS 13 or newer on arm64 or x86_64; on macOS 13.0 to 13.4 with no Node 22.12 or newer on the PATH it stops, because Node 24 needs macOS 13.5.
2. git: if `xcode-select -p` or `git --version` fails, runs `xcode-select --install` and checks every 10 seconds, for up to 30 minutes.
3. The project: in a local checkout (above) uses it as it is. Otherwise clones into `RELATE_DIR` if absent. If present and its `origin` is `RELATE_REPO_URL`, fetches and fast-forwards to `RELATE_REF`, refusing if tracked files have local changes (untracked files such as build output do not count). If present and not this repo, stops.
4. uv: if none is on the PATH or in `~/.local/bin`, installs Astral's with its official installer (`UV_NO_MODIFY_PATH=1`, so your shell files are left alone).
5. `uv python install 3.12` (uv's output goes to `RELATE_DIR/.tools/uv.log`, named if it fails), then `./setup` in `RELATE_DIR`. `./setup` uses `--no-python-downloads`, and finds uv's own Python 3.12 because uv looks in its own folder first.
6. Node: uses `node` on the PATH if it is 22.12 or newer (with `npm`; Electron 45 and its packager need `node >= 22.12.0`). Otherwise downloads the pinned Node.js release (v24.23.0, the 24 LTS line) for this Mac from nodejs.org, checks it against that release's `SHASUMS256.txt`, and unpacks it into `RELATE_DIR/.tools/node/`, for the build only. A mismatch deletes the download and leaves nothing unpacked.
7. Build, with `npm_config_cache` and `electron_config_cache` set to folders under `RELATE_DIR/.tools/` (and `UV_CACHE_DIR` to `RELATE_DIR/.tools/uv-cache` for steps 4 and 5): `npm --prefix desktop ci`, then `npm --prefix desktop run build`, expecting exactly one `*.app` in `desktop/out/`. It deletes the old `desktop/out/` first. If the checked-out version has no `desktop/`, it stops.
8. Copies the app into `RELATE_APPS_DIR` with `ditto` (to a temporary name, then renames it). An app of the same name is replaced only if its bundle id (`local.<name>.desktop`) is the built app's; otherwise it stops.
9. Prints where the app is and the total time.

It writes only in `RELATE_DIR` (including `.tools/` with Node, the npm, Electron and uv caches and `uv.log`), `RELATE_APPS_DIR`, `~/.local/bin` (uv, and the `python3.12` link `uv python install` makes there), and uv's own folders (`~/.local/share/uv/python`, `~/.config/uv/uv-receipt.json`). The build's npm, Electron and uv caches are in `RELATE_DIR/.tools/`; nothing of Electron is outside.

| Variable | Default | Meaning |
| --- | --- | --- |
| `RELATE_REPO_URL` | `https://github.com/youjonathan/relate-hackathon.git` | where the project comes from |
| `RELATE_REF` | `main` | branch, tag or commit to build |
| `RELATE_DIR` | `$HOME/Relate` | where the project goes |
| `RELATE_APPS_DIR` | `/Applications` if writable, else `$HOME/Applications` | where the app goes |
| `RELATE_NODE_DIST` | `https://nodejs.org/dist` | where Node's releases are read from (tests) |
| `RELATE_NODE_VERSION` | `v24.23.0` | the Node release to download (tests) |
| `RELATE_CLT_POLL` | `10` | seconds between looks for git (tests) |

Tests: `.venv/bin/python -m pytest -m quick tests/test_install_sh.py`. They run in a temporary `HOME` and download nothing.
