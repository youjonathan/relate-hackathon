'use strict';
// The step count on the setup path (switch app_setup): the first screen has no number; starting a project is two steps,
// GitHub sign-in (pages/signin.html, "Step 1 of 2") and Start a project (pages/setup.html, "Step 2 of 2").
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
const SETUP = (signedIn, step = 'choose') => ({ setupState: async () => ({ step, signedIn }), joinSwitches: async () => ({ app_setup: true, judge_path: false }),
  claudeCheck: async () => ({ step: 'install', line: 'x' }), setupGo: async () => ({ ok: true }) });

test('setup.html: the first screen and the Claude Code step carry no number; Start a project is Step 2 of 2', async () => {
  const page = makePage('setup.html', SETUP(false));
  await settle();
  assert.equal(page.els.choose.hidden, false);
  assert.equal(page.els.stepchoose.textContent, '');
  assert.equal(page.els.stepchoose.hidden, true);
  const claude = makePage('setup.html', SETUP(false), '?step=claude');
  await settle();
  assert.equal(claude.els.stepclaude.textContent, '');
  assert.equal(claude.els.stepclaude.hidden, true);
  const start = makePage('setup.html', SETUP(false), '?step=start-folder');
  await settle();
  assert.equal(start.els.stepstartway.textContent, 'Step 2 of 2');
  assert.equal(start.els.stepstartway.hidden, false);
});

test('signed in already: Start a project opens at once and still says Step 2 of 2', async () => {
  const choose = makePage('setup.html', SETUP(true), '?step=choose');
  await settle();
  assert.equal(choose.els.stepchoose.textContent, '');
  choose.els.startproject.onclick();
  assert.equal(choose.els.startway.hidden, false);
  assert.equal(choose.els.stepstartway.textContent, 'Step 2 of 2');
});

test('signin.html says Step 1 of 2 only on setup\'s way to Start a project: app_setup on, no team copy yet, setup waiting on start-folder', async () => {
  const BASE = { state: async () => ({ phase: 'code', code: 'ABCD-1234', identity: null }) };
  const cases = [
    [{ app_setup: true }, false, 'start-folder', 'Step 1 of 2'],
    [{ app_setup: true }, false, 'choose', ''],
    [{ app_setup: true }, true, 'start-folder', ''],
    [{ app_setup: false }, false, 'start-folder', ''],
    [null, false, 'start-folder', ''],
  ];
  for (const [sw, copy, step, want] of cases) {
    const page = makePage('signin.html', { ...BASE, joinSwitches: async () => sw, hasCopy: async () => copy, setupState: async () => ({ step, signedIn: false }) });
    await settle();
    assert.equal(page.els.stepsignin.textContent, want, JSON.stringify([sw, copy, step]));
    assert.equal(page.els.stepsignin.hidden, want === '');
  }
});

test('signin.html on the way to Start a project keeps the judge\'s block away; elsewhere it shows as before', async () => {
  const api = (step) => ({ state: async () => ({ phase: 'code', code: 'ABCD-1234', identity: null }), joinSwitches: async () => ({ app_setup: true, judge_path: true }),
    hasCopy: async () => false, setupState: async () => ({ step, signedIn: false }) });
  const start = makePage('signin.html', api('start-folder'));
  await settle();
  assert.equal(start.els.judge.hidden, true);
  const other = makePage('signin.html', api('choose'));
  await settle();
  assert.equal(other.els.judge.hidden, false);
});
