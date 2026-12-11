"""Takes the stills of the product kit's gallery: one 1440 x 900 picture of each frame (three states each) and the Clipboard phone in
the two states of the design mock.

Run from the repo root:
    /opt/miniconda3/bin/python tools/product-frames/stills.py OUT_DIR [--browser PATH]

It serves the repo's files with a Python http.server on a free port (started here, stopped at the end), opens
tools/product-frames/gallery.html in the Chromium headless shell Playwright cached under ~/Library/Caches/ms-playwright,
and saves frame-<name>.png for every frame plus clip-1.png and clip-2.png. One browser at a time, closed in the end.
"""
import argparse
import functools
import glob
import http.server
import os
import re
import sys
import threading

CACHE = os.path.expanduser("~/Library/Caches/ms-playwright")
SHELL_PATH = "chrome-headless-shell-mac-arm64/chrome-headless-shell"
REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
WIDTH, HEIGHT = 1440, 900


def pick_browser(pw, given):
    """Returns (executable path or None, one line saying which browser and why)."""
    if given:
        if not os.path.isfile(given):
            raise SystemExit("The browser given with --browser does not exist: %s" % given)
        return given, "Using the browser given with --browser: %s." % given
    own = re.search(r"-(\d+)/", pw.chromium.executable_path)
    mine = os.path.join(CACHE, "chromium_headless_shell-%s" % own.group(1), SHELL_PATH) if own else ""
    if os.path.isfile(mine):
        return None, "Using Playwright's own Chromium headless shell (build %s)." % own.group(1)
    builds = sorted(glob.glob(os.path.join(CACHE, "chromium_headless_shell-*", SHELL_PATH)),
                    key=lambda p: int(re.search(r"shell-(\d+)/", p).group(1)))
    if not builds:
        raise SystemExit("No Chromium headless shell found in %s; install one with Playwright or give one with --browser PATH." % CACHE)
    return builds[-1], "Using the newest Chromium headless shell in Playwright's cache, build %s." % re.search(r"shell-(\d+)/", builds[-1]).group(1)


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("out_dir")
    ap.add_argument("--browser", help="a Chromium headless shell to launch instead of the one found in Playwright's cache")
    args = ap.parse_args()
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=REPO))
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print("Serving the repo on port %d." % port, flush=True)
    from playwright.sync_api import sync_playwright
    names = []
    try:
        with sync_playwright() as pw:
            exe, why = pick_browser(pw, args.browser)
            print(why, flush=True)
            browser = pw.chromium.launch(headless=True, executable_path=exe)
            try:
                page = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT}, device_scale_factor=1)
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
                page.goto("http://127.0.0.1:%d/tools/product-frames/gallery.html" % port)
                page.wait_for_selector("body[data-ready='1']", timeout=30000)
                page.evaluate("document.fonts.ready")
                page.wait_for_timeout(600)   # fonts loaded and the tags placed
                for el in page.query_selector_all(".shot"):
                    name = el.get_attribute("id")
                    el.screenshot(path=os.path.join(out, name + ".png"))
                    names.append(name)
                if errors:
                    print("Page errors: %s" % errors, flush=True)
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
    print("Saved %d stills in %s: %s" % (len(names), out, ", ".join(names)))


if __name__ == "__main__":
    sys.exit(main())
