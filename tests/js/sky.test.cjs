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

test('the moon is pulled in 3% at each end, in the window's own pixels', () => {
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
