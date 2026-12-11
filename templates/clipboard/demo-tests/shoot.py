"""Takes a picture of the app for any demo step: serves dist/ (the web build) on a free localhost port, opens it at phone
size (393 x 852) and saves a PNG to DEMO_TEST_STILL. When the app's source is newer than dist/ (a design version whose
helper changed the code without rebuilding), it rebuilds dist/ first, so the picture shows the code as it is now.
Exit 0 when the picture was written, else one plain line and exit 1."""
import functools
import http.server
import os
import signal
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
SOURCES = ("App.tsx", "index.ts", "src", "app.json", "package.json")   # what the web build is made from
INSTALL_SECONDS = 300
BUILD_SECONDS = 200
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


def git(checkout, *args):
    """Output of a git command in the checkout, or None when it fails or git is missing."""
    try:
        out = subprocess.run(["git", "-C", str(checkout), *args], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def newest_mtime(paths):
    times = [f.stat().st_mtime for p in paths for f in ([p] if p.is_file() else p.rglob("*") if p.is_dir() else []) if f.is_file()]
    return max(times, default=0)


def dist_is_stale(checkout) -> bool:
    """True when the app's source is newer than its web build in dist/. By git history: the last commit that touched the
    source is not already in the history of the last commit that touched dist/ (so a build made after the source change, or in
    the same commit, is fresh). Uncommitted edits to the source count too, unless dist/ was touched after them. Outside git,
    the files' times decide."""
    checkout = Path(checkout)
    dist = checkout / "dist"
    if not (dist / "index.html").is_file():
        return True
    paths = [p for p in SOURCES if (checkout / p).exists()]
    built = (dist / "index.html").stat().st_mtime
    if git(checkout, "rev-parse", "--git-dir") is None:   # not a git folder: the files' times decide
        return newest_mtime([checkout / p for p in paths]) > built
    if git(checkout, "status", "--porcelain", "--", *paths) and newest_mtime([checkout / p for p in paths]) > built:
        return True
    last_source = git(checkout, "log", "-1", "--format=%H", "--", *paths) if paths else None
    last_dist = git(checkout, "log", "-1", "--format=%H", "--", "dist")
    if not last_source:
        return False
    if not last_dist:   # dist/ was never committed: it is whatever someone built, so judge by the files' times
        return newest_mtime([checkout / p for p in paths]) > built
    if last_source == last_dist:
        return False
    return subprocess.run(["git", "-C", str(checkout), "merge-base", "--is-ancestor", last_source, last_dist],
                          capture_output=True).returncode != 0


def run_limited(cmd, cwd, seconds):
    """Runs a command in its own process group; stops it by its process id when it takes too long. Returns (ok, why)."""
    try:
        proc = subprocess.Popen(cmd, cwd=str(cwd), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, start_new_session=True)
    except OSError as e:
        return False, str(e)
    try:
        out, _ = proc.communicate(timeout=seconds)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        proc.communicate()
        return False, f"it took longer than {seconds} seconds"
    if proc.returncode != 0:
        lines = [l.strip() for l in (out or "").splitlines() if l.strip()]
        return False, lines[-1][:160] if lines else f"exit code {proc.returncode}"
    return True, ""


def main_checkout(checkout):
    """The project's first (main) checkout, from git's worktree list, or None."""
    out = git(checkout, "worktree", "list", "--porcelain")
    for line in (out or "").splitlines():
        if line.startswith("worktree "):
            return Path(line[len("worktree "):])
    return None


def rebuild(checkout):
    """Rebuilds dist/ from the source in the checkout. Returns "" when done, else why it could not."""
    checkout = Path(checkout)
    if not shutil.which("npm") or not shutil.which("npx") or not shutil.which("node"):
        return "node and npm are not installed"
    link = None
    try:
        if not (checkout / "node_modules").exists():
            main = main_checkout(checkout)
            if main is not None and main.resolve() == checkout.resolve():
                main = None
            source = (main / "node_modules") if main is not None else None
            if source is None or not source.is_dir():
                target = main if main is not None else checkout
                if not (target / "package.json").is_file():
                    return "there is no package.json to install from"
                ok, why = run_limited(["npm", "ci" if (target / "package-lock.json").is_file() else "install",
                                       "--no-audit", "--no-fund"], target, INSTALL_SECONDS)
                if not ok:
                    return f"the install failed ({why})"
                source = target / "node_modules"
            if source.resolve() != (checkout / "node_modules").resolve():
                os.symlink(source, checkout / "node_modules")
                link = checkout / "node_modules"
        out_dir = checkout / ".dist-build"
        shutil.rmtree(out_dir, ignore_errors=True)
        ok, why = run_limited(["npx", "--no-install", "expo", "export", "--platform", "web", "--output-dir", out_dir.name],
                              checkout, BUILD_SECONDS)
        if not ok or not (out_dir / "index.html").is_file():
            shutil.rmtree(out_dir, ignore_errors=True)
            return f"the build failed ({why or 'no index.html was written'})"
        shutil.rmtree(checkout / "dist", ignore_errors=True)
        out_dir.rename(checkout / "dist")
        return ""
    finally:
        if link is not None and link.is_symlink():
            link.unlink()


def main() -> int:
    checkout = Path(os.environ.get("DEMO_TEST_CHECKOUT") or HERE.parent)
    still = os.environ.get("DEMO_TEST_STILL") or str(HERE / "still.png")
    dist = checkout / "dist"
    if (checkout / "package.json").is_file() and dist_is_stale(checkout):
        why = rebuild(checkout)
        if why:
            print(f"Could not rebuild the app's web build: {why}; the picture shows the last build.")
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
