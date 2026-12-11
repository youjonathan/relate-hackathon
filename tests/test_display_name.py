"""The product's display name, All-Nighter: one place (`name.py`), seen in the app's page, the side bar's header and the
judges' page; the code name `PRODUCT_NAME` is untouched."""

import re
from pathlib import Path

from gatekeeper.name import DISPLAY_NAME, PRODUCT_NAME
from test_pageserver import APP, call_full, run_app, server  # noqa: F401  (server is the module's fixture)

ROOT = Path(__file__).resolve().parent.parent


def test_the_two_names():
    assert DISPLAY_NAME == "All-Nighter"
    assert PRODUCT_NAME == "relate-hackathon"   # folders on disk, the data folder and the bundle id keep the code name


def test_the_desktop_app_is_shown_as_the_display_name_and_keeps_the_code_name_for_data():
    build = (ROOT / "desktop" / "build.js").read_text(encoding="utf-8")
    main = (ROOT / "desktop" / "main.js").read_text(encoding="utf-8")
    assert "lib.displayNameFrom(" in build and "${display}.app" in build and "name: display," in build
    assert "appBundleId: `local.${name}.desktop`" in build and "${name}-desktop" in build   # the code name stays on disk
    assert "lib.windowTitle(DISPLAY," in main and "lib.dataDir(os.homedir(), PRODUCT)" in main
    # Electron's safeStorage names its Keychain item after the app's name: pinned to the code name, before the app is ready
    assert "app.setName(PRODUCT);" in main and main.index("app.setName(PRODUCT);") < main.index("app.whenReady()")
    # the app menu is written out, so its items say the display name and not the app's name (the code name)
    assert "{ role: 'appMenu' }" not in main and "{ label: DISPLAY, submenu: [" in main
    for item in ("{ role: 'about', label: `About ${DISPLAY}` }", "{ role: 'hide', label: `Hide ${DISPLAY}` }",
                 "{ role: 'quit', label: `Quit ${DISPLAY}` }", "{ role: 'services' }", "{ role: 'hideOthers' }", "{ role: 'unhide' }"):
        assert item in main
    assert "app.setAboutPanelOptions({ applicationName: DISPLAY });" in main


def test_the_app_page_is_titled_with_the_display_name_from_the_server(server):
    _, port, _ = server
    body = call_full(port, "/")[2].decode("utf-8")
    assert f"<title>{DISPLAY_NAME}</title>" in body and f'<meta name="display-name" content="{DISPLAY_NAME}">' in body
    assert "{{" not in body and "The app" not in body
    assert "{{DISPLAY_NAME}}" in (APP / "index.html").read_text(encoding="utf-8")   # the file has the place; name.py has the word


def test_the_side_bars_header_shows_the_display_name_and_the_project_name_sits_quietly_under_it():
    change = {"id": "version-laptop-q7x2k9ab", "sentence": "You paste earlier copies", "idea": "Clipboard", "signer": "jonathan",
              "at": "2026-11-28T12:00:00Z", "current": True, "replaces": []}
    out = run_app({"hash": "#/product", "answers": {"/api/changes": {"changes": [change]}},
                   "meta": {"display-name": DISPLAY_NAME}}, "screen-product.js")["sb"]
    head = out.split('<div class="ws">')[1].split('<div class="ni')[0]
    assert f"<b>{DISPLAY_NAME}</b>" in head and '<span class="wsav"><img src="/app/brand/all-nighter-mark.svg" alt=""></span>' in head
    assert '<div class="wsp">Clipboard</div>' in head and "<b>Clipboard</b>" not in head
    foot = out.split('class="foot"')[1]
    assert DISPLAY_NAME not in foot and "Synced across" in foot


def test_the_judges_page_title_and_header_are_the_display_name():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert re.search(rf"<title>{DISPLAY_NAME}: a saved session", html)
    assert f'<span class="rp-brand">{DISPLAY_NAME}</span>' in html
    assert f'<meta name="display-name" content="{DISPLAY_NAME}">' in html
