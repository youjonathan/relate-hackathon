# The desktop app: install guide

This installs the Relate desktop app on a Mac. It is optional: the browser way in the README ("Setup and run", then `./start`) does everything the app does today. The app is built on your own Mac from this project's files, so macOS shows no "unidentified developer" warning.

You need: a Mac (macOS 13 or newer; it was run on macOS 26.6.2 only), an internet connection, and about 2 GB of free space. You do not need to know how to code. No password is asked.

## Install, step by step

1. **Open Terminal.** Press the Command key and the space bar together, type `Terminal`, and press Return. A window with a line of text and a blinking cursor opens. This is where you type; it is safe.
2. **Paste this one line and press Return:**

   ```
   curl -fsSL https://raw.githubusercontent.com/youjonathan/relate-hackathon/main/install.sh | bash
   ```

   (To paste: Command and V together. This line only works once the project's page on GitHub is public; until then, whoever sent you this guide gives you the project's folder, and you type `bash ` and drag the folder's `install.sh` into the Terminal window instead.)
3. **Watch the lines scroll by.** The script prints "Step 1 of 9" and so on, each with a plain sentence of what it is doing and how many seconds have passed. You do not type anything.
4. **A window from macOS may appear, only if your Mac does not have git yet** (git is a tool that downloads the project's files). It says it needs the command line developer tools. Click **Install**, then **Agree**, and wait: it takes several minutes. The Terminal window waits for it (up to 30 minutes) and carries on by itself. Most Macs that have been used for anything else already have it, and then no window appears.
5. **Wait.** The slow parts are the downloads and the build. Nothing needs a click. If the Terminal window looks stuck for a minute or two during "Building the app", it is working.
6. **Read the last lines.** They say "The app is at ..." with the place. If a line starts with "Stopped:", it says what went wrong and what to do (usually: check the internet and paste the same line again).
7. **Open the app.** Open the Applications folder (in Finder: Go, then Applications; or press Command and space and type the app's name). The app is named after the project (today `relate-hackathon`). Double-click it. macOS shows no warning, because the app was made on this Mac and not downloaded.

If the Applications folder is not writable for your user (a Mac set up as a "standard" user), the app goes into a folder called Applications inside your home folder instead, and the last line says where.

### How long it takes

This is an estimate, not a measurement of the whole install. On a Mac that already has git and a fast connection, count 5 to 10 minutes: about half a minute for the first six steps (measured: 34 seconds for steps 1 to 6 with a fast connection, on one Mac), and the rest for downloading the app's building blocks and building it. If the developer tools window appears, add 5 to 15 minutes. A slow connection adds more.

### Prompts you may see

- The macOS developer tools window (step 4): only if git is missing. Click Install, then Agree.
- No password prompt. The script never uses `sudo` and writes nothing outside your home folder (and Applications, when that is writable).
- Nothing else appeared in the steps I ran (steps 1 to 6, on one Mac). Steps 7 and 8 (building and copying the app) have not yet been run end to end together with this script; this guide will be corrected after they have.

## After installing

Today the desktop app shows the team's page for a project where `./start` has run on this Mac; `./start` still opens the same page in your browser, and that keeps working. Signing in with GitHub inside the app is not there yet; it comes in a later piece. The app's own how-to, for people who code, is `desktop/README.md`.

## Update

Paste the same line again. It updates the project in `~/Relate`, rebuilds the app and replaces the old one; nothing else changes. Quit the app first if it is open. If you changed files in `~/Relate` yourself, the script stops and says so rather than overwrite them.

## Remove

1. Quit the app, then drag it from Applications to the Trash.
2. Drag the folder `Relate` in your home folder to the Trash. That removes the project, its Python packages and the Node.js copy the script downloaded.
3. Your team's data is kept outside both (under `~/.local/share/relate-hackathon`, made by `./start`), so removing the app does not touch it.

The script also put a small tool called `uv` (it fetches Python) in `~/.local/bin`, with its files in `~/.local/share/uv`, `~/.cache/uv` and `~/.config/uv`. They are harmless, other programs may use them, and you can leave them.

## For people who code: what `install.sh` does

Run it with `curl ... | bash` or from a clone with `bash install.sh [--dry] [--stop-after N]`. `--dry` prints every step and does nothing. `--stop-after N` stops after step N (for trying the first steps without the build). It never uses `sudo`.

1. Checks this is macOS 13 or newer on arm64 or x86_64.
2. git: if `xcode-select -p` or `git --version` fails, runs `xcode-select --install` and checks every 10 seconds, for up to 30 minutes.
3. The project: clones into `RELATE_DIR` if absent. If present and its `origin` is `RELATE_REPO_URL`, fetches and fast-forwards to `RELATE_REF`, refusing if tracked files have local changes (untracked files such as build output do not count). If present and not this repo, stops.
4. uv: if none is on the PATH or in `~/.local/bin`, installs Astral's with its official installer (`UV_NO_MODIFY_PATH=1`, so your shell files are left alone).
5. `uv python install 3.12`, then `./setup` in `RELATE_DIR`. `./setup` uses `--no-python-downloads`, and finds uv's own Python 3.12 because uv looks in its own folder first.
6. Node: uses `node` on the PATH if it is 20 or newer (with `npm`). Otherwise downloads the pinned Node.js release (v24.23.0, the 24 LTS line) for this Mac from nodejs.org, checks it against that release's `SHASUMS256.txt`, and unpacks it into `RELATE_DIR/.tools/node/`, for the build only. A mismatch deletes the download and leaves nothing unpacked.
7. Build: `npm --prefix desktop ci`, then `npm --prefix desktop run build`, expecting exactly one `*.app` in `desktop/out/`. It deletes the old `desktop/out/` first. If the checked-out version has no `desktop/`, it stops.
8. Copies the app into `RELATE_APPS_DIR` with `ditto` (to a temporary name, then renames it). An app of the same name is replaced only if its bundle id (`local.<name>.desktop`) is the built app's; otherwise it stops.
9. Prints where the app is and the total time.

It writes only in `RELATE_DIR`, `RELATE_APPS_DIR`, `~/.local/bin` (uv, and the `python3.12` link `uv python install` makes there), and uv's own folders (`~/.local/share/uv`, `~/.cache/uv`, `~/.config/uv`).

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
