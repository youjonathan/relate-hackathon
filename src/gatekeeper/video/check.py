"""A check run on one video (docs/video.md): fetch it, sample frames, run the code checks, write `report.json`.

The run's folder is `crew.home_of(copy)/video/checks/<id>/`: the video (`input.<ext>`), `frames/`, `report.json`.
Helpers judge the other rules (`helpers.judge`) unless the check is run with `--no-helpers`; then the report says "not run".
"""

import hashlib
import http.client
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from . import codechecks, media, rules as rules_mod

MAX_DOWNLOAD = 500 * 1024 * 1024    # a linked video is refused above this many bytes
DOWNLOAD_TIMEOUT = 30               # seconds without an answer from the address
DOWNLOAD_DEADLINE = 120             # seconds for the whole download, however slowly the address keeps answering
ALLOW_LOCAL_ADDRESSES = False       # tests turn this on to serve a video from this machine; never set otherwise
PAGE_HOSTS = ("youtube.com", "youtu.be", "vimeo.com")   # addresses of a page, not of a video file
YT_DLP_TIMEOUT = 900
_UNIT = {"minute": 60, "minutes": 60, "min": 60, "mins": 60, "second": 1, "seconds": 1, "sec": 1, "secs": 1}
_NUM = r"([0-9]+(?:\.[0-9]+)?)"
_UNITS = r"(minutes?|mins?|seconds?|secs?)"
_GAP = r"\s*-?\s*"                   # a hyphen may sit between a number and its unit ("3-minute max")


class CheckError(Exception):
    """One plain line."""


def copy_of(copy) -> Path:
    """The copy folder as an absolute path, so `.` inside a copy still has its team home beside it, as in `crew.py`."""
    return Path(copy).resolve()


def home(copy) -> Path:
    from .. import crew
    return crew.home_of(copy_of(copy))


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
    m = re.search(r"(under|less than|at most|no more than|up to|within|maximum of|max)\s+" + _NUM + _GAP + _UNITS, text)
    if m:
        return None, float(m.group(2)) * _UNIT[m.group(3)]
    m = re.search(r"(over|more than|at least|minimum of|min)\s+" + _NUM + _GAP + _UNITS, text)
    if m:
        return float(m.group(2)) * _UNIT[m.group(3)], None
    m = re.search(_NUM + _GAP + _UNITS, text)
    if m:
        return None, float(m.group(1)) * _UNIT[m.group(2)]
    m = re.search(r"\b([0-9]{1,2}):([0-5][0-9])\b(?!\s*[ap]\.?m)", text)   # "a 2:30 video"; not a clock time such as 6:00pm
    if m:
        return None, int(m.group(1)) * 60.0 + int(m.group(2))
    return None


def limit_from_items(items: list[dict]):
    """The first required item whose words mention a video and give a length, as `parse_limit` gives it."""
    for it in items:
        words = it.get("words", "")
        if re.search(r"\bvideos?\b", words, re.IGNORECASE):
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
        current = demo.pick_current(reader(event.CURRENT_EVENTS))   # no signed event: no rows, so no limit
        limit = limit_from_items(eventstate.read_event(reader, current)["items"]) if current else None
        ideas = reader(demostate.IDEAS)
        return limit, (ideas[0]["title"] if len(ideas) == 1 else None)
    finally:
        conn.close()


def read_copy(copy):
    """`(limit, idea title)`; each None when the folder is no copy or the graph is in use (`CliError`, `CopyError`) or
    holds no signed event or no single idea. Any other error is a bug and is not hidden."""
    from ..cli import CliError
    from ..copy import CopyError
    try:
        return _read_copy(copy)
    except (CliError, CopyError, OSError):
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


def _refuse_address(host: str, port) -> None:
    """Refuse a host that resolves to this machine or a private or link-local network: the page route will take links
    from the team's browser, and a link must not reach what only this machine can see."""
    if ALLOW_LOCAL_ADDRESSES:
        return
    try:
        found = {a[4][0] for a in socket.getaddrinfo(host, port or None, type=socket.SOCK_STREAM)}
    except (OSError, UnicodeError):
        return      # an address that does not resolve fails in the download itself, in one plain line
    for text in found:
        ip = ipaddress.ip_address(text.split("%")[0])
        if (ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_unspecified or ip.is_multicast
                or ip.is_reserved):
            # stand-in words (picks page)
            raise CheckError("that link points at this machine or a private network: not downloaded")


def _check_link(url: str) -> urllib.parse.SplitResult:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        # stand-in words (picks page)
        raise CheckError("the link must be an http or https address")
    _refuse_address(parts.hostname or "", parts.port)
    return parts


class _Redirects(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to an http or https address that is not on this machine or a private network."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urllib.parse.urljoin(req.full_url, newurl)
        if urllib.parse.urlsplit(target).scheme not in ("http", "https"):
            # stand-in words (picks page)
            raise CheckError("the link sends you on to an address that is not http or https: not followed")
        _check_link(target)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url: str, target: Path) -> Path:
    """The video at an `http(s)` address, at most `MAX_DOWNLOAD` bytes and `DOWNLOAD_DEADLINE` seconds; a page address needs `yt-dlp`."""
    parts = _check_link(url)
    host = (parts.hostname or "").lower()
    if any(host == h or host.endswith("." + h) for h in PAGE_HOSTS):
        return _yt_dlp(url, target)
    out = target.with_suffix(Path(parts.path).suffix[:8] or ".mp4")
    started = time.monotonic()
    try:
        with urllib.request.build_opener(_Redirects).open(url, timeout=DOWNLOAD_TIMEOUT) as r:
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
                        # stand-in words (picks page)
                        raise CheckError("that video is larger than 500 MB: not downloaded")
                    if time.monotonic() - started > DOWNLOAD_DEADLINE:
                        # stand-in words (picks page)
                        raise CheckError(f"the download took more than {DOWNLOAD_DEADLINE} seconds: stopped")
                    f.write(chunk)
    except urllib.error.URLError as e:
        out.unlink(missing_ok=True)
        # stand-in words (picks page)
        raise CheckError(f"cannot download {url}: {getattr(e, 'reason', e)}") from None
    except (OSError, http.client.HTTPException) as e:
        out.unlink(missing_ok=True)
        # stand-in words (picks page)
        raise CheckError(f"cannot download {url}: {getattr(e, 'strerror', None) or type(e).__name__}") from None
    except CheckError:
        out.unlink(missing_ok=True)
        raise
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


def run_check(copy, project, file=None, url=None, transcript=None, limit_seconds=None, product=None,
              helpers=True, claude="claude", minutes=None, cap_usd=None) -> dict:
    """One check; returns the report (also written as `report.json`). `CheckError`, `MediaError` or `HelperError` say in
    one line what failed. With `helpers` the rules a program cannot measure are judged by helpers (`helpers.py`); that
    needs `claude`, and a missing or logged-out one is refused before anything is fetched."""
    from . import helpers as helpers_mod
    copy = copy_of(copy)
    media.tool("ffmpeg")
    media.tool("ffprobe")
    if helpers:
        helpers_mod.preflight(claude)
    data = rules_mod.load_or_starter(project)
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
            found = helpers_mod.judge(folder, path, data["rules"], info["seconds"], cuts, frames, segments, claude=claude,
                                      minutes=minutes if minutes is not None else helpers_mod.DEFAULT_MINUTES,
                                      cap_usd=cap_usd if cap_usd is not None else helpers_mod.DEFAULT_CAP_USD)
            report["notes"] = sorted(notes + found["notes"], key=lambda n: (n["at"], n["rule"]))
            report["skipped"].update(found["skipped"])
            report["helpers"], report["dropped"] = found["helpers"], found["dropped"]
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
