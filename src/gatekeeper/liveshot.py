#!/usr/bin/env python3
"""Takes one picture of a page running on this laptop and lists what is visible on it (docs/product-live.md, "The routes and the part overlay", "The measure").

A standalone script: standard library plus Playwright, run under a Python that has Playwright (never the package's
`.venv`, never imported by the package; `livemeasure.py` starts it the way `pincapture.py` starts `pinshot.py`).

    liveshot.py --address http://127.0.0.1:PORT/ --size WxH --out DIR

Opens the address in headless Chromium with a viewport of W x H CSS pixels, waits for the page to load and a short rest,
saves `DIR/shot.png` (the viewport only) and writes `DIR/elements.json`: up to 300 visible elements in document order, each
`{"text", "role", "name", "x", "y", "w", "h"}` with the box in CSS pixels clipped to the viewport. Exit 0; or 1 with one line
`error: ...` on standard error.
"""

# stand-in words (picks page): every error line in this file that reaches a person
import argparse
import json
import re
import sys
import urllib.parse
from pathlib import Path

LOAD_MS = 20000       # the page's own load gives up after this long
SETTLE_MS = 700       # a short rest after the load, for what the page draws at once
ELEMENTS_MAX = 300
LOOPBACK = ("127.0.0.1", "localhost", "::1")

# what the page is asked, in the page: visible elements with their words and boxes
LIST_JS = """
(max) => {
  const W = window.innerWidth, H = window.innerHeight;
  const clean = (s) => (s || '').replace(/\\s+/g, ' ').trim().slice(0, 200);
  const implicit = (el) => {
    const t = el.tagName.toLowerCase();
    if (/^h[1-6]$/.test(t)) return 'heading';
    if (t === 'a') return el.hasAttribute('href') ? 'link' : '';
    if (t === 'button' || t === 'summary') return 'button';
    if (t === 'select') return 'combobox';
    if (t === 'textarea') return 'textbox';
    if (t === 'img') return 'img';
    if (t === 'nav') return 'navigation';
    if (t === 'header') return 'banner';
    if (t === 'footer') return 'contentinfo';
    if (t === 'main') return 'main';
    if (t === 'li') return 'listitem';
    if (t === 'input') {
      const k = (el.getAttribute('type') || 'text').toLowerCase();
      if (k === 'checkbox' || k === 'radio') return k;
      if (['button', 'submit', 'reset', 'image'].includes(k)) return 'button';
      return k === 'range' ? 'slider' : 'textbox';
    }
    return '';
  };
  const labelled = (el) => {
    const by = el.getAttribute('aria-labelledby');
    if (by) {
      const t = by.split(/\\s+/).map((i) => { const n = document.getElementById(i); return n ? n.textContent : ''; }).join(' ');
      if (clean(t)) return clean(t);
    }
    if (clean(el.getAttribute('aria-label'))) return clean(el.getAttribute('aria-label'));
    if (el.labels && el.labels.length) return clean(el.labels[0].textContent);
    if (clean(el.getAttribute('alt'))) return clean(el.getAttribute('alt'));
    if (clean(el.getAttribute('title'))) return clean(el.getAttribute('title'));
    if (el.tagName === 'INPUT' && clean(el.placeholder)) return clean(el.placeholder);
    return '';
  };
  const ownText = (el) => {
    let t = '';
    for (const n of el.childNodes) if (n.nodeType === 3) t += ' ' + n.textContent;
    return clean(t);
  };
  const out = [];
  for (const el of document.querySelectorAll('body *')) {
    if (out.length >= max) break;
    const tag = el.tagName.toLowerCase();
    if (['script', 'style', 'noscript', 'template', 'svg', 'path', 'br', 'meta', 'link'].includes(tag)) continue;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) continue;
    const r = el.getBoundingClientRect();
    const x0 = Math.max(0, r.left), y0 = Math.max(0, r.top), x1 = Math.min(W, r.right), y1 = Math.min(H, r.bottom);
    if (x1 - x0 < 1 || y1 - y0 < 1) continue;
    const role = clean(el.getAttribute('role')) || implicit(el);
    let name = labelled(el);
    if (!name && role && role !== 'img') name = clean(el.innerText).slice(0, 120);
    const text = ownText(el) || (['INPUT', 'TEXTAREA'].includes(el.tagName) && el.type !== 'password' ? clean(el.value) : '');
    if (!text && !name) continue;
    out.push({text, role, name, x: Math.round(x0 * 10) / 10, y: Math.round(y0 * 10) / 10,
              w: Math.round((x1 - x0) * 10) / 10, h: Math.round((y1 - y0) * 10) / 10});
  }
  return out;
}
"""


class ShotError(Exception):
    """One plain line."""


def parse_size(text: str) -> tuple[int, int]:
    found = re.fullmatch(r"(\d{2,5})x(\d{2,5})", text or "")
    if not found:
        raise ShotError("the size must be WIDTHxHEIGHT in pixels, like 393x852")
    width, height = int(found.group(1)), int(found.group(2))
    if not (100 <= width <= 4000 and 100 <= height <= 4000):
        raise ShotError("the size must be between 100 and 4000 pixels each way")
    return width, height


def shoot(address: str, size: tuple[int, int], out: Path) -> int:
    parts = urllib.parse.urlsplit(address)
    if parts.scheme not in ("http", "https") or parts.hostname not in LOOPBACK:
        raise ShotError("only a page running on this laptop is pictured")
    from playwright.sync_api import sync_playwright   # only here: the package never imports this file

    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": size[0], "height": size[1]})
            page.goto(address, timeout=LOAD_MS, wait_until="load")
            page.wait_for_timeout(SETTLE_MS)
            page.screenshot(path=str(out / "shot.png"), type="png")
            elements = page.evaluate(LIST_JS, ELEMENTS_MAX)
        finally:
            browser.close()
    (out / "elements.json").write_text(json.dumps(elements[:ELEMENTS_MAX], ensure_ascii=False), encoding="utf-8")
    return len(elements)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="take one picture of a page and list what is visible on it")
    ap.add_argument("--address", required=True)
    ap.add_argument("--size", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    try:
        shoot(args.address, parse_size(args.size), Path(args.out))
    except ShotError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except Exception as e:   # Playwright's own errors: one line, never a traceback
        first = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
        print(f"error: {first}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
