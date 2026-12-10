"""The moment templates (docs/video.md, "Making the video"): a name in a registry, with `fits(kind)` and
`draw(moment, seconds, out_path, assets)`. The drawer interface is those two; the maker (`make.py`) never draws itself.

`moment` is `{"id", "line", "kind", "shows", "template", "words"}`; `assets` is `{"dir": the make's folder,
"warnings": a list a template may add one plain line to}`. `draw` writes a silent 1920 x 1080, 30 fps mp4 of exactly
`seconds` (a whole number of frames) at `out_path`. Later pieces add templates by putting them in `TEMPLATES`.
"""

import textwrap
from pathlib import Path

from . import media

WIDTH, HEIGHT, FPS = 1920, 1080, 30
BACKGROUND = "0x14213d"        # a dark blue the words read well on
TEXT_COLOR = "white"
FONT_SIZE = 72
WRAP = 36                      # characters in a line of the words at that size
FONT = Path(__file__).resolve().parents[1] / "app" / "fonts" / "atkinson-hyperlegible-next" / "AtkinsonHyperlegibleNext-var.woff2"
KINDS = ("screen", "words", "split", "ending")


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
    if media.has_filter("drawtext"):
        textfile = out_path.with_suffix(".txt")
        textfile.write_text(words, encoding="utf-8")
        text = (f"drawtext=fontfile='{_escape(FONT)}':textfile='{_escape(textfile)}':fontsize={FONT_SIZE}:"
                f"fontcolor={TEXT_COLOR}:line_spacing=18:x=(w-text_w)/2:y=(h-text_h)/2")
        try:
            media.run_ffmpeg([*base, "-vf", text, *encode], "draw a moment's words")
            return
        except media.MediaError:
            pass
    media.run_ffmpeg([*base, *encode], "draw a moment")
    # stand-in words (picks page)
    assets.setdefault("warnings", []).append(f"{moment['id']}: this ffmpeg could not draw the words, so the moment is a plain background")


TEMPLATES = {"plain": Template("plain", KINDS, _draw_plain)}


def names_for(kind: str) -> list[str]:
    """The templates that fit a kind of moment, in registry order."""
    return [t.name for t in TEMPLATES.values() if t.fits(kind)]
