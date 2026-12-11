'use strict';
// The step count on the setup path (switch app_setup): always three steps, Claude Code, GitHub sign-in, Start or join.
// pages/setup.html says "Step 1 of 3" and "Step 3 of 3"; pages/signin.html says "Step 2 of 3" only where setup comes first.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const PAGES = path.join(__dirname, '..', 'pages');
const flush = () => new Promise((r) => setImmediate(r));
const settle = async () => { for (let i = 0; i < 6; i++) await flush(); };

class El {
  constructor(id, hidden) { this.id = id; this.hidden = hidden; this._text = ''; this.children = []; this.value = ''; this.disabled = false; }
  get textContent() { return this._text + this.children.map((c) => (typeof c === 'string' ? c : c.textContent)).join(''); }
  set textContent(v) { this._text = String(v); this.children = []; }
  append(...n) { this.children.push(...n); }
  replaceChildren(...n) { this._text = ''; this.children = n; }
}
function makePage(file, api, search = '') {
  const html = fs.readFileSync(path.join(PAGES, file), 'utf8');
  const script = /<script>([\s\S]*)<\/script>/.exec(html)[1];
  const els = {};
  for (const m of html.replace(/<script>[\s\S]*<\/script>/, '').matchAll(/<(\w+)([^>]*)>/g)) {
    const id = /\sid="([^"]+)"/.exec(m[2]);
    if (id) els[id[1]] = new El(id[1], /(^|\s)hidden(\s|$|=)/.test(m[2]));
  }
  const fake = new Proxy({}, { get: (t, k) => (...a) => (k in api ? api[k](...a) : Promise.resolve(null)) });
  vm.runInContext(script, vm.createContext({
    document: { getElementById: (id) => els[id] || null, createElement: () => new El(null, false) },
    window: { relateSetup: fake, location: { search } }, setTimeout: () => 0,
  }));
  return { els };
}
const SETUP = (signedIn) => ({ setupState: async () => ({ step: 'claude', signedIn }), joinSwitches: async () => ({ app_setup: true, judge_path: false }),
  claudeCheck: async () => ({ step: 'install', line: 'x' }) });

test('setup.html counts three steps: Claude Code is 1 of 3, Start or join and Start a project are 3 of 3', async () => {
  const page = makePage('setup.html', SETUP(false));
  await settle();
  assert.equal(page.els.stepclaude.textContent, 'Step 1 of 3');
  const choose = makePage('setup.html', SETUP(false), '?step=choose');
  await settle();
  assert.equal(choose.els.stepchoose.textContent, 'Step 3 of 3');
  choose.els.startproject.onclick();
  assert.equal(choose.els.stepstartway.textContent, 'Step 3 of 3');
});

test('signed in already: the count still says 3, and Start or join is 3 of 3 (never 2 of 2)', async () => {
  const first = makePage('setup.html', SETUP(true));
  await settle();
  assert.equal(first.els.stepclaude.textContent, 'Step 1 of 3');
  const choose = makePage('setup.html', SETUP(true), '?step=choose');
  await settle();
  assert.equal(choose.els.stepchoose.textContent, 'Step 3 of 3');
});

test('signin.html says Step 2 of 3 only with app_setup on and no team copy yet', async () => {
  const BASE = { state: async () => ({ phase: 'code', code: 'ABCD-1234', identity: null }) };
  const cases = [
    [{ app_setup: true }, false, 'Step 2 of 3'],
    [{ app_setup: true }, true, ''],
    [{ app_setup: false }, false, ''],
    [null, false, ''],
  ];
  for (const [sw, copy, want] of cases) {
    const page = makePage('signin.html', { ...BASE, joinSwitches: async () => sw, hasCopy: async () => copy });
    await settle();
    assert.equal(page.els.stepsignin.textContent, want, JSON.stringify([sw, copy]));
    assert.equal(page.els.stepsignin.hidden, want === '');
  }
});
