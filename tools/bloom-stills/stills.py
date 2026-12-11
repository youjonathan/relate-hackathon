"""Draws the Graph's layout on chosen graphs and takes one picture of each.

Run from the repo root:
    /opt/miniconda3/bin/python tools/bloom-stills/stills.py OUT_DIR [--graph FILE.json ...] [--seed N ...] [--awkward NAME ...]
                                                           [--size WxH] [--view KIND] [--browser PATH]

The page (page.html) loads the app's own src/gatekeeper/app/bloom.js and look.css with the app's font files from a small static
server on a free port (started here, stopped by its process number). Graphs come from files (the /api/graph answer), from seeds
(`node tests/js/bloom_shapes.cjs SEED`) or from the awkward names. One PNG per graph and OUT_DIR/index.json with each picture's
overlaps and crossings (tools/bloom-stills/README.md).
"""
import argparse
import glob
import json
import os
import re
import socket
import subprocess
import sys
import shutil

REPO = os.getcwd()
HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.expanduser("~/Library/Caches/ms-playwright")
SHELL_PATH = "chrome-headless-shell-mac-arm64/chrome-headless-shell"
KINDS = ["stop", "warned", "go", "soon", "late"]
SENTENCE = "You paste earlier copies from the keyboard, not from an app."


class Failure(Exception):
    pass


def pick_browser(pw, given):
    """Returns (executable path or None for Playwright's own, one line saying which browser and why)."""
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
    return builds[-1], "Using the newest Chromium headless shell in Playwright's cache, build %s." % re.search(r"shell-(\d+)/", builds[-1]).group(1)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def graph_from_node(arg):
    node = shutil.which("node")
    if node is None:
        raise Failure("node is not on the path, so a seed or an awkward name cannot be made into a graph")
    run = subprocess.run([node, os.path.join(REPO, "tests", "js", "bloom_shapes.cjs"), arg], capture_output=True, text=True, cwd=REPO)
    if run.returncode != 0:
        raise Failure(run.stderr.strip())
    return json.loads(run.stdout)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out_dir")
    ap.add_argument("--graph", action="append", default=[], help="a graph file (the /api/graph answer)")
    ap.add_argument("--seed", action="append", default=[], help="a generated graph by seed")
    ap.add_argument("--awkward", action="append", default=[], help="a named awkward graph")
    ap.add_argument("--size", default="912x840", help="the room the layout is made for, WxH (default 912x840)")
    ap.add_argument("--view", choices=KINDS, help="every helper in this state (default: the five states in turn)")
    ap.add_argument("--browser", help="a Chromium headless shell to launch instead of the one found in Playwright's cache")
    args = ap.parse_args()
    if not (args.graph or args.seed or args.awkward):
        ap.error("give at least one --graph, --seed or --awkward")
    m = re.fullmatch(r"(\d+)x(\d+)", args.size)
    if not m:
        ap.error("--size is WxH, for example 912x840")
    size = {"w": int(m.group(1)), "h": int(m.group(2))}
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)

    todo = []   # (name, graph)
    for f in args.graph:
        with open(f) as fh:
            todo.append((os.path.splitext(os.path.basename(f))[0], json.load(fh)))
    for s in args.seed:
        todo.append(("seed-%s" % s, graph_from_node(s)))
    for a in args.awkward:
        todo.append((a, graph_from_node(a)))

    from playwright.sync_api import sync_playwright
    port = free_port()
    server = subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1", "--directory", REPO],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print("static server on port %d, process %d" % (port, server.pid))
    index = []
    try:
        with sync_playwright() as pw:
            exe, why = pick_browser(pw, args.browser)
            print(why)
            browser = pw.chromium.launch(headless=True, executable_path=exe)
            try:
                page = browser.new_page(viewport={"width": size["w"], "height": size["h"]})
                page.on("console", lambda msg: print("page:", msg.text) if msg.type == "error" else None)
                page.on("pageerror", lambda e: print("page error:", e))
                page.goto("http://127.0.0.1:%d/tools/bloom-stills/page.html" % port)
                page.wait_for_function("typeof setup === 'function'", timeout=20000)
                if not page.evaluate("setup()"):
                    raise Failure("the app's text face did not load in the page")
                for name, graph in todo:
                    sentence = graph.get("sentence") or SENTENCE
                    nums = page.evaluate("([g, s, z, k]) => draw(g, s, z, k)", [graph, sentence, size, args.view])
                    page.set_viewport_size({"width": nums["size"]["w"], "height": nums["size"]["h"]})
                    png = os.path.join(out, "%s.png" % name)
                    page.screenshot(path=png, clip={"x": 0, "y": 0, "width": nums["size"]["w"], "height": nums["size"]["h"]})
                    nums.update(name=name, file=png, view=args.view or "mixed")
                    index.append(nums)
                    print("%s: overlaps %d, crossings %d (path %d, dim %d; links beyond a forest %s), %s" % (
                        name, nums["overlaps"], nums["crossings"]["all"], nums["crossings"]["path"], nums["crossings"]["dim"], nums["extra"], png))
            finally:
                browser.close()
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait(timeout=10)
        print("static server %d stopped" % server.pid)
    with open(os.path.join(out, "index.json"), "w") as fh:
        json.dump(index, fh, indent=2)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Failure as e:
        print("Failed: %s" % e, file=sys.stderr)
        sys.exit(1)
