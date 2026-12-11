// The product drawn screen (src/gatekeeper/app/screen-product-drawn.js) run in node against a small made-up DOM and a made-up App:
// both halves draw from a fed answer of GET /api/product/drawing, selecting links the halves, the plan change shows in both, a picture
// draws its boxes, and every text from the server stays text. The real product kit draws the right half.
const test = require('node:test');
const assert = require('node:assert');
const path = require('node:path');

const EVIL = '<img src=x onerror=alert(1)>';
const created = [];   // every tag made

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

// ---- the made-up page ----
const docL = {};
global.window = global;
global.document = { createElement: (t) => new El(t), createElementNS: (ns, t) => new El(t), createTextNode: (t) => new Text(t),
  addEventListener(t, f) { (docL[t] = docL[t] || []).push(f); } };
const timers = [];
global.setTimeout = (f, ms) => { timers.push({ f, ms }); return timers.length; };
global.clearTimeout = () => {};
const goes = [], posts = [], gets = [];
let switchesOn = { pins: true };   // the switches the made-up page says are on
let answer = null, getFails = false, postReplies = {};
global.App = {
  util: { endedFor: () => false, helperLetter: (h) => String(h.name || '?').charAt(0).toUpperCase(), first: (s) => String(s).charAt(0).toUpperCase(),
    personName: (s) => String(s).charAt(0).toUpperCase() + String(s).slice(1), clockTime: () => '11:02', versionNumber: () => 2 },
  switchOn: (n) => switchesOn[n] === true,
  go: (h) => { goes.push(h); }, redraw: () => {},
  get: (p) => { gets.push(p); return getFails ? Promise.reject(new Error('down')) : Promise.resolve(JSON.parse(JSON.stringify(answer))); },
  post: (p, b) => { posts.push({ path: p, body: b }); const r = postReplies[p]; return Promise.resolve(r || { status: 200, body: { drawing: 'd1' } }); }
};
const layers = [], uploads = [];
const pins = { layer: (el, o) => { const l = { el, o, destroyed: false, update() {}, destroy() { l.destroyed = true; } }; layers.push(l); return l; },
  upload: () => { uploads.push(1); return Promise.resolve({ hash: 'a'.repeat(64), ext: 'png', width: 800, height: 600 }); },
  imageFrom: (e) => e.blob || null, url: () => '' };
global.App.pins = pins;
delete require.cache[require.resolve('../../src/gatekeeper/app/product-kit.js')];
require('../../src/gatekeeper/app/product-kit.js');
assert.ok(global.App.productKit, 'the kit registered itself');
require('../../src/gatekeeper/app/screen-product-drawn.js');
const drawn = global.App.productDrawn;
const EX = path.join(__dirname, '../../src/gatekeeper/app/product-examples');
const clipboard = () => JSON.parse(require('node:fs').readFileSync(path.join(EX, 'clipboard.json'), 'utf8'));

const TITLES = { 'keyboard-row': 'Keyboard row', pins: 'Pins', 'laptop-link': 'Laptop link', history: 'History', groundwork: 'Groundwork', saver: 'Background saver' };
function ctxOf(over) {
  over = over || {};
  const titles = Object.assign({}, TITLES, over.titles || {});
  const parts = Object.assign({ 'keyboard-row': 'new', pins: 'kept', 'laptop-link': 'kept', history: 'kept', groundwork: 'kept', saver: 'dropped' }, over.parts || {});
  return {
    route: 'product', params: over.params || [], versions: [], helpers: { helpers: [
      { id: 'h1', name: 'emma-claude-2', works: [{ at: '2026-12-10T11:03:00Z', choices: [{ id: 'pins' }] }] },
      { id: 'h2', name: 'jonathan-opencode', works: [{ at: '2026-12-10T11:04:00Z', choices: [{ id: 'laptop-link' }] }] },
      { id: 'h3', name: 'matthew-codex-2', works: [{ at: '2026-12-10T11:05:00Z', choices: [{ id: 'history' }] }] }] },
    ver: { id: 'v2', idea: over.idea || 'Clipboard', product: over.product || 'Everything you copied is one tap away.', signer: 'jonathan', at: '2026-12-10T11:02:00Z', replaces: ['v1'],
      part_notes: [{ part: 'keyboard-row', text: 'A row above the keyboard shows your latest copies.' }, { part: 'pins', text: 'Copies you pin stay at the top.' },
        { part: 'groundwork', text: "The project's setup." }], drop_reasons: [{ part: 'saver', reason: 'Cut.' }] },
    graph: { version: 'v2', items: Object.keys(titles).map((id) => ({ id, kind: 'Choice', name: titles[id] })), links: [], parts }
  };
}
const PARTS = [['keyboard-row', 'live'], ['pins', 'live'], ['laptop-link', 'live'], ['history', 'live'], ['groundwork', 'live']]   // groundwork is underneath: always live, no spot
  .map(([id, state]) => ({ id, title: TITLES[id], state }));
function drawnAnswer(over) {
  return Object.assign({ version: 'v2', shows: 'drawn', shows_line: 'Drawn from the plan', from_version: null, frame: 'phone', frames: ['phone', 'browser', 'terminal'],
    tree: clipboard(), picture: null, regions: [], parts: PARTS.map((p) => Object.assign({}, p)), sketch: { state: 'done' }, can_record: true, can_record_why: '' }, over || {});
}
const tick = () => new Promise((r) => setImmediate(r));
async function show(ctx, ans, el) {   // draws, lets the answer arrive, draws again (the frame draws once a second)
  answer = ans === undefined ? drawnAnswer() : ans;
  el = el || new El('div');
  assert.strictEqual(drawn.draw(el, ctx), true);
  await tick();
  drawn.draw(el, ctx);
  return el;
}
const byClass = (root, c) => root.all((e) => e.classList.contains(c));
const rowOf = (root, id) => root.all((e) => e.classList.contains('pd-pr') && e.getAttribute('data-part') === id)[0];
const regionOf = (root, id) => root.all((e) => e.classList.contains('pk-region') && e.getAttribute('data-part') === id)[0];
const REQ = ['requirements'];   // the address `#/product/requirements`
function reset() { switchesOn = { pins: true }; goes.length = 0; posts.length = 0; gets.length = 0; layers.length = 0; getFails = false; postReplies = {}; }

test('no version yet: it draws nothing and says so, so the ordinary Product draws its empty state', () => {
  assert.strictEqual(drawn.draw(new El('div'), { ver: null, params: [] }), false);
});

test('both halves draw from a fed answer: the text on the left, the kit frame on the right, the line and the frame menu under it', async () => {
  reset();
  const el = await show(ctxOf());
  assert.deepStrictEqual(gets.filter((g, i) => i === 0), ['/api/product/drawing?version=v2']);
  const left = byClass(el, 'pd-text')[0], right = byClass(el, 'pd-draw')[0];
  assert.ok(left && right, 'a left and a right half');
  assert.strictEqual(byClass(left, 'pd-name')[0].textContent, 'Clipboard');
  assert.strictEqual(byClass(left, 'pd-sent')[0].textContent, 'Everything you copied is one tap away.');
  assert.match(byClass(left, 'pd-ver')[0].textContent, /^Version 2, from the change Jonathan made at 11:02$/);
  assert.strictEqual(byClass(left, 'pd-lk')[0].getAttribute('data-go'), '#/change/v2');
  assert.strictEqual(byClass(left, 'pd-pr').length, 0, 'the parts list is not on the main view');
  assert.strictEqual(byClass(left, 'pd-quiet').length, 0, 'nor the underneath and dropped line');
  assert.ok(!/IN IT|Underneath|Dropped/.test(left.textContent));
  const req = byClass(left, 'pd-req')[0];
  assert.strictEqual(req.textContent, 'Product requirements \u00b7 4 parts');
  assert.strictEqual(req.getAttribute('data-go'), '#/product/requirements');
  assert.ok(byClass(right, 'pk-root').length === 1, 'the kit drew the frame in the holder');
  assert.ok(byClass(right, 'pk-f-phone').length === 1 || byClass(right, 'pk-root')[0].className.includes('pk-f-phone'));
  assert.strictEqual(byClass(right, 'pd-shows-t')[0].textContent, 'Drawn from the plan');
  const menu = right.all((e) => e.tagName === 'SELECT')[0];
  assert.deepStrictEqual(menu.children.map((o) => o.textContent), ['iPhone', 'Browser window', 'Terminal']);
  assert.ok(right.all((e) => e.tagName === 'BUTTON' && e.textContent === 'Use a picture').length === 1);
});

test('the requirements view lists every part in full with its builder, the underneath part, and each dropped part with its reason and a Why link', async () => {
  reset();
  const el = await show(ctxOf({ params: REQ }));
  const left = byClass(el, 'pd-text')[0];
  assert.strictEqual(byClass(left, 'pd-back')[0].getAttribute('data-go'), '#/product');
  assert.strictEqual(byClass(left, 'pd-head')[0].textContent, 'Product requirements');
  assert.strictEqual(byClass(left, 'pd-sent')[0].textContent, 'Everything you copied is one tap away.');
  assert.strictEqual(byClass(left, 'pd-req').length, 0, 'no link to itself');
  const rows = byClass(left, 'pd-pr');
  assert.deepStrictEqual(rows.map((r) => byClass(r, 'pd-t')[0].textContent), ['Keyboard row', 'Pins', 'Laptop link', 'History']);
  assert.strictEqual(byClass(rowOf(el, 'pins'), 'pd-d')[0].textContent, 'Copies you pin stay at the top.');
  assert.match(rowOf(el, 'pins').textContent, /emma-claude-2/);
  assert.strictEqual(byClass(rowOf(el, 'pins'), 'pd-av')[0].textContent, 'E');
  assert.ok(byClass(rowOf(el, 'keyboard-row'), 'pd-gapt').some((e) => e.textContent === 'No one yet'));
  const under = byClass(left, 'pd-ur');
  assert.strictEqual(under.length, 1);
  assert.strictEqual(byClass(under[0], 'pd-t')[0].textContent, 'Groundwork');
  assert.strictEqual(byClass(under[0], 'pd-d')[0].textContent, "The project's setup.");
  assert.ok(byClass(under[0], 'pd-gapt').some((e) => e.textContent === 'No one yet'));
  const dropped = byClass(left, 'pd-dr');
  assert.strictEqual(dropped.length, 1);
  assert.strictEqual(byClass(dropped[0], 'pd-t')[0].textContent, 'Background saver');
  assert.strictEqual(byClass(dropped[0], 'pd-d')[0].textContent, 'Cut.');
  assert.strictEqual(byClass(left, 'pd-why')[0].getAttribute('data-go'), '#/change/v2');
  assert.ok(byClass(el, 'pd-draw')[0] && byClass(el, 'pk-root').length === 1, 'the drawing stays on the right');
  assert.ok(byClass(el, 'pd-pr').every((r) => byClass(r, 'pd-t')[0].textContent !== 'Groundwork'), 'groundwork is not a row');
});

test('a part nobody builds: an amber "No one yet" with a dashed row on the left and the amber look on the right', async () => {
  reset();
  const el = await show(ctxOf({ params: REQ }));
  const row = rowOf(el, 'keyboard-row');
  assert.ok(row.className.includes('pd-gap'));
  assert.ok(byClass(row, 'pd-gapt').some((e) => e.textContent === 'No one yet'));
  assert.ok(!rowOf(el, 'pins').className.includes('pd-gap'));
  assert.ok(regionOf(el, 'keyboard-row').className.includes('pk-s-unowned'));
  assert.ok(!regionOf(el, 'pins').className.includes('pk-s-unowned'));
});

test('selecting a row lights its region; pressing a region selects its row; Escape clears; pressing the selected row again clears', async () => {
  reset();
  const el = await show(ctxOf({ params: REQ }));
  rowOf(el, 'pins').click();
  assert.deepStrictEqual(goes, ['#/product/pins']);
  let e2 = await show(ctxOf({ params: ['pins'] }), undefined, el);
  assert.ok(rowOf(e2, 'pins').className.includes('pd-on'));
  assert.strictEqual(rowOf(e2, 'pins').getAttribute('aria-pressed'), 'true');
  assert.ok(regionOf(e2, 'pins').className.includes('pk-sel'), 'the region lights in the accent');
  const kp = drawn._kitParts(drawn._modelOf(ctxOf()), drawnAnswer());   // the kit places the tag (it needs a real layout; the stills show it): it is given the builder
  assert.strictEqual(kp.find((p) => p.id === 'pins').builder, 'emma-claude-2');
  assert.strictEqual(kp.find((p) => p.id === 'keyboard-row').state, 'unowned');
  assert.ok(!rowOf(e2, 'laptop-link').className.includes('pd-on'));
  goes.length = 0;
  rowOf(e2, 'pins').click();
  assert.deepStrictEqual(goes, ['#/product/requirements'], 'a second press clears the selection');
  goes.length = 0;
  (docL.keydown || []).forEach((f) => f({ key: 'Escape', target: new El('div') }));
  assert.deepStrictEqual(goes, ['#/product/requirements'], 'Escape clears');
  // a press on a region selects its part
  goes.length = 0;
  const e3 = await show(ctxOf(), undefined, new El('div'));
  press(regionOf(e3, 'history'), 'click');
  assert.deepStrictEqual(goes, ['#/product/history']);
});

test('the plan change: a dropped part is struck in both halves; being-drawn and not-placed parts show in both', async () => {
  reset();
  const tree = clipboard();
  tree.children.push({ type: 'text', part: 'saver', text: 'Saver' });
  const parts = PARTS.map((p) => Object.assign({}, p));
  parts.push({ id: 'saver', title: 'Background saver', state: 'dropped' });
  parts[0].state = 'being-drawn';          // keyboard-row
  parts[1].state = 'not-placed';           // pins, which the answer says has no block yet
  tree.children = tree.children.filter((b) => b.part !== 'pins');
  parts.push({ id: 'laptop-link', title: 'x', state: 'live' });
  const ans = drawnAnswer({ tree, parts: parts.filter((p, i) => i < 6), from_version: 'v1' });
  const el = await show(ctxOf({ params: REQ }), ans);
  assert.ok(regionOf(el, 'saver').className.includes('pk-s-dropped'), 'greyed and struck on the drawing');
  const gone = byClass(byClass(el, 'pd-dr')[0], 'pd-gone');
  assert.deepStrictEqual(gone.map((g) => g.textContent), ['Background saver'], 'struck in the text');
  assert.match(rowOf(el, 'keyboard-row').textContent, /being drawn/);
  assert.ok(rowOf(el, 'keyboard-row').className.includes('pd-wait'));
  const pend = el.all((e) => e.getAttribute('data-word') === 'not placed yet');
  assert.ok(pend.length === 1 && pend[0].getAttribute('data-part') === 'pins', 'the drawing shows the part not placed yet, never an underneath part');
});

test('a picture draws with a box over it for each placed part and the other parts listed as not placed yet', async () => {
  reset();
  const parts = PARTS.map((p) => Object.assign({}, p));
  parts.find((p) => p.id === 'history').state = 'not-placed';
  const ans = drawnAnswer({ shows: 'picture', shows_line: '', frame: 'phone', tree: null,
    picture: { hash: 'b'.repeat(64), ext: 'png', url: '/api/pictures/' + 'b'.repeat(64) + '.png', width: 800, height: 600, at: '2026-12-10T11:40:00Z' },
    regions: [{ part: 'keyboard-row', x: 0.1, y: 0.7, w: 0.8, h: 0.1 }, { part: 'pins', x: 0.1, y: 0.2, w: 0.3, h: 0.2 }, { part: 'laptop-link', x: 0.5, y: 0.2, w: 0.3, h: 0.2 }], parts });
  let el = await show(ctxOf(), ans);
  assert.strictEqual(layers.length, 1);
  assert.strictEqual(layers[0].o.picture.hash, 'b'.repeat(64));
  assert.strictEqual(layers[0].o.mode, 'view');
  const boxes = byClass(el, 'pd-box');
  assert.deepStrictEqual(boxes.map((b) => b.getAttribute('data-part')).sort(), ['keyboard-row', 'laptop-link', 'pins']);
  assert.strictEqual(boxes.find((b) => b.getAttribute('data-part') === 'pins').style.left, '10%');
  assert.ok(boxes.find((b) => b.getAttribute('data-part') === 'keyboard-row').className.includes('pd-box-gap'), 'nobody builds it: amber');
  const np = byClass(el, 'pd-np')[0];
  assert.match(np.textContent, /Not placed yet/);
  assert.ok(byClass(np, 'pd-npi').some((n) => n.textContent === 'History'));
  assert.match(byClass(el, 'pd-shows-t')[0].textContent, /^Picture from \d\d:\d\d$/);
  assert.strictEqual(el.all((e) => e.tagName === 'SELECT').length, 0, 'a picture has no frame menu');
  // the selected part's box lights with its tag
  el = await show(ctxOf({ params: ['pins'] }), ans, el);
  const on = byClass(el, 'pd-box-on');
  assert.strictEqual(on.length, 1);
  assert.strictEqual(byClass(on[0], 'pd-btag')[0].textContent, 'Pins · emma-claude-2');
});

test('no element on the screen has a points or score text', async () => {
  reset();
  const el = await show(ctxOf({ params: ['pins'] }));
  const all = el.textContent;
  assert.doesNotMatch(all, /\bpoints?\b|\bpts\b|\bscor/i);
  assert.ok(all.length > 100);
});

test('a hostile title, name and sentence stay text: nothing is made into markup', async () => {
  reset();
  created.length = 0;
  const ctx = ctxOf({ idea: EVIL, product: EVIL, titles: { pins: EVIL, 'keyboard-row': EVIL }, params: ['pins'] });
  const ans = drawnAnswer();
  ans.parts.forEach((p) => { if (p.id === 'pins' || p.id === 'keyboard-row') p.title = EVIL; });
  let el = await show(ctx, ans);
  assert.ok(el.textContent.includes(EVIL));
  assert.ok(byClass(el, 'pd-t').some((e) => e.textContent === EVIL), 'a part title in the requirements view');
  el = await show(ctxOf({ idea: EVIL, product: EVIL }), ans, new El('div'));
  assert.strictEqual(byClass(el, 'pd-name')[0].textContent, EVIL);
  assert.strictEqual(byClass(el, 'pd-sent')[0].textContent, EVIL);
  assert.ok(!created.includes('IMG') && !created.includes('SCRIPT'), 'no element was made from text');
});

test('with no right to record, the frame menu and "Use a picture" stay; the reason shows only after a person tries one, then goes', async () => {
  reset();
  const why = 'The helper slip is not on yet.';
  const el = await show(ctxOf(), drawnAnswer({ can_record: false, can_record_why: why }));
  const foot = byClass(el, 'pd-foot')[0];
  assert.ok(!/helper slip/.test(foot.textContent), 'nothing is said before a person tries');
  assert.strictEqual(foot.all((e) => e.tagName === 'SELECT').length, 1, 'the frame menu is there');
  const use = foot.all((e) => e.tagName === 'BUTTON' && e.textContent === 'Use a picture');
  assert.strictEqual(use.length, 1, '"Use a picture" is there');
  use[0].click();
  await tick();
  const e2 = await show(ctxOf(), undefined, el);
  assert.match(byClass(e2, 'pd-foot')[0].textContent, /The helper slip is not on yet\./, 'the reason shows after the try');
  assert.strictEqual(posts.length, 0, 'nothing was posted');
  assert.strictEqual(byClass(e2, 'pd-boxing').length + byClass(e2, 'pd-shows-t').filter((x) => /picture/i.test(x.textContent) && /Paste|drop/i.test(x.textContent)).length, 0, 'no picture flow started');
  const sel = e2.all((e) => e.tagName === 'SELECT')[0];
  sel.value = 'browser';
  (sel.listeners.change || []).forEach((f) => f({ target: sel }));
  await tick();
  assert.strictEqual(posts.length, 0, 'the frame switch posted nothing');
  assert.strictEqual(sel.value, 'phone', 'the menu returns to the frame shown');
  const gone = timers.filter((t) => t.ms === 5000).pop();   // NOTICE_MS
  assert.ok(gone, 'the notice has a timer of a few seconds');
  gone.f();
  const e3 = await show(ctxOf(), undefined, el);
  assert.ok(!/helper slip/.test(byClass(e3, 'pd-foot')[0].textContent), 'the reason goes away after a few seconds');
});

test('with pins off there is no "Use a picture", paste and drop do nothing, and the frame menu still works', async () => {
  reset();
  switchesOn = {};
  const el = await show(ctxOf());
  const foot = byClass(el, 'pd-foot')[0];
  assert.strictEqual(foot.all((e) => e.tagName === 'BUTTON' && e.textContent === 'Use a picture').length, 0, 'no "Use a picture" button');
  assert.strictEqual(foot.all((e) => e.tagName === 'SELECT').length, 1, 'the frame menu is there');
  (docL.paste || []).forEach((f) => f({ target: { tagName: 'DIV' }, blob: { type: 'image/png' }, preventDefault() {} }));
  const right = byClass(el, 'pd-draw')[0];
  (right.listeners.drop || []).forEach((f) => f({ blob: { type: 'image/png' }, preventDefault() {} }));
  await tick();
  assert.strictEqual(uploads.length + posts.length, 0, 'a paste or a drop saved nothing');
  assert.strictEqual(byClass(el, 'pd-boxing').length, 0, 'no picture flow started');
});

test('the frame menu posts the new frame', async () => {
  reset();
  const el = await show(ctxOf());
  const sel = el.all((e) => e.tagName === 'SELECT')[0];
  sel.value = 'browser';
  (sel.listeners.change || []).forEach((f) => f({ target: sel }));
  await tick();
  assert.deepStrictEqual(posts[0], { path: '/api/product/drawing/frame', body: { version: 'v2', frame: 'browser' } });
});

test('the picture flow: paste, save, box each part one at a time (skip allowed), then post the boxes', async () => {
  reset();
  const el = await show(ctxOf());
  const blob = { type: 'image/png' };
  postReplies['/api/pictures/record'] = { status: 200, body: { picture: 'picture-jonathan-1' } };
  (docL.paste || []).forEach((f) => f({ blob, target: new El('div'), preventDefault() {} }));
  await tick(); await tick();
  assert.deepStrictEqual(posts[0], { path: '/api/pictures/record', body: { hash: 'a'.repeat(64), ext: 'png', source: 'pasted' } });
  let e2 = await show(ctxOf(), undefined, el);
  assert.match(byClass(e2, 'pd-boxing')[0].textContent, /^Box Keyboard row 1 of 4$/);
  const lay = layers[layers.length - 1];
  assert.strictEqual(lay.o.mode, 'add');
  lay.o.onAdd({ x: 0.1, y: 0.7, w: 0.8, h: 0.1 });           // Keyboard row
  e2 = await show(ctxOf(), undefined, el);
  assert.match(byClass(e2, 'pd-boxing')[0].textContent, /^Box \S.* 2 of 4$/);
  layers[layers.length - 1].o.onAdd({ x: 0.2, y: 0.2, w: 0, h: 0 });   // a click is not a box
  e2 = await show(ctxOf(), undefined, el);
  assert.match(byClass(e2, 'pd-shows-t').map((x) => x.textContent).join(' '), /single click is not a box/);
  const skip = e2.all((e) => e.tagName === 'BUTTON' && e.textContent === 'Skip')[0];
  skip.click();                                              // the second part is skipped
  await tick();
  for (let i = 2; i < 4; i++) { e2 = await show(ctxOf(), undefined, el); layers[layers.length - 1].o.onAdd({ x: 0.1 * i, y: 0.1, w: 0.1, h: 0.1 }); }
  await tick(); await tick();
  const sent = posts.find((p) => p.path === '/api/product/drawing/picture');
  assert.ok(sent, 'the boxes were posted');
  assert.strictEqual(sent.body.version, 'v2');
  assert.strictEqual(sent.body.picture, 'picture-jonathan-1');
  assert.strictEqual(sent.body.regions.length, 3, 'three boxed, one skipped; the underneath part has no box');
  sent.body.regions.forEach((r) => { assert.ok(r.part && r.w > 0 && r.h > 0); });
});

test('the right half has one holder whose child is replaced, ready for live content later', async () => {
  reset();
  const el = await show(ctxOf());
  const holders = byClass(el, 'pd-holder');
  assert.strictEqual(holders.length, 1);
  assert.strictEqual(holders[0].children.length, 1);
});

test('before the drawing is read the right half says so, and a failed read says that', async () => {
  reset();
  getFails = true;
  const el = await show(ctxOf(), null);
  assert.match(byClass(el, 'pd-holder')[0].textContent, /could not be read/);
  assert.match(byClass(el, 'pd-text')[0].textContent, /Product requirements/, 'the text still draws');
});

test('#/product/requirements is the view, never a part: no part is selected and nothing lights', async () => {
  reset();
  const el = await show(ctxOf({ params: REQ }));
  assert.strictEqual(byClass(el, 'pd-on').length, 0);
  assert.strictEqual(byClass(el, 'pd-box-on').length, 0);
  assert.ok(el.all((e) => e.classList.contains('pk-sel')).length === 0);
});

test('#/product/<part id> shows the requirements view with that part selected, and pressing a spot on the main view goes there', async () => {
  reset();
  const el = await show(ctxOf());
  assert.strictEqual(byClass(el, 'pd-pr').length, 0, 'the main view');
  press(regionOf(el, 'pins'), 'click');
  assert.deepStrictEqual(goes, ['#/product/pins']);
  const e2 = await show(ctxOf({ params: ['pins'] }), undefined, el);
  assert.ok(rowOf(e2, 'pins').className.includes('pd-on'));
  assert.strictEqual(byClass(e2, 'pd-head')[0].textContent, 'Product requirements');
});

test('a hostile dropped reason and underneath note stay text in the requirements view', async () => {
  reset();
  created.length = 0;
  const ctx = ctxOf({ params: REQ });
  ctx.ver.drop_reasons = [{ part: 'saver', reason: EVIL }];
  ctx.ver.part_notes.push({ part: 'history', text: EVIL });
  const el = await show(ctx);
  assert.ok(el.textContent.includes(EVIL));
  assert.ok(!created.includes('IMG') && !created.includes('SCRIPT'));
});
