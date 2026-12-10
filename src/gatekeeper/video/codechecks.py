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
HOLD_STEP = 0.2                # how far back from a held picture each look goes to find where it started to stand still
HOLD_LOOK_BACK = 4.0           # a shot that stood still this long (or since it began) was a still shot, not a freeze
STILL_DIFF = 2.0               # of 255: pictures whose mean difference is at most this are the same picture (video noise is under 1)
CUT_BEFORE = 0.05              # the frame just before a cut is one frame (at 30 fps, 1.5 frames) earlier
CUT_AFTER = (0.03, 0.1)        # frames just after a cut: where a flash is still on (one frame, or a few frames, later)
FLASH_BACK = 0.4               # a flash has gone by here: the frame this long after the cut is back to the shot's own brightness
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


def _flash(ctx: Context, c: float):
    """True or False for a brightness spike at the cut `c` that comes back: the frame just before the cut and the one
    `FLASH_BACK` later are close in brightness, and a frame in between differs from both by more than the jump.
    A plain dark-to-light cut stays light, so it is no flash."""
    back = min(c + FLASH_BACK, ctx.info["seconds"] - 0.1)
    if back <= c + max(CUT_AFTER):
        return None
    before = media.brightness(media.gray(ctx.path, c - CUT_BEFORE))
    after = media.brightness(media.gray(ctx.path, back))
    if abs(after - before) > BRIGHTNESS_JUMP:
        return None
    for dt in CUT_AFTER:
        mid = media.brightness(media.gray(ctx.path, c + dt))
        if abs(mid - before) > BRIGHTNESS_JUMP and abs(mid - after) > BRIGHTNESS_JUMP:
            return mid > before
    return None


def _still(ctx: Context, a: float, b: float) -> bool:
    return media.difference(media.gray(ctx.path, a), media.gray(ctx.path, b)) <= STILL_DIFF


def _froze(ctx: Context, c: float, shot_start: float) -> bool:
    """True when the shot was moving and then stood still for more than `HOLD_SECONDS` right up to the cut `c`; a shot
    that never moved (still since it began, or for `HOLD_LOOK_BACK`) is a still shot, not a freeze."""
    end = c - CUT_BEFORE
    if end - HOLD_SECONDS - 0.1 < shot_start or not (_still(ctx, end, end - HOLD_SECONDS / 2)
                                                     and _still(ctx, end, end - HOLD_SECONDS - 0.1)):
        return False
    t = end - HOLD_SECONDS - 0.1 - HOLD_STEP
    while t >= shot_start + 0.05 and end - t <= HOLD_LOOK_BACK:
        if not _still(ctx, end, t):
            return True
        t -= HOLD_STEP
    return False


def cuts(ctx: Context):
    notes = []
    starts = [0.0] + [c for c in ctx.cuts if c > 0]
    for c in ctx.cuts:
        brighter = _flash(ctx, c)
        if brighter is not None:
            # stand-in words (picks page)
            notes.append((c, f"the picture flashes {'brighter' if brighter else 'darker'} at the cut"))
        if _froze(ctx, c, max(s for s in starts if s < c) if c > 0 else 0.0):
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
    """`[(time, sentence)]` from the transcript's segments: all their text is joined first and then split into
    sentences, so a sentence that runs over several subtitle cues or wrapped lines is one; each sentence is at the
    start of the segment where it begins (an untimed segment is at 0)."""
    text, starts = "", []
    for seg in segments:
        words = seg["text"].strip()
        if not words:
            continue
        if text:
            text += " "
        starts.append((len(text), seg["start"] or 0.0))
        text += words
    out = []
    for m in re.finditer(r"\S.*?(?:[.!?]+(?=\s|$)|$)", text, re.DOTALL):
        sentence = m.group(0).strip()
        if sentence:
            at = [t for offset, t in starts if offset <= m.start()][-1]
            out.append((at, sentence))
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
