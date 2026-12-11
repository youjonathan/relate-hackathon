'use strict';
// The admit sheet: its page script (pages/admit.html) against a stand-in document and a fake `relateAdmit`, its preload, and the
// sheet window's guards (createAdmitSheet in inviterun.js) against a stand-in BrowserWindow and ipcMain. No Electron.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { EventEmitter } = require('node:events');
const run = require('../inviterun.js');

const PAGES = path.join(__dirname, '..', 'pages');
const flush = () => new Promise((r) => setImmediate(r));

class El {
  constructor(id, hidden) { this.id = id; this.hidden = hidden; this.textContent = ''; this.disabled = false; this.handlers = {}; this.focused = false; this.onclick = null; }
  addEventListener(type, fn) { (this.handlers[type] ||= []).push(fn); }
  focus() { this.focused = true; }
  get innerHTML() { return ''; }
  set innerHTML(v) { throw new Error('innerHTML must never be used for supplied values'); }
}

function makePage(view, { shown = false } = {}) {
  const html = fs.readFileSync(path.join(PAGES, 'admit.html'), 'utf8');
  const script = /<script>([\s\S]*)<\/script>/.exec(html)[1];
  const els = {};
  for (const m of html.replace(/<script>[\s\S]*<\/script>/, '').matchAll(/<(\w+)([^>]*)>/g)) {
    const id = /\sid="([^"]+)"/.exec(m[2]);
    if (id) els[id[1]] = new El(id[1], /(^|\s)hidden(\s|$|=)/.test(m[2]));
  }
  let now = 0;
  const timers = [];
  const answers = [];
  const docHandlers = {};
  let shownCb = null;
  const api = { onShown: (cb) => { shownCb = cb; }, view: async () => ({ ...view, shown }), answer: async (v) => { answers.push(v); } };
  const ctx = vm.createContext({
    document: { getElementById: (id) => els[id] || null, addEventListener: (t, fn) => { (docHandlers[t] ||= []).push(fn); } },
    window: { relateAdmit: api },
    performance: { now: () => now },
    setTimeout: (fn, ms) => { timers.push({ fn, at: now + ms }); return timers.length; },
  });
  vm.runInContext(script, ctx);
  return {
    els, answers, html,
    shown: () => shownCb(),
    async advance(ms) { now += ms; for (const t of timers.filter((x) => x.at <= now)) { timers.splice(timers.indexOf(t), 1); t.fn(); } await flush(); },
    async settle() { await flush(); await flush(); },
    key: (key) => { let stopped = false; for (const fn of docHandlers.keydown || []) fn({ key, preventDefault: () => { stopped = true; } }); return stopped; },
    click(id) { for (const fn of els[id].handlers.mousedown || []) fn(); if (els[id].onclick) els[id].onclick(); },
  };
}

const VIEW = { person: 'emma', github: 'emma-gh', copy: 'jonathan-m2', keyId: 'aaaa bbbb cccc dddd', fingerprint: 'SHA256:abc', keyTitle: 'Relate emma', terminalLine: null, terminalEncrypted: false };

test('the sheet shows the key id and the fingerprint side by side with the instruction to read it out', async () => {
  const p = makePage(VIEW);
  await p.settle();
  assert.equal(p.els.who.textContent, 'Admit emma to the team?');
  assert.equal(p.els.keyid.textContent, 'aaaa bbbb cccc dddd');
  assert.equal(p.els.fp.textContent, 'SHA256:abc');
  assert.equal(p.els.pair.hidden, false); assert.equal(p.els.fpcard.hidden, false);
  assert.match(p.els.how.textContent, /Read this fingerprint to emma by voice, video or in person/);
  assert.equal(p.els.confirm.textContent, 'They match'); assert.equal(p.els.cancel.textContent, 'They don’t match');
  assert.equal(p.els.cancel.focused, true);
  assert.equal(p.els.terminal.hidden, true);
});

test('a machine invite with no fingerprint shows the key id alone', async () => {
  const p = makePage({ ...VIEW, fingerprint: null, github: '' });
  await p.settle();
  assert.equal(p.els.fpcard.hidden, true); assert.equal(p.els.how.hidden, true);
  assert.equal(p.els.keyid.textContent, 'aaaa bbbb cccc dddd');
});

test('They match is off until a second after the sheet is shown, and a press that began before that does nothing', async () => {
  const p = makePage(VIEW);
  await p.settle();
  assert.equal(p.els.confirm.disabled, true);
  p.click('confirm');
  assert.deepEqual(p.answers, []);
  p.shown();
  await p.advance(900);
  assert.equal(p.els.confirm.disabled, true);
  p.click('confirm');
  assert.deepEqual(p.answers, []);
  await p.advance(200);
  assert.equal(p.els.confirm.disabled, false);
  p.click('confirm');
  assert.deepEqual(p.answers, [true]);
});

test('a click with no press before it (a stray click) does not answer', async () => {
  const p = makePage(VIEW, { shown: true });
  await p.settle();
  await p.advance(1100);
  p.els.confirm.onclick();   // no mousedown or key before it
  assert.deepEqual(p.answers, []);
});

test('They don\'t match and Escape both answer false; the sheet starts with them focused', async () => {
  const p = makePage(VIEW);
  await p.settle();
  p.click('cancel');
  assert.equal(p.key('Escape'), true);
  assert.equal(p.key('a'), false);
  assert.deepEqual(p.answers, [false, false]);
});

test('with no owner key in the app the sheet shows the one Terminal line, as text, and only Close', async () => {
  for (const [encrypted, word] of [[true, /passphrase/], [false, /does not hold/]]) {
    const p = makePage({ ...VIEW, terminalLine: '~/All-Nighter/join invite --name jonathan-m2', terminalEncrypted: encrypted }, { shown: true });
    await p.settle();
    await p.advance(2000);
    assert.equal(p.els.terminal.hidden, false); assert.equal(p.els.pair.hidden, true);
    assert.equal(p.els.terminalline.textContent, '~/All-Nighter/join invite --name jonathan-m2');
    assert.match(p.els.terminalwhy.textContent, word);
    assert.equal(p.els.confirm.hidden, true); assert.equal(p.els.confirm.disabled, true);
    assert.equal(p.els.cancel.textContent, 'Close');
    p.click('cancel');
    assert.deepEqual(p.answers, [false]);
  }
});

test('supplied values are set as text, never as markup', async () => {
  const evil = '<img src=x onerror=alert(1)>';
  const p = makePage({ ...VIEW, person: evil, keyId: evil, fingerprint: evil, github: evil, keyTitle: evil });
  await p.settle();
  assert.equal(p.els.keyid.textContent, evil); assert.equal(p.els.who.textContent, `Admit ${evil} to the team?`);
  assert.ok(!/innerHTML|outerHTML|insertAdjacentHTML|document\.write/.test(p.html));
  assert.match(p.html, /Content-Security-Policy" content="default-src 'none'; style-src 'self' 'unsafe-inline'; font-src 'self'; script-src 'unsafe-inline'"/);
});

test('the preload hands the page three things and no more', () => {
  const src = fs.readFileSync(path.join(__dirname, '..', 'preload-admit.js'), 'utf8');
  const exposed = [];
  const Module = require('node:module');
  const electron = { contextBridge: { exposeInMainWorld: (name, api) => exposed.push([name, Object.keys(api).sort()]) }, ipcRenderer: { on() {}, invoke: async () => null } };
  const m = new Module('x'); m.paths = [];
  const fn = new Function('require', 'module', src);
  fn((n) => (n === 'electron' ? electron : require(n)), m);
  assert.deepEqual(exposed, [['relateAdmit', ['answer', 'onShown', 'view']]]);
});

// ---- the sheet's window ---------------------------------------------------------------------------------

function fakeWindows() {
  const made = [];
  class FakeWindow extends EventEmitter {
    constructor(opts) {
      super(); this.opts = opts; this.visible = false; this.focusedNow = false; this.sent = []; this.closed = false;
      this.webContents = new EventEmitter();
      this.webContents.send = (ch) => this.sent.push(ch);
      this.webContents.setWindowOpenHandler = (fn) => { this.openHandler = fn; };
      made.push(this);
    }
    isVisible() { return this.visible; }
    isFocused() { return this.focusedNow; }
    show() { this.visible = true; this.emit('show'); }
    focus() { this.focusedNow = true; this.emit('focus'); }
    loadFile(f) { this.file = f; }
    close() { if (this.closed) return; this.closed = true; this.emit('closed'); }
  }
  return { FakeWindow, made };
}

function sheetSetup() {
  const handlers = {};
  const ipcMain = { handle: (ch, fn) => { handlers[ch] = fn; } };
  const { FakeWindow, made } = fakeWindows();
  const sheet = run.createAdmitSheet({ ipcMain, BrowserWindow: FakeWindow, getWin: () => ({ id: 'main' }), pagesDir: PAGES, preload: '/p/preload-admit.js', offscreen: false });
  const fromSheet = (w, file = 'admit.html') => ({ sender: w.webContents, senderFrame: { url: require('node:url').pathToFileURL(path.join(PAGES, file)).href } });
  return { handlers, sheet, made, fromSheet };
}

test('the sheet window is a sandboxed modal child with the admit preload, shown and focused before the clock starts', async () => {
  const { sheet, made, handlers, fromSheet } = sheetSetup();
  const answer = sheet.show(VIEW);
  const w = made[0];
  assert.equal(w.opts.modal, true); assert.deepEqual(w.opts.parent, { id: 'main' });
  assert.equal(w.opts.webPreferences.sandbox, true); assert.equal(w.opts.webPreferences.contextIsolation, true); assert.equal(w.opts.webPreferences.nodeIntegration, false);
  assert.equal(w.opts.webPreferences.preload, '/p/preload-admit.js');
  assert.ok(w.file.endsWith(path.join('pages', 'admit.html')));
  assert.equal((await handlers['relate:admit-view'](fromSheet(w))).shown, false);
  w.emit('ready-to-show');   // show() then focus(): only now is the sheet "shown"
  assert.deepEqual(w.sent, ['relate:admit-shown']);
  assert.equal((await handlers['relate:admit-view'](fromSheet(w))).shown, true);
  await handlers['relate:admit-answer'](fromSheet(w), true);
  const got = await answer;
  assert.equal(got.answer, true); assert.ok(Number.isFinite(got.shownAt) && got.answeredAt >= got.shownAt);
});

test('only the sheet itself can read the view or answer; navigation and new windows are refused; Escape and closing mean no', async () => {
  const { sheet, made, handlers, fromSheet } = sheetSetup();
  const answer = sheet.show(VIEW);
  const w = made[0];
  const other = { sender: new EventEmitter(), senderFrame: { url: 'http://localhost:1/' } };
  assert.equal(await handlers['relate:admit-view'](other), null);
  assert.equal(await handlers['relate:admit-view'](fromSheet(w, 'confirm.html')), null);
  await handlers['relate:admit-answer'](other, true);
  await handlers['relate:admit-answer'](fromSheet(w, 'join.html'), true);
  assert.equal(w.closed, false);
  let stopped = 0;
  w.webContents.emit('will-navigate', { preventDefault: () => { stopped += 1; } });
  w.webContents.emit('will-redirect', { preventDefault: () => { stopped += 1; } });
  assert.equal(stopped, 2);
  assert.deepEqual(w.openHandler(), { action: 'deny' });
  let prevented = false;
  w.webContents.emit('before-input-event', { preventDefault: () => { prevented = true; } }, { type: 'keyDown', key: 'Escape' });
  assert.equal(prevented, true);
  assert.equal((await answer).answer, false);
  assert.equal(w.closed, true);
  assert.equal(sheet.isOpen(), false);
});

test('closing the sheet from outside answers no, and a second sheet cannot open over the first', async () => {
  const { sheet, made } = sheetSetup();
  const first = sheet.show(VIEW);
  const second = await sheet.show(VIEW);
  assert.equal(second.answer, false); assert.equal(made.length, 1);
  sheet.close();
  assert.equal((await first).answer, false);
  assert.equal(sheet.isOpen(), false);
});

test('the lines the invite said before the request (the collaborator check could not be made) show above the two checks', async () => {
  const note = 'Could not check that emma-gh is on jonathan/birds. Carrying on.';
  const p = makePage({ ...VIEW, notes: [note] });
  await p.settle();
  assert.equal(p.els.notes.hidden, false);
  assert.equal(p.els.notes.textContent, note);
  assert.ok(p.html.indexOf('id="notes"') < p.html.indexOf('id="pair"'));
  const none = makePage({ ...VIEW, notes: [] });
  await none.settle();
  assert.equal(none.els.notes.hidden, true);
});
