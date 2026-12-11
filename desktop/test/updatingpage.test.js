'use strict';
// The updating page's own script (pages/updating.html), run in node against a stand-in document and a fake `relateSetup`,
// in the style of joinpage.test.js: what a person sees for each state, and what the two buttons do.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const HTML = fs.readFileSync(path.join(__dirname, '..', 'pages', 'updating.html'), 'utf8');
const flush = () => new Promise((r) => setImmediate(r));

class El {
  constructor(hidden) { this.hidden = hidden; this.textContent = ''; }
  get innerHTML() { return ''; }
  set innerHTML(v) { throw new Error('innerHTML must never be used for supplied values'); }
}

function makePage(states) {
  const script = /<script>([\s\S]*)<\/script>/.exec(HTML)[1];
  const els = {};
  for (const m of HTML.replace(/<script>[\s\S]*<\/script>/, '').matchAll(/<(\w+)([^>]*)>/g)) {
    const id = /\sid="([^"]+)"/.exec(m[2]);
    if (id) els[id[1]] = new El(/(^|\s)hidden(\s|$|=)/.test(m[2]));
  }
  const calls = [];
  const timers = [];
  let i = 0;
  const api = {
    updateState: async () => { calls.push('updateState'); return states[Math.min(i++, states.length - 1)]; },
    updateRetry: async () => { calls.push('updateRetry'); },
    updateBack: () => { calls.push('updateBack'); },
  };
  const ctx = vm.createContext({ document: { getElementById: (id) => els[id] }, window: { relateSetup: api }, setTimeout: (fn, ms) => { timers.push({ fn, ms }); } });
  vm.runInContext(script, ctx);
  return { els, calls, timers,
    async settle() { for (let k = 0; k < 5; k++) await flush(); },
    async nextTick() { const t = timers.shift(); t.fn(); await this.settle(); },
    seen: (id) => (els[id].hidden ? null : els[id].textContent) };
}

test('progress: the heading names the release and the last five lines show; no words, no buttons', async () => {
  const lines = ['Getting All-Nighter v1.2.0, the version your team uses', 'Step 1 of 5: a', 'Step 2 of 5: b', 'Step 3 of 5: c', 'Step 4 of 5: d', 'Step 5 of 5: e'];
  const p = makePage([{ phase: 'updating', ref: 'v1.2.0', lines, words: '', canBack: false }]);
  await p.settle();
  assert.equal(p.els.head.textContent, 'Getting All-Nighter v1.2.0, the version your team uses');
  assert.equal(p.seen('lines'), lines.slice(-5).join('\n'));
  assert.equal(p.seen('words'), null);
  assert.equal(p.seen('retry'), null); assert.equal(p.seen('back'), null);
});

test('it asks again every half second, so new lines appear', async () => {
  const p = makePage([{ phase: 'updating', ref: 'v1.2.0', lines: ['one'], words: '', canBack: false }, { phase: 'updating', ref: 'v1.2.0', lines: ['one', 'two'], words: '', canBack: false }]);
  await p.settle();
  assert.equal(p.seen('lines'), 'one');
  assert.equal(p.timers[0].ms, 500);
  await p.nextTick();
  assert.equal(p.seen('lines'), 'one\ntwo');
});

test('offline: the words show, Back shows, Try again does not', async () => {
  const words = "Can't reach GitHub to get v1.2.0. All-Nighter tries again when you're online.";
  const p = makePage([{ phase: 'offline', ref: 'v1.2.0', lines: [words], words, canBack: true }]);
  await p.settle();
  assert.equal(p.seen('words'), words);
  assert.equal(p.seen('back'), 'Back');
  assert.equal(p.seen('retry'), null);
});

test('Back shows while nothing has changed yet, and its button calls updateBack', async () => {
  const p = makePage([{ phase: 'updating', ref: 'v1.2.0', lines: ['Getting All-Nighter v1.2.0, the version your team uses'], words: '', canBack: true }]);
  await p.settle();
  assert.equal(p.seen('back'), 'Back');
  p.els.back.onclick();
  assert.deepEqual(p.calls.filter((c) => c === 'updateBack'), ['updateBack']);
});

test('failed: its line shows with Try again and Back; Try again calls updateRetry and reads the state again', async () => {
  const p = makePage([{ phase: 'failed', ref: 'v1.2.0', lines: [], words: 'Could not get All-Nighter v1.2.0: the build stopped. Your earlier version is still in place.', canBack: true },
    { phase: 'updating', ref: 'v1.2.0', lines: ['Getting All-Nighter v1.2.0, the version your team uses'], words: '', canBack: true }]);
  await p.settle();
  assert.match(p.seen('words'), /the build stopped/);
  assert.equal(p.seen('retry'), 'Try again'); assert.equal(p.seen('back'), 'Back');
  p.els.retry.onclick();
  await p.settle();
  assert.ok(p.calls.includes('updateRetry'));
  assert.equal(p.seen('retry'), null);   // the page painted the new state at once
});

test('idle hides the words; supplied text goes in as text, a null state is ignored', async () => {
  const p = makePage([null, { phase: 'idle', ref: 'v1.2.0', lines: ['<b>x</b>'], words: 'old', canBack: false }]);
  await p.settle();
  await p.nextTick();
  assert.equal(p.seen('words'), null);
  assert.equal(p.seen('lines'), '<b>x</b>');
});
