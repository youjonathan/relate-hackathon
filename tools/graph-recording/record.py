"""Records the app's Graph screen on the saved example: a 60-second video and one still.

Run from the repo root:
    /opt/miniconda3/bin/python tools/graph-recording/record.py OUT_DIR [--seconds 60] [--port N] [--check-only] [--browser PATH]

It plays demo/sessions/example into a new folder under $TMPDIR at the pace below, serves the
played copy with the page server, drives headless Chromium on the Graph screen, takes the still
at the first moment a helper is drawn late, captures the page with the browser's own screencast
and cuts the video from those frames with ffmpeg. It imports nothing
from src/; any Python with Playwright runs it (tools/graph-recording/README.md).
"""
import argparse
import datetime
import glob
import base64
import shutil
import json
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

# The pace of the play (docs/replay.md). Before 11:01:30 the records are written at once, so the
# page is up before the signing; then real time until 11:02:40 (the signing at 11:02:00, four
# helpers hearing at 11:02:07, the late helper turning amber 30 s after the signing); then 40x,
# which brings the 11:08:00 hearing about 8 s later.
PACE = "instant until 11:01:30, 1x until 11:02:40, 40x"
PRE = 7.0          # seconds of the graph before the change that the video opens with
HOLD_MIN = 3.0     # seconds the video must still run after the late helper's line has lit
SESSION = "demo/sessions/example"
SIGN_TIME, FOUR_TIME, BACK_TIME = "11:02:00", "11:02:07", "11:08:00"
LIMIT = 90         # seconds any single wait may take
WIDTH, HEIGHT = 1440, 900
FFMPEG = "/opt/homebrew/bin/ffmpeg"
FFPROBE = "/opt/homebrew/bin/ffprobe"
CACHE = os.path.expanduser("~/Library/Caches/ms-playwright")
SHELL_PATH = "chrome-headless-shell-mac-arm64/chrome-headless-shell"
REPO = os.getcwd()

children = []      # (name, Popen), stopped in the end
frame_dirs = []    # the tool's own temporary folders of screencast frames, deleted in the end


class Failure(Exception):
    pass


def say(line):
    print(line, flush=True)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def start(name, args, env_extra=None, log_path=None):
    """Starts a child; its output goes to `log_path` when given, else to a pipe the caller reads."""
    env = dict(os.environ, PYTHONPATH="src", DO_NOT_TRACK="1", PYTHONUNBUFFERED="1")
    env.update(env_extra or {})
    sink = open(log_path, "w", encoding="utf-8") if log_path else subprocess.PIPE
    p = subprocess.Popen([os.path.join(REPO, ".venv/bin/python")] + args, cwd=REPO, env=env,
                         stdout=sink, stderr=subprocess.STDOUT, text=True, bufsize=1)
    if log_path:
        sink.close()   # the child holds its own copy
    children.append((name, p))
    return p


class PlayLog:
    """Reads the play's lines as they come; the first line of each record time is stamped."""

    def __init__(self, proc):
        self.first = {}
        self.lines = []
        self.thread = threading.Thread(target=self._read, args=(proc,), daemon=True)
        self.thread.start()

    def _read(self, proc):
        for line in proc.stdout:
            now = time.monotonic()
            self.lines.append(line.rstrip())
            m = re.match(r"(\d\d:\d\d:\d\d)\s", line)
            if m and m.group(1) not in self.first:
                self.first[m.group(1)] = now


class Screencast:
    """The browser's own screencast: each frame is kept with the time the browser gave it."""

    def __init__(self, page, folder):
        self.page, self.folder, self.frames, self.queue = page, folder, [], []
        self.cdp = page.context.new_cdp_session(page)
        self.cdp.on("Page.screencastFrame", lambda f: self.queue.append(f))
        self.clock = time.time() - time.monotonic()    # the browser stamps frames in wall-clock seconds
        self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 90, "maxWidth": WIDTH,
                                               "maxHeight": HEIGHT, "everyNthFrame": 1})

    def pump(self, ms=0):
        """Lets the browser's events arrive, saves the frames that came and acknowledges each."""
        self.page.wait_for_timeout(ms)
        while self.queue:
            f = self.queue.pop(0)
            path = os.path.join(self.folder, "%06d.jpg" % len(self.frames))
            with open(path, "wb") as fh:
                fh.write(base64.b64decode(f["data"]))
            self.frames.append((f["metadata"]["timestamp"] - self.clock, path))
            self.cdp.send("Page.screencastFrameAck", {"sessionId": f["sessionId"]})

    def refresh(self):
        """A still page sends no frames; starting the screencast again sends the page as it stands now."""
        self.cdp.send("Page.stopScreencast")
        self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 90, "maxWidth": WIDTH,
                                               "maxHeight": HEIGHT, "everyNthFrame": 1})
        self.pump(300)

    def stop(self):
        self.pump(100)
        self.cdp.send("Page.stopScreencast")


cast = None    # the Screencast, once the page is open


interrupted = []   # set by the SIGTERM and SIGINT handlers; the waits below raise it in ordinary code


def check_interrupt():
    if interrupted:
        raise KeyboardInterrupt()


def nap(seconds):
    """Waits in pieces of about 100 ms, so a stop signal is acted on at once, never inside Playwright's own wait."""
    end = time.monotonic() + seconds
    while True:
        left = end - time.monotonic()
        if left <= 0:
            break
        if cast:
            cast.pump(int(min(left, 0.1) * 1000) or 1)
        else:
            time.sleep(min(left, 0.1))
        check_interrupt()
    check_interrupt()


def wait_until(test, what, limit=LIMIT, step=0.05):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        got = test()
        if got:
            return time.monotonic()
        nap(step)
    raise Failure("Gave up after %d s waiting for %s." % (limit, what))


def get_json(port, path):
    with urllib.request.urlopen("http://localhost:%d%s" % (port, path), timeout=5) as r:
        return json.load(r)


# What the page shows, read from its own elements.
PAGE_STATE = """() => {
  const role = (layer, r) => [...document.querySelectorAll('svg[data-bloom="' + layer + '"] [data-helper][data-role="' + r + '"]')]
    .map(e => e.dataset.helper);
  const lit = role('core', 'heard'), waiting = role('core', 'waiting'), late = role('core', 'late');
  const tag = document.querySelector('.gcard .tag');
  return { helpers: lit.length + waiting.length + late.length, lit: lit, dark: waiting.concat(late), late: late.length,
           tag: tag ? tag.textContent.trim() : '' };
}"""

LABEL_OVERLAPS = """() => {
  const wrap = document.querySelector('.gwrap');
  const W = wrap.getBoundingClientRect();
  const rect = e => e.getBoundingClientRect();
  const hit = (a, b, pad) => Math.min(a.right, b.right) - Math.max(a.left, b.left) > pad &&
                             Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > pad;
  const nameOf = e => (e.textContent || '').trim().replace(/\\s+/g, ' ').slice(0, 30);
  const labels = [...wrap.querySelectorAll('.bl')].map(e => ({ e, r: rect(e) })).filter(x => x.r.width > 0 && x.r.height > 0);
  const marks = [...wrap.querySelectorAll('.bn, .bh')].map(e => ({ e, r: rect(e) }));
  const card = [...wrap.querySelectorAll('.gcard')].map(e => ({ e, r: rect(e) }));
  const furn = [...wrap.querySelectorAll('.gtag')].map(e => ({ e, r: rect(e) }));
  const out = { labels: labels.length, label: [], mark: [], card: [], furniture: [], line: [], edge: [] };
  labels.forEach((a, i) => {
    const n = nameOf(a.e);
    for (let j = i + 1; j < labels.length; j++) if (hit(a.r, labels[j].r, 0.5)) out.label.push(n + ' / ' + nameOf(labels[j].e));
    marks.forEach(m => { if (hit(a.r, m.r, 0.5)) out.mark.push(n + ' / mark ' + (m.e.dataset.bloom || '')); });
    card.forEach(m => { if (hit(a.r, m.r, 0.5)) out.card.push(n + ' / the card'); });
    furn.forEach(m => { if (hit(a.r, m.r, 0.5)) out.furniture.push(n + ' / ' + nameOf(m.e)); });
    if (a.r.left < W.left || a.r.right > W.right || a.r.top < W.top || a.r.bottom > W.bottom) out.edge.push(n);
  });
  // lines: every drawn path of the dim and core layers (the waiting and late routes are dashed paths in core), sampled every 3 px; the points within 16 px
  // of the label's own mark (where the line meets it) are skipped
  const paths = ['dim', 'core'].flatMap(k => [...wrap.querySelectorAll('svg[data-bloom="' + k + '"] path')]);
  const own = e => { const id = (e.dataset.bloom || '').replace(/^lb:/, 'mk:'); return marks.find(m => m.e.dataset.bloom === id); };
  const pts = paths.map(p => {
    const m = p.getScreenCTM(), len = p.getTotalLength(), list = [];
    for (let d = 0; d <= len; d += 3) { const q = p.getPointAtLength(d); list.push([m.a * q.x + m.c * q.y + m.e, m.b * q.x + m.d * q.y + m.f]); }
    return list;
  });
  labels.forEach(a => {
    const o = own(a.e), oc = o ? [(o.r.left + o.r.right) / 2, (o.r.top + o.r.bottom) / 2] : null;
    pts.forEach(list => {
      if (list.some(([x, y]) => x > a.r.left && x < a.r.right && y > a.r.top && y < a.r.bottom &&
                                !(oc && Math.hypot(x - oc[0], y - oc[1]) < 16))) out.line.push(nameOf(a.e));
    });
  });
  return out;
}"""


def pick_browser(pw, given):
    """Returns (executable path or None, one line saying which browser and why)."""
    if given:
        if not os.path.isfile(given):
            raise Failure("The browser given with --browser does not exist: %s" % given)
        return given, "Using the browser given with --browser: %s." % given
    own = re.search(r"-(\d+)/", pw.chromium.executable_path)
    mine = os.path.join(CACHE, "chromium_headless_shell-%s" % own.group(1), SHELL_PATH) if own else ""
    if os.path.isfile(mine):
        return None, "Using Playwright's own Chromium headless shell (build %s)." % own.group(1)
    builds = sorted(glob.glob(os.path.join(CACHE, "chromium_headless_shell-*", SHELL_PATH)),
                    key=lambda p: int(re.search(r"shell-(\d+)/", p).group(1)))
    if not builds:
        raise Failure("No Chromium headless shell found in %s; install one with Playwright or give one with --browser PATH." % CACHE)
    return builds[-1], ("Using the newest Chromium headless shell in Playwright's cache, build %s, because Playwright's own "
                        "(build %s) is not there." % (re.search(r"shell-(\d+)/", builds[-1]).group(1), own.group(1) if own else "?"))


def make_video(frames, folder, anchor, seconds, video_path):
    """Holds each frame until the next one's time, from `anchor` for `seconds`, and encodes it with ffmpeg."""
    if not frames:
        raise Failure("The browser's screencast gave no frames.")
    end = anchor + seconds
    cut = [(max(t, anchor), p) for t, p in frames if t < end]
    if cut and cut[0][0] > anchor:
        cut[0] = (anchor, cut[0][1])
    cut = [(t, p) for i, (t, p) in enumerate(cut) if i == len(cut) - 1 or cut[i + 1][0] > t]
    listing = os.path.join(folder, "frames.txt")
    with open(listing, "w") as fh:
        for i, (t, p) in enumerate(cut):
            nxt = cut[i + 1][0] if i + 1 < len(cut) else end
            fh.write("file '%s'\nduration %.6f\n" % (p, nxt - t))
        fh.write("file '%s'\n" % cut[-1][1])
    cmd = [FFMPEG, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", listing,
           "-vf", "fps=30,scale=%d:%d:in_range=full:out_range=limited,format=yuv420p" % (WIDTH, HEIGHT), "-frames:v", str(int(round(seconds * 30))),
           "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", video_path]
    subprocess.run(cmd, check=True)
    probe = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-count_frames",
                            "-show_entries", "stream=codec_name,width,height,r_frame_rate,nb_read_frames,pix_fmt:format=duration",
                            "-of", "default=nw=1", video_path], capture_output=True, text=True).stdout.split()
    return probe


def stop_children():
    for name, p in reversed(children):
        if p.poll() is None:
            p.terminate()
    for name, p in reversed(children):
        try:
            p.wait(timeout=20)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait(timeout=10)
    gone = all(p.poll() is not None for _, p in children)
    say("Stopped the %s: %s." % (" and the ".join(n for n, _ in children) or "children",
                                 "all have exited" if gone else "SOME ARE STILL RUNNING"))
    return gone


def run(args):
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)
    day = datetime.date.today().isoformat()
    still_path = os.path.join(out, "relate-graph-still-%s.png" % day)
    video_path = os.path.join(out, "relate-graph-%s.mp4" % day)
    errors = []
    ev = {}                                # event name -> monotonic time

    folder = tempfile.mkdtemp(prefix="graph-recording-", dir=os.environ.get("TMPDIR") or "/tmp")
    say("Made the folder %s." % folder)
    play = start("play", ["-m", "gatekeeper.session", "play", SESSION, "--into", folder, "--pace", PACE])
    log = PlayLog(play)
    say("Started the play of %s at the pace \"%s\" (process %d)." % (SESSION, PACE, play.pid))

    def play_alive_or_done():
        return play.poll() is None or play.returncode == 0

    wait_until(lambda: os.path.isdir(os.path.join(folder, "jonathan", "graph")) or not play_alive_or_done(),
               "the played copy's graph folder", 40)
    if not play_alive_or_done():
        raise Failure("The play stopped early: %s" % (log.lines[-1] if log.lines else "no output"))
    port = args.port or free_port()
    server_log = os.path.join(folder, "pageserver.log")
    server = start("page server", ["-m", "gatekeeper.pageserver", os.path.join(folder, "jonathan"), "--port", str(port)],
                   log_path=server_log)
    say("Started the page server on port %d (process %d); its output is in %s." % (port, server.pid, server_log))

    def answers():
        if server.poll() is not None:
            raise Failure("The page server stopped early.")
        try:
            get_json(port, "/api/changes")
            return True
        except Exception:
            return False
    wait_until(answers, "the page server to answer /api/changes", 40, 0.2)
    say("The page server answers /api/changes.")

    from playwright.sync_api import sync_playwright
    global cast
    frame_dir = tempfile.mkdtemp(prefix="graph-recording-frames-", dir=os.environ.get("TMPDIR") or "/tmp")
    frame_dirs.append(frame_dir)
    with sync_playwright() as pw:
        exe, why = pick_browser(pw, args.browser)
        say(why)
        browser = pw.chromium.launch(headless=True, executable_path=exe)
        try:
            context = browser.new_context(viewport={"width": WIDTH, "height": HEIGHT}, timezone_id="UTC")
            page = context.new_page()
            if not args.check_only:
                cast = Screencast(page, frame_dir)
            page.on("console", lambda m: errors.append("console: " + m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append("page error: " + str(e)))
            page.goto("http://localhost:%d/#/graph" % port)
            say("Opened headless Chromium at %dx%d, time zone UTC, on the Graph screen." % (WIDTH, HEIGHT))

            state = lambda: page.evaluate(PAGE_STATE)
            ev["graph"] = wait_until(lambda: state()["helpers"] > 0, "the page to draw the graph")
            if SIGN_TIME in log.first:
                raise Failure("The page drew the graph only after the %s signing; the pace gives it too little time." % SIGN_TIME)
            nap(1.0)
            if cast:
                cast.refresh()
            say("The page shows the graph before the change (%s)." % state()["tag"])
            ev["sign"] = wait_until(lambda: SIGN_TIME in log.first, "the %s signing in the play" % SIGN_TIME)
            ev["sign"] = log.first[SIGN_TIME]
            anchor = ev["sign"] - PRE
            if ev["graph"] > anchor - 0.3:
                raise Failure("The page drew the graph less than %d s before the signing; the video cannot open on it." % PRE)
            ev["v2"] = wait_until(lambda: state()["tag"] == "v2", "the page to draw version 2")
            ev["four"] = wait_until(lambda: len(state()["lit"]) == 4 and state()["late"] == 0 and len(state()["dark"]) == 1,
                                    "four helpers drawn lit and one waiting")
            ev["late"] = wait_until(lambda: state()["late"] >= 1, "a helper drawn late")
            nap(0.3)
            page.screenshot(path=still_path)
            say("Saved the still %s at the first late helper." % still_path)

            # checks at that moment
            st = state()
            changes = get_json(port, "/api/changes")["changes"]
            current = [c for c in changes if c["current"]][0]["id"]
            graph = get_json(port, "/api/graph?version=" + current)
            api_lit = sorted(p["helper"] for p in graph["paths"] if p["lit"])
            api_dark = sorted(p["helper"] for p in graph["paths"] if not p["lit"])
            same = sorted(st["lit"]) == api_lit and sorted(st["dark"]) == api_dark
            say("Check, drawn version %s: the page has %d lit and %d dark helper lines, /api/graph has %d and %d: %s."
                % (current, len(st["lit"]), len(st["dark"]), len(api_lit), len(api_dark), "equal" if same else "NOT EQUAL"))
            if not same or (len(api_lit), len(api_dark)) != (4, 1):
                errors.append("lit and dark helper lines are not four and one, or differ from /api/graph")
            ov = page.evaluate(LABEL_OVERLAPS)
            kinds = [("label on label", "label"), ("label on a mark", "mark"), ("label on the card", "card"),
                     ("label on a tag or text", "furniture"), ("label on a line", "line"), ("label over the edge", "edge")]
            total = sum(len(ov[k]) for _, k in kinds)
            say("Check: %d labels measured, %d touches: %s." % (ov["labels"], total, ", ".join("%s %d" % (n, len(ov[k])) for n, k in kinds)))
            for n, k in kinds:
                for what in ov[k][:6]:
                    say("  %s: %s" % (n, what))
            if total:
                errors.append("%d labels touch something (see the counts above)" % total)

            if not args.check_only:
                ev["hearing"] = wait_until(lambda: BACK_TIME in log.first, "the %s hearing in the play" % BACK_TIME)
                ev["hearing"] = log.first[BACK_TIME]
                ev["back"] = wait_until(lambda: len(state()["lit"]) == 5 and state()["late"] == 0,
                                        "the late helper's line to light")
                end = anchor + args.seconds + 0.5
                if ev["back"] + HOLD_MIN > anchor + args.seconds:
                    raise Failure("The events do not fit in %g s: the late helper's line lights at %.1f s and %g s more are needed."
                                  % (args.seconds, ev["back"] - anchor, HOLD_MIN))
                nap(max(0.0, end - time.monotonic()))
            events = [(k, ev[k] - (anchor if not args.check_only else ev["sign"] - PRE)) for k in
                      ("graph", "sign", "v2", "four", "late", "hearing", "back") if k in ev]
            if FOUR_TIME in log.first:
                events.append(("four heard (play line)", log.first[FOUR_TIME] - (ev["sign"] - PRE)))
            events.sort(key=lambda e: e[1])
            say("Events, in seconds from the video's start: " + ", ".join("%s %.1f" % e for e in events))
            if cast:
                cast.stop()
                cast_frames = list(cast.frames)
            context.close()
        finally:
            browser.close()
            cast = None
    say("Page console errors: %s." % ("none" if not [e for e in errors if e.startswith(("console", "page error"))]
                                      else "; ".join(e for e in errors if e.startswith(("console", "page error")))))

    if not args.check_only:
        video = make_video(cast_frames, frame_dirs[-1], anchor, args.seconds, video_path)
        say("Made the video %s from %d screencast frames: %s." % (video_path, len(cast_frames), ", ".join(video)))
    say("The played folder is left at %s." % folder)
    return errors, still_path, video_path


def main():
    ap = argparse.ArgumentParser(description="Record the Graph screen on the saved example.")
    ap.add_argument("out_dir")
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--browser", help="a Chromium headless shell to launch instead of the one found in Playwright's cache")
    ap.add_argument("--check-only", action="store_true", help="run the example to the first late helper and the checks; save no video")
    args = ap.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: interrupted.append("TERM"))
    signal.signal(signal.SIGINT, lambda *_: interrupted.append("INT"))
    code = 0
    try:
        errors, still, video = run(args)
        for e in errors:
            say("PROBLEM: " + e)
        say("Files: %s" % (still if args.check_only else still + " and " + video))
        code = 1 if errors else 0
    except Failure as e:
        say("Failed: %s" % e)
        code = 1
    except KeyboardInterrupt:
        say("Interrupted.")
        code = 1
    except Exception as e:
        say("Failed: %s: %s" % (type(e).__name__, e))
        code = 1
    finally:
        if not stop_children():
            code = 1
        for d in frame_dirs:
            shutil.rmtree(d, ignore_errors=True)
    sys.exit(code)


if __name__ == "__main__":
    main()
