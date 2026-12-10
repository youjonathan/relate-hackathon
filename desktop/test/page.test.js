'use strict';
// The Confirm window's own page logic, run in node against a stand-in document and a stand-in clock: the real script
// from pages/confirm.html, so what the person's click can and cannot do is tested, not just read.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const HTML = fs.readFileSync(path.join(__dirname, '..', 'pages', 'confirm.html'), 'utf8');
const SCRIPT = /<script>([\s\S]*)<\/script>/.exec(HTML)[1];

function makePage({ scrollable = true } = {}) {
  let now = 0;
  const timers = [];
  const answers = [];
  const listeners = {};
  const el = () => ({ disabled: false, textContent: '', className: '', scrollTop: 0, clientHeight: 100, scrollHeight: scrollable ? 500 : 100, children: [], handlers: {},
    appendChild(c) { this.children.push(c); }, focus() {}, addEventListener(type, fn) { (this.handlers[type] ||= []).push(fn); }, fire(type, e = {}) { for (const fn of this.handlers[type] || []) fn(e); } });
  const els = { who: el(), lines: el(), text: el(), scroll: el(), hint: el(), cancel: el(), confirm: el() };
  els.confirm.disabled = true;
  let shownCallback = null;
  let viewResolve;
  const ctx = vm.createContext({
    document: { getElementById: (id) => els[id], createElement: () => el(), addEventListener: (type, fn) => { listeners[type] = fn; } },
    window: { relateConfirm: { onShown: (cb) => { shownCallback = cb; }, view: () => new Promise((r) => { viewResolve = r; }), answer: (v) => answers.push(v) }, addEventListener() {} },
    performance: { now: () => now },
    setTimeout: (fn, ms) => timers.push({ fn, at: now + ms }),
  });
  vm.runInContext(SCRIPT, ctx);
  const page = {
    els, answers, listeners,
    async load(shown = false) { viewResolve({ person: 'jonathan', login: 'jonathan-gh', lines: ['a', 'b'], detail: 'exact', shown }); await new Promise((r) => setImmediate(r)); },
    shown() { shownCallback(); },
    advance(ms) { now += ms; for (const t of timers.filter((x) => x.at <= now)) { timers.splice(timers.indexOf(t), 1); t.fn(); } },
    scrollToEnd() { els.scroll.scrollTop = els.scroll.scrollHeight - els.scroll.clientHeight; els.scroll.fire('scroll'); },
    click() { els.confirm.onclick(); },
  };
  return page;
}

test('Confirm stays off until a second after the window was shown AND the end was reached; the clock starts at "shown", not at load', async () => {
  const p = makePage();
  await p.load();
  p.advance(5000);                         // loaded long ago, but the window was never shown: still off
  p.scrollToEnd();
  assert.equal(p.els.confirm.disabled, true);
  p.shown();                               // now shown and focused: the second starts here
  p.advance(900);
  assert.equal(p.els.confirm.disabled, true);
  p.advance(200);
  assert.equal(p.els.confirm.disabled, false);
});

test('it is off at the top even after the second, and turns off again when scrolled back up', async () => {
  const p = makePage();
  await p.load();
  p.shown(); p.advance(1500);
  assert.equal(p.els.confirm.disabled, true);
  assert.match(p.els.hint.textContent, /Scroll to the end/);
  p.scrollToEnd();
  assert.equal(p.els.confirm.disabled, false);
  p.els.scroll.scrollTop = 0; p.els.scroll.fire('scroll');
  assert.equal(p.els.confirm.disabled, true);
});

test('a window shown before the page asked for its view starts the second from the view’s own "shown"', async () => {
  const p = makePage();
  await p.load(true);
  p.scrollToEnd();
  p.advance(1100);
  assert.equal(p.els.confirm.disabled, false);
});

test('a press that began before Confirm turned on is ignored; a press that began after counts', async () => {
  const p = makePage();
  await p.load();
  p.shown(); p.advance(500);
  p.scrollToEnd();                          // at the end, but the second is not up: off
  p.els.confirm.fire('mousedown');          // a mouse-down on the disabled button does nothing
  p.advance(600);                           // Confirm turns on while the button is still held
  p.click();                                // the click's press began before it turned on
  assert.deepEqual(p.answers, []);
  p.els.confirm.fire('mousedown'); p.advance(50); p.click();   // a fresh press
  assert.deepEqual(p.answers, [true]);
  p.click();                                // a click with no press of its own does nothing
  assert.deepEqual(p.answers, [true]);
});

test('a keyboard press counts like a mouse press; a bare click event with no press does not', async () => {
  const p = makePage();
  await p.load();
  p.shown(); p.scrollToEnd(); p.advance(1200);
  p.click();
  assert.deepEqual(p.answers, []);
  p.els.confirm.fire('keydown', { key: 'Tab' }); p.click();
  assert.deepEqual(p.answers, []);
  p.els.confirm.fire('keydown', { key: 'Enter' }); p.click();
  assert.deepEqual(p.answers, [true]);
});

test('Cancel and Escape answer false at any time', async () => {
  const p = makePage();
  await p.load();
  p.els.cancel.onclick();
  p.listeners.keydown({ key: 'Escape', preventDefault() {} });
  assert.deepEqual(p.answers, [false, false]);
});

test('a short change (nothing to scroll) still waits the second after it is shown', async () => {
  const p = makePage({ scrollable: false });
  await p.load();
  assert.equal(p.els.confirm.disabled, true);
  p.shown(); p.advance(1100);
  assert.equal(p.els.confirm.disabled, false);
});

test('the page keeps lines and the exact text from drawing outside their boxes', () => {
  assert.match(HTML, /\.line \{[^}]*overflow: hidden/);
  assert.match(HTML, /\npre \{[^}]*overflow: hidden|\n  pre \{[^}]*overflow: hidden/);
});
