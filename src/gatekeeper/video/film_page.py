#!/usr/bin/env python3
"""Films one of the team's own app screens (docs/video.md, "Drawing and filming").

A standalone script: standard library plus Playwright, run under a Python that has Playwright (never the package's
`.venv`, never imported by the package).

    film_page.py --address URL --seconds S --out CLIP.mp4 --still PNG [--clicks JSON] [--wait-for TEXT]

Opens the address in headless Chromium at 1920 x 1080 and records the screen for `--seconds` (counted from when the page
has loaded), doing each click of `--clicks` (a JSON list of `{"selector": ..., "at": seconds}`) at its second. Writes
the clip as H.264 mp4 (`ffmpeg` converts Playwright's recording) and a still of the middle of it. Exit 0; or 1 with one
line on standard error naming the address and what went wrong.
"""

# stand-in words (picks page): every error line in this file that reaches a person
import argparse
import json
import subprocess
import sys
import tempfile
import time
import urllib.parse
from pathlib import Path

WIDTH, HEIGHT = 1920, 1080
LOAD_MS = 30000


class FilmError(Exception):
    """One plain line."""


def film(args) -> None:
    from playwright.sync_api import sync_playwright   # only here: the package never imports this file

    try:
        clicks = sorted(json.loads(args.clicks or "[]"), key=lambda c: float(c["at"]))
        assert all(isinstance(c.get("selector"), str) for c in clicks)
    except (ValueError, KeyError, TypeError, AssertionError, AttributeError):
        raise FilmError("the clicks are not a list of {selector, at}") from None
    if urllib.parse.urlsplit(args.address).scheme not in ("http", "https"):
        raise FilmError("only http and https addresses are filmed")
    out, still = Path(args.out), Path(args.still)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="film-page-") as tmp:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            try:
                context = browser.new_context(viewport={"width": WIDTH, "height": HEIGHT}, record_video_dir=tmp,
                                              record_video_size={"width": WIDTH, "height": HEIGHT})
                page = context.new_page()
                opened = time.monotonic()
                page.goto(args.address, timeout=LOAD_MS, wait_until="load")
                if args.wait_for:
                    page.get_by_text(args.wait_for).first.wait_for(timeout=LOAD_MS)
                lead = time.monotonic() - opened      # the part of the recording before the page was ready: cut off below
                began, shot = time.monotonic(), False
                for c in clicks:
                    wait = float(c["at"]) - (time.monotonic() - began)
                    if not shot and float(c["at"]) > args.seconds / 2:
                        page.wait_for_timeout(max(0, args.seconds / 2 - (time.monotonic() - began)) * 1000)
                        still.parent.mkdir(parents=True, exist_ok=True)
                        page.screenshot(path=str(still), type="png")
                        shot = True
                        wait = float(c["at"]) - (time.monotonic() - began)
                    if wait > 0:
                        page.wait_for_timeout(wait * 1000)
                    page.click(c["selector"], timeout=LOAD_MS)
                if not shot:
                    page.wait_for_timeout(max(0, args.seconds / 2 - (time.monotonic() - began)) * 1000)
                    still.parent.mkdir(parents=True, exist_ok=True)
                    page.screenshot(path=str(still), type="png")
                page.wait_for_timeout(max(0, args.seconds - (time.monotonic() - began)) * 1000)
                context.close()                         # the recording is written when the context closes
            finally:
                browser.close()
        recordings = sorted(Path(tmp).glob("*.webm"))
        if not recordings:
            raise FilmError("the browser wrote no recording")
        r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-ss", f"{lead:.3f}", "-i", str(recordings[0]),
                            "-t", f"{args.seconds:.3f}", "-vf", f"fps=30,scale={WIDTH}:{HEIGHT}", "-c:v", "libx264", "-crf", "18",
                            "-pix_fmt", "yuv420p", "-an", str(out)], capture_output=True, text=True)
        if r.returncode != 0:
            raise FilmError("ffmpeg could not make the clip: " + ((r.stderr.strip().splitlines() or ["no message"])[-1]))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="film one screen of the team's app")
    ap.add_argument("--address", required=True)
    ap.add_argument("--seconds", type=float, required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--still", required=True)
    ap.add_argument("--clicks", default="[]")
    ap.add_argument("--wait-for", default=None)
    args = ap.parse_args(argv)
    try:
        film(args)
    except FilmError as e:
        print(f"error: {args.address}: {e}", file=sys.stderr)
        return 1
    except Exception as e:   # Playwright's own errors: one line, never a traceback
        first = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
        print(f"error: {args.address}: {first}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
