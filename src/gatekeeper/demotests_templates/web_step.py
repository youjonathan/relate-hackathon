"""A demo test for one web step, run headless. Copy this file, then fill in the marked steps.

Run it from `demo-tests/tests.toml`, for example:
    run = "python demo-tests/web_step.py"

It needs the page to be running already (DEMO_URL, default http://localhost:3000) and Playwright installed
(`pip install playwright`, then `playwright install chromium`). It opens Chromium without a window, checks
the steps below and exits 0 when all of them worked, or 1 with the text the page shows when one did not.
"""
import os
import sys

from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

URL = os.environ.get("DEMO_URL", "http://localhost:3000")
TOTAL_SECONDS = 45          # the whole script gives up after this long
STEP_SECONDS = 10           # one wait gives up after this long
SHOWN_CHARS = 1500          # how much of the page's text is printed when something fails


def check(page):
    """The steps of this test. Each one prints what it checked, and raises if the page does not do it."""
    page.goto(URL)

    # EXAMPLE 1: click a button by its role and name. Change the name to one on your page.
    page.get_by_role("button", name="Sign up").click()
    print("clicked the Sign up button")

    # EXAMPLE 2: wait for words to show on the page. Change the words to what the step should show.
    page.get_by_text("You are signed up").wait_for()
    print("saw: You are signed up")

    # EXAMPLE 3: click a link by its text, then check where it went.
    page.get_by_role("link", name="My shifts").click()
    page.wait_for_url("**/shifts")
    print("reached the shifts page")


def save_still(page):
    """When the runner gives a place for it (DEMO_TEST_STILL), save a picture of the whole window there. It becomes
    the step's picture when the team has pins switched on. Never changes the result of the test."""
    path = os.environ.get("DEMO_TEST_STILL")
    if not path:
        return
    try:
        page.screenshot(path=path, type="png", timeout=5000)
    except Exception:
        pass


def main() -> int:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)   # always headless: no window opens
        page = browser.new_page()
        page.set_default_timeout(STEP_SECONDS * 1000)
        page.set_default_navigation_timeout(STEP_SECONDS * 1000)
        try:
            page.set_default_timeout(min(STEP_SECONDS, TOTAL_SECONDS) * 1000)
            check(page)
            save_still(page)
        except Exception as e:  # a step did not work: say which, and what the page showed
            kind = "timed out" if isinstance(e, PlaywrightTimeout) else type(e).__name__
            print(f"FAILED ({kind}): {str(e).splitlines()[0] if str(e) else ''}")
            save_still(page)
            try:
                print("the page shows:")
                print(page.inner_text("body")[:SHOWN_CHARS])
            except Exception:
                print("(the page's text could not be read)")
            return 1
        finally:
            browser.close()
    print("all steps worked")
    return 0


if __name__ == "__main__":
    import threading
    # the total limit: if the checks hang past it, stop the whole script
    timer = threading.Timer(TOTAL_SECONDS, lambda: (print(f"FAILED: over {TOTAL_SECONDS} seconds in all"), os._exit(1)))
    timer.daemon = True
    timer.start()
    sys.exit(main())
