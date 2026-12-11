"""Stills of the desktop app's own pages, taken on Modal in headless Chromium, so no browser runs on the laptop.

    /opt/miniconda3/bin/modal run tools/launch-stills/modal_stills.py --pages-dir DIR --out DIR2 \
        [--pages "none.html setup.html?step=choose"] [--unhide "judge joinpaths found lookblock"] [--size 1440x900] [--tag after]

--pages-dir is a folder of page files (a checkout's `desktop/pages`, or a `git archive` of any commit); every file in it goes to the
container as it is, so the pages load from their own files (file://) with their stylesheet and fonts. Each page in --pages
(name, with an optional ?query) gets one picture, DIR2/<tag>-<name>.png, plus `stills.log` (page errors, console lines and
whether the page's fonts and stylesheet loaded). The pages are shown as the app shows them to a judge: a stand-in for the app's
bridge (`window.relateSetup`) answers every call with nothing, and a small script run in the stills (never in a page) unhides
the blocks named in --unhide (ids). Uses only the signed-in Modal client; no key is read or written here.
"""
from pathlib import Path

import modal

app = modal.App("launch-stills")

image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install("playwright==1.52.0")
    .run_commands("playwright install --with-deps chromium")
)

# The stand-in bridge: every call answers with nothing, but the state and the switches have the shapes the pages read.
STUB = """
(() => {
  const answers = { state: { identity: null }, setupState: { step: 'choose', signedIn: false }, joinSwitches: {}, commands: null, hasCopy: false };
  window.relateSetup = new Proxy({}, { get: (_, name) => async () => (name in answers ? answers[name] : null) });
})();
"""
UNHIDE = "(ids) => { for (const id of ids) { const e = document.getElementById(id); if (e) e.hidden = false; } }"


@app.function(image=image, cpu=2, memory=4096, timeout=900, retries=0)
def shoot(files: dict, pages: list, unhide: list, size: str, tag: str):
    import tempfile
    from playwright.sync_api import sync_playwright

    root = Path(tempfile.mkdtemp(prefix="launch-pages-"))
    for name, data in files.items():
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    width, height = (int(n) for n in size.split("x"))
    log, pics = [], {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for spec in pages:
            name = spec.split("?")[0]
            page = browser.new_page(viewport={"width": width, "height": height})
            page.add_init_script(STUB)
            page.on("pageerror", lambda e, n=name: log.append(f"{n}: page error: {e}"))
            page.on("console", lambda m, n=name: log.append(f"{n}: console {m.type}: {m.text}"))
            page.goto((root / name).as_uri() + spec[len(name):])
            page.wait_for_timeout(600)
            page.evaluate(UNHIDE, unhide)
            page.evaluate("document.fonts.ready")
            page.wait_for_timeout(300)
            loaded = page.evaluate("[...document.fonts].filter(f => f.status === 'loaded').map(f => f.family)")
            sheets = page.evaluate("[...document.styleSheets].map(s => s.href || 'inline')")
            log.append(f"{name}: fonts loaded {sorted(set(loaded))}; style sheets {[Path(s).name for s in sheets]}")
            pics[f"{tag}-{name.removesuffix('.html')}.png"] = page.screenshot()
            page.close()
        browser.close()
    return log, pics


@app.local_entrypoint()
def main(pages_dir: str, out: str, pages: str = "none.html setup.html?step=choose starting.html", unhide: str = "judge joinpaths found lookblock",
         size: str = "1440x900", tag: str = "after"):
    src = Path(pages_dir)
    files = {p.relative_to(src).as_posix(): p.read_bytes() for p in src.rglob("*") if p.is_file()}
    log, pics = shoot.remote(files, pages.split(), unhide.split(), size, tag)
    outdir = Path(out)
    outdir.mkdir(parents=True, exist_ok=True)
    for name, data in pics.items():
        (outdir / name).write_bytes(data)
        print(outdir / name)
    (outdir / f"stills-{tag}.log").write_text("\n".join(log) + "\n")
    print("\n".join(log))
