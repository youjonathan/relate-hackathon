"""Takes the film's stills at the film's sizes: the three picture tools, one after another, for each size.

Run from anywhere (it works from the repo root above this folder):
    /opt/miniconda3/bin/python tools/film-stills/run.py OUT_DIR [--sizes 1440x900@2,1920x1080@1] [--only stills,talk,decided] [--browser PATH]

For each size `WxH@S` (window W x H in CSS px, device scale S) and each tool it runs, in this order,
`tools/screen-stills/stills.py` (`stills`), `tools/talk-check/check.py` (`talk`) and `tools/decided-check/check.py`
(`decided`) with `--size WxH --scale S` into OUT_DIR/<W>x<H>@<S>/<tool>/, its output in OUT_DIR/<W>x<H>@<S>/<tool>.log.
Before each tool it waits until fewer than 2 headless browsers run on this Mac (any session), counted as
`.polish/browser-count.sh` counts them. It writes OUT_DIR/index.json (the commit, whether the tree was dirty and, for each
run, its size, tool, exit code, picture names and log path), prints one line per run and exits 0 only if every run exited 0.
The pictures of a failed run are kept. Everything a tool starts, the tool stops (tools/film-stills/README.md).
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PYTHON = "/opt/miniconda3/bin/python"
TOOLS = (("stills", "tools/screen-stills/stills.py"), ("talk", "tools/talk-check/check.py"), ("decided", "tools/decided-check/check.py"))
DEFAULT_SIZES = "1440x900@2,1920x1080@1"
HEADLESS = re.compile(r"headless_shell|chrome-headless-shell|--headless")


def headless_browsers():
    """How many headless browser main processes run on this Mac (the count of .polish/browser-count.sh)."""
    ps = subprocess.run(["ps", "-axo", "command"], capture_output=True, text=True).stdout
    return sum(1 for line in ps.splitlines() if HEADLESS.search(line) and "--type=" not in line and "grep" not in line)


def wait_for_slot():
    while headless_browsers() >= 2:
        time.sleep(10)


def parse_sizes(text):
    sizes = []
    for part in text.split(","):
        m = re.fullmatch(r"(\d+)x(\d+)@(\d+(?:\.\d+)?)", part.strip())
        if not m:
            sys.exit("--sizes wants WxH@S entries such as 1440x900@2; got %r" % part)
        scale = float(m.group(3))
        sizes.append((int(m.group(1)), int(m.group(2)), int(scale) if scale == int(scale) else scale))
    return sizes


def git(*args):
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True).stdout.strip()


def main():
    ap = argparse.ArgumentParser(description="Take the film's stills at the film's sizes.")
    ap.add_argument("out_dir")
    ap.add_argument("--sizes", default=DEFAULT_SIZES, help="comma-separated WxH@S (default %s)" % DEFAULT_SIZES)
    ap.add_argument("--only", default="stills,talk,decided", help="comma-separated tools to run: stills, talk, decided (default all three)")
    ap.add_argument("--browser", help="a Chromium headless shell to give every tool")
    args = ap.parse_args()
    sizes = parse_sizes(args.sizes)
    only = [t.strip() for t in args.only.split(",") if t.strip()]
    names = [n for n, _ in TOOLS]
    if not only or any(t not in names for t in only):
        sys.exit("--only wants some of %s; got %r" % (", ".join(names), args.only))
    out = os.path.abspath(args.out_dir)
    os.makedirs(out, exist_ok=True)
    index = {"commit": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain")), "runs": []}
    ok = True
    for w, h, s in sizes:
        label = "%dx%d@%s" % (w, h, s)
        for name, script in TOOLS:
            if name not in only:
                continue
            folder = os.path.join(out, label, name)
            os.makedirs(folder, exist_ok=True)
            log = os.path.join(out, label, name + ".log")
            wait_for_slot()
            cmd = [PYTHON, os.path.join(REPO, script), folder, "--size", "%dx%d" % (w, h), "--scale", str(s)]
            if args.browser:
                cmd += ["--browser", args.browser]
            t0 = time.monotonic()
            with open(log, "w", encoding="utf-8") as fh:
                code = subprocess.run(cmd, cwd=REPO, stdout=fh, stderr=subprocess.STDOUT).returncode
            pictures = sorted(f for f in os.listdir(folder) if f.endswith(".png") and not f.startswith("fail-"))
            index["runs"].append({"size": label, "tool": name, "exit_code": code, "pictures": pictures, "log": log})
            ok = ok and code == 0
            print("%s %s: exit %d, %d pictures, %d s, log %s" % (label, name, code, len(pictures), time.monotonic() - t0, log), flush=True)
            with open(os.path.join(out, "index.json"), "w", encoding="utf-8") as fh:
                json.dump(index, fh, indent=2)
                fh.write("\n")
    with open(os.path.join(out, "index.json"), "w", encoding="utf-8") as fh:
        json.dump(index, fh, indent=2)
        fh.write("\n")
    print("index: %s (%s)" % (os.path.join(out, "index.json"), "every run exited 0" if ok else "SOME RUN FAILED"))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
