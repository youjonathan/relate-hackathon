// How cleanly Bloom lays out the Graph, on 60 generated plan graphs, a few awkward ones and the three saved fixtures, at three sizes
// (node's own test runner: node --test tests/js/bloom_shapes.test.cjs). Each failing check names the seed, the size and the first
// offenders; `node tests/js/bloom_shapes.cjs <seed or awkward name>` prints a graph to look at, tools/bloom-stills draws it.
// BLOOM_SHAPES=N makes N generated graphs instead of 60 (the default keeps the run short on a busy laptop; 200 is a full sweep);
// BLOOM_SHARD=i/n takes every n-th case starting at i, so the cases can be split over several processes; BLOOM_SIZES=912x840,700x840
// picks the sizes.
// A ratchet: tests/js/bloom_shapes_baseline.json lists every check, shape and size that fails today (the first 30 generated graphs,
// the awkward ones and the fixtures, at the three sizes). Checks a, b1, b2, c and e fail on any failure that is not listed and print
// how many listed ones now pass, so they can be removed from the file; the list only gets shorter. Checks d (the same layout twice)
// and f (the processor time) are strict. BLOOM_PRINT_FAILS=1 prints every failing key, to rebuild the file.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const Bloom = require('../../src/gatekeeper/app/bloom.js');
const S = require('./bloom_shapes.cjs');

const COUNT = Number(process.env.BLOOM_SHAPES || 60);
const [SHARD, OF] = (process.env.BLOOM_SHARD || '0/1').split('/').map(Number);
const SIZES = process.env.BLOOM_SIZES ? process.env.BLOOM_SIZES.split(',').map((s) => { const [w, h] = s.split('x').map(Number); return { w, h }; }) : S.SIZES;
const CASES = S.shapes(COUNT, 1).concat(S.awkward(), S.fixtures()).filter((_, i) => i % OF === SHARD);
const SLOWEST_MS = 1500;
const BASELINE = new Set(JSON.parse(fs.readFileSync(path.join(__dirname, 'bloom_shapes_baseline.json'), 'utf8')).failing);
const keyOf = (id, c, size) => `${id}|${c.name}|${size.w}x${size.h}`;
const label = (c) => `${c.name} (seed ${c.seed == null ? 'fixture' : c.seed})`;

const memo = new Map();
function laid(c, size) {
  const key = `${c.name}@${size.w}x${size.h}`;
  if (!memo.has(key)) {
    const t = process.cpuUsage(), L = S.layoutOf(Bloom, c, size), used = process.cpuUsage(t);   // processor time, so a busy machine does not count
    memo.set(key, { L, ms: Math.round((used.user + used.system) / 1000), view: S.viewFor(L) });
  }
  return memo.get(key);
}

function crossingsOf(c, size) {   // worked out once for b1 and b2
  const m = laid(c, size);
  return m.crossings || (m.crossings = S.crossings(m.L, m.view));
}

// runs `check` on every case at every size; it returns a list of problems (empty when fine) or an object of such lists by kind
function sweep(check, { skip, id } = {}) {
  const fails = [], kinds = {}, shapes = new Set(), listed = [], fixed = [];
  let total = 0, skipped = 0;
  for (const c of CASES) {
    for (const size of SIZES) {
      if (skip && skip(c)) { skipped++; continue; }
      total++;
      let res = check(c, size);
      if (Array.isArray(res)) res = { all: res };
      const bad = Object.entries(res).filter(([, v]) => v.length);
      const key = id && keyOf(id, c, size);
      if (!bad.length) { if (id && BASELINE.has(key)) fixed.push(key); continue; }
      if (process.env.BLOOM_PRINT_FAILS && id) console.log(`FAILKEY ${key}`);
      if (id && BASELINE.has(key)) { listed.push(key); continue; }
      shapes.add(c.name);
      for (const [k] of bad) kinds[k] = (kinds[k] || 0) + 1;
      fails.push(`${label(c)} at ${size.w}x${size.h}: ` + bad.map(([k, v]) => `${k} ${v.length}: ${v.slice(0, 3).join('; ')}`).join(' | '));
    }
  }
  return { fails, kinds, shapes: shapes.size, total, skipped, listed: listed.length, fixed };
}
function expectClean(name, r) {
  const head = `${name}: FAILING cases=${r.fails.length} of ${r.total} shapes=${r.shapes} of ${CASES.length} skipped=${r.skipped} kinds=${JSON.stringify(r.kinds)}`;
  if (r.listed != null && (r.listed || r.fixed.length)) console.log(`${name}: ${r.listed} listed failures still fail; ${r.fixed.length} listed cases now pass${r.fixed.length ? ' (remove from bloom_shapes_baseline.json): ' + r.fixed.join(', ') : ''}`);
  assert.equal(r.fails.length, 0, head + '\n' + r.fails.slice(0, 5).join('\n'));
}

// ---- the generator itself ----

test('generator: the same seed gives the same graphs, and the graphs are in range and consistent', () => {
  assert.deepEqual(S.shapes(8, 3), S.shapes(8, 3));
  assert.notDeepEqual(S.shapes(8, 3), S.shapes(8, 4));
  const seen = { helpers: new Set(), parts: new Set(), names: [], words: new Set(), tasks: new Set(), files: 0, shared: 0, kinds: new Set() };
  for (const g of S.shapes(300, 2).concat(S.awkward())) {
    const of = (k) => g.items.filter((i) => i.kind === k);
    seen.helpers.add(of('Agent').length); seen.parts.add(of('Choice').length);
    for (const i of g.items.filter((x) => ['Agent', 'Choice', 'Work'].includes(x.kind))) seen.names.push(i.name.length);
    seen.words.add(g.sentence.split(' ').length);
    const byId = Object.fromEntries(g.items.map((i) => [i.id, i]));
    for (const c of of('Choice')) seen.tasks.add(g.links.filter((l) => l.link === 'SERVES' && l.to === c.id).length);
    seen.files += of('File').length;
    for (const f of of('File')) if (g.paths.filter((p) => p.path.items.some((i) => i.id === f.id)).length >= 2) seen.shared++;
    for (const p of g.paths) {
      const its = p.path.items, lks = p.path.links;
      assert.equal(lks.length, its.length - 1, `${g.name}: a path has one link between each two items`);
      assert.equal(its[0].id, g.version); assert.equal(its[its.length - 1].id, p.helper);
      lks.forEach((l, i) => {
        const ends = [its[i].id, its[i + 1].id];
        assert.ok(ends.includes(l.from) && ends.includes(l.to), `${g.name}: link ${l.link} does not join ${ends}`);
        assert.ok(g.links.some((x) => x.from === l.from && x.to === l.to && x.link === l.link), `${g.name}: path link ${l.link} ${l.from} ${l.to} is not in the graph's links`);
      });
      for (const it of its) assert.equal(byId[it.id].kind, it.kind);
    }
    for (const k of g.items.map((i) => i.kind)) seen.kinds.add(k);
    assert.ok(g.paths.every((p) => of('Agent').some((a) => a.id === p.helper)));
    assert.deepEqual(Object.keys(g.parts).sort(), of('Choice').map((c) => c.id).sort());
  }
  assert.ok(Math.min(...seen.helpers) === 1 && Math.max(...seen.helpers) === 16, [...seen.helpers].join());
  assert.ok(Math.min(...seen.parts) === 1 && Math.max(...seen.parts) === 14, [...seen.parts].join());
  assert.ok(Math.min(...seen.names) >= 4 && Math.max(...seen.names) <= 40, `${Math.min(...seen.names)}..${Math.max(...seen.names)}`);
  assert.ok(Math.min(...seen.words) >= 4 && Math.max(...seen.words) <= 20);
  assert.ok(seen.tasks.has(0) && seen.tasks.has(3) && Math.max(...seen.tasks) <= 3, [...seen.tasks].join());
  assert.ok(seen.files > 0 && seen.shared > 0, 'files shared between two paths');
});

test('generator: drawn-link counts match the lines the layout draws', () => {
  const bad = [];
  for (const c of CASES) {
    const { L, view } = laid(c, SIZES[0]);
    const n = L.lines(view).filter((l) => l.role !== 'half').length;
    if (n !== c.drawnEdges) bad.push(`${label(c)}: ${n} lines, ${c.drawnEdges} drawn links`);
  }
  assert.deepEqual(bad.slice(0, 5), []);
});

// ---- the checks ----

test('a: no label problems, nothing outside the frame, no overlaps', () => {
  expectClean('a', sweep((c, size) => {
    const { L, view } = laid(c, size);
    return { labels: S.labelProblems(L, view), frame: S.outOfFrame(L, size), overlaps: L.overlaps === 0 ? [] : [`L.overlaps is ${L.overlaps}`] };
  }, { id: 'a' }));
});

test('b1: a graph whose drawn links form a forest has no crossing', () => {
  expectClean('b1', sweep((c, size) => {
    const x = crossingsOf(c, size);
    return x.all === 0 ? [] : [`${x.all} crossings (${x.path} path, ${x.dim} with a dim line): ${x.pairs.slice(0, 2).join(', ')}`];
  }, { skip: (c) => !c.tree, id: 'b1' }));
});

test('b2: no graph has more crossings than links beyond a spanning forest', () => {
  expectClean('b2', sweep((c, size) => {
    const x = crossingsOf(c, size);
    return x.all <= c.extra ? [] : [`${x.all} crossings, extra ${c.extra}: ${x.pairs.slice(0, 2).join(', ')}`];
  }, { id: 'b2' }));
});

test('c: no path doubles back (each step goes outward, no curve comes nearer the centre than its inner end or crosses the card)', () => {
  expectClean('c', sweep((c, size) => S.doublesBack(laid(c, size).L, c), { skip: (c) => c.unavoidable.doublesBack, id: 'c' }));
});

test('d: the same graph laid out twice is the same', () => {
  const json = (L, view) => JSON.stringify({ marks: L.marks, card: L.card, furniture: L.furniture, lines: L.lines(view) });
  expectClean('d', sweep((c, size) => {
    const { L, view } = laid(c, size), again = S.layoutOf(Bloom, c, size);
    return json(L, view) === json(again, view) ? [] : ['two layouts differ'];
  }));
});

test('e: one more helper with its own path keeps the order of the marks round every ring', () => {
  expectClean('e', sweep((c, size) => {
    const { L } = laid(c, size), more = S.layoutOf(Bloom, S.withExtraHelper(c, c.seed || 1), size), bad = [];
    for (const [ring, ids] of Object.entries(S.orderOnRings(L))) {
      if (ids.length < 3) continue;
      const after = S.orderOf(more, ids);
      if (after.join() !== ids.join()) bad.push(`ring ${ring}: ${ids.join(' ')} became ${after.join(' ')}`);
    }
    return bad;
  }, { id: 'e' }));
});

test(`f: no single layout takes more than ${SLOWEST_MS} ms of processor time`, () => {
  const r = sweep((c, size) => { const ms = laid(c, size).ms; return ms <= SLOWEST_MS ? [] : [`${ms} ms`]; });
  const all = [...memo.values()].map((m) => m.ms).sort((a, b) => a - b);
  console.log(`f: layouts ${all.length}, median ${all[all.length >> 1]} ms, slowest ${all[all.length - 1]} ms`);
  expectClean('f', r);
});
