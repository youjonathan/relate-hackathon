"""A check run on one video (docs/video.md): fetch it, sample frames, run the code checks, write `report.json`.

The run's folder is `crew.home_of(copy)/video/checks/<id>/`: the video (`input.<ext>`), `frames/`, `report.json`.
Helpers judge the other rules in piece 2 (`judge_with_helpers`); here they are not run and the report says so.
"""

import hashlib
import json
import os
import re
import secrets
import shutil
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from . import codechecks, media, rules as rules_mod

MAX_DOWNLOAD = 500 * 1024 * 1024    # a linked video is refused above this many bytes
DOWNLOAD_TIMEOUT = 30               # seconds without an answer from the address
PAGE_HOSTS = ("youtube.com", "youtu.be", "vimeo.com")   # addresses of a page, not of a video file
YT_DLP_TIMEOUT = 900
_UNIT = {"minute": 60, "minutes": 60, "min": 60, "mins": 60, "second": 1, "seconds": 1, "sec": 1, "secs": 1}
_NUM = r"([0-9]+(?:\.[0-9]+)?)"
_UNITS = r"(minutes?|mins?|seconds?|secs?)"


class CheckError(Exception):
    """One plain line."""


def home(copy) -> Path:
    from .. import crew
    return crew.home_of(Path(copy))


def checks_dir(copy) -> Path:
    return home(copy) / "video" / "checks"


def parse_limit(words: str):
    """`(low, high)` seconds from words such as `1-2 minutes`, `under 3 minutes`, `90 seconds`, `2 min`; None when
    the words give no length."""
    text = words.lower().replace("–", "-").replace("—", "-")
    m = re.search(_NUM + r"\s*(?:-|to)\s*" + _NUM + r"\s*" + _UNITS, text)
    if m:
        k = _UNIT[m.group(3)]
        return float(m.group(1)) * k, float(m.group(2)) * k
    m = re.search(r"(under|less than|at most|no more than|up to|within|maximum of|max)\s+" + _NUM + r"\s*" + _UNITS, text)
    if m:
        return None, float(m.group(2)) * _UNIT[m.group(3)]
    m = re.search(r"(over|more than|at least|minimum of|min)\s+" + _NUM + r"\s*" + _UNITS, text)
    if m:
        return float(m.group(2)) * _UNIT[m.group(3)], None
    m = re.search(_NUM + r"\s*" + _UNITS, text)
    if m:
        return None, float(m.group(1)) * _UNIT[m.group(2)]
    return None


def limit_from_items(items: list[dict]):
    """The first required item whose words mention a video and give a length, as `parse_limit` gives it."""
    for it in items:
        words = it.get("words", "")
        if re.search(r"\bvideo\b", words, re.IGNORECASE):
            found = parse_limit(words)
            if found:
                return found
    return None


def _read_copy(copy):
    """`(limit, idea title)` from the copy's graph; each None when the graph has none or cannot be read."""
    from .. import cli, demo, demostate, event, eventstate
    from ..copy import Copy
    conn = cli._open_read_only(Copy.open(copy))
    try:
        reader = demostate.Reader(conn)
        current = demo.pick_current(reader(event.CURRENT_EVENTS))
        limit = limit_from_items(eventstate.read_event(reader, current)["items"]) if current else None
        ideas = reader(demostate.IDEAS)
        return limit, (ideas[0]["title"] if len(ideas) == 1 else None)
    finally:
        conn.close()


def read_copy(copy):
    try:
        return _read_copy(copy)
    except Exception:   # a copy with no event or no idea, or a graph in use, only means no limit and no name here
        return None, None


def read_transcript(path) -> list[dict]:
    """The segments `[{"start", "end", "text"}]` of an `.srt`, `.vtt` or plain text file (plain lines have no times)."""
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as e:
        # stand-in words (picks page)
        raise CheckError(f"cannot read the transcript {path}: {getattr(e, 'strerror', None) or 'not text'}") from None
    stamp = re.compile(r"((?:\d+:)?\d+:\d+[.,]\d+)\s*-->\s*((?:\d+:)?\d+:\d+[.,]\d+)")

    def seconds(s: str) -> float:
        parts = s.replace(",", ".").split(":")
        return sum(float(p) * 60 ** i for i, p in enumerate(reversed(parts)))

    segments = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n")):
        lines = block.strip().split("\n")
        for i, line in enumerate(lines):
            m = stamp.search(line)
            if m:
                words = " ".join(re.sub(r"<[^>]+>", "", x).strip() for x in lines[i + 1:] if x.strip())
                if words:
                    segments.append({"start": seconds(m.group(1)), "end": seconds(m.group(2)), "text": words})
                break
    if segments:
        return segments
    if "-->" in text:
        return []
    return [{"start": None, "end": None, "text": line.strip()} for line in text.splitlines()
            if line.strip() and line.strip() != "WEBVTT"]


def new_id(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(2)


def sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(url: str, target: Path) -> Path:
    """The video at an `http(s)` address, at most `MAX_DOWNLOAD` bytes; a page address needs `yt-dlp`."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        # stand-in words (picks page)
        raise CheckError("the link must be an http or https address")
    host = (parts.hostname or "").lower()
    if any(host == h or host.endswith("." + h) for h in PAGE_HOSTS):
        return _yt_dlp(url, target)
    out = target.with_suffix(Path(parts.path).suffix[:8] or ".mp4")
    try:
        with urllib.request.urlopen(url, timeout=DOWNLOAD_TIMEOUT) as r:
            if r.headers.get_content_type() == "text/html":
                return _yt_dlp(url, target)
            size = r.headers.get("Content-Length")
            if size and size.isdigit() and int(size) > MAX_DOWNLOAD:
                # stand-in words (picks page)
                raise CheckError("that video is larger than 500 MB: not downloaded")
            got = 0
            with open(out, "wb") as f:
                while chunk := r.read(1 << 20):
                    got += len(chunk)
                    if got > MAX_DOWNLOAD:
                        out.unlink(missing_ok=True)
                        # stand-in words (picks page)
                        raise CheckError("that video is larger than 500 MB: not downloaded")
                    f.write(chunk)
    except urllib.error.URLError as e:
        out.unlink(missing_ok=True)
        # stand-in words (picks page)
        raise CheckError(f"cannot download {url}: {getattr(e, 'reason', e)}") from None
    except OSError as e:
        out.unlink(missing_ok=True)
        # stand-in words (picks page)
        raise CheckError(f"cannot download {url}: {e.strerror or type(e).__name__}") from None
    return out


def _yt_dlp(url: str, target: Path) -> Path:
    import subprocess
    program = shutil.which("yt-dlp")
    if not program:
        # stand-in words (picks page)
        raise CheckError("that address is a web page, not a video file; a page link needs yt-dlp, which is not installed. "
                         "Download the video and give the file with --file")
    try:
        r = subprocess.run([program, "--no-playlist", "--max-filesize", "500M", "-o", str(target) + ".%(ext)s", url],
                           capture_output=True, text=True, timeout=YT_DLP_TIMEOUT, stdin=subprocess.DEVNULL)
    except (subprocess.TimeoutExpired, OSError):
        # stand-in words (picks page)
        raise CheckError("yt-dlp did not finish getting that video") from None
    found = sorted(target.parent.glob(target.name + ".*"))
    if r.returncode != 0 or not found:
        # stand-in words (picks page)
        raise CheckError("yt-dlp could not get that video")
    return found[0]


def fetch(folder: Path, file=None, url=None) -> Path:
    """The input in the run's folder: a file hard-linked (else copied), or a link downloaded."""
    folder.mkdir(parents=True, exist_ok=True)
    if url:
        return download(url, folder / "input")
    src = Path(file)
    if not src.is_file():
        # stand-in words (picks page)
        raise CheckError(f"there is no video file at {src}")
    target = folder / ("input" + (src.suffix[:8] or ".mp4"))
    try:
        os.link(src, target)
    except OSError:
        shutil.copyfile(src, target)
    return target


def judge_with_helpers(run: dict) -> list[dict]:
    """The notes helpers add on the rules a program cannot measure (piece 2 fills this in); none for now."""
    return []


def run_check(copy, project, file=None, url=None, transcript=None, limit_seconds=None, product=None,
              helpers=True) -> dict:
    """One check; returns the report (also written as `report.json`). `CheckError` or `MediaError` say in one line what failed."""
    copy = Path(copy)
    media.tool("ffmpeg")
    media.tool("ffprobe")
    data = rules_mod.load(rules_mod.rules_path(project))
    segments = read_transcript(transcript) if transcript else None
    rid = new_id()
    folder = checks_dir(copy) / rid
    try:
        path = fetch(folder, file, url)
        info = media.probe(path)
        if info["seconds"] > media.MAX_SECONDS:
            # stand-in words (picks page)
            raise CheckError(f"the video is {codechecks.mmss(info['seconds'])} long: the check takes videos up to "
                             f"{codechecks.mmss(media.MAX_SECONDS)}")
        event_limit, title = read_copy(copy)
        limit = (None, float(limit_seconds)) if limit_seconds else event_limit
        cuts = media.cut_times(path)
        frames = media.sample_frames(path, folder / "frames", info["seconds"], cuts)
        ctx = codechecks.Context(path=path, info=info, cuts=cuts, frames=frames, segments=segments, limit=limit,
                                 product=product or title)
        notes, skipped = codechecks.run(ctx, data["rules"])
        on = [r for r in data["rules"] if r["on"]]
        report = {"id": rid, "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                  "input": {"name": Path(file).name if file else Path(urllib.parse.urlsplit(url).path).name or url,
                            "sha256": sha256(path), "seconds": info["seconds"]},
                  "limit_seconds": limit[1] if limit else None, "limit_low_seconds": limit[0] if limit else None,
                  "notes": notes, "for_a_person": [r["id"] for r in on if r["check"] == "eye"],
                  "skipped": skipped, "helpers": {"state": "not run"}, "dropped": 0}
        if helpers:
            report["notes"] = sorted(notes + judge_with_helpers(report), key=lambda n: (n["at"], n["rule"]))
        (folder / "report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        return report
    except BaseException:
        if not (folder / "report.json").exists():
            shutil.rmtree(folder, ignore_errors=True)
        raise


def reports(copy) -> list[dict]:
    """Every report of the copy, oldest first."""
    found = []
    for p in sorted(checks_dir(copy).glob("*/report.json")):
        try:
            found.append(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return found


def latest(copy) -> dict | None:
    found = reports(copy)
    return found[-1] if found else None


def report_of(copy, check_id: str) -> dict:
    for r in reports(copy):
        if r["id"] == check_id:
            return r
    # stand-in words (picks page)
    raise CheckError(f"there is no check {check_id} for this copy")
