// The night sky's pure parts: the moon's arch, first light by the hours left, the finished parts (node --test tests/js/sky.test.cjs)
const test = require('node:test');
const assert = require('node:assert/strict');
const Sky = require('../../src/gatekeeper/app/sky.js');
const Bloom = require('../../src/gatekeeper/app/bloom.js');

const near = (a, b, e = 1e-6) => assert.ok(Math.abs(a - b) < e, a + ' vs ' + b);

test('the arch runs through (0, 25), a level peak at (80, 75) and (100, 50)', () => {
  near(Sky.archHeight(0), 25); near(Sky.archHeight(80), 75); near(Sky.archHeight(100), 50);
  near(Sky.archHeight(79.999) - Sky.archHeight(80), 0, 1e-3);   // level at the peak
  near(Sky.archHeight(80.001) - Sky.archHeight(80), 0, 1e-3);
  for (let x = 1; x <= 80; x++) assert.ok(Sky.archHeight(x) > Sky.archHeight(x - 1));
});

test('the moon follows the hours left over the last 30 hours when the event has no start', () => {
  const at30 = Sky.skyFor(30, 30), at6 = Sky.skyFor(6, 30), at0 = Sky.skyFor(0, 30);
  near(at30.x, 0); near(at30.h, 25);
  near(at6.x, 80); near(at6.h, 75);
  near(at0.x, 100); near(at0.h, 50);
  near(Sky.skyFor(45, 30).x, 0); near(Sky.skyFor(-3, 30).x, 100);   // before the last 30 hours, and past the deadline
});

test('an event with a start spreads the trip from its start to its deadline', () => {
  near(Sky.skyFor(50, 100).x, 50); near(Sky.skyFor(20, 100).x, 80);
});

test('with no event the moon rests at its peak in plain night', () => {
  const s = Sky.skyFor(null, 30);
  near(s.x, 80); near(s.h, 75); near(s.dawn, 0);
});

test('first light: none at 30 hours, .12 at 8, .22 at 6, .78 at 1', () => {
  near(Sky.dawn(30), 0); near(Sky.dawn(40), 0); near(Sky.dawn(8), .12); near(Sky.dawn(6), .22); near(Sky.dawn(1), .78);
  assert.ok(Sky.dawn(0) > .78 && Sky.dawn(0) < 1);
  for (let h = 29; h >= 0; h--) assert.ok(Sky.dawn(h) >= Sky.dawn(h + 1));
});

test('the moon is pulled in 3% at each end, in window pixels', () => {
  const a = Sky.skyFor(30, 30), b = Sky.skyFor(6, 30), c = Sky.skyFor(0, 30);
  near(a.mx, .03 * 1440); near(a.my, .75 * 900);
  near(b.mx, (3 + .94 * 80) / 100 * 1440); near(b.my, .25 * 900);
  near(c.mx, .97 * 1440); near(c.my, .5 * 900);
});

test('the sky mixes in OKLab and the moon is one small function', () => {
  assert.match(Sky.skyGradient(.12), /^linear-gradient\(in oklab 180deg,color-mix\(in oklab, /);
  const m = Sky.moonLayers(1000, 200);
  assert.match(m, /radial-gradient\(circle at 1000px 200px,#F5F7FC 0,/);
  assert.equal((m.match(/ fixed/g) || []).length, 3);   // two faint patches and the disc, each fixed to the window
});

test('a part is finished when its demo step has a confirmed run that worked', () => {
  const demo = { steps: [
    { id: 's1', state: 'worked', parts: [{ id: 'p1' }, { id: 'p2' }] },
    { id: 's2', state: 'never run', parts: [{ id: 'p3' }] },
    { id: 's3', state: 'run it again', parts: [{ id: 'p4' }] },
    { id: 's4', state: 'worked', parts: [{ id: 'p2' }] },
    { id: 's5', state: 'worked', parts: [] }] };
  assert.deepEqual(Sky.finishedParts(demo), ['part:p1', 'part:p2', 'step:s5']);
  assert.deepEqual(Sky.finishedParts(null), []);
});

test('the constellation is one star per finished part, joined in order, and draws once', () => {
  const svg = Sky.constellationSvg(['a', 'b', 'c'], { c: true });
  assert.equal((svg.match(/<circle/g) || []).length, 6);   // a glow and a core each
  assert.equal((svg.match(/<polyline/g) || []).length, 1);
  assert.equal((svg.match(/sky-born/g) || []).length, 1);
  assert.equal(Sky.constellationSvg(['a'], {}).includes('polyline'), false);
  assert.doesNotMatch(svg, /infinite|repeatCount/);
});

test('the star picture holds 240 soft stars and 14 brighter ones, and is the same every time', () => {
  const svg = Sky.starfieldSvg();
  assert.equal((svg.match(/<circle/g) || []).length, 240 + 14 * 2);
  assert.equal(svg, Sky.starfieldSvg());
});

test('Bloom measures labels in the text face the page names, at weight 600', () => {
  assert.match(Bloom.fonts.name, /^600 13px .*Atkinson Hyperlegible Next/);
  assert.match(Bloom.fonts.small, /^600 11px /);
  assert.equal(typeof Bloom.fontsChanged, 'function');
  Bloom.fontsChanged();
});

// ---- the page's own start, on a small stand-in for the page ----
// A screen that redraws part of itself leaves new elements with no marks; they must be marked again before the next
// frame is drawn (requestAnimationFrame), not on the 80 ms timer. And the polling runs only while the switch is on.
function fakePage() {
  const listeners = {}, frames = [], timers = [], cleared = [];
  const classes = () => { const set = new Set(); return { add: (...c) => c.forEach((x) => set.add(x)), remove: (...c) => c.forEach((x) => set.delete(x)), contains: (c) => set.has(c), toggle: (c, on) => { on ? set.add(c) : set.delete(c); }, set }; };
  const makeP = () => ({ classList: classes(), style: { setProperty() {}, removeProperty() {} }, closest: () => null, getBoundingClientRect: () => ({ left: 1120, top: 220, width: 40, height: 14 }) });
  const screen = { offsetWidth: 1440, getBoundingClientRect: () => ({ left: 0, top: 0, width: 1440 }), kids: [makeP()] };
  const html = { classList: classes(), style: { setProperty() {} } };
  const document = {
    documentElement: html,
    querySelector: (sel) => (sel === '.screen' ? screen : null),
    querySelectorAll: (sel) => (sel === '.near-moon' ? screen.kids.filter((p) => p.classList.contains('near-moon')) : []),
    createTreeWalker: () => { let i = -1; return { nextNode: () => (++i < screen.kids.length ? { textContent: 'Not heard yet 3 s', parentElement: screen.kids[i] } : null) }; },
    createRange: () => ({ selectNodeContents() {}, getClientRects: () => [{ left: 1120, right: 1160, top: 220, bottom: 234 }] }),
    addEventListener: (t, f) => { listeners[t] = f; }
  };
  return { document, screen, frames, timers, cleared, makeP, listeners };
}
test('a redraw that drops the marks near the moon gets them back before the next frame, and polling follows the switch', () => {
  const pg = fakePage();
  let observe = null;
  const saved = {};
  const patch = {
    document: pg.document, getComputedStyle: () => ({ color: 'rgb(160,163,172)', fontSize: '12px', fontWeight: '400', display: pg.display || 'block' }),
    MutationObserver: function (cb) { observe = cb; this.observe = () => {}; },
    requestAnimationFrame: (f) => { pg.frames.push(f); return pg.frames.length; },
    setInterval: (f, ms) => { pg.timers.push(ms); return pg.timers.length; }, clearInterval: (id) => pg.cleared.push(id),
    setTimeout: () => 1, addEventListener() {}, App: { get: () => new Promise(() => {}) }
  };
  Object.keys(patch).forEach((k) => { saved[k] = Object.getOwnPropertyDescriptor(globalThis, k); Object.defineProperty(globalThis, k, { value: patch[k], configurable: true, writable: true }); });
  try {
    Sky.mount();
    assert.deepEqual(pg.timers, [30000, 10000, 60000]);   // repaint, event, demo (once a minute)
    Sky.markNearMoon();
    assert.ok(pg.screen.kids[0].classList.contains('near-moon'), 'the word beside the moon is marked');
    assert.equal(pg.screen.kids[0].classList.contains('near-moon-i'), false, 'a block of text gets no extra padding');
    pg.display = 'inline-flex';
    Sky.markNearMoon();
    assert.ok(pg.screen.kids[0].classList.contains('near-moon-i'), 'an inline line (a fold line) is padded so the plate covers the font box');
    pg.display = 'block';
    Sky.markNearMoon();
    assert.equal(pg.screen.kids[0].classList.contains('near-moon-i'), false, 'the extra mark goes with the other marks');
    pg.screen.kids = [pg.makeP()];   // the screen redraws part of itself: new elements, no marks
    assert.equal(pg.screen.kids[0].classList.contains('near-moon'), false);
    observe([]);                      // the change watcher fires
    assert.equal(pg.frames.length, 1, 'the marks are asked for before the next frame');
    observe([]);
    assert.equal(pg.frames.length, 1, 'any number of changes ask once');
    pg.frames.shift()();
    assert.ok(pg.screen.kids[0].classList.contains('near-moon'), 'marked again before the frame is drawn');
    Sky.setOn(false);
    assert.deepEqual(pg.cleared, [1, 2, 3]);   // all three timers stopped with the switch off
    Sky.setOn(true);
    assert.equal(pg.timers.length, 6);          // started again with the switch on
  } finally {
    Object.keys(patch).forEach((k) => { if (saved[k]) Object.defineProperty(globalThis, k, saved[k]); else delete globalThis[k]; });
  }
});

test('the shooting star waits for the helpers that can hear and leaves out those that cannot', () => {
  const cannot = (id) => id === 'jonathan-opencode';
  const path = (helper, lit) => ({ helper, lit });
  const waiting = [path('emma', true), path('matthew', false), path('jonathan-opencode', false)];
  assert.equal(Sky.allHeard(waiting, cannot), false);            // matthew can hear and has not
  const heard = [path('emma', true), path('matthew', true), path('jonathan-opencode', false)];
  assert.equal(Sky.allHeard(heard, cannot), true);               // a cannot-hear path does not block it
  assert.equal(Sky.allHeard([path('jonathan-opencode', false)], cannot), false);   // nobody can hear: it never fires
  assert.equal(Sky.allHeard([path('jonathan-opencode', true)], cannot), true);     // one that cannot hear but did hear counts
  assert.equal(Sky.allHeard(heard), false);                      // with no rule given, every path must be lit
  assert.equal(Sky.allHeard([], cannot), false);
});
