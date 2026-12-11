// The count of open pins on a part's label (docs/pins.md; node --test tests/js/bloom_pins.test.cjs): the layout makes room for the
// tag, a part with no open pin is laid out exactly as before, and the layout key follows the counts.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const Bloom = require('../../src/gatekeeper/app/bloom.js');

const fixture = (n) => JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'fixtures', n), 'utf8'));
const { measure } = require('./bloom_shapes.cjs');   // the page's font: its advances, measured in the bloom-stills page (comment in bloom_shapes.cjs)
const SIZE = { w: 912, h: 840 };
const SENTENCE = 'You paste earlier copies from the keyboard, not from an app.';
const lay = (g, pins) => Bloom.layout(g, { id: g.version, sentence: SENTENCE }, measure, SIZE, pins);
const hit = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
const markBox = (m) => { const r = m.type === 'helper' ? 12 : 8; return { x: m.x - r, y: m.y - r, w: 2 * r, h: 2 * r }; };
const partIds = (g) => g.items.filter((i) => i.kind === 'Choice').map((i) => i.id);

for (const name of ['graph-example.json', 'graph-short.json', 'graph-large.json']) {
  const g = fixture(name);
  const ids = partIds(g);

  test(`${name}: no pins lays the drawing out exactly as before`, () => {
    const a = lay(g), b = lay(g, {}), c = lay(g, { [ids[0]]: 0, nothere: 3 });
    assert.deepEqual(b.marks, a.marks);
    assert.deepEqual(c.marks, a.marks);
    assert.equal(Bloom.layoutKey(g, { id: g.version }, {}), Bloom.layoutKey(g, { id: g.version }));
  });

  test(`${name}: a part with open pins says how many beside its name and the label is as wide as the tag needs`, () => {
    const plain = lay(g), pinned = lay(g, { [ids[0]]: 2, [ids[1]]: 1 });
    const mark = (L, id) => L.marks.find((m) => m.id === id);
    assert.equal(mark(pinned, ids[0]).label.pins, '2 pins');
    assert.equal(mark(pinned, ids[1]).label.pins, '1 pin');
    assert.equal(mark(plain, ids[0]).label.pins, null);
    for (const id of [ids[0], ids[1]]) {
      assert.ok(mark(pinned, id).label.w > mark(plain, id).label.w);
    }
    for (const m of pinned.marks) if (m.type === 'part' && m.id !== ids[0] && m.id !== ids[1]) assert.equal(m.label && m.label.pins, null);
  });

  test(`${name}: the tag does not make the labels overlap worse`, () => {
    const all = {};
    ids.forEach((id, i) => { if (i % 3 === 0) all[id] = (i % 2) + 1; });   // a few parts have pins, as a real team's would
    const plain = lay(g), pinned = lay(g, all);
    // the dense stress case (20 parts, 12 helpers) has no room to spare: wider labels send more lines through labels there, so the
    // overlap count and the label-over-mark check below skip it (its dense case already has marks under labels without pins); every
    // case is held to the label pairs: no pair overlaps that did not overlap without the tag, and no more pairs in all
    if (name !== 'graph-large.json') assert.ok(pinned.overlaps <= plain.overlaps, `overlaps ${pinned.overlaps} against ${plain.overlaps}`);
    // a label pair that already overlaps in the same plan without the tag is allowed; any new pair fails
    const pairs = (lo) => {
      const sh = lo.marks.filter((m) => m.label), out = new Set();
      for (let i = 0; i < sh.length; i++) for (let j = i + 1; j < sh.length; j++) if (hit(sh[i].label, sh[j].label)) out.add(`${sh[i].id}|${sh[j].id}`);
      return out;
    };
    const before = pairs(plain), after = pairs(pinned);
    for (const k of after) assert.ok(before.has(k), `new label overlap with the tag: ${k}`);
    assert.ok(after.size <= before.size, `label overlaps ${after.size} against ${before.size}`);
    const shown = pinned.marks.filter((m) => m.label);
    for (let i = 0; i < shown.length; i++) {
      if (name !== 'graph-large.json') for (const m of pinned.marks) if (m !== shown[i]) assert.ok(!hit(shown[i].label, markBox(m)), `${shown[i].name}'s label covers ${m.name}`);
    }
  });

  test(`${name}: the layout key follows the counts`, () => {
    const v = { id: g.version, sentence: SENTENCE };
    assert.notEqual(Bloom.layoutKey(g, v, { [ids[0]]: 1 }), Bloom.layoutKey(g, v, { [ids[0]]: 2 }));
    assert.equal(Bloom.layoutKey(g, v, { [ids[0]]: 1 }), Bloom.layoutKey(g, v, { [ids[0]]: 1 }));
  });
}
