"""The one All-Nighter mark: every place that shows the brand points at the same file name (a grey placeholder until the real
file is dropped in under that name), the page server serves it, and no page draws a stand-in mark."""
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
