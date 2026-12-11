/* The Graph screen's drawing area in its one layout, Bloom ("fitted rings"): the signed change at the centre, the parts it
   reaches around it, the tasks further out, the AI helpers on the outer ring, each ring only as wide as the marks on it, and
   one thin line style whose colour says what each helper did. A classic script: it sets window.Bloom, and module.exports when
   node loads it. How it places things: docs/bloom.md. */
(function (root) {
  'use strict';

  // Labels are measured in the page's text face: look.css's --font-text, read once and read again after the face loads.
  var FALLBACK_FACE = '"Atkinson Hyperlegible Next", system-ui, sans-serif';
  var face = null, fontEpoch = 0;
  function textFace() {
    if (face == null) {
      var v = '';
      try { v = root.getComputedStyle(root.document.documentElement).getPropertyValue('--font-text'); } catch (e) { /* no page */ }
      face = String(v || '').trim() || FALLBACK_FACE;
    }
    return face;
  }
  function fontName() { return '600 13px ' + textFace(); }
  function fontSmall() { return '600 11px ' + textFace(); }
  var COL = { core: '#E9FAFF', glow: '#55D4FF', dim: '#2A3552', wait: '#97A3BC', late: '#F2BE5C', ring: '#17203A', dot: '#E9FAFF', stop: '#FF7A73', warned: '#C6CEDD', go: '#6DD6A2' };
  var GLOW_W = 6, GLOW_A = 0.7, GLOW_A_KEEP = 0.4;   // the soft glow under a lit line: width, opacity, opacity while a focus keeps it a little dimmer
  var LINE_W = 1.6;   // the one stroke width of every link
  var SIGNIN_STEP_MS = 350, FILL_MS = 600, PULSE_MS = 1600;
  var NUDGES = [0, 3, -3, 6, -6, 9, -9, 12, -12, 16, -16, 20, -20, 25, -25, 30, -30];
  var SECOND_LINES = ['Not heard yet', 'Cannot hear', 'Not heard for 59 min', 'Heard it, stopped after 59 min', 'Heard it, warned after 59 min', 'Heard it, carried on after 59 min'];
  var DOT_W = 13;   // the 8 px dot and its 5 px gap before the second line
  var LABEL_GAP = 9;   // a label starts this far from the edge of its own dot
  var WORK = 0;          // search steps taken so far in this layout; no more arrangements are tried past WORK_LIMIT
  var WORK_LIMIT = 12000;
  var WORK_SMALL = +(root.__ws || 14000);   // the budget of a plan with WORK_MARKS marks or fewer: all the arrangements may be tried
  var WORK_MARKS = 26;    // a plan with more marks than this gets WORK_LIMIT scaled down by the square of the same ratio (a step costs more the more marks there are)
  var WORK_EACH = 2500;   // the most one arrangement (variant) may use, so a hard first one does not take the budget of the others
  var LIMIT = WORK_LIMIT; // the work count the arrangement being made stops its search at
  var SHRINKS = [0.94, 0.88, 0.82, 0.76, 0.7, 0.64, 0.6];   // the scales the whole drawing is tried at when the full size leaves labels off the area or over marks
  var SHRINK_WORK = 2000;   // the most work the last-resort shrink may use
  var ANNEAL_STEPS = 1500;   // the random search's steps, when the first arrangements leave an overlap
  // the arrangements tried in turn (see build): px added to (or taken from) the wide ring gaps, a turn in degrees, whether marks may leave their sector for a
  // label (relaxed: only ring neighbours bound them) and how much of the outer ring a helper's slot takes (more room for the wide
  // labels); none of them changes the order of the marks round the centre. The first stays first (the others keep its order of siblings);
  // the next three are the ones that came out clean most often over the generated shapes and the example at its sizes (measured one by one)
  var VARIANTS = [
    { grow: -40, turn: 0, relaxed: false, hw: 1 },
    { grow: 20, turn: -30, relaxed: true, hw: 1.4 },
    { grow: 20, turn: 22, relaxed: true, hw: 1.8 },
    { grow: 60, turn: 0, relaxed: true, hw: 1.4 },
    { grow: -28, turn: 0, relaxed: true, hw: 1.2 },
    { grow: -16, turn: 0, relaxed: true, hw: 1.2 },
    { grow: -4, turn: 0, relaxed: true, hw: 1.4 },
    { grow: -28, turn: -10, relaxed: true, hw: 1.2 },
    { grow: -28, turn: 10, relaxed: true, hw: 1.2 },
    { grow: 10, turn: 0, relaxed: true, hw: 1.4 },
    { grow: 30, turn: 0, relaxed: true, hw: 1.4 },
    { grow: 30, turn: 10, relaxed: true, hw: 1.4 },
    { grow: 30, turn: -10, relaxed: true, hw: 1.4 },
    { grow: -16, turn: 6, relaxed: true, hw: 1.2 },
    { grow: -16, turn: -6, relaxed: true, hw: 1.2 },
    { grow: -4, turn: -14, relaxed: true, hw: 1.4 },
    { grow: -4, turn: 14, relaxed: true, hw: 1.4 },
    { grow: 0, turn: 20, relaxed: true, hw: 1.2 },
    { grow: 0, turn: -20, relaxed: true, hw: 1.2 },
    { grow: -8, turn: 4, relaxed: true, hw: 1.8 },
    { grow: 0, turn: -8, relaxed: true, hw: 1.8 },
    { grow: -12, turn: -8, relaxed: true, hw: 1.8 }
  ];
  var SMALL_ONLY = 3;   // the three arrangements after the first that were found for plans of WORK_MARKS marks or fewer (the example); a larger plan skips them
  var PIN_VARIANT = { grow: -30, turn: -8, relaxed: true, hw: 1.8 };
  var TAG_LINE = 13, TAG_CARD = 17;   // a link tag stands this far (px) from every other line and from the card
  var OWN_MARK = 16, LINE_STEP = 3;   // a line is not counted against its own mark's label within 16 px of the mark; sample spacing
  var MIN_SIZE = { w: 700, h: 840 }, STEP = 40;   // the smallest size the layout is made for; below it the screen scales the drawing down
  var SAFE = { x: 6, top: 52, bottom: 56 };   // the frame's tools sit above and below the area

  function px(font) { var m = /(\d+(?:\.\d+)?)px/.exec(font); return m ? parseFloat(m[1]) : 13; }
  function rad(d) { return d * Math.PI / 180; }
  function assign(a, b) { for (var k in b) a[k] = b[k]; return a; }
  function f1(n) { return (Math.round(n * 10) / 10).toString(); }
  function norm(a) { a = a % 360; if (a > 180) a -= 360; if (a <= -180) a += 360; return a; }

  // ---------- the data, read into what is drawn ----------

  // the number the change card shows: counted along the version's REPLACES chain; null when it cannot be worked out
  function versionNumber(graph, versionId) {
    if (!graph || !versionId) return null;
    var items = {};
    (graph.items || []).forEach(function (it) { items[it.id] = it; });
    if (!items[versionId] || items[versionId].kind !== 'Version') return null;
    var links = graph.links || [], n = 1, at = versionId, seen = {};
    for (;;) {
      seen[at] = 1;
      var l = links.filter(function (x) { return x.link === 'REPLACES' && x.from === at; })[0];
      if (!l || seen[l.to]) break;
      n++; at = l.to;
    }
    return n;
  }

  // the open pins of each part (data.pins, the Graph gives it with the switch `pins` on): only whole numbers above 0 count
  function pinCounts(pins) {
    var out = {};
    Object.keys(pins || {}).forEach(function (id) { var n = pins[id]; if (typeof n === 'number' && n > 0 && n === Math.floor(n)) out[id] = n; });
    return out;
  }
  function pinWords(n) { return n + (n === 1 ? ' pin' : ' pins'); }   // stand-in words (picks page)

  function readGraph(graph, version) {
    var items = {}, order = [], index = {};
    (graph.items || []).forEach(function (it) { items[it.id] = it; index[it.id] = order.length; order.push(it); });
    var vid = (version && version.id) || (typeof graph.version === 'string' ? graph.version : graph.version && graph.version.id);
    var links = graph.links || [];
    var parts = graph.parts || {};
    function ofKind(k) { return order.filter(function (i) { return i.kind === k; }); }
    var drawnKind = { Version: 1, Choice: 1, Work: 1, Agent: 1 };

    // the version's number: counted down its REPLACES chain
    var number = version && version.number;
    if (number == null) number = versionNumber(graph, vid);

    var helpers = ofKind('Agent');
    var pathOf = {};
    (graph.paths || []).forEach(function (p) { pathOf[p.helper] = p; });
    var withPath = [], without = [];
    (graph.paths || []).forEach(function (p) { if (items[p.helper]) withPath.push(items[p.helper]); });
    helpers.forEach(function (h) { if (!pathOf[h.id]) without.push(h); });
    helpers = withPath.concat(without);

    // each path as a chain of drawn stops; a File between two stops is the bend of one curve
    var paths = {};
    helpers.forEach(function (h) {
      var p = pathOf[h.id];
      if (!p) return;
      var its = (p.path && p.path.items) || [], lks = (p.path && p.path.links) || [];
      var stops = [], steps = [], pendingFile = null, first = null;
      its.forEach(function (it, i) {
        var kind = (items[it.id] || it).kind;
        if (kind === 'File') { if (stops.length) pendingFile = pendingFile || { link: lks[i - 1] && lks[i - 1].link, name: (items[it.id] || it).name }; return; }
        if (!drawnKind[kind]) return;
        if (stops.length) {
          var prev = stops[stops.length - 1];
          var lk = pendingFile ? 'FILE' : (lks[i - 1] && lks[i - 1].link);
          steps.push({ a: prev, b: it.id, link: lk, file: !!pendingFile, fname: pendingFile ? pendingFile.name : null });
        }
        pendingFile = null;
        stops.push(it.id);
        if (!first) first = it.id;
      });
      paths[h.id] = { helper: h.id, stops: stops, steps: steps, lit: !!p.lit };
    });

    var serves = {}, tookBy = {};
    links.forEach(function (l) {
      if (l.link === 'SERVES') serves[l.from] = l.to;
      if (l.link === 'TOOK') (tookBy[l.to] = tookBy[l.to] || []).push(l.from);
    });
    return { items: items, vid: vid, number: number, helpers: helpers, parts: parts, paths: paths, links: links,
             serves: serves, tookBy: tookBy, ofKind: ofKind, drawnKind: drawnKind, index: index };
  }

  // ---------- where each mark goes: a tree of sectors, rings by depth ----------
  // The drawn plan is a tree rooted at the card. Every leaf (a helper, or a part or task with nothing below it) takes one slot
  // on the outer ordering, walked depth first; a subtree owns the sector of its slots and each item stands at the middle of its
  // sector, on the ring its depth gives. A mark moves along its ring (spacing, the label search) only between its ring neighbours.

  var UNIT_MAX = 40;      // the widest angle one slot takes, in degrees (a plan with few leaves does not fill the circle)
  var GAP_UNITS = 0.7;    // the room between top-level subtrees, in slots
  var MIN_PX = { part: 34, helper: 44 };   // marks of one ring are kept this far apart along it
  var SPIRAL_MAX = 4;     // the most a chain turns at each step in, in degrees
  var MOVE_MAX = 20;      // the furthest a mark moves along its ring for a label, in degrees
  var SWEEP_WORK = 1500;  // the most work the crossing sweeps of one arrangement may use (each arrangement they try counts as 1 + lines squared / SWEEP_UNIT steps)
  var SWEEP_UNIT = 400;
  var ORPHAN = 1e6;      // the first appearance of a mark on no path is this plus its place in the data
  var SECTOR_EDGE = 1;    // a mark stays this far inside its sector, in degrees
  var RING_STEP = 76, RING_NEAR = 18, RING_STEP_MIN = 14, RING_BUMP = 6;   // the gap between rings of different kinds and of one kind (px), the least a gap is squeezed to, and how much a ring that does not fit grows each time
    var FAN_DEG = 15;       // a step between marks further than this round the centre is drawn as a fan (see fanCurve)
  var FAN_PAST = 0.25;    // how far past its outer end a fan's control point may stand, as a fraction of the outer ring
    var NAME_MAX = 168;     // a mark's name label is at most this wide (px, at its font); a longer name is cut with an ellipsis
  var CROSS_NEAR = 6;     // crossings this close to an end of either line do not count


  // each drawn item's parent: the stop before it on the first path that reaches it (paths in graph order); items on no path hang
  // from what their links join them to (the part they are PART_OF, the part a task SERVES, the task a helper TOOK), else the card
  function planTree(model) {
    var D = model.D, nodes = model.nodes, list = model.list, parent = {}, seen = {}, tick = 0, end = {};
    D.helpers.forEach(function (h) {
      var p = D.paths[h.id], prev = null, fresh = [];
      if (!p) return;
      p.stops.forEach(function (id) {
        if (id === D.vid) { prev = null; return; }
        if (!nodes[id]) return;
        if (!(id in seen)) { seen[id] = tick++; fresh.push(id); }
        if (!(id in parent) && id !== prev) parent[id] = prev;
        prev = id;
      });
      fresh.forEach(function (id) { end[id] = tick - 1; });   // the last appearance of the path that first reaches a mark
    });
    function under(from, id) { var c = from, guard = 0; while (c != null && guard++ < 1000) { if (c === id) return true; c = parent[c]; } return false; }
    list.forEach(function (n) {
      if (n.id in parent) return;
      var cand = null;
      if (n.type === 'task') { if (nodes[D.serves[n.id]]) cand = D.serves[n.id]; }
      else D.links.some(function (l) {
        var want = n.type === 'part' ? 'PART_OF' : 'TOOK';
        if (l.link !== want || l.from !== n.id || !nodes[l.to] || l.to === n.id) return false;
        if (n.type === 'part' && nodes[l.to].type !== 'part') return false;
        if (n.type === 'helper' && nodes[l.to].type !== 'task') return false;
        cand = l.to; return true;
      });
      if (cand != null && under(cand, n.id)) cand = null;
      parent[n.id] = cand;
      if (!(n.id in seen)) end[n.id] = seen[n.id] = ORPHAN + (D.index[n.id] || 0);
    });
    var kids = {}, roots = [];
    list.forEach(function (n) {
      var p = parent[n.id];
      if (p == null) roots.push(n.id); else (kids[p] = kids[p] || []).push(n.id);
    });
    function byAppearance(a, b) { return (seen[a] - seen[b]) || (a < b ? -1 : a > b ? 1 : 0); }
    roots.sort(byAppearance);
    Object.keys(kids).forEach(function (k) { kids[k].sort(byAppearance); });
    model.tree = { parent: parent, kids: kids, roots: roots, seen: seen, end: end };
  }

  // the ring of each part and task: one further out than anything before it on any path or hanging link, so every path moves
  // strictly outward; tasks stand beyond the parts; helpers have the outermost ring
  function ringsOf(model, variant) {
    var D = model.D, nodes = model.nodes, list = model.list, tree = model.tree, preds = {};
    function edge(a, b) {
      if (!nodes[b] || nodes[b].type === 'helper' || a === b) return;
      if (a != null && a !== D.vid && (!nodes[a] || nodes[a].type === 'helper')) return;
      (preds[b] = preds[b] || []).push(a === D.vid ? null : a);
    }
    list.forEach(function (n) { if (n.type !== 'helper') edge(tree.parent[n.id], n.id); });
    Object.keys(D.paths).forEach(function (h) { D.paths[h].steps.forEach(function (st) { edge(st.a, st.b); }); });
    function depths(floorOf) {
      var memo = {}, on = {};
      function r(id) {
        if (id in memo) return memo[id];
        if (on[id]) return 0;   // a loop in the links: its closing step is ignored
        on[id] = 1;
        var best = 0;
        (preds[id] || []).forEach(function (a) { if (a != null) best = Math.max(best, r(a)); });
        on[id] = 0;
        return (memo[id] = Math.max(floorOf(nodes[id]), best + 1));
      }
      list.forEach(function (n) { if (n.type !== 'helper') r(n.id); });
      return memo;
    }
    var first = depths(function () { return 1; }), partDepth = 1;
    list.forEach(function (n) { if (n.type === 'part') partDepth = Math.max(partDepth, first[n.id]); });
    var ring = depths(function (n) { return n.type === 'task' ? partDepth + 1 : 1; }), L = 0, anyHelper = false;
    list.forEach(function (n) { if (n.type !== 'helper') L = Math.max(L, ring[n.id]); else anyHelper = true; });
    list.forEach(function (n) { n.ring = n.type === 'helper' ? L + 1 : ring[n.id]; n.dlo = 0; n.dhi = 0; n.df = 0; });
    model.rings = L + (anyHelper ? 1 : 0);
    var R1 = Math.hypot(model.card.w / 2, model.card.h / 2) + 26;   // the first ring clears the card
    // the gap to the next ring is wide where the kind of mark changes (parts, tasks, helpers) and narrow between rings of one kind (a part
    // under a part); all gaps shrink together, down to RING_STEP_MIN, when the outer ring would pass the frame
    var kindAt = {};
    list.forEach(function (n) { kindAt[n.ring] = n.type; });
    var K = Math.max(1, model.rings), gaps = [], sum = 0, k;
    for (k = 2; k <= K; k++) { var g = kindAt[k] === kindAt[k - 1] ? RING_NEAR : RING_STEP + variant.grow; gaps.push(g); sum += g; }
    var fit = sum ? Math.min(1, (ringLimit(model) - R1) / sum) : 1, R = [0, R1];
    for (k = 2; k <= K; k++) R.push(R[k - 1] + Math.max(RING_STEP_MIN, gaps[k - 2] * fit));
    setRadii(model, R);
  }

  // the furthest the outer ring may stand: its marks and their labels stay between the frame's tools above and below
  function ringLimit(model) { return (model.size.h - SAFE.top - SAFE.bottom) / 2 - 20; }
  // the radius (px) of each ring, 1 to the outer one; the drawing's unit (C.rx, C.ry) is the outer ring, so a mark's f is its ring's share of it
  function setRadii(model, R) {
    var K = Math.max(1, model.rings), unit = R[K];
    model.R = R; model.C.rx = unit; model.C.ry = unit;
    model.list.forEach(function (n) { n.f = R[n.ring] / unit; });
  }

  // how many pairs of drawn lines cross, with every mark at its place on the full-size rings (crossings within CROSS_NEAR px of an
  // end of either line do not count)
  function crossings(model, final, upto) {
    if (!final) model.list.forEach(function (n) { n.da = 0; n.df = 0; place(model, n, 1); });
    var used = upto == null ? model.specs : model.specs.filter(function (sp) { return sp.rank <= upto; });
    var cs = used.map(function (sp) {
      var q = geometry(model, sp).q, pts = [], x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
      for (var i = 0; i <= 8; i++) {
        var p = curveAt(q, i / 8);
        pts.push(p);
        if (p.x < x0) x0 = p.x; if (p.x > x1) x1 = p.x; if (p.y < y0) y0 = p.y; if (p.y > y1) y1 = p.y;
      }
      return { a: q.a, b: q.b, pts: pts, x0: x0, y0: y0, x1: x1, y1: y1 };
    });
    function near(p, c) { return Math.hypot(p.x - c.a.x, p.y - c.a.y) <= CROSS_NEAR || Math.hypot(p.x - c.b.x, p.y - c.b.y) <= CROSS_NEAR; }
    function cross(c, d) {
      if (c.x1 < d.x0 || d.x1 < c.x0 || c.y1 < d.y0 || d.y1 < c.y0) return false;
      for (var i = 0; i < 8; i++) for (var j = 0; j < 8; j++) {
        var p = c.pts[i], p2 = c.pts[i + 1], q = d.pts[j], q2 = d.pts[j + 1];
        var rx = p2.x - p.x, ry = p2.y - p.y, sx = q2.x - q.x, sy = q2.y - q.y, den = rx * sy - ry * sx;
        if (Math.abs(den) < 1e-9) continue;
        var t = ((q.x - p.x) * sy - (q.y - p.y) * sx) / den, u = ((q.x - p.x) * ry - (q.y - p.y) * rx) / den;
        if (t <= 0 || t >= 1 || u <= 0 || u >= 1) continue;
        var x = { x: p.x + t * rx, y: p.y + t * ry };
        if (!near(x, c) && !near(x, d)) return true;
      }
      return false;
    }
    var n = 0;
    for (var i = 0; i < cs.length; i++) for (var j = i + 1; j < cs.length; j++) if (cross(cs[i], cs[j])) n++;
    model.crossCount = n;
    return n;
  }
  // what the sweeps lower: the crossings first, then how far round the centre the lines run (so linked marks come together); only
  // the lines whose ends both appear (on a path, in graph order) no later than `upto` count, so a later helper's lines cannot
  // change a decision about the marks before it
  function tangle(model, upto) {
    var n = crossings(model, false, upto) * 360, nodes = model.nodes;
    model.specs.forEach(function (sp) {
      if (sp.rank > upto) return;
      if (sp.a === model.D.vid || !nodes[sp.a] || !nodes[sp.b]) return;
      n += Math.abs(norm(nodes[sp.a].angle - nodes[sp.b].angle));
    });
    return n;
  }

  // keeps the cyclic order of one ring (sorted by angle) while pushing neighbours apart to at least m degrees
  function separate(arr, m) {
    var n = arr.length, i;
    if (n < 2) return;
    if (m * n > 340) m = 340 / n;
    function gap(a, b) { return ((b.angle - a.angle) % 360 + 360) % 360; }
    var cut = 0, widest = -1;
    for (i = 0; i < n; i++) { var g = gap(arr[i], arr[(i + 1) % n]); if (g > widest) { widest = g; cut = (i + 1) % n; } }
    var seq = [], pos = [];
    for (i = 0; i < n; i++) {
      seq.push(arr[(cut + i) % n]);
      pos.push(i ? pos[i - 1] + gap(seq[i - 1], seq[i]) : seq[0].angle);
    }
    for (var pass = 0; pass < 300; pass++) {
      var moved = false;
      for (i = 0; i < n; i++) {
        var j = (i + 1) % n, d = pos[j] - pos[i] + (j === 0 ? 360 : 0);
        if (d < m - 1e-6) { var h = (m - d) / 2; pos[i] -= h; pos[j] += h; moved = true; }
      }
      if (!moved) break;
    }
    seq.forEach(function (c, k) { c.angle = norm(pos[k]); });
  }

  // how far each mark may move along its ring for its label without passing a ring neighbour (half of the room beside it)
  function ringLimits(arr, m, max) {
    var n = arr.length;
    if (m * n > 340) m = 340 / n;
    arr.forEach(function (a, i) {
      if (n < 2) { a.lo = -max; a.hi = max; return; }
      var prev = arr[(i + n - 1) % n], next = arr[(i + 1) % n];
      var gp = ((a.angle - prev.angle) % 360 + 360) % 360, gn = ((next.angle - a.angle) % 360 + 360) % 360;
      a.lo = -Math.min(max, Math.max(0, gp - m) / 2); a.hi = Math.min(max, Math.max(0, gn - m) / 2);
    });
  }

  // how far the drawing, turned by t degrees, is wider or taller than the frame: the box of every mark and its label (a label stands
  // to the right of its dot on the right half and to the left of it on the left half), the card in the middle
  function overflowAt(model, t) {
    var C = model.C, cd = model.card, x0 = -cd.w / 2, x1 = cd.w / 2, y0 = -cd.h / 2, y1 = cd.h / 2;
    model.list.forEach(function (n) {
      var a = rad(n.angle + t), dx = n.f * C.rx * Math.cos(a), dy = n.f * C.ry * Math.sin(a), g = n.r + LABEL_GAP, w = n.label.show ? g + n.label.w : n.r;
      var l = Math.cos(a) >= 0 ? dx - n.r : dx - w, r = Math.cos(a) >= 0 ? dx + w : dx + n.r, h = n.label.show ? n.label.h / 2 : n.r;
      x0 = Math.min(x0, l); x1 = Math.max(x1, r); y0 = Math.min(y0, dy - Math.max(h, n.r)); y1 = Math.max(y1, dy + Math.max(h, n.r));
    });
    return Math.max(0, (x1 - x0) - (model.size.w - 2 * SAFE.x)) + Math.max(0, (y1 - y0) - (model.size.h - SAFE.top - SAFE.bottom));
  }
  // the turn (degrees, in steps of 5) that leaves the least of the drawing outside the frame, 0 unless a turn clearly helps
  function frameSpin(model) {
    var base = overflowAt(model, 0), best = 0, bp = base;
    if (base <= 0) return 0;
    for (var t = -180; t < 180; t += 5) {
      var v = overflowAt(model, t) + Math.abs(t) * 0.02;
      if (v < bp - 1) { bp = v; best = t; }
    }
    return best;
  }

  // the angle of every mark: sectors by subtree weight, with siblings in the order the tree gives (fixed: the order a first
  // arrangement made, see `siblings` in build; with none, this arrangement makes it), then spacing on each ring that keeps the ring's order
  function arrange(model, variant, fixed) {
    var tree = model.tree, nodes = model.nodes, wt = {}, upto = Infinity, rank = tree.seen;
    if (fixed) { tree.roots = fixed.roots.slice(); Object.keys(fixed.kids).forEach(function (k) { tree.kids[k] = fixed.kids[k].slice(); }); }
    var roots = tree.roots;
    // `upto` limits what the tree is read as: only the marks that appear (see planTree) no later than it
    function kidsOf(id) {
      var k = tree.kids[id];
      return !k || upto === Infinity ? k : k.filter(function (c) { return rank[c] <= upto; });
    }
    function rootsOf() { return upto === Infinity ? roots : roots.filter(function (c) { return rank[c] <= upto; }); }
    function weight(id) {
      if (id in wt) return wt[id];
      var n = nodes[id], k = kidsOf(id), w = 0;
      if (k && k.length) k.forEach(function (c) { w += weight(c); });
      else w = n.type === 'helper' ? variant.hw * (1 + Math.min(0.5, Math.max(0, (n.label.w - 160) / 200))) : 1.5;   // the room its label needs
      return (wt[id] = w);
    }
    // a chain (every item below has one child) of more than two links turns a little at each step further in, ending on the sector's
    // middle, so its links and the card's lines to it do not lie on one spoke; the last two links stay straight
    function below(id) { var k = kidsOf(id); return k && k.length === 1 ? 1 + below(k[0]) : 0; }
    function spiralOf(id) { return Math.max(0, below(id) - 2); }
    function spiralStep(id, from, width) { return Math.min(SPIRAL_MAX, Math.max(0, width / 2 - 2) / spiralOf(top(id))); }
    function top(id) { var p = tree.parent[id]; return p != null && kidsOf(p).length === 1 && spiralOf(p) ? top(p) : id; }
    var spin = 0;   // the whole drawing's turn, chosen so that helper labels fit the frame where they can
    function assign() {
      wt = {};
      var total = 0, rs = rootsOf();
      rs.forEach(function (id) { total += weight(id); });
      var u = Math.min(UNIT_MAX, 360 / Math.max(total + (rs.length > 1 ? rs.length * GAP_UNITS : 0), 1));
      var gap = rs.length > 1 ? (360 - total * u) / rs.length : 0;
      var start = (rs.length > 1 ? -90 + gap / 2 : -90 - total * u / 2) + variant.turn + spin;
      function lay(id, from) {
        var n = nodes[id], at = from;
        var turn = spiralOf(id) ? spiralOf(id) * spiralStep(id, from, weight(id) * u) : 0;
        n.angle = norm(from + weight(id) * u / 2 - turn);
        n.sector = { mid: from + weight(id) * u / 2, a0: from, a1: from + weight(id) * u };
        (kidsOf(id) || []).forEach(function (c) { lay(c, at); at += weight(c) * u; });
      }
      var at = start;
      rs.forEach(function (id) { lay(id, at); at += weight(id) * u + gap; });
    }
    function setOrder(g, order) { g.length = 0; order.forEach(function (x) { g.push(x); }); assign(); }
    function spend(r) {   // one evaluation of the lines up to rank r: its work grows with the lines it takes in
      var k = 0;
      model.specs.forEach(function (sp) { if (sp.rank <= r) k++; });
      WORK += 1 + k * k / SWEEP_UNIT;
    }
    // The first arrangement of a plan puts each mark among its siblings, marks in order of appearance: a mark stands last among the
    // siblings before it, or earlier, tried only when the lines cross, when that lowers the tangle of the lines (crossings times 360
    // plus the sum of how far round the centre the lines run) among the marks that appear no later than it. With only those marks
    // drawn, what a mark's place is made of cannot depend on a mark that appears after it, so a helper added at the end of the paths
    // does not move the marks before it, except that (c) a new helper whose path adds a step between two marks that already exist
    // (card, P, Q where Q was only PART_OF P) can move Q one ring out and change the lines the order is judged on, so earlier marks
    // can move. The work is counted (SWEEP_WORK) and a mark found after it runs out stands last.
    if (!fixed && model.list.length > 2) {
      var from = WORK, byRank = model.list.slice().sort(function (a, b) { return rank[a.id] - rank[b.id]; });
      byRank.forEach(function (n) {
        if (WORK - from >= SWEEP_WORK || rank[n.id] >= ORPHAN) return;   // a mark on no path stands last among its siblings
        var p = tree.parent[n.id], g = p == null ? roots : tree.kids[p], r = rank[n.id];
        upto = tree.end[n.id];
        var placed = g.filter(function (c) { return rank[c] < r; }), later = g.filter(function (c) { return rank[c] > r; });
        if (!placed.length) return;
        setOrder(g, placed.concat([n.id], later)); spend(upto);
        var best = tangle(model, upto), bestAt = placed.length;
        if (model.crossCount > 0) {
          for (var j = placed.length - 1; j >= 0 && WORK - from < SWEEP_WORK; j--) {
            var order = placed.slice(); order.splice(j, 0, n.id);
            setOrder(g, order.concat(later)); spend(upto);
            var c = tangle(model, upto);
            if (c < best - 1e-6) { best = c; bestAt = j; }
          }
        }
        var final = placed.slice(); final.splice(bestAt, 0, n.id);
        g.length = 0; final.concat(later).forEach(function (x) { g.push(x); });
      });
      upto = Infinity;
      // when lines still cross, sibling subtrees (the whole plan now) are moved among each other where that lowers the tangle
      setOrder(roots, roots.slice());
      var cur = tangle(model, Infinity), groups = [roots], from2 = WORK;
      Object.keys(tree.kids).sort(function (a, b) { return (rank[a] - rank[b]) || (a < b ? -1 : 1); })
        .forEach(function (k) { if (tree.kids[k].length > 1) groups.push(tree.kids[k]); });
      for (var pass = 0; pass < 6 && model.crossCount > 0 && WORK - from2 < SWEEP_WORK; pass++) {
        var changed = false;
        groups.forEach(function (g) {
          for (var i = 0; i < g.length && model.crossCount > 0 && WORK - from2 < SWEEP_WORK; i++) {
            var id = g[i], at = i, keep = g.slice();
            for (var j = 0; j < keep.length && model.crossCount > 0 && WORK - from2 < SWEEP_WORK; j++) {
              if (j === at) continue;
              var order = keep.slice(); order.splice(at, 1); order.splice(j, 0, id);
              setOrder(g, order); spend(Infinity);
              var c2 = tangle(model, Infinity);
              if (c2 < cur - 1e-6) { cur = c2; keep = order; at = j; changed = true; }
            }
            setOrder(g, keep);
          }
        });
        if (!changed) break;
      }
      assign();
      LIMIT += WORK - from;   // the search that follows keeps its own share
    }
    model.siblings = { roots: roots.slice(), kids: JSON.parse(JSON.stringify(tree.kids)) };
    assign();
    spin = frameSpin(model);
    if (spin) assign();
    var byRing = {};
    model.list.forEach(function (n) { (byRing[n.f] = byRing[n.f] || []).push(n); });
    Object.keys(byRing).forEach(function (k) {
      var arr = byRing[k].slice().sort(function (a, b) { return (norm(a.angle) - norm(b.angle)) || (a.id < b.id ? -1 : 1); });
      var f = arr[0].f, m = (arr[0].type === 'helper' ? MIN_PX.helper : MIN_PX.part) / (f * (model.C.rx + model.C.ry) / 2) * 180 / Math.PI;
      separate(arr, m);
      arr.sort(function (a, b) { return (norm(a.angle) - norm(b.angle)) || (a.id < b.id ? -1 : 1); });
      ringLimits(arr, m, variant.relaxed ? 30 : MOVE_MAX);
    });
    if (!variant.relaxed) model.list.forEach(function (n) {   // and never out of its own sector
      var d = norm(n.angle - n.sector.mid);
      n.lo = Math.min(0, Math.max(n.lo, n.sector.a0 + SECTOR_EDGE - n.sector.mid - d));
      n.hi = Math.max(0, Math.min(n.hi, n.sector.a1 - SECTOR_EDGE - n.sector.mid - d));
    });
    // a mark with steps fanning out to marks round the centre is not nudged so that its farthest step is further round than FAN_MAX
    // (or than it was), since a step more than that far round dips toward the centre however far its control point is pushed out
    model.list.forEach(function (n) {
      var kids = tree.kids[n.id];
      if (!kids || kids.length < 2) return;
      var far = 0, ds = kids.map(function (k) { return norm(nodes[k].angle - n.angle); });
      ds.forEach(function (d) { far = Math.max(far, Math.abs(d)); });
      var cap = Math.max(far, FAN_MAX);
      ds.forEach(function (d, i) {   // the step to this kid is |d - da| after a nudge da of the mark, and likewise for a nudge of the kid
        var k = nodes[kids[i]];
        if (d >= 0) { n.lo = Math.max(n.lo, d - cap); k.hi = Math.min(k.hi, cap - d); } else { n.hi = Math.min(n.hi, d + cap); k.lo = Math.max(k.lo, -cap - d); }
        k.lo = Math.min(0, k.lo); k.hi = Math.max(0, k.hi);
      });
      n.lo = Math.min(0, n.lo); n.hi = Math.max(0, n.hi);
    });
    model.list.forEach(function (n) { n.da = 0; });
  }


  // the layout: the first arrangement of the tree that comes out clear (no crossing, nothing overlapping); when the first cannot be
  // made clear the next of a fixed list is tried, and the arrangement with the fewest crossings, then overlaps, is kept
  // lines that cross within KNOT_NEAR px of the card, when neither of them ends at the card (a knot of lines beside the card) or a step curving back toward the centre, counted
  // from the curves as the page draws them (a point every 2 px)
  var KNOT_NEAR = 40;
  var FAN_MAX = 158;   // degrees: the furthest round the centre a mark's nudge may leave one of its steps
  function crossAt(p, p2, q, q2) {   // the point where two segments properly cross, or null
    var d1x = p2.x - p.x, d1y = p2.y - p.y, d2x = q2.x - q.x, d2y = q2.y - q.y, den = d1x * d2y - d1y * d2x;
    if (Math.abs(den) < 1e-12) return null;
    var t = ((q.x - p.x) * d2y - (q.y - p.y) * d2x) / den, u = ((q.x - p.x) * d1y - (q.y - p.y) * d1x) / den;
    return t > 0 && t < 1 && u > 0 && u < 1 ? { x: p.x + t * d1x, y: p.y + t * d1y } : null;
  }
  function nearEnds(p, sp, o) {   // within 7 px of an end of either line
    var e = [sp.pts[0], sp.pts[sp.pts.length - 1], o.pts[0], o.pts[o.pts.length - 1]];
    return e.some(function (q) { return Math.hypot(p.x - q.x, p.y - q.y) <= 7; });
  }
  function knots(model) {
    if (model.knots != null) return model.knots;
    var cd = model.card, near = { x: cd.x - 12, y: cd.y - 12, w: cd.w + 24, h: cd.h + 24 }, ls = [], n = 0, i, j, s, t;
    function inBox(p, b) { return p.x >= b.x && p.x <= b.x + b.w && p.y >= b.y && p.y <= b.y + b.h; }
    function polyOf(q) {
      var k = Math.max(2, Math.ceil(Math.hypot(q.b.x - q.a.x, q.b.y - q.a.y) * 1.15 / 2) + 1), pts = [];
      for (var u = 0; u <= k; u++) pts.push(curveAt(q, u / k));
      return pts;
    }
    function gapTo(p) { var dx = Math.max(cd.x - p.x, 0, p.x - cd.x - cd.w), dy = Math.max(cd.y - p.y, 0, p.y - cd.y - cd.h); return Math.hypot(dx, dy); }
    Object.keys(model.segs).map(function (k) { return model.segs[k]; }).concat(model.dim).forEach(function (sg) {
      if (inBox(sg.q.a, near) || inBox(sg.q.b, near)) return;
      ls.push(polyOf(sg.q));
    });
    for (i = 0; i < ls.length; i++) for (j = i + 1; j < ls.length; j++) {
      var a = ls[i], b = ls[j], found = false;
      for (s = 1; s < a.length && !found; s++) for (t = 1; t < b.length; t++) {
        var x = crossAt(a[s - 1], a[s], b[t - 1], b[t]);
        if (x && gapTo(x) < KNOT_NEAR) { found = true; break; }
      }
      if (found) n++;
    }
    // and every step's curve that comes nearer the centre than its inner end by more than 4 px (a path doubling back)
    var C = model.C, rx = C.rx * (model.scale || 1), ry = C.ry * (model.scale || 1), mean = (rx + ry) / 2;
    function away(p) { return Math.hypot((p.x - C.x) / rx, (p.y - C.y) / ry) * mean; }
    Object.keys(model.segs).forEach(function (k) {
      var q = model.segs[k].q, inner = Math.min(away(q.a), away(q.b)), low = 1e9;
      for (var u = 0; u <= 60; u++) low = Math.min(low, away(curveAt(q, u / 60)));
      if (low < inner - 4) n++;
    });
    return (model.knots = n);
  }

  function build(graph, version, measure, size, pins) {
    var best = null, cap = WORK_LIMIT, siblings = null;   // siblings: the order the first arrangement gave them, kept by the others
    WORK = 0;
    function lacks(m) { return m.overlaps + m.tagless; }   // a link tag with no place counts as an overlap
    function better(m) {
      if (!best) return true;
      if (m.cross !== best.cross) return m.cross < best.cross;
      if (m.hard !== best.hard) return m.hard < best.hard;
      if (lacks(m) !== lacks(best)) return lacks(m) < lacks(best);
      return m.cross === 0 && lacks(m) === 0 && knots(m) < knots(best);   // among clean arrangements, the one with the fewest knots beside the card
    }
    function clean() { return best.cross === 0 && lacks(best) === 0 && knots(best) === 0; }
    var vs = VARIANTS;
    for (var v = 0; v < vs.length; v++) {
      LIMIT = Math.min(cap, WORK + WORK_EACH);
      var m = buildVariant(graph, version, measure, size, vs[v], siblings, pins);
      if (!siblings) {
        siblings = m.siblings;
        if (m.list.some(function (n) { return n.label.pinText; })) vs = [VARIANTS[0], PIN_VARIANT].concat(VARIANTS.slice(1));   // wider labels: the arrangement that most often found room for them goes second
        else if (m.list.length > WORK_MARKS) vs = [VARIANTS[0]].concat(VARIANTS.slice(SMALL_ONLY + 1));   // a plan too big for more than two arrangements: the three that suit the small plans are left out
      }
      if (better(m)) best = m;
      cap = m.list.length <= WORK_MARKS ? WORK_SMALL : Math.round(WORK_LIMIT * Math.pow(WORK_MARKS / m.list.length, 2));   // a step costs more the more marks there are
      if (clean() || WORK >= cap) break;
    }
    if (best.hard > 0) { shrink(best); bowLines(best); segments(best); best.cross = best.list.length > 2 ? crossings(best, true) : 0; }
    if (best.list.some(function (n) { return n.label.pinText; })) { repairPairs(best, plainPairs(graph, version, measure, size)); bowLines(best); segments(best); best.cross = best.list.length > 2 ? crossings(best, true) : 0; }
    recentre(best);
    return best;
  }

  // With pins on a part's label the label is wider, and in a plan with no room to spare the search can end with a label covering
  // another that stood clear without the tags. Each label that still covers another label takes the place (nudge, offset, side) that
  // covers fewer (pairs that overlap in the plan without tags are left: `allowed`), as long as its own overlap cost does not rise; one pass, a few places each. Only runs when some part has pins.
  function plainPairs(graph, version, measure, size) {   // the label pairs that overlap in the same plan with no tags, as `a|b` ids
    var keep = WORK, keepLimit = LIMIT, keepApart = TASKS_APART, m = build(graph, version, measure, size, null), out = {}, sh = labelledOf(m);
    WORK += keep; LIMIT = keepLimit; TASKS_APART = keepApart;   // the steps of this second layout count in WORK too
    for (var i = 0; i < sh.length; i++) for (var j = i + 1; j < sh.length; j++) if (hit(sh[i].label.box, sh[j].label.box, 0)) out[sh[i].id + '|' + sh[j].id] = 1;
    return out;
  }
  function repairPairs(model, allowed) {
    var labelled = labelledOf(model), pad = 3, s = model.scale || 1, fu = model.fur;
    var cardBox = { x: model.card.x - 8, y: model.card.y - 8, w: model.card.w + 16, h: model.card.h + 16 };
    var span = [0, 4, -4, 8, -8, 12, -12, 18, -18, 26, -26];
    function pairsOf(n) {
      var c = 0, b = labelBox(n, n.side);
      labelled.forEach(function (m) { if (m !== n && hit(b, labelBox(m, m.side), 0) && !allowed[n.id + '|' + m.id] && !allowed[m.id + '|' + n.id]) c++; });
      return c;
    }
    labelled.forEach(function (n) {
      var had = pairsOf(n);
      if (!had) return;
      var oda = n.da, odf = n.df, ofl = n.flip, here = partial(model, labelled, n, pad, fu, cardBox, model.size);
      var bestP = had, bestC = here, bda = oda, bdf = odf, bfl = ofl;
      for (var a = 0; a < span.length; a++) {
        var da = n.type === 'helper' ? oda + span[a] / 2 : oda + span[a];
        for (var dk = 0; dk < DFS.length; dk++) for (var fk = 0; fk < 2; fk++) {
          n.da = clampDa(n, da); n.df = dfAt(n, dk); n.flip = fk ? !ofl : ofl; place(model, n, s); refreshLines(model, n.id);
          var np = pairsOf(n), c = partial(model, labelled, n, pad, fu, cardBox, model.size);
          if ((np < bestP || (np === bestP && c < bestC - 1e-6))) { bestP = np; bestC = c; bda = n.da; bdf = n.df; bfl = n.flip; }
        }
      }
      n.da = bda; n.df = bdf; n.flip = bfl; place(model, n, s); refreshLines(model, n.id);
      n.label.box = labelBox(n, n.side); n.label.side = n.side; n.label.align = n.side === 'L' ? 'r' : 'l';
    });
    var placed = labelled.map(function (n) { return { node: n, box: n.label.box, side: n.label.side }; });
    model.overlaps = countOverlaps(model, placed);
  }

  // the box that holds the card, the marks, the labels and the tags (layout px): the drawing is centred by it and the screen keeps a banner clear of it
  function contentBoxOf(model) {
    var x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
    function take(b) { x0 = Math.min(x0, b.x); y0 = Math.min(y0, b.y); x1 = Math.max(x1, b.x + b.w); y1 = Math.max(y1, b.y + b.h); }
    take(model.card);
    model.list.forEach(function (n) { take(markBox(n)); if (n.label.show) take(n.label.box); });
    model.furniture.forEach(take);
    return { x0: x0, y0: y0, x1: x1, y1: y1 };
  }

  // the drawing is centred in the frame by what it holds (the card, marks, labels and tags), not by the area
  function recentre(model) {
    var size = model.size, cd = model.card, b = contentBoxOf(model), x0 = b.x0, y0 = b.y0, x1 = b.x1, y1 = b.y1;
    var dx = (SAFE.x + size.w - SAFE.x) / 2 - (x0 + x1) / 2, dy = (SAFE.top + size.h - SAFE.bottom) / 2 - (y0 + y1) / 2;
    if (Math.abs(dx) < 0.5 && Math.abs(dy) < 0.5) return;
    model.C.x += dx; model.C.y += dy; cd.x += dx; cd.y += dy;
    model.list.forEach(function (n) { place(model, n, model.scale || 1); if (n.label.show) n.label.box = labelBox(n, n.label.side); });
    refreshLines(model);
    segments(model);
  }

  // the name as drawn: whole when it fits NAME_MAX, else cut at a word (or, for a long first word, a character) and ended with "…"
  function cutName(name, measure, font) {
    if (measure(name, font) <= NAME_MAX) return name;
    function fit(t) { return measure(t + '…', font) <= NAME_MAX; }
    var words = name.trim().split(/\s+/), best = '', i;
    for (i = 1; i <= words.length; i++) { var t = words.slice(0, i).join(' '); if (fit(t)) best = t; else break; }
    if (best.length >= 8 && best.length < name.length) return best + '…';
    var lo = 0, hi = name.length;
    while (lo < hi) { var mid = (lo + hi + 1) >> 1; if (fit(name.slice(0, mid).replace(/\s+$/, ''))) lo = mid; else hi = mid - 1; }
    return name.slice(0, lo).replace(/\s+$/, '') + '…';
  }

  function buildVariant(graph, version, measure, size, variant, siblings, pins) {
    size = size || { w: 912, h: 840 };
    var D = readGraph(graph, version);
    D.pins = pinCounts(pins);
    var W = size.w, H = size.h;
    var C = { x: W / 2, y: (SAFE.top + H - SAFE.bottom) / 2, rx: 1, ry: 1 };   // rx and ry are the outer ring's radius, set with the radii (setRadii)
    var nodes = {}, list = [];

    function nodeOf(id, type) {
      var n = { id: id, type: type, name: (D.items[id] || {}).name || id, angle: 0, f: 1, da: 0, df: 0, dlo: 0, dhi: 0, lo: -MOVE_MAX, hi: MOVE_MAX, ring: 0, r: type === 'helper' ? 12 : type === 'task' ? 4 : 6, x: 0, y: 0 };
      nodes[id] = n; list.push(n); return n;
    }
    D.ofKind('Choice').forEach(function (c) { nodeOf(c.id, 'part'); });
    D.ofKind('Work').forEach(function (c) { nodeOf(c.id, 'task'); });
    D.helpers.forEach(function (c) { nodeOf(c.id, 'helper'); });

    // part marks: kept / dropped / new
    list.forEach(function (n) {
      if (n.type === 'part') n.part = D.parts[n.id] === 'dropped' ? 'dropped' : D.parts[n.id] === 'new' ? 'new' : 'kept';
    });

    // labels: size and whether it is shown
    var FONT_NAME = fontName(), FONT_SMALL = fontSmall(), fh = px(FONT_NAME);
    list.forEach(function (n) {
      var lab = { show: true, lines: 1 };
      if (lab.show) {
        lab.text = cutName(n.name, measure, FONT_NAME);
        var nameW = measure(lab.text, FONT_NAME);
        if (n.type === 'part' && n.part !== 'kept') {
          lab.tagText = n.part === 'dropped' ? 'dropped' : 'new';
          lab.tagW = measure(lab.tagText, FONT_SMALL);
          nameW += 6 + lab.tagW;
        }
        if (n.type === 'part' && D.pins[n.id]) {   // the count of open pins sits beside the name, after the dropped / new tag
          lab.pinText = pinWords(D.pins[n.id]);
          lab.pinW = measure(lab.pinText, FONT_SMALL);
          nameW += 6 + lab.pinW;
        }
        lab.w = nameW; lab.h = 18;
        if (n.type === 'helper') {
          // the second line is filled in by the view; the box takes the widest it can be, so it does not move as the seconds count
          lab.lines = 2; lab.h = 34; lab.second = true;
          var secondW = 0;
          SECOND_LINES.forEach(function (t) { secondW = Math.max(secondW, measure(t, FONT_SMALL)); });
          lab.w = Math.max(nameW, DOT_W + secondW);
        }
      }
      n.label = lab;
    });

    TASKS_APART = !list.some(function (n) { return n.label.pinText; });

    // the card
    var sentence = (version && version.sentence) || (D.items[D.vid] && D.items[D.vid].name) || '';
    var words = sentence.split(/\s+/).filter(Boolean), nl = 1, line = '';
    words.forEach(function (w) {
      var t = line ? line + ' ' + w : w;
      if (line && measure(t, FONT_NAME) > 150) { nl++; line = w; } else line = t;
    });
    var cardH = 48 + 18 * Math.max(nl, 1);
    var card = { x: C.x - 88, y: C.y - cardH / 2, w: 176, h: cardH, sentence: sentence, number: D.number };

    var model = { D: D, C: C, size: size, nodes: nodes, list: list, card: card, measure: measure };
    planTree(model);
    ringsOf(model, variant);
    curveSpecs(model);
    arrange(model, variant, siblings);
    fitRadii(model);
    solve(model);
    bowLines(model);
    segments(model);
    model.cross = model.list.length > 2 ? crossings(model, true) : 0;
    return model;
  }

  // ---------- positions, label boxes and the readability rule ----------

  function place(model, n, s) {
    var C = model.C, a = rad(n.angle + n.da);
    var f = n.f + n.df;
    n.x = C.x + f * C.rx * s * Math.cos(a);
    n.y = C.y + f * C.ry * s * Math.sin(a);
    n.side = n.flip ? (primarySide(n) === 'R' ? 'L' : 'R') : primarySide(n);   // flip: the label took the other side (it had no clear place on its own)
  }
  // a label stands at least 4 px clear of a task's small mark (a part's 2, a helper's 0), the clearance the tests measure; the search keeps 2 px more of a task
  var TASKS_APART = true;   // off while a part has pins on its label: the wider labels leave no room for it
  function taskGap(m) { return m.type === 'task' && TASKS_APART ? 1 : 0; }
  function markBox(n) { var r = n.r; return { x: n.x - r, y: n.y - r, w: 2 * r, h: 2 * r }; }
  // a label stands right beside its mark: to the right of it on the right half, to the left of it on the left half, the same place every time
  function primarySide(n) { return Math.cos(rad(n.angle + n.da)) >= 0 ? 'R' : 'L'; }
  var SIDES = { R: ['R', 'L'], L: ['L', 'R'] };
  function labelBox(n, side) {   // the last box is kept on the node, since the search asks for the same one many times
    var c = n.lbCache;
    if (c && c.x === n.x && c.y === n.y && c.side === side) return c.box;
    var box = labelBoxAt(n, side);
    n.lbCache = { x: n.x, y: n.y, side: side, box: box };
    return box;
  }
  function labelBoxAt(n, side) {
    var l = n.label, g = n.r + LABEL_GAP;
    return { x: side === 'L' ? n.x - g - l.w : n.x + g, y: n.y - l.h / 2, w: l.w, h: l.h, side: side };
  }
  function hit(a, b, pad) {
    return a.x < b.x + b.w + pad && b.x < a.x + a.w + pad && a.y < b.y + b.h + pad && b.y < a.y + a.h + pad;
  }
  function outside(b, size) {
    return b.x < SAFE.x || b.x + b.w > size.w - SAFE.x || b.y < SAFE.top || b.y + b.h > size.h - SAFE.bottom;
  }

  // the tags ("shares a file") and "needs" texts stand where the curves bend; they depend on mark positions. The list is made
  // once (curveSpecs) and each entry is placed again when one of its two marks moves.
  function furnitureSpecs(model) {
    var D = model.D, out = [], seen = {}, by = {};
    Object.keys(D.paths).forEach(function (h) {
      D.paths[h].steps.forEach(function (st) {
        if (st.a !== D.vid && !model.nodes[st.a]) return;
        if (!model.nodes[st.b]) return;
        var key = [st.a, st.b].sort().join('|');
        if (seen[key]) return;
        var f = null;
        if (st.file) {
          // stand-in words (picks page): "shares <file name>"
          f = { kind: 'tag', key: key, a: st.a, b: st.b, text: st.fname ? cutName('shares ' + st.fname, model.measure, fontSmall()) : 'shares a file', h: 18 };
          f.w = model.measure(f.text, fontSmall()) + 14;
        } else if (st.link === 'NEEDS') {
          f = { kind: 'needs', key: key, a: st.a, b: st.b, text: 'needs', h: 18 };
          f.w = model.measure(f.text, fontSmall()) + 14;
        }
        if (!f) return;
        seen[key] = 1; out.push(f);
        [st.a, st.b].forEach(function (id) { (by[id] = by[id] || []).push(f); });
      });
    });
    model.fur = out; model.furOf = by;
  }
  function placeFurniture(model, f) {
    var C = model.C;
    var pa = f.a === model.D.vid ? { x: C.x, y: C.y } : model.nodes[f.a], pb = model.nodes[f.b];
    if (f.kind === 'tag') {
      var bend = bendPoint(model, pa, pb);
      f.x = bend.x - f.w / 2; f.y = bend.y - f.h / 2;
    } else {
      var mid = curveAt(needsCurve(model, pa, pb), 0.5);
      f.x = mid.x - f.w / 2; f.y = mid.y - f.h / 2;
    }
  }
  function furniture(model) {
    model.fur.forEach(function (f) { placeFurniture(model, f); });
    return model.fur;
  }
  function outward(model, p) {
    var dx = p.x - model.C.x, dy = p.y - model.C.y, d = Math.hypot(dx, dy) || 1;
    return { x: dx / d, y: dy / d };
  }
  // a curve between two marks that follows the rings: its control point stands where the tangents of the two ends meet (on the mean ring,
  // half way round between them), so the curve runs along the ring beside its ends' labels, never nearer the centre than its inner end
  function arcControl(model, a, b) {
    var C = model.C;
    function pol(q) { var u = (q.x - C.x) / C.rx, v = (q.y - C.y) / C.ry; return { r: Math.hypot(u, v), t: Math.atan2(v, u) }; }
    var pa = pol(a), pb = pol(b), turn = pb.t - pa.t;
    if (pa.r < 1e-6) pa.t = pb.t;
    if (pb.r < 1e-6) pb.t = pa.t;
    turn = pb.t - pa.t;
    while (turn > Math.PI) turn -= 2 * Math.PI;
    while (turn < -Math.PI) turn += 2 * Math.PI;
    var half = Math.min(Math.abs(turn) / 2, 1.2), mean = (pa.r + pb.r) / 2, rc = Math.min(mean / Math.cos(half), Math.max(pa.r, pb.r) + FAN_PAST), t = pa.t + turn / 2;
    function at(r) { return { x: C.x + r * Math.cos(t) * C.rx, y: C.y + r * Math.sin(t) * C.ry }; }
    var c = at(rc), inner = Math.min(pa.r, pb.r);
    for (var k = 0; k < 40; k++) {   // never dips nearer the centre than the inner end
      var low = 1e9;
      for (var i = 1; i < 10; i++) { var pp = pol(curveAt({ a: a, c: c, b: b }, i / 10)); if (pp.r < low) low = pp.r; }
      if (low >= inner - 0.004) break;
      rc += 0.01; c = at(rc);
    }
    return c;
  }
  function bendPoint(model, a, b) { return curveAt({ a: a, c: arcControl(model, a, b), b: b }, 0.5); }
  function needsCurve(model, a, b) { return { a: a, c: arcControl(model, a, b), b: b }; }
  function curveAt(q, t) {
    var u = 1 - t;
    return { x: u * u * q.a.x + 2 * u * t * q.c.x + t * t * q.b.x, y: u * u * q.a.y + 2 * u * t * q.c.y + t * t * q.b.y };
  }

  // the rings are only as wide as the marks on them: with every mark at its place, a ring whose marks (a dot and its label) overlap a
  // neighbour's, or the card, grows a little, and every ring outside it with it, until nothing overlaps or the outer ring reaches
  // the frame
  function footBox(n) {
    var m = markBox(n);
    if (!n.label.show) return m;
    var b = labelBoxAt(n, primarySide(n)), x0 = Math.min(m.x, b.x), x1 = Math.max(m.x + m.w, b.x + b.w), y0 = Math.min(m.y, b.y), y1 = Math.max(m.y + m.h, b.y + b.h);
    return { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
  }
  function fitRadii(model) {
    var list = model.list, K = Math.max(1, model.rings), R = model.R.slice(), maxR = ringLimit(model), cd = model.card;
    var cardBox = { x: cd.x - 12, y: cd.y - 12, w: cd.w + 24, h: cd.h + 24 };
    for (var it = 0; it < 150; it++) {
      list.forEach(function (n) { n.da = 0; n.df = 0; place(model, n, 1); });
      var grow = {}, any = false, boxes = list.map(markBox), i, j;
      for (i = 0; i < list.length; i++) {
        if (hit(boxes[i], cardBox, 0)) { grow[list[i].ring] = 1; any = true; }
        for (j = i + 1; j < list.length; j++) {
          if (hit(boxes[i], boxes[j], 8)) { grow[Math.max(list[i].ring, list[j].ring)] = 1; any = true; }
        }
      }
      model.fur.forEach(function (f) {   // two marks joined by a link tag stand far enough apart for the pill to sit between them
        var na = model.nodes[f.a], nb = model.nodes[f.b];
        if (!na || !nb) return;
        var mx = (na.x + nb.x) / 2, my = (na.y + nb.y) / 2, pill = { x: mx - f.w / 2, y: my - f.h / 2, w: f.w, h: f.h };
        if (hit(pill, markBox(na), 6) || hit(pill, markBox(nb), 6)) { grow[Math.max(na.ring, nb.ring)] = 1; any = true; }
      });
      if (!any || R[K] >= maxR) break;
      var add = 0;
      for (var k = 1; k <= K; k++) { if (grow[k]) add += RING_BUMP; R[k] += add; }
      setRadii(model, R);
    }
    list.forEach(function (n) { n.da = 0; n.df = 0; place(model, n, 1); });
  }

  function conflictsOf(model, n, box, placed, pad, extra) {
    var c = 0, size = model.size;
    if (outside(box, size)) c++;
    if (hit(box, model.card, pad)) c++;
    placed.forEach(function (p) { if (p.node !== n && hit(box, p.box, pad)) c++; });
    model.list.forEach(function (m) { if (m !== n && hit(box, markBox(m), pad - 1 + taskGap(m))) c++; });
    (extra || []).forEach(function (f) { if (hit(box, f, pad - 1)) c++; });
    model.specs.forEach(function (sp) { if (lineHits(sp, box, n)) c++; });
    (model.specsOf[n.id] || []).forEach(function (sp) { placed.forEach(function (p) { if (p.node !== n && lineHits(sp, p.box, p.node)) c++; }); });
    return c;
  }

  function labelledOf(model) {
    var order = [];
    ['helper', 'part', 'task'].forEach(function (t) {
      model.list.filter(function (n) { return n.type === t; }).sort(function (a, b) { return (b.f - a.f) || (a.angle - b.angle); })
        .forEach(function (n) { order.push(n); });
    });
    // helpers first (outer ring, widest labels), then parts, then tasks
    return order.filter(function (n) { return n.label.show; });
  }
  function solve(model) {
    var labelled = labelledOf(model), pad = 3, best = null;
    for (var rs = 0; rs < 3 && (!best || best.score > 0) && (!best || WORK <= LIMIT); rs++) {
      var res = attempt(model, labelled, rs, pad, 1);
      if (!best || res.hard < best.hard || (res.hard === best.hard && res.score < best.score)) best = res;
    }
    apply(model, best);
  }
  // the last resort for the arrangement kept: while a label is off the area or covers a mark, a label or the card, the whole drawing
  // (every ring, the marks on them, the lines) is made smaller in steps and the places are searched again; the largest scale with
  // none of those wins, else the one with the fewest (the full size on a tie). Marks, labels and the card keep their sizes.
  function shrink(model) {
    if (!model.hard) return;
    var labelled = labelledOf(model), pad = 3;
    var best = { score: model.overlaps, hard: model.hard, scale: model.scale || 1,
      snap: labelled.map(function (n) { return { id: n.id, da: n.da, side: n.label.side }; }),
      das: model.list.map(function (n) { return { id: n.id, da: n.da, df: n.df }; }) };
    var from = WORK, prev = best.hard;
    LIMIT = WORK + WORK_EACH;
    for (var si = 0; si < SHRINKS.length && best.hard > 0 && WORK - from < SHRINK_WORK; si++) {
      var res = attempt(model, labelled, 0, pad, SHRINKS[si]);
      if (res.hard < best.hard) best = res;
      if (res.hard > prev) break;   // a smaller drawing leaves more: the next is no better
      prev = res.hard;
    }
    apply(model, best);
  }

  function markFits(model, n, placed, pad) {
    var mb = markBox(n), c = 0;
    var cardBox = { x: model.card.x - 8, y: model.card.y - 8, w: model.card.w + 16, h: model.card.h + 16 };
    if (hit(mb, cardBox, 0)) c++;
    model.list.forEach(function (m) { if (m !== n && hit(mb, markBox(m), 2)) c++; });
    placed.forEach(function (p) { if (p.node !== n && hit(mb, p.box, pad - 1)) c++; });
    if (mb.x < 2 || mb.x + mb.w > model.size.w - 2 || mb.y < 2 || mb.y + mb.h > model.size.h - 2) c++;
    return c;
  }

  // the overlap cost of one arrangement: the area of every overlap (labels with labels, marks, the card, tags, "needs"
  // texts and the edge; marks with marks and the card), each box grown by pad; zero when nothing overlaps
  function inter(a, b, pad) {
    var w = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x) + pad, h = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y) + pad;
    return w > 0 && h > 0 ? w * h : 0;
  }
  // a link tag with no clear place on its line (see tagSpot) costs TAG_MISS, so the marks are searched into places where it has one
  var TAG_MISS = +(root.__tm || 1200);
  function missObst(model) {
    var obst = [];
    model.list.forEach(function (m) { obst.push(markBox(m)); if (m.label.show) obst.push(labelBox(m, m.side)); });
    return obst;
  }
  function tagMiss(model, f, obst) {   // `obst`: the boxes of marks and labels as they stand now, when the caller has them already
    var sp = f.spec || (f.spec = tagLine(model, f));
    if (!sp) return 0;
    obst = obst || missObst(model);
    return tagSpot(model, f, geometry(model, sp).q, sp, obst, [], true) ? 0 : TAG_MISS;
  }
  function cost(model, labelled, pad) {
    var t = 0, fu = furniture(model), size = model.size, list = model.list, i, j;
    var boxes = labelled.map(function (n) { return labelBox(n, n.side); });
    var marks = list.map(markBox);
    var card = { x: model.card.x - 8, y: model.card.y - 8, w: model.card.w + 16, h: model.card.h + 16 };
    for (i = 0; i < labelled.length; i++) {
      var b = boxes[i], n = labelled[i];
      if (b.x < SAFE.x) t += (SAFE.x - b.x + 1) * b.h * 2;
      if (b.x + b.w > size.w - SAFE.x) t += (b.x + b.w - size.w + SAFE.x + 1) * b.h * 2;
      if (b.y < SAFE.top) t += (SAFE.top - b.y + 1) * b.w * 2;
      if (b.y + b.h > size.h - SAFE.bottom) t += (b.y + b.h - size.h + SAFE.bottom + 1) * b.w * 2;
      t += inter(b, card, pad) * 2;
      for (j = 0; j < list.length; j++) if (list[j] !== n) t += inter(b, marks[j], pad - 1) * 2;
      for (j = 0; j < fu.length; j++) t += inter(b, fu[j], pad - 1) * 2;
      for (j = i + 1; j < labelled.length; j++) t += inter(b, boxes[j], pad);
      for (j = 0; j < model.specs.length; j++) t += linePen(model.specs[j], b, n) * 2;
    }
    for (i = 0; i < list.length; i++) {
      t += inter(marks[i], card, 0) * 3;
      for (j = i + 1; j < list.length; j++) t += inter(marks[i], marks[j], 2) * 3;
    }
    var obst = fu.length ? missObst(model) : null;
    for (i = 0; i < fu.length; i++) t += tagMiss(model, fu[i], obst);
    return t;
  }

  // the terms of cost() that involve one node (its mark, its label, its lines, the tags beside its curves), each term once
  function partial(model, labelled, n, pad, fu, card, size) {
    WORK++;
    var t = 0, list = model.list, j, m, mb = markBox(n), b, lb;
    t += inter(mb, card, 0) * 3;
    for (j = 0; j < list.length; j++) {
      m = list[j];
      if (m === n) continue;
      t += inter(mb, markBox(m), 2) * 3;
      if (m.label.show) t += inter(labelBox(m, m.side), mb, pad - 1) * 2;
    }
    if (n.label.show) {
      b = labelBox(n, n.side);
      if (b.x < SAFE.x) t += (SAFE.x - b.x + 1) * b.h * 2;
      if (b.x + b.w > size.w - SAFE.x) t += (b.x + b.w - size.w + SAFE.x + 1) * b.h * 2;
      if (b.y < SAFE.top) t += (SAFE.top - b.y + 1) * b.w * 2;
      if (b.y + b.h > size.h - SAFE.bottom) t += (b.y + b.h - size.h + SAFE.bottom + 1) * b.w * 2;
      t += inter(b, card, pad) * 2;
      for (j = 0; j < list.length; j++) {
        m = list[j];
        if (m === n) continue;
        t += inter(b, markBox(m), pad - 1 + taskGap(m)) * 2;
        if (m.label.show) { lb = labelBox(m, m.side); t += inter(b, lb, pad); }
      }
      for (j = 0; j < fu.length; j++) t += inter(b, fu[j], pad - 1) * 2;
    }
    // the lines that end at this mark against every label, and every other line against this mark's label
    var mine = model.specsOf[n.id] || [];
    for (j = 0; j < mine.length; j++) {
      for (var k = 0; k < list.length; k++) if (list[k].label.show) t += linePen(mine[j], labelBox(list[k], list[k].side), list[k]) * 2;
    }
    if (n.label.show) {
      for (j = 0; j < model.specs.length; j++) {
        if (model.specs[j].a !== n.id && model.specs[j].b !== n.id) t += linePen(model.specs[j], b, n) * 2;
      }
    }
    var tags = model.furOf[n.id] || [], obst = tags.length ? missObst(model) : null;
    for (j = 0; j < tags.length; j++) {
      t += tagMiss(model, tags[j], obst);
      for (var q = 0; q < list.length; q++) if (list[q] !== n && list[q].label.show) t += inter(labelBox(list[q], list[q].side), tags[j], pad - 1) * 2;
    }
    return t;
  }

  function clampDa(n, da) { return Math.max(n.lo, Math.min(n.hi, da)); }
  function rng(seed) {
    return function () { seed = (seed + 0x6D2B79F5) | 0; var t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
  }

  var DFS = [0, 0.5, -0.5, 1, -1];   // the offsets from its ring a mark may take, as fractions of its room outward (dhi) or inward (dlo)
  function dfAt(n, k) { var v = DFS[k]; return v >= 0 ? v * n.dhi : -v * n.dlo; }

  // the place (nudge along the ring, offset from the ring, side) a label takes with the other labels where they stand: the first
  // that conflicts with nothing, else the one with the fewest conflicts; `raw` is its conflict count
  function search(model, n, placed, pad) {
    var bestC = 1e9, pick = null;
    for (var ni = 0; ni < NUDGES.length; ni++) {
      if (NUDGES[ni] < n.lo || NUDGES[ni] > n.hi) continue;
      var tried = [];
      for (var dk = 0; dk < DFS.length; dk++) {
        var df = dfAt(n, dk);
        if (tried.indexOf(df) >= 0) continue;
        tried.push(df);
        n.da = NUDGES[ni]; n.df = df; place(model, n, model.s); refreshLines(model, n.id);
        WORK++;
        var mc = markFits(model, n, placed, pad);
        if (mc && (ni > 0 || dk > 0)) continue;
        var sides = SIDES[primarySide(n)];
        for (var k = 0; k < sides.length; k++) {
          var box = labelBox(n, sides[k]);
          var raw = conflictsOf(model, n, box, placed, pad, model.fur) + mc * 3;
          var c = raw + 0.01 * k + Math.abs(NUDGES[ni]) * 0.002 + Math.abs(df) * 5;
          if (c < bestC) { bestC = c; pick = { node: n, da: n.da, df: df, box: box, side: sides[k], raw: raw }; }
          if (raw < 0.5 && c < 0.5 + Math.abs(df) * 5 + 0.2) return pick;
        }
      }
    }
    return pick;
  }

  // one try: each label in turn takes the first place that overlaps nothing placed so far, then, while something still overlaps, the
  // marks involved take better places (polish), and only when that is not enough a seeded random search (restart picks the seed)
  function attempt(model, labelled, restart, pad, s) {
    model.s = s;
    model.list.forEach(function (n) { n.da = 0; n.df = 0; n.flip = false; place(model, n, s); });
    refreshLines(model);
    var placed = [];
    labelled.forEach(function (n) {
      var p = search(model, n, placed, pad);
      n.da = p.da; n.df = p.df; n.flip = p.side !== primarySide(n); place(model, n, s); refreshLines(model, n.id);
      placed.push(p);
    });
    refreshLines(model);
    var c0 = cost(model, labelled, pad);
    if (c0 > 0) {
      polish(model, labelled, s, pad);
      c0 = cost(model, labelled, pad);
    }
    if (c0 > 0) {
      var seed = labelled.length * 7919 + (restart || 0) * 104729, rand = rng(seed), best = c0, cur = c0;
      var bestSnap = model.list.map(function (n) { return [n.da, n.flip, n.df]; });
      var iters = root.__iters || ANNEAL_STEPS, T0 = Math.max(c0 / 20, 200);
      var cardBox = { x: model.card.x - 8, y: model.card.y - 8, w: model.card.w + 16, h: model.card.h + 16 };
      var fu = model.fur;
      for (var it = 0; it < iters && best > 0 && WORK <= LIMIT; it++) {
        var T = T0 * (1 - it / iters) + 1;
        var n = model.list[Math.floor(rand() * model.list.length)];
        if (rand() < 0.6) {   // aim at a mark that is part of an overlap more often
          var tries = 0;
          while (tries++ < 8 && !touching(model, labelled, n, pad)) n = model.list[Math.floor(rand() * model.list.length)];
        }
        var oda = n.da, odf = n.df, ofl = n.flip, before = partial(model, labelled, n, pad, fu, cardBox, model.size);
        if (rand() < 0.65) { var span = n.type === 'helper' ? 60 : 120; n.da = clampDa(n, Math.round((rand() * span - span / 2) * 2) / 2); }
        if (rand() < 0.35) n.df = dfAt(n, Math.floor(rand() * DFS.length));
        if (rand() < 0.2) n.flip = !n.flip;
        place(model, n, s); refreshLines(model, n.id);
        var c = cur - before + partial(model, labelled, n, pad, fu, cardBox, model.size);
        if (c <= cur || rand() < Math.exp((cur - c) / T)) {
          cur = c;
          if (c < best - 1e-6) { best = c; bestSnap = model.list.map(function (m) { return [m.da, m.flip, m.df]; }); }
        } else { n.da = oda; n.df = odf; n.flip = ofl; place(model, n, s); refreshLines(model, n.id); }
      }
      model.list.forEach(function (m, i) { m.da = bestSnap[i][0]; m.flip = bestSnap[i][1]; m.df = bestSnap[i][2]; place(model, m, s); });
      refreshLines(model);
      if (best > 0) polish(model, labelled, s, pad);
    }
    placed = labelled.map(function (n) { return { node: n, da: n.da, box: labelBox(n, n.side), side: n.side }; });
    var sc = countOverlaps(model, placed);
    var snapO = placed.map(function (p) { return { id: p.node.id, da: p.node.da, side: p.side }; });
    var das = model.list.map(function (n) { return { id: n.id, da: n.da, df: n.df }; });
    return { score: sc, hard: model.hard, scale: s, snap: snapO, das: das };
  }

  // while something still overlaps: each mark involved in an overlap takes the best place it can (every nudge along its ring, every
  // offset from it and every side), one after another, until a pass improves nothing
  function polish(model, labelled, s, pad) {
    var cardBox = { x: model.card.x - 8, y: model.card.y - 8, w: model.card.w + 16, h: model.card.h + 16 }, fu = model.fur;
    var span = [0, 4, -4, 8, -8, 12, -12, 18, -18, 26, -26];
    for (var pass = 0; pass < 4 && WORK <= LIMIT; pass++) {
      var improved = false;
      for (var i = 0; i < model.list.length; i++) {
        var n = model.list[i];
        var here = partial(model, labelled, n, pad, fu, cardBox, model.size);
        if (here <= 0 || WORK > LIMIT) continue;
        var oda = n.da, odf = n.df, ofl = n.flip, bestC = here, bda = oda, bdf = odf, bfl = ofl;
        for (var a = 0; a < span.length; a++) {
          var da = n.type === 'helper' ? oda + span[a] / 2 : oda + span[a];
          for (var dk = 0; dk < DFS.length; dk++) {
            for (var fk = 0; fk < 2; fk++) {   // its own side first, then the other
              n.da = clampDa(n, da);
              n.df = dfAt(n, dk); n.flip = fk ? !ofl : ofl; place(model, n, s); refreshLines(model, n.id);
              var c = partial(model, labelled, n, pad, fu, cardBox, model.size);
              if (c < bestC - 1e-6) { bestC = c; bda = n.da; bdf = n.df; bfl = n.flip; }
            }
          }
        }
        n.da = bda; n.df = bdf; n.flip = bfl; place(model, n, s); refreshLines(model, n.id);
        if (bestC < here - 1e-6) improved = true;
      }
      if (!improved) break;
    }
  }

  // does this mark, or its label, overlap something now
  function touching(model, labelled, n, pad) {
    var mb = markBox(n), i;
    if (hit(mb, model.card, 0)) return true;
    for (i = 0; i < model.list.length; i++) if (model.list[i] !== n && hit(mb, markBox(model.list[i]), 2)) return true;
    if (!n.label.show) return false;
    var b = labelBox(n, n.side);
    if (outside(b, model.size) || hit(b, model.card, pad)) return true;
    for (i = 0; i < model.list.length; i++) {
      var m = model.list[i];
      if (m === n) continue;
      if (hit(b, markBox(m), pad - 1 + taskGap(m))) return true;
      if (m.label.show && hit(b, labelBox(m, m.side), pad)) return true;
    }
    return false;
  }

  // label overlaps left: each label against every other label, every mark, the card, each tag and "needs" text, every line (but
  // not beside its own mark) and the area's edge; each mark against the card
  function countOverlaps(model, placed) {
    var sc = 0, fu = furniture(model);
    refreshLines(model);
    placed.forEach(function (p) {
      if (outside(p.box, model.size)) sc++;
      if (hit(p.box, model.card, 0)) sc++;
      model.list.forEach(function (m) { if (m !== p.node && hit(p.box, markBox(m), TASKS_APART ? (m.type === 'task' ? 4 : m.type === 'part' ? 2 : 0) : 0)) sc++; });
      fu.forEach(function (f) { if (hit(p.box, f, 0)) sc++; });
    });
    for (var i = 0; i < placed.length; i++) for (var j = i + 1; j < placed.length; j++) if (hit(placed[i].box, placed[j].box, 0)) sc++;
    model.list.forEach(function (n) { if (hit(markBox(n), model.card, 0)) sc++; });
    model.hard = sc;
    // every line against every label
    placed.forEach(function (p) { model.specs.forEach(function (sp) { if (lineHits(sp, p.box, p.node)) sc++; }); });
    return sc;
  }

  function apply(model, res) {
    var nodes = model.nodes;
    model.scale = res.scale; model.overlaps = res.score; model.hard = res.hard;
    res.das.forEach(function (d) { nodes[d.id].da = d.da; nodes[d.id].df = d.df || 0; });
    res.snap.forEach(function (p) { nodes[p.id].flip = p.side !== primarySide(nodes[p.id]); });
    res.das.forEach(function (d) { place(model, nodes[d.id], res.scale); });
    res.snap.forEach(function (p) {
      var n = nodes[p.id], b = labelBox(n, p.side);
      n.label.box = b; n.label.side = p.side;
      n.label.align = p.side === 'L' ? 'r' : 'l';
      n.label.tagFirst = false;   // the tag (dropped, new) follows the name on both sides
    });
  }

  // ---------- the lines ----------

  function curveD(a, b, k) {
    var mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2, dx = b.x - a.x, dy = b.y - a.y;
    return { a: a, c: { x: mx - dy * k, y: my + dx * k }, b: b };
  }
  function qd(q) { return 'M' + f1(q.a.x) + ' ' + f1(q.a.y) + 'Q' + f1(q.c.x) + ' ' + f1(q.c.y) + ' ' + f1(q.b.x) + ' ' + f1(q.b.y); }
  function splitFirst(q) {
    var c1 = { x: (q.a.x + q.c.x) / 2, y: (q.a.y + q.c.y) / 2 };
    return { a: q.a, c: c1, b: curveAt(q, 0.5) };
  }
  function cardEdge(model, p) {
    var cd = model.card, cx = model.C.x, cy = model.C.y, dx = p.x - cx, dy = p.y - cy;
    var t = Math.min((cd.w / 2 + 4) / Math.abs(dx || 1e-6), (cd.h / 2 + 3) / Math.abs(dy || 1e-6));
    return { x: cx + dx * t, y: cy + dy * t };
  }

  // every line drawn, as a list: which two marks it joins and what kind it is (no positions, so it is made once)
  function curveSpecs(model) {
    var D = model.D, nodes = model.nodes, specs = [], byKey = {}, byPair = {}, byNode = {};
    function known(id) { return id === D.vid || !!nodes[id]; }
    function add(sp) {
      specs.push(sp);
      [sp.a, sp.b].forEach(function (id) { (byNode[id] = byNode[id] || []).push(sp); });
    }
    Object.keys(D.paths).forEach(function (h) {
      var p = D.paths[h];
      p.steps.forEach(function (st, i) {
        if (!known(st.a) || !known(st.b)) return;
        var last = i === p.steps.length - 1 && nodes[st.b] && nodes[st.b].type === 'helper';
        var key = last ? 'last:' + h : 'seg:' + st.a + '>' + st.b;
        var pair = [st.a, st.b].sort().join('|');
        if (!last && byPair[pair]) { var ex = byKey[byPair[pair]]; ex.step = Math.min(ex.step, i); ex.helpers.push(h); return; }
        var sp = { key: key, a: st.a, b: st.b, link: st.link, step: i, last: last, helper: last ? h : null, helpers: [h], file: !!st.file, dim: false };
        byKey[key] = sp;
        if (!last) byPair[pair] = key;
        add(sp);
      });
    });
    var drawnPairs = {};
    specs.forEach(function (sp) { drawnPairs[[sp.a, sp.b].sort().join('|')] = 1; });
    D.links.forEach(function (l) {
      var A = l.from, B = l.to;
      if (!(D.drawnKind[(D.items[A] || {}).kind] && D.drawnKind[(D.items[B] || {}).kind])) return;
      if (!known(A) || !known(B)) return;
      var pair = [A, B].sort().join('|');
      if (drawnPairs[pair]) return;
      drawnPairs[pair] = 1;
      var fa = A === D.vid ? 0 : nodes[A].f, fb = B === D.vid ? 0 : nodes[B].f;
      if (fa > fb) { var t = A; A = B; B = t; }
      add({ key: 'dim:' + pair, a: A, b: B, link: l.link, step: null, last: false, helper: null, helpers: [], file: false, dim: true });
    });
    var seenAt = model.tree.seen;
    function rankOf(id) { return id === D.vid ? -1 : seenAt[id]; }
    specs.forEach(function (sp) { sp.rank = Math.max(rankOf(sp.a), rankOf(sp.b)); });
    model.specs = specs; model.specsOf = byNode;
    // plain dots sized by how connected they are, in a few steps
    var deg = {}, pairs = {};
    specs.forEach(function (sp) {
      var key = [sp.a, sp.b].sort().join('|');
      if (pairs[key]) return;
      pairs[key] = 1;
      [sp.a, sp.b].forEach(function (id) { if (id !== D.vid) deg[id] = (deg[id] || 0) + 1; });
    });
    model.list.forEach(function (n) {
      var d = deg[n.id] || 0;
      if (n.type === 'part') n.r = d <= 1 ? 5 : d === 2 ? 6 : d === 3 ? 7 : 8;
      else if (n.type === 'task') n.r = d <= 2 ? 4 : d === 3 ? 5 : 6;
    });
    furnitureSpecs(model);
  }

  // a line's curve from where its two marks stand now
  function geometry(model, sp) {
    var D = model.D, nodes = model.nodes, C = model.C;
    function pos(id) { return id === D.vid ? { x: C.x, y: C.y } : { x: nodes[id].x, y: nodes[id].y }; }
    var pa = pos(sp.a), pb = pos(sp.b);
    if (sp.a === D.vid) pa = cardEdge(model, pb);
    var q = sp.file || sp.link === 'NEEDS' ? needsCurve(model, pa, pb) : fanCurve(model, pa, pb);
    if (sp.bow) {   // a line bowed to clear a label or to make room for its tag (see bowLines): its control point pushed sideways
      var dx = pb.x - pa.x, dy = pb.y - pa.y, len = Math.hypot(dx, dy) || 1;
      q = { a: q.a, c: { x: q.c.x - dy / len * sp.bow, y: q.c.y + dx / len * sp.bow }, b: q.b };
    }
    return sp.file ? { q: q, bend: curveAt(q, 0.5) } : { q: q };
  }
  // an ordinary step: a slight curve; when the two ends are more than FAN_DEG round the centre from each other (a wide fan from a part)
  // the control point is pushed out until the curve stays as far from the centre (in the outer ring's own units) as its inner end
  function fanCurve(model, a, b) {
    var q = curveD(a, b, 0.07), C = model.C;
    function pol(p) { var u = (p.x - C.x) / C.rx, v = (p.y - C.y) / C.ry; return { r: Math.hypot(u, v), t: Math.atan2(v, u) }; }
    var pa = pol(a), pb = pol(b), d = pb.t - pa.t;
    while (d > Math.PI) d -= 2 * Math.PI;
    while (d < -Math.PI) d += 2 * Math.PI;
    if (pa.r < 1e-6 || pb.r < 1e-6 || Math.abs(d) * 180 / Math.PI <= FAN_DEG) return q;
    var inner = Math.min(pa.r, pb.r), outer = Math.max(pa.r, pb.r), t = pa.t + d / 2, rc = pol(q.c).r, top = outer + FAN_PAST;
    function low(c) {
      var m = 1e9;
      for (var i = 1; i < 10; i++) { var p = pol(curveAt({ a: a, c: c, b: b }, i / 10)); if (p.r < m) m = p.r; }
      return m;
    }
    var c = q.c;
    while (low(c) < inner - 0.004 && rc < top) {
      rc += 0.04;
      c = { x: C.x + rc * Math.cos(t) * C.rx, y: C.y + rc * Math.sin(t) * C.ry };
    }
    return { a: a, c: c, b: b };
  }

  // points along a line, a few pixels apart, with their bounding box: what a label is tested against
  function sample(sp, q) {
    var len = Math.hypot(q.b.x - q.a.x, q.b.y - q.a.y) * 1.15, n = Math.max(6, Math.min(120, Math.ceil(len / LINE_STEP)));
    var pts = [], x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
    for (var i = 0; i <= n; i++) {
      var p = curveAt(q, i / n);
      pts.push(p);
      if (p.x < x0) x0 = p.x; if (p.x > x1) x1 = p.x; if (p.y < y0) y0 = p.y; if (p.y > y1) y1 = p.y;
    }
    sp.pts = pts; sp.bb = { x0: x0, y0: y0, x1: x1, y1: y1 };
  }
  function refreshLines(model, id) {   // after a mark moved (or every mark, with no id): its lines and its tags again
    var list = id == null ? model.specs : (model.specsOf[id] || []);
    list.forEach(function (sp) { sample(sp, geometry(model, sp).q); });
    (id == null ? model.fur : (model.furOf[id] || [])).forEach(function (f) { placeFurniture(model, f); });
  }
  // how many sampled points of a line fall in a label's box (not counting the stretch beside the label's own mark)
  function lineHits(sp, box, own, gap) {
    var bb = sp.bb, g = gap == null ? 1.5 : gap, c = 0;
    if (bb.x1 < box.x - g || bb.x0 > box.x + box.w + g || bb.y1 < box.y - g || bb.y0 > box.y + box.h + g) return 0;
    for (var i = 0; i < sp.pts.length; i++) {
      var p = sp.pts[i];
      if (p.x < box.x - g || p.x > box.x + box.w + g || p.y < box.y - g || p.y > box.y + box.h + g) continue;
      if (own && Math.hypot(p.x - own.x, p.y - own.y) < OWN_MARK) continue;
      c++;
    }
    return c;
  }
  function linePen(sp, box, own) { var h = lineHits(sp, box, own); return h ? 60 + 8 * h : 0; }

  // A line (but a "shares" or "needs" curve) that still runs through a label after the marks are placed is bowed sideways, the
  // smallest of the BOWS that clears every label, every other mark and the card, crosses no other line and stays in the frame. A line
  // with no such bow stays as it is. Marks and labels never move for it.
  var BOWS = [26, -26, 52, -52, 80, -80, 110, -110, 140, -140, 180, -180, 230, -230];
  function segCross(p, p2, q, q2) {
    var d1x = p2.x - p.x, d1y = p2.y - p.y, d2x = q2.x - q.x, d2y = q2.y - q.y, den = d1x * d2y - d1y * d2x;
    if (Math.abs(den) < 1e-9) return false;
    var t = ((q.x - p.x) * d2y - (q.y - p.y) * d2x) / den, u = ((q.x - p.x) * d1y - (q.y - p.y) * d1x) / den;
    return t > 0 && t < 1 && u > 0 && u < 1;
  }
  function bowLines(model) {
    var labelled = labelledOf(model), size = model.size, cd = model.card, changed = false, hadBow = false;
    model.specs.forEach(function (sp) { if (sp.bow) { hadBow = true; sp.bow = 0; } });
    if (hadBow) { refreshLines(model); changed = true; }
    function through(sp, gap) { var c = 0; labelled.forEach(function (n) { c += lineHits(sp, n.label.box, n, gap); }); return c; }
    function clear(sp) {
      if (through(sp, 0)) return false;   // a bow is judged on the label's box itself, with no margin, as the tests do
      var i, j, pts = sp.pts;
      for (i = 0; i < pts.length; i++) {
        var pt = pts[i];
        if (pt.x < SAFE.x || pt.x > size.w - SAFE.x || pt.y < 2 || pt.y > size.h - 2) return false;
        if (i > 2 && i < pts.length - 3) {
          if (pt.x > cd.x - 3 && pt.x < cd.x + cd.w + 3 && pt.y > cd.y - 3 && pt.y < cd.y + cd.h + 3) return false;
          for (j = 0; j < model.list.length; j++) {
            var m = model.list[j];
            if (m.id !== sp.a && m.id !== sp.b && Math.hypot(pt.x - m.x, pt.y - m.y) < m.r + 4) return false;
          }
        }
      }
      for (j = 0; j < model.specs.length; j++) {
        var o = model.specs[j];
        if (o === sp) continue;
        var shared = o.a === sp.a || o.a === sp.b || o.b === sp.a || o.b === sp.b;   // lines that meet at a mark may touch beside it, but not cross away from it
        if (o.bb.x1 < sp.bb.x0 || o.bb.x0 > sp.bb.x1 || o.bb.y1 < sp.bb.y0 || o.bb.y0 > sp.bb.y1) continue;
        for (i = 0; i + 1 < pts.length; i++) for (var k = 0; k + 1 < o.pts.length; k++) {
          var xp = crossAt(pts[i], pts[i + 1], o.pts[k], o.pts[k + 1]);
          if (xp && !(shared && nearEnds(xp, sp, o))) return false;
        }
      }
      return true;
    }
    model.specs.forEach(function (sp) {
      if (!through(sp)) return;
      for (var b = 0; b < BOWS.length; b++) {
        sp.bow = BOWS[b]; sample(sp, geometry(model, sp).q);
        if (clear(sp)) { changed = true; return; }
      }
      sp.bow = 0; sample(sp, geometry(model, sp).q);
    });
    // a tag with no clear place on its line: the line is bowed until the tag has one (the line itself clearing everything as above)
    var obst = tagObstacles(model), placed = [];
    model.fur.forEach(function (f) {
      var sp = tagLine(model, f);
      if (!sp) return;
      if (tagSpot(model, f, geometry(model, sp).q, sp, obst, placed)) { placed.push(tagSpot(model, f, geometry(model, sp).q, sp, obst, placed)); return; }
      var keep = sp.bow || 0;
      for (var b = 0; b < BOWS.length; b++) {
        sp.bow = BOWS[b]; sample(sp, geometry(model, sp).q);
        var spot = clear(sp) && tagSpot(model, f, geometry(model, sp).q, sp, obst, placed);
        if (spot) { placed.push(spot); changed = true; return; }
      }
      sp.bow = keep; sample(sp, geometry(model, sp).q);
    });
    if (changed) {
      var placed = labelled.map(function (n) { return { node: n, box: n.label.box, side: n.label.side }; });
      model.overlaps = countOverlaps(model, placed);
    }
  }

  function segments(model) {
    var segs = {}, dim = [];
    model.specs.forEach(function (sp) {
      var g = geometry(model, sp);
      if (sp.dim) { dim.push({ key: sp.key, a: sp.a, b: sp.b, q: g.q, d: qd(g.q), link: sp.link }); return; }
      segs[sp.key] = { key: sp.key, a: sp.a, b: sp.b, q: g.q, d: qd(g.q), bend: g.bend || null, link: sp.link, step: sp.step, last: sp.last, helper: sp.helper, helpers: sp.helpers, file: sp.file };
    });
    model.segs = segs; model.dim = dim; model.furniture = furniture(model);
    settleTags(model);
  }

  // the tags ("shares a file") and "needs" texts take the clearest place along their own curve: each place from 0.15 to 0.85 of the
  // way along it, on either side, is scored by its distance to every other line, and a place is clear only when it is TAG_LINE from
  // every other line, TAG_CARD from the card, off every label and mark and every tag already placed, and inside the frame. A tag with
  // no clear place is not drawn: its words become the `title` of its own curve.
  function tagObstacles(model) {
    var obst = [];
    model.list.forEach(function (n) { obst.push(markBox(n)); if (n.label.show) obst.push(n.label.box); });
    return obst;
  }
  function tagLine(model, f) {   // the line a tag sits on: the step on the way, else (a helper's last step) its own line
    var own = null;
    model.specs.forEach(function (sp) {
      if (sp.dim || [sp.a, sp.b].sort().join('|') !== f.key) return;
      if (!own || (own.last && !sp.last)) own = sp;
    });
    return own;
  }
  // the clearest place on the curve q (of spec `own`) for tag f: the pill's box, or null
  function tagSpot(model, f, q, own, obst, placed, any) {   // `any`: the first clear place will do (only whether there is one is asked)
    var size = model.size, cd = model.card, best = null, i, g;
    var cardBox = { x: cd.x - TAG_CARD, y: cd.y - TAG_CARD, w: cd.w + 2 * TAG_CARD, h: cd.h + 2 * TAG_CARD };
    function gap(p, b) { var dx = Math.max(b.x - p.x, 0, p.x - b.x - b.w), dy = Math.max(b.y - p.y, 0, p.y - b.y - b.h); return Math.hypot(dx, dy); }
    for (var ti = 0; ti <= 14; ti++) {   // a tag is a small pill sitting on its own curve, at the clearest of fifteen points along it
      var t = 0.15 + ti * 0.05, P = curveAt(q, t);
      var box = { x: P.x - f.w / 2, y: P.y - f.h / 2, w: f.w, h: f.h };
      if (outside(box, size) || hit(box, cardBox, 0)) continue;
      var bad = false;
      for (i = 0; i < obst.length && !bad; i++) if (hit(box, obst[i], 3)) bad = true;
      for (i = 0; i < placed.length && !bad; i++) if (hit(box, placed[i], 3)) bad = true;
      if (bad) continue;
      var near = 1e9;
      for (i = 0; i < model.specs.length && near >= TAG_LINE; i++) {
        var sp = model.specs[i];
        if (sp === own || (sp.dim && sp.key === 'dim:' + f.key)) continue;
        var bb = sp.bb;
        if (bb.x1 < box.x - TAG_LINE || bb.x0 > box.x + box.w + TAG_LINE || bb.y1 < box.y - TAG_LINE || bb.y0 > box.y + box.h + TAG_LINE) continue;
        for (var j = 0; j < sp.pts.length; j++) { g = gap(sp.pts[j], box); if (g < near) { near = g; if (near < TAG_LINE) break; } }   // below TAG_LINE the place is out whatever the exact gap
      }
      if (near < TAG_LINE) continue;
      var sc = Math.min(near, 40) - 30 * Math.abs(t - 0.5);
      if (!best || sc > best.sc) best = { sc: sc, x: box.x, y: box.y, w: box.w, h: box.h };
      if (any) return best;
    }
    return best;
  }
  function settleTags(model) {
    var shown = [], placed = [], obst = tagObstacles(model), hidden = {};
    model.fur.forEach(function (f) {
      var own = null;
      Object.keys(model.segs).forEach(function (k) {   // the curve of a step on the way, else (a helper's last step) its own line
        var sg = model.segs[k];
        if ([sg.a, sg.b].sort().join('|') === f.key && (!own || (own.last && !sg.last))) own = sg;
      });
      if (!own) { f.own = null; shown.push(f); return; }
      f.own = own.key;
      var sp = tagLine(model, f), best = tagSpot(model, f, own.q, sp, obst, placed);
      if (best) { f.x = best.x; f.y = best.y; placed.push(best); shown.push(f); }
      else { own.title = f.text; hidden[f.key] = 1; }
    });
    model.furniture = shown; model.tagless = model.fur.length - shown.length;
  }

  // what each line is, given what each helper has heard: the pure part the tests read. Every line has `tone`, the colour family of what
  // the helpers on its route did (the strongest when several share it: stop, warned, go, late, wait), or `dim` for a link the change
  // did not travel; and `ends`, the ids of the two marks it joins (the card is "card")
  var TONE_OF_KIND = { stop: 'stop', warned: 'warned', go: 'go', soon: 'wait', late: 'late' };
  var TONE_RANK = { stop: 5, warned: 4, go: 3, late: 2, wait: 1 };
  function lines(model, view) {
    view = view || {};
    var hv = view.helpers || {}, focus = view.focus || null, out = [], vid = model.D.vid;
    var focusKeys = {};
    function endsOf(s) { return [s.a === vid ? 'card' : s.a, s.b === vid ? 'card' : s.b]; }
    function toneOf(h) { return TONE_OF_KIND[kindOf(model, view, h)] || 'go'; }
    if (focus && model.D.paths[focus]) {
      model.D.paths[focus].steps.forEach(function (st) {
        Object.keys(model.segs).forEach(function (k) {
          var s = model.segs[k];
          if (s.helpers.indexOf(focus) >= 0 && [s.a, s.b].sort().join() === [st.a, st.b].sort().join()) focusKeys[k] = 1;
        });
      });
    }
    Object.keys(model.segs).forEach(function (k) {
      var s = model.segs[k], inFocus = !!focusKeys[k], ends = endsOf(s);
      if (!s.last) {
        var tone = 'go';
        s.helpers.forEach(function (h, i) { var t = toneOf(h); if (!i || TONE_RANK[t] > TONE_RANK[tone]) tone = t; });
        out.push({ key: k, role: 'route', tone: tone, ends: ends, d: s.d, step: s.step, focus: inFocus, helpers: s.helpers, title: s.title || null });
        return;
      }
      var v = hv[s.helper] || {};
      var kind = v.kind || (model.D.paths[s.helper] && model.D.paths[s.helper].lit ? 'go' : 'soon');
      var own = toneOf(s.helper);
      if (kind === 'soon') {
        out.push({ key: k, role: 'waiting', tone: own, ends: ends, d: s.d, step: s.step, helper: s.helper, focus: inFocus, title: s.title || null });
        var half = splitFirst(s.q);
        out.push({ key: 'half:' + s.helper, role: 'half', tone: own, ends: ends, d: qd(half), dot: half.b, step: s.step, helper: s.helper, focus: inFocus });
      } else if (kind === 'late') {
        out.push({ key: k, role: 'late', tone: own, ends: ends, d: s.d, step: s.step, helper: s.helper, focus: inFocus, title: s.title || null });
      } else {
        out.push({ key: k, role: 'heard', tone: own, ends: ends, d: s.d, step: s.step, helper: s.helper, focus: inFocus, title: s.title || null });
      }
    });
    model.dim.forEach(function (s) { out.push({ key: s.key, role: 'dim', tone: 'dim', ends: endsOf(s), d: s.d }); });
    return out;
  }

  function kindOf(model, view, id) {
    var v = ((view || {}).helpers || {})[id];
    if (v && v.kind) return v.kind;
    var p = model.D.paths[id];
    return p && p.lit ? 'go' : 'soon';
  }

  // the pure layout: what is drawn and where, with no DOM
  function layout(graph, version, measure, size, pins) {
    var m = build(graph, version, measure, size, pins);
    var marks = [];
    m.list.forEach(function (n) {
      marks.push({ id: n.id, type: n.type, name: n.name, x: n.x, y: n.y, f: n.f, r: n.r, ring: n.ring, part: n.part || null,
                   label: n.label.show ? { text: n.label.text, x: n.label.box.x, y: n.label.box.y, w: n.label.box.w, h: n.label.box.h, side: n.label.side, tag: n.label.tagText || null, pins: n.label.pinText || null } : null });
    });
    var cb = contentBoxOf(m);
    return { size: m.size, content: { x: cb.x0, y: cb.y0, w: cb.x1 - cb.x0, h: cb.y1 - cb.y0 }, center: m.C, scale: m.scale, overlaps: m.overlaps, hard: m.hard, work: WORK, card: m.card, marks: marks, model: m,
             lines: function (view) { return lines(m, view); }, furniture: m.furniture, helperIds: m.D.helpers.map(function (h) { return h.id; }) };
  }


  // ---------- the open questions, drawn beside the rest (docs/bloom.md, "Questions") ----------
  // Only when render is given `data.questions` (the Graph screen gives it with the `questions` switch on). Nothing here runs
  // otherwise, and nothing here moves a mark, a label or a line the layout placed: each question, its options and their
  // notes are boxes placed afterwards in the free room around what is already there.
  var Q_PADS = [5, 2, 0], Q_MAX = 6, Q_OPTIONS = 8, Q_NOTES = 3;
  var Q_LINE_COST = 1500, Q_PULL = 2;   // a picked option's cost for each px between it and the part it became
  var Q_CUT = { q: 30, o: 24, n: 26 };

  function qcut(t, n) { t = String(t == null ? '' : t); return t.length > n ? t.slice(0, n - 1) + '…' : t; }
  function qhit(a, b, pad) { return hit(a, b, pad); }
  function inRect(p, b, g) { return p.x >= b.x - g && p.x <= b.x + b.w + g && p.y >= b.y - g && p.y <= b.y + b.h + g; }
  function boxCentre(b) { return { x: b.x + b.w / 2, y: b.y + b.h / 2 }; }

  // where a straight line from the centre of a box towards a point leaves the box
  function leaveBox(b, to) {
    var c = boxCentre(b), dx = to.x - c.x, dy = to.y - c.y;
    if (!dx && !dy) return c;
    var t = Math.min(dx ? (b.w / 2) / Math.abs(dx) : Infinity, dy ? (b.h / 2) / Math.abs(dy) : Infinity);
    return { x: c.x + dx * t, y: c.y + dy * t };
  }
  function shortenTo(from, to, by) {   // the point `by` px before `to` on the way from `from`
    var d = Math.hypot(to.x - from.x, to.y - from.y);
    if (d <= by) return from;
    return { x: to.x - (to.x - from.x) * by / d, y: to.y - (to.y - from.y) * by / d };
  }

  // what is already drawn: marks, their labels, the card, the tags, and the lines as sampled points
  function questionObstacles(lay) {
    var boxes = [], pts = [], labels = [];   // `pills` (filled as the questions are placed) are the boxes of the questions, options and notes
    lay.marks.forEach(function (m) {
      var r = m.type === 'helper' ? 12 : 8;
      boxes.push({ x: m.x - r, y: m.y - r, w: 2 * r, h: 2 * r });
      if (m.label) { var lb = { x: m.label.x, y: m.label.y, w: m.label.w, h: m.label.h }; boxes.push(lb); labels.push(lb); }
    });
    boxes.push({ x: lay.card.x, y: lay.card.y, w: lay.card.w, h: lay.card.h });
    labels.push({ x: lay.card.x, y: lay.card.y, w: lay.card.w, h: lay.card.h });   // a question's line keeps off the card as well
    (lay.furniture || []).forEach(function (f) { boxes.push({ x: f.x, y: f.y, w: f.w, h: f.h }); });
    var m = lay.model, specs = [];
    Object.keys(m.segs || {}).forEach(function (k) { specs.push(m.segs[k].q); });
    (m.dim || []).forEach(function (d) { specs.push(d.q); });
    specs.forEach(function (q) {
      var n = Math.max(6, Math.min(120, Math.ceil(Math.hypot(q.b.x - q.a.x, q.b.y - q.a.y) * 1.15 / 6)));
      for (var i = 0; i <= n; i++) pts.push(curveAt(q, i / n));
    });
    return { boxes: boxes, pts: pts, labels: labels, pills: [], segs: [] };
  }

  // how many labels of the marks, and boxes of other questions, options and notes, the straight line from a to b runs through
  // (a question's line must keep clear of all of them); `own` are the boxes at the line's own ends, which it may touch
  function lineOverLabels(ob, a, b, own) {
    var n = Math.max(2, Math.ceil(Math.hypot(b.x - a.x, b.y - a.y) / 3)), hits = 0, all = ob.labels.concat(ob.pills);
    for (var k = 0; k < all.length; k++) {
      if (own && own.indexOf(all[k]) >= 0) continue;
      for (var i = 0; i <= n; i++) {
        if (inRect({ x: a.x + (b.x - a.x) * i / n, y: a.y + (b.y - a.y) * i / n }, all[k], 2)) { hits += k < ob.labels.length ? 3 : 1; break; }   // a label counts more than a pill
      }
    }
    return hits;
  }

  // how many of the lines already drawn for the questions run through a box (a pill is not put on a line)
  function segsThrough(ob, box) {
    var hits = 0;
    for (var k = 0; k < ob.segs.length; k++) {
      var a = ob.segs[k][0], b = ob.segs[k][1], n = Math.max(2, Math.ceil(Math.hypot(b.x - a.x, b.y - a.y) / 3));
      for (var i = 0; i <= n; i++) if (inRect({ x: a.x + (b.x - a.x) * i / n, y: a.y + (b.y - a.y) * i / n }, box, 1)) { hits++; break; }
    }
    return hits;
  }

  // the best free place for a box of w by h, near `centre`, preferring a direction; the cost of a candidate is its distance, a
  // large number for each thing it would overlap, and a small one for each line of the graph it would lie on
  function qplace(ob, size, w, h, centre, dists, pref, wide, extra, soft, pull) {
    var best = null;
    for (var pi = 0; pi < Q_PADS.length && (!best || best.bad || best.line); pi++) {   // a thinner margin is tried while something overlaps or a line runs over a label
      var next = qplaceWith(ob, size, w, h, centre, dists, pref, wide, extra, Q_PADS[pi], soft, pull);
      if (next && (!best || next.bad < best.bad || (next.bad === best.bad && next.line < best.line))) best = next;
    }
    return best;
  }
  function qplaceWith(ob, size, w, h, centre, dists, pref, wide, extra, pad, soft, pull) {   // the room is looked for with a wide margin first, then a thin one
    var best = null;
    for (var di = 0; di < dists.length; di++) {
      for (var a = 0; a < 360; a += 5) {
        var cx = centre.x + dists[di] * Math.cos(rad(a)), cy = centre.y + dists[di] * Math.sin(rad(a));
        var box = { x: cx - w / 2, y: cy - h / 2, w: w, h: h };
        if (outside(box, size)) continue;
        var cost = dists[di], bad = 0;
        if (pull) cost += Math.hypot(cx - pull.x, cy - pull.y) * Q_PULL;   // a picked option stays near the part it became: a short line leaves the room round it free for the pills placed after
        if (pref != null) cost += Math.abs(norm(a - pref)) * (wide || 0.35);
        for (var i = 0; i < ob.boxes.length; i++) if (qhit(box, ob.boxes[i], pad)) bad++;
        for (var j = 0; j < ob.pts.length; j++) if (inRect(ob.pts[j], box, 2)) cost += 5;
        var link = { x: cx, y: cy }, mid = { x: (centre.x + cx) / 2, y: (centre.y + cy) / 2 };
        for (var k = 0; k < ob.boxes.length; k++) {   // the line back to `centre` should not run over a mark or a label
          var b = ob.boxes[k];
          if ((inRect(mid, b, 1) || inRect({ x: (centre.x * 3 + cx) / 4, y: (centre.y * 3 + cy) / 4 }, b, 1) || inRect({ x: (centre.x + cx * 3) / 4, y: (centre.y + cy * 3) / 4 }, b, 1)) && !inRect(link, b, 1) && !inRect(centre, b, 1)) cost += 300;
        }
        if (extra) { var e = extra(box, { x: cx, y: cy }); bad += e; }
        var line = (soft ? soft(box, { x: cx, y: cy }) : 0) + segsThrough(ob, box);
        cost += line * Q_LINE_COST;   // a line over a label costs more than any distance, less than an overlap
        cost += bad * 10000;
        if (!best || cost < best.cost) best = { box: box, cost: cost, bad: bad, line: line };
      }
    }
    return best;
  }

  function questionsLayout(lay, questions, measure) {
    var size = lay.size, ob = questionObstacles(lay), small = fontSmall(), name = fontName(), nodes = lay.model.nodes, C = lay.center;
    var list = (questions || []).filter(function (q) { return q && q.id; });
    list = list.filter(function (q) { return q.state === 'open'; }).concat(list.filter(function (q) { return q.state !== 'open'; })).slice(0, Q_MAX);
    // a question with a pick has a long line to the part it became: it is placed first, so the other questions' boxes are put clear of that line
    list = list.filter(function (q) { return q.pick; }).concat(list.filter(function (q) { return !q.pick; }));
    var items = [], lines = [], overlaps = 0;
    function take(box, bad) { ob.boxes.push(box); ob.pills.push(box); if (bad) overlaps++; }
    function textBox(type, text, font, h) { return { w: Math.ceil(measure(qcut(text, Q_CUT[type]), font)) + 14, h: h }; }
    function nodePoint(id) { var n = nodes[id]; return n ? { x: n.x, y: n.y } : null; }
    list.forEach(function (q) {
      var anchor = (q.under && nodePoint(q.under.id)) || { x: C.x, y: C.y };
      var onCard = !(q.under && nodePoint(q.under.id));
      var pickTo = q.pick && q.pick.became && nodePoint(q.pick.became.id);
      var qs = textBox('q', q.title, name, 24);
      var qd = []; for (var d = onCard ? 90 : 34; d <= 460; d += 14) qd.push(d);
      var qp = qplace(ob, size, qs.w, qs.h, anchor, qd, null, 0, null, function (box, c) { return lineOverLabels(ob, c, anchor) + (pickTo ? lineOverLabels(ob, c, pickTo) : 0); });   // and the way on to the part a pick became
      if (!qp) return;
      take(qp.box, qp.bad);
      var qbox = qp.box, qc = boxCentre(qbox);
      var out = Math.atan2(qc.y - anchor.y, qc.x - anchor.x) * 180 / Math.PI;
      items.push({ key: 'q:' + q.id, type: 'q', id: q.id, text: qcut(q.title, Q_CUT.q), full: q.title, state: q.state, x: qbox.x, y: qbox.y, w: qbox.w, h: qbox.h, go: '#/question/' + encodeURIComponent(q.id) });
      var from = leaveBox(qbox, anchor), to = onCard ? shortenTo(from, leaveBox({ x: lay.card.x, y: lay.card.y, w: lay.card.w, h: lay.card.h }, qc), 0.2) : shortenTo(from, anchor, 12);   // stops 0.2 px short of the card's edge, so the rounded end is not inside it
      ob.segs.push([from, to]);
      lines.push({ key: 'ask:' + q.id, role: 'ask', d: 'M' + f1(from.x) + ' ' + f1(from.y) + 'L' + f1(to.x) + ' ' + f1(to.y), state: q.state });
      var opts = (q.options || []).slice(0, Q_OPTIONS), placed = {};
      opts.forEach(function (o, i) {
        var os = textBox('o', o.title, small, 20), pref = out + (i - (opts.length - 1) / 2) * (opts.length > 4 ? 40 : 55);
        var od = []; for (var dd = 60; dd <= 460; dd += 8) od.push(dd);
        var picked = q.pick && q.pick.option === o.id && q.pick.became && nodePoint(q.pick.became.id);   // its line to the part it became is kept clear of labels too
        var op = qplace(ob, size, os.w, os.h, qc, od, pref, 0.1, null, function (box, c) {
          return lineOverLabels(ob, qc, c, [qbox]) + (picked ? lineOverLabels(ob, c, picked) : 0);
        }, picked);
        if (!op) return;
        take(op.box, op.bad);
        var ob2 = op.box, oc = boxCentre(ob2);
        placed[o.id] = ob2;
        if (picked) { var ps = leaveBox(ob2, picked); ob.segs.push([ps, shortenTo(ps, picked, 12)]); }   // the pick's line is kept clear by the pills placed after it
        items.push({ key: 'o:' + o.id, type: 'o', id: o.id, text: qcut(o.title, Q_CUT.o), full: o.title, state: o.state, qstate: q.state, x: ob2.x, y: ob2.y, w: ob2.w, h: ob2.h, go: '#/question/' + encodeURIComponent(q.id) });
        var f2 = leaveBox(qbox, oc), t2 = leaveBox(ob2, qc);
        ob.segs.push([f2, t2]);
        lines.push({ key: 'opt:' + o.id, role: 'opt', d: 'M' + f1(f2.x) + ' ' + f1(f2.y) + 'L' + f1(t2.x) + ' ' + f1(t2.y), state: o.state });
        var notes = (o.evidence || []).slice(0, Q_NOTES), nout = Math.atan2(oc.y - qc.y, oc.x - qc.x) * 180 / Math.PI;
        notes.forEach(function (n, j) {
          var ns = textBox('n', n.title, small, 18), sw = Math.ceil(measure(n.stance || '', small)) + 8;
          var nd = []; for (var d3 = 56; d3 <= 420; d3 += 12) nd.push(d3);
          function stanceAt(c, t) { return { x: oc.x + (c.x - oc.x) * t - sw / 2, y: oc.y + (c.y - oc.y) * t - 7, w: sw, h: 14 }; }
          function stanceFree(c, own) {   // the stance word stands on the line: half way, else nearer either end
            var T = [0.5, 0.62, 0.38, 0.72, 0.28];
            for (var ti = 0; ti < T.length; ti++) {
              var sbx = stanceAt(c, T[ti]), ok = !qhit(sbx, own, 0);
              for (var m = 0; m < ob.boxes.length && ok; m++) if (qhit(sbx, ob.boxes[m], 0)) ok = false;
              if (ok) return sbx;
            }
            return null;
          }
          var np = qplace(ob, size, ns.w, ns.h, oc, nd, nout + (j - (notes.length - 1) / 2) * 50, 0.3, function (box, c) { return stanceFree(c, box) ? 0 : 1; }, function (box, c) { return lineOverLabels(ob, oc, c, [ob2]); });
          if (!np) return;
          var nb = np.box, nc = boxCentre(nb);
          var sb = stanceFree(nc, nb) || stanceAt(nc, 0.5);   // asked before the note's own box is counted, as it was when the place was chosen
          take(np.box, np.bad);
          ob.boxes.push(sb);
          items.push({ key: 'n:' + o.id + ':' + n.note, type: 'n', id: n.note, text: qcut(n.title, Q_CUT.n), full: n.title, state: o.state, x: nb.x, y: nb.y, w: nb.w, h: nb.h, go: '#/research/' + encodeURIComponent(n.note) });
          items.push({ key: 'st:' + o.id + ':' + n.note, type: 'st', text: String(n.stance || ''), stance: n.stance, state: o.state, x: sb.x, y: sb.y, w: sb.w, h: sb.h });
          var f3 = leaveBox(ob2, nc), t3 = leaveBox(nb, oc);
          ob.segs.push([f3, t3]);
          lines.push({ key: 'note:' + o.id + ':' + n.note, role: 'note', d: 'M' + f3.x.toFixed(1) + ' ' + f3.y.toFixed(1) + 'L' + t3.x.toFixed(1) + ' ' + t3.y.toFixed(1), state: o.state });
        });
      });
      var pk = q.pick;   // a picked option is joined to the part it became
      if (pk && pk.became && placed[pk.option] && nodePoint(pk.became.id)) {
        var pb = placed[pk.option], target = nodePoint(pk.became.id), s0 = leaveBox(pb, target);
        var e0 = shortenTo(s0, target, 12);
        lines.push({ key: 'pick:' + q.id, role: 'pick', d: 'M' + f1(s0.x) + ' ' + f1(s0.y) + 'L' + f1(e0.x) + ' ' + f1(e0.y), state: 'picked' });
      }
    });
    return { items: items, lines: lines, overlaps: overlaps, count: list.length };
  }

  var qstates = typeof WeakMap === 'function' ? new WeakMap() : null;
  function clearQuestions(wrap) {
    var s = qstates && qstates.get(wrap);
    if (!s) return;
    s.els.forEach(function (el) { if (el.parentNode) el.parentNode.removeChild(el); });
    qstates.delete(wrap);
  }
  var Q_TONE = { supports: 'var(--go)', contradicts: 'var(--stop)' };
  function renderQuestions(wrap, lay, questions, size) {
    var list = Array.isArray(questions) ? questions.filter(function (q) { return q && q.id; }) : [];
    if (!list.length) { clearQuestions(wrap); return { count: 0, overlaps: 0 }; }
    var key = JSON.stringify(list), s = qstates.get(wrap);
    if (s && s.lay === lay && s.key === key && s.els.length && s.els[0].parentNode === wrap) return s.out;
    clearQuestions(wrap);
    var L = questionsLayout(lay, list, browserMeasure), els = [];
    var svg = document.createElementNS(SVGNS, 'svg');
    svg.setAttribute('class', 'gl'); svg.setAttribute('data-bloom', 'questions');
    svg.setAttribute('width', size.w); svg.setAttribute('height', size.h);
    svg.setAttribute('viewBox', '0 0 ' + size.w + ' ' + size.h); svg.setAttribute('fill', 'none');
    svg.setAttribute('style', 'pointer-events:none');
    wrap.appendChild(svg); els.push(svg);
    L.lines.forEach(function (ln) {
      var p = document.createElementNS(SVGNS, 'path');
      var picked = ln.role === 'pick', aside = ln.state === 'set aside';
      p.setAttribute('d', ln.d); p.setAttribute('data-bloom-q', ln.key);
      p.setAttribute('stroke', picked ? COL.core : COL.wait);
      p.setAttribute('stroke-width', picked ? 1.8 : 1.2);
      if (!picked) p.setAttribute('stroke-dasharray', ln.role === 'ask' ? '2 4' : '4 3');
      if (aside) p.setAttribute('stroke-opacity', 0.35);
      svg.appendChild(p);
    });
    L.items.forEach(function (it) {
      var el = document.createElement('div');
      el.setAttribute('data-bloom-q', it.key);
      var aside = it.state === 'set aside', tone = it.type === 'st' ? (Q_TONE[it.stance] || 'var(--text3)') : '';
      var st = 'position:absolute;left:' + Math.round(it.x) + 'px;top:' + Math.round(it.y) + 'px;white-space:nowrap;overflow:hidden;box-sizing:border-box;' +
        (aside ? 'opacity:.45;' : '');
      if (it.type === 'st') {
        st += 'font:600 11px/14px var(--font-text);color:' + tone + ';text-align:center;background:var(--label-back);border-radius:4px;width:' + Math.round(it.w) + 'px;';
      } else {
        var big = it.type === 'q';
        st += 'width:' + Math.round(it.w) + 'px;height:' + Math.round(it.h) + 'px;padding:0 7px;border-radius:' + (big ? 12 : 9) + 'px;' +
          'font:600 ' + (big ? 13 : 11) + 'px/' + (it.h - 2) + 'px var(--font-text);text-overflow:ellipsis;cursor:pointer;' +
          'background:var(--label-back);border:1px ' + (it.type === 'n' ? 'dotted' : 'solid') + ' ' +
          (it.type === 'o' && it.state === 'picked' ? 'rgba(143,227,255,.9)' : big ? 'rgba(143,227,255,.5)' : 'var(--line2)') + ';' +
          'color:' + (it.type === 'n' ? 'var(--text2)' : 'var(--text)') + ';';
      }
      el.setAttribute('style', st);
      el.setAttribute('class', 'gq gq-' + it.type + (aside ? ' gq-aside' : ''));
      if (it.go) el.setAttribute('data-go', it.go);
      if (it.full != null && it.full !== it.text) el.setAttribute('title', it.full);
      el.textContent = it.text;   // always text, never markup
      wrap.appendChild(el); els.push(el);
    });
    var out = { count: L.count, overlaps: L.overlaps }, box = null;   // `box`: what the boxes hold, in layout px, for the screen's fit
    L.items.forEach(function (it) {
      if (!box) box = { x0: it.x, y0: it.y, x1: it.x + it.w, y1: it.y + it.h };
      else { box.x0 = Math.min(box.x0, it.x); box.y0 = Math.min(box.y0, it.y); box.x1 = Math.max(box.x1, it.x + it.w); box.y1 = Math.max(box.y1, it.y + it.h); }
    });
    if (box) out.box = { x: box.x0, y: box.y0, w: box.x1 - box.x0, h: box.y1 - box.y0 };
    qstates.set(wrap, { lay: lay, key: key, els: els, out: out });
    return out;
  }

  // ---------- drawing ----------

  var SVGNS = 'http://www.w3.org/2000/svg';
  var states = typeof WeakMap === 'function' ? new WeakMap() : null;
  var cache = typeof WeakMap === 'function' ? new WeakMap() : null;
  var measures = {};

  function browserMeasure(text, font) {
    var k = font + '|' + text;
    if (measures[k] != null) return measures[k];
    var c = browserMeasure.ctx || (browserMeasure.ctx = document.createElement('canvas').getContext('2d'));
    c.font = font;
    return (measures[k] = c.measureText(text).width);
  }

  function esc(s) { return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'); }

  function svgLayer(wrap, name, size, style) {
    var el = wrap.querySelector('svg[data-bloom="' + name + '"]');
    if (el) return el;
    el = document.createElementNS(SVGNS, 'svg');
    el.setAttribute('class', 'gl'); el.setAttribute('data-bloom', name);
    el.setAttribute('width', size.w); el.setAttribute('height', size.h);
    el.setAttribute('viewBox', '0 0 ' + size.w + ' ' + size.h); el.setAttribute('fill', 'none');
    if (style) el.setAttribute('style', style);
    wrap.appendChild(el);
    return el;
  }

  function sync(layer, specs, st, hooks) {
    // keep one element per key; touch only what changed
    var have = layer.__els || (layer.__els = {}), want = {};
    specs.forEach(function (sp) {
      want[sp.key] = 1;
      var el = have[sp.key], created = false;
      if (!el) {
        el = document.createElementNS(SVGNS, sp.tag || 'path'); have[sp.key] = el; layer.appendChild(el); created = true;
      }
      var sig = JSON.stringify(sp.attrs);
      if (el.__sig !== sig) {
        for (var a in sp.attrs) el.setAttribute(a, sp.attrs[a]);
        if (el.__sig) for (var b in JSON.parse(el.__sig)) if (!(b in sp.attrs)) el.removeAttribute(b);
        el.__sig = sig;
      }
      if (hooks && hooks.each) hooks.each(el, sp, created);
    });
    Object.keys(have).forEach(function (k) {
      if (want[k]) return;
      var el = have[k]; delete have[k];
      if (hooks && hooks.fade && hooks.fade[k] && el.animate) {
        var an = el.animate({ opacity: [1, 0] }, { duration: FILL_MS, fill: 'forwards' });
        an.onfinish = function () { if (el.parentNode) el.parentNode.removeChild(el); };
      } else if (el.parentNode) el.parentNode.removeChild(el);
    });
  }

  function runLight(el, ms, delay) {
    if (!el.animate || !el.getTotalLength) return;
    var len = el.getTotalLength();
    if (!len) return;
    el.animate([{ strokeDasharray: len + ' ' + len, strokeDashoffset: len }, { strokeDasharray: len + ' ' + len, strokeDashoffset: 0 }],
               { duration: ms, delay: delay || 0, fill: 'backwards', easing: 'ease-out' });
  }

  // what the layout depends on: the drawn items and the links between them, the paths' shape, the parts and the version's words;
  // not what each helper has heard (heard items, their links, `lit`, `answer`, `heard_at`)
  function layoutKey(graph, version, pins) {
    var drawn = {}, kinds = { Version: 1, Choice: 1, Work: 1, Agent: 1 };
    var items = (graph.items || []).filter(function (it) { if (kinds[it.kind]) { drawn[it.id] = 1; return true; } return false; })
      .map(function (it) { return [it.id, it.kind, it.name]; });
    var links = (graph.links || []).filter(function (l) { return drawn[l.from] && drawn[l.to]; }).map(function (l) { return [l.from, l.link, l.to]; });
    var paths = (graph.paths || []).map(function (p) {
      var pp = p.path || {};
      return [p.helper, (pp.items || []).map(function (it) { return [it.id, it.kind]; }), (pp.links || []).map(function (l) { return [l.from, l.link, l.to]; })];
    });
    var v = version ? [version.id, version.sentence, version.number] : null;
    var key = [items, links, paths, graph.parts, v, graph.version && graph.version.id || graph.version];
    var counts = pinCounts(pins);
    if (Object.keys(counts).length) key.push(counts);   // with no pins the key is what it always was
    return JSON.stringify(key);
  }

  // the drawing's elements are gone from the area (something emptied it): forget them, so the next render draws everything again
  function forget(wrap, keepLayouts) {
    var old = wrap.querySelectorAll ? wrap.querySelectorAll('[data-bloom]') : [];
    for (var i = 0; i < old.length; i++) if (old[i].parentNode) old[i].parentNode.removeChild(old[i]);
    states.delete(wrap); if (!keepLayouts) cache.delete(wrap);
    clearQuestions(wrap);
  }
  function intact(wrap, st) {
    var h = st.html;
    if (!h || !Object.keys(h).length) return true;
    var any = h.card || h[Object.keys(h)[0]];
    return !!any && any.parentNode === wrap && !!wrap.querySelector('svg[data-bloom="dot"]');
  }

  function stateOf(wrap) {
    var s = states.get(wrap);
    if (!s) { s = { kinds: {}, introDone: {}, labelsSig: '' }; states.set(wrap, s); }
    return s;
  }

  // The area's size as the screen measured it (data.size {w, h}); without it, or with nonsense, the design's 912 x 840.
  // The drawing is laid out at the area's size rounded down to a multiple of STEP (so a window being dragged lays out only now and
  // then), but never below MIN_SIZE, where the labels still fit, and as tall as the area is after the shrink; in a smaller area the screen shrinks the whole drawing to fit
  // (`render` returns `size`, the size it was laid out at, and `scale`, at most 1).
  function sizeOf(sz) {
    var w = sz && +sz.w, h = sz && +sz.h;
    if (!(w > 0) || !(h > 0)) return { w: 912, h: 840, scale: 1 };
    var lw = Math.max(MIN_SIZE.w, Math.floor(w / STEP) * STEP), fit = Math.min(1, w / lw);
    var lh = Math.max(MIN_SIZE.h, Math.floor(h / fit / STEP) * STEP);   // a narrow room is laid out taller, so the shrunk drawing still fills its height
    return { w: lw, h: lh, scale: Math.min(1, w / lw, h / lh) };
  }

  // Where the screen puts the drawing in its room: `out` is what `render` returned (`size`, `scale`, `content`), `size` {w, h} the room,
  // `keepClear` the box of a banner over the room's top ({bottom} or {y, h}, in room px) or null. With nothing to keep clear the drawing is
  // centred by its laid-out size; with a banner its content (card, marks, labels, tags, question boxes) is kept CLEAR_GAP px below the banner's
  // bottom: moved down when the room below allows (above the bottom band), else shrunk by the least that makes it fit. Pure, no DOM.
  var CLEAR_GAP = 8;
  function fitInRoom(out, size, keepClear) {
    var sc = out.scale > 0 ? out.scale : 1;
    var left = Math.max(0, Math.round((size.w - out.size.w * sc) / 2)), top = Math.max(0, Math.round((size.h - out.size.h * sc) / 2));
    var c = out.content, qb = out.questions && out.questions.box, bottom = keepClear && (keepClear.bottom != null ? keepClear.bottom : keepClear.y + keepClear.h);
    if (!c || !(bottom >= 0)) return { left: left, top: top, scale: sc };
    if (qb) {   // the question boxes are part of what is drawn
      var qx = Math.min(c.x, qb.x), qy = Math.min(c.y, qb.y);
      c = { x: qx, y: qy, w: Math.max(c.x + c.w, qb.x + qb.w) - qx, h: Math.max(c.y + c.h, qb.y + qb.h) - qy };
    }
    var need = bottom + CLEAR_GAP, floor = size.h - SAFE.bottom;
    var r = Math.round(sc * 1000) / 1000;   // the screen sets the scale to three places
    var y0 = top + c.y * r, y1 = top + (c.y + c.h) * r;
    if (y0 >= need) return { left: left, top: top, scale: sc };
    var shift = need - y0;
    if (y1 + shift <= floor) return { left: left, top: top + Math.ceil(shift), scale: sc };
    var k = Math.floor(Math.max(0.05, (floor - need) / c.h) * 1000) / 1000;   // the least scale that holds the content between the banner and the bottom band
    return { left: Math.max(0, Math.round((size.w - out.size.w * k) / 2)), top: Math.ceil(need - c.y * k), scale: k };
  }

  function render(wrap, data) {
    if (!data || !data.graph) {   // nothing to draw: clear the area and forget what was drawn
      forget(wrap);
      return { overlaps: 0, lit: 0, dark: 0, late: 0, labels: 0 };
    }
    var graph = data.graph, view = data.view || {}, reduced = !!data.reducedMotion;
    var size = sizeOf(data.size);
    var had = states.get(wrap);
    if (had && !intact(wrap, had)) { forget(wrap); had = null; }
    else if (had && (had.w !== size.w || had.h !== size.h)) {   // the area changed size: laid out and drawn again, the opening light kept as done
      var done = had.introDone;
      forget(wrap, true);
      stateOf(wrap).introDone = done;
    }
    var st = stateOf(wrap);
    st.w = size.w; st.h = size.h;
    // the layout depends on what is drawn, not on what each helper has heard, so it is kept between polls
    var sig = layoutKey(graph, data.version, data.pins) + '#' + fontEpoch + '#' + size.w + 'x' + size.h;   // a face that loads late measures the labels again
    var cached = cache.get(wrap) || { sigs: [], lays: {} }, lay = cached.lays[sig];   // the last few sizes are kept, so the dock shown and hidden again lays out only once each
    if (!lay) {
      lay = layout(graph, data.version, browserMeasure, size, data.pins);
      cached.lays[sig] = lay; cached.sigs.push(sig);
      while (cached.sigs.length > 4) delete cached.lays[cached.sigs.shift()];
      cache.set(wrap, cached);
    }
    var m = lay.model, D = m.D;
    var specs = lines(m, view);
    var focus = view.focus || null;

    var first = !st.vid || st.vid !== D.vid;
    var intro = first && !st.introDone[D.vid] && !!view.justSigned && !reduced;
    var fill = {};          // helpers whose last step turns lit now
    var fade = {};
    if (!first && !reduced) {
      Object.keys(D.paths).forEach(function (h) {
        var was = st.kinds[h], now = kindOf(m, view, h);
        var heardNow = now !== 'soon' && now !== 'late';
        if ((was === 'soon' || was === 'late') && heardNow) { fill['last:' + h] = 1; fade['half:' + h] = 1; fade['wait:last:' + h] = 1; fade['late:last:' + h] = 1; fade['dot:' + h] = 1; }
        if (was === 'soon' && now === 'late') { fade['dot:' + h] = 1; fade['half:' + h] = 1; }
      });
    }
    st.vid = D.vid; st.introDone[D.vid] = true;
    var kinds = {};
    Object.keys(D.paths).forEach(function (h) { kinds[h] = kindOf(m, view, h); });

    // rings (only where marks sit), the links the change did not travel, the lines of the change's routes, the pulse dot: one thin line
    // style, colour by what the helpers did. No layer takes the pointer on its own (as the questions layer): only a line that is a helper's
    // or has hover words does, on its stroke
    var L = {
      ring: svgLayer(wrap, 'ring', size, 'pointer-events:none'), dim: svgLayer(wrap, 'dim', size, 'pointer-events:none'),
      glow: svgLayer(wrap, 'glow', size, 'filter:blur(5px);pointer-events:none'),
      core: svgLayer(wrap, 'core', size, 'pointer-events:none'), dot: svgLayer(wrap, 'dot', size, 'pointer-events:none')
    };
    var onRing = {};   // one faint guide for each kind of mark that has marks, at the first ring of that kind
    m.list.forEach(function (n) { if (!(n.type in onRing) || n.ring < onRing[n.type]) onRing[n.type] = n.ring; });
    var rings = Object.keys(onRing).map(function (t) {
      return { key: 'ring:' + t, tag: 'circle', attrs: { cx: f1(m.C.x), cy: f1(m.C.y), r: Math.round(m.R[onRing[t]] * m.scale), stroke: COL.ring, 'stroke-width': 1 } };
    });
    sync(L.ring, rings, st);
    var dim = [], glow = [], core = [], dots = [];
    var focusKind = focus ? kindOf(m, view, focus) : null, notHeardFocus = focusKind === 'soon' || focusKind === 'late';
    specs.forEach(function (sp) {
      var who = sp.helper ? { 'data-helper': sp.helper, 'data-role': sp.role, 'pointer-events': 'stroke' } : {};   // a helper's own last-step line says whose and which
      var base = { d: sp.d, 'stroke-width': LINE_W, 'stroke-linecap': 'round', 'data-ends': sp.ends.join(' '), 'data-tone': sp.tone };
      if (sp.role === 'dim') { dim.push({ key: sp.key, attrs: assign({ stroke: COL.dim }, base) }); return; }
      var dashed = sp.role === 'waiting' || sp.role === 'late' || (sp.role === 'route' && (sp.tone === 'wait' || sp.tone === 'late'));
      var colour = sp.tone === 'wait' ? COL.wait : COL[sp.tone] || COL.go;
      // a focus on a helper keeps that route at full strength and the others quieter (the heard ones a little less so while a helper that has not heard is focused)
      var strong = !focus || sp.focus, keep = !strong && notHeardFocus;
      var attrs = assign({ stroke: colour }, base);
      if (dashed) attrs['stroke-dasharray'] = '5 4';
      else if (strong || keep) {   // a lit solid line has a soft glow of its own colour under it (one blur on the whole layer)
        glow.push({ key: 'g:' + sp.key, attrs: { d: sp.d, stroke: colour, 'stroke-width': GLOW_W, 'stroke-linecap': 'round', 'stroke-opacity': strong ? GLOW_A : GLOW_A_KEEP, 'data-ends': sp.ends.join(' '), 'data-tone': sp.tone }, sp: sp });
      }
      if (!strong && !keep) attrs['stroke-opacity'] = 0.4;
      var key = sp.role === 'waiting' ? 'wait:' + sp.key : sp.role === 'late' ? 'late:' + sp.key : sp.key;
      core.push({ key: key, attrs: assign(attrs, who), sp: sp });
      if (sp.role === 'half') dots.push({ key: 'dot:' + sp.helper, tag: 'circle', attrs: { cx: f1(sp.dot.x), cy: f1(sp.dot.y), r: 3.2, fill: COL.dot, 'data-ends': sp.ends.join(' ') } });
    });
    sync(L.dim, dim, st);
    function hoverWords(el, s) {   // a link tag with no clear place on its curve is a hover text on the curve
      if (s.title) {
        el.setAttribute('pointer-events', 'stroke');
        if (!el.__title) { el.__title = document.createElementNS(SVGNS, 'title'); el.appendChild(el.__title); }
        if (el.__title.textContent !== s.title) el.__title.textContent = s.title;
      } else if (el.__title) { el.removeChild(el.__title); el.__title = null; if (!el.getAttribute('data-helper')) el.removeAttribute('pointer-events'); }
    }
    function lightUp(el, sp, created) {   // the sign-in draw-in and the heard fill run on a line and on its glow alike
      var s = sp.sp; if (!s) return;
      if (s.role === 'waiting' || s.role === 'late') return;
      if (intro && created && s.step != null) runLight(el, SIGNIN_STEP_MS, s.step * SIGNIN_STEP_MS);
      else if (created && fill[s.key] && !reduced) runLight(el, FILL_MS, 0);
    }
    var fadeGlow = {};
    Object.keys(fade || {}).forEach(function (k) { fadeGlow['g:' + k] = fade[k]; });
    sync(L.glow, glow, st, { fade: fadeGlow, each: lightUp });
    sync(L.core, core, st, { fade: fade, each: function (el, sp, created) {
      if (!sp.sp) return;
      hoverWords(el, sp.sp);
      lightUp(el, sp, created);
    } });
    sync(L.dot, dots, st, { fade: fade, each: function (el, sp, created) {
      if (created && !reduced && el.animate) {
        el.__pulse = el.animate({ opacity: [1, 0.35, 1] }, { duration: PULSE_MS, iterations: Infinity, easing: 'ease-in-out' });
      }
    } });
    Object.keys(L.dot.__els || {}).forEach(function (k) {   // reduced motion: a pulse that was running stops
      var el = L.dot.__els[k];
      if (reduced && el.__pulse) { el.__pulse.cancel(); el.__pulse = null; }
    });

    // the card, the marks and the labels
    var htmlEls = st.html || (st.html = {});
    var want = {};
    function put(key, cls, style, html, helper, node) {
      want[key] = 1;
      var el = htmlEls[key];
      if (!el) { el = htmlEls[key] = document.createElement('div'); el.setAttribute('data-bloom', key); wrap.appendChild(el); el.__sig = {}; }
      var g = el.__sig;   // each part is touched only when it changed
      if (g.cls !== cls) { el.className = cls; g.cls = cls; }
      if (g.style !== style) { el.setAttribute('style', style); g.style = style; }
      if (g.html !== html) { el.innerHTML = html; g.html = html; g.dotc = undefined; g.line = undefined; }   // new contents: the dot class and second line are put back
      if (g.helper !== (helper || '')) { if (helper) el.setAttribute('data-helper', helper); else el.removeAttribute('data-helper'); g.helper = helper || ''; }
      if (g.node !== (node || '')) { if (node) el.setAttribute('data-node', node); else el.removeAttribute('data-node'); g.node = node || ''; }
      return el;
    }
    // a helper's label: the name, then a dot and the second line; a new second line changes only the dot's class and the text
    function putHelperLabel(n, cls, pos, dotc, line) {
      var key = 'lb:' + n.id, el = put(key, cls, pos, '<span class="n">' + esc(n.label.text) + '</span><span class="s"><span class="dot"></span></span>', n.id, n.id);
      var s = el.lastChild, dot = s.firstChild, g = el.__sig;
      if (g.dotc !== dotc) { dot.className = dotc; g.dotc = dotc; }
      if (g.line !== line) {
        if (s.childNodes.length > 1) s.lastChild.nodeValue = line; else s.appendChild(document.createTextNode(line));
        g.line = line;
      }
    }
    function setTitle(n) {   // a cut name keeps its whole text as the label's title
      var el = htmlEls['lb:' + n.id], full = n.label.text !== n.name ? n.name : '';
      if (el && el.__sig.title !== full) { if (full) el.setAttribute('title', full); else el.removeAttribute('title'); el.__sig.title = full; }
    }
    var anyLit = specs.some(function (sp) { return sp.role === 'route' || sp.role === 'heard' || sp.role === 'half'; });
    var cd = m.card;
    put('card', 'gcard small' + (anyLit && !focus ? ' lit' : '') + (view.cardSelected ? ' sel' : ''),
        'left:' + Math.round(cd.x) + 'px;top:' + Math.round(cd.y) + 'px;width:' + cd.w + 'px',
        '<span class="l">Change' + (cd.number != null ? '<span class="grow"></span><span class="tag">v' + esc(cd.number) + '</span>' : '') + '</span>' +
        '<span class="s" style="font-weight:700">' + esc(cd.sentence) + '</span>', null, 'card');
    var litN = 0, darkN = 0, lateN = 0, labels = 0;
    m.list.forEach(function (n) {
      var dia = 2 * n.r, at = 'left:' + Math.round(n.x - n.r) + 'px;top:' + Math.round(n.y - n.r) + 'px';
      if (n.type === 'part') {
        var mk = n.part === 'dropped' ? 'goes dropped' : n.part === 'new' ? 'new' : 'stays kept';
        put('mk:' + n.id, 'bn p ' + mk, at + ';width:' + dia + 'px;height:' + dia + 'px', '', null, n.id);
      } else if (n.type === 'task') {
        put('mk:' + n.id, 'bn t', at + ';width:' + dia + 'px;height:' + dia + 'px', '', null, n.id);
      } else {
        var k = kindOf(m, view, n.id), cls = 'bh';
        if (k === 'soon') cls += ' soon'; else if (k === 'late') cls += ' late' + (focus === n.id ? ' sel' : '');
        else { cls += ' ' + (k === 'stop' || k === 'warned' ? k : 'go'); if (focus && focus !== n.id && !notHeardFocus) cls += ' dim'; }
        if (k !== 'soon' && k !== 'late') litN++; else darkN++;
        if (k === 'late') lateN++;
        put('mk:' + n.id, cls, at, esc((n.name.match(/[A-Za-z0-9]/) || [''])[0].toUpperCase()), n.id, n.id);
      }
      if (!n.label.show) return;
      labels++;
      var b = n.label.box, al = n.label.align, pos;
      if (al === 'l') pos = 'left:' + Math.round(b.x) + 'px;top:' + Math.round(b.y) + 'px';
      else pos = 'right:' + Math.round(size.w - (b.x + b.w)) + 'px;top:' + Math.round(b.y) + 'px';
      var inner;
      if (n.type === 'part') {
        var tone = n.part === 'dropped' ? 'goes' : n.part === 'new' ? 'new' : 'stays';
        var tg = (n.label.tagText ? '<span class="tg ' + tone + '">' + n.label.tagText + '</span>' : '') +
          (n.label.pinText ? '<span class="tg pins">' + esc(n.label.pinText) + '</span>' : '');
        inner = '<span class="n ' + tone + '">' + esc(n.label.text) + tg + '</span>';
      } else if (n.type === 'task') inner = '<span class="n">' + esc(n.label.text) + '</span>';
      else {
        var hv = (view.helpers || {})[n.id] || {}, kk = kindOf(m, view, n.id);
        var dotc = kk === 'soon' ? 'dot hollow' : kk === 'late' ? 'dot hollow attn' : 'dot ' + (kk === 'go' || kk === 'warned' || kk === 'stop' ? kk : 'go');
        putHelperLabel(n, 'bl' + (al === 'r' ? ' r' : ''), pos, dotc, hv.line || '');
        setTitle(n);
        return;
      }
      put('lb:' + n.id, 'bl' + (n.type === 'task' ? ' tl' : '') + (al === 'r' ? ' r' : ''), pos, inner, null, n.id);
      setTitle(n);
    });
    // "shares a file" tags and "needs" texts
    m.furniture.forEach(function (f) {
      var key = 'fu:' + f.key;
      want[key] = 1;
      var el = htmlEls[key];
      if (!el) { el = htmlEls[key] = document.createElement('span'); el.setAttribute('data-bloom', key); wrap.appendChild(el); }
      var cls = f.kind === 'tag' ? 'gtag' : 'gtag needs';
      var style = 'left:' + Math.round(f.x) + 'px;top:' + Math.round(f.y) + 'px';
      var own = f.own && m.segs[f.own], ea = own ? own.a : f.a, eb = own ? own.b : f.b;   // the ends of the tag's own line
      var ends = (ea === D.vid ? 'card' : ea) + ' ' + (eb === D.vid ? 'card' : eb);
      var sg = cls + '|' + style + '|' + f.text + '|' + ends;
      if (el.__sig !== sg) { el.className = cls; el.setAttribute('style', style); el.setAttribute('data-ends', ends); el.textContent = f.text; el.__sig = sg; }
    });
    Object.keys(htmlEls).forEach(function (k) {
      if (!want[k]) { var el = htmlEls[k]; if (el.parentNode) el.parentNode.removeChild(el); delete htmlEls[k]; }
    });
    // z-order: the card, marks and labels stay above the lines (they are appended after the layers)
    st.kinds = kinds;
    var result = { size: { w: size.w, h: size.h }, scale: size.scale, overlaps: m.overlaps, lit: litN, dark: darkN, late: lateN, labels: labels };
    result.content = lay.content;
    if (data.questions != null || qstates.has(wrap)) result.questions = renderQuestions(wrap, lay, data.questions, size);
    return result;
  }

  var Bloom = {
    render: render, layout: layout, questionsLayout: questionsLayout, lines: function (lay, view) { return lines(lay.model, view); },
    versionNumber: versionNumber, layoutKey: layoutKey, areaSize: sizeOf, fitInRoom: fitInRoom,
    colours: COL,
    fonts: { get name() { return fontName(); }, get small() { return fontSmall(); } },
    // the page calls this when the text face has loaded (or --font-text changed): labels are measured again
    fontsChanged: function () { face = null; fontEpoch++; measures = {}; }
  };
  root.Bloom = Bloom;
  if (typeof module !== 'undefined' && module.exports) module.exports = Bloom;
})(typeof window !== 'undefined' ? window : globalThis);
