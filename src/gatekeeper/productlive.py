"""The live frame's product finding and runner (docs/product-live.md, "Finding the product and running it"): `find` looks at the
team's project and says which product it is and how it runs, `LiveRunner` runs it in a throwaway checkout of main on this
laptop only. The names and words below are the contract in docs/product-live.md; the finding and the running are not built yet."""

import os
import sys
from dataclasses import dataclass
from pathlib import Path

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


def find(project):
    """Not built yet: finds nothing."""
    return None


def clean_env(extra: dict | None = None) -> dict:
    """The allow-listed environment of a started program: never a key, token, GitHub permission or the owner key's location."""
    env = {k: os.environ[k] for k in ENV_ALLOWED if k in os.environ}
    env.update(extra or {})
    return env


def live_root() -> Path:
    """Where the throwaway checkouts live, made 0700 (`RELATE_PRODUCT_LIVE_DIR` overrides it, tests only)."""
    override = os.environ.get("RELATE_PRODUCT_LIVE_DIR")
    if override:
        root = Path(override)
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Caches" / "relate-hackathon" / "live"
    else:
        root = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "relate-hackathon" / "live"
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    return root


def state_dir(copy_dir) -> Path:
    """`<copy>/live/`: this laptop only, never synced, never recorded."""
    return Path(copy_dir) / "live"


class LiveRunner:
    """One per page server. Not built yet: every method does nothing and `state` says it is not running."""

    def __init__(self, copy_dir, project):
        self.copy = copy_dir
        self.project = project

    def found(self):
        return None

    def checkout(self):
        raise LiveError("the live frame is not built yet")  # stand-in words (picks page)

    def start(self) -> dict:
        return self.state()

    def stop(self, why: str = "") -> None:
        return None

    def touch(self) -> None:
        return None

    def state(self) -> dict:
        return {"running": False, "starting": False, "url": None, "error": "", "elsewhere": False, "since": None}

    def close(self) -> None:
        return None
