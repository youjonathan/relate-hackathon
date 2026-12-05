# The desktop app

An Electron window around the repo's page server (`gatekeeper.pageserver`). Each person builds it on their own Mac from the repo; nothing is downloaded as a finished app, so macOS shows no warning (an app built on the Mac is not quarantined) and no paid Apple signing is needed. This piece is the window, the server and the build. GitHub sign-in and one-click confirm come in a later piece (the marked place is `preload.js`).

## Build
The minimum is Node 22.12: every build package (`electron`, `@electron/packager`, `@electron/fuses`) lists `>= 22.12.0` in its `engines`, and `package.json` says the same. `build.js` checks `process.version` first and stops with one line naming the minimum; it loads the build packages with `import()` because `@electron/fuses` is an ES module.

From the repo's root, with only Node 22.12 or newer and npm on the PATH (nothing global):
```
npm --prefix desktop ci
npm --prefix desktop run build
```
This leaves exactly one app in `desktop/out/`: `<PRODUCT_NAME>.app`, bundle id `local.<PRODUCT_NAME>.desktop`. `PRODUCT_NAME` is read at build time from `src/gatekeeper/name.py` (the name lives only there). The build also writes `Contents/Resources/build-info.json` into the app: `{name, version, repo, commit}`, where `repo` is this checkout's absolute path; the app uses it to find `.venv/bin/python` and `src/`. Build again after moving the repo. `./setup` must have been run in the repo first (the app needs `.venv` and `.tools/relate`).

Packaging is `@electron/packager` into an asar; Electron and the two build tools are pinned in `package.json`, locked in `package-lock.json`. Fuses (`@electron/fuses`): RunAsNode off, EnableNodeOptionsEnvironmentVariable off, EnableNodeCliInspectArguments off, OnlyLoadAppFromAsar on, EnableEmbeddedAsarIntegrityValidation on. The whole app is then ad-hoc signed with the hardened runtime (`entitlements.plist`: allow-jit, allow-unsigned-executable-memory, disable-library-validation; never get-task-allow) and `codesign --verify --deep --strict` runs at the end of the build.

## What it does
1. Quits at once, with a line on stderr, if the command line has any argument after the program itself other than macOS's own `-psn_...` (Chromium on macOS reads single-dash switches such as `-remote-debugging-port=9222` too). An unpackaged `electron <app path>` run skips its leading app path. One window per Mac (single-instance lock).
2. Asks Python for this Mac's team copies: `.venv/bin/python -m gatekeeper.desktop homes` (`src/gatekeeper/desktop.py`) lists each home `start` keeps under its home root that has a `start.json`. A home is listed when it holds `start.json` (`"kind": "start"`, the owner's) or, without one, a `join.json` whose role is `joiner` (`"kind": "join"`, a teammate who ran `join`; no person, so the page server starts without `--person`). None of either: a bundled page says no copy exists, names both ways (the owner runs `./start`, a teammate runs the `join` line the owner sends) and points to `docs/desktop.md`. Several: a bundled page to pick the project; the pick is remembered in `choice.json` (File menu: "Choose another team copy").
3. Starts `.venv/bin/python -u -m gatekeeper.pageserver COPY_DIR --port N --person PERSON --project PROJECT` (`--person` only when the copy has one), N the first free port from 8800, never 8770. Output goes to `pageserver.log` in the data folder. When `GET /api/copies` answers, the window loads `http://localhost:N/`.
4. Keeps the server's pid, port and copy in `server.json` in the data folder. On the next launch a leftover server is stopped by the repo's stop rule (the pid, and `ps -p PID -o command=` showing `gatekeeper.pageserver COPY_DIR --port N`); nothing else is stopped.
5. On quit (window closed, Cmd-Q) it sends SIGTERM to the server's pid and waits up to 5 seconds.
6. The window is sized from the screen's work area to the page's 16:10 shape (minimum 720 x 450 content). The page (`look.css`) is fixed at 1440 x 900 with no scrolling, so the app sets the zoom factor to `min(contentWidth/1440, contentHeight/900)` on load and on every resize and the whole page is always visible. Window title `<PRODUCT_NAME> — <project folder name>`. It navigates only within `http://localhost:N`; other http and https links open in the default browser; new windows are denied.
7. The data folder is `~/Library/Application Support/<PRODUCT_NAME>-desktop`, computed from `os.homedir()`, so `HOME` set to a temporary folder keeps every write there (Electron's own default on macOS is replaced by `app.setPath` for userData, sessionData, logs, crashDumps and cache).
8. Hardening: `contextIsolation`, `sandbox`, no `nodeIntegration`; the page sees only `window.relateDesktop = { isDesktop: true, version }`; every permission request is refused.

Two page servers on one copy (the one `start` runs and this app's): each starts its own read-only Relate process on the copy's graph and writes nothing, and `start`'s server already runs beside the copy's gatekeeper, so by the code they can run side by side. This was not run live with both at once.

## Signing in does not work in the app yet
A person's passkey is tied to the page address `start` serves (port 8770 by default). The app's own page server runs on another port (8800 up), so signing a change in the app's window cannot work yet. GitHub sign-in, a later piece, replaces the passkey step. Until then, sign in the page `start` opens in the browser. The page itself is unchanged.

## Check it without a person
`RELATE_DESKTOP_SELFTEST=/abs/path.png` makes the app, after its page loads, save a picture of its window there, print `selftest port=N pid=P` on stdout and `selftest window isVisible() = false, ...` on stderr, and quit (stopping the server). The self-test is hidden: the app becomes an accessory app with no dock icon, the window is made with `show: false` and offscreen rendering (so the picture still paints) and never shown or focused. `RELATE_DESKTOP_SELFTEST_SIZE=WxH` sets the window's content size for the run. Run it with `HOME` and `CFFIXED_USER_HOME` both set to a temporary folder holding a home (`start.json` plus `copy/`); without `CFFIXED_USER_HOME` macOS writes the app's preferences to the real home:
```
HOME=/tmp/h CFFIXED_USER_HOME=/tmp/h RELATE_DESKTOP_SELFTEST=/tmp/h/shot.png desktop/out/<name>.app/Contents/MacOS/<name>
```

## Tests
`npm --prefix desktop test` (or `node --test desktop/test/*.test.js`; no Electron needed) covers port choice, the stop rule, the refused arguments, the window size and zoom, the navigation rule and home choice. `tests/test_desktop.py` covers `gatekeeper.desktop homes` and runs those node tests.
