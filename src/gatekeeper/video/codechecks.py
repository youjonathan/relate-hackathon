"""The exact checks of the video check (docs/video.md): what a program can measure without a helper.

Each check takes a `Context` and returns `[(at seconds, says)]`; `run` turns them into timed notes
`{at, rule, says, frame, by: "code"}` for each rule that is on and whose check is `code:<name>`.
A check that cannot run (no transcript, no limit known) raises `Skip` with the reason, which the report keeps.
"""

import re
from dataclasses import dataclass, field

from . import media

# Each threshold has one line saying why it is the number it is.
BRIGHTNESS_JUMP = 60      # of 255: a flash from black to white is about 255, a normal cut changes far less
HOLD_SECONDS = 0.3             # a picture that does not move for longer than this just before a cut reads as a pause
CUT_BEFORE = 0.05              # the frame just before a cut is one frame (at 30 fps, 1.5 frames) earlier
CUT_AFTER = 0.03               # the frame just after a cut is one frame later
REPEAT_DISTANCE = 4            # of 64 hash bits: pictures this close are the same screen shown again
MIN_SHOT_SECONDS = 0.3         # a shot shorter than this is a flash, not a screen anyone looks at
FLAT_RANGE = 8                 # of 255: a picture flatter than this has no shape to compare
VOICE_FLOOR_DB = -45.0         # RMS level below which a second counts as silent (speech sits near -20 to -30)
VOICE_SILENT_SHARE = 0.8       # more than this share of silent seconds means no voice is heard
SHORT_SENTENCE_WORDS = 6       # a sentence this short or shorter is choppy
SHORT_RUN = 3                  # this many short sentences in a row read as formula, not speech
HOOK_SECONDS = 30              # the product is named by this second, or the hook is late
HEDGES = ("i think", "honestly", "basically", "just", "kind of", "sort of")
_HEDGE = re.compile(r"\b(" + "|".join(HEDGES) + r")\b", re.IGNORECASE)


class Skip(Exception):
    """A check that could not run; the message is the reason."""


@dataclass
class Context:
    path: object
    info: dict                                  # media.probe
    cuts: list = field(default_factory=list)
    frames: dict = field(default_factory=dict)  # {time: file name}
    segments: list | None = None                # [{"start": s or None, "end": e or None, "text": t}] or None
    limit: tuple | None = None                  # (low seconds or None, high seconds or None)
    product: str | None = None

    def frame_near(self, t: float) -> str:
        if not self.frames:
            return ""
        return self.frames[min(self.frames, key=lambda f: abs(f - t))]


def mmss(t: float) -> str:
    t = int(round(t))
    return f"{t // 60}:{t % 60:02d}"


def _need_transcript(ctx: Context) -> list:
    if not ctx.segments:
        # stand-in words (picks page)
        raise Skip("no transcript was given (--transcript FILE)")
    return ctx.segments


def length(ctx: Context):
    if ctx.limit is None:
        # stand-in words (picks page)
        raise Skip("no length limit is known (the event lists none, and --limit-seconds was not given)")
    low, high = ctx.limit
    seconds = ctx.info["seconds"]
    if high is not None and seconds > high:
        # stand-in words (picks page)
        return [(float(high), f"the video is {mmss(seconds)} long and the limit is {mmss(high)}: {mmss(seconds - high)} too long")]
    if low is not None and seconds < low:
        # stand-in words (picks page)
        return [(0.0, f"the video is {mmss(seconds)} long and the event wants at least {mmss(low)}")]
    return []


def cuts(ctx: Context):
    notes = []
    for c in ctx.cuts:
        before = media.gray(ctx.path, c - CUT_BEFORE)
        after = media.gray(ctx.path, c + CUT_AFTER)
        jump = abs(media.brightness(after) - media.brightness(before))
        if jump > BRIGHTNESS_JUMP:
            # stand-in words (picks page)
            notes.append((c, f"the picture flashes {'brighter' if media.brightness(after) > media.brightness(before) else 'darker'} at the cut"))
        probes = [c - CUT_BEFORE - HOLD_SECONDS / 2, c - CUT_BEFORE - HOLD_SECONDS - 0.1]
        if probes[-1] >= 0:
            ref = media.ahash(before)
            if all(media.distance(ref, media.ahash(media.gray(ctx.path, t))) == 0 for t in probes):
                # stand-in words (picks page)
                notes.append((c, f"the picture stands still for more than {HOLD_SECONDS} seconds before the cut"))
    return notes


def repeat(ctx: Context):
    edges = [0.0] + [c for c in ctx.cuts if c > 0] + [ctx.info["seconds"]]
    shots = []   # (start, hash, number of the shot among all shots)
    for n, (a, b) in enumerate(zip(edges, edges[1:])):
        if b - a < MIN_SHOT_SECONDS:
            continue
        pixels = media.gray(ctx.path, (a + b) / 2)
        if max(pixels) - min(pixels) >= FLAT_RANGE:
            shots.append((a, media.ahash(pixels), n))
    notes = []
    for i, (a, h, n) in enumerate(shots):
        for a0, h0, n0 in shots[:i]:
            if n - n0 > 1 and media.distance(h, h0) <= REPEAT_DISTANCE:
                # stand-in words (picks page)
                notes.append((a, f"the same screen as at {mmss(a0)} is shown again"))
                break
    return notes


def voice(ctx: Context):
    if not ctx.info["has_audio"]:
        # stand-in words (picks page)
        return [(0.0, "no voice is heard: the video has no sound")]
    levels = media.loudness(ctx.path)
    if not levels:
        # stand-in words (picks page)
        return [(0.0, "no voice is heard: the sound could not be read")]
    quiet = sum(1 for _, db in levels if db < VOICE_FLOOR_DB)
    if quiet / len(levels) > VOICE_SILENT_SHARE:
        # stand-in words (picks page)
        return [(0.0, f"no voice is heard: {round(100 * quiet / len(levels))} percent of the sound is silent")]
    return []


def sentences(segments: list) -> list[tuple[float, str]]:
    """`[(time, sentence)]` from the transcript's segments; a sentence of an untimed segment is at 0."""
    out = []
    for seg in segments:
        for s in re.split(r"(?<=[.!?])\s+", seg["text"].strip()):
            if s.strip():
                out.append((seg["start"] or 0.0, s.strip()))
    return out


def _short_run(run: list, notes: list) -> None:
    if len(run) >= SHORT_RUN:
        # stand-in words (picks page)
        notes.append((run[0], f"{len(run)} short sentences in a row ({SHORT_SENTENCE_WORDS} words or fewer each)"))


def script(ctx: Context):
    notes, run = [], []
    for at, s in sentences(_need_transcript(ctx)):
        found = sorted({m.group(1).lower() for m in _HEDGE.finditer(s)})
        if found:
            # stand-in words (picks page)
            notes.append((at, f"a hedge in the line ({', '.join(found)}): {s[:80]}"))
        if len(re.findall(r"[\w'’-]+", s)) <= SHORT_SENTENCE_WORDS:
            run.append(at)
        else:
            _short_run(run, notes)
            run = []
    _short_run(run, notes)
    return notes


def hook(ctx: Context):
    segments = _need_transcript(ctx)
    if not ctx.product:
        # stand-in words (picks page)
        raise Skip("the product's name is not known (give --product NAME)")
    if all(seg["start"] is None for seg in segments):
        # stand-in words (picks page)
        raise Skip("the transcript has no times")
    name = ctx.product.lower()
    for seg in segments:
        if name in seg["text"].lower():
            if seg["start"] > HOOK_SECONDS:
                # stand-in words (picks page)
                return [(seg["start"], f"{ctx.product} is first named at {mmss(seg['start'])}, after the first {HOOK_SECONDS} seconds")]
            return []
    # stand-in words (picks page)
    return [(0.0, f"{ctx.product} is never named in the words")]


CHECKS = {"length": length, "cuts": cuts, "repeat": repeat, "voice": voice, "script": script, "hook": hook}


def run(ctx: Context, rules: list[dict]) -> tuple[list[dict], dict]:
    """The timed notes of every rule that is on with a `code:` check, and `{rule id: reason}` for those that could not run."""
    notes, skipped = [], {}
    for r in rules:
        if not r["on"] or not r["check"].startswith("code:"):
            continue
        try:
            found = CHECKS[r["check"][5:]](ctx)
        except Skip as e:
            skipped[r["id"]] = str(e)
            continue
        for at, says in found:
            notes.append({"at": round(float(at), 2), "rule": r["id"], "says": says, "frame": ctx.frame_near(at),
                          "by": "code"})
    return sorted(notes, key=lambda n: (n["at"], n["rule"])), skipped
