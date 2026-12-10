"""`ffprobe` and `ffmpeg` for the video check (docs/video.md): standard library plus the two programs found on the PATH.
Every call is an argument list with a time limit, never a shell string."""

import json
import re
import shutil
import subprocess
from pathlib import Path

FRAME_WIDTH = 960            # sampled frames are JPEGs this wide
SCENE = 0.3                  # ffmpeg's scene score above which a frame starts a new shot
GRAY = 8                     # the gray picture used for brightness and the hash is GRAY x GRAY
MAX_SECONDS = 1800           # a longer video is refused: a demo video is minutes, and sampling it would take long
PROBE_TIMEOUT = 60
CALL_TIMEOUT = 300           # one ffmpeg pass over a whole video
FRAME_TIMEOUT = 60           # one frame


class MediaError(Exception):
    """One plain line."""


def tool(name: str) -> str:
    path = shutil.which(name)
    if not path:
        # stand-in words (picks page)
        raise MediaError(f"{name} is not installed here, so the video check cannot run (install ffmpeg)")
    return path


def _run(argv: list[str], timeout: int, text: bool = True) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(argv, capture_output=True, text=text, timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        # stand-in words (picks page)
        raise MediaError(f"{Path(argv[0]).name} took more than {timeout} seconds and was stopped") from None
    except OSError as e:
        # stand-in words (picks page)
        raise MediaError(f"cannot run {Path(argv[0]).name}: {e.strerror or type(e).__name__}") from None


def _ffmpeg(args: list[str], timeout: int = CALL_TIMEOUT, text: bool = True) -> subprocess.CompletedProcess:
    return _run([tool("ffmpeg"), "-hide_banner", "-nostdin", *args], timeout, text)


def container_suffix(fmt: dict) -> str:
    """`.mp4`, `.mov`, `.webm` or `.bin`, from ffprobe's `format` (the container it found, not a file name)."""
    names = str(fmt.get("format_name", "")).split(",")
    if "mp4" in names:
        return ".mov" if str((fmt.get("tags") or {}).get("major_brand", "")).strip() == "qt" else ".mp4"
    return ".webm" if "webm" in names else ".bin"


def probe(path) -> dict:
    """`{container, seconds, width, height, fps, has_audio}` of a video file."""
    r = _run([tool("ffprobe"), "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
             PROBE_TIMEOUT)
    try:
        info = json.loads(r.stdout)
        streams = info["streams"]
    except (ValueError, KeyError):
        # stand-in words (picks page)
        raise MediaError(f"{Path(path).name} is not a video file ffmpeg can read") from None
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if r.returncode != 0 or video is None:
        # stand-in words (picks page)
        raise MediaError(f"{Path(path).name} is not a video file ffmpeg can read")
    try:
        seconds = float(info["format"]["duration"])
    except (KeyError, ValueError, TypeError):
        try:
            seconds = float(video["duration"])
        except (KeyError, ValueError, TypeError):
            # stand-in words (picks page)
            raise MediaError(f"cannot tell how long {Path(path).name} is") from None
    num, _, den = str(video.get("avg_frame_rate", "0/1")).partition("/")
    try:
        fps = float(num) / float(den or 1)
    except (ValueError, ZeroDivisionError):
        fps = 0.0
    return {"container": container_suffix(info.get("format") or {}), "seconds": round(seconds, 3), "width": int(video.get("width", 0)), "height": int(video.get("height", 0)),
            "fps": round(fps, 3), "has_audio": any(s.get("codec_type") == "audio" for s in streams)}


def cut_times(path) -> list[float]:
    """The seconds where a new shot starts (scene detection), the video's start not included."""
    r = _ffmpeg(["-i", str(path), "-an", "-vf", f"select='gt(scene,{SCENE})',showinfo", "-f", "null", "-"])
    return sorted({round(float(t), 3) for t in re.findall(r"pts_time:([0-9.]+)", r.stderr)})


def frame_name(t: float) -> str:
    return f"t={t:07.2f}.jpg"


def frame_time(name: str) -> float:
    return float(re.fullmatch(r"t=([0-9.]+)\.jpg", name).group(1))


def save_frame(path, t: float, folder) -> Path:
    """One JPEG, `FRAME_WIDTH` wide, of the picture at `t` seconds, named `t=0012.50.jpg`."""
    out = Path(folder) / frame_name(t)
    out.parent.mkdir(parents=True, exist_ok=True)
    r = _ffmpeg(["-y", "-ss", f"{t:.3f}", "-i", str(path), "-frames:v", "1", "-vf", f"scale={FRAME_WIDTH}:-2",
                 "-q:v", "3", str(out)], FRAME_TIMEOUT)
    if r.returncode != 0 or not out.exists():
        # stand-in words (picks page)
        raise MediaError(f"cannot take the frame at {t:.2f} s from {Path(path).name}")
    return out


def sample_times(seconds: float, cuts: list[float]) -> list[float]:
    """Every whole second inside the video, and each cut."""
    return sorted({float(s) for s in range(int(seconds) + (0 if seconds == int(seconds) else 1))
                   if s < seconds} | {c for c in cuts if c < seconds})


def sample_frames(path, folder, seconds: float, cuts: list[float]) -> dict[float, str]:
    """`{time: file name}` of the frames saved in `folder`: every second and each cut."""
    out = {}
    for t in sample_times(seconds, cuts):
        try:
            out[t] = save_frame(path, t, folder).name
        except MediaError:
            if t < seconds - 1:      # only the last second can lie past the last picture; skip it, keep the rest
                raise
    return out


def gray(path, t: float) -> bytes:
    """The picture at `t` seconds scaled to `GRAY` x `GRAY` gray, as raw bytes (brightness and the hash read it)."""
    t = max(t, 0.0)
    r = _ffmpeg(["-ss", f"{t:.3f}", "-i", str(path), "-frames:v", "1", "-vf",
                 f"scale={GRAY}:{GRAY}:flags=area,format=gray", "-f", "rawvideo", "-"], FRAME_TIMEOUT, text=False)
    if r.returncode != 0 or len(r.stdout) < GRAY * GRAY:
        # stand-in words (picks page)
        raise MediaError(f"cannot read the picture at {t:.2f} s from {Path(path).name}")
    return r.stdout[:GRAY * GRAY]


def brightness(pixels: bytes) -> float:
    """Mean brightness, 0 to 255."""
    return sum(pixels) / len(pixels)


def difference(a: bytes, b: bytes) -> float:
    """Mean absolute difference of two gray pictures, 0 to 255."""
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def ahash(pixels: bytes) -> int:
    """The average hash: one bit for each pixel brighter than the mean."""
    mean = brightness(pixels)
    h = 0
    for p in pixels:
        h = (h << 1) | (1 if p > mean else 0)
    return h


def distance(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def loudness(path) -> list[tuple[float, float]]:
    """`[(second, RMS level in dB)]` for each second of the audio (`-inf` for silence); empty with no audio."""
    r = _ffmpeg(["-i", str(path), "-vn", "-af",
                 "aresample=8000,asetnsamples=n=8000:p=0,astats=metadata=1:reset=1,"
                 "ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-", "-f", "null", "-"])
    out, t = [], 0.0
    for line in r.stdout.splitlines():
        m = re.search(r"pts_time:([0-9.]+)", line)
        if m:
            t = float(m.group(1))
            continue
        m = re.match(r"lavfi\.astats\.Overall\.RMS_level=(.*)$", line.strip())
        if m:
            try:
                out.append((t, float(m.group(1))))
            except ValueError:
                out.append((t, float("-inf")))
    return out


def silences(path, noise_db: float = -40.0, min_seconds: float = 0.5) -> list[tuple[float, float]]:
    """`[(start, end)]` seconds of silence (`ffmpeg silencedetect`); a silence that runs to the end ends at the length."""
    r = _ffmpeg(["-i", str(path), "-vn", "-af", f"silencedetect=noise={noise_db}dB:d={min_seconds}", "-f", "null", "-"])
    found, start = [], None
    for line in r.stderr.splitlines():
        m = re.search(r"silence_start: (-?[0-9.]+)", line)
        if m:
            start = max(float(m.group(1)), 0.0)
            continue
        m = re.search(r"silence_end: ([0-9.]+)", line)
        if m and start is not None:
            found.append((start, float(m.group(1))))
            start = None
    if start is not None:
        found.append((start, duration(path)))
    return found


def duration(path) -> float:
    """The length in seconds of any media file ffprobe can read (an audio file included)."""
    r = _run([tool("ffprobe"), "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
             PROBE_TIMEOUT)
    try:
        return round(float(r.stdout.strip()), 3)
    except ValueError:
        # stand-in words (picks page)
        raise MediaError(f"{Path(path).name} is not an audio or video file ffmpeg can read") from None


def run_ffmpeg(args: list[str], what: str, timeout: int = 600) -> None:
    """One ffmpeg call that must work; `MediaError` says in one line what failed (`what`) and the program's last line."""
    r = _ffmpeg(args, timeout)
    if r.returncode != 0:
        last = next((x for x in reversed(r.stderr.strip().splitlines()) if x.strip()), "no message")
        # stand-in words (picks page)
        raise MediaError(f"ffmpeg could not {what}: {last[:200]}")


def has_filter(name: str) -> bool:
    """Whether this `ffmpeg` has the filter (`drawtext` is missing from some builds)."""
    r = _ffmpeg(["-filters"], PROBE_TIMEOUT)
    return re.search(rf"^\s*\S+\s+{re.escape(name)}\s", r.stdout, flags=re.M) is not None
