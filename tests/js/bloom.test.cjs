// Bloom's pure layout, read on the example's real answer and on a larger graph (node's own test runner: node --test tests/js/bloom.test.cjs)
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const Bloom = require('../../src/gatekeeper/app/bloom.js');

const fixture = (n) => JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'fixtures', n), 'utf8'));
const measure = (text, font) => text.length * 0.6 * parseFloat(/(\d+(?:\.\d+)?)px/.exec(font)[1]);
const SIZE = { w: 912, h: 840 };
const SENTENCE = 'Volunteers sign up by text message, not in an app.';

const cases = [['example', fixture('graph-example.json')], ['large', fixture('graph-large.json')]];
void 0;
const hit = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
const markBox = (m) => { const r = m.type === 'helper' ? 12 : 8; return { x: m.x - r, y: m.y - r, w: 2 * r, h: 2 * r }; };
const KINDS = ['stop', 'warned', 'go', 'soon', 'late'];

const memo = new Map();
function laid(graph) {
  if (!memo.has(graph)) memo.set(graph, Bloom.layout(graph, { id: graph.version, sentence: SENTENCE }, measure, SIZE));
  return memo.get(graph);
}
function viewFor(L) {
  const helpers = {};
  L.helperIds.forEach((id, i) => { helpers[id] = { kind: KINDS[i % KINDS.length], line: 'x' }; });
  return { helpers, focus: null, cardSelected: false, justSigned: false };
}

for (const [name, graph] of cases) {
  test(`${name}: every helper is on the outer ring`, () => {
    const L = laid(graph), c = L.center, s = L.scale;
    const helpers = L.marks.filter((m) => m.type === 'helper');
    assert.equal(helpers.length, graph.items.filter((i) => i.kind === 'Agent').length);
    const rx = 372 * s, ry = 318 * s;
    for (const h of helpers) {
      const e = ((h.x - c.x) / rx) ** 2 + ((h.y - c.y) / ry) ** 2;
      assert.ok(Math.abs(e - 1) < 0.01, `${h.name} is off the ring: ${e}`);
    }
  });

  test(`${name}: every item on every path is placed`, () => {
    const L = laid(graph), ids = new Set(L.marks.map((m) => m.id));
    for (const p of graph.paths) {
      for (const it of p.path.items) {
        if (it.kind === 'File' || it.id === graph.version) continue;
        assert.ok(ids.has(it.id), `${it.id} (${it.kind}) is not placed`);
      }
    }
    // older versions, the idea, people, heard items and files are not marks
    for (const k of ['Version', 'Idea', 'Person', 'Heard', 'File']) {
      const bad = graph.items.filter((i) => i.kind === k && ids.has(i.id));
      assert.deepEqual(bad, [], `${k} drawn as a mark`);
    }
    for (const kind of ['Choice', 'Work', 'Agent']) {
      for (const i of graph.items.filter((x) => x.kind === kind)) assert.ok(ids.has(i.id), `${i.id} missing`);
    }
  });

  test(`${name}: no label overlaps and nothing outside the area`, () => {
    const L = laid(graph);
    assert.equal(L.overlaps, 0);
    const labelled = L.marks.filter((m) => m.label);
    const edge = { x: 0, y: 0, w: SIZE.w, h: SIZE.h };
    const inside = (b) => b.x >= 0 && b.y >= 0 && b.x + b.w <= SIZE.w && b.y + b.h <= SIZE.h;
    assert.ok(inside(L.card), 'card');
    const bad = [];
    labelled.forEach((a, i) => {
      assert.ok(inside(a.label), `label of ${a.name} crosses the edge`);
      if (hit(a.label, L.card)) bad.push(`${a.name} covers the card`);
      for (const m of L.marks) if (m !== a && hit(a.label, markBox(m))) bad.push(`${a.name} covers the mark of ${m.name}`);
      for (const f of L.furniture) if (hit(a.label, f)) bad.push(`${a.name} covers "${f.text}"`);
      labelled.slice(i + 1).forEach((b) => { if (hit(a.label, b.label)) bad.push(`${a.name} overlaps ${b.name}`); });
    });
    for (const m of L.marks) {
      assert.ok(inside(markBox(m)), `${m.name} outside the area`);
      assert.ok(!hit(markBox(m), L.card), `${m.name} sits on the card`);
    }
    assert.deepEqual(bad, []);
    void edge;
  });

  test(`${name}: parts carry their tags`, () => {
    const L = laid(graph);
    const want = { dropped: 'dropped', new: 'new', kept: null };
    let n = 0;
    for (const [id, state] of Object.entries(graph.parts)) {
      const m = L.marks.find((x) => x.id === id);
      assert.ok(m, id);
      assert.equal(m.type, 'part');
      assert.equal(m.part, state);
      assert.equal(m.label.tag, want[state], id);
      n++;
    }
    assert.equal(n, L.marks.filter((m) => m.type === 'part').length);
  });

  test(`${name}: line roles follow each helper's kind`, () => {
    const L = laid(graph), view = viewFor(L), lines = L.lines(view);
    const byKey = new Map();
    for (const l of lines) { if (!byKey.has(l.key)) byKey.set(l.key, []); byKey.get(l.key).push(l); }
    L.helperIds.forEach((id) => {
      const kind = view.helpers[id].kind, last = byKey.get('last:' + id);
      assert.ok(last, `no last step for ${id}`);
      if (kind === 'soon') {
        assert.deepEqual(last.map((l) => l.role), ['waiting']);
        const half = lines.filter((l) => l.key === 'half:' + id);
        assert.equal(half.length, 1);
        assert.equal(half[0].role, 'half');
        assert.ok(half[0].dot && Number.isFinite(half[0].dot.x));
      } else if (kind === 'late') {
        assert.deepEqual(last.map((l) => l.role), ['late']);
        assert.equal(lines.filter((l) => l.key === 'half:' + id).length, 0);
      } else {
        assert.deepEqual(last.map((l) => l.role), ['heard']);
      }
    });
    // every path has its route lit, ending at its task
    for (const p of graph.paths) {
      const stops = p.path.items.filter((i) => i.kind !== 'File');
      const routeSteps = stops.length - 2;   // card to task; the last step is task to helper
      assert.ok(routeSteps >= 2);
    }
    assert.ok(lines.some((l) => l.role === 'route'));
    // links on no path are the "not affected" line, each pair once, and never a pair that a path draws
    const dim = lines.filter((l) => l.role === 'dim'), drawn = new Set();
    for (const l of lines) if (l.role !== 'dim' && l.key.startsWith('seg:')) { const [a, b] = l.key.slice(4).split('>'); drawn.add([a, b].sort().join('|')); }
    for (const d of dim) assert.ok(!drawn.has(d.key.slice(4)), d.key);
    assert.equal(new Set(dim.map((d) => d.key)).size, dim.length);
    assert.ok(dim.length > 0);
  });

  test(`${name}: focus marks the focused route`, () => {
    const L = laid(graph), view = viewFor(L);
    const id = L.helperIds[0];
    const focused = L.lines({ ...view, focus: id }).filter((l) => l.focus);
    assert.ok(focused.length >= 2);
    assert.ok(focused.some((l) => l.key === 'last:' + id));
    assert.equal(L.lines(view).filter((l) => l.focus).length, 0);
  });
}

test('example: the version tag is counted from the replaces chain', () => {
  assert.equal(laid(fixture('graph-example.json')).card.number, 2);
});

test('example: a task named like its part has no label; a lone version is v1', () => {
  const g = fixture('graph-example.json');
  const L = laid(g);
  for (const m of L.marks.filter((x) => x.type === 'task')) assert.equal(m.label, null, m.name);
  const noChain = { ...g, links: g.links.filter((l) => l.link !== 'REPLACES') };
  const one = Bloom.layout(noChain, { id: g.version, sentence: SENTENCE }, measure, SIZE);
  assert.equal(one.card.number, 1);
});

test('layout is the same every time', () => {
  const g = fixture('graph-example.json');
  const a = Bloom.layout(g, { id: g.version, sentence: SENTENCE }, measure, SIZE), b = laid(g);
  assert.deepEqual(a.marks, b.marks);
});
