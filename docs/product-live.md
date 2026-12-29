# The live frame

The contract the live frame works to. With the switch on, inside the Product screen's drawn frame (the product drawn, switch `product_drawn`, `docs/product-drawing.md`), the page shows the team's real running product when it can be run safely; otherwise the last picture or capture; otherwise the drawing. Three kinds run live: websites, command-line tools, and phone or desktop apps that have a web build.

## Names and words (exact)
- Switch: `product_live` in `src/gatekeeper/app/switches.json`, false. Needs `product_drawn` on too; with `product_drawn` off, `product_live` changes nothing.
- `shows` values: `live-website`, `live-cli`, `live-phone-web`, `live-desktop-web` (the product drawn reserves these), plus the existing `picture`, `drawn`, `plain`.
- The line under the frame (exact words):
  - "Live: website" / "Live: command-line tool" / "Live: phone app's web build" / "Live: desktop app's page"
  - when the page's code references a native bridge (`window.electron`, `window.__TAURI__`, `@capacitor/` plugins): "Live (web build): features that need the desktop app won't respond here"
  - "Picture from HH:MM, the product isn't running" (the last screenshot or capture, time in the page's own zone; the screen builds HH:MM from an ISO UTC `at`, as the product drawn does for pictures)
  - "Drawn from the plan" (the product drawn's line, unchanged)
- Buttons: "Run" (starts a product that runs the team's code: every command-line tool and every web product started by a command), "Show parts" (shows the part overlay again on a fresh measure), "Stop".

## Python modules (`src/gatekeeper/`)
`productlive.py` :
```
SWITCH = "product_live"
KINDS = ("website", "cli", "phone-web", "desktop-web")
SHOWS = {"website": "live-website", "cli": "live-cli", "phone-web": "live-phone-web", "desktop-web": "live-desktop-web"}
LINES = {"live-website": "Live: website", "live-cli": "Live: command-line tool",
         "live-phone-web": "Live: phone app's web build", "live-desktop-web": "Live: desktop app's page"}
NATIVE_LINE = "Live (web build): features that need the desktop app won't respond here"
FRAME_OF = {"website": "browser", "cli": "terminal", "phone-web": "phone", "desktop-web": "desktop"}
SIZES = {"phone": (393, 852), "android": (412, 915), "tablet": (820, 1180), "browser": (1280, 800),
         "desktop": (1200, 750), "windows": (1200, 750)}   # the live page's CSS size in each frame; the measure uses the same
IDLE_SECONDS = 600
OVERRIDE_FILE = ".all-nighter/product.toml"   # in the team's project: names the product's kind and command by hand

class LiveError(Exception): ...   # one plain line

@dataclass(frozen=True)
class Found:
    kind: str            # one of KINDS
    how: str             # "static" (serve a built folder; no team code runs on this laptop's side), "command" (a start command that serves the product), "tool" (a command-line tool)
    argv: tuple          # "command": the start command's argv (or ("/bin/sh", "-c", line) for a Procfile/Makefile line, which is the team's own file); "tool": the fixed program prefix, typed words are appended
    static_dir: str      # "static": the built folder, relative to the product folder; else ""
    build: tuple         # a build step to run once before serving (Flutter: ("flutter", "build", "web")), else ()
    subdir: str          # the product folder relative to the git top ("" when the project is the git top)
    source: str          # where it was found, e.g. 'package.json "bin" clip', 'pyproject [project.scripts] clip', 'dist/index.html (Expo web build)'
    name: str            # the tool's name for the prompt "$ <name> ", or the product's name
    native_bridge: bool
    missing: str         # "" or the plain reason it cannot run here, e.g. "the Flutter SDK isn't installed on this laptop", "Node isn't installed on this laptop", "its dependencies aren't installed in the project folder"

def find(project) -> Found | None          # reads files only, runs nothing
def clean_env(extra: dict | None = None) -> dict   # allow-list environment, like demotests.ENV_ALLOWED; never a key, token, GitHub permission or the owner key's location
def live_root() -> Path                    # ~/Library/Caches/relate-hackathon/live (macOS), $XDG_CACHE_HOME/relate-hackathon/live else ~/.cache/... ; RELATE_PRODUCT_LIVE_DIR overrides (tests only); made 0700
def state_dir(copy_dir) -> Path            # <copy>/live/ : this laptop only, never synced, never recorded

class LiveRunner:                           # one per page server
    def __init__(self, copy_dir, project): ...
    def found(self, fresh: bool = False) -> Found | None   # cached; looked again when the project's HEAD or a manifest file moves; `fresh=True` looks at once (Run and the terminal's ready step)
    def checkout(self) -> Path              # the throwaway worktree of main (made on demand, detached), returns worktree/subdir
    def start(self) -> dict                 # "static"/"command": serve on 127.0.0.1:<own port>; "tool": only prepares the checkout. Returns at once (state() with starting: True); a worker thread does the rest
    def stop(self, why: str = "") -> None  # returns at once: state() says not running from here on; the group is stopped on a worker
    def touch(self) -> None                 # the screen is open (heartbeat); 10 minutes without one stops it
    def state(self) -> dict                 # {"running": bool, "starting": bool, "url": "http://127.0.0.1:<port>/" | None, "error": str, "elsewhere": bool, "since": iso | None}
    def close(self) -> None                 # page server shutdown: stops everything it started
```
`liveterm.py` : `handle(handler, runner, token) -> None` takes over one WebSocket upgrade on `GET /api/product/live/term`.
`liveroutes.py` and `livemeasure.py` : `LiveRoutes(copy_dir, person, project, data, token)`, `match_get(path)`, `match_post(path)`, `routes.get(route, arg, query) -> (status, obj_or_bytes, content_type|None)`, `routes.post(route, arg, body) -> (status, obj)`, `routes.runner` (the LiveRunner), `routes.close()`.

## Routes (only with the switch on; off: GET 404, POST 405, the WebSocket path 404)
- `GET /api/product/live?version=<id>` ->
```
{"found": {"kind", "how", "source", "name", "frame", "native_bridge", "missing"} | null,
 "frame": one of the kit's frames, "size": {"w", "h"},
 "running": bool, "starting": bool, "url": text | null, "error": text, "elsewhere": bool,
 "needs_click": bool,                    # true for "command" and "tool" and for a "static" product with a build step; a "static" built folder starts when the screen opens
 "shows": "live-..." | "picture" | "drawn", "shows_line": text (built by the screen for a picture time),
 "token": text,                          # the page server's per-launch token, for the terminal socket
 "picture": {"url": "/api/product/live/picture.png", "at": iso, "width", "height"} | null,   # the last screenshot of the live page, this laptop only
 "capture": {"at": iso, "line": text, "output": text} | null,                                  # the last opening run of the tool, this laptop only
 "regions": [{"part", "x", "y", "w", "h", "by": "step" | "assistant"}],                     # fractions 0..1 of `size`
 "not_placed": [part ids],
 "measure": "none" | "measuring" | "done" | "failed"}
```
  `shows` is the live value only while running; when not running it is `picture` if there is a picture/capture, else `drawn` (and the screen draws the product drawn's drawing as before).
- `POST /api/product/live/run` `{}` -> state (starts it; for a tool, prepares the checkout); `POST /api/product/live/stop` `{}`; `POST /api/product/live/touch` `{}`; `POST /api/product/live/measure` `{"version"}` -> starts a fresh measure of the opening state. All POSTs: the page's own Origin (403), JSON body, a page with no `--person` answers 503, as the product drawn's drawing POSTs.
- `GET /api/product/live/picture.png` -> the last screenshot (404 when none). Headers `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`.
- `GET /api/product/live/term` with `Upgrade: websocket`: the terminal. Refused (403, no upgrade) unless Host and Origin are the page's own and the offered subprotocols are exactly `an-live` and `an-token.<token>`; the server answers with subprotocol `an-live`. One terminal at a time per page server.

## The terminal socket (text frames, JSON)
client -> server: `{"t": "run", "line": "<the typed arguments>"}`, `{"t": "in", "d": "<raw keys>"}` (only while a program runs), `{"t": "size", "cols": n, "rows": n}`, `{"t": "stop"}` (ends the running program)
server -> client: `{"t": "ready", "prompt": "$ <name> "}`, `{"t": "out", "d": "<output, colour codes kept>"}`, `{"t": "exit", "code": n}`, `{"t": "error", "line": "<one plain line>"}`, `{"t": "bye", "why": "idle" | "stopped" | "replaced"}`

## The safety rule
- Only the team's tool runs: each typed line is split as words (`shlex.split`; an unbalanced quote is an error line and nothing runs) and appended to the fixed `Found.argv`; the program starts directly, never through `sh -c`, `cmd /c` or PowerShell. Pipes, redirects, `;` and `&&` are text passed to the tool. Nothing on the page can change the program.
- It runs in a throwaway detached worktree of the project's main branch under `live_root()`, never the team's working folders. `node_modules` (or a `.venv`) found in the project folder is linked in, never installed.
- A person starts it with "Run" (static web builds, which run no team code on this laptop's side, show at once).
- The socket listens only on the page server (127.0.0.1) and needs the per-launch token and the page's own Origin.
- It stops after 10 minutes idle (no keys for the tool; no heartbeat for a web product) and when the person leaves the screen (socket closed / `stop`).
- Nothing typed or printed leaves the laptop: not recorded, not synced, not sent to a model, not printed in the page server's log. Only the opening capture is kept, in `<copy>/live/`, with secrets hidden by `demotests.clean_output`.
- The environment is an allow-list (`clean_env`): no Anthropic key, no GitHub permission, no owner key location, nothing of All-Nighter's.
- The live web page sits in `<iframe sandbox="allow-scripts allow-forms allow-same-origin">` at `http://127.0.0.1:<port>/` while the app is at `http://localhost:<page port>`: a different origin (host and port), so no cookies or storage are shared; no top navigation, no popups. All-Nighter injects nothing into the team's code.

## Choosing the product (find), in order
1. `.all-nighter/product.toml` in the project (`kind = "cli"|"website"|"phone-web"|"desktop-web"`, `run = ["argv", ...]` or `static = "folder"`): a person names the product by hand (the project's own file, reviewed like `demo-tests/tests.toml`; never a record).
2. Phone or desktop app with a web build: Expo/React Native (`dist/index.html` built by `expo export` -> static; else a `web` script or `react-native-web` dependency -> command `npx expo start --web --port $PORT` or the project's web script), Flutter (`web/` folder; `flutter` on PATH -> build `flutter build web`, static `build/web`; else missing), Electron (renderer dev server script or built renderer `index.html`), Tauri (`tauri.conf.json` `build.devUrl` dev command / `build.frontendDist` static), Ionic/Capacitor (`capacitor.config.*` `webDir` static, else its web script).
3. Website: package.json scripts `dev`, `start`, `preview`, `serve` (in that order: a fresh checkout has no build, so `next start` would fail) -> command with `PORT`, and `--port <port> --host 127.0.0.1 --strictPort` appended when the script runs Vite; `Procfile` `web:`; Makefile `serve`/`start`/`dev`; a plain `index.html` at the top or in `public/`, `dist/`, `build/`, `out/`, `site/` -> static.
4. Command-line tool: package.json `bin`, pyproject `[project.scripts]`, Makefile `run` target (no typed arguments: Enter runs `make run`), a single executable in `bin/`.
5. Nothing found: `None` (the screen shows the drawing).

## Finding the product and running it
`src/gatekeeper/productlive.py` holds `find` (which product the team's project is, read from files only) and `LiveRunner` (runs it in a throwaway checkout of the main branch, on this laptop only). The names and words are the contract under "Names and words (exact)" above; this section says how they are built.

### How the product is found

`find(project)` reads files and asks git read-only questions (whether a built folder is on main); it runs no team code. A built folder (every `static` find without a build step) counts only when its `index.html` is committed on main. `project` may be a subfolder of a git repo; `Found.subdir` is its path from the git top. The first rule that matches wins:

1. **The override file** `.all-nighter/product.toml` in the project, written by hand and reviewed like `demo-tests/tests.toml`: `kind = "website" | "phone-web" | "desktop-web" | "cli"` and either `run = ["argv", "words"]` (a command; for `cli` a tool whose typed words are appended) or `static = "folder"` (a built folder inside the project; not for `cli`). A file that is not valid, names no known kind, or has neither `run` nor a folder inside the project is skipped and the next rule runs.
2. **A phone or desktop app with a web build** (kind `phone-web` or `desktop-web`), each in this order:
   - Expo / React Native: `dist/index.html` (an Expo app) is served as static; else a `web` script runs (`npm run web`); else Expo with `react-native-web` runs `npx expo start --web`.
   - Flutter (`pubspec.yaml` with flutter and a `web/` folder): with `flutter` on PATH, build `flutter build web` then serve `build/web`; without it, a finished `build/web/index.html` is served; otherwise `missing` says the Flutter SDK isn't installed.
   - Electron: a built renderer `index.html` (`dist/renderer`, `dist`, `build/renderer`, `build`, `out/renderer`, `out`, `renderer/dist`, `renderer/build`, `src/renderer`) is served as static (no code runs); else a renderer script (`dev:renderer`, `start:renderer`, `renderer`, `dev:web`, `web`, `dev`, `serve`) that does not itself start `electron`.
   - Tauri: `tauri.conf.json` (or `src-tauri/`) `build.frontendDist` (or `distDir`) folder with an `index.html` is static; else `build.beforeDevCommand` runs as `("/bin/sh", "-c", line)` (the team's own file).
   - Ionic / Capacitor: `capacitor.config.*` `webDir` with an `index.html` is static; else the `web`, `start`, `dev` or `serve` script.
3. **A website:** `package.json` scripts `dev`, `start`, `preview`, `serve` (in that order, because a fresh checkout has no build and `start` often serves one; a script that starts electron, tauri or react-native is skipped) run as `npm run <script>`; else the `Procfile` `web:` line as `("/bin/sh", "-c", line)`; else a Makefile target `serve`, `start` or `dev` as `("make", "-s", target)`; else a plain `index.html` at the top or in `public/`, `dist/`, `build/`, `out/`, `site/` as static.
4. **A command-line tool** (kind `cli`, how `tool`): `package.json` `bin` as `("node", <bin file>)`; a `pyproject.toml` `[project.scripts]` entry `name = "pkg.mod:func"` as `(<python>, "-c", "import sys; sys.path[:0] = [...]; import pkg.mod as m; sys.argv[0] = 'name'; sys.exit(m.func())")`; a Makefile `run` target as `("make", "-s", "run")`; a single executable in `bin/` as `("./bin/<name>",)`.
5. Nothing: `find` answers `None` and the screen shows the drawing.

Every `Found` has `source` in plain words (for example `dist/index.html (Expo web build)`), `name` (the tool's name for the prompt; the package name or the folder's name for a product), `native_bridge` and `missing`.

- **`argv` is relative to the product folder of the checkout**, which is the working directory it runs in. `<python>` is `.venv/bin/python` when the project folder has one (the runner links the project's `.venv` into the checkout), else `python3`. `PYTHONPATH` cannot ride in a `Found`, so the tool's `src`, the product folder and the git top are put on `sys.path` inside the `-c` program itself.
- **A Makefile `run` target takes no typed words.** Its `Found` has `argv == ("make", "-s", "run")` and `name == "make run"`; the terminal refuses typed words whenever `argv[0] == "make"` (Enter runs `make run`).
- **`native_bridge`** is a scan of the product's own source files (`.js .jsx .ts .tsx .mjs .cjs .html .vue .svelte .json`; not `node_modules`, dotfolders, `dist`, `build`, `out`, `ios`, `android`) and of the built folder, for `window.electron`, `window.__TAURI__` and `@capacitor/`. It reads at most 1 MB of one file, 4 MB in all and 4000 files.
- **`missing`** is `""` or one plain reason: `Node isn't installed on this laptop` (a node command: `node`, `npm`, `npx`, `yarn`, `pnpm`, `bun`, also as the first word of a shell line, with Node not on PATH); `its dependencies aren't installed in the project folder` (a node command, the package declares dependencies, and the project folder has no `node_modules`); `the Flutter SDK isn't installed on this laptop`; `make isn't installed on this laptop`; `Python isn't installed on this laptop`. A product with `missing` is not started.
- `templates/clipboard` (an Expo app with a committed `dist/index.html`) comes out as kind `phone-web`, how `static`, `static_dir` `dist`, source `dist/index.html (Expo web build)`.
- A `static` product with a `build` (Flutter) runs that build step in the checkout, then serves the built folder: team code runs, so the screen asks for a "Run" click for it, as for every command: `needs_click` is true whenever `found.build` is set, not only for `command` and `tool`.
- A command must honour `PORT` (and `HOST`). A fixed port in the team's own script is not changed; such a product does not answer on the port the runner waits on and fails after 90 seconds with its last output.

### The throwaway checkout

`LiveRunner.checkout()` makes a detached worktree of the project's main branch: `main`, else `master`, else the remote's default branch (`refs/remotes/origin/HEAD`), else `HEAD`. It lives at `live_root()/<first 16 hex of sha256 of the git top's real path>/`; `live_root()` is `~/Library/Caches/relate-hackathon/live` on macOS and `$XDG_CACHE_HOME` (else `~/.cache`)`/relate-hackathon/live` elsewhere, made 0700 and refused when it is a link, not this user's or open to others. `RELATE_PRODUCT_LIVE_DIR` replaces it (tests only).

- The working folder is never touched: uncommitted and untracked files are not in the checkout and stay where they are. Hooks do not run when the worktree is made (`core.hooksPath=/dev/null`); every git call sets `GIT_OPTIONAL_LOCKS=0`.
- When main's commit has moved, the old worktree is removed with `git worktree remove --force` (allowed only for this throwaway folder, which sits directly under `live_root()` and which nobody edits), then `git worktree prune`, and a fresh one is made. A running product is not remade underneath itself.
- `node_modules` of the project folder (and of the git top, for a subfolder project) and the project's `.venv` (when the tool's python is it) are linked in; nothing is ever installed.
- `checkout()` returns `worktree/subdir`. It raises `LiveError` (one plain line) when the project is not in git or its folder is not on main.
- Only the checkout of main is served. A built folder that is not committed on main is not found as static (`find` asks git whether `<folder>/index.html` is in the project's base commit: `base_sha` takes `main`, else `master`, else the branch `origin/HEAD` names, else `HEAD`; the checkout starts from the same commit, so find and Run always agree, e.g. in a clone whose default branch is `trunk`), and the team's working folder is never served from. A built folder whose real path lies outside the checkout (a committed link such as `public -> /somewhere`) is refused with a plain line and not served.
- **Dependencies are linked, not installed.** The checkout's `node_modules` is a link to the project folder's, read and write, because nothing is installed: whatever a dev server writes into `node_modules` (Vite's `node_modules/.vite`, the `node_modules/.cache` of webpack, Babel and ESLint) is written into the team's own folder, and a dependency changed in the working folder is what the live product uses. Tools offer no reliable environment setting that moves those caches, so they are left alone; only files under `node_modules` are written there, never the team's source, and the throwaway checkout of main holds the product's own files.

### What runs, and with what

`clean_env(extra)` is an allow-list: `PATH HOME USER LOGNAME SHELL LANG LC_ALL LC_CTYPE TMPDIR TERM` plus `extra`. Then any name containing `KEY`, `TOKEN`, `SECRET`, `PASSWORD` or `AUTH`, and anything starting `RELATE_`, `ANTHROPIC_`, `GITHUB_` or `GH_`, is removed, even when passed in `extra`; only `PORT`, `HOST`, `BROWSER`, `TERM`, `COLUMNS`, `LINES`, `PYTHONPATH` and `NODE_ENV` are exempt from that second step.

- **static:** a `ThreadingHTTPServer` on 127.0.0.1, port 0, in a thread. It serves only files under the built folder: a `..` part or any dotfile is refused, a path that resolves (a link) outside the folder is refused (404), a folder answers its `index.html`, a path whose last part has no dot and is not a file falls back to the root `index.html`; GET and HEAD only; `Cache-Control: no-store`. Nothing runs.
- **command:** the build step if any, then the start command in the checkout's product folder, in its own process group, with `clean_env({"PORT", "HOST": "127.0.0.1", "BROWSER": "none"})` and a port picked free beforehand. Flags go by the LAST simple command of the start command or of the `npm run` script, because npm appends the extra arguments to the end of the script. The script is split on `&&`, `||`, `;`, `&` and `|` (not inside quotes); leading `NAME=value` words and the wrappers `cross-env`, `env`, `npx [--yes]`, `pnpm exec` and `yarn` are skipped. When that last command is `vite`, `--port <port> --host 127.0.0.1 --strictPort` is added (`-- --port ...` after `npm run`), because Vite ignores `PORT`; for `astro` the same without `--strictPort`; for `expo` only `--port <port>`. So `vite build && vite preview` and `tsc && vite` get flags, and `vite --open && echo ok`, `concurrently ...`, `npm-run-all`, `run-p`, a subshell or any other last command gets none and runs as it is with `PORT` and `HOST` in the environment, as does everything else. A `#` comment word makes the script count as no flag script, and a backslash-newline counts as a space. Names match whole words only (`export` is not `expo`). `CI=1` is set when `expo` is a whole word of the start command or script. It is ready when `127.0.0.1:<port>` accepts a connection and answers HTTP, within 90 seconds (`READY_SECONDS`); otherwise it is stopped and `error` holds the last lines of its output, cleaned by `demotests.clean_output`. Its output goes to a 64 KB buffer, never to the page server's stdout; the thread that reads it is the only one that closes the pipe, and a teardown waits at most `READER_JOIN` (2 s) for it. Every place that clears or replaces the runner's process, server or cancel event first checks it still belongs to its own launch, so a late end of a cancelled run never untracks a later run's process.
- **tool:** only `checkout()`. `start()` ends with `running: True` and `url: None`; the terminal (`liveterm`) runs the typed words itself and calls `LiveRunner.mark_live()` at the first run.

`start()` returns `state()` at once and does the work on a worker thread: it looks at git's HEAD, the main branch's commit and the manifest files again (`found(fresh=True)`, a few git calls and file looks; a find result up to 10 seconds old is not trusted for a run), answers in the call what is certain from the files (nothing found, `missing`, another page server holds the lock), and otherwise answers `starting: True` and the page polls. The worker waits for an earlier run's teardown to finish, then makes the checkout (a slow `git worktree add` never holds a request), builds, starts and waits for the port. `start()` while running or starting returns the state as is.

### The lock, idle and stop

- One running product per laptop: a web product (static or command) takes an exclusive `flock` on `live_root()/running.lock` before it starts and holds it while it starts and runs. A second page server's runner finds the lock taken, answers `elsewhere: True` in `state()` and starts nothing. A dead process gives its lock up.
- A watchdog thread stops a running web product `IDLE_SECONDS` (600) after the last `touch()` or `start()`. A product that dies by itself is noticed and `error` says so.
- `stop(why)` returns at once: it cancels the launch and marks the run stopped, so `state()` answers not running from that call on. A worker then stops the group (`_stop_group_confirmed`): SIGTERM to the whole process group, waits up to 3 seconds (`GROUP_GRACE`) for the group to be gone, SIGKILL, waits up to 5 more seconds (`GROUP_HARD`), shuts the static server and lets the lock go, so a stop takes up to 8 seconds in the background and never more (each wait is counted from its signal, not per step). A `start()` made meanwhile waits for that on its own worker, and `elsewhere` stays false for this runner meanwhile. A product found dead by `state()` or the watchdog is torn down the same way, on a worker, never inside the read. `close()` (the page server's shutdown) stops the same way and then waits, bounded (a launch up to 15 seconds, each teardown up to 10), until nothing it started is left; neither removes the checkout or anything of the team's.

### state()

`{"running", "starting", "url": "http://127.0.0.1:<port>/" | None, "error", "elsewhere", "since": iso | None}`.

### state.json

`state_dir(copy)/state.json` is `<copy>/live/state.json`, written whole to a temporary name in the same folder and renamed over, this laptop only: `{"found": {"kind", "how", "source", "name", "frame", "missing"} | null, "found_at", "live_at", "live_shows"}`. `found_at` is kept while kind, source and name stay the same. `live_at` and `live_shows` are set when a web product first answers on its port (or a tool's first run, by `mark_live()`) and cleared on stop. `found()` is cached: git's HEAD, the commit of the project's main branch as `base_sha` decides it (a local `main` or `master`, else `origin/HEAD`'s branch, else HEAD; so a commit landing on `main` from another worktree is seen, and a fetch that moves `origin/<default>` is seen when there is no local `main` or `master`) and the manifest files (the override file, `package.json`, `Procfile`, `Makefile`, `pyproject.toml`, `pubspec.yaml`, `app.json`, `index.html`, `tauri.conf.json`, `capacitor.config.*`, `bin/`) are looked at again at most every 10 seconds (`KEY_SECONDS`), or at once when Run is pressed or the terminal becomes ready (`found(fresh=True)`). The git call is made outside the runner's lock by every caller (`start` and `mark_live` call `found()` before they take it), and `find` runs again only when something changed.

### Tests

`tests/test_product_live_find.py` (every rule in order, the real `templates/clipboard`, subfolders, missing Node/Flutter on a PATH with nothing on it, the native scan) and `tests/test_product_live_runner.py` (clean_env, the checkout, static serving and escapes, a start command, the failure path, the lock, idle, state.json). They run on Modal with the repo's runner, the full suite:

```
/opt/miniconda3/bin/modal run checks/modal_tests.py
```

(`--part K` runs one part of it). The tests set `RELATE_PRODUCT_LIVE_DIR` to a temporary folder and shorten `READY_SECONDS`, `IDLE_SECONDS` and `WATCH_TICK`; none reaches the network or a model.

## The terminal
`src/gatekeeper/liveterm.py` takes over one WebSocket upgrade on `GET /api/product/live/term` and runs the team's own
command-line tool in a pseudo-terminal, streaming it to the Product screen's terminal widget. Standard library only
(RFC 6455 by hand). `liveterm.handle(handler, runner, token)` is called by the page server on the request's own thread and
keeps the connection until the socket closes.

### The upgrade

The upgrade is refused with a plain 403 (no 101, no body but one word) unless all of these hold:

- `Host` is `localhost:<port>` or `127.0.0.1:<port>`, the page server's own port.
- `Origin` is exactly `http://localhost:<port>`.
- `Sec-WebSocket-Protocol` offers exactly two protocols: `an-live` and `an-token.<token>`. The token is compared with
  `hmac.compare_digest`.

The answer is 101 with `Sec-WebSocket-Protocol: an-live` (the token is never echoed). A request that passes those checks but
is not a proper version-13 upgrade gets a 400. Nothing of the token, the typed text or the output is printed or logged; the
403, 101 and 400 are written straight to the socket, not through the handler's request log.

### The frames

Text frames carry one JSON object each. Client frames must be masked (else close 1002). Ping is answered with pong, pong is
ignored, close is answered with close. Fragmented messages are joined. A frame or a joined message over 1 MB is refused with
close 1009; a binary frame with 1003; text that is not UTF-8 with 1007.

### The messages

Client to server: `run` (`line`), `in` (`d`, raw keys, only used while a program runs), `size` (`cols`, `rows`, 1 to 1000),
`stop`. Server to client: `ready` (`prompt`), `out` (`d`), `exit` (`code`), `error` (`line`), `bye` (`why`: `idle`, `stopped`
or `replaced`). The exit code of a program ended by a signal is 128 plus the signal (143 after a stop).

On connect the server asks `runner.found()`. When nothing is found, or what is found is not a command-line tool, or it has a
`missing` reason, it sends one `error` line (the `missing` text as it is) and closes. Otherwise it asks `runner.checkout()`
(an error becomes one `error` line) and sends `ready` with the prompt `$ <name> `.

### The safety rule as built

- A typed line is split into words with `shlex.split`. An unbalanced quote is an `error` line and nothing runs. The words are
  appended to the fixed `Found.argv` and the program starts directly (`subprocess.Popen` with a list, never a shell).
  `;`, `&&`, `|`, `>`, `$(...)` and `*` reach the tool as plain words.
- When `Found.argv[0]` is `make` and the line has words, the answer is the `error` line "this tool takes no arguments here"
  and nothing runs.
- The working folder is the checkout's product folder (`runner.checkout()`), a throwaway worktree of main.
- The environment is `productlive.clean_env({"TERM": "xterm-256color", "COLUMNS": ..., "LINES": ...})`, so no key or token.
  For a python `-c` tool, `PYTHONPATH` is `<checkout>/src` plus `<checkout>`, computed from the checkout (the `Found` has no
  field for it).
- The program is in its own session and process group, with the pseudo-terminal as stdin, stdout and stderr.

### Output, size, input

Output is read from the pseudo-terminal, decoded as UTF-8 incrementally (bad bytes replaced, colour codes kept) and sent as
`out` messages in batches of about 15 ms or 16 KB. The window size starts at 80 by 24 and follows the last `size` message
(`TIOCSWINSZ`; the program gets SIGWINCH). `in` is written to the pseudo-terminal only while a program runs. One program runs at
a time; `run` while one runs is ignored. When the program exits, the rest of its output is sent, anything left in its group
is killed, then `exit` is sent and the prompt can run again.

### Stop, idle, leaving

- `stop` sends SIGTERM to the program's process group and SIGKILL after `liveterm.KILL_AFTER` (5 s).
- No `in` or `run` for `productlive.IDLE_SECONDS` sends `bye` with `idle`, kills the group and closes the socket.
- The socket closing (or a close frame) kills the group at once. Nothing is left running.
- One terminal per page server: a new connection sends the old one `bye` with `replaced`, stops its program and closes it.
- A page that takes no output for `liveterm.SEND_TIMEOUT` (10 s) has its terminal ended: every send to the page gives up after that, and the session ends. A terminal that replaces another can therefore wait up to about 15 seconds before it says `ready`: up to 10 s for the old page's last send to give up, then up to 5 s to join the old output pump.

### The opening capture

The first run of each terminal session (its line and output) is written when the program exits or is stopped to
`productlive.state_dir(runner.copy_dir)/cli-capture.json` as `{"at", "line", "output"}` (see the live-files list). Line and
output go through `demotests.clean_output` (control codes and secret shapes removed) and the output keeps its last 2000
characters. The file is written whole to a temporary name and renamed over. The next session's first run replaces it. The
runner must keep a `copy_dir` attribute.

### Windows

When `os.name == "nt"` the program runs in ConPTY through `winpty` (pywinpty); if it does not import, the `ready` step sends
the error line "the live terminal needs pywinpty on Windows" and closes. The Windows class is small and separate
(`WindowsProgram`) and is not tested on Mac or Linux.

### Testing

`tests/test_product_live_term.py` starts a small socket server with a minimal handler, a fake runner (`found`, `checkout`,
`copy_dir`) and a fixture Python tool, and drives them with a masking WebSocket client written in the test. It needs a POSIX
pseudo-terminal, so it runs on Modal like every pytest file, with `/opt/miniconda3/bin/modal run checks/modal_tests.py` (the full suite, or `--part K`).

## The routes and the part overlay
The Product screen's drawn frame (`docs/product-drawing.md`) can show the team's real running product. This section covers the page server's live routes (`src/gatekeeper/liveroutes.py`) and the measure that finds where each part of the plan sits on a running web page (`src/gatekeeper/livemeasure.py`, with the browser script `src/gatekeeper/liveshot.py`). Finding and running the product is `productlive.py`; the terminal socket is `liveterm.py`. The names and words every piece shares are in `productlive.py`.

Everything here is behind the switch `product_live` (`src/gatekeeper/app/switches.json`, shipped false), which also needs `product_drawn`. With either off, every address below answers exactly as an address the server does not know: GET 404, POST 405 (the terminal path 404). `pageserver.py` hands over the paths only with both on.

### The routes
Every write needs the page's own Origin (403), a JSON object body (415, 400), and a page started with `--person` (503), as the drawing's writes do. A body with a key the route does not take is 400.

#### `GET /api/product/live?version=<id>`
The read the Product screen polls every few seconds. A read looks at the cache key (git's HEAD, the commit of the main branch and the manifest files' modified times) at most every 10 seconds (`KEY_SECONDS`); when the key has changed it runs a full `find` on the request thread (a bounded scan of the project folder and a few git calls), and when it has not it scans no folder. Run looks again at once (`found(fresh=True)`). What was found and the product's state come from the runner (`LiveRunner.found()`, `state()`, which cache), the rest from `measure.json`, `picture.png`'s header and `cli-capture.json` (the last read again only when its modified time changes), and the version's drawing frame, which is read once and kept five seconds. A missing `version` or one that is not an id is 400; an id that is not a version is 404.

The answer:
- `found`: `{"kind", "how", "source", "name", "frame", "native_bridge", "missing"}`, or null when nothing was found.
- `frame`, `size`: `FRAME_OF[kind]`, except the version's drawing frame is kept when it is in the same family (phone, android or tablet for a phone app's web build; desktop or windows for a desktop app's page). `size` is `SIZES[frame]` as `{"w", "h"}`; a terminal has `{"w": 0, "h": 0}`. With nothing found, `frame` is the drawing's.
- `running`, `starting`, `url`, `error`, `elsewhere`: the runner's state, as it gave it.
- `needs_click`: true when `how` is not `static`, or when `found.build` is set (Flutter's `flutter build web` runs team code, so it waits for a click); a built folder served as it is starts when the screen opens.
- `shows`, `shows_line`: while the product runs, `SHOWS[kind]` and its line (`LINES`, or `NATIVE_LINE` when the code reaches for a native bridge). Not running: `picture` with an empty line (the screen writes "Picture from HH:MM, the product isn't running" from the picture's or capture's `at`) when there is a picture or a capture, else `drawn` with "Drawn from the plan". A product that cannot run here (`found.missing`) is never running, so it shows a picture or the drawing.
- `token`: the page server's per-launch token, for the terminal socket.
- `picture`: `{"url": "/api/product/live/picture.png", "at", "width", "height"}` for a web product with a finished measure of this frame, else null.
- `capture`: `{"at", "line", "output"}` from `cli-capture.json` for a command-line tool, else null (a file that is missing, broken or the wrong shape is absent).
- `regions`, `not_placed`, `measure`: the part overlay (below). `regions` and `not_placed` are for the asked version only; `measure` is `none`, `measuring`, `done` or `failed`.

#### `GET /api/product/live/picture.png`
The last screenshot of the live page, with `Content-Type: image/png`, `Cache-Control: no-store` and `X-Content-Type-Options: nosniff`; 404 when there is none.

#### The writes
- `POST /api/product/live/run` `{}`: `runner.found(fresh=True)` then `runner.start()`; answers at once with `{"ok": true, ...the runner's state}` (`starting: true` while the worker works). 409 with a plain reason when nothing was found, when the product cannot run here (`found.missing`) or when the runner refuses (`LiveError`). Who calls it (the person's "Run", or the screen on its own for a static build) is not the route's business.
- `POST /api/product/live/stop` `{}` and `POST /api/product/live/touch` `{}`: `runner.stop("stopped")` (returns at once; the group is stopped on a worker) and `runner.touch()`; `{"ok": true}`.
- `POST /api/product/live/measure` `{"version"}`: starts a fresh measure of the opening state; answers `{"ok": true, "measure": "measuring"}`. One runs at a time: a second call while one runs starts nothing and answers the same. 409 when the product is not a web product or is not running; 404 for an id that is not a version.

### The measure
Only for web products (`website`, `phone-web`, `desktop-web`), on a thread, one at a time. A read of a running web product starts one when none was started for this run (the runner's `since`), this version and this frame, and none of this run is already on disk; "Show parts" is the measure write.

1. **The browser.** `liveshot.py --address http://127.0.0.1:<port>/ --size WxH --out DIR` opens the page in headless Chromium at the frame's size, waits for load and a short rest, and saves `shot.png` (the viewport only) and `elements.json`: up to 300 visible elements in document order, each `{"text", "role", "name", "x", "y", "w", "h"}` with the box in CSS pixels clipped to the viewport. It exits 0, or 1 with one line `error: ...`. Only a page on this laptop is opened. The package never imports it: `livemeasure.run_shot` runs it under a Python that has Playwright, found as `pincapture.py` finds one for `pinshot.py` (`video/templates.find_python`, never the package's `.venv`). The package checks and clips the elements again.
2. **Exact boxes.** For each live top-level part of the version, the current demo's steps that show the part are read (in step order). Every quoted phrase in a step's words (straight double, curly double or single quotes; a quote pairs with the next one of its kind, an empty `""` pair counts as nothing, and a single quote opens only after a space or the start and closes only before a space, punctuation or the end, so an apostrophe inside a word is not a quote) is matched against the elements' text and accessible name, exactly first, then in any capitals. The first match's box is the part's region, `by: "step"`.
3. **The assistant.** The parts left go in one request, asked the way the product drawing is (the person's key, else their Claude Code, never the relay; with neither, this step is skipped): the part titles and notes and the numbered list of elements (role, words, box), nothing else. The answer is `{"placements": [{"part", "element"}]}`, element 0 meaning none. It is checked: element numbers whole and in range, part ids in the version, each part at most once, no other keys. One failure refuses the whole answer and none of its placements are kept; an assistant that cannot answer places nothing and the measure still finishes. Accepted ones are `by: "assistant"`; a part the steps already placed keeps its exact box.
4. **Not placed.** Parts left are in `not_placed`.

Regions are fractions 0..1 of `size`. A failed measure (the browser could not open the page, or saved no picture) writes `measure.json` with `state: "failed"` and a plain reason, with no regions.

### What stays on this laptop
`picture.png` and `measure.json` are in `<copy>/live/` (`productlive.state_dir`): never synced, never recorded. Each is written whole to a temporary name in the same folder and renamed over, the picture first. The picture and anything typed in the product never go to a model; the assistant is given part titles and notes and element words and boxes only. The live page is never given anything of All-Nighter's.

### How to test
- `tests/test_product_live_measure.py`: the quoted phrases, the exact matches, clipping, the assistant's placement through `tests/live_standin.py` (a stand-in for the messages address on 127.0.0.1, pointed at by `RELATE_ANTHROPIC_URL` with a made-up key), every refusal of an answer, the two files written whole, one measure at a time. The browser is a fake shot runner passed to `livemeasure.measure`.
- `tests/test_product_live_routes.py`: every route switched off and on through the real page server, the Origin and person rules, `shows` and `shows_line` for each state, the frame family rule, the picture's headers, and the measure started by a read and by a write. The runner is a fake.
- Both run on Modal (Playwright is not in that image) with `/opt/miniconda3/bin/modal run checks/modal_tests.py` (the full suite, or `--part K`), never on the laptop.
- `liveshot.py` itself is run by hand against a small page served on port 0, under a Python that has Playwright (`/opt/miniconda3/bin/python src/gatekeeper/liveshot.py --address http://127.0.0.1:<port>/ --size 393x852 --out <folder>`); stop the server by its process number afterwards.

## The screen
What a person sees when the team's real running product sits inside the drawn frame on the right half of the Product
screen (`docs/product-drawing.md`). Behind the switch `product_live` (off on main), which needs `product_drawn` on too.
With either off, `product-live.js` does nothing, the screen asks for no `/api/product/live` address and the right half is
exactly what the product drawn draws. The words and addresses are the contract's (`GET /api/product/live`, the
`POST .../run`, `stop`, `touch`, `measure` and the terminal socket); this section is the screen's side.

Files: `src/gatekeeper/app/product-live.js` and `product-live.css` (the live frame), the seam in
`screen-product-drawn.js` (it calls `App.productLive.sync`, `wants`, `holds`, `mount`, `foot` and `key`), the terminal
library in `vendor/xterm/` (xterm.js 6.0.0, `window.Terminal`; it has no fit add-on, so the screen sizes the terminal itself).

### What is read

While the screen is open the screen asks `GET /api/product/live?version=<id>` for the version shown: every 3 seconds while
something starts or runs (or a terminal is open), every 15 seconds otherwise. A draw of the screen (once a second) says the
screen is still shown; with no draw for 6 seconds the reading stops and the product is told to stop.

### What a person sees

| The answer | The right half | The line under the frame | Buttons |
| --- | --- | --- | --- |
| A web product running (website, phone app's web build, desktop app's page) | the kit's frame with an empty screen and, in it, the live page | the answer's `shows_line` ("Live: website", ...; the native-bridge line when the code references a native bridge) | Show the drawing, Show parts, Stop |
| A web product that needs a click, not running, no picture | the drawing, as slice 1 | "Drawn from the plan" | Run |
| The same, with a last picture | the picture in the frame's screen, boxes over it | "Picture from HH:MM, the product isn't running" | Run |
| A static build (`needs_click` false) | the drawing until `running` and `url` arrive; the screen posts `run` once when it opens | as above | Run only if it stops later |
| A command-line tool, before Run, with a capture | the terminal frame; the last capture in a read-only terminal | "Picture from HH:MM, the product isn't running" (from `capture.at`) | Run |
| A command-line tool, before Run, no capture | the drawing | "Drawn from the plan" | Run |
| A command-line tool, a terminal open | the terminal frame with the live terminal | "Live: command-line tool" | Show the drawing, Stop |
| `found.missing` or `error` | the drawing or the last picture | the usual words, then the reason in a dimmer tone, after a middle dot | no Run for `missing` |
| Nothing found (`found` null) | the drawing, as slice 1 | as slice 1 | as slice 1 |

A teammate's own picture (slice 1's "Use a picture") keeps its place while the product is not running; a running product
shows live over it. While a live page shows, the frame menu and "Use a picture" are not offered (the frame is the product's
kind); in the picture and drawing views they are as in slice 1.

#### The live page

The frame is drawn by the kit with no tree. Inside its screen element is a layer of the page's own CSS size (the answer's
`size`), scaled with a CSS transform to fill the screen and centred, so a page of another shape is letterboxed. In the layer:

`<iframe src=<url> sandbox="allow-scripts allow-forms allow-same-origin" referrerpolicy="no-referrer">`

No top navigation, no popups, nothing injected into it. It is at `127.0.0.1:<port>` while the app is at
`localhost:<page port>`: another origin, so no cookies or storage are shared. In the phone, Android and tablet frames the page sits
in the area a phone browser gives it, below the frame's drawn status bar (54px; 36px on the tablet) and above its home
indicator (about 21px), so the title never runs under the camera island. It keeps its CSS size from the answer's `size`
(393 x 852 for the phone), scaled to fit that area and letterboxed; the status bar and home indicator stay visible. In
other frames the page fills the screen.

#### The terminal

The terminal frame holds an xterm `Terminal` set in the kit's terminal text (14.5 px on 23 px lines, the kit's mono font and
the frame's colours; the dim colour for error lines). Its columns and rows come from the screen element's size and a
measured character cell, sent as `{"t":"size"}` when the socket opens and when the frame is resized. Nothing starts without a
click: "Run" opens `new WebSocket('ws://' + location.host + '/api/product/live/term', ['an-live', 'an-token.' + token])`.

- `ready`: the prompt `$ <name> ` is written. At the prompt the line is edited here: printable keys, Backspace; arrows are
  ignored; Ctrl-C clears the line and writes a new prompt. Enter sends `{"t":"run","line"}` (an empty line too: a tool run by
  `make run` takes no words).
- While a program runs every key goes raw as `{"t":"in","d"}`, Ctrl-C included.
- `out` is written as it is (colour codes kept). `exit` writes the prompt again (on a new line if needed).
- `error` is written in the dim colour; if a line had been sent, the prompt returns. `bye` closes the socket and Run returns.
- "Stop" ends the running program (`{"t":"stop"}`); at the prompt it ends the terminal. "Show the drawing" hides the terminal
  without closing it; "Show it live" brings it back.

#### The part overlay

Over a live web page and over a picture the answer's `regions` (fractions of `size`) are drawn with slice 1's boxes
(`pd-box`: amber when no one builds the part, accent when selected). The overlay is placed over the page as it is on
screen (not scaled with the frame), so its tags read at their normal size, and it lets a click outside a box through to the
page. A box with `by: "assistant"` always carries "placed by the assistant" in its tag. The parts in `not_placed` are listed
beside the frame as slice 1 lists "Not placed yet"; a press on one selects it.

The overlay hides as soon as the person clicks into the live page: the browser then moves focus to the iframe, the window
gets `blur`, and the screen hides the overlay when `document.activeElement` is that iframe (this works in Chromium; a click on
a box does not blur the window). While it is hidden, selecting a part in the left list still shows that part's box alone.
"Show parts" posts `measure` for the version and shows the overlay again once the answer's `measure` is `done` with a newer
stamp (`measure_at`, else `picture.at`) or after it was seen `measuring`; `failed` says so in the line.

### Heartbeat and leaving

While a live web product is shown (running, not a terminal) the screen posts `/api/product/live/touch` every 60 seconds.
On leaving the screen (a hash change away from `#/product`, or `pagehide`, or no draw for 6 seconds) the terminal socket is
closed and `/api/product/live/stop` is posted with `fetch(..., {keepalive: true})`. Selecting a part (`#/product/<id>`)
does not leave. A tool or product is never started without a click, apart from a built folder served as it is.

### How it is tested

`tests/js/product_live.test.cjs` runs the screen and the live frame in node with the real kit, a made-up DOM, a made-up
`Terminal`, `WebSocket` and `fetch`: the iframe's attributes and scaling, the terminal's prompt, line editing and raw keys,
each state's line and buttons, the overlay and its hiding, the toggle, the heartbeat and polling times, leaving, the switch
off, and hostile texts. `tests/test_screen_product_live.py` runs that file
through the app harness. `tests/test_screen_product_live.py` runs on Modal with `tests/test_screen_product_drawn.py`, through `/opt/miniconda3/bin/modal run checks/modal_tests.py` (the full suite, or `--part K`); the node file alone runs here:

`node --test tests/js/product_live.test.cjs` (plain node, one run at a time)

## Talk
The Product screen's frame can show the team's running product (`docs/product-live.md`). Talk says what happened to it, in
three fixed-word lines in You, the person's own conversation on this laptop. They are plain lines from the program with no model
behind them (`talknext.live_events`, drawn by `talkchat._live_news`).

### The lines
Words are stand-in words (picks page).

- When a product is found, at the time it was found (`found_at`): "Product: found the <kind> <name> (<source>). Not the right one? Name it in .all-nighter/product.toml in the project." The kind is website, command-line tool, phone app's web build or desktop app's page.
- When a needed tool is missing (`found.missing` is not empty), at the same time: "Product: <name> can't run on this laptop: <what is missing>. The Product screen shows the drawing." The frame falls back to the drawing.
- When the frame began showing the product running, at `live_at`: "The Product screen now shows <name> running live (<the live word>). The drawing is one tap away." with a button "Open Product" that goes to `#/product`. The live word is the line under the frame without its "Live: " (`productlive.LINES`).

Each line is set among the other lines by its own time. Its id comes from its kind and that time (`news:productlive:found:<found_at>`, `news:productlive:missing:<found_at>`, `news:productlive:live:<live_at>`), so a read never repeats it, and "Later" and read state work as for any news line. When the product stops, `live_at` is cleared and the live line goes; the found line stays until what is found changes.

### "Since you last looked"
They are the news lines of the docked chat's own read (`talknext.news` with `skip`), which never calls a model. The older summary read of the same news (without `skip`), which can ask a model for a sentence, leaves them out.

### What stays on this laptop
The only input is `<copy>/live/state.json` (`productlive.state_dir`), written by the runner on this laptop. Nothing is recorded or synced, nothing goes to a model, Team never shows them. A missing or unreadable file gives no line and no error. With either switch off, nothing of `live/` is read and Talk is exactly as before.

### How to test
`tests/test_product_live_talk.py` (run on Modal with `/opt/miniconda3/bin/modal run checks/modal_tests.py`) writes a `state.json` into a copy's `live/` folder and checks each line's words and time, the button, the stable ids, a missing or broken file, both switches off with the file never read, and that no record is made. `tests/test_pins_talk.py` and `tests/test_talk_chat.py` show the rest of Talk is unchanged.

## Notes for agents (from CLAUDE.md)

- The live frame in the product drawn (`docs/product-live.md`, switch `product_live`): `src/gatekeeper/productlive.py`, `liveroutes.py`, `livemeasure.py`, `liveshot.py`, `liveterm.py`, the screen's `product-live.js` and `.css`, and `src/gatekeeper/app/vendor/xterm/`. Its tests, stills and folders are under "The product live switch" below.

### The product live switch
`product_live` in `src/gatekeeper/app/switches.json` is `false`; `RELATE_SWITCHES_ON=product_live,product_drawn` turns it on for one run (it needs `product_drawn` on too; tests, stills and checks use the variable and never edit the file), and the `product_live_off` fixture (`tests/conftest.py`) is for the off case. With it off, or with `product_drawn` off, the Product screen draws as the product drawn does and every `/api/product/live` address answers what an unknown address answers (GET 404, POST 405, the terminal's WebSocket path 404). The code is `src/gatekeeper/productlive.py` (finding the product, running it), `liveroutes.py` (the routes), `livemeasure.py` (the part overlay's measure), `liveshot.py` (a picture of a page running on this laptop), `liveterm.py` (the terminal socket), and the screen's `product-live.js` and `.css` with `app/vendor/xterm/` (the terminal's library, `SOURCE.md` beside it). `docs/product-live.md` says how it works.
- Tests: `tests/test_product_live_seam.py`, `test_product_live_find.py`, `test_product_live_runner.py`, `test_product_live_term.py`, `test_product_live_routes.py`, `test_product_live_measure.py`, `test_product_live_talk.py`, `test_screen_product_live.py` (pytest, on Modal through `/opt/miniconda3/bin/modal run checks/modal_tests.py`) and `tests/js/product_live.test.cjs` (`node --test tests/js/product_live.test.cjs`). `tests/live_standin.py` answers the placement request in place of the model, so no test needs a key.
- Stills: `/opt/miniconda3/bin/python tools/product-live/stills.py OUT_DIR [--only web,cli,fallback] [--browser PATH]` takes the Product screen with the live frame for Clipboard's web build in the phone frame, a small command-line tool in the terminal frame, and the drawing when nothing can run. It calls no model.
- Throwaway checkouts of the product are made in `~/Library/Caches/relate-hackathon/live/` on macOS; `RELATE_PRODUCT_LIVE_DIR` moves that folder for tests only. Each copy's `<copy>/live/` folder holds this laptop's files (the last picture, the opening capture, the measure), never synced.
- A team names its own product with `.all-nighter/product.toml` in its project; `productlive.find` reads it before the other rules.
