"""The typefaces ship inside the app (docs/app-screens.md, "The type"): no page links to Google Fonts, every font file the
CSS names is in the page server's table, on disk, with a licence beside it, and the page server answers one with its type."""
import re
from pathlib import Path

from gatekeeper.pageserver import APP_FILES, FONT_FILES, PAGE_POLICY
from test_pageserver import call_full, server  # noqa: F401  (the module's fixture)

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "src" / "gatekeeper" / "app"
FAMILIES = {"Atkinson Hyperlegible Next": "atkinson-hyperlegible-next", "Fraunces": "fraunces", "Doto": "doto",
            "Shantell Sans": "shantell-sans"}
WEB_PAGES = [ROOT / "web" / "index.html", APP / "index.html"]


def font_faces():
    css = (APP / "look.css").read_text(encoding="utf-8")
    return re.findall(r'@font-face\{font-family:"([^"]+)"[^}]*?src:url\("([^"]+)"\)\s*format\("([^"]+)"\)', css)


def test_no_page_or_stylesheet_reaches_google_fonts():
    files = WEB_PAGES + sorted(APP.glob("*.css")) + sorted(APP.glob("*.js")) + [ROOT / "web" / "page.css", ROOT / "web" / "page.js"]
    for f in files:
        text = f.read_text(encoding="utf-8")
        assert "fonts.googleapis.com" not in text and "fonts.gstatic.com" not in text, f
    assert "googleapis" not in PAGE_POLICY and "gstatic" not in PAGE_POLICY
    assert "font-src 'self'" in PAGE_POLICY


def test_each_family_is_declared_with_files_of_its_own_folder():
    faces = font_faces()
    assert {fam for fam, _, _ in faces} == set(FAMILIES)
    for fam, url, fmt in faces:
        assert url.startswith(f"fonts/{FAMILIES[fam]}/") and url.endswith(".woff2") and fmt == "woff2", (fam, url)


def test_every_font_the_css_names_is_in_the_table_on_disk_with_a_licence():
    for fam, url, _ in font_faces():
        assert FONT_FILES.get(url) == "font/woff2", url
        assert (APP / url).is_file() and (APP / url).read_bytes()[:4] == b"wOF2", url
        licence = (APP / url).parent / "OFL.txt"
        assert licence.is_file() and f"fonts/{FAMILIES[fam]}/OFL.txt" in FONT_FILES, fam
        text = licence.read_text(encoding="utf-8")
        assert "SIL OPEN FONT LICENSE Version 1.1" in text and text.startswith("Copyright "), fam
        assert "Reserved Font Name" not in text.splitlines()[0], fam   # no family declares one; a file would then ship unmodified


def test_the_font_table_holds_only_fonts_and_licences_that_are_on_disk():
    for name, kind in FONT_FILES.items():
        assert name.startswith("fonts/") and ".." not in name and (APP / name).is_file(), name
        assert kind == ("text/plain" if name.endswith("OFL.txt") else "font/woff2"), name
        assert APP_FILES[name] == kind
    on_disk = {p.relative_to(APP).as_posix() for p in (APP / "fonts").rglob("*") if p.is_file()}
    assert on_disk == set(FONT_FILES)


def test_the_look_css_top_block_names_every_face_by_variable():
    css = (APP / "look.css").read_text(encoding="utf-8")
    root = re.search(r":root\{--font-heading:[^}]*\}", css).group(0)
    for var in ("--font-heading", "--font-text", "--weight-heading", "--font-clock", "--font-kind"):
        assert var + ":" in root, var
    assert '--font-heading:"Fraunces"' in root and '--font-text:"Atkinson Hyperlegible Next"' in root
    # the clock and kind faces are shipped and set; Product's hours-left number (with product_lead on) reads the
    # clock face, in screen-product.css and in a .pl- rule only, and no rule reads the kind face yet
    for f in sorted(APP.glob("*.css")) + sorted(APP.glob("*.js")):
        text = f.read_text(encoding="utf-8")
        if f.name == "look.css":
            continue
        assert "--font-kind" not in text, f
        if f.name == "screen-product.css":
            rules = [r for r in re.findall(r"[^{}]+\{[^}]*\}", text) if "--font-clock" in r]
            assert rules and all(r.strip().startswith(".pl-") for r in rules), rules
            assert any(r.strip().startswith(".pl-num{") for r in rules), rules
        else:
            assert "--font-clock" not in text, f
    assert len(re.findall(r"var\(--font-clock\)|var\(--font-kind\)", css)) == 0


def test_the_page_server_serves_a_font_with_its_type(server):  # noqa: F811
    _, port, _ = server
    for name, kind in FONT_FILES.items():
        status, headers, body = call_full(port, f"/app/{name}")
        assert status == 200, name
        assert headers["content-type"].split(";")[0] == kind, name
        assert body == (APP / name).read_bytes(), name
        assert "content-security-policy" in headers and "font-src 'self'" in headers["content-security-policy"]
    status, headers, _ = call_full(port, "/app/look.css")
    assert status == 200


def test_the_page_server_serves_no_other_name_under_fonts(server):  # noqa: F811
    _, port, _ = server
    for path in ("/app/fonts/", "/app/fonts", "/app/fonts/fraunces/", "/app/fonts/fraunces/Fraunces-var.ttf",
                 "/app/fonts/../look.css", "/app/fonts/%2e%2e/look.css", "/app/fonts/fraunces/../doto/OFL.txt",
                 "/app/fonts/other/OFL.txt", "/app/FONTS/fraunces/OFL.txt"):
        assert call_full(port, path)[0] == 404, path


def test_the_preload_hrefs_are_the_font_face_urls():
    """A typo in a preload would fetch a file nobody uses (and, with crossorigin, a second copy): each href is the @font-face url under the page's own prefix."""
    urls = {url for _, url, _ in font_faces()}
    for page, prefix in ((APP / "index.html", "/app/"), (ROOT / "web" / "index.html", "../src/gatekeeper/app/")):
        html = page.read_text(encoding="utf-8")
        hrefs = [m.group(1) for m in re.finditer(r'<link rel="preload"[^>]*as="font"[^>]*href="([^"]+)"', html)]
        assert hrefs, page
        for href in hrefs:
            assert href.startswith(prefix) and href[len(prefix):] in urls, (page.name, href)
        assert len(set(hrefs)) == len(hrefs), page
