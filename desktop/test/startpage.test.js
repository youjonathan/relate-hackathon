'use strict';
// pages/start-empty.html's own script, run in node against a stand-in document and a fake `relateSetup` (pattern: joinpage.test.js).
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const FILE = path.join(__dirname, '..', 'pages', 'start-empty.html');
const flush = () => new Promise((r) => setImmediate(r));

class El {
  constructor(id, hidden) { this.id = id; this.hidden = hidden; this._text = ''; this.textSet = false; this.children = []; this.value = ''; this.checked = false; this.onclick = null; }
  get textContent() { return this.textSet ? this._text : this.children.map((c) => (typeof c === 'string' ? c : c.textContent)).join(''); }
  set textContent(v) { this._text = String(v); this.textSet = true; this.children = []; }
  append(...nodes) { this.textSet = false; this.children.push(...nodes); }
  get innerHTML() { return ''; }
  set innerHTML(v) { throw new Error('innerHTML must never be used for supplied values'); }
}

function makePage(api) {
  const html = fs.readFileSync(FILE, 'utf8');
  const script = /<script>([\s\S]*)<\/script>/.exec(html)[1];
  const els = {};
  for (const m of html.replace(/<script>[\s\S]*<\/script>/, '').matchAll(/<(\w+)([^>]*)>/g)) {
    const id = /\sid="([^"]+)"/.exec(m[2]);
    if (id) els[id[1]] = new El(id[1], /(^|\s)hidden(\s|$|=)/.test(m[2]));
  }
  const timers = [];
  const ctx = vm.createContext({
    document: { getElementById: (id) => els[id] || null, createElement: () => new El(null, false), createTextNode: (s) => String(s) },
    window: { relateSetup: api },
    setTimeout: (fn, ms) => { timers.push({ fn, ms }); return timers.length; },
  });
  vm.runInContext(script, ctx);
  const visible = () => ['q1', 'q2', 'q3', 'q4', 'q5', 'q6'].filter((id) => !els[id].hidden);
  return { els, html, visible, timers, async tick() { const t = timers.splice(0); for (const x of t) x.fn(); await flush(); await flush(); } };
}

const click = async (el) => { el.onclick(); await flush(); await flush(); };

function walkToTeam(page) {
  return (async () => {
    page.els.name.value = 'Bird Tracker';
    await click(page.els.q1next);
    page.els.sentence.value = 'Shows which birds visit.';
    await click(page.els.q2next);
    await click(page.els.parentpick);
    await click(page.els.q3next);
    await click(page.els.kindcli);
  })();
}

test('one question on each screen, in the order name, sentence, place, kind, team; Back on every screen', async () => {
  const gone = [];
  const page = makePage({ startPick: async () => ({ folder: '/Users/x/Projects' }), setupGo: (s) => gone.push(s) });
  assert.deepEqual(page.visible(), ['q1']);
  for (const id of ['q1back', 'q2back', 'q3back', 'q4back', 'q5back']) assert.ok(page.els[id], id);
  page.els.name.value = 'Bird Tracker';
  await click(page.els.q1next);
  assert.deepEqual(page.visible(), ['q2']);
  await click(page.els.q2back);
  assert.deepEqual(page.visible(), ['q1']);
  await click(page.els.q1back);
  assert.deepEqual(gone, ['choose']);
});

test('a bad name, empty sentence or no folder stops on that screen with a line', async () => {
  const page = makePage({ startPick: async () => ({ cancelled: true }) });
  page.els.name.value = '../x';
  await click(page.els.q1next);
  assert.deepEqual(page.visible(), ['q1']);
  assert.equal(page.els.q1msg.hidden, false);
  page.els.name.value = 'Birds';
  await click(page.els.q1next);
  await click(page.els.q2next);
  assert.deepEqual(page.visible(), ['q2']);
  page.els.sentence.value = 'Birds.';
  await click(page.els.q2next);
  await click(page.els.parentpick);   // cancelled: nothing chosen
  await click(page.els.q3next);
  assert.deepEqual(page.visible(), ['q3']);
  assert.equal(page.els.q3msg.hidden, false);
});

test('the walk sends exactly the checked answers to startProject, with kind and repo choice', async () => {
  const sent = [];
  const page = makePage({
    startPick: async (k) => { assert.equal(k, 'parent'); return { folder: '/Users/x/Projects' }; },
    startProject: async (o) => { sent.push(JSON.parse(JSON.stringify(o))); return { ok: true }; },
    startState: async () => ({ phase: 'working', steps: [{ key: 'folder', text: 'Made your project folder.', done: true }, { key: 'copy', text: 'Your team copy is ready.', done: false }], repoCode: null }),
  });
  page.els.makerepo.checked = true;
  await walkToTeam(page);
  assert.deepEqual(page.visible(), ['q5']);
  page.els.tgithub.value = 'emma-gh'; page.els.tperson.value = ' Emma ';
  await click(page.els.teamadd);
  assert.equal(page.els.teamlist.children.length, 1);
  await click(page.els.start);
  assert.deepEqual(sent, [{ way: 'empty', name: 'Bird Tracker', sentence: 'Shows which birds visit.', parent: '/Users/x/Projects', kind: 'cli', team: [{ github: 'emma-gh', person: 'Emma' }], makeRepo: true }]);
  assert.deepEqual(page.visible(), ['q6']);
  assert.equal(page.els.steps.children.length, 2);
  assert.equal(page.els.steps.children[0].textContent, '✓ Made your project folder.');
  assert.equal(page.els.steps.children[1].textContent, '○ Your team copy is ready.');
  assert.equal(page.timers.length, 1, 'it asks again');
});

test('each kind button sends its own word; Later starts with no team', async () => {
  for (const [id, kind] of [['kindwebsite', 'website'], ['kindcli', 'cli'], ['kindphone', 'phone']]) {
    const sent = [];
    const page = makePage({ startPick: async () => ({ folder: '/p' }), startProject: async (o) => { sent.push(JSON.parse(JSON.stringify(o))); return { ok: true }; }, startState: async () => ({ phase: 'working', steps: [] }) });
    page.els.name.value = 'A'; await click(page.els.q1next);
    page.els.sentence.value = 'S'; await click(page.els.q2next);
    await click(page.els.parentpick); await click(page.els.q3next);
    await click(page.els[id]);
    await click(page.els.later);
    assert.equal(sent[0].kind, kind);
    assert.deepEqual(sent[0].team, []);
    assert.equal(sent[0].makeRepo, false);
  }
});

test('a half-typed team row is not dropped silently, and a bad login is refused', async () => {
  const sent = [];
  const page = makePage({ startPick: async () => ({ folder: '/p' }), startProject: async (o) => { sent.push(JSON.parse(JSON.stringify(o))); return { ok: true }; }, startState: async () => ({ phase: 'working', steps: [] }) });
  await walkToTeam(page);
  page.els.tgithub.value = 'bad login'; page.els.tperson.value = 'E';
  await click(page.els.teamadd);
  assert.equal(page.els.teamlist.children.length, 0);
  assert.equal(page.els.q5msg.hidden, false);
  await click(page.els.start);
  assert.deepEqual(sent, []);
  assert.deepEqual(page.visible(), ['q5']);
});

test('the repo code is shown while GitHub waits; a failure shows its line and Back', async () => {
  let state = { phase: 'preparing', steps: [], repoCode: { userCode: 'ABCD-1234', address: 'https://github.com/login/device' } };
  const page = makePage({ startPick: async () => ({ folder: '/p' }), startProject: async () => ({ ok: true }), startState: async () => state });
  await walkToTeam(page);
  await click(page.els.later);
  assert.equal(page.els.repobox.hidden, false);
  assert.equal(page.els.code.textContent, 'ABCD-1234');
  state = { phase: 'failed', steps: [], repoCode: null, error: 'The owner key was not unlocked, so nothing was started.' };
  await page.tick();
  assert.equal(page.els.repobox.hidden, true);
  assert.equal(page.els.q6msg.textContent, 'The owner key was not unlocked, so nothing was started.');
  assert.equal(page.els.q6again.hidden, false);
  assert.equal(page.timers.length, 0, 'it stops asking');
  await click(page.els.q6back);
  assert.deepEqual(page.visible(), ['q5']);
});

test('startProject refusing shows its reason on the team screen and goes nowhere', async () => {
  const page = makePage({ startPick: async () => ({ folder: '/p' }), startProject: async () => ({ ok: false, reason: 'There is already a folder called A there.' }) });
  await walkToTeam(page);
  await click(page.els.later);
  assert.deepEqual(page.visible(), ['q5']);
  assert.equal(page.els.q5msg.textContent, 'There is already a folder called A there.');
});

test('the page has the same content security policy as the no-copy page and no remote or inline-handler loading', () => {
  const html = fs.readFileSync(FILE, 'utf8');
  const none = fs.readFileSync(path.join(__dirname, '..', 'pages', 'none.html'), 'utf8');
  const csp = (h) => /http-equiv="Content-Security-Policy" content="([^"]+)"/.exec(h)[1];
  assert.equal(csp(html), csp(none));
  assert.ok(!/\son\w+=/.test(html.replace(/<script>[\s\S]*<\/script>/, '')), 'no inline handlers');
  assert.ok(!/(src|href)=/.test(html.replace('<link rel="stylesheet" href="app.css">', '')));   // the one link is the shared stylesheet beside the pages
  for (const w of ['A website', 'A command-line tool', 'A phone app', 'Make a private GitHub repo for the team', 'Later']) assert.ok(html.includes(w), w);
  assert.ok(!/Shift Match|Maya|Theo|Priya/.test(html));
});
