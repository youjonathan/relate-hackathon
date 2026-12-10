'use strict';
// The no-copy page's and the join page's own scripts, run in node against a stand-in document and a fake `relateSetup`
// (the real scripts from pages/none.html and pages/join.html, so what a click does is tested, not just read).
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const lib = require('../lib.js');

const PAGES = path.join(__dirname, '..', 'pages');
const FIXTURE = path.join(__dirname, 'fixtures', 'none-before.txt');
const BLOCKS = new Set(['p', 'li', 'ul', 'ol', 'h1', 'h2', 'div', 'button', 'body', 'label']);
const VOID = new Set(['meta', 'br', 'input', 'img', 'hr', 'link']);
const flush = () => new Promise((r) => setImmediate(r));

class El {
  constructor(id, hidden) { this.id = id; this.hidden = hidden; this._text = ''; this.textSet = false; this.children = []; this.value = ''; this.disabled = false; this.handlers = {}; this.attrs = {}; }
  get textContent() { return this.textSet ? this._text : this.children.map((c) => (typeof c === 'string' ? c : c.textContent)).join(''); }
  set textContent(v) { this._text = String(v); this.textSet = true; this.children = []; }
  append(...nodes) { this.textSet = false; this.children.push(...nodes); }
  appendChild(n) { this.append(n); }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  addEventListener(type, fn) { (this.handlers[type] ||= []).push(fn); }
  focus() {}
  get innerHTML() { return ''; }
  set innerHTML(v) { throw new Error('innerHTML must never be used for supplied values'); }
}

// A page's script against a stand-in document built from its own html (ids and `hidden` attributes) and a fake clock.
function makePage(file, api = {}) {
  const html = fs.readFileSync(path.join(PAGES, file), 'utf8');
  const script = /<script>([\s\S]*)<\/script>/.exec(html)[1];
  const els = {};
  for (const m of html.replace(/<script>[\s\S]*<\/script>/, '').matchAll(/<(\w+)([^>]*)>/g)) {
    const id = /\sid="([^"]+)"/.exec(m[2]);
    if (id) els[id[1]] = new El(id[1], /(^|\s)hidden(\s|$|=)/.test(m[2]));
  }
  let now = 0;
  const timers = [];
  const calls = [];
  const fake = new Proxy({ ...api }, { get: (t, k) => (k in t ? t[k] : (...a) => { calls.push([k, ...a]); return Promise.resolve(null); }) });
  const wrapped = new Proxy(fake, { get: (t, k) => { const f = t[k]; return typeof f === 'function' && k in api ? (...a) => { calls.push([k, ...a]); return f(...a); } : f; } });
  const ctx = vm.createContext({
    document: { getElementById: (id) => els[id] || null, createElement: () => new El(null, false), createTextNode: (s) => String(s) },
    window: { relateSetup: wrapped, addEventListener() {} },
    setTimeout: (fn, ms) => { timers.push({ fn, at: now + ms }); return timers.length; }, clearTimeout() {},
  });
  vm.runInContext(script, ctx);
  return {
    els, calls, html,
    async advance(ms) { now += ms; for (let i = 0; i < 20; i++) { const due = timers.filter((t) => t.at <= now); if (!due.length) break; for (const t of due) { timers.splice(timers.indexOf(t), 1); t.fn(); } await flush(); } await flush(); },
    async settle() { await flush(); await flush(); await flush(); },
    called: (name) => calls.filter((c) => c[0] === name),
  };
}

// What a person sees: the page's html with hidden elements dropped and the script's own text put in place, one block per line.
function render(page) {
  const body = page.html.replace(/<script>[\s\S]*<\/script>/, '').replace(/<style>[\s\S]*<\/style>/, '').replace(/<!--[\s\S]*?-->/g, '').replace(/<!doctype[^>]*>/i, '');
  const out = [];
  let line = '';
  const flushLine = () => { const t = line.replace(/\s+/g, ' ').trim(); if (t) out.push(t); line = ''; };
  const stack = [];
  let skipFrom = null;
  const re = /<(\/?)(\w+)([^>]*)>|([^<]+)/g;
  let m;
  while ((m = re.exec(body))) {
    if (m[4] !== undefined) { if (skipFrom === null) line += m[4].replace(/&rsquo;/g, '’').replace(/&hellip;/g, '…'); continue; }
    const [, close, tag, attrs] = m;
    if (BLOCKS.has(tag)) flushLine();
    if (close) {
      if (VOID.has(tag)) continue;
      const top = stack.pop();
      if (top && skipFrom === stack.length) skipFrom = null;
      continue;
    }
    if (VOID.has(tag)) { if (skipFrom === null && tag === 'input') line += `[input ${/\sid="([^"]+)"/.exec(attrs)?.[1] || ''}]`; continue; }
    const id = /\sid="([^"]+)"/.exec(attrs);
    const el = id ? page.els[id[1]] : null;
    const hidden = el ? el.hidden : /(^|\s)hidden(\s|$|=)/.test(attrs);
    stack.push(tag);
    if (skipFrom === null) {
      if (hidden) skipFrom = stack.length - 1;
      else if (el && (el.textSet || el.children.length)) { flushLine(); line += el.textContent; skipFrom = stack.length - 1; }
    }
  }
  flushLine();
  const title = /<title>([^<]*)<\/title>/.exec(page.html);
  return `title: ${title ? title[1] : ''}\n${out.join('\n')}\n`;
}

const NONE_API = (identity) => ({
  state: async () => ({ identity }),
  commands: async () => (identity ? lib.noCopyCommands(identity.login) : lib.noCopyCommands(null)),
  hasCopy: async () => false,
});

async function renderNone(identity, extra = {}) {
  const page = makePage('none.html', { ...NONE_API(identity), ...extra });
  await page.settle();
  return render(page);
}

// B2-2: with `join_paths` off the no-copy page is exactly what it was at the seam (fixtures/none-before.txt)
async function noneBefore() {
  return `== signed out\n${await renderNone(null)}== signed in\n${await renderNone({ login: 'jonathan-gh', fingerprint: 'aaaa bbbb cccc dddd' })}`;
}
if (process.env.RELATE_WRITE_NONE_FIXTURE) {
  noneBefore().then((t) => { fs.writeFileSync(FIXTURE, t); });
}
