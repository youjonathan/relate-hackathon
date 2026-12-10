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
    def found(self) -> Found | None         # cached; looked again when the project's HEAD moves
    def checkout(self) -> Path              # the throwaway worktree of main (made on demand, detached), returns worktree/subdir
    def start(self) -> dict                 # "static"/"command": serve on 127.0.0.1:<own port>; "tool": only prepares the checkout. Returns state()
    def stop(self, why: str = "") -> None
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
 "needs_click": bool,                    # true for "command" and "tool"; "static" starts when the screen opens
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
3. Website: package.json scripts `start`, `dev`, `preview`, `serve` (in that order) -> command with `PORT`; `Procfile` `web:`; Makefile `serve`/`start`/`dev`; a plain `index.html` at the top or in `public/`, `dist/`, `build/`, `out/`, `site/` -> static.
4. Command-line tool: package.json `bin`, pyproject `[project.scripts]`, Makefile `run` target (no typed arguments: Enter runs `make run`), a single executable in `bin/`.
5. Nothing found: `None` (the screen shows the drawing).

## Finding the product and running it
See docs/product-live-runner.md.

## The terminal
See docs/product-live-term.md.

## The routes and the part overlay
See docs/product-live-routes.md.

## The screen
See docs/product-live-screen.md.

## Talk
See docs/product-live-talk.md.
