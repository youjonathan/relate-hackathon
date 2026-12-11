// The Graph's open-pin tag with the switch `tabs_seven` on and off (node --test tests/js/tabs_seven_words.test.cjs):
// a single pin keeps its word pin with the switch on, as with it off, and the layout key does not change.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const Bloom = require('../../src/gatekeeper/app/bloom.js');

const g = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'fixtures', 'graph-example.json'), 'utf8'));
const measure = (text, font) => text.length * 0.6 * parseFloat(/(\d+(?:\.\d+)?)px/.exec(font)[1]);
const ids = g.items.filter((i) => i.kind === 'Choice').map((i) => i.id);
const lay = () => Bloom.layout(g, { id: g.version, sentence: 'x' }, measure, { w: 912, h: 840 }, { [ids[0]]: 2, [ids[1]]: 1 });
const tags = () => { const L = lay(); return [L.marks.find((m) => m.id === ids[0]).label.pins, L.marks.find((m) => m.id === ids[1]).label.pins]; };

test('the tag says pins with the switch off and on, and the layout key is the same', () => {
  delete globalThis.App;
  assert.deepEqual(tags(), ['2 pins', '1 pin']);
  const keyOff = Bloom.layoutKey(g, { id: g.version }, { [ids[0]]: 2 });
  globalThis.App = { switchOn: (n) => n === 'tabs_seven' };
  try {
    assert.deepEqual(tags(), ['2 pins', '1 pin']);
    assert.equal(Bloom.layoutKey(g, { id: g.version }, { [ids[0]]: 2 }), keyOff);
  } finally { delete globalThis.App; }
});
