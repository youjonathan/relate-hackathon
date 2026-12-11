'use strict';
// The judge's button on the sign-in page and the remembered "Continue without GitHub" (docs/judge-path.md, desktop/README.md).
// The page's script runs in node against a stand-in document; setSkipped is cut out of main.js and run against a throwaway folder,
// never the real data folder.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const vm = require('node:vm');
const jm = require('../judgemain.js');

const DESKTOP = path.join(__dirname, '..');
const MAIN = fs.readFileSync(path.join(DESKTOP, 'main.js'), 'utf8');
const HTML = fs.readFileSync(path.join(DESKTOP, 'pages', 'signin.html'), 'utf8');
const flush = () => new Promise((r) => setImmediate(r));
const settle = async () => { for (let i = 0; i < 6; i++) await flush(); };

class El {
  constructor(id, hidden, tag) { this.id = id; this.hidden = hidden; this.tag = tag; this._text = ''; this.children = []; this.disabled = false; }
  get textContent() { return this._text + this.children.map((c) => (typeof c === 'string' ? c : c.textContent)).join(''); }
  set textContent(v) { this._text = String(v); this.children = []; }
  append(...n) { this.children.push(...n); }
  replaceChildren(...n) { this._text = ''; this.children = n; }
}

function makePage(api) {
  const script = /<script>([\s\S]*)<\/script>/.exec(HTML)[1];
  const els = {};
  for (const m of HTML.replace(/<script>[\s\S]*<\/script>/, '').matchAll(/<(\w+)([^>]*)>/g)) {
    const id = /\sid="([^"]+)"/.exec(m[2]);
    if (id) els[id[1]] = new El(id[1], /(^|\s)hidden(\s|$|=)/.test(m[2]), m[1]);
  }
  const calls = [];
  const fake = new Proxy({}, { get: (t, k) => (...a) => { calls.push([k, ...a]); return k in api ? api[k](...a) : Promise.resolve(null); } });
  vm.runInContext(script, vm.createContext({
    document: { getElementById: (id) => els[id] || null, createElement: (tag) => new El(null, false, tag) },
    window: { relateSetup: fake }, setTimeout: () => 0,
  }));
  return { els, calls };
}
const BASE = { state: async () => ({ phase: 'code', code: 'ABCD-1234', identity: null }) };
const names = (page) => page.calls.map((c) => c[0]);

test('signin.html: the judge block sits at the top, is hidden in the html, and every new line in it is marked stand-in', () => {
  const block = /<!-- The judge's path[^>]*-->\s*<div id="judge" hidden>[\s\S]*?<\/div>/.exec(HTML);
  assert.ok(block);
  assert.match(block[0], /stand-in words \(picks page\)/);
  assert.match(block[0], /<button id="judgego" class="main">Try this out if you&rsquo;re a Relate judge<\/button>/);
  assert.match(block[0], /A judge needs no GitHub sign-in\./);
  assert.ok(HTML.indexOf('id="judge"') < HTML.indexOf('<h1>'));
  assert.ok(!/[–—]/.test(block[0]));   // no long dashes
});

test('signin.html: with judge_path off the page is as before and asks nothing of the judge path', async () => {
  for (const sw of [{ judge_path: false }, {}, null]) {
    const page = makePage({ ...BASE, joinSwitches: async () => sw });
    await settle();
    assert.equal(page.els.judge.hidden, true);
    assert.equal(page.els.github.hidden, false);
    assert.ok(!names(page).includes('judgeStart') && !names(page).includes('continueWithout'));
  }
});

for (const setup of [false, true]) {
  test(`signin.html: with judge_path on (app_setup ${setup ? 'on' : 'off'}) the button shows; a press remembers the skip first, then runs the judge path, and the GitHub steps step aside`, async () => {
    const page = makePage({ ...BASE, joinSwitches: async () => ({ judge_path: true, app_setup: setup }),
      judgeStart: async () => ({ ok: true, copy_dir: '/h/copy', problems: [], notes: [] }) });
    await settle();
    assert.equal(page.els.judge.hidden, false);
    assert.equal(page.els.github.hidden, false);
    const done = page.els.judgego.onclick();
    assert.equal(page.els.judgebusy.hidden, false);
    assert.equal(page.els.judgego.disabled, true);
    assert.equal(page.els.github.hidden, true);
    await done; await settle();
    const seq = names(page).filter((n) => n === 'continueWithout' || n === 'judgeStart');
    assert.deepEqual(seq, ['continueWithout', 'judgeStart']);
    assert.deepEqual(page.calls.find((c) => c[0] === 'continueWithout'), ['continueWithout', true]);   // stay on this page
    assert.equal(page.els.judgemsg.hidden, true);
    assert.equal(page.els.github.hidden, true);   // main shows the project's page
  });
}

test('signin.html: a problem is said as text with its one fix; a closed picker or a failure brings the GitHub steps back and starts a new code', async () => {
  const answers = [
    { ok: false, problems: [{ line: 'This Mac has no git yet.', fix: 'Run xcode-select --install.' }], notes: [] },
    { cancelled: true },
    null,
  ];
  const page = makePage({ ...BASE, joinSwitches: async () => ({ judge_path: true }), judgeStart: async () => answers.shift() });
  await settle();
  await page.els.judgego.onclick(); await settle();
  assert.equal(page.els.github.hidden, false);
  assert.equal(page.els.judgemsg.hidden, false);
  assert.deepEqual(page.els.judgefix.children.map((li) => li.textContent), ['This Mac has no git yet. To fix it: Run xcode-select --install.']);
  assert.ok(names(page).includes('start'));
  await page.els.judgego.onclick(); await settle();
  assert.equal(page.els.judgemsg.hidden, true);
  assert.equal(page.els.judgefix.hidden, true);
  await page.els.judgego.onclick(); await settle();
  assert.match(page.els.judgefix.children[0].textContent, /could not make the Clipboard project/);
});

// ---- main.js: the remembered skip ----------------------------------------------------------------------------
const SET_SKIPPED = /function setSkipped\(on\) \{[\s\S]*?\n\}\n/;
function setSkippedIn(dir, { selfTest = false } = {}) {
  const SKIP_FILE = path.join(dir, 'signin-skip.json');
  const writeJson = (file, data) => { fs.writeFileSync(file + '.tmp', JSON.stringify(data) + '\n'); fs.renameSync(file + '.tmp', file); };
  const menus = [];
  const ctx = { fs, SKIP_FILE, writeJson, selfTestPath: selfTest ? '/x.png' : null, win: {}, buildMenu: () => menus.push(1), skipped: false };
  vm.createContext(ctx);
  vm.runInContext(SET_SKIPPED.exec(MAIN)[0] + '\nthis.setSkipped = setSkipped;', ctx);
  return { ctx, menus, file: SKIP_FILE };
}

test('setSkipped: a skip is one small file with only {"skipped": true} in the data folder; signing in removes it and rebuilds the menu', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'skip-'));
  try {
    const t = setSkippedIn(dir);
    t.ctx.setSkipped(true);
    assert.equal(fs.readFileSync(t.file, 'utf8').trim(), '{"skipped":true}');
    t.ctx.setSkipped(false);
    assert.ok(!fs.existsSync(t.file));
    t.ctx.setSkipped(false);   // nothing there: no error
    assert.equal(t.menus.length, 3);
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
});

test('setSkipped: a self-test never writes the file', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'skip-'));
  try {
    const t = setSkippedIn(dir, { selfTest: true });
    t.ctx.setSkipped(true);
    assert.deepEqual(fs.readdirSync(dir), []);
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
});

test('main.js: the skip file lives in the data folder, is read once at start (never in a self-test), and is cleared by a sign-in', () => {
  assert.match(MAIN, /const SKIP_FILE = path\.join\(DATA, 'signin-skip\.json'\);/);
  assert.match(MAIN, /if \(!selfTestPath && \(readJson\(SKIP_FILE\) \|\| \{\}\)\.skipped === true\) skipped = true;/);
  assert.match(MAIN, /onSignedIn: async \(id\) => \{ identity = id; setSkipped\(false\);/);
  assert.match(MAIN, /ipcMain\.handle\('relate:join-signin', \(e\) => \{ if \(fromBundledPage\(e\)\) showSignInFromSetup\(\); \}\);/);   // the sign-in page itself (setSkipped(false) and signInWanted), also with setup on
  assert.match(MAIN, /function showSignInFromSetup\(\) \{ setSkipped\(false\); signInWanted = true; return show\(\); \}/);
  assert.match(MAIN, /isSkipped: \(\) => skipped,/);   // setup's 'signin' step reads it, so a remembered skip is not wiped by a relaunch
  assert.match(MAIN, /ipcMain\.handle\('relate:setup-skip', \(e, stay\) => \{ if \(!fromBundledPage\(e\)\) return; signIn\.cancel\(\); setSkipped\(true\); if \(stay !== true\) show\(\); \}\);/);
  const rest = MAIN.replace(SET_SKIPPED, '').replace(/^let skipped = .*$/m, '').replace(/^if \(!selfTestPath && .*$/m, '');
  assert.ok(!/\bskipped\s*=\s*(true|false)/.test(rest), 'every other change of skipped goes through setSkipped');
  assert.ok(!/Keychain|safeStorage|store\./.test(SET_SKIPPED.exec(MAIN)[0]));
});

test('main.js: the File menu shows "Sign in with GitHub" while skipped, and it asks for the sign-in page', () => {
  assert.match(MAIN, /\.\.\.\(skipped && !selfTestPath \? \[\{ label: 'Sign in with GitHub…', click: \(\) => showSignInFromSetup\(\) \}\] : \[\]\),/);
});

test('preload: continueWithout passes only a boolean "stay"', () => {
  const PRELOAD = fs.readFileSync(path.join(DESKTOP, 'preload.js'), 'utf8');
  assert.match(PRELOAD, /continueWithout: \(stay\) => ipcRenderer\.invoke\('relate:setup-skip', stay === true\)/);
});

test('judge path with app_setup on and no identity (the skipped state): the owner copy is made with no GitHub login', async () => {
  const log = [];
  const ownerkey = { available: () => true, has: async () => true, make: async () => ({}), importFile: async () => ({}),
    use: async (reason, fn) => { const b = Buffer.from('PEM'); try { await fn(b); } finally { b.fill(0); } } };
  const python = async (args) => { log.push(args); return JSON.stringify({ ok: true, copy_dir: '/h/c', problems: [], notes: [] }); };
  const v = await jm.runMake({ python, ownerkey, read: () => { throw new Error('ENOENT'); }, folder: '/Users/e/Clip', homedir: '/Users/e', product: 'relate-hackathon', setup: true, github: null, fingerprint: null });
  assert.equal(v.ok, true);
  assert.deepEqual(log[0], ['-m', 'gatekeeper.judgepath', 'make', '/Users/e/Clip', '--owner-key-stdin']);
});
