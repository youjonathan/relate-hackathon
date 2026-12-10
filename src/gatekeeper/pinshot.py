#!/usr/bin/env python3
"""Takes one picture of a page running on this laptop (docs/pins.md, "Pin this screen").

A standalone script: standard library plus Playwright, run under a Python that has Playwright (never the package's
`.venv`, never imported by the package; `pincapture.py` starts it the way `video/film_page.py` is started).

    pinshot.py --address URL --out PICTURE.png

Opens the address in headless Chromium at 1440 x 900, waits for the page to load and saves the window as a PNG. Exit 0;
or 1 with one line `error: ...` on standard error.
"""

# stand-in words (picks page): every error line in this file that reaches a person
import argparse
import sys
import urllib.parse
from pathlib import Path

WIDTH, HEIGHT = 1440, 900
LOAD_MS = 20000       # the page's own load gives up after this long
SETTLE_MS = 500       # a short rest after the load, for what the page draws at once


class ShotError(Exception):
    """One plain line."""


NOT_HERE = "the page left this laptop, so no picture was taken"   # stand-in words (picks page)


def is_loopback(address: str) -> bool:
    """Whether the address's host is on this laptop: `localhost`, `*.localhost`, `127.0.0.1` or `[::1]`."""
    host = (urllib.parse.urlsplit(address).hostname or "").lower()
    return host in ("localhost", "127.0.0.1", "::1") or host.endswith(".localhost")


def shoot(address: str, out: Path) -> None:
    if urllib.parse.urlsplit(address).scheme not in ("http", "https"):
        raise ShotError("only http and https addresses are pictured")
    if not is_loopback(address):
        raise ShotError(NOT_HERE)
    from playwright.sync_api import sync_playwright   # only here: the package never imports this file

    out.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT})
            # a redirect or a resource off the laptop is blocked, so nothing here is loaded from elsewhere
            page.route("**/*", lambda route: route.continue_() if is_loopback(route.request.url) else route.abort())
            page.goto(address, timeout=LOAD_MS, wait_until="load")
            if not is_loopback(page.url):
                raise ShotError(NOT_HERE)
            page.wait_for_timeout(SETTLE_MS)
            page.screenshot(path=str(out), type="png")
        finally:
            browser.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="take one picture of a page")
    ap.add_argument("--address", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    try:
        shoot(args.address, Path(args.out))
    except ShotError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except Exception as e:   # Playwright's own errors: one line, never a traceback
        first = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
        print(f"error: {first}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
