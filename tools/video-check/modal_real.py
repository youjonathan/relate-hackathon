"""Prove the demo video feature with the real helpers, the real drawing and the real filming, on Modal (never on the laptop).

    /opt/miniconda3/bin/modal run --detach tools/video-check/modal_real.py --case check --video PATH.mp4 [--transcript FILE] --out EVIDENCE_DIR [--stand-in] [--limit-seconds N]
    /opt/miniconda3/bin/modal run --detach tools/video-check/modal_real.py --case make --out EVIDENCE_DIR [--stand-in]

`--case check` runs `python -m gatekeeper video check` on the video; `--case make` plays the saved example into a team copy, serves it
with the page server and runs the whole make (script, film, moments, picks, render, check). With the helpers' token from the Keychain
(`tools/real-session/claude_token.py`) the helpers are real `claude -p` sessions and the run spends that login's Claude Code usage;
`--stand-in` uses `tests/video_standin.py` and no token (no usage). The token is read on the Mac, goes to the container as one
argument of the remote call, is written there to a mode 600 file that a `claude` wrapper reads, and is never in an argument list,
a log, the image or the evidence (the evidence is searched for it and cleaned before it is sent back). Only its length is printed.
Everything under /out comes back into --out. The container (Debian, Python 3.12, Node 22, `ffmpeg`, fonts, Playwright with Chromium
in its own Python at /opt/pw, the repo's tracked files with `./setup`, Claude Code from Anthropic's installer) ends by itself; this
folder is added last. Do not edit files under `tools/` or `src/` while a run is starting. Details: tools/video-check/README.md.
"""
import base64
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

import modal

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
NODE_VERSION = "22.23.5"      # as checks/modal_tests.py
NODE_SHA256 = "c54118104acc524633b5abe106bbf44a53126ec8b4e5fa105cb92b5d7de8a1a1"
REPO_IN_BOX = "/home/tester/repo"
OWN = "tools/video-check/"
TOKEN_FILE = "/home/tester/.relate-claude-token"
BROWSERS = "/opt/pw-browsers"
PW_PYTHON = "/opt/pw/bin/python"
CASES = ("check", "make")
CAP_USD = 3.0            # the check's cap, as the feature's default
MAKE_CAP_USD = 2.5       # each of the make's two helper steps; together at most 5 dollars
MINUTES = 10
EXAMPLE = "demo/sessions/example"
CLOCK = "datetime(2026, 11, 28, 11, 30, tzinfo=timezone.utc)"   # the example's clock, as tools/screen-stills/stills.py serves it
SERVE = ("import sys; from datetime import datetime, timezone; from gatekeeper import demostate, pageserver; "
         "demostate.utcnow = lambda: %s; sys.exit(pageserver.main(sys.argv[1:]))") % CLOCK
# the token is the only way in (the pattern of tools/real-session/modal_machine.py WRAPPER, with this box's paths)
WRAPPER = ("#!/bin/sh\n"
           "for v in $(env | sed -n 's/^\\(CLAUDE_CODE_[A-Za-z0-9_]*\\)=.*/\\1/p'); do unset \"$v\"; done\n"
           "unset CLAUDECODE ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN ANTHROPIC_BASE_URL ANTHROPIC_FOUNDRY_API_KEY\n"
           "CLAUDE_CODE_OAUTH_TOKEN=$(cat " + TOKEN_FILE + ") && export CLAUDE_CODE_OAUTH_TOKEN\n"
           "exec /home/tester/.local/bin/claude \"$@\"\n")
# the command the video steps run as `--claude`: it keeps each helper's prompt (the standard input of a `-p` call) in /out/prompts, then runs the real
# target (`claude`, the wrapper that brings the token, or the stand-in file). The prompt holds no token.
RECORDER = "/work/record_claude.sh"


def recorder_text(target: str) -> str:
    return ("#!/bin/sh\n"
            "case \" $* \" in *\" -p \"*) f=/out/prompts/$(date +%s%N)-$$.txt; cat > \"$f\"; exec " + target + " \"$@\" < \"$f\" ;; esac\n"
            "exec " + target + " \"$@\"\n")


# run by the repo's own Python under the user `tester`: draws each template on a real clip and checks the pieces the render relies on
PARTS = r'''
import json, subprocess, sys
from pathlib import Path
from gatekeeper.video import media, templates
clip, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
res = {"drawtext_filter": media.has_filter("drawtext"), "font": templates.plain_font(), "drew": {}}
def frames(p):
    r = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries", "stream=nb_read_frames",
                        "-of", "csv=p=0", str(p)], capture_output=True, text=True)
    return int(r.stdout.strip() or 0)
def draw(name, words, clips, tag=None):
    tag = tag or name
    m = {"id": "P-" + tag, "line": "L1", "kind": "words", "shows": "", "words": words, "clips": [str(c) for c in clips]}
    still = out / (tag + ".png")
    try:
        templates.TEMPLATES[name].draw(m, 2.0, out / (tag + ".mp4"), {"dir": out, "warnings": [], "product": "Clipboard",
                                       "sentence": "Clipboard keeps a team's shift list in one place.", "still": (1.0, still)})
    except Exception as e:
        res["drew"][tag] = {"ok": False, "error": str(e)[:300]}
        return
    n = frames(out / (tag + ".mp4"))
    if not still.is_file():   # `plain` is drawn by ffmpeg and makes no still of its own: take the frame at 1 s
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "1", "-i", str(out / (tag + ".mp4")), "-frames:v", "1", str(still)], capture_output=True)
    res["drew"][tag] = {"ok": n == 60, "frames": n, "still_bytes": still.stat().st_size if still.is_file() else 0}
words = "Emma swaps a shift in two taps."
for name, clips in (("screen", [clip]), ("screen-tilt", [clip]), ("split", [clip, clip]), ("words", []), ("ending", [])):
    draw(name, words, clips)
draw("screen", words, [], "screen-noclip")
draw("plain", words, [], "plain")
draw("plain", " ", [], "plain-blank")
d = res["drew"]
res["chromium_read_pictures"] = bool(d["screen"].get("ok") and d["screen-noclip"].get("ok") and d["screen"]["still_bytes"] > 1.05 * d["screen-noclip"]["still_bytes"])
res["drawtext_drew"] = bool(res["drawtext_filter"] and res["font"] and "DejaVu" in res["font"] and d["plain"].get("ok") and d["plain-blank"].get("ok")
                            and d["plain"]["still_bytes"] > 1.05 * d["plain-blank"]["still_bytes"])
res["ok"] = bool(all(v["ok"] for v in d.values()) and res["chromium_read_pictures"] and res["drawtext_drew"])
(out / "parts.json").write_text(json.dumps(res, indent=1) + "\n")
print(json.dumps({k: v for k, v in res.items() if k != "drew"}))
sys.exit(0 if res["ok"] else 1)
'''

app = modal.App("relate-video-real")

image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("git", "curl", "ca-certificates", "procps", "lsof", "unzip", "python3", "xz-utils", "ffmpeg", "fontconfig", "fonts-dejavu-core")
    .run_commands(
        f"curl -fsSL https://nodejs.org/dist/v{NODE_VERSION}/node-v{NODE_VERSION}-linux-x64.tar.gz -o /tmp/node.tar.gz",
        f'echo "{NODE_SHA256}  /tmp/node.tar.gz" | sha256sum -c -',
        "tar -xzf /tmp/node.tar.gz -C /usr/local --strip-components=1 --no-same-owner && rm /tmp/node.tar.gz && node --version",
        "ffmpeg -hide_banner -filters | grep -w drawtext && test -f /usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
        # Playwright and its Chromium live in their own Python, found through RELATE_VIDEO_PYTHON (never the repo's .venv)
        f"/usr/local/bin/python -m venv /opt/pw && /opt/pw/bin/pip install --no-cache-dir playwright && "
        f"PLAYWRIGHT_BROWSERS_PATH={BROWSERS} /opt/pw/bin/playwright install --with-deps chromium && chmod -R a+rX {BROWSERS}",
        "useradd -m tester && mkdir -p /out /work && chown tester /out /work",
        # Claude Code for the user that runs the helpers, from Anthropic's installer; no login: the wrapper brings the token at run time
        "su tester -c 'curl -fsSL https://claude.ai/install.sh | bash' && su tester -c '/home/tester/.local/bin/claude --version'",
    )
)
if modal.is_local():
    STAGE = Path(tempfile.mkdtemp(prefix="relate-video-real-stage-"))
    tracked = subprocess.run(["git", "ls-files", "-z"], cwd=REPO, capture_output=True, text=True, check=True).stdout.split("\0")
    for rel in tracked:
        src = REPO / rel
        if rel and not rel.startswith(OWN) and src.is_file():
            (STAGE / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, STAGE / rel)
    image = (
        image.add_local_dir(STAGE, REPO_IN_BOX, copy=True)
        .run_commands(
            f"chown -R tester:tester {REPO_IN_BOX}",
            f"cd {REPO_IN_BOX} && chmod 755 setup tests/video_standin.py && su tester -c 'DO_NOT_TRACK=1 ./setup' && test -x .venv/bin/python",
        )
        .add_local_dir(HERE, "/work/check")
    )


# ---- plain pieces (no Modal call; tests/test_video_modal_real.py) -------------------------------------------------------

class ProofError(Exception):
    """One plain line."""


def check_args(case, video="", transcript="", out="", stand_in=False, limit_seconds=0.0) -> None:
    """Raises ProofError (one plain line) when the arguments cannot run."""
    if case not in CASES:
        raise ProofError(f"--case is check or make, not {case!r}")
    if not out:
        raise ProofError("say where the evidence goes: --out EVIDENCE_DIR")
    if case == "check":
        if not video:
            raise ProofError("--case check needs --video PATH.mp4")
        if not Path(video).is_file():
            raise ProofError(f"the video {video} is not a file")
        if transcript and not Path(transcript).is_file():
            raise ProofError(f"the transcript {transcript} is not a file")
    elif video or transcript:
        raise ProofError("--video and --transcript belong to --case check")
    if limit_seconds and limit_seconds < 0:
        raise ProofError("--limit-seconds must be more than 0")


def keychain_token() -> str | None:
    """The helpers' token from the Mac's Keychain (`tools/real-session/claude_token.py`), or None."""
    sys.path[:0] = [str(REPO / "tools" / "real-session")]
    try:
        from claude_token import read_token
    finally:
        del sys.path[0]
    return read_token()


def token_for(stand_in: bool, reader=keychain_token) -> str:
    """The token to send ('' with --stand-in, which reads none). With none stored: one plain line, ProofError."""
    if stand_in:
        return ""
    token = reader()
    if not token:
        raise ProofError("no Claude token is stored in the Keychain; run tools/real-session/claude_token.py store, or use --stand-in")
    return token


def claude_command(stand_in: bool) -> str:
    """The `--claude` command the video steps run: the recorder (RECORDER), which runs `target_of(stand_in)`."""
    return RECORDER


def target_of(stand_in: bool) -> str:
    """What the recorder runs: the stand-in file, or `claude` (the wrapper that uses the token file)."""
    return f"{REPO_IN_BOX}/tests/video_standin.py" if stand_in else "/usr/local/bin/claude"


def video_argv(sub, copy, project, *extra) -> list[str]:
    """The argument list of one `python -m gatekeeper video` step. Holds paths, numbers and flags; never a token."""
    return [f"{REPO_IN_BOX}/.venv/bin/python", "-m", "gatekeeper", "video", sub, str(copy), "--project", str(project), *extra]


def helper_flags(claude, cap_usd) -> list[str]:
    return ["--claude", claude, "--minutes", str(MINUTES), "--cap-usd", str(cap_usd)]


def list_out(out_dir) -> list[tuple[str, int]]:
    """Every file under the evidence folder, as (path relative to it, bytes), sorted."""
    root = Path(out_dir)
    return sorted((str(p.relative_to(root)), p.stat().st_size) for p in root.rglob("*") if p.is_file())


def scrub(out_dir, token: str) -> list[str]:
    """Replaces the token in every evidence file that holds it (text or not); returns those files' names. Nothing with no token."""
    found = []
    if not token:
        return found
    raw = token.encode()
    for p in Path(out_dir).rglob("*"):
        if p.is_file() and not p.is_symlink():
            data = p.read_bytes()
            if raw in data:
                p.write_bytes(data.replace(raw, b"[token removed]"))
                found.append(str(p.relative_to(out_dir)))
    return found


def clock(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 60}:{s % 60:02d}"


def notes_md(report: dict) -> str:
    """Each note of a check's report as `0:41  R14  words  (frame)`, one line each."""
    lines = [f"{clock(n['at'])}  {n['rule']}  {n['says']}  ({n['frame']})" for n in report.get("notes", [])]
    return "\n".join(lines) + ("\n" if lines else "")


def result_line(case: str, ok: bool, detail) -> str:
    return f"{case} PASS {json.dumps(detail, sort_keys=True)}" if ok else f"{case} FAIL {detail}"


# ---- in the container ---------------------------------------------------------------------------------------------------

def tester_env(extra=None) -> dict:
    env = {"PATH": f"{REPO_IN_BOX}/.venv/bin:/usr/local/bin:/usr/bin:/bin", "HOME": "/home/tester", "USER": "tester", "LANG": "C.UTF-8",
           "DO_NOT_TRACK": "1", "PYTHONPATH": "src", "RELATE_SWITCHES_ON": "video", "RELATE_VIDEO_PYTHON": PW_PYTHON,
           "PLAYWRIGHT_BROWSERS_PATH": BROWSERS, "COLUMNS": "2000"}
    env.update(extra or {})
    return env


class Box:
    """Runs commands as the user `tester` and keeps everything they print (never the token: it is only ever in a file)."""

    def __init__(self, log):
        import pwd
        u = pwd.getpwnam("tester")
        self.uid, self.gid = u.pw_uid, u.pw_gid
        self.log = log

    def run(self, argv, timeout=1800, env=None, cwd=REPO_IN_BOX, say=None) -> tuple[int, str]:
        say = say or " ".join(str(a) for a in argv)[:300]
        self.log.append(f"$ {say}\n")
        print(f"$ {say}", flush=True)
        try:
            r = subprocess.run([str(a) for a in argv], env=env or tester_env(), cwd=cwd, user=self.uid, group=self.gid,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=timeout)
            code, text = r.returncode, r.stdout
        except subprocess.TimeoutExpired as e:
            code, text = 124, (e.stdout or b"").decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
            text += f"\n(stopped after {timeout} s)\n"
        print(text, end="", flush=True)
        self.log.append(text + f"[exit {code}]\n")
        return code, text

    def start(self, argv, env=None, cwd=REPO_IN_BOX, log_path=None) -> subprocess.Popen:
        self.log.append(f"$ (background) {' '.join(str(a) for a in argv)[:200]}\n")
        return subprocess.Popen([str(a) for a in argv], env=env or tester_env(), cwd=cwd, user=self.uid, group=self.gid,
                                stdout=open(log_path, "w") if log_path else subprocess.DEVNULL, stderr=subprocess.STDOUT)


def play_copy(box: Box, base: Path) -> tuple[Path, str]:
    """Plays the saved example into `base` (as ./try does) and returns (the copy folder, its person's name)."""
    code, _ = box.run([f"{REPO_IN_BOX}/.venv/bin/python", "-m", "gatekeeper.session", "play", EXAMPLE, "--into", str(base), "--pace", "instant"],
                      timeout=300)
    copies = sorted(p for p in base.iterdir() if (p / "graph").is_dir()) if code == 0 and base.is_dir() else []
    if not copies:
        raise ProofError("playing the saved example made no team copy")
    return copies[0], copies[0].name


def team_home(copy: Path) -> Path:
    return copy.parent / "video"


def newest_dir(parent: Path):
    found = sorted(p for p in parent.iterdir() if p.is_dir()) if parent.is_dir() else []
    return found[-1] if found else None


def copy_tree(src: Path, dst: Path, skip=("pieces",), max_bytes=80_000_000) -> None:
    for p in sorted(src.rglob("*")):
        rel = p.relative_to(src)
        if p.is_file() and not p.is_symlink() and not any(part in skip for part in rel.parts) and p.stat().st_size <= max_bytes:
            (dst / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dst / rel)


def helper_evidence(check_dir: Path, report: dict, dst: Path) -> None:
    """The report, each frame and sheet a note points at, and the helpers' prompts and transcripts."""
    dst.mkdir(parents=True, exist_ok=True)
    shutil.copy2(check_dir / "report.json", dst / "report.json")
    (dst / "notes.md").write_text(notes_md(report), encoding="utf-8")
    for n in report.get("notes", []):
        for sub in ("sheets", "frames"):
            f = check_dir / sub / n["frame"]
            if f.is_file():
                (dst / sub).mkdir(exist_ok=True)
                shutil.copy2(f, dst / sub / n["frame"])
                break
    if (check_dir / "helpers").is_dir():
        copy_tree(check_dir / "helpers", dst / "helpers")


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def case_check(box: Box, case_args: dict, out: Path) -> tuple[bool, object]:
    work = Path("/work/run-check")
    work.mkdir(parents=True, exist_ok=True)
    os.chown(work, box.uid, box.gid)
    copy, person = play_copy(box, work / "team")
    project = work / "project"
    project.mkdir()
    os.chown(project, box.uid, box.gid)
    video = work / case_args["video_name"]
    video.write_bytes(case_args["video"])
    os.chown(video, box.uid, box.gid)
    argv = video_argv("check", copy, project) + ["--file", str(video), *helper_flags(claude_command(case_args["stand_in"]), CAP_USD)]
    if case_args.get("transcript"):
        tr = work / case_args["transcript_name"]
        tr.write_bytes(case_args["transcript"])
        os.chown(tr, box.uid, box.gid)
        argv += ["--transcript", str(tr)]
    if case_args.get("limit_seconds"):
        argv += ["--limit-seconds", str(case_args["limit_seconds"])]
    code, text = box.run(argv, timeout=MINUTES * 60 + 300)
    (out / "check-output.txt").write_text(text, encoding="utf-8")
    check_dir = newest_dir(team_home(copy) / "checks")
    report = read_json(check_dir / "report.json") if check_dir else None
    if code != 0 or report is None:
        return False, f"the check exited {code} and wrote {'no ' if report is None else 'a '}report: {text.strip().splitlines()[-1][:200] if text.strip() else ''}"
    helper_evidence(check_dir, report, out)
    h = report.get("helpers", {})
    if h.get("state") in (None, "not run"):
        return False, "the check ran no helper"
    cost = float(h.get("cost") or 0)
    if not case_args["stand_in"] and cost > CAP_USD:
        return False, f"the helpers cost {cost}, over the cap of {CAP_USD}"
    return True, {"notes": len(report["notes"]), "helper_calls": h.get("calls"), "helpers": h.get("state"), "dropped": report.get("dropped"),
                  "cost": cost, "video_seconds": report["input"].get("seconds"), "stand_in": case_args["stand_in"]}


def wait_page(port: int, server: subprocess.Popen, seconds=60) -> None:
    end = time.time() + seconds
    while time.time() < end:
        if server.poll() is not None:
            raise ProofError("the page server stopped early")
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/changes", timeout=3).read()
            return
        except Exception:
            time.sleep(0.4)
    raise ProofError("the page server did not answer in time")


def case_make(box: Box, case_args: dict, out: Path) -> tuple[bool, object]:
    stand_in = case_args["stand_in"]
    claude = claude_command(stand_in)
    work = Path("/work/run-make")
    work.mkdir(parents=True, exist_ok=True)
    os.chown(work, box.uid, box.gid)
    copy, person = play_copy(box, work / "team")
    project = work / "project"
    project.mkdir()
    os.chown(project, box.uid, box.gid)
    box.run(["git", "init", "-q", str(project)], timeout=60)
    port = 8791
    server = box.start(["python", "-c", SERVE, str(copy), "--port", str(port), "--person", person], log_path=work / "pageserver.log")
    notes_lines = []
    try:
        wait_page(port, server)
        base = f"http://127.0.0.1:{port}/"
        flags = helper_flags(claude, MAKE_CAP_USD)

        def step(sub, *extra, timeout=1800):
            code, text = box.run(video_argv(sub, copy, project, *extra), timeout=timeout)
            (out / f"step-{sub}.txt").write_text(text, encoding="utf-8")
            if code != 0:
                raise ProofError(f"video {sub} exited {code}: {text.strip().splitlines()[-1][:240] if text.strip() else ''}")
            return text

        step("make", *flags)                       # the first make drafts the script with the helper
        step("script", "--approve", "--person", person)
        notes_lines.append(f"The script was approved by {person}, the example's person: a stand-in approval made by this tool, not a human's.")
        step("moments")
        step("film", "--address-base", base, timeout=1500)
        step("picks")
        notes_lines.append("The picks were taken with --first-options (the first option of each open choice), not chosen by a person.")
        rtext = step("render", "--first-options", *flags, timeout=MINUTES * 60 + 1500)
        notes_lines.append("No voice was given, so the cut carries rule 8's note (no human voice)." if "voice" in rtext.lower() or "human" in rtext.lower()
                           else "No voice was given.")
        mk = newest_dir(team_home(copy) / "makes")
        cuts = sorted(mk.glob("cut-*.mp4")) if mk else []
        if not cuts:
            raise ProofError("the render wrote no cut")
        cut = cuts[-1]
        info = read_json(cut.with_suffix(".json")) or {}
        # the pieces the render relies on, drawn on a real filmed clip
        clips = sorted((mk / "clips").glob("*.mp4")) if (mk / "clips").is_dir() else []
        parts_ok, parts = False, {}
        if clips:
            pcode, ptext = box.run([f"{REPO_IN_BOX}/.venv/bin/python", "-c", PARTS, str(clips[0]), str(work / "parts")], timeout=1200,
                                   say="the parts proof (each template drawn on a real clip)")
            parts = read_json(work / "parts" / "parts.json") or {}
            parts_ok = pcode == 0 and bool(parts.get("ok"))
        # evidence
        copy_tree(mk, out / "make")
        for name in ("script.toml", "moments.toml", "film.toml", "rules.toml"):
            if (project / "demo-video" / name).is_file():
                shutil.copy2(project / "demo-video" / name, out / name)
        for f in (cut, cut.with_suffix(".json")):
            shutil.copy2(f, out / f.name)
        if (mk / "picks.html").is_file():
            shutil.copy2(mk / "picks.html", out / "picks.html")
        if (work / "parts").is_dir():
            copy_tree(work / "parts", out / "parts")
        report = info.get("check") or {}
        check_dir = newest_dir(team_home(copy) / "checks")
        creport = read_json(check_dir / "report.json") if check_dir else None
        if creport:
            helper_evidence(check_dir, creport, out)
            report = creport
        state = read_json(mk / "state.json") or {}
        script_cost = float(((state.get("steps") or {}).get("script") or {}).get("cost") or 0)
        h = report.get("helpers", {})
        check_cost = float(h.get("cost") or 0)
        spent = script_cost + check_cost
        notes_lines.append("film: " + ("; ".join(f"{p.name}" for p in clips) or "no clips") + f" filmed from {base} (the page server inside the container).")
        notes_lines.append("parts proved: " + json.dumps({k: v for k, v in parts.items() if k != "drew"}) + " drew: " + json.dumps(parts.get("drew", {})))
        (out / "evidence-notes.txt").write_text("\n".join(notes_lines) + "\n", encoding="utf-8")
        seconds = info.get("seconds")
        if not parts_ok:
            return False, f"the parts proof failed: {json.dumps({k: v for k, v in parts.items() if k != 'drew'})}"
        if not seconds or h.get("state") in (None, "not run"):
            return False, "the cut has no length or its check ran no helper"
        if not stand_in and spent > 2 * MAKE_CAP_USD:
            return False, f"the script and the check cost {spent}, over 5 dollars"
        return True, {"notes": len(report.get("notes", [])), "helper_calls": (h.get("calls") or 0) + 1, "cost": round(spent, 4),
                      "cut_seconds": seconds, "moments": len(clips), "parts": True, "stand_in": stand_in}
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()


def install_token(token: str, box: Box) -> None:
    """Writes the token to a mode 600 file of the user `tester` and puts the wrapper that reads it at /usr/local/bin/claude."""
    fd = os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(token)
    os.chown(TOKEN_FILE, box.uid, box.gid)
    Path("/usr/local/bin/.claude.new").write_text(WRAPPER)
    os.chmod("/usr/local/bin/.claude.new", 0o755)
    os.replace("/usr/local/bin/.claude.new", "/usr/local/bin/claude")


@app.function(image=image, timeout=3300, cpu=2, memory=4096)
def run(case: str, case_args: dict, token: str) -> dict:
    t0 = time.time()
    log: list[str] = []
    box = Box(log)
    os.chmod("/tmp", 0o1777)
    out = Path("/out")
    (out / "prompts").mkdir(exist_ok=True)
    os.chown(out / "prompts", box.uid, box.gid)
    Path(RECORDER).write_text(recorder_text(target_of(not token)))
    os.chmod(RECORDER, 0o755)
    ok, detail = False, "did not run"
    try:
        if token:
            install_token(token, box)
            print(f"the token ({len(token)} characters) is in {TOKEN_FILE} (mode 600); a wrapper uses it", flush=True)
        else:
            print("no token: the helpers are the stand-in", flush=True)
        ok, detail = (case_check if case == "check" else case_make)(box, case_args, out)
    except ProofError as e:
        detail = str(e)
    except Exception as e:   # one plain line, never a traceback with a value in it
        detail = f"{type(e).__name__}: {str(e)[:300]}"
    out.mkdir(exist_ok=True)
    (out / "run-log.txt").write_text("".join(log), encoding="utf-8")
    cleaned = scrub(out, token)
    if cleaned:
        ok, detail = False, f"the token was in {len(cleaned)} evidence file(s) and was removed: {cleaned[:5]}"
    line = result_line(case, ok, detail)
    (out / "result.txt").write_text(line + "\n", encoding="utf-8")
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        t.add("/out", arcname=".")
    return {"line": line, "ok": ok, "seconds": round(time.time() - t0, 1), "out_tgz": base64.b64encode(buf.getvalue()).decode()}


@app.local_entrypoint()
def main(case: str = "check", video: str = "", transcript: str = "", out: str = "", stand_in: bool = False, limit_seconds: float = 0.0):
    try:
        check_args(case, video, transcript, out, stand_in, limit_seconds)
        token = token_for(stand_in)
    except ProofError as e:
        print(e)
        raise SystemExit(1)
    args = {"stand_in": stand_in, "limit_seconds": limit_seconds}
    if case == "check":
        args.update(video=Path(video).read_bytes(), video_name="video" + (Path(video).suffix or ".mp4"))
        if transcript:
            args.update(transcript=Path(transcript).read_bytes(), transcript_name="transcript" + Path(transcript).suffix)
    print(f"{case}: {'stand-in helpers, no token' if stand_in else f'real helpers; the token is {len(token)} characters (not shown)'}", flush=True)
    r = run.remote(case, args, token)
    Path(out).mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(base64.b64decode(r["out_tgz"])), mode="r:gz") as t:
        t.extractall(out, members=[m for m in t if m.isfile() or m.isdir()], filter="data")
    print(r["line"])
    print(f"container ran {r['seconds']} s; evidence in {out}")
    if not r["ok"]:
        raise SystemExit(1)
