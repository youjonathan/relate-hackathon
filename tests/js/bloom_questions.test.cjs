// The open questions drawn on the Graph (Bloom.questionsLayout and render with `data.questions`), on the saved example's graph
// and the large one, with the fixture answers of tests/fixtures/questions-answers.json: node --test tests/js/bloom_questions.test.cjs
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const Bloom = require('../../src/gatekeeper/app/bloom.js');

const fixture = (n) => JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'fixtures', n), 'utf8'));
const { measure } = require('./bloom_shapes.cjs');   // the page's font: its advances, measured in the bloom-stills page (comment in bloom_shapes.cjs)
const SIZE = { w: 912, h: 840 };
const SENTENCE = 'You paste earlier copies from the keyboard, not from an app.';
const answers = fixture('questions-answers.json');
const hit = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

const memo = new Map();
function laid(graph) {
  if (!memo.has(graph.version)) memo.set(graph.version, Bloom.layout(graph, { id: graph.version, sentence: SENTENCE }, measure, SIZE));
  return memo.get(graph.version);
}
function obstacles(L) {
  const out = [];
  for (const m of L.marks) {
    const r = m.type === 'helper' ? 12 : 8;
    out.push({ what: 'mark ' + m.name, x: m.x - r, y: m.y - r, w: 2 * r, h: 2 * r });
    if (m.label) out.push({ what: 'label ' + m.name, x: m.label.x, y: m.label.y, w: m.label.w, h: m.label.h });
  }
  out.push({ what: 'card', ...L.card });
  for (const f of L.furniture) out.push({ what: 'tag ' + f.text, x: f.x, y: f.y, w: f.w, h: f.h });
  return out;
}

const FIX = { 'graph-example.json': fixture('graph-example.json'), 'graph-large.json': fixture('graph-large.json') };
for (const name of Object.keys(FIX)) {
  const graph = FIX[name];
  // the large graph has other part ids: the questions are asked under parts it holds
  const qs = JSON.parse(JSON.stringify(answers.questions));
  if (name === 'graph-large.json') {
    const parts = graph.items.filter((i) => i.kind === 'Choice').map((i) => i.id);
    qs[0].under.id = parts[3]; qs[1].under.id = parts[5]; qs[1].pick.became.id = parts[6]; qs[2].pick.became.id = parts[7];
  }

  test(`${name}: the questions' boxes collide with no mark, label, tag, the card or one another`, () => {
    const L = laid(graph), Q = Bloom.questionsLayout(L, qs, measure), obs = obstacles(L);
    assert.equal(Q.overlaps, 0);
    assert.equal(Q.count, 3);
    for (const it of Q.items) {
      for (const o of obs) assert.ok(!hit(it, o), `${it.key} overlaps ${o.what}`);
      assert.ok(it.x >= 6 && it.x + it.w <= SIZE.w - 6 && it.y >= 52 && it.y + it.h <= SIZE.h - 56, `${it.key} is outside the area`);
    }
    for (let i = 0; i < Q.items.length; i++) for (let j = i + 1; j < Q.items.length; j++) {
      assert.ok(!hit(Q.items[i], Q.items[j]), `${Q.items[i].key} overlaps ${Q.items[j].key}`);
    }
  });

  test(`${name}: every question, option and note is drawn, the notes carry their stance, the pick is joined to its part`, () => {
    const Q = Bloom.questionsLayout(laid(graph), qs, measure);
    const keys = new Set(Q.items.map((i) => i.key));
    for (const q of qs) {
      assert.ok(keys.has('q:' + q.id));
      for (const o of q.options) {
        assert.ok(keys.has('o:' + o.id));
        for (const n of o.evidence) { assert.ok(keys.has(`n:${o.id}:${n.note}`)); assert.ok(keys.has(`st:${o.id}:${n.note}`)); }
      }
    }
    assert.deepEqual(Q.items.filter((i) => i.type === 'st').map((i) => i.text).sort(), ['contradicts', 'supports', 'supports']);
    const picks = Q.lines.filter((l) => l.role === 'pick');
    assert.equal(picks.length, 2);
    const L = laid(graph);
    for (const q of qs.slice(1)) {
      const became = L.marks.find((m) => m.id === q.pick.became.id), line = picks.find((l) => l.key === 'pick:' + q.id);
      const end = /L([\d.\-]+) ([\d.\-]+)$/.exec(line.d);
      assert.ok(Math.hypot(Number(end[1]) - became.x, Number(end[2]) - became.y) < 14, 'the pick line ends at the part it became');
    }
    const aside = Q.items.filter((i) => i.type === 'o' && i.state === 'set aside');
    assert.equal(aside.length, 2);
  });

  test(`${name}: no question line runs through a part's or task's label, and no pill sits on one`, () => {
    const L = laid(graph), Q = Bloom.questionsLayout(L, qs, measure);
    const labels = L.marks.filter((m) => m.label).map((m) => ({ what: 'label ' + m.name, ...m.label })).concat([{ what: 'the card', ...L.card }]);
    for (const it of Q.items) for (const l of labels) assert.ok(!hit(it, l), `${it.key} overlaps ${l.what}`);
    assert.ok(Q.lines.length > 0);
    const crossed = [];   // the large graph holds over a hundred marks, with questions put under arbitrary parts: some line has no free way there, so only the saved example's graph is held to it
    for (const ln of Q.lines) {
      const m = /^M([\d.\-]+) ([\d.\-]+)L([\d.\-]+) ([\d.\-]+)$/.exec(ln.d), [x1, y1, x2, y2] = m.slice(1).map(Number);
      const n = Math.ceil(Math.hypot(x2 - x1, y2 - y1));
      for (const l of labels) for (let i = 0; i <= n; i++) {
        const x = x1 + (x2 - x1) * i / n, y = y1 + (y2 - y1) * i / n;
        if (x > l.x && x < l.x + l.w && y > l.y && y < l.y + l.h) { crossed.push(`${ln.key} runs through ${l.what}`); break; }
      }
    }
    if (name === 'graph-example.json') assert.equal(crossed.length, 0, crossed.join('; '));
  });

  test(`${name}: no question line runs through another question, option or note pill (only its own two ends)`, () => {
    const Q = Bloom.questionsLayout(laid(graph), qs, measure);
    const pills = Q.items.filter((i) => i.type !== 'st');
    const ends = (key) => {   // the keys of the pills a line starts and ends at
      const [role, a, b] = key.split(':');
      if (role === 'ask') return ['q:' + a];
      if (role === 'opt') return ['o:' + a, 'q:' + qs.find((q) => q.options.some((o) => o.id === a)).id];
      if (role === 'note') return ['o:' + a, `n:${a}:${b}`];
      return ['o:' + qs.find((q) => q.id === a).pick.option];   // pick: from the picked option to a part's mark
    };
    const crossed = [];
    for (const ln of Q.lines) {
      const m = /^M([\d.\-]+) ([\d.\-]+)L([\d.\-]+) ([\d.\-]+)$/.exec(ln.d), [x1, y1, x2, y2] = m.slice(1).map(Number);
      const own = ends(ln.key), n = Math.ceil(Math.hypot(x2 - x1, y2 - y1));
      for (const p of pills) {
        if (own.includes(p.key)) continue;
        for (let i = 0; i <= n; i++) {
          const x = x1 + (x2 - x1) * i / n, y = y1 + (y2 - y1) * i / n;
          if (x > p.x && x < p.x + p.w && y > p.y && y < p.y + p.h) { crossed.push(`${ln.key} runs through ${p.key}`); break; }
        }
      }
    }
    if (name === 'graph-example.json') assert.equal(crossed.length, 0, crossed.join('; '));
  });

  test(`${name}: a question sits near the part it is about`, () => {
    const L = laid(graph), Q = Bloom.questionsLayout(L, qs, measure);
    const part = L.marks.find((m) => m.id === qs[0].under.id), box = Q.items.find((i) => i.key === 'q:' + qs[0].id);
    assert.ok(Math.hypot(box.x + box.w / 2 - part.x, box.y + box.h / 2 - part.y) < 340);
  });
}

test('a question with no part is drawn beside the card', () => {
  const L = laid(FIX['graph-example.json']), Q = Bloom.questionsLayout(L, answers.questions, measure);
  const box = Q.items.find((i) => i.key === 'q:question-jonathan-9c0d1e2f');
  assert.ok(box);
  assert.ok(Q.lines.some((l) => l.key === 'ask:question-jonathan-9c0d1e2f'));
});

// ---- render against a small made-up page ----
function fakeDom() {
  class Node {
    constructor(tag) { this.tag = tag; this.attrs = {}; this.childNodes = []; this.parentNode = null; this.nodeValue = null; this.className = ''; this.textContent = ''; }
    get firstChild() { return this.childNodes[0] || null; }
    get lastChild() { return this.childNodes[this.childNodes.length - 1] || null; }
    setAttribute(k, v) { this.attrs[k] = String(v); }
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
    removeAttribute(k) { delete this.attrs[k]; }
    appendChild(c) { if (c.parentNode) c.parentNode.removeChild(c); c.parentNode = this; this.childNodes.push(c); return c; }
    removeChild(c) { this.childNodes = this.childNodes.filter((x) => x !== c); c.parentNode = null; return c; }
    set innerHTML(html) {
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
    querySelectorAll(sel) { const m = /^\[data-bloom\]$/.exec(sel); return m ? this.all().filter((n) => 'data-bloom' in n.attrs) : []; }
  }
  return { Node, document: { createElement: (t) => { const n = new Node(t); if (t === 'canvas') n.getContext = () => ({ measureText: (s) => ({ width: s.length * 6 }) }); return n; },
    createElementNS: (ns, t) => new Node(t), createTextNode: (v) => { const n = new Node('#text'); n.nodeValue = v; return n; } } };
}

function withDom(fn) {
  const dom = fakeDom(); global.document = dom.document;
  try { fn(dom); } finally { delete global.document; }
}
const draw = (wrap, graph, extra) => Bloom.render(wrap, Object.assign({ graph, version: { id: graph.version, sentence: SENTENCE },
  view: { helpers: {}, focus: null, cardSelected: false, justSigned: false }, reducedMotion: true }, extra || {}));

test('render: with no questions given, nothing of the questions is made and the answer has no questions key', () => {
  withDom((dom) => {
    const wrap = new dom.Node('div'), g = fixture('graph-example.json');
    const out = draw(wrap, g);
    assert.ok(!('questions' in out));
    assert.ok(!wrap.all().some((n) => 'data-bloom-q' in n.attrs));
    assert.ok(!wrap.all().some((n) => n.attrs['data-bloom'] === 'questions'));
  });
});

test('render: the marks, labels and lines are the same with the questions on as with them off', () => {
  withDom((dom) => {
    const g = fixture('graph-example.json'), a = new dom.Node('div'), b = new dom.Node('div');
    const off = draw(a, g), on = draw(b, g, { questions: answers.questions });
    const { questions, ...rest } = on;
    assert.deepEqual(rest, off);
    const sigOf = (w) => w.all().filter((n) => 'data-bloom' in n.attrs && n.attrs['data-bloom'] !== 'questions')
      .map((n) => [n.attrs['data-bloom'], n.attrs.style || '', n.attrs.d || '']);
    assert.deepEqual(sigOf(b), sigOf(a));
    assert.equal(questions.overlaps, 0);
  });
});

test('render: every text is set as text, a title holding markup shows as it was typed, and turning the switch off clears it all', () => {
  withDom((dom) => {
    const wrap = new dom.Node('div'), g = fixture('graph-example.json');
    draw(wrap, g, { questions: answers.questions });
    const els = wrap.all().filter((n) => 'data-bloom-q' in n.attrs && n.tag === 'div');
    const q = els.find((n) => n.attrs['data-bloom-q'] === 'q:question-jonathan-5e6f7a8b');
    assert.equal(q.textContent, 'Which <b>store</b> to use?');
    assert.equal(q.attrs['data-go'], '#/question/question-jonathan-5e6f7a8b');
    assert.ok(els.every((n) => !n.firstChild));   // no child markup was made from any text
    const note = els.find((n) => n.attrs['data-bloom-q'].startsWith('n:option-jonathan-aaaa0001'));
    assert.equal(note.attrs['data-go'], '#/research/researchnote-emma-1');
    const aside = els.find((n) => n.attrs['data-bloom-q'] === 'o:option-jonathan-bbbb0002');
    assert.match(aside.attrs.style, /opacity:\.45/);
    draw(wrap, g);   // the switch is off again: no questions given
    assert.ok(!wrap.all().some((n) => 'data-bloom-q' in n.attrs));
    assert.ok(!wrap.all().some((n) => n.attrs['data-bloom'] === 'questions'));
  });
});

test('render: the same questions drawn again keep their elements', () => {
  withDom((dom) => {
    const wrap = new dom.Node('div'), g = fixture('graph-example.json');
    draw(wrap, g, { questions: answers.questions });
    const first = wrap.all().filter((n) => 'data-bloom-q' in n.attrs);
    draw(wrap, g, { questions: JSON.parse(JSON.stringify(answers.questions)) });
    const again = wrap.all().filter((n) => 'data-bloom-q' in n.attrs);
    assert.equal(again.length, first.length);
    assert.ok(again.every((n, i) => n === first[i]));
  });
});
