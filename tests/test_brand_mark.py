"""The one All-Nighter mark: every place that shows the brand points at the same file name (the real mark from the film's end
card), the page server serves it, and no page draws a stand-in mark."""
import re
from pathlib import Path

from gatekeeper.pageserver import APP_FILES, BRAND_MARK, BRAND_MARK_KIND
from test_pageserver import call_full, server  # noqa: F401  (the module's fixture)

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "src" / "gatekeeper" / "app"
PAGES = ROOT / "desktop" / "pages"
NAME = Path(BRAND_MARK).name


def test_every_brand_place_points_at_the_one_mark_file():
    assert BRAND_MARK == "brand/all-nighter-mark.svg" and APP_FILES[BRAND_MARK] == BRAND_MARK_KIND
    assert (APP / BRAND_MARK).is_file() and (PAGES / BRAND_MARK).is_file()
    assert f"var BRAND_MARK = '/app/{BRAND_MARK}'" in (APP / "app.js").read_text(encoding="utf-8")
    for page in ("setup.html", "signin.html"):
        html = (PAGES / page).read_text(encoding="utf-8")
        assert re.findall(r'<img [^>]*src="([^"]+)"', html) == [BRAND_MARK], page
        assert "img-src 'self';" in html and "<svg class=\"mark\"" not in html, page


def test_the_welcome_screen_keeps_its_name_and_line_under_the_mark():
    html = (PAGES / "setup.html").read_text(encoding="utf-8")
    assert re.search(r'<img class="mark" src="brand/all-nighter-mark.svg" alt="">\s*<h1 class="appname">All-Nighter</h1>\s*<p class="tagline">', html)
    assert "marksky" not in html and "markmoon" not in html


def test_the_page_server_serves_the_mark_from_itself(server):
    _, port, _ = server
    status, headers, body = call_full(port, f"/app/{BRAND_MARK}")
    assert status == 200 and headers["content-type"].startswith(BRAND_MARK_KIND) and body == (APP / BRAND_MARK).read_bytes()
    assert "img-src 'self'" in headers["content-security-policy"]


REAL_VIEWBOX = 'viewBox="151.6 147.9 1280 1280"'


def test_both_copies_are_the_real_mark_not_a_placeholder():
    for path in (APP / BRAND_MARK, PAGES / BRAND_MARK):
        svg = path.read_text(encoding="utf-8")
        assert REAL_VIEWBOX in svg and "#E8E9EC" in svg, path
    assert (APP / BRAND_MARK).read_text(encoding="utf-8") == (PAGES / BRAND_MARK).read_text(encoding="utf-8")


def _px(css: str, selector: str, prop: str) -> float:
    block = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", css).group(1)
    return float(re.search(prop + r":\s*(?:\d+ )?([\d.]+)px", block).group(1))


def test_the_welcome_lockup_keeps_the_end_cards_ratios():
    css = (PAGES / "setup.html").read_text(encoding="utf-8")
    mark = _px(css, ".mark", "width")
    assert _px(css, ".mark", "height") == mark
    assert abs(_px(css, ".appname", "font-size") - 0.384 * mark) < 0.01
    block = re.search(r"\.mark\s*\{([^}]*)\}", css).group(1)
    assert abs(float(re.search(r"margin:\s*0 0 ([\d.]+)px", block).group(1)) - 0.225 * mark) < 0.01
    assert 'font-family: "PT Serif Caption"' in css and "#E8E9EC" in css


def test_the_sign_in_lockup_keeps_the_end_cards_ratios():
    css = (PAGES / "signin.html").read_text(encoding="utf-8")
    mark = _px(css, ".brandmark", "width")
    block = re.search(r"\.brand\s*\{([^}]*)\}", css).group(1)
    assert abs(float(re.search(r"gap:\s*([\d.]+)px", block).group(1)) - 0.225 * mark) < 0.01
    assert abs(float(re.search(r"font:\s*400 ([\d.]+)px", block).group(1)) - 0.384 * mark) < 0.01
    assert "PT Serif Caption" in block and "#E8E9EC" in block and "flex-direction: column" in block


def test_the_mac_icon_is_made_from_the_real_mark_and_given_to_the_packager():
    build = ROOT / "desktop" / "build"
    assert (build / "icon-1024.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert (build / "icon.icns").read_bytes()[:4] == b"icns"
    js = (ROOT / "desktop" / "build.js").read_text(encoding="utf-8")
    assert "icon: path.join(HERE, 'build', 'icon.icns')," in js


def test_brand_files_are_stored_byte_exact():
    """No checkout (Windows with core.autocrlf included) changes a byte of the mark or the icon: .gitattributes keeps
    svg, png and icns out of line-ending conversion (read from the file, so it holds where the tests run without .git)."""
    root = __import__("pathlib").Path(__file__).resolve().parent.parent
    lines = [l.split() for l in (root / ".gitattributes").read_text().splitlines() if l.strip() and not l.startswith("#")]
    rules = {l[0]: l[1:] for l in lines}
    assert rules.get("*.svg") == ["-text"]
    assert rules.get("*.png") == ["binary"]
    assert rules.get("*.icns") == ["binary"]
    # these rules come after `desktop/** text eol=lf`, so they win for the desktop copies too
    order = [l[0] for l in lines]
    assert order.index("desktop/**") < min(order.index("*.svg"), order.index("*.png"), order.index("*.icns"))
