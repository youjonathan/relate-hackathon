# Product live: finding the product and running it

`src/gatekeeper/productlive.py` holds `find` (which product the team's project is, read from files only) and `LiveRunner` (runs it in a throwaway checkout of the main branch, on this laptop only). The names and words are the contract in `docs/product-live.md`; this page says how they are built.

## How the product is found

`find(project)` reads files and runs nothing. `project` may be a subfolder of a git repo; `Found.subdir` is its path from the git top. The first rule that matches wins:

1. **The override file** `.all-nighter/product.toml` in the project, written by hand and reviewed like `demo-tests/tests.toml`: `kind = "website" | "phone-web" | "desktop-web" | "cli"` and either `run = ["argv", "words"]` (a command; for `cli` a tool whose typed words are appended) or `static = "folder"` (a built folder inside the project; not for `cli`). A file that is not valid, names no known kind, or has neither `run` nor a folder inside the project is skipped and the next rule runs.
2. **A phone or desktop app with a web build** (kind `phone-web` or `desktop-web`), each in this order:
   - Expo / React Native: `dist/index.html` (an Expo app) is served as static; else a `web` script runs (`npm run web`); else Expo with `react-native-web` runs `npx expo start --web`.
   - Flutter (`pubspec.yaml` with flutter and a `web/` folder): with `flutter` on PATH, build `flutter build web` then serve `build/web`; without it, a finished `build/web/index.html` is served; otherwise `missing` says the Flutter SDK isn't installed.
   - Electron: a built renderer `index.html` (`dist/renderer`, `dist`, `build/renderer`, `build`, `out/renderer`, `out`, `renderer/dist`, `renderer/build`, `src/renderer`) is served as static (no code runs); else a renderer script (`dev:renderer`, `start:renderer`, `renderer`, `dev:web`, `web`, `dev`, `serve`) that does not itself start `electron`.
   - Tauri: `tauri.conf.json` (or `src-tauri/`) `build.frontendDist` (or `distDir`) folder with an `index.html` is static; else `build.beforeDevCommand` runs as `("/bin/sh", "-c", line)` (the team's own file).
   - Ionic / Capacitor: `capacitor.config.*` `webDir` with an `index.html` is static; else the `web`, `start`, `dev` or `serve` script.
3. **A website:** `package.json` scripts `start`, `dev`, `preview`, `serve` (in that order; a script that starts electron, tauri or react-native is skipped) run as `npm run <script>`; else the `Procfile` `web:` line as `("/bin/sh", "-c", line)`; else a Makefile target `serve`, `start` or `dev` as `("make", "-s", target)`; else a plain `index.html` at the top or in `public/`, `dist/`, `build/`, `out/`, `site/` as static.
4. **A command-line tool** (kind `cli`, how `tool`): `package.json` `bin` as `("node", <bin file>)`; a `pyproject.toml` `[project.scripts]` entry `name = "pkg.mod:func"` as `(<python>, "-c", "import sys; sys.path[:0] = [...]; import pkg.mod as m; sys.argv[0] = 'name'; sys.exit(m.func())")`; a Makefile `run` target as `("make", "-s", "run")`; a single executable in `bin/` as `("./bin/<name>",)`.
5. Nothing: `find` answers `None` and the screen shows the drawing.

Every `Found` has `source` in plain words (for example `dist/index.html (Expo web build)`), `name` (the tool's name for the prompt; the package name or the folder's name for a product), `native_bridge` and `missing`.

- **`argv` is relative to the product folder of the checkout**, which is the working directory it runs in. `<python>` is `.venv/bin/python` when the project folder has one (the runner links the project's `.venv` into the checkout), else `python3`. `PYTHONPATH` cannot ride in a `Found`, so the tool's `src`, the product folder and the git top are put on `sys.path` inside the `-c` program itself.
- **A Makefile `run` target takes no typed words.** Its `Found` has `argv == ("make", "-s", "run")` and `name == "make run"`; the terminal refuses typed words whenever `argv[0] == "make"` (Enter runs `make run`).
- **`native_bridge`** is a scan of the product's own source files (`.js .jsx .ts .tsx .mjs .cjs .html .vue .svelte .json`; not `node_modules`, dotfolders, `dist`, `build`, `out`, `ios`, `android`) and of the built folder, for `window.electron`, `window.__TAURI__` and `@capacitor/`. It reads at most 1 MB of one file, 4 MB in all and 4000 files.
- **`missing`** is `""` or one plain reason: `Node isn't installed on this laptop` (a node command: `node`, `npm`, `npx`, `yarn`, `pnpm`, `bun`, also as the first word of a shell line, with Node not on PATH); `its dependencies aren't installed in the project folder` (a node command, the package declares dependencies, and the project folder has no `node_modules`); `the Flutter SDK isn't installed on this laptop`; `make isn't installed on this laptop`; `Python isn't installed on this laptop`. A product with `missing` is not started.
- `templates/clipboard` (an Expo app with a committed `dist/index.html`) comes out as kind `phone-web`, how `static`, `static_dir` `dist`, source `dist/index.html (Expo web build)`.
- A `static` product with a `build` (Flutter) runs that build step in the checkout, then serves the built folder: team code runs, so the screen asks for a "Run" click for it, as for every command.
- A command must honour `PORT` (and `HOST`). A fixed port in the team's own script is not changed; such a product does not answer on the port the runner waits on and fails after 90 seconds with its last output.

## The throwaway checkout

`LiveRunner.checkout()` makes a detached worktree of the project's main branch: `main`, else `master`, else the remote's default branch (`refs/remotes/origin/HEAD`), else `HEAD`. It lives at `live_root()/<first 16 hex of sha256 of the git top's real path>/`; `live_root()` is `~/Library/Caches/relate-hackathon/live` on macOS and `$XDG_CACHE_HOME` (else `~/.cache`)`/relate-hackathon/live` elsewhere, made 0700 and refused when it is a link, not this user's or open to others. `RELATE_PRODUCT_LIVE_DIR` replaces it (tests only).

- The working folder is never touched: uncommitted and untracked files are not in the checkout and stay where they are. Hooks do not run when the worktree is made (`core.hooksPath=/dev/null`); every git call sets `GIT_OPTIONAL_LOCKS=0`.
- When main's commit has moved, the old worktree is removed with `git worktree remove --force` (allowed only for this throwaway folder, which sits directly under `live_root()` and which nobody edits), then `git worktree prune`, and a fresh one is made. A running product is not remade underneath itself.
- `node_modules` of the project folder (and of the git top, for a subfolder project) and the project's `.venv` (when the tool's python is it) are linked in; nothing is ever installed.
- `checkout()` returns `worktree/subdir`. It raises `LiveError` (one plain line) when the project is not in git or its folder is not on main.
- A built folder that exists only in the working folder (not committed) is served read-only from there when the checkout lacks it.

## What runs, and with what

`clean_env(extra)` is an allow-list: `PATH HOME USER LOGNAME SHELL LANG LC_ALL LC_CTYPE TMPDIR TERM` plus `extra`. Then any name containing `KEY`, `TOKEN`, `SECRET`, `PASSWORD` or `AUTH`, and anything starting `RELATE_`, `ANTHROPIC_`, `GITHUB_` or `GH_`, is removed, even when passed in `extra`; only `PORT`, `HOST`, `BROWSER`, `TERM`, `COLUMNS`, `LINES`, `PYTHONPATH` and `NODE_ENV` are exempt from that second step.

- **static:** a `ThreadingHTTPServer` on 127.0.0.1, port 0, in a thread. It serves only files under the built folder: a `..` part or any dotfile is refused, a path that resolves (a link) outside the folder is refused (404), a folder answers its `index.html`, a path whose last part has no dot and is not a file falls back to the root `index.html`; GET and HEAD only; `Cache-Control: no-store`. Nothing runs.
- **command:** the build step if any, then the start command in the checkout's product folder, in its own process group, with `clean_env({"PORT", "HOST": "127.0.0.1", "BROWSER": "none"})` and a port picked free beforehand. For Expo (`expo` in the argv or in the script it runs) `--port <port>` is added (`-- --port` after `npm run`) and `CI=1` is set. It is ready when `127.0.0.1:<port>` accepts a connection and answers HTTP, within 90 seconds (`READY_SECONDS`); otherwise it is stopped and `error` holds the last lines of its output, cleaned by `demotests.clean_output`. Its output goes to a 64 KB buffer, never to the page server's stdout.
- **tool:** only `checkout()`. `start()` ends with `running: True` and `url: None`; the terminal (`liveterm`) runs the typed words itself and calls `LiveRunner.mark_live()` at the first run.

`start()` returns `state()` and does the work on a thread (static and tool answer within the call; a command answers `starting: True` and the page polls). `start()` while running or starting returns the state as is.

## The lock, idle and stop

- One running product per laptop: a web product (static or command) takes an exclusive `flock` on `live_root()/running.lock` before it starts and holds it while it starts and runs. A second page server's runner finds the lock taken, answers `elsewhere: True` in `state()` and starts nothing. A dead process gives its lock up.
- A watchdog thread stops a running web product `IDLE_SECONDS` (600) after the last `touch()` or `start()`. A product that dies by itself is noticed and `error` says so.
- `stop(why)` sends SIGTERM to the product's whole process group, SIGKILL after 5 seconds (also to anything left in the group), shuts the static server and lets the lock go. `close()` does the same for a page server's shutdown; neither removes the checkout or anything of the team's.

## state()

`{"running", "starting", "url": "http://127.0.0.1:<port>/" | None, "error", "elsewhere", "since": iso | None}`.

## state.json

`state_dir(copy)/state.json` is `<copy>/live/state.json`, written whole to a temporary name in the same folder and renamed over, this laptop only: `{"found": {"kind", "how", "source", "name", "frame", "missing"} | null, "found_at", "live_at", "live_shows"}`. `found_at` is kept while kind, source and name stay the same. `live_at` and `live_shows` are set when a web product first answers on its port (or a tool's first run, by `mark_live()`) and cleared on stop. `found()` is cached and looked at again when the project's HEAD, the override file or the main manifest files (`package.json`, `Procfile`, `Makefile`, `pyproject.toml`, `pubspec.yaml`) change.

## Tests

`tests/test_product_live_find.py` (every rule in order, the real `templates/clipboard`, subfolders, missing Node/Flutter on a PATH with nothing on it, the native scan) and `tests/test_product_live_runner.py` (clean_env, the checkout, static serving and escapes, a start command, the failure path, the lock, idle, state.json). They run on Modal:

```
/private/tmp/claude-501/s/880195619012/scratchpad/live/mrun.sh <worktree> "tests/test_product_live_find.py tests/test_product_live_runner.py" <out file>
```

which is `modal run` of the planner's `modal_files.py --files "..."` from the worktree's tracked files. The tests set `RELATE_PRODUCT_LIVE_DIR` to a temporary folder and shorten `READY_SECONDS`, `IDLE_SECONDS` and `WATCH_TICK`; none reaches the network or a model.
