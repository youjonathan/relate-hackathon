// The yardstick for the Graph screen's layout: a seeded generator of plan graphs (the /api/graph shape) and the functions that
// measure a Bloom layout (crossings, doubling back, labels, the frame, the order on each ring). docs/bloom.md says how the
// layout works; tools/bloom-stills draws these shapes; tests/js/bloom_shapes.test.cjs holds the checks.
const fs = require('node:fs');
const path = require('node:path');

const SENTENCE = 'You paste earlier copies from the keyboard, not from an app.';
const KINDS = ['stop', 'warned', 'go', 'soon', 'late'];
const SIZES = [{ w: 912, h: 840 }, { w: 700, h: 840 }, { w: 1280, h: 840 }];
const MARGIN = { x: 6, top: 52, bottom: 56 };
// The tests' stand-in for the page's text width: the advance of each character in Atkinson Hyperlegible Next 600 (as a fraction of the
// font size), summed, plus 5 per cent. The advances were measured with canvas measureText in the bloom-stills page (headless Chromium
// with the app's own font files) over every character of the 5848 label strings the saved plans, the awkward shapes and 60 seeded
// shapes make (names, second lines such as "Heard it, carried on after 59 min", tags, "dropped" and "new"). A flat per-character
// factor cannot follow the font: over those strings width / (chars * px) averages 0.49 but reaches 0.57 for the saved plans' labels of
// six characters or more and 0.65 for words of four or five, so a table is used. Summed, it is within -0.9 and +3.0 px of the real
// width of a string (kerning), so with the 5 per cent on top it is never narrower than the page.
const ADVANCE = (() => {
  const chars = " '(),-.0124579ABCDEFGHIKLMNOPQRSTUWYabcdefghijklmnopqrstuvwxy…", adv = '0.303 0.195 0.324 0.324 0.253 0.370 0.253 0.656 0.431 0.570 0.621 0.602 0.529 0.579 0.663 0.634 0.655 0.683 0.589 0.562 0.711 0.700 0.415 0.654 0.549 0.848 0.710 0.737 0.618 0.747 0.639 0.605 0.592 0.688 0.877 0.627 0.544 0.587 0.503 0.586 0.556 0.350 0.583 0.565 0.286 0.255 0.536 0.301 0.871 0.565 0.568 0.587 0.592 0.368 0.497 0.361 0.559 0.509 0.723 0.522 0.500 0.747'.split(' ').map(Number), t = {};
  [...chars].forEach((c, i) => { t[c] = adv[i]; });
  return t;
})();
const measure = (text, font) => [...text].reduce((w, c) => w + (ADVANCE[c] == null ? 0.6 : ADVANCE[c]), 0) * 1.05 * parseFloat(/(\d+(?:\.\d+)?)px/.exec(font)[1]);
const DRAWN = new Set(['Version', 'Choice', 'Work', 'Agent']);

const fixture = (n) => JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'fixtures', n), 'utf8'));

// ---------- seeded random ----------

function rng(seed) {
  let a = (seed >>> 0) + 0x9e3779b9;
  const next = () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  const r = {
    next,
    int: (lo, hi) => lo + Math.floor(next() * (hi - lo + 1)),
    pick: (list) => list[Math.floor(next() * list.length)],
    chance: (p) => next() < p,
    shuffle: (list) => { const out = list.slice(); for (let i = out.length - 1; i > 0; i--) { const j = Math.floor(next() * (i + 1)); [out[i], out[j]] = [out[j], out[i]]; } return out; }
  };
  return r;
}

const WORDS = ['saver', 'pins', 'history', 'keyboard', 'sync', 'queue', 'alerts', 'sign', 'in', 'laptop', 'link', 'search', 'copy', 'paste', 'row', 'store',
  'menu', 'shelf', 'filter', 'badge', 'export', 'import', 'cache', 'index', 'preview', 'label', 'sort', 'group', 'share', 'lock', 'theme', 'hotkey',
  'window', 'panel', 'toggle', 'limit', 'clear', 'undo', 'redo', 'tray', 'icon', 'sound', 'draft', 'merge', 'split', 'rename', 'backup', 'restore'];
const SENTENCE_WORDS = ['you', 'paste', 'earlier', 'copies', 'from', 'the', 'keyboard', 'and', 'the', 'menu', 'shows', 'each', 'one', 'with', 'a', 'preview', 'so',
  'nothing', 'gets', 'lost', 'when', 'a', 'window', 'closes', 'or', 'the', 'laptop', 'sleeps', 'for', 'a', 'while'];

function title(s) { return s.charAt(0).toUpperCase() + s.slice(1); }
function nameOf(r, len, slug) {
  for (let tries = 0; tries < 30; tries++) {
    let s = '';
    while (s.length < len) s += (s ? (slug ? '-' : ' ') : '') + r.pick(WORDS);
    s = s.slice(0, len).replace(/[ -]+$/, '');
    if (s.length >= Math.min(4, len)) return slug ? s : title(s);
  }
  return slug ? 'agent-x' : 'Part x';
}
function sentenceOf(r, words) {
  const w = [];
  for (let i = 0; i < words; i++) w.push(r.pick(SENTENCE_WORDS));
  return title(w.join(' ')) + '.';
}

// ---------- the generator ----------
// opts (all optional, each overrides the seeded draw): helpers, parts, tasks (per part), noPath (helpers with no path), fan (helpers
// through one part), needs (chance a sub-part hangs by NEEDS), top (chance a part is a top part), files (chance of a shared-file bend),
// sameName (chance a task is named like its part), nameLen [lo, hi], words, orphans (parts on no path)

function make(seed, name, o = {}) {
  const r = rng(seed);
  const nh = o.helpers != null ? o.helpers : r.int(1, 16);
  const np = o.parts != null ? o.parts : r.int(1, 14);
  const nameLen = o.nameLen || [4, 40];
  const used = new Set();
  const fresh = (slug) => {
    for (let i = 0; i < 40; i++) { const n = nameOf(r, r.int(nameLen[0], nameLen[1]), slug); if (!used.has(n.toLowerCase())) { used.add(n.toLowerCase()); return n; } }
    const n = nameOf(r, nameLen[1], slug).slice(0, nameLen[1] - 3) + '-' + used.size; used.add(n.toLowerCase()); return n;
  };
  const vid = `version-g-${seed}`;
  const items = [], links = [], parts = {}, byId = {};
  const add = (id, kind, nm) => { const it = { id, kind, name: nm }; items.push(it); byId[id] = it; return it; };
  const link = (from, to, kind) => { if (!links.some((l) => l.from === from && l.to === to && l.link === kind)) links.push({ from, link: kind, to }); };
  add(vid, 'Version', vid);
  if (r.chance(0.5)) { add(vid + '-old', 'Version', vid + '-old'); link(vid, vid + '-old', 'REPLACES'); }
  add('idea-g', 'Idea', 'idea-g');

  // parts: a forest; a sub-part hangs by PART_OF (up to 4 deep) or by NEEDS (chains)
  const P = [];
  const topChance = o.top != null ? o.top : 0.35, needsChance = o.needs != null ? o.needs : 0.35;
  for (let i = 0; i < np; i++) {
    const id = `choice-g-${i}`;
    const state = r.pick(['kept', 'kept', 'dropped', 'new']);
    const nm = fresh(false);
    add(id, 'Choice', nm); parts[id] = state;
    const p = { id, name: nm, state, tasks: [], parent: null, via: null, top: null, depth: 0, pdepth: 0 };
    const candidates = P.filter((q) => q.depth < 5);
    if (i > 0 && candidates.length && !r.chance(topChance)) {
      const q = r.pick(candidates);
      const viaNeeds = q.pdepth >= 4 || r.chance(needsChance);
      p.parent = q; p.via = viaNeeds ? 'NEEDS' : 'PART_OF'; p.depth = q.depth + 1; p.pdepth = q.pdepth + (viaNeeds ? 0 : 1);
      link(id, q.id, p.via);
    } else if (state === 'dropped') { p.top = { from: vid, link: 'DROPS', to: id }; link(vid, id, 'DROPS'); }
    else { p.top = { from: id, link: 'PART_OF', to: vid }; link(id, vid, 'PART_OF'); }
    P.push(p);
  }
  // tasks: 0 to 3 per part (a task serves one part), some named like their part
  const T = [];
  const sameName = o.sameName != null ? o.sameName : 0.25;
  for (const p of P) {
    const n = o.tasks != null ? o.tasks : r.int(0, 3);
    for (let k = 0; k < n; k++) {
      const id = `work-g-${T.length}`, nm = r.chance(sameName) ? p.name : fresh(false);
      add(id, 'Work', nm); link(id, p.id, 'SERVES');
      const t = { id, part: p, helpers: [] }; T.push(t); p.tasks.push(t);
    }
  }
  // helpers: those with a path take one task each; the rest have none
  const noPath = o.noPath != null ? Math.min(o.noPath, nh) : (r.chance(0.5) ? r.int(0, Math.floor(nh / 3)) : 0);
  const H = [];
  for (let i = 0; i < nh; i++) { const id = `agent-g-${i}`; add(id, 'Agent', fresh(true)); H.push({ id, hasPath: i >= noPath }); }
  const pathed = r.shuffle(H.filter((h) => h.hasPath));
  const fan = o.fan != null ? Math.min(o.fan, pathed.length) : (r.chance(0.3) ? r.int(2, 6) : 0);
  const fanPart = P.length ? r.pick(P) : null;
  const fileIds = ['file-g-a', 'file-g-b', 'file-g-c'].slice(0, r.int(1, 3));
  const fileChance = o.files != null ? o.files : 0.2;
  const orphanParts = new Set(o.orphans != null ? r.shuffle(P).slice(0, o.orphans) : (r.chance(0.5) ? r.shuffle(P).slice(0, r.int(1, Math.max(1, Math.floor(np / 3)))) : []));
  const live = P.filter((q) => !orphanParts.has(q)), reach = live.length ? live : P;
  const paths = [];
  pathed.forEach((h, i) => {
    const part = fan && i < fan && fanPart ? fanPart : r.pick(reach);
    let task = part.tasks.length ? r.pick(part.tasks) : null;
    if (!task) {
      const id = `work-g-${T.length}`, nm = r.chance(sameName) ? part.name : fresh(false);
      add(id, 'Work', nm); link(id, part.id, 'SERVES');
      task = { id, part, helpers: [] }; T.push(task); part.tasks.push(task);
    }
    const chain = [];
    for (let q = part; q; q = q.parent) chain.unshift(q);
    const pitems = [vid, ...chain.map((q) => q.id), task.id], plinks = [];
    plinks.push(Object.assign({}, chain[0].top));
    for (let k = 1; k < chain.length; k++) plinks.push({ from: chain[k].id, link: chain[k].via, to: chain[k - 1].id });
    plinks.push({ from: task.id, link: 'SERVES', to: part.id });
    let last = task;
    const others = T.filter((t) => t !== task);
    if (others.length && r.chance(fileChance)) {   // a File shared with another task: one curve with a bend
      const f = r.pick(fileIds), t2 = r.pick(others);
      if (!byId[f]) add(f, 'File', f);
      link(task.id, f, 'CHANGED'); link(t2.id, f, 'CHANGED');
      pitems.push(f, t2.id);
      plinks.push({ from: task.id, link: 'CHANGED', to: f }, { from: t2.id, link: 'CHANGED', to: f });
      last = t2;
    }
    pitems.push(h.id); plinks.push({ from: h.id, link: 'TOOK', to: last.id });
    link(h.id, last.id, 'TOOK'); last.helpers.push(h.id);
    const lit = r.chance(0.7), answer = lit ? r.pick(['stop', 'warning', 'carry on']) : 'warning';
    if (lit) { const hid = `heard-g-${i}`; add(hid, 'Heard', hid); link(h.id, hid, 'HEARD'); link(hid, vid, 'OF'); }
    paths.push({ answer, heard_at: lit ? '2026-11-28T11:02:07Z' : null, helper: h.id, lit, name: byId[h.id].name,
      path: { items: pitems.map((id) => ({ id, kind: byId[id].kind, name: byId[id].name })), links: plinks } });
  });
  // a helper with no path sometimes took a task nobody else did (a line on no path)
  H.filter((h) => !h.hasPath).forEach((h) => { if (T.length && r.chance(0.4)) { const t = r.pick(T); link(h.id, t.id, 'TOOK'); } });

  const sentence = sentenceOf(r, o.words != null ? o.words : r.int(4, 20));
  const graph = { coverage: 'made up', items, links, parts, paths, version: vid, sentence, name, seed };
  return Object.assign(graph, stats(graph));
}

// ---------- the drawn links of a graph (as bloom.js draws them) and what shape they make ----------

function drawnEdges(graph) {
  const items = {}; graph.items.forEach((i) => { items[i.id] = i; });
  const vid = typeof graph.version === 'string' ? graph.version : graph.version.id;
  const known = (id) => id === vid || (items[id] && DRAWN.has(items[id].kind) && items[id].kind !== 'Version');
  const edges = new Map();
  const put = (a, b) => { const k = [a, b].sort().join('|'); if (!edges.has(k)) edges.set(k, [a, b]); };
  for (const p of graph.paths || []) {
    const stops = ((p.path && p.path.items) || []).map((i) => (items[i.id] || i)).filter((i) => DRAWN.has(i.kind)).map((i) => i.id);
    for (let i = 1; i < stops.length; i++) if (known(stops[i - 1]) && known(stops[i])) put(stops[i - 1], stops[i]);
  }
  for (const l of graph.links) {
    const a = items[l.from], b = items[l.to];
    if (!a || !b || !DRAWN.has(a.kind) || !DRAWN.has(b.kind) || !known(l.from) || !known(l.to)) continue;
    put(l.from, l.to);
  }
  const nodes = graph.items.filter((i) => known(i.id)).map((i) => i.id);
  return { vid, nodes, edges: [...edges.values()] };
}

// whether the drawn links form a forest, and how many go beyond a spanning forest (the card counts as a node); and whether some
// check cannot be met by any drawing on rings
function stats(graph) {
  const { nodes, edges } = drawnEdges(graph);
  const up = {}; nodes.forEach((n) => { up[n] = n; });
  const find = (x) => { while (up[x] !== x) { up[x] = up[up[x]]; x = up[x]; } return x; };
  edges.forEach(([a, b]) => { up[find(a)] = find(b); });
  const comps = new Set(nodes.map(find)).size;
  const extra = edges.length - (nodes.length - comps);
  // each path steps outward (card, parts, task, helper): the steps of all paths together must not turn back on themselves, which
  // a shared File bend can force (one path goes task A to task B through the file, another task B to task A)
  const items = {}; graph.items.forEach((i) => { items[i.id] = i; });
  const next = {};
  for (const p of graph.paths || []) {
    const stops = p.path.items.filter((i) => i.kind !== 'File').map((i) => i.id);
    for (let i = 1; i < stops.length; i++) (next[stops[i - 1]] = next[stops[i - 1]] || new Set()).add(stops[i]);
  }
  const state = {};
  const cyc = (n) => {
    if (state[n] === 1) return true;
    if (state[n] === 2) return false;
    state[n] = 1;
    for (const m of next[n] || []) if (cyc(m)) return true;
    state[n] = 2;
    return false;
  };
  const cycle = Object.keys(next).some((n) => cyc(n));
  return { tree: extra === 0, extra, drawnEdges: edges.length, drawnNodes: nodes.length, unavoidable: { doublesBack: cycle } };
}

function shapes(count, seed = 1) {
  const out = [];
  for (let i = 0; i < count; i++) out.push(make(seed * 100003 + i, `s${seed}-${i}`));
  return out;
}

// named awkward shapes: each is a stress on one thing
function awkward() {
  return [
    make(9001, 'one-and-one', { helpers: 1, parts: 1, tasks: 1, noPath: 0, files: 0, orphans: 0 }),
    make(9002, 'fan-out-6', { helpers: 8, parts: 4, tasks: 1, fan: 6, noPath: 0, files: 0, orphans: 0, top: 0.6 }),
    make(9003, 'deep-needs-chain', { helpers: 6, parts: 8, tasks: 1, needs: 1, top: 0, noPath: 0, files: 0, orphans: 0 }),
    make(9004, 'deep-part-of', { helpers: 6, parts: 8, tasks: 1, needs: 0, top: 0, noPath: 0, files: 0, orphans: 0 }),
    make(9005, 'sixteen-helpers-fourteen-parts', { helpers: 16, parts: 14, tasks: 2, nameLen: [30, 40], words: 20 }),
    make(9006, 'tasks-named-like-parts', { helpers: 7, parts: 7, tasks: 2, sameName: 1, files: 0 }),
    make(9007, 'shared-files', { helpers: 10, parts: 6, tasks: 3, files: 0.9, noPath: 0 }),
    make(9008, 'no-paths', { helpers: 9, parts: 6, tasks: 2, noPath: 9 }),
    make(9009, 'short-names-many-orphans', { helpers: 12, parts: 14, tasks: 3, nameLen: [4, 6], orphans: 9, words: 4 }),
    make(9010, 'long-names-wide', { helpers: 14, parts: 10, tasks: 1, nameLen: [38, 40], words: 20, files: 0, noPath: 0 })
  ];
}

// the three saved fixtures, as cases
function fixtures() {
  return [['example', 'graph-example.json'], ['short', 'graph-short.json'], ['large', 'graph-large.json']].map(([name, file]) => {
    const g = fixture(file);
    return Object.assign(g, { sentence: SENTENCE, name }, stats(g));
  });
}

// the same graph with one more helper that has its own path: a new task under a part already there
function withExtraHelper(graph, seed = 1) {
  const g = JSON.parse(JSON.stringify(graph)), r = rng(seed + 77);
  const vid = typeof g.version === 'string' ? g.version : g.version.id;
  const choices = g.items.filter((i) => i.kind === 'Choice');
  if (!choices.length) return g;
  const part = r.pick(choices), n = g.items.length;
  const hid = `agent-extra-${n}`, tid = `work-extra-${n}`;
  const byId = Object.fromEntries(g.items.map((i) => [i.id, i]));
  g.items.push({ id: tid, kind: 'Work', name: 'Extra task ' + n }, { id: hid, kind: 'Agent', name: 'extra-helper' });
  g.links.push({ from: tid, link: 'SERVES', to: part.id }, { from: hid, link: 'TOOK', to: tid });
  // the part's own way from the version: take it from a path that already goes through the part, else from the links
  const old = (g.paths || []).find((p) => p.path.items.some((i) => i.id === part.id));
  let pi, pl;
  if (old) {
    const at = old.path.items.findIndex((i) => i.id === part.id);
    pi = old.path.items.slice(0, at + 1); pl = old.path.links.slice(0, at);
  } else {
    pi = [{ id: vid, kind: 'Version', name: vid }, { id: part.id, kind: 'Choice', name: part.name }];
    const l = g.links.find((x) => (x.from === vid && x.to === part.id) || (x.from === part.id && x.to === vid));
    pl = [l || { from: part.id, link: 'PART_OF', to: vid }];
  }
  g.paths.push({ answer: 'warning', heard_at: null, helper: hid, lit: false, name: 'extra-helper',
    path: { items: [...pi, { id: tid, kind: 'Work', name: 'Extra task ' + n }, { id: hid, kind: 'Agent', name: 'extra-helper' }],
      links: [...pl, { from: tid, link: 'SERVES', to: part.id }, { from: hid, link: 'TOOK', to: tid }] } });
  void byId;
  return g;
}

// ---------- layout and view, as tests/js/bloom.test.cjs makes them ----------

function layoutOf(Bloom, graph, size) {
  return Bloom.layout(graph, { id: typeof graph.version === 'string' ? graph.version : graph.version.id, sentence: graph.sentence || SENTENCE }, measure, size);
}
function viewFor(L) {
  const helpers = {};
  L.helperIds.forEach((id, i) => { helpers[id] = { kind: KINDS[i % KINDS.length], line: 'x' }; });
  return { helpers, focus: null, cardSelected: false, justSigned: false };
}

// ---------- measures ----------

const QUAD = /^M\s*(-?[\d.]+)[ ,]+(-?[\d.]+)\s*Q\s*(-?[\d.]+)[ ,]+(-?[\d.]+)[ ,]+(-?[\d.]+)[ ,]+(-?[\d.]+)$/;
function parseLine(l) {
  const m = QUAD.exec(l.d);
  if (!m) throw new Error(`line ${l.key} has an unreadable path ${l.d}`);
  const [ax, ay, cx, cy, bx, by] = m.slice(1).map(Number);
  return { ax, ay, cx, cy, bx, by };
}
// points along the quadratic, about `step` px apart
function polyline(q, step) {
  const n = Math.max(2, Math.ceil(Math.hypot(q.bx - q.ax, q.by - q.ay) * 1.15 / step) + 1), pts = [];
  for (let i = 0; i <= n; i++) {
    const t = i / n, u = 1 - t;
    pts.push({ x: u * u * q.ax + 2 * u * t * q.cx + t * t * q.bx, y: u * u * q.ay + 2 * u * t * q.cy + t * t * q.by });
  }
  return pts;
}
function segCross(p, p2, q, q2) {   // proper crossing of two segments; the point, or null
  const d1x = p2.x - p.x, d1y = p2.y - p.y, d2x = q2.x - q.x, d2y = q2.y - q.y, den = d1x * d2y - d1y * d2x;
  if (Math.abs(den) < 1e-12) return null;
  const t = ((q.x - p.x) * d2y - (q.y - p.y) * d2x) / den, u = ((q.x - p.x) * d1y - (q.y - p.y) * d1x) / den;
  if (t <= 0 || t >= 1 || u <= 0 || u >= 1) return null;
  return { x: p.x + t * d1x, y: p.y + t * d1y };
}
const bboxOf = (pts) => pts.reduce((b, p) => ({ x0: Math.min(b.x0, p.x), y0: Math.min(b.y0, p.y), x1: Math.max(b.x1, p.x), y1: Math.max(b.y1, p.y) }), { x0: 1e9, y0: 1e9, x1: -1e9, y1: -1e9 });

// pairs of drawn lines that cross at a point more than `clear` px from all four endpoints
function crossings(L, view, opts = {}) {
  const clear = opts.clear == null ? 6 : opts.clear, step = opts.step || 2;
  const ls = L.lines(view).filter((l) => l.role !== 'half').map((l) => {
    const q = parseLine(l), pts = polyline(q, step);
    return { key: l.key, role: l.role, q, pts, bb: bboxOf(pts), ends: [{ x: q.ax, y: q.ay }, { x: q.bx, y: q.by }] };
  });
  const out = { path: 0, dim: 0, all: 0, pairs: [] };
  for (let i = 0; i < ls.length; i++) {
    for (let j = i + 1; j < ls.length; j++) {
      const a = ls[i], b = ls[j];
      if (a.bb.x1 < b.bb.x0 || b.bb.x1 < a.bb.x0 || a.bb.y1 < b.bb.y0 || b.bb.y1 < a.bb.y0) continue;
      const ends = a.ends.concat(b.ends);
      let found = false;
      for (let s = 1; s < a.pts.length && !found; s++) {
        for (let t = 1; t < b.pts.length; t++) {
          const x = segCross(a.pts[s - 1], a.pts[s], b.pts[t - 1], b.pts[t]);
          if (x && ends.every((e) => Math.hypot(e.x - x.x, e.y - x.y) > clear)) { found = true; break; }
        }
      }
      if (!found) continue;
      out.all++;
      if (a.role === 'dim' || b.role === 'dim') out.dim++; else out.path++;
      out.pairs.push(`${a.key} x ${b.key}`);
    }
  }
  return out;
}

// a path doubles back when a stop's distance from the centre (normalised by the ellipse) does not increase, when a step's drawn curve
// comes nearer the centre than its inner end by more than 4 px, or when it passes through the card's box (a wide fan from a part is
// a long curve, not a doubling back, so there is no limit on the turn round the centre)
function doublesBack(L, graph, opts = {}) {
  const minGain = opts.minGain == null ? 0.005 : opts.minGain, near = opts.near == null ? 4 : opts.near;
  const rx = L.center.rx * L.scale, ry = L.center.ry * L.scale, cx = L.center.x, cy = L.center.y;
  const at = {}; L.marks.forEach((m) => { at[m.id] = m; });
  const vid = typeof graph.version === 'string' ? graph.version : graph.version.id;
  const segs = Object.values((L.model && L.model.segs) || {});
  const card = { x: L.card.x + 1, y: L.card.y + 1, w: L.card.w - 2, h: L.card.h - 2 };
  const out = [], mean = (rx + ry) / 2, away = (pt) => Math.hypot((pt.x - cx) / rx, (pt.y - cy) / ry) * mean;   // distance in the ellipse's own units, as px
  for (const p of graph.paths || []) {
    const stops = p.path.items.filter((i) => i.kind !== 'File').map((i) => i.id);
    let prev = null;
    for (const id of stops) {
      let cur;
      if (id === vid) cur = { id, e: 0 };
      else if (at[id]) { const dx = (at[id].x - cx) / rx, dy = (at[id].y - cy) / ry; cur = { id, e: dx * dx + dy * dy }; }
      else continue;
      if (prev) {
        if (cur.e < prev.e + minGain) out.push(`${p.helper}: ${prev.id} to ${id} does not go outward (${prev.e.toFixed(3)} to ${cur.e.toFixed(3)})`);
        const seg = segs.find((s) => (s.a === prev.id && s.b === id) || (s.a === id && s.b === prev.id));
        if (seg) {
          const q = { ax: seg.q.a.x, ay: seg.q.a.y, cx: seg.q.c.x, cy: seg.q.c.y, bx: seg.q.b.x, by: seg.q.b.y };
          const pts = polyline(q, 2);
          const innerEnd = seg.a === prev.id ? { x: q.ax, y: q.ay } : { x: q.bx, y: q.by };
          const d0 = away(innerEnd), nearest = Math.min(...pts.map(away));
          if (nearest < d0 - near) out.push(`${p.helper}: ${prev.id} to ${id} curves ${(d0 - nearest).toFixed(0)} px nearer the centre than its inner end`);
          if (pts.some((pt) => pt.x > card.x && pt.x < card.x + card.w && pt.y > card.y && pt.y < card.y + card.h)) out.push(`${p.helper}: ${prev.id} to ${id} passes through the card`);
        }
      }
      prev = cur;
    }
  }
  return out;
}

const hit = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
const markBox = (m) => { const r = m.type === 'helper' ? 12 : 8; return { x: m.x - r, y: m.y - r, w: 2 * r, h: 2 * r }; };

// label boxes on each other, on another mark, the card, a tag or a "needs" text, and lines through labels (the stretch within 16 px
// of a label's own mark does not count)
function labelProblems(L, view) {
  const out = [], labelled = L.marks.filter((m) => m.label);
  labelled.forEach((a, i) => {
    if (hit(a.label, L.card)) out.push(`${a.name} covers the card`);
    for (const m of L.marks) if (m !== a && hit(a.label, markBox(m))) out.push(`${a.name} covers the mark of ${m.name}`);
    for (const f of L.furniture) if (hit(a.label, f)) out.push(`${a.name} covers "${f.text}"`);
    labelled.slice(i + 1).forEach((b) => { if (hit(a.label, b.label)) out.push(`${a.name} overlaps ${b.name}`); });
  });
  for (const l of L.lines(view)) {
    const pts = polyline(parseLine(l), 2);
    for (const mk of labelled) {
      const b = mk.label;
      if (pts.some((p) => p.x >= b.x && p.x <= b.x + b.w && p.y >= b.y && p.y <= b.y + b.h && Math.hypot(p.x - mk.x, p.y - mk.y) >= 16)) out.push(`${l.role} ${l.key} through ${mk.name}`);
    }
  }
  return out.concat(tagProblems(L, view));
}

// distance from a point to a box (0 inside)
function boxGap(p, b) { const dx = Math.max(b.x - p.x, 0, p.x - (b.x + b.w)), dy = Math.max(b.y - p.y, 0, p.y - (b.y + b.h)); return Math.hypot(dx, dy); }
const TAG_LINE_GAP = 12, TAG_CARD_GAP = 16, KNOT_NEAR = 40;
// the link tags ("needs", "shares a file"): none within 12 px of a line other than its own curve and none within 16 px of the card (a
// tag with no clear place is not in L.furniture: its words are the `title` of its curve)
function tagProblems(L, view) {
  const out = [], lines = L.lines(view).filter((l) => l.role !== 'half').map((l) => ({ key: l.key, role: l.role, pts: polyline(parseLine(l), 2), q: parseLine(l) }));
  const cardBox = { x: L.card.x, y: L.card.y, w: L.card.w, h: L.card.h };
  for (const f of L.furniture) {
    const box = { x: f.x, y: f.y, w: f.w, h: f.h };
    if (hit(box, { x: cardBox.x - TAG_CARD_GAP, y: cardBox.y - TAG_CARD_GAP, w: cardBox.w + 2 * TAG_CARD_GAP, h: cardBox.h + 2 * TAG_CARD_GAP })) out.push(`"${f.text}" is within ${TAG_CARD_GAP} px of the card`);
    for (const l of lines) {
      if (f.own && l.key === f.own) continue;
      if (l.pts.some((p) => boxGap(p, box) < TAG_LINE_GAP)) out.push(`"${f.text}" is within ${TAG_LINE_GAP} px of ${l.role} ${l.key}`);
    }
  }
  return out;
}
// no knot beside the card: no two lines other than the card's own outgoing lines cross within 40 px of the card's box
function knotProblems(L, view) {
  const out = [], lines = L.lines(view).filter((l) => l.role !== 'half').map((l) => ({ key: l.key, role: l.role, pts: polyline(parseLine(l), 2), q: parseLine(l) }));
  const cardBox = { x: L.card.x, y: L.card.y, w: L.card.w, h: L.card.h };
  const outer = lines.filter((l) => {
    const e = [{ x: l.q.ax, y: l.q.ay }, { x: l.q.bx, y: l.q.by }];
    return !e.some((p) => boxGap(p, { x: cardBox.x - 12, y: cardBox.y - 12, w: cardBox.w + 24, h: cardBox.h + 24 }) === 0);
  });
  for (let i = 0; i < outer.length; i++) {
    for (let j = i + 1; j < outer.length; j++) {
      const a = outer[i].pts, b = outer[j].pts;
      let found = false;
      for (let s = 1; s < a.length && !found; s++) {
        for (let t = 1; t < b.length; t++) {
          const x = segCross(a[s - 1], a[s], b[t - 1], b[t]);
          if (x && boxGap(x, cardBox) < KNOT_NEAR) { found = true; break; }
        }
      }
      if (found) out.push(`${outer[i].key} crosses ${outer[j].key} within ${KNOT_NEAR} px of the card`);
    }
  }
  return out;
}

// anything outside the area minus the margins
function outOfFrame(L, size) {
  const x0 = MARGIN.x, x1 = size.w - MARGIN.x, y0 = MARGIN.top, y1 = size.h - MARGIN.bottom, out = [];
  const inside = (b) => b.x >= x0 && b.y >= y0 && b.x + b.w <= x1 && b.y + b.h <= y1;
  if (!inside(L.card)) out.push('the card');
  for (const m of L.marks) {
    if (!inside(markBox(m))) out.push(`mark ${m.name}`);
    if (m.label && !inside(m.label)) out.push(`label of ${m.name}`);
  }
  for (const f of L.furniture) if (!inside(f)) out.push(`"${f.text}"`);
  return out;
}

// the cyclic order of mark ids by angle round the centre, for each ring (marks at one distance fraction); each list starts at its smallest id
function angleOf(L, m) { return Math.atan2((m.y - L.center.y) / (L.center.ry * L.scale), (m.x - L.center.x) / (L.center.rx * L.scale)); }
function cyclic(ids) {
  if (!ids.length) return ids;
  const at = ids.indexOf(ids.slice().sort()[0]);
  return ids.slice(at).concat(ids.slice(0, at));
}
function orderOf(L, ids) {
  const set = new Set(ids), ms = L.marks.filter((m) => set.has(m.id));
  return cyclic(ms.sort((a, b) => angleOf(L, a) - angleOf(L, b)).map((m) => m.id));
}
function orderOnRings(L) {
  const rings = {};
  for (const m of L.marks) (rings[m.f.toFixed(3)] = rings[m.f.toFixed(3)] || []).push(m);
  const out = {};
  for (const k of Object.keys(rings).sort()) out[k] = orderOf(L, rings[k].map((m) => m.id));
  return out;
}

// the most search steps one layout may count (`L.work`); a strict count, so a slow machine cannot fail it. The largest measured over
// shapes(30), awkward() and fixtures() at 912x840, 700x840 and 1280x840 is 15217.4 (shape s1-8 at 700x840); the limit is that plus 15%,
// rounded up to a hundred
const WORK_MAX = 17500;
// processor time of `fn` in ms, best of `runs` after one warm-up run, so a cold start or a busy machine does not count
function bestMs(fn, runs = 3) {
  fn();
  let best = Infinity;
  for (let i = 0; i < runs; i++) {
    const t = process.cpuUsage();
    fn();
    const used = process.cpuUsage(t);
    best = Math.min(best, (used.user + used.system) / 1000);
  }
  return Math.round(best);
}

// the speed of this machine and this process right now: processor time in ms of two fixed loops, one of trigonometry and one of small
// objects and distances (about 310 ms together on a Modal container, 195 to 340 ms across containers). Nothing from Bloom runs in them,
// so a slower layout does not slow the calibration; of the loops tried (plain arithmetic, integer, allocation, pointer chasing, strings)
// these two follow the layout's own speed best from one container to the next
let calSink = 0;
function calibrationMs() {
  const t = process.cpuUsage();
  let x = 0, n = 0;
  for (let i = 0; i < 1.5e6; i++) x += Math.atan2(Math.sin(i), Math.cos(i * 0.5)) + Math.sqrt(i);
  for (let k = 0; k < 60; k++) {
    const pts = [];
    for (let i = 0; i < 4000; i++) pts.push({ x: Math.cos(i) * 300, y: Math.sin(i * 1.3) * 200 });
    let best = 0;
    for (let i = 0; i < pts.length; i += 3) for (let j = i + 1; j < Math.min(pts.length, i + 60); j++) {
      const d = Math.hypot(pts[i].x - pts[j].x, pts[i].y - pts[j].y);
      if (d > best) best = d;
    }
    n += best;
  }
  calSink += x + n;   // keeps the loops from being dropped
  const used = process.cpuUsage(t);
  return (used.user + used.system) / 1000;
}
// the calibration's ms on the reference machine: one where the layout of s1-19 at 1280x840 takes about 1700 ms. Across Modal containers
// that layout took 1220 to 2570 ms for a calibration of 250 to 400 ms, so the loops follow only about half of the difference; scaled,
// the layout comes out at 1300 to 2100 ms. The limit therefore guards against a large slowdown: a layout 50 percent slower fails on
// every container measured, one 30 percent slower on about half of them
const REFERENCE_CALIBRATION_MS = 265;
// processor time of `fn` in ms on the reference machine: after one warm-up run, `runs` timed runs, each scaled by the calibration run just
// before and just after it, and the median of those (the best of a few still moved by a tenth between runs of unchanged code)
function referenceMs(fn, runs = 5) {
  fn();
  calibrationMs();   // a first run to warm the loops up
  const scaled = [];
  let before = calibrationMs();
  for (let i = 0; i < runs; i++) {
    const t = process.cpuUsage();
    fn();
    const used = process.cpuUsage(t), after = calibrationMs();
    scaled.push(((used.user + used.system) / 1000) * REFERENCE_CALIBRATION_MS / ((before + after) / 2));
    before = after;
  }
  scaled.sort((a, b) => a - b);
  return Math.round(scaled[scaled.length >> 1]);
}

module.exports = {
  WORK_MAX, bestMs, calibrationMs, referenceMs,
  SENTENCE, KINDS, SIZES, MARGIN, measure, make, shapes, awkward, fixtures, withExtraHelper, stats, drawnEdges,
  layoutOf, viewFor, crossings, doublesBack, labelProblems, tagProblems, knotProblems, outOfFrame, orderOnRings, orderOf, markBox, rng
};

// `node bloom_shapes.cjs <seed> | <awkward name>` prints that graph as JSON (the stills tool reads it)
if (require.main === module) {
  const arg = process.argv[2];
  const found = /^\d+$/.test(arg || '') ? make(Number(arg), 'seed-' + arg) : awkward().find((g) => g.name === arg);
  if (!found) { console.error('no such shape: ' + arg + '; names: ' + awkward().map((g) => g.name).join(', ')); process.exit(2); }
  process.stdout.write(JSON.stringify(found));
}
