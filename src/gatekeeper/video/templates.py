"""The moment templates (docs/video.md, "Making the video"): a name in a registry, with `fits(kind)` and
`draw(moment, seconds, out_path, assets)`. The drawer interface is those two; the maker (`make.py`) never draws itself.

`moment` is `{"id", "line", "kind", "shows", "template", "words"}`; `assets` is `{"dir": the make's folder,
"warnings": a list a template may add one plain line to}`. `draw` writes a silent 1920 x 1080, 30 fps mp4 of exactly
`seconds` (a whole number of frames) at `out_path`. Later pieces add templates by putting them in `TEMPLATES`.

Two kinds of template: `plain` is drawn by `ffmpeg` alone; the others are HTML pages in `moments/` (1920 x 1080,
`window.seek(t)`, parameters in `window.MOMENT`) drawn by `draw_page.py` under a Python that has Playwright (`find_python`).
A moment may also carry `clips` (the paths of its filmed clips, or stills), `focus` (x, y as fractions), `product` and
`sentence`; `assets["still"] = (seconds, png path)` asks the drawer for a still as well.
"""

import json
import os
import shutil
import subprocess
import textwrap
from pathlib import Path

from . import media

WIDTH, HEIGHT, FPS = 1920, 1080, 30
BACKGROUND = "0x14213d"        # a dark blue the words read well on
TEXT_COLOR = "white"
FONT_SIZE = 72
WRAP = 36                      # characters in a line of the words at that size
# ffmpeg's drawtext reads .ttf and .otf files, not the app's woff2 faces (the app's fonts are woff2 only), so `plain` takes
# the first of these that is there: DejaVu Serif (the Modal image has it: fontconfig brings fonts-dejavu-core), then two
# the Mac has. `plain` is the fallback template; the pages of `moments/` use the app's own faces.
FONT_FILES = ("/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf", "/System/Library/Fonts/Supplemental/Georgia.ttf",
              "/System/Library/Fonts/Supplemental/Arial.ttf")
KINDS = ("screen", "words", "split", "ending")
MOMENTS = Path(__file__).resolve().parent / "moments"
DRAW_PAGE = Path(__file__).resolve().parent / "draw_page.py"
PYTHON_ENV = "RELATE_VIDEO_PYTHON"
IMPORT_TIMEOUT = 30
DRAW_TIMEOUT_BASE = 120        # seconds a drawing may take, plus DRAW_TIMEOUT_PER of them for each second of the moment
DRAW_TIMEOUT_PER = 20


def plain_font() -> str | None:
    """A font file ffmpeg can read (.ttf or .otf), or None."""
    return next((f for f in FONT_FILES if Path(f).is_file()), None)


def frames_for(seconds: float) -> int:
    return max(1, round(seconds * FPS))


def whole_frames(seconds: float) -> float:
    """`seconds` as a whole number of frames, so the pieces of a cut add up exactly."""
    return frames_for(seconds) / FPS


class Template:
    """One moment template: its name, the kinds of moment it fits, and how it draws."""

    def __init__(self, name: str, kinds, draw):
        self.name, self.kinds, self._draw = name, tuple(kinds), draw

    def fits(self, kind: str) -> bool:
        return kind in self.kinds

    def draw(self, moment: dict, seconds: float, out_path, assets: dict) -> None:
        self._draw(moment, seconds, Path(out_path), assets)


def _escape(path) -> str:
    return str(path).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def _draw_plain(moment: dict, seconds: float, out_path: Path, assets: dict) -> None:
    """The moment's words on a plain background. `ffmpeg` here may have no `drawtext` (or may not read the font): then
    the background is drawn alone and a warning says the words were not drawn."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    n = frames_for(seconds)
    base = ["-y", "-f", "lavfi", "-i", f"color=c={BACKGROUND}:s={WIDTH}x{HEIGHT}:r={FPS}", "-frames:v", str(n)]
    encode = ["-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-r", str(FPS), "-an", str(out_path)]
    words = "\n".join(textwrap.wrap(moment.get("words", ""), WRAP)) or " "
    font = plain_font()
    if font and media.has_filter("drawtext"):
        textfile = out_path.with_suffix(".txt")
        textfile.write_text(words, encoding="utf-8")
        text = (f"drawtext=fontfile='{_escape(font)}':textfile='{_escape(textfile)}':fontsize={FONT_SIZE}:"
                f"fontcolor={TEXT_COLOR}:line_spacing=18:x=(w-text_w)/2:y=(h-text_h)/2")
        try:
            media.run_ffmpeg([*base, "-vf", text, *encode], "draw a moment's words")
            return
        except media.MediaError:
            pass
    media.run_ffmpeg([*base, *encode], "draw a moment")
    # stand-in words (picks page)
    assets.setdefault("warnings", []).append(f"{moment['id']}: this ffmpeg could not draw the words, so the moment is a plain background")


def find_python() -> str:
    """The Python that can `import playwright`: `RELATE_VIDEO_PYTHON` if set, else `python3` on the PATH; else refuses in one line."""
    chosen = os.environ.get(PYTHON_ENV) or shutil.which("python3")
    if chosen:
        try:
            if subprocess.run([chosen, "-c", "import playwright"], capture_output=True, stdin=subprocess.DEVNULL,
                              timeout=IMPORT_TIMEOUT).returncode == 0:
                return chosen
        except (OSError, subprocess.TimeoutExpired):
            pass
    # stand-in words (picks page)
    raise media.MediaError("drawing and filming need a Python that has Playwright: install it (python3 -m pip install playwright, "
                           f"then python3 -m playwright install chromium) or set {PYTHON_ENV} to a Python that has it"
                           + (f" ({chosen} does not)" if chosen else ""))


def run_script(script: Path, args: list[str], timeout: int, what: str) -> None:
    """Runs a standalone script (`draw_page.py`, `film_page.py`) under `find_python()`; one plain line when it fails."""
    argv = [find_python(), str(script), *args]
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        # stand-in words (picks page)
        raise media.MediaError(f"{what} took more than {timeout} seconds and was stopped") from None
    except OSError as e:
        # stand-in words (picks page)
        raise media.MediaError(f"cannot {what}: {e.strerror or type(e).__name__}") from None
    if r.returncode != 0:
        lines = [x for x in r.stderr.strip().splitlines() if x.strip()]
        # stand-in words (picks page)
        raise media.MediaError(f"cannot {what}: {lines[-1].removeprefix('error: ') if lines else 'no message'}")


class HtmlTemplate(Template):
    """A template that is a page in `moments/`, drawn by `draw_page.py`."""

    def __init__(self, name: str, kinds, page: str):
        super().__init__(name, kinds, self._draw_page)
        self.page = MOMENTS / page

    def parameters(self, moment: dict, seconds: float, assets: dict) -> dict:
        out = {"id": moment["id"], "words": moment.get("words", ""), "seconds": seconds, "focus": moment.get("focus") or [0.5, 0.5]}
        clips = [str(c) for c in moment.get("clips") or []]
        if clips:
            out["clip"] = clips[0]
        if len(clips) > 1:
            out["clip2"] = clips[1]
        for key in ("product", "sentence"):
            out[key] = moment.get(key) or assets.get(key) or ""
        return out

    def _draw_page(self, moment: dict, seconds: float, out_path: Path, assets: dict) -> None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        params = out_path.with_suffix(".json")
        params.write_text(json.dumps(self.parameters(moment, seconds, assets), ensure_ascii=False), encoding="utf-8")
        args = ["--page", str(self.page), "--moment", str(params), "--seconds", f"{seconds:.3f}", "--fps", str(FPS), "--out", str(out_path)]
        if assets.get("still"):
            args += ["--still", str(assets["still"][0]), "--still-out", str(assets["still"][1])]
        # stand-in words (picks page)
        run_script(DRAW_PAGE, args, DRAW_TIMEOUT_BASE + int(seconds * DRAW_TIMEOUT_PER), f"draw the {self.name} moment {moment['id']}")


TEMPLATES = {
    "screen": HtmlTemplate("screen", ("screen",), "screen.html"),
    "screen-tilt": HtmlTemplate("screen-tilt", ("screen",), "screen-tilt.html"),
    "words": HtmlTemplate("words", ("words", "ending"), "words.html"),
    "plain": Template("plain", ("words",), _draw_plain),
    "split": HtmlTemplate("split", ("split",), "split.html"),
    "ending": HtmlTemplate("ending", ("ending",), "ending.html"),
}


def names_for(kind: str) -> list[str]:
    """The templates that fit a kind of moment, in registry order."""
    return [t.name for t in TEMPLATES.values() if t.fits(kind)]
