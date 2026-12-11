'use strict';
// The no-copy page's judge button (switch judge_path, docs/judge-path.md): the page's own script from pages/none.html,
// run in node against a stand-in document and a fake `relateSetup`, as joinpage.test.js does.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const lib = require('../lib.js');

const HTML = fs.readFileSync(path.join(__dirname, '..', 'pages', 'none.html'), 'utf8');
const flush = () => new Promise((r) => setImmediate(r));

class El {
  constructor(id, hidden, tag) { this.id = id; this.hidden = hidden; this.tag = tag; this._text = ''; this.children = []; this.value = ''; this.disabled = false; }
  get textContent() { return this._text + this.children.map((c) => (typeof c === 'string' ? c : c.textContent)).join(''); }
  set textContent(v) { this._text = String(v); this.children = []; }
  append(...n) { this.children.push(...n); }
  appendChild(n) { this.children.push(n); }
  replaceChildren(...n) { this._text = ''; this.children = n; }
  setAttribute() {}
  addEventListener() {}
  get innerHTML() { return ''; }
  set innerHTML(v) { throw new Error('innerHTML must never be used for supplied values'); }
}

function makePage(api) {
  const script = /<script>([\s\S]*)<\/script>/.exec(HTML)[1];
  const els = {};
  for (const m of HTML.replace(/<script>[\s\S]*<\/script>/, '').matchAll(/<(\w+)([^>]*)>/g)) {
    const id = /\sid="([^"]+)"/.exec(m[2]);
    if (id) els[id[1]] = new El(id[1], /(^|\s)hidden(\s|$|=)/.test(m[2]), m[1]);
  }
  const calls = [];
  const fake = new Proxy({}, { get: (t, k) => (...a) => { calls.push(k); return k in api ? api[k](...a) : Promise.resolve(null); } });
  vm.runInContext(script, vm.createContext({
    document: { getElementById: (id) => els[id] || null, createElement: (tag) => new El(null, false, tag), createTextNode: (s) => String(s) },
    window: { relateSetup: fake, addEventListener() {} }, setTimeout: () => 0, clearTimeout() {},
  }));
  return { els, calls };
}
const settle = async () => { for (let i = 0; i < 5; i++) await flush(); };
const BASE = { state: async () => ({ identity: null }), commands: async () => lib.noCopyCommands(null), hasCopy: async () => false };

test('the judge block is above the start and join guidance, hidden in the html, and every line in it is marked stand-in', () => {
  const block = /<!-- The judge's path[^>]*-->\s*<div id="judge" hidden>[\s\S]*?<\/div>/.exec(HTML);
  assert.ok(block, 'the block and its comment');
  assert.match(block[0], /stand-in words \(picks page\)/);
  assert.ok(HTML.indexOf('id="judge"') < HTML.indexOf('id="joinpaths"'));
  assert.ok(HTML.indexOf('id="judge"') < HTML.indexOf('id="owner"'));
  assert.match(block[0], /<button id="judgego" class="main">Try this out if you&rsquo;re a Relate judge<\/button>/);
});

test('with judge_path off the button stays hidden and nothing of the judge path is asked', async () => {
  for (const sw of [{ join_paths: false }, { join_paths: false, judge_path: false }, null]) {
    const page = makePage({ ...BASE, joinSwitches: async () => sw });
    await settle();
    assert.equal(page.els.judge.hidden, true);
    assert.ok(!page.calls.includes('judgeStart'));
  }
});

test('with judge_path on the button shows; a press asks main once and says nothing when main opens the project', async () => {
  let pressed = 0;
  const page = makePage({ ...BASE, joinSwitches: async () => ({ join_paths: false, judge_path: true }),
    judgeStart: async () => { pressed += 1; return { ok: true, copy_dir: '/h/copy', problems: [], notes: [] }; } });
  await settle();
  assert.equal(page.els.judge.hidden, false);
  assert.equal(page.els.joinpaths.hidden, true);   // the join switch is its own
  const done = page.els.judgego.onclick();
  assert.equal(page.els.judgebusy.hidden, false);
  assert.equal(page.els.judgego.disabled, true);
  await done; await settle();
  assert.equal(pressed, 1);
  assert.equal(page.els.judgebusy.hidden, true);
  assert.equal(page.els.judgemsg.hidden, true);
  assert.equal(page.els.judgefix.hidden, true);
});

test('a problem is said in plain words with its one fix, as text; a closed picker says nothing', async () => {
  const answers = [
    { ok: false, problems: [{ line: 'This Mac has no git yet, and the project needs it.', fix: 'Open Terminal, run xcode-select --install, let it finish, then press the button again.' },
      { line: 'There is already something at /Users/emma/All-Nighter Clipboard.', fix: 'Pick a new folder name.' }], notes: [] },
    { cancelled: true },
    null,
  ];
  const page = makePage({ ...BASE, joinSwitches: async () => ({ judge_path: true }), judgeStart: async () => answers.shift() });
  await settle();
  await page.els.judgego.onclick(); await settle();
  assert.equal(page.els.judgemsg.hidden, false);
  assert.equal(page.els.judgefix.hidden, false);
  const lines = page.els.judgefix.children.map((li) => li.textContent);
  assert.deepEqual(lines, ['This Mac has no git yet, and the project needs it. To fix it: Open Terminal, run xcode-select --install, let it finish, then press the button again.',
    'There is already something at /Users/emma/All-Nighter Clipboard. To fix it: Pick a new folder name.']);
  assert.equal(page.els.judgego.disabled, false);
  await page.els.judgego.onclick(); await settle();   // the picker closed: the last words go, nothing new is said
  assert.equal(page.els.judgemsg.hidden, true);
  assert.equal(page.els.judgefix.hidden, true);
  await page.els.judgego.onclick(); await settle();   // no answer at all: still one plain line, never an empty screen
  assert.equal(page.els.judgefix.children.length, 1);
  assert.match(page.els.judgefix.children[0].textContent, /could not make the Clipboard project/);
});
