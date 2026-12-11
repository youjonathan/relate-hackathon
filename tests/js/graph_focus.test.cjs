// Neighbour lighting on the Graph (screen-graph.js): hover or select a node and it, its lines (and their tags) and the
// nodes at the other ends of those lines get class g-near while the wrapper has g-focus. Runs the real screen file in
// node against a made-up page and a made-up Bloom that draws the data-node / data-ends contract.
//   node --test tests/js/graph_focus.test.cjs
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs'), vm = require('vm'), path = require('path');

function makeNode(tag, attrs, parent) {
  const n = { tag, attrs: attrs || {}, parent: parent || null, classes: new Set(), listeners: {}, kids: [] };
  n.classList = {
    add: (c) => n.classes.add(c), remove: (c) => n.classes.delete(c), contains: (c) => n.classes.has(c),
  };
  n.getAttribute = (a) => (a in n.attrs ? n.attrs[a] : null);
  n.closest = (sel) => {
    const a = /^\[([\w-]+)\]$/.exec(sel)[1];
    for (let x = n; x; x = x.parent) if (a in x.attrs) return x;
    return null;
  };
  n.addEventListener = (t, f) => { (n.listeners[t] = n.listeners[t] || []).push(f); };
  n.querySelectorAll = (sel) => {
    const want = sel.split(',').map((s) => /^\[([\w-]+)\]$/.exec(s)[1]);
    const out = [];
    (function walk(x) { x.kids.forEach((k) => { if (want.some((a) => a in k.attrs)) out.push(k); walk(k); }); })(n);
    return out;
  };
  return n;
}

// The page: a screen container whose #ids are made-up elements; Bloom.render rebuilds the drawing in #gwrap.
function load() {
  const canvas = makeNode('div'), gwrap = makeNode('div'), props = makeNode('div'), toastbox = makeNode('div');
  const byId = { canvas, gwrap, props, toastbox };
  const el = { set innerHTML(v) {}, querySelector: (s) => byId[s.slice(1)], firstChild: null };
  let defs = {}, renders = 0, redraws = 0;
  const bloom = { render(g, d) {   // a new drawing every time: the elements are new, with no classes
    renders++;
    g.kids = []; g.classes.delete('g-focus');
    if (!d) return;
    const add = (tag, a) => g.kids.push(makeNode(tag, a, g));
    // card -- h1, card -- h2, h1 -- h3; h4 alone. Each mark has a label inside its group; each line a tag.
    ['card', 'h1', 'h2', 'h3', 'h4'].forEach((id) => {
      add('g', { 'data-node': id, 'data-helper': id === 'card' ? undefined : id });
      if (id === 'card') delete g.kids[g.kids.length - 1].attrs['data-helper'];
      const grp = g.kids[g.kids.length - 1];
      grp.kids.push(makeNode('text', {}, grp));
    });
    ['card h1', 'card h2', 'h1 h3'].forEach((e) => { add('path', { 'data-ends': e }); add('text', { 'data-ends': e }); });
    return { size: { w: 900, h: 800 }, scale: 1 };
  } };
  const App = {
    util: new Proxy({}, { get: () => () => '' }),
    screen: (n, d) => { defs[n] = d; },
    redraw: () => { redraws++; draw(); },
    switchOn: () => false, watch: () => ({ stop() {}, last: () => null }),
  };
  const win = { App, Bloom: bloom, addEventListener() {}, removeEventListener() {} };
  win.window = win;
  const ctx = { window: win, App, Bloom: bloom, console, Object, JSON, Math, String, Array, RegExp, encodeURIComponent };
  vm.createContext(ctx);
  const file = path.resolve(__dirname, '..', '..', 'src', 'gatekeeper', 'app', 'screen-graph.js');
  vm.runInContext(fs.readFileSync(file, 'utf8'), ctx, { filename: file });
  const def = defs.graph;
  def.mount(el);
  const rows = ['h1', 'h2', 'h3', 'h4'].map((h) => ({ kind: 'go', wait: null, path: { helper: h, name: h, answer: 'carry on', path: { items: [] } } }));
  const work = { rows, views: { h1: {}, h2: {}, h3: {}, h4: {} }, elapsed: null, lateAfterS: 60 };
  const dctx = { ver: { id: 'v', sentence: 's' }, graph: { parts: {} }, work, helpers: { helpers: [] } };
  function draw() { def.draw(el, dctx); }
  // draw() also builds the panel with the stubbed util; the panel is not what is tested here
  draw();
  return { gwrap, canvas, def, draw, el, stats: () => ({ renders, redraws }) };
}

const find = (g, sel, v) => g.kids.filter((k) => k.attrs[sel] === v);
function lit(g) {
  const out = [];
  g.kids.forEach((k) => { if (k.classes.has('g-near')) out.push((k.attrs['data-node'] || 'line:' + k.attrs['data-ends']) + (k.tag === 'text' ? '/tag' : '')); });
  return out.sort();
}
const over = (page, n) => page.gwrap.listeners.pointerover.forEach((f) => f({ target: n || page.gwrap }));
const leave = (page) => page.gwrap.listeners.pointerleave.forEach((f) => f({}));
const click = (page, n) => page.canvas.listeners.click.forEach((f) => f({
  target: { closest: (sel) => (sel.indexOf('[data-helper]') >= 0 && n && n.attrs['data-helper'] ? { getAttribute: () => n.attrs['data-helper'] }
    : sel.indexOf('.gcard') >= 0 && n && n.attrs['data-node'] === 'card' ? {} : null) } }));

test('no lighting until something is hovered', () => {
  const p = load();
  assert.strictEqual(p.gwrap.classes.has('g-focus'), false);
  assert.deepStrictEqual(lit(p.gwrap), []);
});

test('hover lights the node, its lines and tags and the nodes at their other ends, and nothing else', () => {
  const p = load();
  over(p, find(p.gwrap, 'data-node', 'h1')[0].kids[0]);   // its label, inside the group
  assert.strictEqual(p.gwrap.classes.has('g-focus'), true);
  assert.deepStrictEqual(lit(p.gwrap), ['card', 'h1', 'h3', 'line:card h1', 'line:card h1/tag', 'line:h1 h3', 'line:h1 h3/tag'].sort());
  assert.strictEqual(find(p.gwrap, 'data-node', 'h2')[0].classes.has('g-near'), false);
  assert.strictEqual(find(p.gwrap, 'data-node', 'h4')[0].classes.has('g-near'), false);
});

test('hovering the card lights the card and its direct links', () => {
  const p = load();
  over(p, find(p.gwrap, 'data-node', 'card')[0]);
  assert.deepStrictEqual(lit(p.gwrap), ['card', 'h1', 'h2', 'line:card h1', 'line:card h1/tag', 'line:card h2', 'line:card h2/tag'].sort());
});

test('leaving, or moving onto empty space, clears the lighting', () => {
  const p = load();
  over(p, find(p.gwrap, 'data-node', 'h2')[0]);
  assert.strictEqual(p.gwrap.classes.has('g-focus'), true);
  over(p, p.gwrap);
  assert.strictEqual(p.gwrap.classes.has('g-focus'), false);
  assert.deepStrictEqual(lit(p.gwrap), []);
  over(p, find(p.gwrap, 'data-node', 'h2')[0]);
  leave(p);
  assert.strictEqual(p.gwrap.classes.has('g-focus'), false);
  assert.deepStrictEqual(lit(p.gwrap), []);
});

test('a selection keeps its lighting; hover overrides it; leaving restores it', () => {
  const p = load();
  const h3 = find(p.gwrap, 'data-node', 'h3')[0];
  click(p, h3);   // selects helper h3 and redraws: a new drawing
  assert.ok(p.stats().redraws >= 1);
  assert.deepStrictEqual(lit(p.gwrap), ['h1', 'h3', 'line:h1 h3', 'line:h1 h3/tag']);
  assert.strictEqual(p.gwrap.classes.has('g-focus'), true);
  over(p, find(p.gwrap, 'data-node', 'h2')[0]);
  assert.deepStrictEqual(lit(p.gwrap), ['card', 'h2', 'line:card h2', 'line:card h2/tag']);
  leave(p);
  assert.deepStrictEqual(lit(p.gwrap), ['h1', 'h3', 'line:h1 h3', 'line:h1 h3/tag']);
  click(p, null);   // empty space: nothing selected
  assert.strictEqual(p.gwrap.classes.has('g-focus'), false);
  assert.deepStrictEqual(lit(p.gwrap), []);
});

test('the card selected lights the card and its links', () => {
  const p = load();
  click(p, find(p.gwrap, 'data-node', 'card')[0]);
  assert.deepStrictEqual(lit(p.gwrap), ['card', 'h1', 'h2', 'line:card h1', 'line:card h1/tag', 'line:card h2', 'line:card h2/tag'].sort());
});

test('a redraw while hovering keeps the lighting on the new elements', () => {
  const p = load();
  over(p, find(p.gwrap, 'data-node', 'h1')[0]);
  const before = p.stats().renders;
  p.draw();
  assert.ok(p.stats().renders > before);
  assert.strictEqual(p.gwrap.classes.has('g-focus'), true);
  assert.deepStrictEqual(lit(p.gwrap), ['card', 'h1', 'h3', 'line:card h1', 'line:card h1/tag', 'line:h1 h3', 'line:h1 h3/tag'].sort());
});

test('focus inside a mark (a focusable element in the drawing, if any) lights it like hover; focus out clears', () => {
  const p = load();
  p.gwrap.listeners.focusin.forEach((f) => f({ target: find(p.gwrap, 'data-node', 'h2')[0] }));
  assert.deepStrictEqual(lit(p.gwrap), ['card', 'h2', 'line:card h2', 'line:card h2/tag']);
  p.gwrap.listeners.focusout.forEach((f) => f({}));
  assert.deepStrictEqual(lit(p.gwrap), []);
});

test('touch pointers do not light', () => {
  const p = load();
  p.gwrap.listeners.pointerover.forEach((f) => f({ target: find(p.gwrap, 'data-node', 'h2')[0], pointerType: 'touch' }));
  assert.strictEqual(p.gwrap.classes.has('g-focus'), false);
});
