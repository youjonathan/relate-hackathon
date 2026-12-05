# The desktop app

An Electron window around the repo's page server (`gatekeeper.pageserver`). Each person builds it on their own Mac from the repo; nothing is downloaded as a finished app, so macOS shows no warning (an app built on the Mac is not quarantined) and no paid Apple signing is needed. It also signs the person in with GitHub once per Mac and turns each change into one click on Confirm.

## Build
The minimum is Node 22.12: every build package (`electron`, `@electron/packager`, `@electron/fuses`) lists `>= 22.12.0` in its `engines`, and `package.json` says the same. `build.js` checks `process.version` first and stops with one line naming the minimum; it loads the build packages with `import()` because `@electron/fuses` is an ES module.

From the repo's root, with only Node 22.12 or newer and npm on the PATH (nothing global):
```
npm --prefix desktop ci
npm --prefix desktop run build
```
A plain `npm --prefix desktop run build` without `electron_config_cache` set downloads Electron into `~/Library/Caches/electron` (and that folder is left behind). Set `electron_config_cache` to a temporary folder to keep it out of the home folder; both the install step and the packager follow it.
This leaves exactly one app in `desktop/out/`: `<PRODUCT_NAME>.app`, bundle id `local.<PRODUCT_NAME>.desktop`. `PRODUCT_NAME` is read at build time from `src/gatekeeper/name.py` (the name lives only there). The build also writes `Contents/Resources/build-info.json` into the app: `{name, version, repo, commit}`, where `repo` is this checkout's absolute path; the app uses it to find `.venv/bin/python` and `src/`. Build again after moving the repo. `./setup` must have been run in the repo first (the app needs `.venv` and `.tools/relate`).

Packaging is `@electron/packager` into an asar; Electron and the two build tools are pinned in `package.json`, locked in `package-lock.json`. Fuses (`@electron/fuses`): RunAsNode off, EnableNodeOptionsEnvironmentVariable off, EnableNodeCliInspectArguments off, OnlyLoadAppFromAsar on, EnableEmbeddedAsarIntegrityValidation on. The whole app is then ad-hoc signed with the hardened runtime (`entitlements.plist`: allow-jit, allow-unsigned-executable-memory, disable-library-validation; never get-task-allow) and `codesign --verify --deep --strict` runs at the end of the build.

## What it does
1. Quits at once, with a line on stderr, if the command line has any argument after the program itself other than macOS's own `-psn_...` (Chromium on macOS reads single-dash switches such as `-remote-debugging-port=9222` too). An unpackaged `electron <app path>` run skips its leading app path. One window per Mac (single-instance lock).
2. Asks Python for this Mac's team copies: `.venv/bin/python -m gatekeeper.desktop homes` (`src/gatekeeper/desktop.py`) lists each home `start` keeps under its home root that has a `start.json`. A home is listed when it holds `start.json` (`"kind": "start"`, the owner's) or, without one, a `join.json` whose role is `joiner` (`"kind": "join"`, a teammate who ran `join`; no person, so the page server starts without `--person`). None of either: a bundled page says no copy exists, names both ways (the owner runs `./start`, a teammate runs the `join` line the owner sends) and points to `docs/desktop.md`. Several: a bundled page to pick the project; the pick is remembered in `choice.json` (File menu: "Choose another team copy").
3. Starts `.venv/bin/python -u -m gatekeeper.pageserver COPY_DIR --port N --person PERSON --project PROJECT` (`--person` only when the copy has one), N the first free port from 8800, never 8770. Output goes to `pageserver.log` in the data folder. When `GET /api/copies` answers, the window loads `http://localhost:N/`.
4. Keeps the server's pid, port and copy in `server.json` in the data folder. On the next launch a leftover server is stopped by the repo's stop rule (the pid, and `ps -p PID -o command=` showing `gatekeeper.pageserver COPY_DIR --port N`); nothing else is stopped.
5. A person's launch shows a bundled "Starting…" page (`pages/starting.html`) at once, then the team page when the server answers. The app's Info.plist says `LSUIElement`, so macOS never puts the app in the Dock at launch; `main.js` turns the Dock icon on for a person's launch (`setActivationPolicy('regular')`) and, after `show()`, calls `app.focus({ steal: true })`. The hidden self-test stays an accessory app.
6. On quit (window closed, Cmd-Q) it sends SIGTERM to the server's pid and waits up to 5 seconds.
7. At the start of quitting the window is hidden, then the server is stopped.
8. The window is sized from the screen's work area to the page's 16:10 shape (minimum 720 x 450 content). The page (`look.css`) is fixed at 1440 x 900 with no scrolling, so the app sets the zoom factor to `min(contentWidth/1440, contentHeight/900)` on load and on every resize and the whole page is always visible. Window title `<PRODUCT_NAME> — <project folder name>`. It navigates only within `http://localhost:N`; other http and https links open in the default browser; new windows are denied.
9. The data folder is `~/Library/Application Support/<PRODUCT_NAME>-desktop`, computed from `os.homedir()`, so `HOME` set to a temporary folder keeps every write there (Electron's own default on macOS is replaced by `app.setPath` for userData, sessionData, logs, crashDumps and cache).
10. Hardening: `contextIsolation`, `sandbox`, no `nodeIntegration`; every permission request is refused. The team's page sees only `window.relateDesktop` (below); the app's own bundled pages (`file:`) also get `window.relateSetup`, whose calls main checks again by the page's address.

Two page servers on one copy (the one `start` runs and this app's): each starts its own read-only Relate process on the copy's graph and writes nothing, and `start`'s server already runs beside the copy's gatekeeper, so by the code they can run side by side. This was not run live with both at once.

## Signing in with GitHub, once per Mac
Until a person is signed in on this Mac the window shows `pages/signin.html` (the sign-in page has "Continue without GitHub", which opens the team page as before, with signing by passkey impossible in the app). The steps, all in the main process with Node's own `fetch` (not Chromium networking), every request with `Accept: application/json` and a `User-Agent`:
1. `POST https://github.com/login/device/code` (`client_id`, `scope=write:ssh_signing_key`). The page shows the 8-character code large and a button that opens `https://github.com/login/device` in the default browser.
2. It polls `POST https://github.com/login/oauth/access_token` (`client_id`, `device_code`, the device-code grant) at GitHub's `interval`; `slow_down` adds 5 seconds; `expired_token` and `access_denied` start over with a plain line and a new code.
3. `GET https://api.github.com/user` (login, id); an Ed25519 key is made with Node's `crypto`; `POST /user/ssh_signing_keys` with the title `Relate <PRODUCT_NAME> <short host name> <UTC yyyy-mm-dd HH:MM>`.
4. The GitHub token is a local variable of that run: it is never written anywhere and is dropped when the key is registered.
5. The private key is saved only encrypted with Electron's `safeStorage` (`signing-key.enc` in the data folder); `github-identity.json` beside it holds login, id, public key, fingerprint and title. If `safeStorage.isEncryptionAvailable()` is false the page says so in one line and nothing is made or signed: a key is never kept in memory only. To sign in again as someone else, delete those two files (with the app closed).

The OAuth app's client id is public and lives in `github-oauth.json` (`{"client_id": ""}`). Empty, the sign-in page says GitHub sign-in is not set up in this copy yet and that the team's owner registers it once (`docs/desktop.md`). The app uses the device flow, so the OAuth app needs "Enable Device Flow" on.

### Which person
After sign-in the app runs `.venv/bin/python -m gatekeeper.desktop people COPY_DIR` (JSON of the copy's current person slips: `person`, `form`, `github`, `github_id`, `github_key`, `fingerprint`) and starts the page server with `--person` set to the person whose `github_key` is the app's own key. None: `pages/notadmitted.html` shows "Signed in as @LOGIN · your key FINGERPRINT" and what to ask the owner (`~/Relate/add-person NAME --github LOGIN` in the team's project folder, or the join line), with the rule that the owner reads the fingerprint to the person by voice, video or in person, never in a chat message. "Check again" asks again; "Open the team page as before" skips GitHub for this run.

### One-click confirm
The page calls `window.relateDesktop.confirm(draftId, shownText)`; main:
1. posts `/api/drafts/<id>/challenge` with `Origin: http://localhost:N` (the page server's own address) and refuses unless the statement equals `shownText`, the form is `github`, the statement's person is the app's person, and the server names the app's GitHub login and key fingerprint;
2. reads the copy's titles from `/api/graph` (best effort) and shows a modal native dialog on the window: buttons Cancel and Confirm, Cancel the default and the cancel button; the message names the person and the GitHub login and lists every field of the statement in labelled plain lines (ids as ids, with the copy's title beside them marked as the copy's name for it); the detail is the exact statement text;
3. on Confirm signs `b"relate-statement-v1\n" + statement_utf8` with Ed25519 (unpadded base64url) and posts `/api/drafts/<id>/sign` `{statement, github_sig}`; the promise resolves with the server's answer (`{ok: true, outcome: "accepted", ...}`) or `{ok: false, reason}`; it never rejects.

The preload exposes only this to the team's page (no function signs arbitrary bytes): `window.relateDesktop = { isDesktop, version, signedIn, login, fingerprint, state(), confirm(draftId, shownText) }`. `signedIn`, `login` and `fingerprint` are plain values read when the page loads (`signedIn` is true only when the app is signed in and admitted as the page server's person); `state()` returns a Promise of the same three, read now.

## Test overrides (unpackaged dev run only)
A packaged app ignores all of these; they work only when `app.isPackaged` is false (`electron desktop/`):
- `RELATE_GITHUB_BASE` replaces `https://github.com` and `RELATE_GITHUB_API` replaces `https://api.github.com`; each must be `http://127.0.0.1:PORT` (a stand-in on this Mac). `RELATE_GITHUB_CLIENT_ID` replaces the client id.
- `RELATE_DESKTOP_TEST_STORE=plain` keeps the key unencrypted in the data folder and gives Chromium a mock Keychain, so no test touches the login Keychain (a Keychain item or prompt would land in the real login keychain and could show a window).
- Unpackaged, the app takes its name and repo from `src/gatekeeper/name.py` and its own checkout instead of `build-info.json`.

## Check it without a person
`RELATE_DESKTOP_SELFTEST=/abs/path.png` makes the app, after its page loads, save a picture of its window there, print `selftest port=N pid=P` on stdout and `selftest window isVisible() = false, ...` on stderr, and quit (stopping the server). The self-test is hidden: the app becomes an accessory app with no dock icon, the window is made with `show: false` and offscreen rendering (so the picture still paints) and never shown or focused. `RELATE_DESKTOP_SELFTEST_SIZE=WxH` sets the window's content size for the run. Without `RELATE_DESKTOP_SELFTEST_UNTIL` the self-test skips GitHub sign-in (the app as it was); `RELATE_DESKTOP_SELFTEST_UNTIL=notadmitted.html` (or `signin.html`) keeps sign-in on and takes the picture 1.5 seconds after that bundled page loads. The page's "open GitHub" button only prints a line in a self-test; no browser opens. Run it with `HOME` and `CFFIXED_USER_HOME` both set to a temporary folder holding a home (`start.json` plus `copy/`); without `CFFIXED_USER_HOME` macOS writes the app's preferences to the real home:
```
HOME=/tmp/h CFFIXED_USER_HOME=/tmp/h RELATE_DESKTOP_SELFTEST=/tmp/h/shot.png desktop/out/<name>.app/Contents/MacOS/<name>
```

## Tests
`npm --prefix desktop test` (or `node --test desktop/test/*.test.js`; no Electron needed) covers port choice, the stop rule, the refused arguments, the window size and zoom, the navigation rule and home choice, the device flow against a stand-in GitHub, the OpenSSH key text, the fingerprint, the key store, the statement-to-dialog lines and the confirm flow against a stand-in page server. `tests/test_desktop.py` covers `gatekeeper.desktop homes` and `people`, checks that a key and signature made by the node code verify with `githubkeys`, and runs those node tests.
