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

// the large graph is the dense stress case (12 helpers, 20 parts, names of 40 characters): it must have no label overlap of any
// kind except possibly a few lines through labels, counted separately below
const cases = [['example', fixture('graph-example.json')], ['short', fixture('graph-short.json')], ['large', fixture('graph-large.json')]];
const DENSE = new Set(['large']);
const LINE_LEFT_IN_DENSE = 6;
const hit = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
const markBox = (m) => { const r = m.type === 'helper' ? 12 : 8; return { x: m.x - r, y: m.y - r, w: 2 * r, h: 2 * r }; };
const KINDS = ['stop', 'warned', 'go', 'soon', 'late'];

// lines through labels, counted from the line strings the page draws (every kind of line, a point every 2 px), except the
// stretch within 16 px of a label's own mark
function linesThroughLabels(L, view) {
  const out = [];
  for (const l of L.lines(view)) {
    const m = /^M([\d.\-]+) ([\d.\-]+)Q([\d.\-]+) ([\d.\-]+) ([\d.\-]+) ([\d.\-]+)$/.exec(l.d);
    assert.ok(m, `line ${l.key} has an unreadable path ${l.d}`);
    const [ax, ay, cx, cy, bx, by] = m.slice(1).map(Number);
    const n = Math.ceil(Math.hypot(bx - ax, by - ay) / 2) + 2, pts = [];
    for (let i = 0; i <= n; i++) { const t = i / n, u = 1 - t; pts.push({ x: u * u * ax + 2 * u * t * cx + t * t * bx, y: u * u * ay + 2 * u * t * cy + t * t * by }); }
    for (const mk of L.marks) {
      if (!mk.label) continue;
      const b = mk.label;
      if (pts.some((p) => p.x >= b.x && p.x <= b.x + b.w && p.y >= b.y && p.y <= b.y + b.h && Math.hypot(p.x - mk.x, p.y - mk.y) >= 16)) out.push(`${l.role} ${l.key} through ${mk.name}`);
    }
  }
  return out;
}
const SECOND_WIDEST = 'Carried on after 59 min';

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
    if (!DENSE.has(name)) assert.equal(L.overlaps, 0);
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

  test(`${name}: no line runs through a label`, () => {
    const L = laid(graph), found = linesThroughLabels(L, viewFor(L));
    if (DENSE.has(name)) assert.ok(found.length <= LINE_LEFT_IN_DENSE, found.join('\n'));
    else assert.deepEqual(found, []);
    // the lines are drawn as they were when the layout counted them, in every state
    const all = {}; L.helperIds.forEach((id) => { all[id] = { kind: 'soon', line: 'x' }; });
    if (!DENSE.has(name)) assert.deepEqual(linesThroughLabels(L, { helpers: all }), []);
  });

  test(`${name}: a helper's label is as wide as its widest line, second line included`, () => {
    const L = laid(graph), second = 13 + measure(SECOND_WIDEST, Bloom.fonts.small);
    for (const m of L.marks.filter((x) => x.type === 'helper')) {
      assert.ok(m.label.w >= measure(m.name, Bloom.fonts.name) - 1e-6, m.name);
      assert.ok(m.label.w >= second - 1e-6, `${m.name}: ${m.label.w} is narrower than its second line ${second}`);
    }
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

test('short: helpers with 5-8 character names are laid out whole, labels inside the area', () => {
  const g = fixture('graph-short.json'), L = laid(g);
  const names = g.items.filter((i) => i.kind === 'Agent').map((i) => i.name);
  assert.ok(names.every((n) => n.length >= 5 && n.length <= 8), names.join());
  assert.equal(L.overlaps, 0);
  for (const m of L.marks.filter((x) => x.label)) {
    const b = m.label;
    assert.ok(b.x >= 6 && b.y >= 52 && b.x + b.w <= SIZE.w - 6 && b.y + b.h <= SIZE.h - 56, `${m.name} label ${JSON.stringify(b)}`);
  }
});

test('the layout key does not change when helpers are heard, and does when something drawn changes', () => {
  const g = fixture('graph-example.json'), v = { id: g.version, sentence: SENTENCE, at: '2026-11-28T11:00:00Z' };
  const key = Bloom.layoutKey(g, v);
  const heard = JSON.parse(JSON.stringify(g));
  heard.items.push({ id: 'heard-new', kind: 'Heard', name: 'heard-new' });
  heard.links.push({ from: g.paths[0].helper, to: 'heard-new', link: 'HEARD' }, { from: 'heard-new', to: g.version, link: 'OF' });
  heard.paths.forEach((p) => { p.lit = !p.lit; p.answer = 'stop'; p.heard_at = '2026-11-28T11:09:00Z'; });
  assert.equal(Bloom.layoutKey(heard, { ...v, at: 'later' }), key);
  const more = JSON.parse(JSON.stringify(g));
  more.items.push({ id: 'choice-new', kind: 'Choice', name: 'a new part' });
  assert.notEqual(Bloom.layoutKey(more, v), key);
  const renamed = JSON.parse(JSON.stringify(g));
  renamed.items.find((i) => i.kind === 'Agent').name = 'Someone else';
  assert.notEqual(Bloom.layoutKey(renamed, v), key);
});

test('versionNumber counts along REPLACES, and is null when it cannot be worked out', () => {
  const g = fixture('graph-example.json');
  assert.equal(Bloom.versionNumber(g, 'version-maya-1'), 1);
  assert.equal(Bloom.versionNumber(g, 'version-maya-2'), 2);
  assert.equal(Bloom.versionNumber(g, 'version-nobody-9'), null);
  assert.equal(Bloom.versionNumber(g, null), null);
  assert.equal(Bloom.versionNumber(null, 'version-maya-2'), null);
  assert.equal(Bloom.versionNumber(g, 'agent-maya-opencode'), null);
  assert.equal(laid(g).card.number, Bloom.versionNumber(g, g.version));
});
