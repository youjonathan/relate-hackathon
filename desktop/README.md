# The desktop app

An Electron window around the repo's page server (`gatekeeper.pageserver`). Each person builds it on their own Mac from the repo; nothing is downloaded as a finished app, so macOS shows no warning (an app built on the Mac is not quarantined) and no paid Apple signing is needed. This piece is the window, the server and the build. GitHub sign-in and one-click confirm come in a later piece (the marked place is `preload.js`).

## Build
From the repo's root, with only Node 20+ and npm on the PATH (nothing global):
```
npm --prefix desktop ci
npm --prefix desktop run build
```
This leaves exactly one app in `desktop/out/`: `<PRODUCT_NAME>.app`, bundle id `local.<PRODUCT_NAME>.desktop`. `PRODUCT_NAME` is read at build time from `src/gatekeeper/name.py` (the name lives only there). The build also writes `Contents/Resources/build-info.json` into the app: `{name, version, repo, commit}`, where `repo` is this checkout's absolute path; the app uses it to find `.venv/bin/python` and `src/`. Build again after moving the repo. `./setup` must have been run in the repo first (the app needs `.venv` and `.tools/relate`).

Packaging is `@electron/packager` into an asar; Electron and the two build tools are pinned in `package.json`, locked in `package-lock.json`. Fuses (`@electron/fuses`): RunAsNode off, EnableNodeOptionsEnvironmentVariable off, EnableNodeCliInspectArguments off, OnlyLoadAppFromAsar on, EnableEmbeddedAsarIntegrityValidation on. The whole app is then ad-hoc signed with the hardened runtime (`entitlements.plist`: allow-jit, allow-unsigned-executable-memory, disable-library-validation; never get-task-allow) and `codesign --verify --deep --strict` runs at the end of the build.

## What it does
1. Quits at once, with a line on stderr, if the command line has `--remote-debugging-port`, `--remote-debugging-pipe`, `--inspect`, `--inspect-brk` or `--inspect-port`. One window per Mac (single-instance lock).
2. Asks Python for this Mac's team copies: `.venv/bin/python -m gatekeeper.desktop homes` (`src/gatekeeper/desktop.py`) lists each home `start` keeps under its home root that has a `start.json`. None: a bundled page says no copy exists and points to `docs/desktop.md`. Several: a bundled page to pick the project; the pick is remembered in `choice.json` (File menu: "Choose another team copy").
3. Starts `.venv/bin/python -u -m gatekeeper.pageserver COPY_DIR --port N --person PERSON --project PROJECT` (`--person` only when the copy has one), N the first free port from 8800, never 8770. Output goes to `pageserver.log` in the data folder. When `GET /api/copies` answers, the window loads `http://localhost:N/`.
4. Keeps the server's pid, port and copy in `server.json` in the data folder. On the next launch a leftover server is stopped by the repo's stop rule (the pid, and `ps -p PID -o command=` showing `gatekeeper.pageserver COPY_DIR --port N`); nothing else is stopped.
5. On quit (window closed, Cmd-Q) it sends SIGTERM to the server's pid and waits up to 5 seconds.
6. Window title `<PRODUCT_NAME> — <project folder name>`. It navigates only within `http://localhost:N`; other http and https links open in the default browser; new windows are denied.
7. The data folder is `~/Library/Application Support/<PRODUCT_NAME>-desktop`, computed from `os.homedir()`, so `HOME` set to a temporary folder keeps every write there (Electron's own default on macOS is replaced by `app.setPath` for userData, sessionData, logs, crashDumps and cache).
8. Hardening: `contextIsolation`, `sandbox`, no `nodeIntegration`; the page sees only `window.relateDesktop = { isDesktop: true, version }`; every permission request is refused.

Two page servers on one copy (the one `start` runs and this app's): each starts its own read-only Relate process on the copy's graph and writes nothing, and `start`'s server already runs beside the copy's gatekeeper, so by the code they can run side by side. This was not run live with both at once.

## Check it without a person
`RELATE_DESKTOP_SELFTEST=/abs/path.png` makes the app, after its page loads, save a picture of its window there, print `selftest port=N pid=P` and quit (stopping the server). Run it with `HOME` set to a temporary folder holding a home (`start.json` plus `copy/`):
```
HOME=/tmp/h RELATE_DESKTOP_SELFTEST=/tmp/h/shot.png desktop/out/<name>.app/Contents/MacOS/<name>
```

## Tests
`npm --prefix desktop test` (or `node --test desktop/test/*.test.js`; no Electron needed) covers port choice, the stop rule, the refused switches, the navigation rule and home choice. `tests/test_desktop.py` covers `gatekeeper.desktop homes` and runs those node tests.
