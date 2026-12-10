"""The typefaces ship inside the app (docs/app-screens.md, "The type"): no page links to Google Fonts, every font file the
CSS names is in the page server's table, on disk, with a licence beside it, and the page server answers one with its type."""
import re
from pathlib import Path

from gatekeeper.pageserver import APP_FILES, FONT_FILES, PAGE_POLICY
from test_pageserver import call_full, server  # noqa: F401  (the module's fixture)

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "src" / "gatekeeper" / "app"
FAMILIES = {"Atkinson Hyperlegible Next": "atkinson-hyperlegible-next", "PT Serif Caption": "pt-serif-caption", "Doto": "doto"}
LICENCE_FILE = {"pt-serif-caption": "LICENSE.txt"}   # the others carry the SIL OFL.txt; PT Serif Caption the ParaType Free Font License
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
        name = LICENCE_FILE.get(FAMILIES[fam], "OFL.txt")
        licence = (APP / url).parent / name
        assert licence.is_file() and f"fonts/{FAMILIES[fam]}/{name}" in FONT_FILES, fam
        text = licence.read_text(encoding="utf-8")
        if name == "OFL.txt":
            assert "SIL OPEN FONT LICENSE Version 1.1" in text and text.startswith("Copyright "), fam
            assert "Reserved Font Name" not in text.splitlines()[0], fam   # no family declares one; a file would then ship unmodified
        else:
            assert "ParaType" in text and "ParaType Free Font License" in text, fam
            assert "GRANT OF LICENSE" in text and "You may not distribute modified version of the font under the Original name" in text, fam


def test_the_font_table_holds_only_fonts_and_licences_that_are_on_disk():
    for name, kind in FONT_FILES.items():
        assert name.startswith("fonts/") and ".." not in name and (APP / name).is_file(), name
        assert kind == ("text/plain" if name.endswith(("OFL.txt", "LICENSE.txt")) else "font/woff2"), name
        assert APP_FILES[name] == kind
    on_disk = {p.relative_to(APP).as_posix() for p in (APP / "fonts").rglob("*") if p.is_file()}
    assert on_disk == set(FONT_FILES)


def test_the_look_css_top_block_names_every_face_by_variable():
    css = (APP / "look.css").read_text(encoding="utf-8")
    root = re.search(r":root\{--font-heading:[^}]*\}", css).group(0)
    for var in ("--font-heading", "--font-text", "--weight-heading", "--font-clock", "--font-kind"):
        assert var + ":" in root, var
    assert '--font-heading:"PT Serif Caption"' in root and '--weight-heading:400' in root and '--font-text:"Atkinson Hyperlegible Next"' in root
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
    for path in ("/app/fonts/", "/app/fonts", "/app/fonts/pt-serif-caption/", "/app/fonts/pt-serif-caption/PTSerifCaption-Regular.ttf",
                 "/app/fonts/../look.css", "/app/fonts/%2e%2e/look.css", "/app/fonts/pt-serif-caption/../doto/OFL.txt",
                 "/app/fonts/other/OFL.txt", "/app/FONTS/pt-serif-caption/LICENSE.txt",
                 "/app/fonts/fraunces/Fraunces-var.woff2", "/app/fonts/shantell-sans/OFL.txt"):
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


def test_no_app_file_names_a_retired_face_or_pairs_a_heading_face_with_a_literal_bold():
    """One heading face at one weight: nothing names Fraunces or Shantell Sans or sets SOFT/WONK, and every heading rule reads --weight-heading."""
    files = sorted(APP.glob("*.css")) + sorted(APP.glob("*.js")) + [APP / "index.html", ROOT / "web" / "index.html"] + sorted((ROOT / "web").glob("*.css")) + sorted((ROOT / "web").glob("*.js"))
    for f in files:
        text = f.read_text(encoding="utf-8")
        assert not re.search(r"Fraunces|Shantell|\"SOFT\"|\"WONK\"", text), f
        assert not re.search(r"font:\s*700\s[^;}\"']*var\(--font-heading", text), f


def test_every_rule_reading_the_heading_face_is_in_the_heading_extras_list():
    """look.css gives the heading face its x-height, no variation settings and no faked bold in one selector list (!important, because the font shorthand resets them)."""
    css = (APP / "look.css").read_text(encoding="utf-8")
    extras = re.search(r"\n([^{}\n]+)\{font-variation-settings:normal !important;font-size-adjust:\.496 !important;font-synthesis-weight:none !important\}", css).group(1)
    listed = set(extras.split(","))
    assert '[style*="var(--font-heading)"]' in listed
    seen = 0
    for f in sorted(APP.glob("*.css")) + sorted((ROOT / "web").glob("*.css")):
        text = re.sub(r"/\*.*?\*/", "", f.read_text(encoding="utf-8"), flags=re.S)
        for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", text):
            if "var(--font-heading" in body and not sel.strip().startswith("@"):
                for one in sel.split(","):
                    seen += 1
                    assert one.strip() in listed, (f.name, one.strip())
    assert seen >= 30
    # a script that writes the face inline is covered by the attribute entry, which must match what it writes
    for f in sorted(APP.glob("*.js")) + sorted((ROOT / "web").glob("*.js")):
        for m in re.finditer(r'style="[^"]*var\(--font-heading\)', f.read_text(encoding="utf-8")):
            assert 'style*="var(--font-heading)"' in extras, f.name
