"""Takes 1440 x 900 pictures of the Demo screen's "Demo video" row and of the Video screen on a saved `GET /api/video` answer.

Run from the repo root with a Python that has Playwright (never the .venv):
    /opt/miniconda3/bin/python tools/video/stills.py OUT_DIR [--port N] [--browser PATH]

It plays the saved example (as tools/screen-stills/stills.py does), serves the played copy with the page server and the switch
`video` on, and answers `GET /api/video` and the picture and clip files from the browser itself (a saved answer, a test picture
and a 3-second test clip made with ffmpeg), so no make, no helper and no real `claude` is involved. It stops the page server and
the browser by their own process ids in the end. Pictures: demo-video-row-none.png, demo-video-row-made.png, video-top.png,
video-cut.png, video-rules.png.
"""
import argparse
import importlib.util
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("screen_stills", os.path.join(HERE, "..", "screen-stills", "stills.py"))
st = importlib.util.module_from_spec(spec)
sys.modules["screen_stills"] = st
spec.loader.exec_module(st)

STEPS = ["script", "film", "moments", "picks", "voice", "render", "notes"]
LINES = [{"id": "L%d" % i, "words": w, "kind": "words", "shows": ""} for i, w in enumerate([
    "Clipboard keeps a team's shift list in one place.", "Jonathan opens the plan and sees who is on.", "Emma swaps a shift in two taps.",
    "Matthew gets the new list on his phone."], 1)]
RULES = [{"id": "R1", "words": "The first line is spoken in the first five seconds.", "why": "x", "check": "timing", "on": True, "scope": "any team", "source": "starter",
          "evidence": "from 4 pieces of feedback", "pieces": 4},
         {"id": "R2", "words": "Text on screen stays readable at full size.", "why": "x", "check": "frames", "on": True, "scope": "any team", "source": "starter",
          "evidence": "from 2 pieces of feedback", "pieces": 2},
         {"id": "T1", "words": "Hold each screen for two seconds.", "why": "x", "check": "timing", "on": False, "scope": "any team", "source": "team note N1",
          "evidence": "", "pieces": 0}]


def answer(made):
    steps = {n: {"state": "not started", "reason": ""} for n in STEPS}
    out = {"switch": True, "project": True, "can_make": True, "why_not": None, "why_not_pages": None, "running": None, "last": None, "make": None,
           "script": None, "moments": [], "check": None, "rules": RULES, "notes": []}
    if not made:
        return out
    steps.update({"script": {"state": "done", "reason": "approved by jonathan"}, "moments": {"state": "done", "reason": "4 moments"},
                  "film": {"state": "done", "reason": "2 clips"}, "picks": {"state": "needs a person", "reason": "open choices: M2"},
                  "voice": {"state": "done", "reason": "one take"}, "render": {"state": "done", "reason": ""}})
    out["make"] = {"id": "make-1", "at": "2026-12-09T20:00:00Z", "steps": steps, "voice": True, "picks_page": "/api/video/file/make-1/picks.html",
                   "cuts": [{"name": "cut-1.mp4", "url": "/api/video/file/make-1/cut-1.mp4"}, {"name": "cut-2.mp4", "url": "/api/video/file/make-1/cut-2.mp4"}]}
    out["script"] = {"lines": LINES, "approved": True, "approved_by": "jonathan", "approved_at": "2026-12-09T20:30:00Z", "sha256": "ab"}
    out["moments"] = [{"id": "M%d" % i, "line": l["id"], "kind": "words", "shows": "", "template": "", "options": ["words", "split"],
                       "pick": "split" if i != 2 else "", "seconds": 3.0, "words": l["words"], "open": i == 2} for i, l in enumerate(LINES, 1)]
    notes = [{"at": 4.0, "rule": "R1", "says": "The first spoken line starts at 7 seconds.", "frame": "f.jpg", "by": "code", "words": RULES[0]["words"], "evidence": RULES[0]["evidence"]},
             {"at": 41.0, "rule": "R2", "says": "The text in the corner is small.", "frame": "f.jpg", "by": "helper", "words": RULES[1]["words"], "evidence": RULES[1]["evidence"]},
             {"at": 55.0, "rule": "R1", "says": "The ending is quiet for 4 seconds.", "frame": "f.jpg", "by": "code", "words": RULES[0]["words"], "evidence": RULES[0]["evidence"]}]
    out["film"] = [{"id": "F1", "moment": "M1", "address": "http://localhost:8770/plan", "seconds": 4.0}, {"id": "F2", "moment": "M3", "address": "", "seconds": 3.0}]
    out["check"] = {"id": "check-1", "at": "2026-12-09T21:40:00Z", "input": {"name": "cut-2.mp4", "make": "make-1", "cut": "cut-2.mp4"}, "limit_seconds": 120, "notes": notes * 2 + notes[:1], "frames": ["f.jpg"],
                    "for_a_person": [{"id": "R9", "words": "The music suits the film."}], "skipped": {}, "helpers": {}, "dropped": 0}
    out["notes"] = [{"id": "N1", "at": 20.0, "words": "Slow down here.", "by": "jonathan", "when": "2026-12-09T20:00:00Z", "check": "check-1", "of": {"make": "make-1", "cut": "cut-2.mp4"}, "kept": None, "rule": None,
                     "proposed": {"keep": True, "words": "Hold each screen for two seconds.", "why": "x", "check": "timing"}}]
    return out


def run(args):
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)
    st.WIDTH, st.HEIGHT, st.SCALE = 1440, 900, 1
    work = st.tempfile.mkdtemp(prefix="video-stills-", dir=os.environ.get("TMPDIR") or "/tmp")
    st.folders.append(work)
    clip, pic = os.path.join(work, "clip.mp4"), os.path.join(work, "f.jpg")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=30:duration=3", "-pix_fmt", "yuv420p", clip], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=1:duration=1", "-frames:v", "1", pic], check=True)
    state = {"made": False}
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        exe, why = st.pick_browser(pw, args.browser)
        st.say(why)
        browser = pw.chromium.launch(headless=True, executable_path=exe)
        try:
            port = args.port or st.free_port()
            play, server, folder = st.play_and_serve("video", st.PACE_ALL, port, {"RELATE_SWITCHES_ON": "video"})
            context = browser.new_context(**st.context_args())
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))

            def video_api(route):
                url = route.request.url
                if "/api/video/file/" in url:
                    path = clip if url.endswith(".mp4") else pic
                    route.fulfill(path=path, content_type="video/mp4" if url.endswith(".mp4") else "image/jpeg")
                else:
                    route.fulfill(status=200, content_type="application/json", body=json.dumps(answer(state["made"])))
            page.route("**/api/video", video_api)
            page.route("**/api/video/file/**", video_api)
            page.goto("http://localhost:%d/#/demo" % port)
            st.wait_until(lambda: page.query_selector(".vd-row") is not None, "the Demo video row", 40, 0.2)
            st.nap(1.0)
            page.screenshot(path=os.path.join(out, "demo-video-row-none.png"))
            state["made"] = True
            st.wait_until(lambda: "cut 2" in (page.inner_text(".vd-row") or ""), "the row with a make", 20, 0.3)
            st.nap(0.6)
            page.screenshot(path=os.path.join(out, "demo-video-row-made.png"))
            page.evaluate("() => { location.hash = '#/video'; }")
            st.wait_until(lambda: page.query_selector(".vd-sec") is not None, "the Video screen", 40, 0.2)
            st.nap(1.2)
            page.screenshot(path=os.path.join(out, "video-top.png"))
            page.evaluate("() => { document.querySelector('[data-vd-sec=\"cut\"]').scrollIntoView(); }")
            st.nap(1.0)
            page.screenshot(path=os.path.join(out, "video-cut.png"))
            page.click("[data-vd=\"rules-fold\"]")
            page.evaluate("() => { document.querySelector('[data-vd=\"rules-fold\"]').scrollIntoView(); }")
            st.nap(0.8)
            page.screenshot(path=os.path.join(out, "video-rules.png"))
            if errors:
                st.say("Page errors: %s" % errors)
        finally:
            browser.close()
            st.stop_children()
            st.cleanup() if hasattr(st, "cleanup") else None
    st.say("Pictures in %s." % out)


def main():
    ap = argparse.ArgumentParser(description="Pictures of the Demo video row and the Video screen on a saved answer.")
    ap.add_argument("out_dir")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--browser")
    try:
        run(ap.parse_args())
    except st.Failure as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
