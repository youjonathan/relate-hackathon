"""The live frame's product finding and runner (docs/product-live.md, "Finding the product and running it"): `find` looks at the
team's project and says which product it is and how it runs, `LiveRunner` runs it in a throwaway checkout of main on this
laptop only. The names and words below are the contract in docs/product-live.md, "Names and words (exact)"."""

import hashlib
import json
import mimetypes
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
from dataclasses import dataclass
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from . import demotests, oscompat

GROUP_GRACE = 3.0   # seconds a group gets after SIGTERM before SIGKILL (the whole wait, not per step)
GROUP_HARD = 5.0   # the most a stop waits for the group to be gone after SIGKILL (the whole wait)

SWITCH = "product_live"
KINDS = ("website", "cli", "phone-web", "desktop-web")
SHOWS = {"website": "live-website", "cli": "live-cli", "phone-web": "live-phone-web", "desktop-web": "live-desktop-web"}
LINES = {"live-website": "Live: website", "live-cli": "Live: command-line tool",   # stand-in words (picks page)
         "live-phone-web": "Live: phone app's web build", "live-desktop-web": "Live: desktop app's page"}  # stand-in words (picks page)
NATIVE_LINE = "Live (web build): features that need the desktop app won't respond here"  # stand-in words (picks page)
FRAME_OF = {"website": "browser", "cli": "terminal", "phone-web": "phone", "desktop-web": "desktop"}
SIZES = {"phone": (393, 852), "android": (412, 915), "tablet": (820, 1180), "browser": (1280, 800),
         "desktop": (1200, 750), "windows": (1200, 750)}   # the live page's CSS size in each frame; the measure uses the same
IDLE_SECONDS = 600
OVERRIDE_FILE = ".all-nighter/product.toml"   # in the team's project: names the product's kind and command by hand
ENV_ALLOWED = ("PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "TERM")
ENV_KEPT_WHEN_PASSED = ("PORT", "HOST", "BROWSER", "TERM", "COLUMNS", "LINES", "PYTHONPATH", "NODE_ENV")
ENV_SECRET_NAMES = demotests.SECRET_NAMES
ENV_BLOCKED_PREFIXES = ("RELATE_", "ANTHROPIC_", "GITHUB_", "GH_")

READY_SECONDS = 90         # a web product has this long to answer on its port (tests shorten it)
BUILD_SECONDS = 600        # a build step has this long
KEY_SECONDS = 10.0         # `found()` looks at git and the manifest files at most this often (tests shorten it)
WATCH_TICK = 1.0           # seconds between the idle watchdog's looks (tests shorten it)
OUTPUT_BUFFER = 64 * 1024  # bytes of the product's output held: the last of it
ERROR_LINES = 6            # lines of the product's output put in `error`
SCAN_FILE_MAX = 1024 * 1024        # bytes read of one file in the native-bridge scan
SCAN_TOTAL_MAX = 4 * 1024 * 1024   # bytes read in all
SCAN_FILES_MAX = 4000
SCAN_SUFFIXES = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".html", ".htm", ".vue", ".svelte", ".json"}
READER_JOIN = 2.0   # seconds a teardown waits for the output reader to end
SCAN_SKIP = {"node_modules", ".git", ".venv", "venv", "__pycache__", ".expo", "Pods", "ios", "android", ".next",
             "coverage", "dist", "build", "out", ".dart_tool", "target", ".all-nighter"}
NATIVE_MARKERS = ("window.electron", "window.__TAURI__", "@capacitor/")
NODE_TOOLS = ("node", "npm", "npx", "yarn", "pnpm", "bun")
SERVE_SCRIPTS = ("dev", "start", "preview", "serve")   # a fresh checkout has no build, so `dev` comes before `start`
STATIC_DIRS = (".", "public", "dist", "build", "out", "site")
ELECTRON_RENDERERS = ("dist/renderer", "dist", "build/renderer", "build", "out/renderer", "out", "renderer/dist",
                      "renderer/build", "src/renderer")
WEB_SCRIPTS = ("web", "dev", "start", "serve")
KEY_FILES = (OVERRIDE_FILE, "package.json", "Procfile", "Makefile", "makefile", "pyproject.toml", "pubspec.yaml", "app.json",
             "index.html", "tauri.conf.json", "src-tauri/tauri.conf.json", "capacitor.config.json", "capacitor.config.ts",
             "capacitor.config.js", "capacitor.config.mjs", "bin")


class LiveError(Exception):
    """One plain line."""


@dataclass(frozen=True)
class Found:
    kind: str            # one of KINDS
    how: str             # "static", "command" or "tool"
    argv: tuple          # "command": the start command's argv; "tool": the fixed program prefix
    static_dir: str      # "static": the built folder, relative to the product folder; else ""
    build: tuple         # a build step to run once before serving, else ()
    subdir: str          # the product folder relative to the git top ("" when the project is the git top)
    source: str          # where it was found
    name: str            # the tool's name for the prompt, or the product's name
    native_bridge: bool
    missing: str         # "" or the plain reason it cannot run here


# ---------------------------------------------------------------- environment and folders

def clean_env(extra: dict | None = None) -> dict:
    """The allow-listed environment of a started program: never a key, token, GitHub permission or the owner key's location."""
    env = {k: os.environ[k] for k in ENV_ALLOWED if k in os.environ}
    env.update({str(k): str(v) for k, v in (extra or {}).items()})
    out = {}
    for name, value in env.items():
        if name not in ENV_KEPT_WHEN_PASSED:
            upper = name.upper()
            if name.startswith(ENV_BLOCKED_PREFIXES) or upper.startswith(ENV_BLOCKED_PREFIXES):
                continue
            if any(s in upper for s in ENV_SECRET_NAMES):
                continue
        out[name] = value
    return out


def live_root() -> Path:
    """Where the throwaway checkouts live, made 0700 (`RELATE_PRODUCT_LIVE_DIR` overrides it, tests only)."""
    override = os.environ.get("RELATE_PRODUCT_LIVE_DIR")
    if override:
        root = Path(override)
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Caches" / "relate-hackathon" / "live"
    else:
        root = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "relate-hackathon" / "live"
    try:
        root.parent.mkdir(parents=True, exist_ok=True)
        if override:
            root.mkdir(parents=True, exist_ok=True, mode=0o700)
            if not hasattr(os, "getuid") or root.stat().st_uid == os.getuid():   # Windows has no uid
                root.chmod(0o700)
        else:
            os.close(demotests._open_lock_folder(root))   # made 0700; refused when a symlink, not ours or open to others
    except OSError as e:
        raise LiveError(f"the folder for the live product can't be made private: {e.strerror or e}") from None   # stand-in words (picks page)
    return root


def state_dir(copy_dir) -> Path:
    """`<copy>/live/`: this laptop only, never synced, never recorded."""
    return Path(copy_dir) / "live"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------- finding the product (reads files only)

def _read(path: Path, cap=1024 * 1024) -> str:
    try:
        with open(path, "rb") as f:
            return f.read(cap).decode("utf-8", errors="replace")
    except OSError:
        return ""


def _json(path: Path) -> dict:
    try:
        data = json.loads(_read(path))
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _top_and_sub(project: Path) -> tuple[Path, str]:
    top = demotests.checkout_of(project)
    try:
        sub = project.relative_to(top).as_posix()
    except ValueError:
        return project, ""
    return top, "" if sub == "." else sub


def _safe_rel(text) -> str:
    """A folder name from a file of the team's, kept inside the product folder, else ''."""
    if not isinstance(text, str) or not text.strip():
        return ""
    p = Path(text.strip())
    if p.is_absolute() or ".." in p.parts:
        return ""
    return p.as_posix().strip("/") or "."


def _scan_tree(root: Path, budget: list, skip: bool) -> bool:
    for base, dirs, names in os.walk(root, followlinks=False):
        if skip:
            dirs[:] = [d for d in dirs if d not in SCAN_SKIP and not d.startswith(".")]
        else:
            dirs[:] = [d for d in dirs if d != "node_modules"]
        for n in names:
            if Path(n).suffix.lower() not in SCAN_SUFFIXES:
                continue
            path = Path(base) / n
            if path.is_symlink():
                continue
            budget[1] += 1
            if budget[1] > SCAN_FILES_MAX or budget[0] >= SCAN_TOTAL_MAX:
                return False
            text = _read(path, min(SCAN_FILE_MAX, SCAN_TOTAL_MAX - budget[0]))
            budget[0] += len(text)
            if any(m in text for m in NATIVE_MARKERS):
                return True
    return False


def _scan_native(root: Path, static_dir: str = "") -> bool:
    """Whether the product's own source files (and its built folder) name a native bridge. Capped: a few MB, never `node_modules`."""
    budget = [0, 0]   # bytes read, files looked at
    if _scan_tree(root, budget, True):
        return True
    built = root / static_dir if static_dir and static_dir != "." else None
    return built is not None and built.is_dir() and _scan_tree(built, budget, False)


def base_sha(top: Path) -> str:
    """The commit of the project's main branch, or "". The ONE place that decides which branch that is, for `find` and the
    checkout alike: `main`, else `master`, else the branch `origin/HEAD` names, else `HEAD`."""
    refs = ["refs/heads/main", "refs/heads/master"]
    out = demotests._git(top, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD", timeout=20)
    if out is not None and out.returncode == 0 and out.stdout.strip():
        refs.append(out.stdout.strip())
    refs.append("HEAD")
    for ref in refs:
        out = demotests._git(top, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", timeout=20)
        if out is not None and out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    return ""


class _Ctx:
    """What `find` knows about the project folder."""

    def __init__(self, project: Path):
        self.dir = project
        self.top, self.subdir = _top_and_sub(project)
        self.pkg = _json(project / "package.json")
        self.scripts = self.pkg.get("scripts") if isinstance(self.pkg.get("scripts"), dict) else {}
        deps = {}
        for k in ("dependencies", "devDependencies"):
            if isinstance(self.pkg.get(k), dict):
                deps.update(self.pkg[k])
        self.deps = deps
        name = self.pkg.get("name")
        self.name = name.split("/")[-1] if isinstance(name, str) and name else project.name
        self._base = None   # the base commit, looked up once per `find`

    def file(self, rel: str) -> Path:
        return self.dir / rel

    def has(self, rel: str) -> bool:
        return (self.dir / rel).is_file()

    def built(self, rel: str) -> bool:
        """A built file that is in the working folder and committed on main: the product is served from the checkout of main only."""
        return self.has(rel) and self.on_main(rel)

    def on_main(self, rel: str) -> bool:
        """Whether `rel` (in the project folder) is in the project's main branch, the one `base_sha` decides; true outside git
        (the checkout refuses it later)."""
        top = self.top
        if not (top / ".git").exists():
            return True
        if self._base is None:
            self._base = base_sha(top) or ""
        if not self._base:
            return False
        path = (Path(self.subdir) / rel).as_posix() if self.subdir else rel
        out = demotests._git(top, "cat-file", "-e", f"{self._base}:{path}", timeout=20)
        return out is not None and out.returncode == 0

    def script(self, *names) -> str:
        for n in names:
            if isinstance(self.scripts.get(n), str) and self.scripts[n].strip():
                return n
        return ""


FLAG_TOOLS = ("vite", "astro", "expo")   # the programs that take their port by flag
_EXPO_WORD = re.compile(r"(?<![\w-])expo(?![\w-])")


def _last_command_tool(text: str) -> str:
    """"vite", "astro" or "expo" when the LAST simple command of `text` runs that program, else "". npm appends the extra
    arguments to the end of the script, so they reach that command and no other: the script is split on `&&`, `||`, `;`, `&`
    and `|` (not inside quotes), leading `NAME=value` words and the wrappers `cross-env`, `env`, `npx [--yes]`,
    `pnpm exec` and `yarn` are skipped, and a last command that is `concurrently`, `npm-run-all`, a subshell or anything
    else gets no flags."""
    text = text.replace("\\\n", " ")   # a backslash-newline continues the line
    if re.search(r"[`<>]|\$\(", text) or re.search(r"(^|\s)#", text):   # a `#` word starts a comment: npm's flags would land inside it
        return ""
    lex = shlex.shlex(text.replace("\n", ";"), posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    try:
        tokens = list(lex)
    except ValueError:
        return ""
    words = []
    for t in tokens:
        if t and set(t) <= set(";&|()"):   # an operator (quoted text never comes out this way: it has other characters)
            if "(" in t or ")" in t:
                words = ["("]   # a subshell: nothing in it is the script's last simple command
            else:
                words = []
        else:
            words.append(t)
    while words:
        w = words[0]
        name = Path(w).name
        if re.fullmatch(r"[A-Za-z_]\w*=.*", w):
            words.pop(0)
        elif name in ("cross-env", "cross-env-shell", "env", "npx", "yarn", "pnpm"):
            words.pop(0)
            while words and (words[0].startswith("-") or (name == "pnpm" and words[0] == "exec")):
                words.pop(0)
        else:
            break
    if not words:
        return ""
    name = Path(words[0]).name
    return name if name in FLAG_TOOLS else ""


def _first_word(argv) -> str:
    if len(argv) >= 3 and argv[0] in ("/bin/sh", "sh") and argv[1] == "-c":
        try:
            words = shlex.split(argv[2])
        except ValueError:
            words = argv[2].split()
        return Path(words[0]).name if words else ""
    return Path(argv[0]).name if argv else ""


def _missing(ctx: _Ctx, argv: tuple, build: tuple) -> str:
    if build and build[0] == "flutter" and not shutil.which("flutter"):
        return "the Flutter SDK isn't installed on this laptop"   # stand-in words (picks page)
    word = _first_word(argv)
    if word in NODE_TOOLS:
        if not shutil.which("node"):
            return "Node isn't installed on this laptop"   # stand-in words (picks page)
        if ctx.deps and not (ctx.dir / "node_modules").is_dir():
            return "its dependencies aren't installed in the project folder"   # stand-in words (picks page)
    elif word == "make" and not shutil.which("make"):
        return "make isn't installed on this laptop"   # stand-in words (picks page)
    elif word == "python3" and not shutil.which("python3"):
        return "Python isn't installed on this laptop"   # stand-in words (picks page)
    return ""


def _make(ctx: _Ctx, kind, how, source, name, argv=(), static_dir="", build=()) -> Found:
    argv = tuple(argv)
    build = tuple(build)
    missing = _missing(ctx, argv, build)
    native = _scan_native(ctx.dir, static_dir if how == "static" else "")
    return Found(kind=kind, how=how, argv=argv, static_dir=static_dir, build=build, subdir=ctx.subdir,
                 source=source, name=name or ctx.name, native_bridge=native, missing=missing)


def _override(ctx: _Ctx):
    path = ctx.file(OVERRIDE_FILE)
    if not path.is_file():
        return None
    try:
        data = tomllib.loads(_read(path))
    except tomllib.TOMLDecodeError:
        return None
    kind, run, static = data.get("kind"), data.get("run"), _safe_rel(data.get("static"))
    if kind not in KINDS:
        return None
    if isinstance(run, list) and run and all(isinstance(w, str) and w for w in run):
        if kind == "cli":
            name = Path(run[-1]).stem if len(run) > 1 else Path(run[0]).name
            return _make(ctx, kind, "tool", OVERRIDE_FILE, name, argv=run)
        return _make(ctx, kind, "command", OVERRIDE_FILE, ctx.name, argv=run)
    if static and kind != "cli" and ctx.built(f"{static}/index.html" if static != "." else "index.html"):
        return _make(ctx, kind, "static", OVERRIDE_FILE, ctx.name, static_dir=static)
    return None


def _static_of(ctx: _Ctx, *dirs) -> str:
    for d in dirs:
        if ctx.built(f"{d}/index.html" if d != "." else "index.html"):
            return d
    return ""


def _npm_run(script: str) -> tuple:
    return ("npm", "run", script)


def _expo_or_rn_web(ctx: _Ctx):
    expo = "expo" in ctx.deps or isinstance(_json(ctx.file("app.json")).get("expo"), dict)
    if not (expo or "react-native" in ctx.deps):
        return None
    if expo and ctx.built("dist/index.html"):
        return _make(ctx, "phone-web", "static", "dist/index.html (Expo web build)", ctx.name, static_dir="dist")
    if "web" in ctx.scripts and isinstance(ctx.scripts["web"], str):
        return _make(ctx, "phone-web", "command", 'package.json "web" script', ctx.name, argv=_npm_run("web"))
    if expo and "react-native-web" in ctx.deps:
        return _make(ctx, "phone-web", "command", "Expo with react-native-web", ctx.name,
                     argv=("npx", "expo", "start", "--web"))
    return None


def _flutter(ctx: _Ctx):
    pubspec = _read(ctx.file("pubspec.yaml"))
    if not pubspec or not re.search(r"^\s*flutter\s*:", pubspec, re.M) or not ctx.file("web").is_dir():
        return None
    m = re.search(r"^name\s*:\s*([A-Za-z0-9_]+)", pubspec, re.M)
    name = m.group(1) if m else ctx.dir.name
    built = ctx.built("build/web/index.html")
    if shutil.which("flutter"):
        return _make(ctx, "phone-web", "static", "web/ folder (Flutter web build)", name,
                     static_dir="build/web", build=("flutter", "build", "web"))
    if built:
        return _make(ctx, "phone-web", "static", "build/web/index.html (Flutter web build)", name, static_dir="build/web")
    return _make(ctx, "phone-web", "static", "web/ folder (Flutter web build)", name, static_dir="build/web",
                 build=("flutter", "build", "web"))


def _electron(ctx: _Ctx):
    if "electron" not in ctx.deps:
        return None
    for d in ELECTRON_RENDERERS:
        if ctx.built(f"{d}/index.html"):
            return _make(ctx, "desktop-web", "static", f"{d}/index.html (Electron renderer)", ctx.name, static_dir=d)
    for n in ("dev:renderer", "start:renderer", "renderer", "dev:web", "web", "dev", "serve"):
        text = ctx.scripts.get(n)
        if isinstance(text, str) and "electron" not in text:
            return _make(ctx, "desktop-web", "command", f'package.json "{n}" script (Electron renderer)', ctx.name,
                         argv=_npm_run(n))
    return None


def _tauri(ctx: _Ctx):
    for rel in ("src-tauri/tauri.conf.json", "tauri.conf.json"):
        if not ctx.has(rel):
            continue
        conf = _json(ctx.file(rel))
        build = conf.get("build") if isinstance(conf.get("build"), dict) else {}
        base = Path(rel).parent
        dist = build.get("frontendDist", build.get("distDir"))
        if isinstance(dist, str) and "://" not in dist:
            folder = os.path.normpath(base / dist)
            sub = _safe_rel(folder)
            if sub and ctx.built(f"{sub}/index.html"):
                return _make(ctx, "desktop-web", "static", f"{rel} build.frontendDist (Tauri)", ctx.name, static_dir=sub)
        line = build.get("beforeDevCommand")
        if isinstance(line, dict):
            line = line.get("script")
        if isinstance(line, str) and line.strip():
            return _make(ctx, "desktop-web", "command", f"{rel} build.beforeDevCommand (Tauri)", ctx.name,
                         argv=("/bin/sh", "-c", line))
        return None
    return None


def _capacitor(ctx: _Ctx):
    for rel in ("capacitor.config.json", "capacitor.config.ts", "capacitor.config.js", "capacitor.config.mjs"):
        if not ctx.has(rel):
            continue
        text = _read(ctx.file(rel))
        web = _json(ctx.file(rel)).get("webDir") if rel.endswith(".json") else None
        if not isinstance(web, str):
            m = re.search(r"""webDir\s*:\s*['"]([^'"]+)['"]""", text)
            web = m.group(1) if m else None
        web = _safe_rel(web)
        if web and ctx.built(f"{web}/index.html"):
            return _make(ctx, "phone-web", "static", f"{rel} webDir (Capacitor)", ctx.name, static_dir=web)
        script = ctx.script("web", "start", "dev", "serve")
        if script:
            return _make(ctx, "phone-web", "command", f'package.json "{script}" script (Capacitor)', ctx.name,
                         argv=_npm_run(script))
        return None
    return None


def _app_web(ctx: _Ctx):
    for rule in (_expo_or_rn_web, _flutter, _electron, _tauri, _capacitor):
        found = rule(ctx)
        if found:
            return found
    return None


def _procfile_web(ctx: _Ctx) -> str:
    for line in _read(ctx.file("Procfile")).splitlines():
        m = re.match(r"^web\s*:\s*(.+)$", line.strip())
        if m:
            return m.group(1).strip()
    return ""


def _make_target(ctx: _Ctx, *names) -> str:
    text = _read(ctx.file("Makefile")) or _read(ctx.file("makefile"))
    for n in names:
        if re.search(rf"^{re.escape(n)}\s*:", text, re.M):
            return n
    return ""


def _website(ctx: _Ctx):
    for n in SERVE_SCRIPTS:
        text = ctx.scripts.get(n)
        if isinstance(text, str) and text.strip() and not re.search(r"electron|tauri|react-native|expo run", text):
            return _make(ctx, "website", "command", f'package.json "{n}" script', ctx.name, argv=_npm_run(n))
    line = _procfile_web(ctx)
    if line:
        return _make(ctx, "website", "command", "Procfile web: line", ctx.name, argv=("/bin/sh", "-c", line))
    target = _make_target(ctx, "serve", "start", "dev")
    if target:
        return _make(ctx, "website", "command", f"Makefile {target} target", ctx.name, argv=("make", "-s", target))
    folder = _static_of(ctx, *STATIC_DIRS)
    if folder:
        where = "index.html" if folder == "." else f"{folder}/index.html"
        return _make(ctx, "website", "static", where, ctx.name, static_dir=folder)
    return None


def _tool_py(ctx: _Ctx):
    try:
        data = tomllib.loads(_read(ctx.file("pyproject.toml")))
    except tomllib.TOMLDecodeError:
        return None
    project = data.get("project") if isinstance(data.get("project"), dict) else {}
    scripts = project.get("scripts") if isinstance(project.get("scripts"), dict) else {}
    ok = {n: t for n, t in scripts.items() if isinstance(n, str) and isinstance(t, str)
          and re.fullmatch(r"[A-Za-z0-9_.-]+", n)
          and re.fullmatch(r"[A-Za-z_][\w.]*:[A-Za-z_][\w.]*", t.split("[")[0].strip())}
    if not ok:
        return None
    pname = project.get("name") if isinstance(project.get("name"), str) else ""
    name = pname if pname in ok else next(iter(ok))
    module, func = ok[name].split("[")[0].strip().split(":")
    paths = []
    for rel in ("src", "."):
        if rel == "." or (ctx.dir / rel).is_dir():
            paths.append(rel)
    if ctx.subdir:   # the git top is a folder above the product folder
        up = "/".join([".."] * len(Path(ctx.subdir).parts))
        paths += [f"{up}/src", up]
    code = (f"import sys; sys.path[:0] = {paths!r}; import {module} as m; "
            f"sys.argv[0] = {name!r}; sys.exit(m.{func}())")
    python = ".venv/bin/python" if (ctx.dir / ".venv" / "bin" / "python").exists() else "python3"
    return _make(ctx, "cli", "tool", f"pyproject [project.scripts] {name}", name, argv=(python, "-c", code))


def _tool_node(ctx: _Ctx):
    bins = ctx.pkg.get("bin")
    if isinstance(bins, str) and bins:
        bins = {ctx.name: bins}
    if not isinstance(bins, dict):
        return None
    ok = {n: f for n, f in bins.items() if isinstance(n, str) and isinstance(f, str) and f and _safe_rel(f)}
    if not ok:
        return None
    name = ctx.name if ctx.name in ok else next(iter(ok))
    return _make(ctx, "cli", "tool", f'package.json "bin" {name}', name, argv=("node", _safe_rel(ok[name])))


def _tool_bin(ctx: _Ctx):
    folder = ctx.dir / "bin"
    try:
        files = [p for p in folder.iterdir() if p.is_file() and not p.name.startswith(".") and os.access(p, os.X_OK)]
    except OSError:
        return None
    if len(files) != 1:
        return None
    return _make(ctx, "cli", "tool", f"bin/{files[0].name}", files[0].name, argv=(f"./bin/{files[0].name}",))


def _cli(ctx: _Ctx):
    found = _tool_node(ctx) or _tool_py(ctx)
    if found:
        return found
    if _make_target(ctx, "run"):
        # no typed words: the terminal refuses them when argv[0] == "make"
        return _make(ctx, "cli", "tool", "Makefile run target", "make run", argv=("make", "-s", "run"))
    return _tool_bin(ctx)


def find(project):
    """The team's product in its project folder, or None. Reads files only; runs nothing."""
    try:
        folder = Path(project).resolve()
    except (OSError, RuntimeError):
        return None
    if not folder.is_dir():
        return None
    ctx = _Ctx(folder)
    for rule in (_override, _app_web, _website, _cli):
        found = rule(ctx)
        if found:
            return found
    return None


# ---------------------------------------------------------------- the static page server

_TYPES = {".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css", ".html": "text/html",
          ".htm": "text/html", ".json": "application/json", ".svg": "image/svg+xml", ".wasm": "application/wasm",
          ".map": "application/json", ".txt": "text/plain", ".ico": "image/x-icon", ".webmanifest": "application/manifest+json"}


def _static_handler(root: Path):
    real_root = os.path.realpath(root)

    def inside(real: str) -> bool:
        return real == real_root or real.startswith(real_root + os.sep)

    class Handler(BaseHTTPRequestHandler):
        server_version = "live-static"
        sys_version = ""

        def log_message(self, *args):   # nothing a person typed or a page asked for goes to the page server's log
            return None

        def _file(self):
            try:
                raw = unquote(urlsplit(self.path).path, errors="strict")
            except (UnicodeError, ValueError):
                return None
            if "\x00" in raw or "\\" in raw:
                return None
            parts = [s for s in raw.split("/") if s not in ("", ".")]
            if any(s.startswith(".") for s in parts):   # `..` and every dotfile
                return None
            real = os.path.realpath(os.path.join(real_root, *parts))
            if not inside(real):
                return None
            if os.path.isdir(real):
                real = os.path.realpath(os.path.join(real, "index.html"))
            elif not os.path.exists(real) and not (parts and "." in parts[-1]):
                real = os.path.realpath(os.path.join(real_root, "index.html"))
            if inside(real) and os.path.isfile(real):
                return real
            return None

        def _serve(self, head):
            path = self._file()
            if path is None:
                body = b"not found\n"
                self.send_response(404)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self._common()
                if not head:
                    self.wfile.write(body)
                return
            ext = os.path.splitext(path)[1].lower()
            ctype = _TYPES.get(ext) or mimetypes.guess_type(path)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/json", "image/svg+xml"):
                ctype += "; charset=utf-8"
            try:
                f = open(path, "rb")
            except OSError:
                self.send_error(404)
                return
            with f:
                size = os.fstat(f.fileno()).st_size
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(size))
                self._common()
                if not head:
                    shutil.copyfileobj(f, self.wfile)

        def _common(self):
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Connection", "close")
            self.end_headers()

        def do_GET(self):
            self._serve(False)

        def do_HEAD(self):
            self._serve(True)

        def _no(self):
            self.send_response(405)
            self.send_header("Allow", "GET, HEAD")
            self.send_header("Content-Length", "0")
            self._common()

        do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _no

    return Handler


# ---------------------------------------------------------------- the runner

def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _answers_http(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=2) as s:
            s.settimeout(3)
            s.sendall(b"GET / HTTP/1.0\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
            return s.recv(5).startswith(b"HTTP/")
    except OSError:
        return False


def _tail(buf: bytearray, lines=ERROR_LINES) -> str:
    text = demotests.clean_output(bytes(buf))
    return "\n".join(text.splitlines()[-lines:])


def _group_gone(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
    except (ProcessLookupError, PermissionError):   # macOS says Permission denied for a group of zombies
        return True
    return False


def _wait_group_gone(pgid: int, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while True:
        if _group_gone(pgid):
            return True
        if time.monotonic() >= end:
            return False
        time.sleep(0.02)


def _stop_group_confirmed(proc) -> None:
    """SIGTERM to the whole group, waits up to `GROUP_GRACE` (3 s) for the group to be gone, SIGKILL, waits up to `GROUP_HARD`
    (5 s) more, then returns: at most about 8 s, so a stop cannot hang forever. The leader, the shell, can exit while the
    program it started is still shutting down; waiting for the leader alone is not enough. It blocks, so it runs on a
    worker (`LiveRunner._reap`), never on a request thread."""
    pgid = proc.pid
    try:
        os.killpg(pgid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        pass
    end = time.monotonic() + GROUP_GRACE
    try:
        proc.wait(timeout=GROUP_GRACE)   # reaps the leader, so it is not a zombie holding the group
    except subprocess.TimeoutExpired:
        pass
    _wait_group_gone(pgid, max(0.0, end - time.monotonic()))
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    end = time.monotonic() + GROUP_HARD
    try:
        proc.wait(timeout=GROUP_HARD)
    except subprocess.TimeoutExpired:
        pass
    _wait_group_gone(pgid, max(0.0, end - time.monotonic()))


class LiveRunner:
    """One per page server: finds the product, makes the throwaway checkout, runs a web product and keeps the one-per-laptop lock."""

    def __init__(self, copy_dir, project):
        self.copy_dir = Path(copy_dir)
        self.copy = self.copy_dir
        self.project = Path(project) if project is not None else None   # a page server started without `--project` has none
        self._mu = threading.RLock()
        self._found = None
        self._found_key = None
        self._key_at = 0.0
        self._running = False
        self._starting = False
        self._url = None
        self._error = ""
        self._since = None
        self._live_at = None
        self._live_shows = None
        self._proc = None
        self._server = None
        self._lock_fd = None
        self._thread = None
        self._cancel = threading.Event()
        self._last = time.monotonic()
        self._closed = False
        self._watch = None
        self._buf = bytearray()
        self._checkout_mu = threading.Lock()
        self._cv = threading.Condition(self._mu)   # a start waits on it for an earlier run's teardown to finish
        self._reaping = 0                          # teardowns still going on (under `_mu`)
        self._reapers = []

    # ---- finding

    def _key(self):
        out = demotests._git(self.project, "rev-parse", "HEAD", timeout=20)
        head = out.stdout.strip() if out is not None and out.returncode == 0 else ""
        base = base_sha(_top_and_sub(self.project)[0])   # `find` reads the project's main branch, so a commit that moves it changes the key
        stats = []
        for rel in KEY_FILES:
            try:
                st = (self.project / rel).stat()
                stats.append((rel, st.st_mtime_ns, st.st_size))
            except OSError:
                pass
        return head, base, tuple(stats)

    def found(self, fresh: bool = False):
        """What `find` says, kept: git's HEAD and the manifest files (`KEY_FILES`) are looked at again at most every
        `KEY_SECONDS`, or at once with `fresh=True` (Run and the terminal's ready step ask for it). The git call is made
        outside the runner's lock, and no caller may hold the lock when it calls this, so nothing waits on git while it
        holds the runner."""
        with self._mu:
            if not fresh and self._found_key is not None and time.monotonic() - self._key_at < KEY_SECONDS:
                return self._found
        if self.project is None:
            return None
        key = self._key()
        with self._mu:
            self._key_at = time.monotonic()
            if self._found_key == key:
                return self._found
        found = find(self.project)
        with self._mu:
            self._found = found
            self._found_key = key
            self._write_state()
            return self._found

    # ---- state.json

    def _found_dict(self):
        f = self._found
        if f is None:
            return None
        return {"kind": f.kind, "how": f.how, "source": f.source, "name": f.name, "frame": FRAME_OF[f.kind],
                "missing": f.missing}

    def _write_state(self):
        path = state_dir(self.copy) / "state.json"
        found = self._found_dict()
        found_at = _now()
        try:
            old = json.loads(path.read_text(encoding="utf-8"))
            before = old.get("found")
            same = (before is None and found is None) or (
                isinstance(before, dict) and found is not None
                and all(before.get(k) == found.get(k) for k in ("kind", "source", "name")))
            if same and isinstance(old.get("found_at"), str):
                found_at = old["found_at"]
        except (OSError, ValueError, AttributeError):
            pass
        body = {"found": found, "found_at": found_at, "live_at": self._live_at, "live_shows": self._live_shows}
        try:
            _atomic_write(path, json.dumps(body, indent=2) + "\n")
        except OSError:
            pass   # a state file that cannot be written is not worth stopping the product for

    def mark_live(self) -> None:
        """A tool's first run has started (the terminal calls it): `live_at` is set in state.json."""
        f = self.found()   # asks git, so before the lock
        with self._mu:
            if f is not None and self._live_at is None:
                self._live_at = _now()
                self._live_shows = SHOWS[f.kind]
                self._write_state()

    # ---- the throwaway checkout

    def _base_sha(self, top: Path) -> str:
        sha = base_sha(top)
        if not sha:
            raise LiveError("the project has no commit to run yet")   # stand-in words (picks page)
        return sha

    def checkout(self) -> Path:
        """The throwaway worktree of the project's main branch (made on demand, detached); returns worktree/subdir."""
        if self.project is None:
            raise LiveError("there is no project folder to run the product from")   # stand-in words (picks page)
        project = self.project.resolve()
        top, sub = _top_and_sub(project)
        if demotests._git(top, "rev-parse", "--git-dir", timeout=20) is None or not (top / ".git").exists():
            raise LiveError("the project isn't in a git folder, so there is no main branch to run")   # stand-in words (picks page)
        root = live_root()
        wt = root / hashlib.sha256(str(top.resolve()).encode("utf-8")).hexdigest()[:16]
        with self._checkout_mu:
            fd = os.open(root / (wt.name + ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
            try:
                oscompat.flock(fd, oscompat.LOCK_EX)
                sha = self._base_sha(top)
                self._fresh_worktree(top, root, wt, sha)
            finally:
                os.close(fd)
        product = wt / sub if sub else wt
        if not product.is_dir():
            raise LiveError("the product's folder isn't on the main branch yet")   # stand-in words (picks page)
        self._link(project, product, top, wt)
        return product

    def _fresh_worktree(self, top: Path, root: Path, wt: Path, sha: str) -> None:
        if wt.exists():
            out = demotests._git(wt, "rev-parse", "HEAD", timeout=20)
            if out is not None and out.returncode == 0 and out.stdout.strip() == sha:
                return
            # the throwaway folder under live_root, which nobody edits: `--force` is allowed here and nowhere else
            if wt.parent.resolve() != root.resolve():
                raise LiveError("the throwaway folder is not where it should be")   # stand-in words (picks page)
            demotests._git(top, "worktree", "remove", "--force", str(wt), timeout=60)
            if wt.exists():
                shutil.rmtree(wt, ignore_errors=True)
            demotests._git(top, "worktree", "prune", timeout=30)
        out = demotests._git(top, "-c", "core.hooksPath=/dev/null", "worktree", "add", "--detach", str(wt), sha,
                             timeout=300)
        if out is None or out.returncode != 0:
            why = (out.stderr.strip().splitlines() or ["git did not answer"])[-1] if out is not None else "git did not answer"
            raise LiveError(f"the checkout of the main branch failed: {why}")   # stand-in words (picks page)

    def _link(self, project: Path, product: Path, top: Path, wt: Path) -> None:
        pairs = [(project / "node_modules", product / "node_modules")]
        if top != project:
            pairs.append((top / "node_modules", wt / "node_modules"))
        f = self._found
        if f is not None and f.argv and f.argv[0].startswith(".venv/"):
            pairs.append((project / ".venv", product / ".venv"))
        for src, dst in pairs:
            if src.is_dir() and not os.path.lexists(dst):
                try:
                    os.symlink(src, dst)
                except OSError:
                    pass

    # ---- running

    def state(self) -> dict:
        """Answers at once: a product found dead is handed to a worker to tear down, never torn down here."""
        with self._mu:
            self._check_alive()
            return {"running": self._running, "starting": self._starting, "url": self._url, "error": self._error,
                    "elsewhere": self._elsewhere(), "since": self._since}

    def _elsewhere(self) -> bool:
        if self._lock_fd is not None or self._running or self._starting or self._reaping:
            return False
        try:
            fd = os.open(live_root() / "running.lock", os.O_RDWR | os.O_CREAT, 0o600)
        except (OSError, LiveError):
            return False
        try:
            oscompat.flock(fd, oscompat.LOCK_EX | oscompat.LOCK_NB)
        except OSError:
            return True
        finally:
            os.close(fd)
        return False

    def _take_lock(self) -> bool:
        try:
            fd = os.open(live_root() / "running.lock", os.O_RDWR | os.O_CREAT, 0o600)
        except (OSError, LiveError):
            return False
        try:
            oscompat.flock(fd, oscompat.LOCK_EX | oscompat.LOCK_NB)
        except OSError:
            os.close(fd)
            return False
        self._lock_fd = fd
        return True

    def _release_lock(self) -> None:
        if self._lock_fd is not None:
            try:
                os.close(self._lock_fd)   # closing the file lets the lock go
            except OSError:
                pass
            self._lock_fd = None

    def start(self) -> dict:
        """Returns at once. Everything slow (waiting for an earlier run's teardown, the checkout, a build, the start of the
        product) is done by a worker thread; the answer is `starting: True` and the page polls `state()`. What is wrong
        for certain from the files alone (nothing found, `missing`, another page server running one) is answered in the call."""
        with self._mu:
            if self._running or self._starting:
                self._last = time.monotonic()
                return self.state()
        found = self.found(fresh=True)   # a find result up to `KEY_SECONDS` old is not trusted for a run; asks git, outside the lock
        with self._mu:
            if self._running or self._starting:
                self._last = time.monotonic()
                return self.state()
            self._error = ""
            if found is None:
                self._error = "no product was found in the project"   # stand-in words (picks page)
                return self.state()
            if found.missing:
                self._error = found.missing[0].upper() + found.missing[1:]   # stand-in words (picks page)
                return self.state()
            if found.how != "tool" and not self._reaping and not self._take_lock():
                return self.state()   # `elsewhere` says another page server runs a product
            self._starting = True
            self._last = time.monotonic()
            self._cancel = threading.Event()
            self._buf = bytearray()
            thread = threading.Thread(target=self._launch, args=(found, self._cancel, self._buf), daemon=True)
            self._thread = thread
            thread.start()
            if self._watch is None and found.how != "tool":
                self._watch = threading.Thread(target=self._watchdog, daemon=True)
                self._watch.start()
            return self.state()

    def _launch(self, found: Found, cancel: threading.Event, buf=None) -> None:
        buf = self._buf if buf is None else buf   # the output buffer of THIS run: a late cancelled launch never writes into the next run's
        try:
            with self._cv:   # an earlier run's group is gone (and its lock let go) before this one starts anything
                self._cv.wait_for(lambda: not self._reaping or cancel.is_set())
                if cancel.is_set() or cancel is not self._cancel:
                    return
                if found.how != "tool" and self._lock_fd is None and not self._take_lock():
                    self._starting = False   # `elsewhere` says another page server runs a product
                    return
            product = self.checkout()
            if cancel.is_set():
                return
            if found.how == "tool":
                self._up(None, found, cancel)
                return
            if found.build:
                self._build(found, product, cancel, buf)
            if cancel.is_set():
                return
            if found.how == "static":
                self._serve_static(found, product, cancel)
            else:
                self._run_command(found, product, cancel, buf)
        except LiveError as e:
            self._fail(str(e), cancel)
        except Exception as e:   # one plain line, never a trace on the page
            self._fail(f"the product could not be started: {type(e).__name__}", cancel)   # stand-in words (picks page)

    def _spawn(self, argv, cwd, env, buf):
        proc = subprocess.Popen(list(argv), cwd=str(cwd), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, start_new_session=True, env=env)

        def drain():
            """The reader owns the pipe: it is the only one that closes it, when the output ends (so a descriptor number it is
            reading is never closed under it and reused by something else)."""
            try:
                fd = proc.stdout.fileno()
                while True:
                    try:
                        chunk = os.read(fd, 65536)
                    except OSError:
                        return
                    if not chunk:
                        return
                    buf.extend(chunk)
                    if len(buf) > OUTPUT_BUFFER:
                        del buf[:-OUTPUT_BUFFER]
            finally:
                try:
                    proc.stdout.close()
                except OSError:
                    pass

        reader = threading.Thread(target=drain, daemon=True)
        proc.reader = reader
        reader.start()
        return proc

    def _build(self, found: Found, product: Path, cancel, buf=None) -> None:
        buf = self._buf if buf is None else buf
        try:
            proc = self._spawn(found.build, product, clean_env(), buf)
        except OSError as e:
            raise LiveError(f"the build step couldn't start: {e.strerror or e}") from None   # stand-in words (picks page)
        with self._mu:
            if cancel.is_set() or cancel is not self._cancel:   # a launch that Stop cancelled starts nothing for a later run
                demotests._kill_group(proc)
                return
            self._proc = proc
        deadline = time.monotonic() + BUILD_SECONDS
        while proc.poll() is None:
            if cancel.is_set():
                return
            if time.monotonic() > deadline:
                demotests._stop_group(proc)
                raise LiveError("the build step took too long")   # stand-in words (picks page)
            time.sleep(0.1)
        time.sleep(0.05)
        code = proc.returncode
        with self._mu:
            if self._proc is proc:   # a launch that Stop cancelled may be late: it never untracks a later run's process
                self._proc = None
        demotests._kill_group(proc)
        if code != 0:
            raise LiveError("the build step failed: " + _tail(buf))   # stand-in words (picks page)

    def _serve_static(self, found: Found, product: Path, cancel) -> None:
        # only the throwaway checkout of main is served, never the team's working folder, and never a built folder that is a
        # link leading out of the checkout
        folder = product / found.static_dir if found.static_dir not in ("", ".") else product
        real, base = os.path.realpath(folder), os.path.realpath(product)
        if not (real == base or real.startswith(base + os.sep)):
            raise LiveError("the built folder leads outside the project, so it isn't shown")   # stand-in words (picks page)
        if not os.path.isfile(os.path.join(real, "index.html")):
            raise LiveError("the built folder isn't on the main branch")   # stand-in words (picks page)
        folder = Path(real)
        server = ThreadingHTTPServer(("127.0.0.1", 0), _static_handler(folder))
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()
        with self._mu:
            if cancel.is_set() or cancel is not self._cancel:
                server.shutdown()
                server.server_close()
                return
            self._server = server
        self._up(f"http://127.0.0.1:{server.server_address[1]}/", found, cancel)

    def _command_argv(self, found: Found, product: Path, port: int) -> tuple:
        argv = tuple(found.argv)
        script_text = None
        if argv[:2] == ("npm", "run") and len(argv) >= 3:
            script = _json(product / "package.json").get("scripts")
            script_text = script.get(argv[2]) if isinstance(script, dict) else None
            script_text = script_text if isinstance(script_text, str) else ""
        tool = _last_command_tool(script_text if script_text is not None else shlex.join(argv))
        if tool and argv[0] != "/bin/sh":
            flags = ("--port", str(port))
            if tool != "expo":   # Vite ignores `PORT`: the port, the address and "no other port" go by flag; `astro` has no strict-port flag
                flags += ("--host", "127.0.0.1") + (("--strictPort",) if tool == "vite" else ())
            argv += (("--",) if argv[0] == "npm" else ()) + flags
        return argv

    def _mentions_expo(self, found: Found, product: Path) -> bool:
        """Whether `expo` is a whole word of the start command or of the npm script it runs (`export` is not)."""
        words = " ".join(found.argv)
        if tuple(found.argv[:2]) == ("npm", "run") and len(found.argv) >= 3:
            script = _json(product / "package.json").get("scripts")
            text = script.get(found.argv[2]) if isinstance(script, dict) else None
            words += " " + (text if isinstance(text, str) else "")
        return bool(_EXPO_WORD.search(words))

    def _run_command(self, found: Found, product: Path, cancel, buf=None) -> None:
        buf = self._buf if buf is None else buf
        port = _free_port()
        argv = self._command_argv(found, product, port)
        env = clean_env({"PORT": str(port), "HOST": "127.0.0.1", "BROWSER": "none", "CI": "1"} if self._mentions_expo(found, product) else
                        {"PORT": str(port), "HOST": "127.0.0.1", "BROWSER": "none"})
        try:
            proc = self._spawn(argv, product, env, buf)
        except OSError as e:
            raise LiveError(f"the start command couldn't run: {e.strerror or e}") from None   # stand-in words (picks page)
        with self._mu:
            if cancel.is_set() or cancel is not self._cancel:
                demotests._kill_group(proc)
                return
            self._proc = proc
        deadline = time.monotonic() + READY_SECONDS
        while True:
            if cancel.is_set():
                return
            if _answers_http(port):
                break
            if proc.poll() is not None:
                time.sleep(0.2)
                raise LiveError("the product stopped before it answered: " + _tail(buf))   # stand-in words (picks page)
            if time.monotonic() > deadline:
                raise LiveError(f"the product didn't answer within {READY_SECONDS} seconds: " + _tail(buf))   # stand-in words (picks page)
            time.sleep(0.1)
        self._up(f"http://127.0.0.1:{port}/", found, cancel)

    def _up(self, url, found: Found, cancel: threading.Event) -> None:
        """The launch is ready. `cancel` is the event of the run this launch belongs to (captured when it started): a launch that
        Stop cancelled never marks a later run as running, whatever `self._cancel` is by now."""
        with self._mu:
            if cancel.is_set() or cancel is not self._cancel:
                return
            self._running = True
            self._starting = False
            self._url = url
            self._since = _now()
            self._last = time.monotonic()
            if found.how != "tool" and self._live_at is None:
                self._live_at = _now()
                self._live_shows = SHOWS[found.kind]
            self._write_state()

    def _fail(self, message: str, cancel) -> None:
        with self._mu:
            if cancel.is_set() or cancel is not self._cancel:
                return
            cancel.set()
            bundle = self._detach()
            self._error = message   # stand-in words (picks page)
        self._reap_async(bundle)

    def _detach(self):
        """Everything the runner started is let go of in the books: the state is 'not running' at once. Returns what must
        still be stopped (None when there is nothing); `_reap_async` does that on a worker. The caller holds `_mu`."""
        proc, server, lock_fd = self._proc, self._server, self._lock_fd
        self._proc = self._server = None
        self._lock_fd = None
        self._running = self._starting = False
        self._url = None
        self._since = None
        self._live_at = None
        self._live_shows = None
        if self._found_key is not None:
            self._write_state()
        if proc is None and server is None and lock_fd is None:
            return None
        self._reaping += 1
        return proc, server, lock_fd

    def _reap_async(self, bundle) -> None:
        if bundle is None:
            return
        thread = threading.Thread(target=self._reap, args=(bundle,), daemon=True)
        with self._mu:
            self._reapers = [t for t in self._reapers if t.is_alive()] + [thread]
        thread.start()

    def _reap(self, bundle) -> None:
        """The slow half of a stop, on a worker: the group goes (confirmed), the static server shuts, then the lock is let go."""
        proc, server, lock_fd = bundle
        try:
            if proc is not None:
                try:
                    _stop_group_confirmed(proc)
                finally:
                    demotests._kill_group(proc)
                    reader = getattr(proc, "reader", None)
                    if reader is not None:
                        reader.join(READER_JOIN)   # the reader closes the pipe itself once the group is gone; a grandchild that still holds it is left to it
            if server is not None:
                server.shutdown()
                server.server_close()
        finally:
            if lock_fd is not None:
                try:
                    os.close(lock_fd)   # closing the file lets the lock go
                except OSError:
                    pass
            with self._cv:
                self._reaping -= 1
                self._cv.notify_all()

    def _check_alive(self) -> None:
        """A product that died by itself is noticed. The caller holds `_mu`; the clean-up is handed to a worker."""
        if self._running and self._proc is not None and self._proc.poll() is not None:
            tail = _tail(self._buf)
            self._cancel.set()
            bundle = self._detach()
            self._error = "the product stopped by itself" + (": " + tail if tail else "")   # stand-in words (picks page)
            self._reap_async(bundle)

    def touch(self) -> None:
        self._last = time.monotonic()

    def _watchdog(self) -> None:
        while not self._closed:
            time.sleep(WATCH_TICK)
            with self._mu:
                if self._closed:
                    return
                self._check_alive()
                running_web = self._running and self._lock_fd is not None
                idle = time.monotonic() - self._last > IDLE_SECONDS
            if running_web and idle:
                self.stop("idle")

    def stop(self, why: str = "") -> None:
        """Returns at once. The run is marked stopped (`state()` says not running from this call on) and its launch is
        cancelled; the whole process group is then stopped on a worker: SIGTERM, up to `GROUP_GRACE` (3 s) for the group to
        go, SIGKILL, up to `GROUP_HARD` (5 s) more, then the static server shuts and the lock is let go. A run started
        meanwhile waits for that on its own worker, never on the caller's thread. Nothing of the team's is removed."""
        with self._mu:
            self._cancel.set()
            bundle = self._detach()
            self._error = ""
        self._reap_async(bundle)

    def close(self) -> None:
        """The page server shuts down: everything this runner started stops, and this call waits (bounded, about
        `GROUP_GRACE` + `GROUP_HARD` + 2 seconds for each teardown, 15 for a launch) until it has. Nothing of the team's is removed."""
        self._closed = True
        self.stop("closed")
        with self._mu:
            thread, reapers = self._thread, list(self._reapers)
        if thread is not None and thread is not threading.current_thread():
            thread.join(15)
        for t in reapers:
            if t is not threading.current_thread():
                t.join(GROUP_GRACE + GROUP_HARD + 2)
