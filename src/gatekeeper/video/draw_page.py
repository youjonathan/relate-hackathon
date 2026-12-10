#!/usr/bin/env python3
"""Draws one moment template (moments/*.html) to a silent mp4, frame by frame (docs/video.md, "Drawing and filming").

A standalone script: standard library plus Playwright, run under a Python that has Playwright (never the package's
`.venv`, never imported by the package; the package runs it with an argument list and a time limit).

    draw_page.py --page HTML --moment JSON --seconds S --fps 30 --out OUT.mp4 [--still T --still-out PNG]

`--moment` is the moment's parameters: a JSON file (or the JSON itself). They are put in as `window.MOMENT` before the
page's own script. The time contract: the page defines `window.seek(t)` (seconds), which draws that instant and may
return a promise; nothing in the page runs on its own clock. A filmed clip (`clip`, `clip2`) is cut to still pictures
first, because Playwright's Chromium cannot play H.264; the page reads them from `MOMENT.clips`.
Exit 0 with the file written; 1 with one line on standard error.
"""

# stand-in words (picks page): every error line in this file that reaches a person
import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

WIDTH, HEIGHT = 1920, 1080
IMAGES = {".png", ".jpg", ".jpeg", ".webp"}


class DrawError(Exception):
    """One plain line."""


def _ffmpeg(args, **kw):
    return subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", *args], capture_output=True, **kw)


def clip_frames(clip: str, folder: Path, fps: int) -> dict:
    """The picture list of a filmed clip: `{base, count, fps}` (files `<base>00001.jpg`..), or `{single}` for a still."""
    path = Path(clip)
    if not path.is_file():
        raise DrawError(f"the clip {clip} is not there")
    if path.suffix.lower() in IMAGES:
        return {"single": path.resolve().as_uri()}
    folder.mkdir(parents=True, exist_ok=True)
    r = _ffmpeg(["-y", "-i", str(path), "-vf", f"fps={fps},scale=1920:-2", "-q:v", "3", str(folder / "%05d.jpg")])
    count = len(list(folder.glob("*.jpg")))
    if r.returncode != 0 or not count:
        raise DrawError(f"ffmpeg could not cut {path.name} into pictures")
    return {"base": (folder.resolve().as_uri() + "/"), "count": count, "fps": fps}


def load_moment(arg: str) -> dict:
    try:
        text = arg if arg.lstrip().startswith("{") else Path(arg).read_text(encoding="utf-8")
        data = json.loads(text)
    except (OSError, ValueError) as e:
        raise DrawError(f"cannot read the moment's parameters: {e}") from None
    if not isinstance(data, dict):
        raise DrawError("the moment's parameters are not a JSON object")
    return data


def draw(args) -> None:
    from playwright.sync_api import sync_playwright   # only here: the package never imports this file

    page_file = Path(args.page).resolve()
    if not page_file.is_file():
        raise DrawError(f"the page {args.page} is not there")
    moment = load_moment(args.moment)
    frames = round(args.seconds * args.fps)
    if frames < 1:
        raise DrawError("the moment is shorter than one frame")
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="draw-page-") as tmp:
        clips = {}
        for key in ("clip", "clip2"):
            if moment.get(key):
                clips[key] = clip_frames(moment[key], Path(tmp) / key, args.fps)
        moment.update({"seconds": frames / args.fps, "fps": args.fps, "clips": clips})
        encoder = subprocess.Popen(
            ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-f", "image2pipe", "-framerate", str(args.fps), "-i", "-",
             "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-r", str(args.fps), "-an", str(out)],
            stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(args=["--allow-file-access-from-files"])
                try:
                    page = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT})
                    page.add_init_script("window.MOMENT = " + json.dumps(moment) + ";")
                    page.goto(page_file.as_uri())
                    page.evaluate("document.fonts.ready.then(() => true)")
                    if not page.evaluate("typeof window.seek === 'function'"):
                        raise DrawError(f"{page_file.name} defines no window.seek(t)")
                    for i in range(frames):
                        page.evaluate("t => window.seek(t)", i / args.fps)
                        encoder.stdin.write(page.screenshot(type="png"))
                    if args.still is not None and args.still_out:
                        page.evaluate("t => window.seek(t)", args.still)
                        Path(args.still_out).parent.mkdir(parents=True, exist_ok=True)
                        page.screenshot(path=args.still_out, type="png")
                finally:
                    browser.close()
        except BaseException:
            encoder.kill()
            raise
        finally:
            if encoder.stdin and not encoder.stdin.closed:
                try:
                    encoder.stdin.close()
                except OSError:
                    pass
        err = encoder.stderr.read().decode("utf-8", "replace").strip().splitlines()
        if encoder.wait() != 0:
            raise DrawError("ffmpeg could not join the pictures: " + (err[-1] if err else "no message"))
    counted = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries", "stream=nb_read_frames",
                              "-of", "default=nw=1:nk=1", str(out)], capture_output=True, text=True)
    if counted.returncode != 0 or counted.stdout.strip() != str(frames):
        raise DrawError(f"the file has {counted.stdout.strip() or 'no'} frames, not the {frames} asked for")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="draw one moment template to a silent mp4")
    ap.add_argument("--page", required=True)
    ap.add_argument("--moment", required=True)
    ap.add_argument("--seconds", type=float, required=True)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--out", required=True)
    ap.add_argument("--still", type=float, default=None, help="a second to take a still at")
    ap.add_argument("--still-out", default=None)
    args = ap.parse_args(argv)
    try:
        draw(args)
    except DrawError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except Exception as e:   # Playwright's own errors: one line, never a traceback
        print(f"error: the drawing failed: {str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
