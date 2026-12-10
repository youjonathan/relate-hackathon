// Bloom's pure layout, read on the example's real answer and on a larger graph (node's own test runner: node --test tests/js/bloom.test.cjs)
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const Bloom = require('../../src/gatekeeper/app/bloom.js');

const fixture = (n) => JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'fixtures', n), 'utf8'));
const measure = (text, font) => text.length * 0.6 * parseFloat(/(\d+(?:\.\d+)?)px/.exec(font)[1]);
const SIZE = { w: 912, h: 840 };
const SENTENCE = 'You paste earlier copies from the keyboard, not from an app.';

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
const SECOND_WIDEST = 'Heard it, carried on after 99 h 59 min';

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
  const items = Object.fromEntries(g.items.map((i) => [i.id, i]));
  const serves = Object.fromEntries(g.links.filter((l) => l.link === 'SERVES').map((l) => [l.from, l.to]));
  const tasks = L.marks.filter((x) => x.type === 'task');
  for (const m of tasks) {   // only a task named exactly like its part goes without a label ("Pin search" under "Pins" keeps one)
    const same = items[serves[m.id]].name.trim().toLowerCase() === m.name.trim().toLowerCase();
    assert.equal(m.label === null, same, m.name);
  }
  assert.ok(tasks.some((m) => m.label === null) && tasks.some((m) => m.label !== null));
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
  assert.equal(Bloom.versionNumber(g, 'version-jonathan-1'), 1);
  assert.equal(Bloom.versionNumber(g, 'version-jonathan-2'), 2);
  assert.equal(Bloom.versionNumber(g, 'version-nobody-9'), null);
  assert.equal(Bloom.versionNumber(g, null), null);
  assert.equal(Bloom.versionNumber(null, 'version-jonathan-2'), null);
  assert.equal(Bloom.versionNumber(g, 'agent-jonathan-opencode'), null);
  assert.equal(laid(g).card.number, Bloom.versionNumber(g, g.version));
});

// ---- render against a small made-up page (no browser) ----
function fakeDom() {
  class Node {
    constructor(tag) { this.tag = tag; this.attrs = {}; this.childNodes = []; this.parentNode = null; this.nodeValue = null; this.className = ''; }
    get firstChild() { return this.childNodes[0] || null; }
    get lastChild() { return this.childNodes[this.childNodes.length - 1] || null; }
    setAttribute(k, v) { this.attrs[k] = String(v); }
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
    removeAttribute(k) { delete this.attrs[k]; }
    appendChild(c) { if (c.parentNode) c.parentNode.removeChild(c); c.parentNode = this; this.childNodes.push(c); return c; }
    removeChild(c) { this.childNodes = this.childNodes.filter((x) => x !== c); c.parentNode = null; return c; }
    set innerHTML(html) {   // only <span class="x"></span> nesting and text, which is all bloom.js writes
      this.childNodes.forEach((c) => { c.parentNode = null; }); this.childNodes = [];
      const stack = [this], re = /<span([^>]*)>|<\/span>|([^<]+)/g;
      let m;
      while ((m = re.exec(html))) {
        const top = stack[stack.length - 1];
        if (m[2] !== undefined) { const t = new Node('#text'); t.nodeValue = m[2]; top.appendChild(t); }
        else if (m[0] === '</span>') stack.pop();
        else { const s = new Node('span'), c = /class="([^"]*)"/.exec(m[1]); if (c) s.className = c[1]; top.appendChild(s); stack.push(s); }
      }
    }
    animate() { return { cancel() {}, onfinish: null }; }
    all(out = []) { this.childNodes.forEach((c) => { out.push(c); c.all(out); }); return out; }
    querySelector(sel) {
      const m = /^(\w+)\[data-bloom="([^"]+)"\]$/.exec(sel);
      return this.all().find((n) => n.tag === m[1] && n.attrs['data-bloom'] === m[2]) || null;
    }
  }
  return {
    Node,
    document: {
      createElement: (t) => new Node(t), createElementNS: (ns, t) => new Node(t), createTextNode: (v) => { const n = new Node('#text'); n.nodeValue = v; return n; },
    },
  };
}

test('render: a helper renamed between two renders gets its second line and dot class back', () => {
  const dom = fakeDom();
  global.document = dom.document;
  global.document.createElement = (t) => { const n = new dom.Node(t); if (t === 'canvas') n.getContext = () => ({ measureText: (s) => ({ width: s.length * 6 }) }); return n; };
  try {
    const g = fixture('graph-example.json'), wrap = new dom.Node('div');
    const id = g.items.find((i) => i.kind === 'Agent').id;
    const view = (line, kind) => ({ helpers: Object.fromEntries(g.paths.map((p) => [p.helper, { kind, line }])), focus: null, cardSelected: false, justSigned: false });
    const draw = (graph, line, kind) => Bloom.render(wrap, { graph, version: { id: graph.version, sentence: SENTENCE }, view: view(line, kind), reducedMotion: true });
    const label = () => wrap.all().find((n) => n.attrs['data-bloom'] === 'lb:' + id);
    const second = () => label().lastChild;
    const text = () => second().lastChild.nodeValue, dotClass = () => second().firstChild.className;
    draw(g, 'Heard it, stopped after 7 s', 'stop');
    assert.equal(text(), 'Heard it, stopped after 7 s');
    assert.equal(dotClass(), 'dot stop');
    const renamed = JSON.parse(JSON.stringify(g));
    renamed.items.find((i) => i.id === id).name = 'A new name';
    draw(renamed, 'Heard it, stopped after 7 s', 'stop');   // same second line and kind, new contents
    assert.equal(label().firstChild.firstChild.nodeValue, 'A new name');
    assert.equal(text(), 'Heard it, stopped after 7 s');
    assert.equal(dotClass(), 'dot stop');
    draw(renamed, 'Not heard for 40 s', 'late');
    assert.equal(text(), 'Not heard for 40 s');
    assert.equal(dotClass(), 'dot hollow attn');
  } finally { delete global.document; }
});

test('render: each helper line carries data-helper and data-role, one heard line per helper that has heard', () => {
  const dom = fakeDom();
  global.document = dom.document;
  global.document.createElement = (t) => { const n = new dom.Node(t); if (t === 'canvas') n.getContext = () => ({ measureText: (s) => ({ width: s.length * 6 }) }); return n; };
  try {
    const g = fixture('graph-example.json'), wrap = new dom.Node('div');
    const ids = g.paths.map((p) => p.helper), kinds = ['stop', 'warned', 'go', 'soon', 'late'];
    const helpers = Object.fromEntries(ids.map((h, i) => [h, { kind: kinds[i % 5], line: 'x' }]));
    const out = Bloom.render(wrap, { graph: g, version: { id: g.version, sentence: SENTENCE }, view: { helpers, focus: null, cardSelected: false, justSigned: false }, reducedMotion: true });
    const layer = (name, role) => wrap.querySelector(`svg[data-bloom="${name}"]`).all().filter((n) => n.attrs['data-role'] === role).map((n) => n.attrs['data-helper']);
    const heard = layer('core', 'heard'), waiting = layer('wait', 'waiting'), late = layer('late', 'late');
    assert.equal(heard.length, out.lit);
    assert.equal(waiting.length + late.length, out.dark);
    assert.equal(late.length, out.late);
    assert.equal(new Set([...heard, ...waiting, ...late]).size, ids.length);
  } finally { delete global.document; }
});

test('render: with a helper that has not heard in focus, the lines to helpers that have heard stay lit', () => {
  const dom = fakeDom();
  global.document = dom.document;
  global.document.createElement = (t) => { const n = new dom.Node(t); if (t === 'canvas') n.getContext = () => ({ measureText: (s) => ({ width: s.length * 6 }) }); return n; };
  try {
    const g = fixture('graph-example.json'), ids = g.paths.map((p) => p.helper);
    const lateId = ids[0];
    const run = (focus) => {
      const wrap = new dom.Node('div');
      const helpers = Object.fromEntries(ids.map((h) => [h, { kind: h === lateId ? 'late' : 'go', line: 'x' }]));
      Bloom.render(wrap, { graph: g, version: { id: g.version, sentence: SENTENCE }, view: { helpers, focus, cardSelected: false, justSigned: false }, reducedMotion: true });
      return wrap;
    };
    const lines = (wrap, layerName) => wrap.querySelector(`svg[data-bloom="${layerName}"]`).all().filter((n) => n.attrs['data-role'] === 'heard');
    const wrap = run(lateId);
    const core = lines(wrap, 'core'), glow = wrap.querySelector('svg[data-bloom="glow"]').all().filter((n) => n.attrs.stroke);
    assert.equal(core.length, ids.length - 1);
    for (const c of core) assert.equal(c.attrs['stroke-opacity'], undefined, 'a heard helper\'s line is at full strength');
    assert.ok(glow.length >= ids.length - 1, 'heard lines keep a glow');
    assert.equal(wrap.querySelector('svg[data-bloom="late"]').all().filter((n) => n.attrs['data-role'] === 'late').length, 1);
    assert.equal(wrap.all().filter((n) => /\bdim\b/.test(n.className || '') && /\bbh\b/.test(n.className)).length, 0);
    // a focus on a helper that has heard still quiets the others
    const wrap2 = run(ids[1]);
    for (const c of lines(wrap2, 'core')) if (c.attrs['data-helper'] !== ids[1]) assert.equal(String(c.attrs['stroke-opacity']), '0.5');
  } finally { delete global.document; }
});

// the drawing is laid out for the room it is given: a size handed in, rounded down to 40, never below 700 x 840 (taller when the room is narrower than 700); in a smaller room the screen shrinks it
test('areaSize: the design size with none given, the room rounded down to 40, the smallest layout size, and the scale that fits', () => {
  assert.deepEqual(Bloom.areaSize(null), { w: 912, h: 840, scale: 1 });
  assert.deepEqual(Bloom.areaSize({ w: 0, h: 500 }), { w: 912, h: 840, scale: 1 });
  assert.deepEqual(Bloom.areaSize({ w: 1100, h: 850 }), { w: 1080, h: 840, scale: 1 });
  const narrow = Bloom.areaSize({ w: 490, h: 840 });
  assert.equal(narrow.w, 700); assert.equal(narrow.h, 1200);   // as tall as the room is after the shrink
  assert.ok(Math.abs(narrow.scale - 0.7) < 1e-9);
  const short = Bloom.areaSize({ w: 1000, h: 500 });
  assert.equal(short.h, 840); assert.ok(Math.abs(short.scale - 500 / 840) < 1e-9);
});

test('the example lays out clear and inside the area at the smallest size and at a wide one', () => {
  for (const size of [{ w: 700, h: 840 }, { w: 700, h: 1200 }, { w: 1400, h: 840 }]) {
    const g = fixture('graph-example.json');
    const L = Bloom.layout(g, { id: g.version, sentence: SENTENCE }, measure, size);
    assert.equal(L.overlaps, 0, `${size.w}x${size.h}`);
    for (const m of L.marks) {
      for (const b of [markBox(m), m.label].filter(Boolean)) {
        assert.ok(b.x >= 0 && b.y >= 0 && b.x + b.w <= size.w && b.y + b.h <= size.h, `${m.name} inside ${size.w}x${size.h}`);
      }
    }
    assert.ok(L.card.x >= 0 && L.card.x + L.card.w <= size.w && L.card.y >= 0 && L.card.y + L.card.h <= size.h, 'the card inside');
  }
});
