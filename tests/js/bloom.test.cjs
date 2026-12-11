// Bloom's pure layout ("fitted rings"), read on the example's real answer and on a larger graph (node's own test runner: node --test tests/js/bloom.test.cjs)
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const Bloom = require('../../src/gatekeeper/app/bloom.js');
const S = require('./bloom_shapes.cjs');

const fixture = (n) => JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'fixtures', n), 'utf8'));
const { measure } = require('./bloom_shapes.cjs');   // the page's font: its advances, measured in the bloom-stills page (comment in bloom_shapes.cjs)
const SIZE = { w: 912, h: 840 };
const SENTENCE = 'You paste earlier copies from the keyboard, not from an app.';

// the large graph is the dense stress case (12 helpers, 20 parts, names of 40 characters): what it still shows is held by the
// RATCHET table below, which may only go down
const cases = [['example', fixture('graph-example.json')], ['short', fixture('graph-short.json')], ['large', fixture('graph-large.json')]];
const DENSE = new Set(['large']);
const hit = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
const markBox = (m) => { const r = m.r; return { x: m.x - r, y: m.y - r, w: 2 * r, h: 2 * r }; };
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
const SECOND_WIDEST = 'Heard it, carried on after 59 min';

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
  test(`${name}: every helper is on the outer ring, a circle round the card`, () => {
    const L = laid(graph), c = L.center, s = L.scale;
    const helpers = L.marks.filter((m) => m.type === 'helper');
    assert.equal(helpers.length, graph.items.filter((i) => i.kind === 'Agent').length);
    for (const h of helpers) assert.ok(Math.abs(Math.hypot(h.x - c.x, h.y - c.y) - c.rx * s) < 1, `${h.name} is off the ring`);
    assert.equal(c.rx, c.ry, 'the rings are circles');
    for (const m of L.marks.filter((x) => x.type !== 'helper')) assert.ok(Math.hypot(m.x - c.x, m.y - c.y) < c.rx * s - 1, `${m.name} is outside the helpers' ring`);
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
    else assert.ok(L.hard <= RATCHET[name][sizeKey(SIZE)].hard, `overlaps of every kind but lines through labels: ${L.hard}`);   // the dense plan keeps what its ratchet says
    const labelled = L.marks.filter((m) => m.label);
    const inside = (b) => b.x >= 0 && b.y >= 0 && b.x + b.w <= SIZE.w && b.y + b.h <= SIZE.h;
    const insideMargins = (b) => b.x >= 6 && b.y >= 52 && b.x + b.w <= SIZE.w - 6 && b.y + b.h <= SIZE.h - 56;   // the same margins the ratchet's `margin` counts
    assert.ok(inside(L.card), 'card');
    const bad = [], edgeBad = [];
    labelled.forEach((a, i) => {
      if (!insideMargins(a.label)) edgeBad.push(`label of ${a.name} outside the margins`);
      if (hit(a.label, L.card)) bad.push(`${a.name} covers the card`);
      for (const m of L.marks) if (m !== a && hit(a.label, markBox(m))) bad.push(`${a.name} covers the mark of ${m.name}`);
      for (const f of L.furniture) if (hit(a.label, f)) bad.push(`${a.name} covers "${f.text}"`);
      labelled.slice(i + 1).forEach((b) => { if (hit(a.label, b.label)) bad.push(`${a.name} overlaps ${b.name}`); });
    });
    for (const m of L.marks) {
      assert.ok(inside(markBox(m)), `${m.name} outside the area`);
      assert.ok(!hit(markBox(m), L.card), `${m.name} sits on the card`);
    }
    if (DENSE.has(name)) assert.ok(edgeBad.length <= RATCHET[name][sizeKey(SIZE)].margin, `${edgeBad.length} labels outside the margins, at most ${RATCHET[name][sizeKey(SIZE)].margin}\n${edgeBad.join('\n')}`);   // like with like: the margins the ratchet counts
    else assert.deepEqual(edgeBad, []);
    if (DENSE.has(name)) assert.ok(bad.length <= RATCHET[name][sizeKey(SIZE)].cover, `${bad.length} labels over another label, a mark, the card or a tag\n${bad.join('\n')}`);
    else assert.deepEqual(bad, []);
  });

  test(`${name}: no line runs through a label`, () => {
    const L = laid(graph), found = linesThroughLabels(L, viewFor(L));
    if (DENSE.has(name)) {   // the ratchet says how many lines may still pass through a label at this size; it only goes down
      const max = RATCHET[name][sizeKey(SIZE)], bright = found.filter((f) => !f.startsWith('dim '));
      assert.ok(bright.length <= max.bright, bright.join('\n'));
      assert.ok(found.length - bright.length <= max.dim, found.join('\n'));
    }
    else assert.deepEqual(found, []);
    // the lines are drawn as they were when the layout counted them, in every state
    const all = {}; L.helperIds.forEach((id) => { all[id] = { kind: 'soon', line: 'x' }; });
    if (!DENSE.has(name)) assert.deepEqual(linesThroughLabels(L, { helpers: all }), []);
  });

  test(`${name}: a helper's label is as wide as its widest line, second line included`, () => {
    const L = laid(graph), second = 13 + measure(SECOND_WIDEST, Bloom.fonts.small);
    for (const m of L.marks.filter((x) => x.type === 'helper')) {
      assert.ok(m.label.w >= measure(m.label.text, Bloom.fonts.name) - 1e-6, m.name);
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

test('example: every mark has a label beside it, a task named like its part too; a lone version is v1', () => {
  const g = fixture('graph-example.json');
  const L = laid(g);
  for (const m of L.marks) assert.ok(m.label, `${m.name} has a label`);
  assert.deepEqual(L.marks.filter((x) => x.type === 'task').map((m) => m.label.text).sort(), ['Account sign-in', 'Copy alerts', 'History', 'Laptop link', 'Pin search', 'Pins', 'Sign-in button']);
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

test('a name wider than 168 px is cut with an ellipsis at a word, the whole name goes in the label\'s title', () => {
  for (const [name, graph] of cases) {
    const L = laid(graph);
    for (const m of L.marks.filter((x) => x.label)) {
      assert.ok(measure(m.label.text, Bloom.fonts.name) <= 168 + 1e-6, `${name}: ${m.name} is drawn as ${m.label.text}`);
      if (measure(m.name, Bloom.fonts.name) <= 168) assert.equal(m.label.text, m.name);
      else {
        assert.ok(m.label.text.endsWith('\u2026') && m.name.startsWith(m.label.text.slice(0, -1)), `${name}: ${m.name} is drawn as ${m.label.text}`);
        assert.ok(m.name.length > m.label.text.length - 1);
      }
    }
  }
  const dom = fakeDom();
  global.document = dom.document;
  global.document.createElement = (t) => { const n = new dom.Node(t); if (t === 'canvas') n.getContext = () => ({ measureText: (s) => ({ width: s.length * 6 }) }); return n; };
  try {
    const g = fixture('graph-example.json'), wrap = new dom.Node('div'), long = 'A helper with a very long name that cannot fit its label';
    const id = g.items.find((i) => i.kind === 'Agent').id, renamed = JSON.parse(JSON.stringify(g));
    renamed.items.find((i) => i.id === id).name = long;
    const draw = (graph) => Bloom.render(wrap, { graph, version: { id: graph.version, sentence: SENTENCE }, view: { helpers: {}, focus: null, cardSelected: false, justSigned: false }, reducedMotion: true });
    const label = () => wrap.all().find((n) => n.attrs['data-bloom'] === 'lb:' + id);
    draw(renamed);
    assert.equal(label().attrs.title, long);
    assert.ok(label().firstChild.firstChild.nodeValue.endsWith('\u2026'));
    assert.ok(label().firstChild.firstChild.nodeValue.length < long.length);
    draw(g);
    assert.equal(label().attrs.title, undefined);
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
    const heard = layer('core', 'heard'), waiting = layer('core', 'waiting'), late = layer('core', 'late');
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
    const core = lines(wrap, 'core');
    assert.equal(core.length, ids.length - 1);
    for (const c of core) assert.equal(c.attrs['stroke-opacity'], undefined, 'a heard helper\'s line is at full strength');
    const glows = wrap.querySelector('svg[data-bloom="glow"]').all().filter((n) => n.attrs.d);
    assert.equal(glows.length, wrap.querySelector('svg[data-bloom="core"]').all().filter((n) => n.attrs.d && n.attrs['stroke-dasharray'] === undefined).length, 'each solid line keeps its glow');
    for (const x of glows) assert.equal(String(x.attrs['stroke-opacity']), '0.4', 'a kept line\'s glow is a little dimmer');
    assert.equal(wrap.querySelector('svg[data-bloom="core"]').all().filter((n) => n.attrs['data-role'] === 'late').length, 1);
    assert.equal(wrap.all().filter((n) => /\bdim\b/.test(n.className || '') && /\bbh\b/.test(n.className)).length, 0);
    // a focus on a helper that has heard still quiets the others
    const wrap2 = run(ids[1]);
    for (const c of lines(wrap2, 'core')) if (c.attrs['data-helper'] !== ids[1]) assert.equal(String(c.attrs['stroke-opacity']), '0.4');
    // and its glow is only for the focused helper's solid lines: none under a core line a focus dims to 0.4
    const dimmed = wrap2.querySelector('svg[data-bloom="core"]').all().filter((n) => n.attrs.d && String(n.attrs['stroke-opacity']) === '0.4');
    const glows2 = wrap2.querySelector('svg[data-bloom="glow"]').all().filter((n) => n.attrs.d);
    assert.ok(dimmed.length > 0 && glows2.length > 0);
    for (const x of glows2) assert.ok(!dimmed.some((c) => c.attrs['data-ends'] === x.attrs['data-ends'] && c.attrs.d === x.attrs.d), 'no glow under a line the focus dims');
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

// ---------- the layout sits cleanly for any plan shape (docs/bloom.md, "Where things go") ----------

const SIZES = [{ w: 912, h: 840 }, { w: 700, h: 840 }, { w: 1280, h: 840 }];
const LINE_RE = /^M([\d.\-]+) ([\d.\-]+)Q([\d.\-]+) ([\d.\-]+) ([\d.\-]+) ([\d.\-]+)$/;
const DRAWN_ROLES = new Set(['route', 'heard', 'waiting', 'late', 'dim']);

// a plan written short: parts [id, name, state?], tasks [id, name, serves], helpers [id, name], paths [helperId, [stop ids; 'file:x' is a File]]
function plan({ parts = [], tasks = [], helpers = [], paths = [], extra = [] }) {
  const items = [{ id: 'v', kind: 'Version', name: 'v' }], links = [], state = {}, kindOf = { v: 'Version' };
  for (const [id, name, st, partOf] of parts) {
    items.push({ id, kind: 'Choice', name }); kindOf[id] = 'Choice'; state[id] = st || 'kept';
    links.push({ from: id, to: partOf || 'v', link: 'PART_OF' });
  }
  for (const [id, name, serves] of tasks) {
    items.push({ id, kind: 'Work', name }); kindOf[id] = 'Work';
    if (serves) links.push({ from: id, to: serves, link: 'SERVES' });
  }
  for (const [id, name] of helpers) { items.push({ id, kind: 'Agent', name }); kindOf[id] = 'Agent'; }
  const out = [];
  for (const [h, stops] of paths) {
    const its = [{ id: 'v', kind: 'Version' }], lks = [];
    let prev = 'v';
    for (const s of ['v'].concat(stops, [h]).slice(1)) {
      const file = s.startsWith('file:');
      const kind = file ? 'File' : kindOf[s];
      if (file && !items.some((i) => i.id === s)) items.push({ id: s, kind: 'File', name: s.slice(5) });
      const pk = prev.startsWith('file:') ? 'File' : kindOf[prev];
      const link = file ? 'CHANGED' : kind === 'Agent' ? 'TOOK' : kind === 'Work' ? (pk === 'Work' || pk === 'File' ? 'CHANGED' : 'SERVES') : (pk === 'Choice' ? 'NEEDS' : 'PART_OF');
      its.push({ id: s, kind }); lks.push({ from: prev, link, to: s });
      if (kind === 'Agent') links.push({ from: s, to: prev, link: 'TOOK' });
      prev = s;
    }
    out.push({ helper: h, lit: true, path: { items: its, links: lks } });
  }
  return { items, links: links.concat(extra), parts: state, paths: out, version: 'v' };
}
const nm = (p, i, n = 8) => `${p} ${i}`.padEnd(n, 'x');
const long = (s) => `${s} with a really long name for it`;
const R = [...Array(5).keys()];
const SHAPES = {
  'deep NEEDS chain of 5 parts': plan({
    parts: R.map((i) => [`p${i}`, `Chain part ${i + 1}`]), tasks: [['t', 'Chain task', 'p4']], helpers: [['h', 'chain-helper']],
    paths: [['h', ['p0', 'p1', 'p2', 'p3', 'p4', 't']]],
  }),
  'one part with 6 helpers': plan({
    parts: [['p', 'Busy part']], tasks: [...Array(6).keys()].map((i) => [`t${i}`, `Task ${i}`, 'p']), helpers: [...Array(6).keys()].map((i) => [`h${i}`, `helper-${i}`]),
    paths: [...Array(6).keys()].map((i) => [`h${i}`, ['p', `t${i}`]]),
  }),
  '16 helpers with long names': plan({
    parts: [...Array(4).keys()].map((i) => [`p${i}`, long(`Part ${i}`)]),
    tasks: [...Array(16).keys()].map((i) => [`t${i}`, long(`Task ${i}`), `p${i % 4}`]),
    helpers: [...Array(16).keys()].map((i) => [`h${i}`, long(`helper-${i}`)]),
    paths: [...Array(16).keys()].map((i) => [`h${i}`, [`p${i % 4}`, `t${i}`]]),
  }),
  'a helper with no path, parts on no path': plan({
    parts: [['p0', 'On a path'], ['p1', 'Free part one'], ['p2', 'Free part two'], ['p3', 'Free part three']],
    tasks: [['t0', 'Task', 'p0'], ['t1', 'Free task', 'p1']], helpers: [['h0', 'helper-a'], ['h1', 'helper-b'], ['h2', 'helper-c']],
    paths: [['h0', ['p0', 't0']], ['h1', ['p0', 't0']]],
    extra: [{ from: 'h2', to: 't1', link: 'TOOK' }],
  }),
  'two paths sharing a file': plan({
    parts: [['p0', 'First part'], ['p1', 'Second part']],
    tasks: [['t0', 'Task one', 'p0'], ['t1', 'Task two', 'p0'], ['t2', 'Task three', 'p1'], ['t3', 'Task four', 'p1']],
    helpers: [['h0', 'helper-a'], ['h1', 'helper-b']],
    paths: [['h0', ['p0', 't0', 'file:shared', 't1']], ['h1', ['p1', 't2', 'file:shared', 't3']]],
  }),
  'a sub-part under a dropped part': plan({
    parts: [['d', 'Dropped part', 'dropped'], ['s', 'Sub part', 'new', 'd'], ['k', 'Kept part']],
    tasks: [['t0', 'Sub task', 's'], ['t1', 'Kept task', 'k']], helpers: [['h0', 'helper-a'], ['h1', 'helper-b']],
    paths: [['h0', ['d', 's', 't0']], ['h1', ['k', 't1']]],
  }),
};
const TREE_SHAPED = new Set(['deep NEEDS chain of 5 parts', 'one part with 6 helpers', '16 helpers with long names', 'a helper with no path, parts on no path', 'a sub-part under a dropped part']);

function curves(L, view) {
  return L.lines(view).filter((l) => DRAWN_ROLES.has(l.role)).map((l) => {
    const m = LINE_RE.exec(l.d);
    assert.ok(m, `line ${l.key} has an unreadable path ${l.d}`);
    const [ax, ay, cx, cy, bx, by] = m.slice(1).map(Number), n = Math.ceil(Math.hypot(bx - ax, by - ay) / 2) + 2, pts = [];
    for (let i = 0; i <= n; i++) { const t = i / n, u = 1 - t; pts.push({ x: u * u * ax + 2 * u * t * cx + t * t * bx, y: u * u * ay + 2 * u * t * cy + t * t * by }); }
    return { key: l.key, role: l.role, a: { x: ax, y: ay }, b: { x: bx, y: by }, pts };
  });
}
// pairs of drawn lines that cross more than 6 px from an end of either
function crossingPairs(L, view) {
  const cs = curves(L, view), out = [], near = (p, c) => Math.hypot(p.x - c.a.x, p.y - c.a.y) <= 6 || Math.hypot(p.x - c.b.x, p.y - c.b.y) <= 6;
  for (let i = 0; i < cs.length; i++) for (let j = i + 1; j < cs.length; j++) {
    const A = cs[i], B = cs[j];
    let found = false;
    for (let a = 0; a < A.pts.length - 1 && !found; a++) for (let b = 0; b < B.pts.length - 1 && !found; b++) {
      const p = A.pts[a], p2 = A.pts[a + 1], q = B.pts[b], q2 = B.pts[b + 1];
      const rx = p2.x - p.x, ry = p2.y - p.y, sx = q2.x - q.x, sy = q2.y - q.y, den = rx * sy - ry * sx;
      if (Math.abs(den) < 1e-12) continue;
      const t = ((q.x - p.x) * sy - (q.y - p.y) * sx) / den, u = ((q.x - p.x) * ry - (q.y - p.y) * rx) / den;
      if (t < 0 || t > 1 || u < 0 || u > 1) continue;
      const x = { x: p.x + t * rx, y: p.y + t * ry };
      if (!near(x, A) && !near(x, B)) found = true;
    }
    if (found) out.push(`${A.key} x ${B.key}`);
  }
  return out;
}
// for each path: the normalised distance from the centre of each stop and the turn (degrees round the centre) of each step
function pathMoves(L, graph) {
  const at = new Map(L.marks.map((m) => [m.id, m])), c = L.center, s = L.scale, out = [];
  const dist = (p) => Math.hypot(p.x - c.x, p.y - c.y) / (c.rx * s);
  for (const p of graph.paths) {
    const stops = p.path.items.filter((i) => i.kind !== 'File' && (i.id === graph.version || at.has(i.id)));
    const pos = stops.map((i) => (i.id === graph.version ? { x: c.x, y: c.y, card: true } : at.get(i.id)));
    for (let i = 1; i < pos.length; i++) {
      const d0 = pos[i - 1].card ? 0 : dist(pos[i - 1]), d1 = dist(pos[i]);
      let turn = 0;
      if (!pos[i - 1].card) {
        const a0 = Math.atan2(pos[i - 1].y - c.y, pos[i - 1].x - c.x), a1 = Math.atan2(pos[i].y - c.y, pos[i].x - c.x);
        turn = Math.abs(((a1 - a0) * 180 / Math.PI + 540) % 360 - 180);
      }
      out.push({ helper: p.helper, from: stops[i - 1].id, to: stops[i].id, d0, d1, turn });
    }
  }
  return out;
}
// What the dense plans (the large fixture, and sixteen helpers with 40-character names) still show, as the most each category may
// count at each size. A ratchet: these numbers may only go down. The example and every other plan stay at zero. What remains is
// helper labels that cannot all stand clear when sixteen long names share one ring of 912 px, and a few lines through labels.
// `hard` is the layout's own count of overlaps of every kind but lines through labels; `margin` counts a label outside the drawing's margins, `cover` counts a label over another label,
// a mark, the card or a tag; `bright` counts route, heard, waiting and late lines through a label; `dim` counts dim ones.
// The numbers are the counts the fitted-rings layout measured on 2026-12-11 (BLOOM_PRINT=1 prints them); they were set for that layout and only go down.
const RATCHET = {
  large: { '912x840': { hard: 25, cover: 11, margin: 9, bright: 15, dim: 12, cross: 6 }, '700x840': { hard: 18, cover: 10, margin: 11, bright: 9, dim: 8, cross: 5 }, '1280x840': { hard: 16, cover: 11, margin: 0, bright: 15, dim: 12, cross: 6 } },
  '16 helpers with long names': { '912x840': { hard: 8, cover: 8, margin: 0, bright: 17, dim: 0, cross: 0 }, '700x840': { hard: 20, cover: 7, margin: 12, bright: 12, dim: 0, cross: 0 }, '1280x840': { hard: 8, cover: 8, margin: 0, bright: 17, dim: 0, cross: 0 } }
};
const sizeKey = (size) => `${size.w}x${size.h}`;
function clean(name, graph, size, tolerateLines = 0) {
  const L = Bloom.layout(graph, { id: graph.version, sentence: SENTENCE }, measure, size), tag = `${name} at ${size.w}x${size.h}`, max = RATCHET[name] && RATCHET[name][sizeKey(size)];
  if (!max) {
    if (tolerateLines) assert.equal(L.hard, 0, `${tag}: overlaps of every kind but lines through labels`);
    else assert.equal(L.overlaps, 0, `${tag}: overlaps`);
  }
  const bad = [], margin = [];
  const labelled = L.marks.filter((m) => m.label), inside = (b) => b.x >= 6 && b.y >= 52 && b.x + b.w <= size.w - 6 && b.y + b.h <= size.h - 56;
  labelled.forEach((a, i) => {
    if (!inside(a.label)) margin.push(`${a.name} label outside the margins`);
    if (hit(a.label, L.card)) bad.push(`${a.name} covers the card`);
    for (const m of L.marks) if (m !== a && hit(a.label, markBox(m))) bad.push(`${a.name} covers the mark of ${m.name}`);
    for (const f of L.furniture) if (hit(a.label, f)) bad.push(`${a.name} covers "${f.text}"`);
    labelled.slice(i + 1).forEach((b) => { if (hit(a.label, b.label)) bad.push(`${a.name} overlaps ${b.name}`); });
  });
  const through = linesThroughLabels(L, viewFor(L)), bright = through.filter((f) => !f.startsWith('dim ')), dim = through.length - bright.length;
  if (process.env.BLOOM_PRINT) console.log(JSON.stringify({ tag, hard: L.hard, cover: bad.length, margin: margin.length, bright: bright.length, dim }));
  if (max) {
    assert.ok(margin.length <= max.margin, `${tag}: ${margin.length} labels outside the margins, at most ${max.margin}\n${margin.join('\n')}`);
    assert.ok(L.hard <= max.hard, `${tag}: hard overlaps ${L.hard}, at most ${max.hard} (the ratchet only goes down)`);
    assert.ok(bad.length <= max.cover, `${tag}: ${bad.length} labels over another label, a mark, the card or a tag, at most ${max.cover}\n${bad.join('\n')}`);
    assert.ok(bright.length <= max.bright, `${tag}: ${bright.length} bright lines through labels, at most ${max.bright}\n${bright.join('\n')}`);
    assert.ok(dim <= max.dim, `${tag}: ${dim} dim lines through labels, at most ${max.dim}`);
    return L;
  }
  assert.deepEqual(margin.concat(bad), [], tag);
  if (tolerateLines) assert.deepEqual(bright, [], `${tag}: a bright line through a label`);
  assert.ok(through.length <= tolerateLines, `${tag}: ${through.join('; ')}`);
  return L;
}

for (const [name, graph] of [...cases, ...Object.entries(SHAPES)]) {
  const shapeless = DENSE.has(name);
  test(`${name}: lines do not cross, paths run outward without doubling back, nothing overlaps (three sizes)`, () => {
    for (const size of SIZES) {
      const L = clean(name, graph, size, 0), tag = `${name} at ${size.w}x${size.h}`;
      const view = viewFor(L), crossing = crossingPairs(L, view);
      if (process.env.BLOOM_PRINT) console.log(JSON.stringify({ tag, cross: crossing.length }));
      if (!shapeless) assert.deepEqual(crossing, [], `${tag}: lines cross`);
      else assert.ok(crossing.length <= RATCHET[name][sizeKey(size)].cross, `${tag}: ${crossing.length} crossings\n${crossing.join('\n')}`);
      // the lines never cross whatever state the helpers are in
      const waiting = {}; L.helperIds.forEach((id) => { waiting[id] = { kind: 'soon', line: 'x' }; });
      if (!shapeless) assert.deepEqual(crossingPairs(L, { helpers: waiting }), [], `${tag}: lines cross while waiting`);
      const moves = pathMoves(L, graph);
      assert.ok(moves.length > 0, tag);
      for (const mv of moves) {
        if (shapeless) continue;
        assert.ok(mv.d1 > mv.d0 + 1e-6, `${tag}: ${mv.helper} steps ${mv.from} -> ${mv.to} does not move outward (${mv.d0.toFixed(2)} -> ${mv.d1.toFixed(2)})`);
      }
      if (!shapeless) assert.deepEqual(S.doublesBack(L, graph), [], `${tag}: a path doubles back`);
    }
  });
}

test('the same plan laid out twice gives the same marks, labels and lines', () => {
  for (const [name, graph] of [...cases.slice(0, 2), ...Object.entries(SHAPES)]) {
    const a = Bloom.layout(graph, { id: graph.version, sentence: SENTENCE }, measure, SIZE), b = Bloom.layout(graph, { id: graph.version, sentence: SENTENCE }, measure, SIZE);
    assert.deepEqual(a.marks, b.marks, name);
    assert.deepEqual(a.lines({}), b.lines({}), name);
  }
});

test('adding a helper keeps the order of the other marks on each ring', () => {
  const base = SHAPES['a helper with no path, parts on no path'];
  const more = { ...base, items: base.items.concat([{ id: 'h9', kind: 'Agent', name: 'helper-new' }]) };
  const order = (g) => {
    const L = Bloom.layout(g, { id: g.version, sentence: SENTENCE }, measure, SIZE), by = {};
    for (const m of L.marks) {
      const f = m.type === 'helper' ? 1 : Math.round(m.f * 1000), a = Math.atan2(m.y - L.center.y, m.x - L.center.x);
      (by[f] = by[f] || []).push({ id: m.id, a });
    }
    // rings are told apart by their rank (which ring), not by their fraction, which an arrangement may change
    return Object.fromEntries(Object.keys(by).sort((p, q) => p - q).map((f, k) => [k, by[f].sort((p, q) => p.a - q.a).map((e) => e.id).filter((id) => id !== 'h9')]));
  };
  const rotate = (ids) => { const k = ids.indexOf(ids.slice().sort()[0]); return ids.slice(k).concat(ids.slice(0, k)); };
  const before = order(base), after = order(more);
  for (const f of Object.keys(before)) assert.deepEqual(rotate(after[f]), rotate(before[f]), `ring ${f}`);
  // a helper added to the saved example keeps the others where they were in order too
  const g = fixture('graph-example.json'), g2 = { ...g, items: g.items.concat([{ id: 'agent-new', kind: 'Agent', name: 'new-helper' }]) };
  const o1 = order(g), o2 = Object.fromEntries(Object.entries(order(g2)).map(([f, l]) => [f, l.filter((id) => id !== 'agent-new')]));
  for (const f of Object.keys(o1)) assert.deepEqual(rotate(o2[f]), rotate(o1[f]), `example ring ${f}`);
});

test('adding a helper with its own path keeps the order of the existing marks on every ring (the example and two small trees)', () => {
  const tiny = (n) => { const g = SHAPES[n]; return { ...g, sentence: SENTENCE }; };
  const graphs = [['example', fixture('graph-example.json')], ['one part with 6 helpers', tiny('one part with 6 helpers')], ['a sub-part under a dropped part', tiny('a sub-part under a dropped part')]];
  // the crossing sweep swaps two siblings when the added helper's lines change which order crosses less; this list may only shrink
  // (its one entry, the example at 1280 x 840 seed 1, no longer happens)
  const KNOWN_SWAPS = [];
  const bad = [], swapped = new Set();
  for (const [name, g] of graphs) {
    for (const size of [SIZE, { w: 700, h: 840 }, { w: 1280, h: 840 }]) {
      const L = S.layoutOf(Bloom, g, size);
      for (const seed of [1, 2, 3]) {
        const graphMore = S.withExtraHelper(g, seed), more = S.layoutOf(Bloom, graphMore, size);
        assert.ok(more.marks.length > L.marks.length, `${name}: the extra helper was not added`);
        // a mark that was on no helper's path and is on the new helper's path moves to its path's place, and so do its descendants
        const was = new Set((g.paths || []).flatMap((p) => p.path.items.map((i) => i.id)));
        const moved = new Set(graphMore.paths.slice(-1)[0].path.items.map((i) => i.id).filter((id) => !was.has(id)));
        for (let grew = true; grew;) {
          grew = false;
          for (const l of graphMore.links) if (moved.has(l.to) && !moved.has(l.from) && !was.has(l.from) && l.link !== 'TOOK') { moved.add(l.from); grew = true; }
        }
        for (const [ring, all] of Object.entries(S.orderOnRings(L))) {
          const ids = S.orderOf(L, all.filter((id) => !moved.has(id)));
          if (ids.length < 3) continue;
          const after = S.orderOf(more, ids);
          if (after.join() === ids.join()) continue;
          const known = KNOWN_SWAPS.find((k) => k.name === name && k.w === size.w && k.h === size.h && k.seed === seed && k.ring === ring);
          const expected = known && ids.map((id) => (id === known.marks[0] ? known.marks[1] : id === known.marks[1] ? known.marks[0] : id));
          if (known && after.join() === expected.join()) swapped.add(KNOWN_SWAPS.indexOf(known));
          else bad.push(`${name} ${size.w}x${size.h} seed ${seed} ring ${ring}: ${ids.join(' ')} became ${after.join(' ')}`);
        }
      }
    }
  }
  assert.deepEqual(bad, []);
  assert.equal(swapped.size, KNOWN_SWAPS.length, 'a listed swap no longer happens: take it off the list');
});

test('a plan with parts on no path puts every part and task on a ring in its own order, helpers on the outer ring', () => {
  for (const [name, graph] of Object.entries(SHAPES)) {
    const L = Bloom.layout(graph, { id: graph.version, sentence: SENTENCE }, measure, SIZE), c = L.center;
    for (const m of L.marks.filter((x) => x.type === 'helper')) {
      assert.ok(Math.abs(Math.hypot(m.x - c.x, m.y - c.y) - c.rx * L.scale) < 1, `${name}: ${m.name} is off the ring`);
    }
    assert.ok(L.marks.every((m) => Number.isFinite(m.x) && Number.isFinite(m.y)), name);
  }
});

test('the large plan keeps to the layout\'s work budget', (t) => {
  const g = fixture('graph-large.json');
  for (const size of [SIZE, { w: 700, h: 840 }, { w: 1280, h: 840 }]) {
    const L = S.layoutOf(Bloom, g, size);
    if (L.work === undefined) return t.skip('the layout does not report its work count (L.work)');
    assert.ok(L.work <= S.WORK_MAX, `${size.w}x${size.h}: work ${L.work}, at most ${S.WORK_MAX}`);
  }
});

test('the large plan lays out in under 1.5 s (best of 3 after a warm-up, processor time)', () => {
  const g = fixture('graph-large.json');
  const ms = S.bestMs(() => Bloom.layout(g, { id: g.version, sentence: SENTENCE }, measure, SIZE));
  assert.ok(ms < 1500, `took ${ms} ms`);
});

// the Graph screen's drawing area at the film's windows (the properties panel is about 290 px wide, the Talk dock about 420):
// 1440 x 900 and 1920 x 1080 with the dock closed, and with it open
const FILM_AREAS = { '1440x900 dock closed': { w: 920, h: 840 }, '1920x1080 dock closed': { w: 1360, h: 1000 }, '1920x1080 dock open': { w: 960, h: 1000 }, '1440x900 dock open': { w: 490, h: 838 } };
test('the example at the film sizes: link tags clear of every other line and of the card, no knot of lines beside the card', () => {
  const g = fixture('graph-example.json');
  for (const [name, area] of Object.entries(FILM_AREAS)) {
    const a = Bloom.areaSize(area), L = S.layoutOf(Bloom, g, { w: a.w, h: a.h }), view = S.viewFor(L);
    assert.deepEqual(S.tagProblems(L, view), [], `${name}: tags`);
    assert.deepEqual(S.knotProblems(L, view), [], `${name}: knot`);
    assert.deepEqual(S.labelProblems(L, view), [], `${name}: labels`);
    assert.equal(S.crossings(L, view).all, 0, `${name}: crossings`);
  }
});

test('a link tag that has no clear place is not drawn and its words are the title of its curve', () => {
  const g = fixture('graph-example.json');
  for (const size of [{ w: 1280, h: 840 }, { w: 700, h: 1200 }, SIZE]) {
    const L = S.layoutOf(Bloom, g, size), view = S.viewFor(L), drawn = new Set(L.furniture.map((f) => f.text));
    const titled = L.lines(view).filter((l) => l.title).map((l) => l.title);
    for (const t of ['shares clipboard.py', 'needs']) assert.ok(drawn.has(t) !== titled.includes(t), `${t}: drawn or titled, not both and not neither`);
  }
});

// ---------- fitted rings: what the new look promises (docs/bloom.md) ----------

function withDom(fn) {
  const dom = fakeDom();
  global.document = dom.document;
  global.document.createElement = (t) => { const n = new dom.Node(t); if (t === 'canvas') n.getContext = () => ({ measureText: (s) => ({ width: s.length * 6 }) }); return n; };
  try { return fn(dom); } finally { delete global.document; }
}
function drawExample(dom, kinds) {
  const g = fixture('graph-example.json'), wrap = new dom.Node('div'), ids = g.paths.map((p) => p.helper);
  const helpers = Object.fromEntries(ids.map((h, i) => [h, { kind: kinds[i % kinds.length], line: 'x' }]));
  const out = Bloom.render(wrap, { graph: g, version: { id: g.version, sentence: SENTENCE }, view: { helpers, focus: null, cardSelected: false, justSigned: false }, reducedMotion: true });
  return { g, wrap, out, ids, helpers };
}
const OUTCOME = { stop: Bloom.colours.stop, warned: Bloom.colours.warned, go: Bloom.colours.go, soon: Bloom.colours.wait, late: Bloom.colours.late };
const smallPlan = () => plan({ parts: [['p', 'A part']], tasks: [['t', 'A task', 'p']], helpers: [['h', 'a-helper']], paths: [['h', ['p', 't']]] });

test('ring radius follows what sits on the ring: a small plan has small rings, whatever the room, and no ring is empty', () => {
  const small = smallPlan(), ex = fixture('graph-example.json');
  const radii = (g, size) => Bloom.layout(g, { id: g.version, sentence: SENTENCE }, measure, size).center.rx;
  const a = radii(small, { w: 700, h: 840 }), b = radii(small, { w: 1280, h: 840 }), c = radii(small, { w: 1280, h: 1200 });
  assert.equal(Math.round(a), Math.round(b), 'the same plan has the same rings in a wider room');
  assert.equal(Math.round(b), Math.round(c), 'and in a taller one');
  assert.ok(a < radii(ex, SIZE) - 20, `the small plan's outer ring (${a}) is smaller than the example's (${radii(ex, SIZE)})`);
  assert.ok(a < 260, `the small plan's outer ring is ${a}`);
  for (const [name, g] of [['example', ex], ['small', small], ['large', fixture('graph-large.json')]]) {
    const L = Bloom.layout(g, { id: g.version, sentence: SENTENCE }, measure, SIZE), used = new Set(L.marks.map((m) => m.ring));
    for (let k = 1; k <= L.model.rings; k++) assert.ok(used.has(k), `${name}: ring ${k} holds no mark`);
    assert.ok(L.model.R[1] < L.model.R[L.model.rings], name);
  }
  withDom((dom) => {
    const { wrap, g } = drawExample(dom, ['go']);
    const guides = wrap.querySelector('svg[data-bloom="ring"]').all();
    const kinds = new Set(Bloom.layout(g, { id: g.version, sentence: SENTENCE }, (t) => t.length * 6, { w: 880, h: 840 }).marks.map((m) => m.type));
    assert.equal(guides.length, kinds.size, 'one faint guide for each kind of mark that has marks');
  });
});

test('a label sits right beside its own dot, the same place every time: right of it on the right half, left of it on the left half, or on the other side when its own side has no clear place', () => {
  let flipped = 0, total = 0;
  for (const [name, graph] of cases) {
    const L = laid(graph), c = L.center;
    for (const m of L.marks.filter((x) => x.label)) {
      const b = m.label, own = m.x >= c.x ? 'R' : 'L';
      assert.ok(Math.abs(b.y + b.h / 2 - m.y) < 0.01, `${name}: ${m.name} is not centred on its dot`);
      total++; if (b.side !== own) flipped++;
      if (b.side === 'R') assert.ok(Math.abs(b.x - (m.x + m.r + 9)) < 0.01, `${name}: ${m.name} is ${b.x - m.x - m.r} px from its dot`);
      else { assert.equal(b.side, 'L', m.name); assert.ok(Math.abs(b.x + b.w - (m.x - m.r - 9)) < 0.01, `${name}: ${m.name} is not beside its dot`); }
    }
  }
  assert.ok(flipped <= total / 4, `${flipped} of ${total} labels are on the far side of their dot`);
  // the second line of a helper stands under its name: the box is two lines high
  const L = laid(cases[0][1]);
  for (const m of L.marks.filter((x) => x.type === 'helper')) assert.equal(m.label.h, 34);
});

test('dots are sized by how connected they are, in a few steps', () => {
  const L = laid(fixture('graph-example.json')), g = fixture('graph-example.json');
  const degree = (id) => new Set(g.links.filter((l) => (l.from === id || l.to === id)).map((l) => [l.from, l.to].sort().join())).size;
  const sizes = new Set(L.marks.filter((m) => m.type === 'part').map((m) => m.r));
  assert.ok(sizes.size >= 2 && sizes.size <= 4, [...sizes].join());
  for (const m of L.marks.filter((x) => x.type === 'part')) assert.ok([5, 6, 7, 8].includes(m.r), m.name);
  for (const m of L.marks.filter((x) => x.type === 'task')) assert.ok([4, 5, 6].includes(m.r), m.name);
  for (const m of L.marks.filter((x) => x.type === 'helper')) assert.equal(m.r, 12);
  const parts = L.marks.filter((x) => x.type === 'part').sort((a, b) => a.r - b.r);
  assert.ok(degree(parts[parts.length - 1].id) >= degree(parts[0].id), 'the more connected part is not the smaller dot');
});

test('glow: a path under every solid lit line, same d, colour and ends, none for dim or dashed lines, none takes a helper or the pointer', () => {
  withDom((dom) => {
    const { wrap } = drawExample(dom, ['stop', 'warned', 'go', 'soon', 'late']);
    const drawn = (n) => wrap.querySelector(`svg[data-bloom="${n}"]`).all().filter((x) => x.attrs.d);
    const glow = drawn('glow'), core = drawn('core');
    const solid = core.filter((x) => x.attrs['stroke-dasharray'] === undefined);
    assert.ok(solid.length > 5 && glow.length === solid.length, `${glow.length} glows for ${solid.length} solid lit lines`);
    for (const c of solid) {
      const gl = glow.filter((x) => x.attrs.d === c.attrs.d && x.attrs['data-ends'] === c.attrs['data-ends']);
      assert.equal(gl.length, 1, `one glow for ${c.attrs['data-ends']}`);
      assert.equal(gl[0].attrs.stroke, c.attrs.stroke);
      assert.equal(String(gl[0].attrs['stroke-width']), '6');
      assert.equal(String(gl[0].attrs['stroke-opacity']), '0.7');
    }
    for (const x of glow) {
      assert.equal(x.attrs['data-helper'], undefined); assert.equal(x.attrs['data-role'], undefined); assert.equal(x.attrs['pointer-events'], undefined);
      assert.equal(x.attrs['stroke-dasharray'], undefined);
    }
    const dimD = new Set(drawn('dim').map((x) => x.attrs.d));
    assert.ok(glow.every((x) => !dimD.has(x.attrs.d)), 'no glow under a dim link');
    for (const d of core.filter((x) => x.attrs['stroke-dasharray'] !== undefined)) assert.ok(!glow.some((x) => x.attrs.d === d.attrs.d && x.attrs['data-ends'] === d.attrs['data-ends'] && solid.every((c) => c.attrs.d !== d.attrs.d)), 'no glow under a dashed line');
  });
});

test('glow: focus then clear leaves one glow per solid full-strength line and no orphans', () => {
  withDom((dom) => {
    const g = fixture('graph-example.json'), wrap = new dom.Node('div'), ids = g.paths.map((p) => p.helper), kinds = ['stop', 'warned', 'go', 'soon', 'late'];
    const helpers = Object.fromEntries(ids.map((h, i) => [h, { kind: kinds[i % 5], line: 'x' }]));
    const draw = (focus) => Bloom.render(wrap, { graph: g, version: { id: g.version, sentence: SENTENCE }, view: { helpers, focus, cardSelected: false, justSigned: false }, reducedMotion: true });
    const drawn = (n) => wrap.querySelector(`svg[data-bloom="${n}"]`).all().filter((x) => x.attrs.d);
    draw(ids[0]); draw(ids[3]); draw(null);   // a heard helper, then a waiting one, then nothing in focus
    const glow = drawn('glow'), core = drawn('core');
    const solid = core.filter((x) => x.attrs['stroke-dasharray'] === undefined && x.attrs['stroke-opacity'] === undefined);
    assert.ok(solid.length > 5);
    for (const c of solid) assert.equal(glow.filter((x) => x.attrs.d === c.attrs.d && x.attrs['data-ends'] === c.attrs['data-ends']).length, 1, `one glow for ${c.attrs['data-ends']}`);
    assert.equal(glow.length, solid.length, 'no glow is left for a line that is gone, dashed or dimmed');
    for (const x of glow) assert.equal(String(x.attrs['stroke-opacity']), '0.7', 'every glow is back at full strength');
  });
});

test('glow: a waiting helper that turns heard fades its half line\'s glow out with the half line', () => {
  withDom((dom) => {
    const g = fixture('graph-example.json'), wrap = new dom.Node('div'), ids = g.paths.map((p) => p.helper);
    const anims = new Map();   // the fake DOM's animate does nothing: record what each element was asked to do
    dom.Node.prototype.animate = function (frames) { const a = { frames, onfinish: null, cancel() {} }; anims.set(this, a); return a; };
    const draw = (kind) => Bloom.render(wrap, { graph: g, version: { id: g.version, sentence: SENTENCE }, view: { helpers: Object.fromEntries(ids.map((h) => [h, { kind: h === ids[0] ? kind : 'go', line: 'x' }])), focus: null, cardSelected: false, justSigned: false }, reducedMotion: false });
    const layerOf = (n) => wrap.querySelector(`svg[data-bloom="${n}"]`);
    draw('soon');
    const half = layerOf('core').all().find((n) => n.attrs['data-helper'] === ids[0] && n.attrs['data-role'] === 'half');
    assert.ok(half, 'a waiting helper has a half line');
    const gl = layerOf('glow').all().find((n) => n.attrs.d === half.attrs.d && n.attrs['data-ends'] === half.attrs['data-ends']);
    assert.ok(gl, 'the half line has a glow');
    anims.clear();
    draw('go');
    for (const [name, el] of [['half line', half], ['its glow', gl]]) {
      const a = anims.get(el);
      assert.ok(a && a.frames.opacity && a.frames.opacity[1] === 0, `the ${name} fades out`);
      assert.ok(el.parentNode, `the ${name} stays until the fade ends`);
      a.onfinish();
      assert.equal(el.parentNode, null, `the ${name} is removed when the fade ends`);
    }
  });
});

test('every link is one thin line style; colour is the outcome of the helpers on its route', () => {
  const kinds = ['stop', 'warned', 'go', 'soon', 'late'];
  withDom((dom) => {
    const { wrap, g, ids } = drawExample(dom, kinds);
    const paths = ['dim', 'core'].flatMap((n) => wrap.querySelector(`svg[data-bloom="${n}"]`).all().filter((x) => x.attrs.d));
    assert.ok(paths.length > 10);
    assert.deepEqual([...new Set(paths.map((n) => n.attrs['stroke-width']))], [String(1.6)], 'one stroke width');
    assert.deepEqual(wrap.all().filter((n) => n.attrs.filter || /blur/.test(n.attrs.style || '')).map((n) => n.attrs['data-bloom']), ['glow'], 'only the glow layer is blurred');
    for (const n of wrap.querySelector('svg[data-bloom="dim"]').all().filter((x) => x.attrs.d)) assert.equal(n.attrs.stroke, Bloom.colours.dim);
    const lastOf = (id) => wrap.querySelector('svg[data-bloom="core"]').all().find((n) => n.attrs['data-helper'] === id && ['heard', 'waiting', 'late'].includes(n.attrs['data-role']));
    ids.forEach((id, i) => {
      const k = kinds[i], n = lastOf(id);
      assert.equal(n.attrs.stroke, OUTCOME[k], `${id} (${k})`);
      assert.equal(n.attrs['stroke-dasharray'] !== undefined, k === 'soon' || k === 'late', `${id}: dashed only when it cannot hear or is late`);
    });
    // a step several helpers share takes the strongest colour: the card to Account sign-in is walked by a warned, a go and a waiting helper (paths 1, 2 and 3 of the fixture)
    const step = wrap.querySelector('svg[data-bloom="core"]').all().find((n) => n.attrs['data-ends'] && n.attrs['data-ends'].startsWith('card ') && n.attrs['data-ends'].endsWith('choice-jonathan-accountsignin'));
    assert.equal(step.attrs.stroke, Bloom.colours.warned);
    void g;
  });
});

test('every mark group, label and line carries data-node and data-ends for the neighbour lighting', () => {
  withDom((dom) => {
    const { wrap, g } = drawExample(dom, ['stop', 'warned', 'go', 'soon', 'late']);
    const ids = new Set(g.items.filter((i) => ['Choice', 'Work', 'Agent'].includes(i.kind)).map((i) => i.id)), all = wrap.all();
    const nodes = all.filter((n) => n.attrs['data-node']);
    for (const id of ids) {
      const mine = nodes.filter((n) => n.attrs['data-node'] === id).map((n) => n.attrs['data-bloom']);
      assert.ok(mine.includes('mk:' + id), `${id} has no mark with data-node`);
      const labelled = all.some((n) => n.attrs['data-bloom'] === 'lb:' + id);
      assert.equal(mine.includes('lb:' + id), labelled, `${id}: its label carries data-node`);
    }
    assert.ok(nodes.some((n) => n.attrs['data-node'] === 'card' && /gcard/.test(n.className)), 'the card is data-node="card"');
    for (const id of g.paths.map((p) => p.helper)) assert.ok(nodes.filter((n) => n.attrs['data-node'] === id && n.attrs['data-helper'] === id).length >= 2, `${id}: dot and label keep data-helper`);
    const valid = new Set([...ids, 'card']);
    const lines = ['dim', 'core'].flatMap((n) => wrap.querySelector(`svg[data-bloom="${n}"]`).all().filter((x) => x.attrs.d));
    for (const l of lines) {
      const ends = String(l.attrs['data-ends']).split(' ');
      assert.equal(ends.length, 2, l.attrs.d);
      for (const e of ends) assert.ok(valid.has(e), `${l.attrs['data-ends']}`);
    }
    const tags = all.filter((n) => /\bgtag\b/.test(n.className || ''));
    assert.ok(tags.length >= 1);
    for (const t of tags) assert.ok(lines.some((l) => l.attrs['data-ends'] === t.attrs['data-ends']), `${t.attrs['data-ends']}: a tag carries the data-ends of its own line`);
  });
});

test('link tags are small pills on their own line, words "shares <file>" and "needs"', () => {
  const g = fixture('graph-example.json'), L = S.layoutOf(Bloom, g, SIZE);
  const texts = L.furniture.map((f) => f.text).sort();
  assert.deepEqual(texts, ['needs', 'shares clipboard.py']);
  for (const f of L.furniture) {
    assert.equal(f.h, 18);
    assert.ok(f.own, `${f.text} has a line`);
    const q = L.model.segs[f.own].q, cx = f.x + f.w / 2, cy = f.y + f.h / 2;
    let best = 1e9;
    for (let i = 0; i <= 400; i++) { const t = i / 400, u = 1 - t, x = u * u * q.a.x + 2 * u * t * q.c.x + t * t * q.b.x, y = u * u * q.a.y + 2 * u * t * q.c.y + t * t * q.b.y; best = Math.min(best, Math.hypot(x - cx, y - cy)); }
    assert.ok(best < 1.5, `${f.text} is ${best.toFixed(1)} px off its own line`);
  }
});

test('the example at 912 x 840: no lit paths crossing, none doubling back, no tag on a crossing or touching the card, no label overlap, nothing out of frame', () => {
  const g = fixture('graph-example.json');
  for (const em of ['the page font']) {
    const L = Bloom.layout(g, { id: g.version, sentence: SENTENCE }, measure, SIZE), view = S.viewFor(L);
    assert.equal(L.overlaps, 0, `overlaps at ${em} em`);
    assert.equal(S.crossings(L, view).all, 0, `crossings at ${em} em`);
    assert.deepEqual(S.doublesBack(L, g), [], `doubling back at ${em} em`);
    assert.deepEqual(S.labelProblems(L, view), [], `labels at ${em} em`);
    assert.deepEqual(S.tagProblems(L, view), [], `tags at ${em} em`);
    assert.deepEqual(S.outOfFrame(L, SIZE), [], `out of frame at ${em} em`);
    for (const f of L.furniture) assert.ok(!hit(f, { x: L.card.x - 17, y: L.card.y - 17, w: L.card.w + 34, h: L.card.h + 34 }), `${f.text} touches the card`);
  }
});

test('the drawing is centred by its content and nothing in it is wider than its marks need', () => {
  const g = fixture('graph-example.json'), L = laid(g);
  const boxes = [L.card, ...L.marks.flatMap((m) => [markBox(m), m.label].filter(Boolean)), ...L.furniture];
  const x0 = Math.min(...boxes.map((b) => b.x)), x1 = Math.max(...boxes.map((b) => b.x + b.w)), y0 = Math.min(...boxes.map((b) => b.y)), y1 = Math.max(...boxes.map((b) => b.y + b.h));
  assert.ok(Math.abs((x0 + x1) / 2 - SIZE.w / 2) < 2, `the drawing's middle is ${(x0 + x1) / 2}`);
  assert.ok(Math.abs((y0 + y1) / 2 - (52 + SIZE.h - 56) / 2) < 2, `the drawing's middle is ${(y0 + y1) / 2} high`);
  assert.ok(x1 - x0 < SIZE.w - 12 && y1 - y0 < SIZE.h - 108);
});

test('the neighbour lighting style: g-focus on the drawing drops what is not g-near to 0.18 over 180 ms', () => {
  const css = fs.readFileSync(path.join(__dirname, '..', '..', 'src', 'gatekeeper', 'app', 'look.css'), 'utf8');
  assert.match(css, /\.gwrap\.g-focus[^{]*:not\(\.g-near\)\s*\{opacity:\.18\}/);
  assert.match(css, /transition:opacity 180ms/);
});

test('a helper second line of an hour or more (whole hours, up to "99 h") is no wider than the widest "59 min" form SECOND_LINES sizes for', () => {
  const appSrc = fs.readFileSync(path.join(__dirname, '..', '..', 'src', 'gatekeeper', 'app', 'app.js'), 'utf8');
  const leads = ['Heard it, stopped after ', 'Heard it, warned after ', 'Heard it, carried on after ', 'Not heard for '];   // the leads app.js worked() writes with a time
  for (const lead of leads) assert.ok(appSrc.includes("'" + lead + "'"), `app.js no longer writes the lead "${lead}"`);
  const small = Bloom.fonts.small;
  const widest = Math.max(...leads.map((l) => measure(l + '59 min', small)));
  for (const lead of leads) {
    for (let h = 1; h <= 99; h++) {
      const t = lead + h + ' h';
      assert.ok(measure(t, small) <= widest + 1e-6, `"${t}" is wider than the "59 min" forms (${measure(t, small)} > ${widest})`);
    }
    assert.ok(measure(lead + '>99 h', small) <= widest + 1e-6, `"${lead}>99 h" is wider than the "59 min" forms`);
  }
});
