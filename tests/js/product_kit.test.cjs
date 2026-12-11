// The product kit (src/gatekeeper/app/product-kit.js) run in node against a small made-up DOM: the frames render, every text is
// textContent, a region carries each part, a press calls onSelect, unknown blocks are ignored, and placeTags never covers anything.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

const EVIL = '<img src=x onerror=alert(1)>';
const created = [];   // every tag the kit made

class El {
  constructor(tag) {
    this.tagName = String(tag).toUpperCase(); this.children = []; this.parentNode = null; this.style = {}; this.attrs = {}; this.listeners = {};
    this._cls = ''; this._text = ''; this.clientWidth = 0; this.clientHeight = 0; created.push(this.tagName);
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
  getBoundingClientRect() { return { left: 0, top: 0, width: 0, height: 0 }; }
  all(test, out) { out = out || []; this.children.forEach((c) => { if (test(c)) out.push(c); c.all(test, out); }); return out; }
  querySelectorAll(sel) { const m = /^\.([\w-]+)$/.exec(sel); assert.ok(m, 'only .class selectors in the fake'); return this.all((e) => e.classList.contains(m[1])); }
}
function press(target, type, ev) {   // a press goes up through the parents' listeners, as in a browser
  const e = Object.assign({ type, target, preventDefault() {} }, ev || {});
  for (let n = target; n; n = n.parentNode) (n.listeners[type] || []).forEach((f) => f(e));
}

global.document = { createElement: (t) => new El(t), createElementNS: (ns, t) => new El(t) };
delete require.cache[require.resolve('../../src/gatekeeper/app/product-kit.js')];
const kit = require('../../src/gatekeeper/app/product-kit.js');
const EX = path.join(__dirname, '../../src/gatekeeper/app/product-examples');
const example = (n) => JSON.parse(fs.readFileSync(path.join(EX, n + '.json'), 'utf8'));
const holder = () => new El('div');
const parts = [{ id: 'keyboard-row', title: 'Keyboard row', state: 'unowned' }, { id: 'pins', title: 'Pins', state: 'live', builder: 'emma' },
  { id: 'laptop-link', title: 'Laptop link', state: 'live' }, { id: 'history', title: 'History', state: 'live' }];
const regionsOf = (h) => h.all((e) => e.getAttribute('data-part') != null);
const TREE_FOR = { phone: 'clipboard', android: 'clipboard', tablet: 'clipboard', browser: 'browser', desktop: 'desktop', windows: 'desktop', terminal: 'terminal', diagram: 'diagram' };

test('the kit registers itself and names the five frames', () => {
  const names = kit.FRAMES.map((f) => f.name);
  ['phone', 'browser', 'desktop', 'terminal', 'diagram'].forEach((n) => assert.ok(names.includes(n), n));
  kit.FRAMES.forEach((f) => { assert.ok(f.label && f.w > 0 && f.h > 0); });
});

test('every frame renders its example tree', () => {
  kit.FRAMES.forEach((f) => {
    const h = holder();
    const handle = kit.render(h, { frame: f.name, tree: example(TREE_FOR[f.name]), parts: [], selected: null, tags: true });
    const root = h.children[0];
    assert.ok(root.className.includes('pk-f-' + f.name), f.name);
    assert.ok(root.all((e) => e.classList.contains('pk-atom')).length > 3, f.name + ' draws content');
    handle.destroy();
    assert.strictEqual(h.children.length, 0);
  });
});

test('the phone draws a real keyboard: four rows of keys with letters, shift, delete, 123, space, return', () => {
  const h = holder();
  kit.render(h, { frame: 'phone', tree: example('clipboard'), parts });
  const keys = h.all((e) => e.classList.contains('pk-key')).map((e) => e.textContent);
  'qwertyuiopasdfghjklzxcvbnm'.split('').forEach((c) => assert.ok(keys.includes(c), c));
  ['123', 'space', 'return'].forEach((w) => assert.ok(keys.includes(w), w));
  assert.strictEqual(h.all((e) => e.classList.contains('pk-kr')).length, 4);
  assert.ok(h.all((e) => e.classList.contains('pk-shift')).length === 1 && h.all((e) => e.classList.contains('pk-del')).length === 1);
});

test('every text is set as text: nothing in the tree becomes markup', () => {
  created.length = 0;
  const bad = { type: 'group', part: 'p', text: EVIL, items: [EVIL], children: [
    { type: 'nav_bar', text: EVIL, items: [EVIL, EVIL] }, { type: 'chat_thread', text: EVIL, items: [EVIL, '> ' + EVIL, '# ' + EVIL] },
    { type: 'chip_row', items: [EVIL], children: [{ type: 'text', part: 'q', text: EVIL }] }, { type: 'list', text: EVIL, items: [EVIL] },
    { type: 'card', text: EVIL, items: [EVIL] }, { type: 'toolbar', items: [EVIL] }, { type: 'form', text: EVIL, items: [EVIL, '[' + EVIL + ']'] },
    { type: 'map_tile', text: EVIL }, { type: 'image', text: EVIL }, { type: 'text', text: EVIL }, { type: 'prompt_line', text: EVIL, items: [EVIL] },
    { type: 'sidebar', text: EVIL, items: [EVIL] }, { type: 'keyboard', text: EVIL }] };
  kit.FRAMES.forEach((f) => {
    created.length = 0;
    const h = holder();   // innerHTML throws in the fake, so any use fails here
    kit.render(h, { frame: f.name, tree: bad, parts: [{ id: 'p', title: EVIL, state: 'unowned', builder: EVIL }, { id: 'q', title: EVIL, state: 'dropped' }], selected: 'q' });
    assert.ok(h.textContent.includes(EVIL), f.name + ': the words show as they are');
    assert.ok(!created.includes('IMG') && !created.includes('SCRIPT'), f.name + ': no element was made from text');
  });
});

test('a part with state gets its look; being-drawn and not-placed with no block get a dashed placeholder with the word', () => {
  const h = holder();
  kit.render(h, { frame: 'phone', tree: example('clipboard'), selected: 'pins',
    parts: parts.concat([{ id: 'new', title: 'New part', state: 'being-drawn' }, { id: 'lost', title: 'Lost part', state: 'not-placed' }, { id: 'old', title: 'Old', state: 'dropped' }]) });
  const by = (id) => h.all((e) => e.getAttribute('data-part') === id)[0];
  assert.ok(by('keyboard-row').classList.contains('pk-s-unowned'));
  assert.ok(by('pins').classList.contains('pk-sel'));
  assert.ok(by('laptop-link').classList.contains('pk-dim'));
  assert.strictEqual(by('new').getAttribute('data-word'), 'being drawn');
  assert.strictEqual(by('lost').getAttribute('data-word'), 'not placed yet');
  assert.strictEqual(by('old'), undefined, 'a dropped part with no block adds no region');
});

test('a block with a part is one region carrying data-part; each part appears once', () => {
  const h = holder();
  kit.render(h, { frame: 'phone', tree: example('clipboard'), parts });
  assert.deepStrictEqual(regionsOf(h).map((e) => e.getAttribute('data-part')).sort(), ['history', 'keyboard-row', 'laptop-link', 'pins']);
  const d = holder();
  kit.render(d, { frame: 'diagram', tree: example('diagram'), parts: [] });
  assert.deepStrictEqual(regionsOf(d).map((e) => e.getAttribute('data-part')).sort(), ['crew', 'forecast', 'gear', 'route']);
  assert.ok(d.all((e) => e.classList.contains('pk-dg-box')).length === 4);
});

test('pressing a region calls onSelect with the innermost part', () => {
  const picked = [];
  const h = holder();
  const handle = kit.render(h, { frame: 'phone', tree: example('clipboard'), parts, onSelect: (id) => picked.push(id) });
  const chip = h.all((e) => e.getAttribute('data-part') === 'pins')[0];
  press(chip, 'click');
  press(h.all((e) => e.classList.contains('pk-chips'))[0], 'click');
  press(h.all((e) => e.classList.contains('pk-key'))[0], 'click');   // a key belongs to no part
  press(h.all((e) => e.getAttribute('data-part') === 'history')[0], 'keydown', { key: 'Enter' });
  assert.deepStrictEqual(picked, ['pins', 'keyboard-row', 'history']);
  const next = []; handle.update({ frame: 'browser', tree: example('browser'), parts: [], onSelect: (id) => next.push(id) });
  press(h.all((e) => e.getAttribute('data-part') === 'route')[0], 'click');
  assert.deepStrictEqual(next, ['route']);
  assert.ok(handle.regionRect('route') && handle.regionRect('nope') === null);
});

test('unknown types and keys are ignored', () => {
  const tree = { type: 'group', evil: '<b>', children: [{ type: 'script', part: 'x', text: 'alert(1)' }, { type: 'iframe', part: 'y' }, { type: 'text', part: 'z', text: 'kept', onclick: 'alert(1)', style: 'x' },
    null, 7, 'text', { part: 'w', text: 'no type' }, { type: 'keyboard', part: 'k' }] };
  const clean = kit.clean(tree);
  assert.deepStrictEqual(Object.keys(clean).sort(), ['children', 'items', 'text', 'type']);
  assert.deepStrictEqual(clean.children.map((c) => c.type), ['text', 'keyboard']);
  const h = holder();
  kit.render(h, { frame: 'browser', tree, parts: [] });
  assert.deepStrictEqual(regionsOf(h).map((e) => e.getAttribute('data-part')), ['z']);   // the browser has no keyboard; x, y, w are not blocks
  assert.ok(!h.textContent.includes('alert(1)'));
  kit.render(h, { frame: 'phone', tree: { type: 'nonsense' }, parts: [] });   // a tree that is nothing draws an empty frame
  kit.render(h, { frame: 'nonsense', tree: null, parts: null });   // an unknown frame falls back to the phone
  assert.ok(h.children[0].className.includes('pk-f-phone'));
});

test('sizes are capped', () => {
  const kids = []; for (let i = 0; i < 500; i++) kids.push({ type: 'text', text: 'x'.repeat(5000), items: new Array(100).fill('y'.repeat(900)) });
  const c = kit.clean({ type: 'group', children: kids });
  assert.ok(c.children.length <= 24 && c.children[0].text.length <= 400 && c.children[0].items.length <= 24 && c.children[0].items[0].length <= 160);
  let deep = { type: 'text', text: 'leaf' }; for (let i = 0; i < 40; i++) deep = { type: 'group', children: [deep] };
  assert.ok(JSON.stringify(kit.clean(deep)).indexOf('leaf') < 0, 'a tree nested past the cap is cut');
});

// ---- placeTags ----
const R = (x, y, w, h) => ({ x, y, w, h });
const hit = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
const inside = (a, b) => a.x >= b.x && a.y >= b.y && a.x + a.w <= b.x + b.w && a.y + a.h <= b.y + b.h;

test('placeTags: a tag goes above its region when that is free', () => {
  const out = kit.placeTags([{ id: 'a', region: R(100, 200, 80, 30), w: 60, h: 20 }], [R(100, 200, 80, 30)], R(0, 0, 400, 600), 4);
  assert.strictEqual(out[0].side, 'above');
  assert.deepStrictEqual([out[0].x, out[0].y], [100, 176]);
});

test('placeTags: with the content above, it goes below; with both blocked, beside; with nothing free, it asks for a gap', () => {
  const region = R(100, 200, 80, 30), bounds = R(0, 0, 400, 600);
  const above = R(90, 150, 120, 46), below = R(90, 234, 120, 40);
  assert.strictEqual(kit.placeTags([{ id: 'a', region, w: 60, h: 20 }], [above], bounds, 4)[0].side, 'below');
  assert.strictEqual(kit.placeTags([{ id: 'a', region, w: 60, h: 20 }], [above, below], bounds, 4)[0].side, 'right');
  const ring = [above, below, R(184, 190, 100, 60), R(10, 190, 86, 60)];
  const none = kit.placeTags([{ id: 'a', region, w: 60, h: 20 }], ring, bounds, 4)[0];
  assert.strictEqual(none.gap, true);
  assert.strictEqual(none.side, 'gap');
});

test('placeTags: two tags that want one gap sit side by side, in the order given, as in the design mock', () => {
  // a phone screen 402 wide: the message box ends at y 757 - 0, the row (the keyboard row region) starts at 806, the Pins chip inside it
  const row = R(0, 806, 402, 46), pins = R(4, 810, 100, 38), screen = R(0, 0, 402, 874);
  const atoms = [R(10, 722, 380, 36), R(4, 810, 100, 38), R(112, 810, 70, 38), R(190, 810, 90, 38), R(0, 860, 402, 14)];
  const out = kit.placeTags([{ id: 'pins', region: pins, frame: row, w: 130, h: 20 }, { id: 'row', region: row, frame: row, w: 150, h: 20 }], atoms, screen, 4);
  out.forEach((o) => { assert.ok(!o.gap, o.id); assert.ok(!hit(o, atoms[0]), 'clear of the message box'); assert.strictEqual(o.y, 806 - 4 - 20); });
  assert.ok(!hit(out[0], out[1]), 'side by side');
  assert.strictEqual(out[0].x, 4);
  assert.strictEqual(out[1].x, 402 - 150, 'the second lines up with the row\'s end');
});

test('placeTags: no placed tag ever covers an atom, another tag, or leaves the bounds (many random layouts)', () => {
  let seed = 7; const rnd = () => (seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648;
  const bounds = R(0, 0, 400, 500);
  for (let n = 0; n < 300; n++) {
    const atoms = []; for (let i = 0; i < 8; i++) atoms.push(R(Math.floor(rnd() * 340), Math.floor(rnd() * 460), 20 + Math.floor(rnd() * 100), 14 + Math.floor(rnd() * 50)));
    const items = []; for (let i = 0; i < 3; i++) { const r = R(Math.floor(rnd() * 300), 30 + Math.floor(rnd() * 400), 40 + Math.floor(rnd() * 80), 20 + Math.floor(rnd() * 40)); items.push({ id: 't' + i, region: r, w: 50 + Math.floor(rnd() * 90), h: 20 }); }
    const out = kit.placeTags(items, atoms, bounds, 4), placed = out.filter((o) => !o.gap);
    placed.forEach((o, i) => {
      assert.ok(inside(o, bounds), 'inside');
      atoms.forEach((a) => assert.ok(!hit(o, a), 'clear of content'));
      placed.slice(0, i).forEach((p) => assert.ok(!hit(o, p), 'clear of the other tags'));
    });
    assert.strictEqual(out.length, items.length);
  }
});

test('placeTags: a tag never covers another block\'s box, as in the plain fallback where the text is a small atom inside a big card', () => {
  // the fallback stacks cards 58 high with 14 between; the region has no free gap above it, only the card above's lower edge
  const screen = R(0, 54, 402, 800), above = R(16, 240, 370, 58), region = R(16, 312, 370, 46), below = R(16, 372, 370, 58);
  const atoms = [R(30, 252, 120, 22), R(30, 326, 100, 22), R(30, 386, 90, 22)];   // only the titles
  const lone = { id: 'g', region, w: 134, h: 20 };
  const blind = kit.placeTags([lone], atoms, screen, 6)[0];
  assert.ok(!blind.gap && hit(blind, above), 'with the atoms alone the tag would sit over the card above (the fault)');
  const out = kit.placeTags([Object.assign({ avoid: [above, below] }, lone)], atoms, screen, 6)[0];
  assert.ok(out.gap, 'with the cards avoided there is no free place: the caller opens a strip');
  const wide = kit.placeTags([{ id: 'g', region: R(16, 330, 370, 46), avoid: [R(16, 240, 370, 58)], w: 134, h: 20 }], [], screen, 6)[0];
  assert.ok(!wide.gap && !hit(wide, R(16, 240, 370, 58)) && wide.side === 'above', 'a gap of its own is used, clear of the card');
});

test('placeTags: with blocks to avoid, no placed tag covers an atom, a block, another tag or leaves the bounds (many random layouts)', () => {
  let seed = 11; const rnd = () => (seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648;
  const bounds = R(0, 0, 400, 500);
  for (let n = 0; n < 300; n++) {
    const atoms = [], blocks = [];
    for (let i = 0; i < 5; i++) atoms.push(R(Math.floor(rnd() * 340), Math.floor(rnd() * 460), 20 + Math.floor(rnd() * 100), 14 + Math.floor(rnd() * 40)));
    for (let i = 0; i < 6; i++) blocks.push(R(Math.floor(rnd() * 300), Math.floor(rnd() * 440), 40 + Math.floor(rnd() * 160), 30 + Math.floor(rnd() * 80)));
    const items = []; for (let i = 0; i < 3; i++) { const r = R(Math.floor(rnd() * 300), 30 + Math.floor(rnd() * 400), 40 + Math.floor(rnd() * 80), 20 + Math.floor(rnd() * 40)); items.push({ id: 't' + i, region: r, avoid: blocks, w: 50 + Math.floor(rnd() * 90), h: 20 }); }
    const out = kit.placeTags(items, atoms, bounds, 4), placed = out.filter((o) => !o.gap);
    placed.forEach((o, i) => {
      assert.ok(inside(o, bounds), 'inside');
      atoms.forEach((a) => assert.ok(!hit(o, a), 'clear of content'));
      blocks.forEach((b) => assert.ok(!hit(o, b), 'clear of the other blocks'));
      placed.slice(0, i).forEach((p) => assert.ok(!hit(o, p), 'clear of the other tags'));
    });
    const near = kit.nearestFree(Object.assign({}, items[0]), atoms, bounds, placed, 8);
    if (near) { assert.ok(blocks.every((b) => !hit(near, b)) && atoms.every((a) => !hit(near, a))); }
  }
});

test('fitThread: a thread that must give up room drops whole oldest rows from the top and never clips one', () => {
  const rows = [{ h: 26, before: 0 }, { h: 40, before: 8 }, { h: 62, before: 8 }, { h: 40, before: 8 }, { h: 62, before: 8 }, { h: 16, before: 8 }];   // stamp, 4 bubbles, delivered
  const total = (from) => 14 + rows.slice(from).reduce((n, r) => n + r.h + r.before, 0);   // 14 of padding
  assert.strictEqual(kit.fitThread(rows, total(0), 14), 0, 'room enough: nothing is dropped');
  assert.strictEqual(kit.fitThread(rows, total(0) - 1, 14), 1, 'one pixel short: the oldest row goes, whole');
  for (let room = 0; room <= total(0) + 20; room += 3) {
    const drop = kit.fitThread(rows, room, 14);
    assert.ok(Number.isInteger(drop) && drop >= 0 && drop <= rows.length - 1, 'the newest row is always kept');
    if (drop < rows.length - 1) assert.ok(total(drop) <= room, 'what stays fits: no row is cut off');
    if (drop > 0) assert.ok(total(drop - 1) > room, 'only as many as needed are dropped');
  }
  assert.strictEqual(kit.fitThread([], 100, 14), 0);
});

test('a placeholder sits in the flow before the phone\'s keyboard (clear of the home bar), or at the end with its own clearance when nothing is below', () => {
  const h = holder();
  kit.render(h, { frame: 'phone', tree: example('clipboard'), parts: parts.concat([{ id: 'new', title: 'New part', state: 'being-drawn' }]) });
  const screen = h.all((e) => e.classList.contains('pk-screen'))[0], kids = screen.children;
  const pi = kids.findIndex((c) => c.classList.contains('pk-pending')), ki = kids.findIndex((c) => c.classList.contains('pk-kb'));
  assert.ok(pi >= 0 && ki === pi + 1, 'the placeholder is right before the keyboard');
  const h2 = holder();
  kit.render(h2, { frame: 'phone', tree: { type: 'group', children: [{ type: 'text', text: 'Hello' }] }, parts: [{ id: 'x', title: 'X', state: 'not-placed' }] });
  const pend = h2.all((e) => e.classList.contains('pk-pending'))[0];
  assert.ok(pend.classList.contains('pk-pending-end') && pend.parentNode.children[pend.parentNode.children.length - 1] === pend);
});

test('outsideSpot: with no free spot on the screen a tag goes outside it, never over content, and never on another tag', () => {
  const screen = R(40, 40, 200, 400), stage = { w: 400, h: 480 };
  const it = { id: 'a', region: R(60, 100, 100, 30), w: 70, h: 20 };
  const o = kit.outsideSpot(it, screen, stage, []);
  assert.ok(!hit(o, screen), 'clear of the screen');
  assert.ok(inside(o, R(0, 0, stage.w, stage.h)), 'inside the stage when it fits there');
  const o2 = kit.outsideSpot(it, screen, stage, [o]);
  assert.ok(!hit(o2, screen) && !hit(o2, o), 'clear of the screen and of the tag already there');
  const full = kit.outsideSpot(it, R(0, 0, 400, 480), stage, []);   // the screen fills the stage: just past its edge
  assert.ok(!hit(full, R(0, 0, 400, 480)) && full.x >= 400);
});

test('nearestFree: the closest free spot, clear of content and tags, inside the bounds', () => {
  const bounds = R(0, 0, 300, 200), atoms = [R(0, 0, 300, 90), R(0, 120, 300, 80)];
  const it = { id: 'a', region: R(100, 95, 80, 20), w: 70, h: 20 };
  const f = kit.nearestFree(it, atoms, bounds, [], 2);
  assert.ok(f && inside(f, bounds) && atoms.every((a) => !hit(f, a)));
  assert.strictEqual(kit.nearestFree({ id: 'b', region: R(0, 0, 10, 10), w: 70, h: 20 }, [R(0, 0, 300, 200)], bounds, [], 4), null);
});

test('a strip opened by the last tag-placing pass makes the chat threads fit again, so no chat row is clipped', () => {
  const rect = El.prototype.getBoundingClientRect, ins = El.prototype.insertBefore, app = El.prototype.appendChild, log = [];
  El.prototype.getBoundingClientRect = function () { return { left: 0, top: 0, width: 400, height: 800 }; };   // every block fills the screen: no free spot, so a tag asks for a strip
  El.prototype.insertBefore = function (c, ref) { if (/pk-gapstrip/.test(c.className)) log.push('strip'); return ins.call(this, c, ref); };
  El.prototype.appendChild = function (c) {   // a chat thread's room is read each time the kit fits it
    if (c.classList.contains('pk-chat-scroll')) Object.defineProperty(c, 'clientHeight', { get() { log.push('fit'); return 0; }, set() {} });
    return app.call(this, c);
  };
  try {
    const h = holder();
    kit.render(h, { frame: 'phone', tree: example('clipboard'), parts, selected: 'pins', tags: true });
    assert.ok(log.includes('strip'), 'a strip was opened');
    assert.strictEqual(log[log.length - 1], 'fit', 'the chat threads were fitted again after the last strip');
  } finally { El.prototype.getBoundingClientRect = rect; El.prototype.insertBefore = ins; El.prototype.appendChild = app; }
});
