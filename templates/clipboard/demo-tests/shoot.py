"""Takes a picture of the app for any demo step: serves dist/ (the web build) on a free localhost port, opens it at phone
size (393 x 852) and saves a PNG to DEMO_TEST_STILL. Exit 0 when the picture was written, else one plain line and exit 1."""
import functools
import http.server
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

SIZE = (393, 852)
WAIT_MS = 1500   # an Expo web build draws after its script runs
HERE = Path(__file__).resolve().parent
CHROMES = ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
           "/Applications/Chromium.app/Contents/MacOS/Chromium")
ON_PATH = ("google-chrome", "chromium", "chromium-browser")
NO_BROWSER = "No browser to take the picture: install Google Chrome."


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def chrome():
    for path in CHROMES:
        if os.path.exists(path):
            return path
    for name in ON_PATH:
        found = shutil.which(name)
        if found:
            return found
    return None


def with_playwright(url, still):
    """True when Playwright took the picture, False when it is not installed."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return False
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=chrome())
        try:
            page = browser.new_context(viewport={"width": SIZE[0], "height": SIZE[1]},
                                       device_scale_factor=2, timezone_id="UTC").new_page()
            page.set_default_timeout(15000)
            page.goto(url)
            try:
                page.wait_for_load_state("networkidle")
            except Exception:
                pass
            page.wait_for_timeout(WAIT_MS)
            page.screenshot(path=still, type="png")
        finally:
            browser.close()
    return True


def with_chrome(binary, url, still):
    """Chrome's own headless screenshot; the profile is a throwaway folder so no running Chrome is touched."""
    with tempfile.TemporaryDirectory(prefix="shoot-profile-") as profile:
        cmd = [binary, "--headless=new", f"--screenshot={still}", f"--window-size={SIZE[0]},{SIZE[1]}",
               "--hide-scrollbars", "--no-sandbox", "--disable-gpu", f"--user-data-dir={profile}",
               f"--virtual-time-budget={WAIT_MS * 3}", url]
        subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=50)


def main() -> int:
    checkout = Path(os.environ.get("DEMO_TEST_CHECKOUT") or HERE.parent)
    still = os.environ.get("DEMO_TEST_STILL") or str(HERE / "still.png")
    dist = checkout / "dist"
    if not (dist / "index.html").is_file():
        print(f"No web build to photograph: {dist}/index.html is missing.")
        return 1
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(dist)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    try:
        try:
            if not with_playwright(url, still):
                binary = chrome()
                if binary is None:
                    print(NO_BROWSER)
                    return 1
                with_chrome(binary, url, still)
        except Exception as e:
            print(f"The picture could not be taken: {str(e).splitlines()[0] if str(e) else type(e).__name__}")
            return 1
    finally:
        server.shutdown()
        server.server_close()
    if not os.path.isfile(still) or os.path.getsize(still) == 0:
        print("The browser ran but saved no picture.")
        return 1
    print(f"Saved the picture of the app to {still}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
