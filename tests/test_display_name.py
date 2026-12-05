"""The product's display name, All-Nighter: one place (`name.py`), seen in the app's page, the side bar's foot and the
judges' page; the code name `PRODUCT_NAME` is untouched."""

import re
from pathlib import Path

from gatekeeper.name import DISPLAY_NAME, PRODUCT_NAME
from test_pageserver import APP, call_full, run_app, server  # noqa: F401  (server is the module's fixture)

ROOT = Path(__file__).resolve().parent.parent


def test_the_two_names():
    assert DISPLAY_NAME == "All-Nighter"
    assert PRODUCT_NAME == "relate-hackathon"   # folders on disk and the desktop bundle keep the code name


def test_the_app_page_is_titled_with_the_display_name_from_the_server(server):
    _, port, _ = server
    body = call_full(port, "/")[2].decode("utf-8")
    assert f"<title>{DISPLAY_NAME}</title>" in body and f'<meta name="display-name" content="{DISPLAY_NAME}">' in body
    assert "{{" not in body and "The app" not in body
    assert "{{DISPLAY_NAME}}" in (APP / "index.html").read_text(encoding="utf-8")   # the file has the place; name.py has the word


def test_the_side_bars_foot_shows_the_display_name_and_the_header_stays_the_projects_own():
    out = run_app({"hash": "#/product", "answers": {}, "meta": {"display-name": DISPLAY_NAME}}, "screen-product.js")["sb"]
    assert f"<span>{DISPLAY_NAME}</span></div>" in out and "<span>Relate</span>" not in out


def test_the_judges_page_title_and_header_are_the_display_name():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert re.search(rf"<title>{DISPLAY_NAME}: a saved session", html)
    assert f'<span class="rp-brand">{DISPLAY_NAME}</span>' in html
    assert f'<meta name="display-name" content="{DISPLAY_NAME}">' in html
