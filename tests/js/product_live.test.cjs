// The live frame (src/gatekeeper/app/product-live.js and its seam in screen-product-drawn.js) run in node against a small made-up DOM,
// a made-up App, a made-up xterm Terminal and a made-up WebSocket: the iframe's attributes and scaling, the terminal's prompt and
// keys, each state's line and buttons, the part overlay, the heartbeat and leaving. The real product kit draws the frame.
const test = require('node:test');
const assert = require('node:assert');
const path = require('node:path');


const created = [];
class El {
  constructor(tag) {
    this.tagName = String(tag).toUpperCase(); this.children = []; this.parentNode = null; this.style = {}; this.attrs = {}; this.listeners = {};
    this._cls = ''; this._text = ''; this.clientWidth = 0; this.clientHeight = 0; this.value = ''; created.push(this.tagName);
    const self = this;
    this.classList = { add(c) { if (!self.className.split(' ').includes(c)) self.className = (self.className + ' ' + c).trim(); }, contains(c) { return self.className.split(' ').includes(c); } };
  }
  get className() { return this._cls; }
  set className(v) { this._cls = String(v); }
  get textContent() { return this._text + this.children.map((c) => c.textContent).join(''); }
  set textContent(v) { this.children = []; this._text = String(v); }
  set innerHTML(v) { throw new Error('innerHTML was used'); }
  get innerHTML() { throw new Error('innerHTML was read'); }
  get firstChild() { return this.children[0] || null; }
  get lastChild() { return this.children[this.children.length - 1] || null; }
  get previousSibling() { if (!this.parentNode) return null; const i = this.parentNode.children.indexOf(this); return i > 0 ? this.parentNode.children[i - 1] : null; }
  get offsetWidth() { return 0; } get offsetHeight() { return 0; }
  appendChild(c) { if (c.parentNode) c.parentNode.removeChild(c); c.parentNode = this; this.children.push(c); return c; }
  insertBefore(c, ref) { if (c.parentNode) c.parentNode.removeChild(c); c.parentNode = this; const i = this.children.indexOf(ref); this.children.splice(i < 0 ? this.children.length : i, 0, c); return c; }
  removeChild(c) { const i = this.children.indexOf(c); if (i >= 0) this.children.splice(i, 1); c.parentNode = null; return c; }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === 'class') this._cls = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); }
  removeEventListener() {}
  getBoundingClientRect() { return { left: 0, top: 0, width: 0, height: 0 }; }
  contains(n) { for (let x = n; x; x = x.parentNode) if (x === this) return true; return false; }
  focus() {}
  click() { press(this, 'click'); }
  all(test, out) { out = out || []; this.children.forEach((c) => { if (test(c)) out.push(c); c.all(test, out); }); return out; }
  querySelectorAll(sel) {
    const m = /^\.([\w-]+)$/.exec(sel), a = /^\[([\w-]+)\]$/.exec(sel);
    assert.ok(m || a, 'only .class and [attr] selectors in the fake');
    return this.all((e) => (m ? e.classList.contains(m[1]) : e.getAttribute(a[1]) != null));
  }
}
class Text extends El { constructor(t) { super('#text'); this._text = String(t); } }
function press(target, type, ev) {   // a press goes up through the parents' listeners, as in a browser
  const e = Object.assign({ type, target, preventDefault() {} }, ev || {});
  for (let n = target; n; n = n.parentNode) (n.listeners[type] || []).forEach((f) => f(e));
}


const EVIL = '<img src=x onerror=alert(1)>';

// ---- the made-up page ----
const docL = {}, winL = {};
global.window = global;
global.document = { createElement: (t) => new El(t), createElementNS: (ns, t) => new El(t), createTextNode: (t) => new Text(t), activeElement: null,
  addEventListener(t, f) { (docL[t] = docL[t] || []).push(f); } };
global.addEventListener = (t, f) => { (winL[t] = winL[t] || []).push(f); };
global.location = { host: 'localhost:8770', hash: '#/product' };
let timers = [];
global.setTimeout = (f, ms) => { timers.push({ f, ms, done: false }); return timers.length; };
global.clearTimeout = (id) => { if (timers[id - 1]) timers[id - 1].done = true; };
function fire(ms) { timers.filter((t) => !t.done && t.ms === ms).forEach((t) => { t.done = true; t.f(); }); }
const fetches = [];
global.fetch = (u, o) => { fetches.push({ u, o }); return Promise.resolve({}); };

class FakeTerm {
  constructor(opts) { this.opts = opts; this.options = { disableStdin: opts.disableStdin }; this.writes = []; this.resized = []; this.disposed = false; this.focused = 0; FakeTerm.all.push(this); }
  open(host) { this.host = host; host.appendChild(new El('div')); }
  write(s) { this.writes.push(s); }
  reset() { this.writes.push('<reset>'); }
  resize(c, r) { this.resized.push([c, r]); }
  focus() { this.focused++; }
  dispose() { this.disposed = true; }
  onData(f) { this.dataF = f; }
  text() { return this.writes.join(''); }
}
FakeTerm.all = [];
global.Terminal = FakeTerm;
class FakeSocket {
  constructor(u, protos) { this.url = u; this.protocols = protos; this.readyState = 0; this.sent = []; this.closed = false; FakeSocket.all.push(this); }
  send(s) { this.sent.push(JSON.parse(s)); }
  close() { this.closed = true; this.readyState = 3; }
  open() { this.readyState = 1; this.onopen && this.onopen(); }
  say(o) { this.onmessage && this.onmessage({ data: JSON.stringify(o) }); }
}
FakeSocket.all = [];
global.WebSocket = FakeSocket;

const goes = [], posts = [], gets = [];
let drawing = null, liveAns = null, postReplies = {}, switches = {};
global.App = {
  util: { endedFor: () => false, helperLetter: (h) => String(h.name || '?').charAt(0).toUpperCase(), first: (s) => String(s).charAt(0).toUpperCase(),
    personName: (s) => String(s).charAt(0).toUpperCase() + String(s).slice(1), clockTime: () => '11:02', versionNumber: () => 2 },
  go: (h) => { goes.push(h); }, redraw: () => {},
  switchOn: (n) => switches[n] === true,
  get: (p) => { gets.push(p); const a = p.indexOf('/api/product/live') === 0 ? liveAns : drawing; return Promise.resolve(JSON.parse(JSON.stringify(a))); },
  post: (p, b) => { posts.push({ path: p, body: b }); return Promise.resolve(postReplies[p] || { status: 200, body: {} }); }
};
global.App.pins = { layer: () => ({ update() {}, destroy() {} }), upload: () => Promise.resolve({}), imageFrom: () => null, url: () => '' };   // pins is on in the shipped file: "Use a picture" shows
delete require.cache[require.resolve('../../src/gatekeeper/app/product-kit.js')];
require('../../src/gatekeeper/app/product-kit.js');
require('../../src/gatekeeper/app/screen-product-drawn.js');
require('../../src/gatekeeper/app/product-live.js');
const drawn = global.App.productDrawn, live = global.App.productLive;
const EX = path.join(__dirname, '../../src/gatekeeper/app/product-examples');
const clipboard = () => JSON.parse(require('node:fs').readFileSync(path.join(EX, 'clipboard.json'), 'utf8'));

const TITLES = { 'keyboard-row': 'Keyboard row', pins: 'Pins', history: 'History' };
function ctxOf(params) {
  return { route: 'product', params: params || [], versions: [], helpers: { helpers: [
      { id: 'h1', name: 'emma-claude-2', works: [{ at: '2026-12-10T11:03:00Z', choices: [{ id: 'pins' }, { id: 'history' }, { id: 'keyboard-row' }] }] }] },
    ver: { id: 'v2', idea: 'Clipboard', product: 'Everything you copied is one tap away.', signer: 'jonathan', at: '2026-12-10T11:02:00Z', replaces: [],
      part_notes: [], drop_reasons: [] },
    graph: { version: 'v2', items: Object.keys(TITLES).map((id) => ({ id, kind: 'Choice', name: TITLES[id] })), links: [], parts: { 'keyboard-row': 'new', pins: 'kept', history: 'kept' } } };
}
const PARTS = Object.keys(TITLES).map((id) => ({ id, title: TITLES[id], state: 'live' }));
function drawnAnswer(over) {
  return Object.assign({ version: 'v2', shows: 'drawn', shows_line: 'Drawn from the plan', from_version: null, frame: 'phone', frames: ['phone', 'browser', 'terminal'],
    tree: clipboard(), picture: null, regions: [], parts: PARTS.map((p) => Object.assign({}, p)), sketch: { state: 'done' }, can_record: true, can_record_why: '' }, over || {});
}
function liveAnswer(over) {   // a running website in a browser frame
  return Object.assign({ found: { kind: 'website', how: 'command', source: 'package.json "dev"', name: 'clipboard', frame: 'browser', native_bridge: false, missing: '' },
    frame: 'browser', size: { w: 1280, h: 800 }, running: true, starting: false, url: 'http://127.0.0.1:41234/', error: '', elsewhere: false, needs_click: true,
    shows: 'live-website', shows_line: 'Live: website', token: 'tok', picture: null, capture: null, regions: [], not_placed: [], measure: 'none' }, over || {});
}
function cliAnswer(over) {
  return liveAnswer(Object.assign({ found: { kind: 'cli', how: 'tool', source: 'pyproject [project.scripts] clip', name: 'clip', frame: 'terminal', native_bridge: false, missing: '' },
    frame: 'terminal', size: { w: 840, h: 520 }, running: false, url: null, shows: 'drawn', shows_line: '', capture: null }, over || {}));
}
const tick = () => new Promise((r) => setImmediate(r));
async function show(ans, opts) {   // draws, lets the answers arrive, draws again (the frame draws once a second)
  opts = opts || {};
  liveAns = ans;
  drawing = opts.drawing || drawnAnswer();
  const el = opts.el || new El('div');
  const ctx = ctxOf(opts.params);
  assert.strictEqual(drawn.draw(el, ctx), true);
  await tick(); await tick();
  drawn.draw(el, ctx);
  return { el, ctx, again: () => { drawn.draw(el, ctx); return el; } };
}
const byClass = (root, c) => root.all((e) => e.classList.contains(c));
const first = (root, c) => byClass(root, c)[0];
const buttons = (root) => root.all((e) => e.tagName === 'BUTTON').map((b) => b.textContent);
const button = (root, label) => root.all((e) => e.tagName === 'BUTTON' && e.textContent === label)[0];
function reset() {
  live.leave();
  goes.length = 0; posts.length = 0; gets.length = 0; fetches.length = 0; FakeTerm.all.length = 0; FakeSocket.all.length = 0; timers = [];
  postReplies = {}; switches = { pins: true, product_drawn: true, product_live: true }; document.activeElement = null; location.hash = '#/product';
}
const liveGets = () => gets.filter((g) => g.indexOf('/api/product/live') === 0);

test('with the switch off nothing of the live frame is drawn and /api/product/live is never asked', async () => {
  reset(); switches = { pins: true, product_drawn: true, product_live: false };
  const s = await show(liveAnswer());
  assert.deepStrictEqual(liveGets(), []);
  assert.strictEqual(byClass(s.el, 'pl-live').length, 0);
  assert.strictEqual(s.el.all((e) => e.tagName === 'IFRAME').length, 0);
  assert.strictEqual(first(s.el, 'pd-shows-t').textContent, 'Drawn from the plan');
  assert.ok(buttons(s.el).includes('Use a picture') && s.el.all((e) => e.tagName === 'SELECT').length === 1, 'the drawing foot is as slice 1 had it');
  assert.deepStrictEqual(timers.filter((t) => t.ms === 60000), []);
  switches = { pins: true, product_drawn: false, product_live: true };
  const s2 = await show(liveAnswer());
  assert.deepStrictEqual(liveGets(), [], 'with product_drawn off the live frame changes nothing either');
  assert.strictEqual(s2.el.all((e) => e.tagName === 'IFRAME').length, 0);
});

test('a running website: the drawn frame with an empty screen holds a sandboxed iframe at the page size, scaled to the screen', async () => {
  reset();
  const s = await show(liveAnswer({ frame: 'phone', size: { w: 393, h: 852 } }));
  assert.deepStrictEqual(liveGets()[0], '/api/product/live?version=v2');
  assert.strictEqual(byClass(s.el, 'pk-root').length, 1);
  assert.ok(first(s.el, 'pk-root').className.includes('pk-f-phone'));
  assert.strictEqual(byClass(s.el, 'pk-region').length, 0, 'the screen is empty: nothing of the drawing');
  const ifr = s.el.all((e) => e.tagName === 'IFRAME');
  assert.strictEqual(ifr.length, 1);
  assert.strictEqual(ifr[0].getAttribute('src'), 'http://127.0.0.1:41234/');
  assert.strictEqual(ifr[0].getAttribute('sandbox'), 'allow-scripts allow-forms allow-same-origin');
  assert.strictEqual(ifr[0].getAttribute('referrerpolicy'), 'no-referrer');
  Object.keys(ifr[0].attrs).forEach((k) => assert.ok(!/allow$|allow-top|popups/.test(k) && !/top-navigation|popups/.test(ifr[0].attrs[k]), 'no top navigation, no popups: ' + k));
  const page = first(s.el, 'pl-page');
  assert.strictEqual(page.style.width, '393px');
  assert.strictEqual(page.style.height, '852px');
  assert.ok(first(s.el, 'pk-screen').all((e) => e === page).length === 1, 'the page sits in the frame screen');
  // scaled to fill the screen: the screen's size is 402 x 874 here
  const screen = first(s.el, 'pk-screen');
  screen.clientWidth = 402; screen.clientHeight = 874;
  s.again();
  // the page gets the area a phone browser gives it: below the 54px status bar, above the home indicator (21px), letterboxed in it
  const ah = 874 - 54 - 21, sc = Math.round(Math.min(402 / 393, ah / 852) * 10000) / 10000;
  assert.strictEqual(page.style.transform, 'scale(' + sc + ')');
  assert.strictEqual(page.style.top, Math.round(54 + (ah - 852 * sc) / 2) + 'px');
  assert.ok(parseInt(page.style.top, 10) >= 54, 'the page starts under the status bar, clear of the camera island');
  assert.ok(parseInt(page.style.top, 10) + 852 * sc <= 874 - 21 + 1, 'and ends above the home indicator');
  assert.strictEqual(first(s.el, 'pd-shows-t').textContent, 'Live: website');
  assert.deepStrictEqual(buttons(s.el), ['Show the drawing', 'Show parts', 'Stop']);
  assert.strictEqual(s.el.all((e) => e.tagName === 'SELECT').length, 0, 'the live frame has no frame menu');
});

test('a wide page in a browser frame is letterboxed: scaled by the tighter side and centred', async () => {
  reset();
  const s = await show(liveAnswer({ frame: 'browser', size: { w: 1280, h: 800 } }));
  assert.ok(first(s.el, 'pk-root').className.includes('pk-f-browser'));
  const screen = first(s.el, 'pk-screen');
  screen.clientWidth = 600; screen.clientHeight = 600;
  s.again();
  const page = first(s.el, 'pl-page');
  assert.strictEqual(page.style.transform, 'scale(0.4688)');
  assert.strictEqual(page.style.left, '0px');
  assert.strictEqual(page.style.top, Math.round((600 - 800 * 0.46875) / 2) + 'px');
});

test('the line, the phone and desktop kinds and the native bridge line come from the answer', async () => {
  reset();
  let s = await show(liveAnswer({ found: Object.assign(liveAnswer().found, { kind: 'phone-web' }), frame: 'phone', shows: 'live-phone-web', shows_line: "Live: phone app's web build" }));
  assert.strictEqual(first(s.el, 'pd-shows-t').textContent, "Live: phone app's web build");
  reset();
  s = await show(liveAnswer({ found: Object.assign(liveAnswer().found, { kind: 'desktop-web', native_bridge: true }), frame: 'desktop', shows: 'live-desktop-web', shows_line: '' }));
  assert.strictEqual(first(s.el, 'pd-shows-t').textContent, "Live (web build): features that need the desktop app won't respond here");
});

test('a command-line tool before Run: the last capture in a read-only terminal and a Run button; Run opens the socket with exactly the two protocols', async () => {
  reset();
  const s = await show(cliAnswer({ capture: { at: '2026-12-10T10:00:00Z', line: '--help', output: 'usage: clip [options]\nhello' } }));
  assert.ok(first(s.el, 'pk-root').className.includes('pk-f-terminal'));
  assert.strictEqual(FakeTerm.all.length, 1);
  const term = FakeTerm.all[0];
  assert.strictEqual(term.text(), '<reset>usage: clip [options]\nhello');
  assert.strictEqual(term.options.disableStdin, true, 'read only');
  assert.strictEqual(term.opts.theme.background, '#0e1013');
  assert.match(term.opts.fontFamily, /monospace|Menlo/);
  assert.strictEqual(first(s.el, 'pd-shows-t').textContent, "Picture from 11:02, the product isn't running");
  assert.deepStrictEqual(buttons(s.el), ['Run', 'Use a picture']);
  assert.strictEqual(FakeSocket.all.length, 0, 'nothing starts without a click');
  button(s.el, 'Run').click();
  s.again();
  assert.strictEqual(FakeSocket.all.length, 1);
  const ws = FakeSocket.all[0];
  assert.strictEqual(ws.url, 'ws://localhost:8770/api/product/live/term');
  assert.deepStrictEqual(ws.protocols, ['an-live', 'an-token.tok']);
  assert.strictEqual(term.options.disableStdin, false);
});

test('the terminal: ready writes the prompt; a typed line is edited here and sent on Enter; out is written as is; exit writes the prompt again', async () => {
  reset();
  const s = await show(cliAnswer());
  assert.strictEqual(FakeSocket.all.length, 0);
  assert.deepStrictEqual(buttons(s.el), ['Run', 'Use a picture']);
  assert.strictEqual(first(s.el, 'pd-shows-t').textContent, 'Drawn from the plan', 'no capture: the drawing, as slice 1');
  assert.ok(byClass(s.el, 'pk-region').length > 0, 'the drawing is drawn');
  button(s.el, 'Run').click();
  s.again();
  const ws = FakeSocket.all[0], term = FakeTerm.all[0];
  const term0 = first(s.el, 'pl-term');
  term0.clientWidth = 800; term0.clientHeight = 230;
  ws.open();
  assert.deepStrictEqual(ws.sent[0], { t: 'size', cols: 90, rows: 10 }, 'the size from the screen and the cell');
  ws.say({ t: 'ready', prompt: '$ clip ' });
  assert.strictEqual(term.writes[term.writes.length - 1], '$ clip ');
  const data = term.dataF;
  data('--name "a b"');
  assert.strictEqual(term.text().endsWith('$ clip --name "a b"'), true);
  data('\x7f');
  data('"');
  data('\r');
  assert.deepStrictEqual(ws.sent[ws.sent.length - 1], { t: 'run', line: '--name "a b"' });
  ws.say({ t: 'out', d: 'hi \x1b[32mgreen\x1b[0m\r\n' });
  assert.ok(term.writes.includes('hi \x1b[32mgreen\x1b[0m\r\n'), 'out is written as it is, colour codes kept');
  data('x');
  assert.deepStrictEqual(ws.sent[ws.sent.length - 1], { t: 'in', d: 'x' }, 'while it runs a key goes raw');
  data('\x03');
  assert.deepStrictEqual(ws.sent[ws.sent.length - 1], { t: 'in', d: '\x03' }, 'Ctrl-C too');
  ws.say({ t: 'exit', code: 0 });
  assert.strictEqual(term.writes[term.writes.length - 1], '$ clip ', 'the prompt again');
  data('abc'); data('\x03');
  assert.ok(!ws.sent.some((m) => m.t === 'in' && m.d === 'abc'), 'at the prompt keys are not sent raw');
  assert.strictEqual(term.writes[term.writes.length - 1], '$ clip ', 'Ctrl-C at the prompt clears the line');
  data('\r');
  assert.deepStrictEqual(ws.sent[ws.sent.length - 1], { t: 'run', line: '' }, 'an empty line is sent too');
});

test('a bad line shows an error line in the dim colour and the prompt returns; bye ends the terminal and the Run button returns', async () => {
  reset();
  const s = await show(cliAnswer());
  button(s.el, 'Run').click(); s.again();
  const ws = FakeSocket.all[0], term = FakeTerm.all[0];
  ws.open(); ws.say({ t: 'ready', prompt: '$ clip ' });
  term.dataF('"x'); term.dataF('\r');
  ws.say({ t: 'error', line: 'the line has a quote that is not closed' });
  const dim = term.writes.find((w) => w.includes('the line has a quote'));
  assert.ok(dim.startsWith('\x1b[38;2;142;147;160m'), 'the dim colour');
  assert.strictEqual(term.writes[term.writes.length - 1], '$ clip ');
  s.again();
  assert.deepStrictEqual(buttons(s.el).slice(0, 2), ['Show the drawing', 'Stop']);
  ws.say({ t: 'bye', why: 'idle' });
  assert.strictEqual(ws.closed, true);
  s.again();
  assert.ok(buttons(s.el).includes('Run'), 'Run again');
  assert.strictEqual(term.options.disableStdin, true);
});

test('a tool that is missing shows the reason after the usual words and has no Run button', async () => {
  reset();
  const f = Object.assign({}, cliAnswer().found, { missing: "its dependencies aren't installed in the project folder" });
  const s = await show(cliAnswer({ found: f }));
  const line = byClass(s.el, 'pd-shows-t').map((e) => e.textContent).join('');
  assert.strictEqual(line, "Drawn from the plan · its dependencies aren't installed in the project folder");
  assert.ok(!buttons(s.el).includes('Run'));
  assert.ok(first(s.el, 'pl-why'));
});

test('another All-Nighter already runs a product: the reason shows under the frame and Run stays, pressing it asks again', async () => {
  reset();
  const s = await show(liveAnswer({ running: false, url: null, elsewhere: true, needs_click: false, shows: 'drawn', shows_line: '' }));
  await tick();
  const line = byClass(s.el, 'pd-shows-t').map((e) => e.textContent).join('');
  assert.ok(line.endsWith(' · another All-Nighter on this laptop is running a product; stop it there first'), line);
  assert.ok(first(s.el, 'pl-why'));
  assert.deepStrictEqual(posts.filter((p) => p.path === '/api/product/live/run'), [], 'not asked on its own');
  button(s.el, 'Run').click();
  button(s.el, 'Run').click();
  assert.strictEqual(posts.filter((p) => p.path === '/api/product/live/run').length, 2, 'each press asks again');
});

test('a website that needs a click: the drawing with a Run button; Run posts /api/product/live/run', async () => {
  reset();
  const s = await show(liveAnswer({ running: false, url: null, shows: 'drawn', shows_line: '' }));
  assert.strictEqual(s.el.all((e) => e.tagName === 'IFRAME').length, 0);
  assert.ok(byClass(s.el, 'pk-region').length > 0, 'the drawing');
  assert.strictEqual(first(s.el, 'pd-shows-t').textContent, 'Drawn from the plan');
  assert.deepStrictEqual(posts, [], 'never started without a click');
  button(s.el, 'Run').click();
  assert.deepStrictEqual(posts, [{ path: '/api/product/live/run', body: {} }]);
});

test('a static build starts when the screen opens (one POST) and shows the drawing until running and url arrive', async () => {
  reset();
  const a = liveAnswer({ running: false, url: null, needs_click: false, shows: 'drawn', shows_line: '' });
  const s = await show(a);
  await tick();
  assert.deepStrictEqual(posts.filter((p) => p.path === '/api/product/live/run'), [{ path: '/api/product/live/run', body: {} }]);
  assert.ok(byClass(s.el, 'pk-region').length > 0, 'the drawing meanwhile');
  fire(15000); await tick();
  assert.strictEqual(posts.filter((p) => p.path === '/api/product/live/run').length, 1, 'once');
  liveAns = liveAnswer({ needs_click: false });
  fire(15000); fire(3000); await tick(); await tick();
  s.again();
  assert.strictEqual(s.el.all((e) => e.tagName === 'IFRAME').length, 1);
});

test('the last picture when the product is not running: its time in the line, the boxes over it, the parts not placed beside it', async () => {
  reset();
  const regions = [{ part: 'pins', x: 0.1, y: 0.2, w: 0.3, h: 0.2, by: 'step' }, { part: 'history', x: 0.5, y: 0.5, w: 0.2, h: 0.2, by: 'assistant' }];
  const s = await show(liveAnswer({ running: false, url: null, shows: 'picture', picture: { url: '/api/product/live/picture.png', at: '2026-12-10T10:30:00Z', width: 1280, height: 800 },
    regions, not_placed: ['keyboard-row'] }));
  const img = s.el.all((e) => e.tagName === 'IMG')[0];
  assert.match(img.getAttribute('src'), /^\/api\/product\/live\/picture\.png/);
  assert.strictEqual(first(s.el, 'pd-shows-t').textContent, "Picture from 11:02, the product isn't running");
  const boxes = byClass(s.el, 'pd-box');
  assert.deepStrictEqual(boxes.map((b) => b.getAttribute('data-part')).sort(), ['history', 'pins']);
  assert.strictEqual(boxes.find((b) => b.getAttribute('data-part') === 'pins').style.left, '10%');
  const by = boxes.find((b) => b.getAttribute('data-part') === 'history');
  assert.match(byClass(by, 'pd-btag')[0].textContent, /placed by the assistant/);
  assert.ok(!boxes.find((b) => b.getAttribute('data-part') === 'pins').all((e) => /placed by the assistant/.test(e.textContent)).length, 'a step-placed box has no such mark');
  assert.deepStrictEqual(byClass(first(s.el, 'pd-np'), 'pd-npi').map((e) => e.textContent), ['Keyboard row']);
  assert.ok(buttons(s.el).includes('Run'));
});

test('a teammate picture keeps its place when the live page is not running', async () => {
  reset();
  const s = await show(liveAnswer({ running: false, url: null, shows: 'picture', picture: { url: '/api/product/live/picture.png', at: '2026-12-10T10:30:00Z', width: 1, height: 1 } }),
    { drawing: drawnAnswer({ shows: 'picture', tree: null, picture: { hash: 'b'.repeat(64), ext: 'png', url: '/x.png', width: 800, height: 600, at: '2026-12-10T11:40:00Z' }, regions: [] }) });
  assert.strictEqual(byClass(s.el, 'pl-live').length, 0);
  assert.match(first(s.el, 'pd-shows-t').textContent, /^Picture from \d\d:\d\d$/);
});

test('the overlay over a live page: boxes with the assistant mark; it hides when the person clicks into the page; Show parts measures and brings it back', async () => {
  reset();
  const regions = [{ part: 'pins', x: 0.1, y: 0.2, w: 0.3, h: 0.2, by: 'step' }, { part: 'history', x: 0.5, y: 0.5, w: 0.2, h: 0.2, by: 'assistant' }];
  const s = await show(liveAnswer({ regions, not_placed: ['keyboard-row'] }));
  assert.strictEqual(byClass(s.el, 'pd-box').length, 2);
  assert.match(byClass(byClass(s.el, 'pd-box').find((b) => b.getAttribute('data-part') === 'history'), 'pd-btag')[0].textContent, /^History · placed by the assistant$/);
  assert.ok(byClass(first(s.el, 'pd-np'), 'pd-npi').length === 1);
  // a click into the page: the window blurs and the iframe is the active element
  document.activeElement = s.el.all((e) => e.tagName === 'IFRAME')[0];
  winL.blur.forEach((f) => f());
  s.again();
  assert.strictEqual(byClass(s.el, 'pd-box').length, 0, 'the overlay is hidden');
  // selecting a part in the list shows its box alone
  const s2 = await show(liveAnswer({ regions }), { params: ['pins'], el: s.el });
  s2.again();
  assert.deepStrictEqual(byClass(s.el, 'pd-box').map((b) => b.getAttribute('data-part')), ['pins']);
  assert.ok(byClass(s.el, 'pd-box-on').length === 1);
  // Show parts: POST measure, then back once the measure is done
  button(s2.el, 'Show parts').click();
  assert.deepStrictEqual(posts[posts.length - 1], { path: '/api/product/live/measure', body: { version: 'v2' } });
  await tick();
  liveAns = liveAnswer({ regions, measure: 'measuring' });
  fire(3000); await tick(); await tick(); s2.again();
  assert.deepStrictEqual(byClass(s.el, 'pd-box').map((b) => b.getAttribute('data-part')), ['pins'], 'still hidden while it measures');
  liveAns = liveAnswer({ regions, measure: 'done' });
  fire(3000); await tick(); await tick(); s2.again();
  assert.strictEqual(byClass(s.el, 'pd-box').length, 2, 'the overlay is back');
});

test('the toggle shows the drawing and brings the live page back', async () => {
  reset();
  const s = await show(liveAnswer());
  button(s.el, 'Show the drawing').click();
  s.again();
  assert.strictEqual(s.el.all((e) => e.tagName === 'IFRAME').length, 0);
  assert.ok(byClass(s.el, 'pk-region').length > 0, 'the drawing');
  assert.strictEqual(first(s.el, 'pd-shows-t').textContent, 'Drawn from the plan');
  assert.ok(buttons(s.el).includes('Show it live') && buttons(s.el).includes('Stop'));
  button(s.el, 'Show it live').click();
  s.again();
  assert.strictEqual(s.el.all((e) => e.tagName === 'IFRAME').length, 1);
  assert.strictEqual(first(s.el, 'pd-shows-t').textContent, 'Live: website');
});

test('Stop posts stop; the heartbeat posts touch every 60 seconds while a live page shows; polling is 3 s while running and 15 s otherwise', async () => {
  reset();
  const s = await show(liveAnswer());
  assert.ok(timers.some((t) => !t.done && t.ms === 60000), 'a heartbeat is set');
  assert.ok(timers.some((t) => !t.done && t.ms === 3000), 'the answer is read every 3 s while running');
  fire(60000);
  assert.deepStrictEqual(posts.filter((p) => p.path === '/api/product/live/touch'), [{ path: '/api/product/live/touch', body: {} }]);
  assert.ok(timers.some((t) => !t.done && t.ms === 60000), 'and again');
  button(s.el, 'Stop').click();
  assert.deepStrictEqual(posts[posts.length - 1], { path: '/api/product/live/stop', body: {} });
  reset();
  await show(liveAnswer({ running: false, url: null, needs_click: true }));
  assert.ok(timers.some((t) => !t.done && t.ms === 15000) && !timers.some((t) => !t.done && t.ms === 3000), 'idle: every 15 s');
  assert.ok(!timers.some((t) => !t.done && t.ms === 60000), 'no heartbeat for a page that does not run');
});

test('leaving the screen closes the terminal socket and posts stop with keepalive; the page closing does the same', async () => {
  reset();
  const s = await show(cliAnswer());
  button(s.el, 'Run').click(); s.again();
  const ws = FakeSocket.all[0];
  ws.open(); ws.say({ t: 'ready', prompt: '$ clip ' });
  location.hash = '#/helpers';
  winL.hashchange.forEach((f) => f());
  assert.strictEqual(ws.closed, true);
  assert.strictEqual(FakeTerm.all[0].disposed, true);
  assert.strictEqual(fetches.length, 1);
  assert.strictEqual(fetches[0].u, '/api/product/live/stop');
  assert.strictEqual(fetches[0].o.method, 'POST');
  assert.strictEqual(fetches[0].o.keepalive, true);
  reset();
  await show(liveAnswer());
  winL.pagehide.forEach((f) => f());
  assert.strictEqual(fetches.length, 1);
  assert.strictEqual(fetches[0].u, '/api/product/live/stop');
  reset();
  await show(liveAnswer());
  location.hash = '#/product/pins';
  winL.hashchange.forEach((f) => f());
  assert.strictEqual(fetches.length, 0, 'selecting a part stays on the screen');
});

test('texts from the server stay text: a hostile reason, tool name and part title are never made into markup', async () => {
  reset();
  const f = Object.assign({}, cliAnswer().found, { missing: EVIL, name: EVIL });
  const s = await show(cliAnswer({ found: f, error: EVIL }));
  assert.ok(s.el.textContent.includes(EVIL));
  assert.ok(!s.el.all((e) => e.tagName === 'IMG' || e.tagName === 'SCRIPT').length);
});

test('the foot: the line stays on one row, the buttons come after it, slice 1\'s note keeps its own row', async () => {
  reset();
  const s = await show(liveAnswer({ frame: 'phone', size: { w: 393, h: 852 } }));
  const foot = first(s.el, 'pd-foot');
  assert.ok(foot.className.split(' ').includes('pl-foot'));
  const shows = first(s.el, 'pd-shows'), acts = first(s.el, 'pd-acts');
  assert.ok(shows.className.split(' ').includes('pl-line') && acts.className.split(' ').includes('pl-acts'));
  assert.deepStrictEqual(foot.children.slice(0, 2), [shows, acts], 'the line first, then the buttons');
  const css = require('node:fs').readFileSync(path.join(__dirname, '../../src/gatekeeper/app/product-live.css'), 'utf8');
  assert.match(css, /\.pl-foot>\.pl-line\{[^}]*white-space:nowrap/);
  assert.match(css, /\.pl-foot\{[^}]*flex-wrap:wrap/);
  assert.match(css, /\.pl-foot>\.pl-acts\{[^}]*min-width:262px/);
  assert.match(css, /\.pl-foot \.pd-why-not\{[^}]*flex:1 0 100%/);
});
