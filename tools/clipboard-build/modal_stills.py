"""Take stills of the committed Clipboard web build on Modal. No browser runs on the laptop.

    /opt/miniconda3/bin/modal run tools/clipboard-build/modal_stills.py --out DIR [--size 393x852]

Headless Chromium (Playwright) opens `templates/clipboard/dist/` served as static files at the root of a local port, at the
phone frame's size (default 393x852 CSS px, device scale 3), and saves four PNGs into DIR:
    open.png          the opening screen
    chip-tapped.png   a chip in the keyboard row tapped: its text is in the message field
    laptop-copy.png   "Copy on laptop" pressed: a copy from the pretend laptop has arrived
    pinned.png        a copy pinned: it moves to the top and into the row

Uses only the signed-in Modal client; no token is read, printed or written here.
"""
import http.server
import threading
from pathlib import Path

import modal

REPO = Path(__file__).resolve().parent.parent.parent
DIST = REPO / "templates" / "clipboard" / "dist"

app = modal.App("clipboard-stills")

image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install("playwright==1.52.0")
    .run_commands("playwright install --with-deps chromium")
)
if modal.is_local():
    image = image.add_local_dir(DIST, "/dist")


@app.function(image=image, cpu=2, memory=4096, timeout=600)
def shoot(width: int, height: int):
    from playwright.sync_api import sync_playwright

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory="/dist", **kw)

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Quiet)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/"

    shots = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=3)

        def fresh():
            page = ctx.new_page()
            page.goto(url)
            page.wait_for_selector('[data-testid="keyboard-row"]')
            page.wait_for_timeout(400)
            return page

        def snap(name, page):
            shots[name] = page.screenshot()
            page.close()

        snap("open.png", fresh())

        page = fresh()
        page.click('[data-testid="chip-s1"]')
        page.wait_for_timeout(300)
        snap("chip-tapped.png", page)

        page = fresh()
        page.click('[data-testid="copy-on-laptop"]')
        page.wait_for_timeout(1500)   # the pretend laptop answers after about a second
        snap("laptop-copy.png", page)

        page = fresh()
        page.click('[data-testid="row-s3"]')
        page.wait_for_timeout(300)
        snap("pinned.png", page)
        browser.close()
    server.shutdown()
    return shots


@app.local_entrypoint()
def main(out: str, size: str = "393x852"):
    width, height = (int(n) for n in size.lower().split("x"))
    outdir = Path(out)
    outdir.mkdir(parents=True, exist_ok=True)
    for name, data in shoot.remote(width, height).items():
        (outdir / name).write_bytes(data)
        print(outdir / name)
