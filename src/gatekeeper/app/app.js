// The app's frame and the Graph screen's panel (docs/app-screens.md). A classic script, no outside
// library. Every word is a fixed word of the design or a value read from the page server; where the
// data lacks a value, the slot is left out. The graph's drawing is bloom.js (window.Bloom).
(function () {
  'use strict';

  var LATE_AFTER_S = 30;   // a helper not heard this many seconds after signing is late
  var CHANGES_EVERY_MS = 1000;
  var SLOW_EVERY_MS = 2000;

  // ---- small helpers ----
  function esc(t) {
    return String(t == null ? '' : t).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function ico(path) {
    return '<svg class="ico" width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" ' +
      'stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round">' + path + '</svg>';
  }
  var ICON = {
    chevron: '<path d="M4.5 5.5L7 8l2.5-2.5"/>',
    search: '<circle cx="6.2" cy="6.2" r="3.4"/><path d="M8.8 8.8l2.8 2.8"/>',
    pencil: '<path d="M9.2 2.8l2 2L5 11H3v-2z"/>',
    product: '<path d="M2.5 6.5 7 2.5l4.5 4v5h-9z"/><path d="M5.6 11.5V8.6h2.8v2.9"/>',
    notes: '<rect x="2.5" y="3" width="9" height="8" rx="1.5"/><path d="M8.5 3v8"/>',
    helpers: '<rect x="2.5" y="4.5" width="9" height="7" rx="2"/><path d="M7 4.5V2.5"/>' +
      '<circle cx="5.3" cy="8" r=".7" fill="currentColor" stroke="none"/>' +
      '<circle cx="8.7" cy="8" r=".7" fill="currentColor" stroke="none"/>',
    graph: '<circle cx="3.2" cy="7" r="1.5"/><circle cx="10.8" cy="3.4" r="1.5"/><circle cx="10.8" cy="10.6" r="1.5"/>' +
      '<path d="M4.6 6.3l4.8-2.3M4.6 7.7l4.8 2.3"/>',
    braces: '<path d="M5 2.5c-1.2 0-1.6.6-1.6 1.6v1.3c0 .8-.4 1.3-1.2 1.6.8.3 1.2.8 1.2 1.6v1.3c0 1 .4 1.6 1.6 1.6M9 2.5c1.2 0 1.6.6 1.6 1.6v1.3c0 .8.4 1.3 1.2 1.6-.8.3-1.2.8-1.2 1.6v1.3c0 1-.4 1.6-1.6 1.6"/>',
    plus: '<path d="M7 3v8M3 7h8"/>',
    laptop: '<path d="M2.5 4h9M4.2 7h5.6M5.8 10h2.4"/>',
    copy: '<rect x="5" y="5" width="6.5" height="6.5" rx="1.2"/>' +
      '<path d="M9 5V3.7a1.2 1.2 0 0 0-1.2-1.2H3.7a1.2 1.2 0 0 0-1.2 1.2v4.1A1.2 1.2 0 0 0 3.7 9H5"/>'
  };
  function setHtml(el, html) {
    if (el._html !== html) { el._html = html; el.innerHTML = html; }
  }
  function ms(iso) { var t = Date.parse(iso); return isNaN(t) ? null : t; }
  function pad(n) { return (n < 10 ? '0' : '') + n; }
  function clockTime(iso) {   // HH:MM in the browser's own time zone
    var t = ms(iso);
    if (t == null) return '';
    var d = new Date(t);
    return pad(d.getHours()) + ':' + pad(d.getMinutes());
  }
  function dur(seconds) {     // under a minute in seconds, then whole minutes, from 60 minutes hours and minutes
    var s = Math.max(0, Math.round(seconds));
    if (s < 60) return s + ' s';
    var m = Math.floor(s / 60);
    if (m < 60) return m + ' min';
    var h = Math.floor(m / 60);
    return h > 99 ? '>99 h' : h + ' h ' + (m % 60) + ' min';   // the longest text: "99 h 59 min"
  }
  function first(text) { return text ? String(text).trim().charAt(0).toUpperCase() : ''; }
  function plural(n, one, many) { return n + ' ' + (n === 1 ? one : many); }
  function versionTag(graph, id) {   // "v2" from Bloom's count of the version's place; no tag without it
    var B = window.Bloom;
    if (!B || typeof B.versionNumber !== 'function') return null;
    var n;
    try { n = B.versionNumber(graph, id); } catch (e) { return null; }
    if (n == null || n === '') return null;
    n = String(n);
    return /^v/.test(n) ? n : 'v' + n;
  }
  function cutShort(text) {   // "Volunteers sign up by text…"
    text = String(text || '').trim();
    if (text.length <= 28) return text;
    var cut = text.slice(0, 28), at = cut.lastIndexOf(' ');
    if (at > 0) cut = cut.slice(0, at);
    return cut.replace(/[\s,;:.\-]+$/, '') + '…';
  }

  // ---- state: the last good answer of each address ----
  var state = {
    changes: null,
    graph: null,
    helpers: null,
    copies: null, copiesAt: 0,   // performance.now() when the copies answer arrived
    selection: null              // null (automatic), {type: 'card'} or {type: 'helper', id}
  };

  function drawnVersion() {      // the newest version with current: true (changes come newest first)
    var list = state.changes && state.changes.changes;
    if (!list) return null;
    for (var i = 0; i < list.length; i++) if (list[i].current) return list[i];
    return null;
  }

  // The session clock (ms): the largest of each other copy's newest record time plus the time since
  // that copy was last read (in the server's clock) and, when this copy has records of its own, the
  // server's clock; plus the time since the copies answer arrived.
  function sessionNow() {
    var c = state.copies;
    if (!c) return null;
    var served = ms(c.served_at);
    if (served == null) return null;
    var best = null;
    (c.others || []).forEach(function (o) {
      var rec = ms(o.newest_record_at), got = ms(o.last_received_at);
      if (rec == null || got == null) return;
      var t = rec + (served - got);
      if (best == null || t > best) best = t;
    });
    if ((c.own_records || 0) > 0 && (best == null || served > best)) best = served;
    if (best == null) best = served;
    return best + (performance.now() - state.copiesAt);
  }

  function helperRecord(id) {
    var list = state.helpers && state.helpers.helpers;
    if (!list) return null;
    for (var i = 0; i < list.length; i++) if (list[i].id === id) return list[i];
    return null;
  }

  // ---- what the data says about each helper on the drawn version ----
  var KIND_OF = { 'stop': 'stop', 'warning': 'warned', 'carry on': 'go' };
  var WORD_OF = { stop: 'Stopped', warned: 'Warned', go: 'Carried on' };
  var LINE_OF = { stop: 'Stopped after ', warned: 'Warned after ', go: 'Carried on after ' };

  function worked(ver, graph, now) {
    var verAt = ms(ver.at);
    var elapsed = (now != null && verAt != null) ? Math.max(0, (now - verAt) / 1000) : null;
    var views = {}, rows = [];
    (graph.paths || []).forEach(function (p) {
      var kind, line, wait = null;
      var heardAt = ms(p.heard_at);
      if (p.lit && KIND_OF[p.answer]) {
        kind = KIND_OF[p.answer];
        var after = (heardAt != null && verAt != null) ? Math.max(0, (heardAt - verAt) / 1000) : null;
        line = after == null ? WORD_OF[kind] : LINE_OF[kind] + dur(after);
        wait = after;
      } else if (elapsed != null && elapsed >= LATE_AFTER_S) {
        kind = 'late'; line = 'Not heard for ' + dur(elapsed); wait = elapsed;
      } else {
        kind = 'soon'; line = 'Not heard yet'; wait = elapsed;
      }
      views[p.helper] = { kind: kind, line: line };
      rows.push({ path: p, kind: kind, wait: wait });
    });
    return { views: views, rows: rows, elapsed: elapsed };
  }

  // The automatic choice, or the one the person pressed.
  function choose(work) {
    var late = work.rows.filter(function (r) { return r.kind === 'late'; });
    var sel = state.selection;
    if (sel && sel.type === 'card') return { focus: null, card: true };
    if (sel && sel.type === 'helper' && work.views[sel.id]) return { focus: sel.id, card: false };
    if (late.length) return { focus: late[0].path.helper, card: false };
    return { focus: null, card: true };
  }

  // ---- the frame ----
  var ROUTES = {
    graph: { name: 'Graph', built: true },
    product: { name: 'Product' },
    notes: { name: 'Notes' },
    helpers: { name: 'AI helpers' }
  };
  function route() {
    var m = /^#\/(\w+)/.exec(location.hash || '');
    return m && ROUTES[m[1]] ? m[1] : 'graph';
  }

  function navItem(key, icon, label, count, active) {
    return '<div class="ni' + (active ? ' act' : '') + '" data-route="' + key + '">' + ico(icon) + label +
      '<span class="cnt">' + count + '</span></div>';
  }

  function sidebarHtml(ctx) {
    var ver = ctx.ver, cur = ctx.route;
    var idea = ver && ver.idea ? ver.idea : '';
    var nHelpers = state.helpers && state.helpers.helpers ? state.helpers.helpers.length :
      (ctx.graph ? (ctx.graph.paths || []).length : null);
    var dot = ctx.lateCount > 0 ? '<span class="dot attn"></span>' : '';
    var h = '<div class="ws"><span class="wsav">' + esc(first(idea)) + '</span><b>' + esc(idea) + '</b>' +
      ico(ICON.chevron) + '<span class="grow"></span><span class="ib inert">' + ico(ICON.search) +
      '</span><span class="ib inert">' + ico(ICON.pencil) + '</span></div>';
    h += navItem('product', ICON.product, 'Product', '', cur === 'product');
    h += navItem('notes', ICON.notes, 'Notes', '', cur === 'notes');
    h += navItem('helpers', ICON.helpers, 'AI helpers', dot + (nHelpers == null ? '' : nHelpers), cur === 'helpers');
    h += navItem('graph', ICON.graph, 'Graph', '', cur === 'graph');
    var laptops = [];
    var c = state.copies;
    if (c) {
      // a played session's copy (replay_of) is a viewer: the laptop it replays is listed in its place as this laptop
      var here = c.replay_of || c.copy;
      laptops.push({ name: here, here: true });
      (c.others || []).forEach(function (o) { if (o.copy !== here) laptops.push({ name: o.copy, here: false }); });
    }
    h += '<div class="sec">Laptops</div>';
    laptops.forEach(function (l) {
      h += '<div class="lap"><span class="dot"></span>' + esc(l.name) +
        (l.here ? '<span class="st">this laptop</span>' : '') + '</div>';
    });
    h += '<span class="grow"></span>';
    h += '<div class="foot"><span>' + (c ? 'Synced across ' + plural(laptops.length, 'laptop', 'laptops') : '') +
      '</span><span>Relate</span></div>';
    h += '<div class="foot inert"><span>Show me around</span></div>';
    h += '<div class="foot inert"><span>Command menu</span><kbd>⌘</kbd><kbd>K</kbd></div>';
    return h;
  }

  function topbarHtml(ctx) {
    if (ctx.route !== 'graph') {
      return '<div class="crumb"><span>' + esc(ROUTES[ctx.route].name) + '</span></div><span class="grow"></span>';
    }
    var h = '<div class="crumb"><span>Graph</span></div>';
    if (ctx.lateCount > 0) {
      h += '<span style="margin-left:8px"><span class="pill attn"><span class="dot hollow attn"></span>' +
        ctx.lateCount + ' not heard for ' + dur(ctx.longestLate) + '</span></span>';
    }
    h += '<span class="grow"></span><div class="searchbox inert">' + ico(ICON.search) +
      '<span>Find in graph</span><span class="grow"></span><kbd>/</kbd></div>' +
      '<span class="ib inert">' + ico(ICON.braces) + '</span>' +
      '<span class="btn inert">' + ico(ICON.plus) + 'New change<kbd>C</kbd></span>';
    return h;
  }

  // ---- the side panel ----
  function avatar(letter) { return '<span class="av">' + esc(letter) + '</span>'; }

  function heardCounts(rows) {
    var n = { stop: 0, warned: 0, go: 0, notHeard: 0 };
    rows.forEach(function (r) {
      if (r.kind === 'stop' || r.kind === 'warned' || r.kind === 'go') n[r.kind]++; else n.notHeard++;
    });
    return n;
  }

  function changePanel(ver, graph, work) {
    var rows = work.rows;
    var n = heardCounts(rows);
    var heard = n.stop + n.warned + n.go;
    var laptops = {};
    rows.forEach(function (r) {
      var rec = helperRecord(r.path.helper);
      if (rec && rec.laptop) laptops[rec.laptop] = true;
    });
    var nLaptops = Object.keys(laptops).length;
    var reaches = plural(rows.length, 'AI helper', 'AI helpers') +
      (nLaptops ? ', ' + plural(nLaptops, 'laptop', 'laptops') : '');
    var seg = '';
    rows.forEach(function (r) {
      if (r.kind === 'stop') seg += '<i style="flex:1;background:var(--stop)"></i>';
      else if (r.kind === 'warned') seg += '<i style="flex:1;background:var(--warned)"></i>';
      else if (r.kind === 'go') seg += '<i style="flex:1;background:var(--go)"></i>';
    });
    if (n.notHeard) seg += '<i style="flex:' + n.notHeard + ';background:var(--line2)"></i>';
    var words = [];
    if (n.stop) words.push(n.stop + ' stopped');
    if (n.warned) words.push(n.warned + ' warned');
    if (n.go) words.push(n.go + ' carried on');
    if (n.notHeard) words.push(n.notHeard + ' not heard yet');
    var h = '<div style="font:590 15px/20px Inter,system-ui,sans-serif;letter-spacing:-.01em;margin:10px 0 8px">' +
      esc(ver.sentence) + '</div>';
    if (ver.signer) {
      h += '<div class="pr"><span class="k">Signed by</span><span class="v">' + avatar(first(ver.signer)) +
        esc(ver.signer) + (ver.at ? ' at ' + clockTime(ver.at) : '') + '</span></div>';
    }
    h += '<div class="pr"><span class="k">Reaches</span><span class="v">' + esc(reaches) + '</span></div>';
    h += '<div class="gapv"></div>';
    h += '<div class="hd">Heard<span class="n">' + heard + ' of ' + rows.length + '</span></div>';
    h += '<div class="stack">' + seg + '</div>';
    h += '<div class="note">' + esc(words.join(', ')) + '</div>';
    h += '<span class="grow"></span>';
    h += '<span class="btn sm ghost inert" style="align-self:flex-start">Open change<kbd>↵</kbd></span>';
    return h;
  }

  var TAIL = { stop: 'will be stopped', 'carry on': 'carries on', warning: 'will be warned' };

  function chainHtml(ver, row, graph) {
    var parts = graph.parts || {};
    var h = '<div class="chain">';
    var items = (row.path.path && row.path.path.items) || [];
    items.forEach(function (it, i) {
      var arrow = i === 0 ? '' : '<span class="a">↓</span>';
      var rec;
      if (it.kind === 'Version') {
        var tag = versionTag(graph, it.id);
        h += '<div class="c">' + (tag ? '<span class="tag">' + esc(tag) + '</span>' : '') +
          '<span class="t2">' + esc(cutShort(ver.sentence)) + '</span></div>';
      } else if (it.kind === 'Choice') {
        var part = parts[it.id];
        var mk = part === 'dropped' ? 'goes' : part === 'new' ? 'new' : 'stays';
        h += '<div class="c">' + arrow + '<span class="mk ' + mk + '"><i></i></span>' + esc(it.name) +
          (part === 'dropped' ? '<span class="s12 red">dropped</span>' : '') + '</div>';
      } else if (it.kind === 'Work') {
        h += '<div class="c">' + arrow + '<span class="tk"><i></i></span>' + esc(it.name) +
          '<span class="s12 t3">task</span></div>';
      } else if (it.kind === 'Agent') {
        rec = helperRecord(it.id);
        var who = rec && rec.person ? rec.person : it.name;
        h += '<div class="c">' + arrow + avatar(first(who)) + esc(it.name) +
          (TAIL[row.path.answer] ? '<span class="s12 t3">' + TAIL[row.path.answer] + '</span>' : '') + '</div>';
      } else if (it.kind === 'File') {
        h += '<div class="c">' + arrow + esc(it.name) + '<span class="s12 t3">shares a file</span></div>';
      } else {
        h += '<div class="c">' + arrow + esc(it.name) + '</div>';
      }
    });
    return h + '</div>';
  }

  function helperPanel(ver, graph, row) {
    var p = row.path;
    var rec = helperRecord(p.helper);
    var person = rec && rec.person ? rec.person : null;
    var h = '<div style="display:flex;align-items:center;gap:8px;font:590 15px/20px Inter,system-ui,sans-serif;margin:10px 0 8px">' +
      avatar(first(person || p.name)) + esc(p.name) + '</div>';
    var pill, secs = '';
    if (row.kind === 'late') {
      pill = '<span class="pill attn"><span class="dot hollow attn"></span>Not heard yet</span>';
      secs = '<span class="secs">' + dur(row.wait) + '</span>';
    } else if (row.kind === 'soon') {
      pill = '<span class="pill soon"><span class="dot hollow"></span>Not heard yet</span>';
      if (row.wait != null) secs = '<span class="secs">waiting ' + dur(row.wait) + '</span>';
    } else {
      pill = '<span class="pill"><span class="dot ' + row.kind + '"></span>' + WORD_OF[row.kind] + '</span>';
      if (row.wait != null) secs = '<span class="secs">' + dur(row.wait) + '</span>';
    }
    h += '<div class="pr"><span class="k">This change</span><span class="v">' + pill + secs + '</span></div>';
    if (rec && rec.tool) {
      h += '<div class="pr"><span class="k">Program</span><span class="v">' + esc(rec.tool) +
        (rec.laptop ? ', on ' + esc(rec.laptop) : '') + '</span></div>';
    }
    var titles = rec && rec.works ? rec.works.map(function (w) { return w.title; }).filter(Boolean) : [];
    if (titles.length) {
      h += '<div class="pr"><span class="k">Task</span><span class="v">' + esc(titles.join(', ')) + '</span></div>';
    }
    h += '<div class="gapv"></div>';
    h += '<div class="hd">Why this change reaches it<span class="n"></span></div>';
    h += chainHtml(ver, row, graph);
    var notHeard = row.kind === 'late' || row.kind === 'soon';
    if (notHeard) {
      h += '<div class="gapv"></div>';
      var text = '';
      if (row.kind === 'late') {
        if (rec && rec.last_seen) text += 'No step since ' + clockTime(rec.last_seen) + '. ';
        text += 'It has stopped, or is still on work it started before the change. It hears at its next step. ' +
          'Nothing for you to do: if it has stopped, ' + (person || 'its owner') + ' starts it again.';
      } else {
        text = 'It hears at its next step.';
      }
      h += '<div class="s12 t2" style="margin-top:4px">' + esc(text) + '</div>';
    }
    h += '<div class="acts" style="margin-top:12px;flex-wrap:wrap;gap:8px">';
    if (notHeard) {
      h += '<span class="btn sm inert">' + ico(ICON.copy) + 'Copy a message for ' + esc(person || 'its owner') + '</span>';
    }
    h += '<span class="btn sm ghost inert">Open helper<kbd>↵</kbd></span></div>';
    return h;
  }

  function toastHtml(ver, work) {
    if (work.elapsed == null || work.elapsed >= LATE_AFTER_S) return '';
    var n = heardCounts(work.rows), heard = n.stop + n.warned + n.go, total = work.rows.length;
    if (!total || heard >= total) return '';
    return '<div class="toast"><span class="dot acc"></span><b>Signed.</b><span class="t2">Each AI helper hears at its next step: ' +
      heard + ' of ' + total + ' so far</span><span class="bar"><i style="width:' +
      Math.round(100 * heard / total) + '%"></i></span></div>';
  }

  // ---- the page ----
  var els = {};
  function build() {
    var root = document.getElementById('root');
    root.innerHTML =
      '<section class="screen"><aside class="sb" id="sb"></aside><div class="main">' +
      '<header class="tb" id="tb"></header>' +
      '<div class="split" id="graphview"><div class="canvas" id="canvas"><div class="halo"></div>' +
      '<div class="gwrap" id="gwrap"></div>' +
      '<div class="gtools"><span class="chip on inert">Parts</span><span class="chip on inert">Tasks</span>' +
      '<span class="chip inert">Files</span><span class="chip on inert">AI helpers</span>' +
      '<span class="chip inert">Finished tasks</span><span class="chip inert">' + ico(ICON.laptop) + 'Laptop</span></div>' +
      '<div id="toastbox"></div>' +
      '<div class="glegend"><span><i></i>heard</span><span><i class="dim"></i>not affected</span>' +
      '<span><i class="dash"></i>not heard yet</span>' +
      '<span style="display:flex;align-items:center;gap:6px;margin-left:8px"><span class="mk stays"><i></i></span>part</span>' +
      '<span style="display:flex;align-items:center;gap:6px"><span class="tk"><i></i></span>task</span>' +
      '<span style="display:flex;align-items:center;gap:6px"><span class="av" style="width:14px;height:14px;line-height:14px;font-size:9px">T</span>AI helper</span></div>' +
      '<div class="gzoom inert"><span>−</span><span>100%</span><span>+</span><span>Fit<kbd>1</kbd></span></div>' +
      '</div><aside class="props" id="props" style="width:288px"></aside></div>' +
      '<div class="nb note" id="nbview" style="display:none">This screen is not built yet.</div>' +
      '</div></section>';
    ['sb', 'tb', 'graphview', 'canvas', 'gwrap', 'toastbox', 'props', 'nbview'].forEach(function (id) {
      els[id] = document.getElementById(id);
    });
    els.canvas.addEventListener('click', onCanvasClick);
    els.sb.addEventListener('click', function (e) {
      var n = e.target.closest('[data-route]');
      if (n) location.hash = '#/' + n.getAttribute('data-route');
    });
  }

  function onCanvasClick(e) {
    if (e.target.closest('.gtools, .gzoom, .glegend, .toast')) return;
    var h = e.target.closest('[data-helper]');
    if (h) state.selection = { type: 'helper', id: h.getAttribute('data-helper') };
    else if (e.target.closest('.gcard')) state.selection = { type: 'card' };
    else state.selection = null;
    draw(true);
  }

  var reduced = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;

  // Draw the frame and the panel from the last good answers. `again` also asks Bloom to draw again.
  function draw(again) {
    var cur = route();
    var ver = drawnVersion();
    var graph = ver && state.graph && state.graph.version === ver.id ? state.graph : null;
    var now = sessionNow();
    var work = ver && graph ? worked(ver, graph, now) : null;
    var late = work ? work.rows.filter(function (r) { return r.kind === 'late'; }) : [];
    var longest = late.reduce(function (m, r) { return Math.max(m, r.wait || 0); }, 0);
    var ctx = { route: cur, ver: ver, graph: graph, lateCount: late.length, longestLate: longest };
    setHtml(els.sb, sidebarHtml(ctx));
    setHtml(els.tb, topbarHtml(ctx));
    var built = ROUTES[cur].built;
    els.graphview.style.display = built ? '' : 'none';
    els.nbview.style.display = built ? 'none' : '';
    if (!built) return;
    var pick = work ? choose(work) : { focus: null, card: false };
    var html;
    if (!ver || !work) {
      html = ver ? '' : '<div class="note" style="margin-top:10px">No change signed yet.</div>';
    } else if (pick.focus) {
      var row = work.rows.filter(function (r) { return r.path.helper === pick.focus; })[0];
      html = helperPanel(ver, graph, row);
    } else {
      html = changePanel(ver, graph, work);
    }
    setHtml(els.props, html);
    setHtml(els.toastbox, ver && work ? toastHtml(ver, work) : '');
    if (again) renderBloom(ver, graph, work, pick);
  }

  function renderBloom(ver, graph, work, pick) {
    if (!window.Bloom || typeof window.Bloom.render !== 'function') return;
    if (!ver || !graph || !work) {   // nothing to draw: Bloom clears its own area
      try { window.Bloom.render(els.gwrap, null); } catch (e) { console.error('Bloom.render failed: ' + e); }
      return;
    }
    var helpers = {};
    Object.keys(work.views).forEach(function (id) { helpers[id] = work.views[id]; });
    var data = {
      graph: graph,
      version: { id: ver.id, sentence: ver.sentence, at: ver.at },
      view: {
        helpers: helpers,
        focus: pick.focus,
        cardSelected: !!pick.card,
        justSigned: work.elapsed != null && work.elapsed < LATE_AFTER_S
      },
      reducedMotion: !!(reduced && reduced.matches)
    };
    try { window.Bloom.render(els.gwrap, data); } catch (e) { console.error('Bloom.render failed: ' + e); }
  }

  // ---- fetching: a failed fetch keeps the last good answer and shows nothing new ----
  function get(path) {
    return fetch(path, { cache: 'no-store' }).then(function (r) {
      if (!r.ok) throw new Error(path + ' answered ' + r.status);
      return r.json();
    });
  }

  function pollChanges() {
    get('/api/changes').then(function (c) {
      state.changes = c;
      var v = drawnVersion();
      draw(!!(v && state.graph && state.graph.version === v.id));   // the drawing joins the redraw when its graph is there
      if (!v) return null;
      return get('/api/graph?version=' + encodeURIComponent(v.id)).then(function (g) {
        state.graph = g;
        draw(true);
      });
    }).catch(function () { /* keep the last good answer */ }).then(function () {
      setTimeout(pollChanges, CHANGES_EVERY_MS);
    });
  }

  function pollSlow() {
    Promise.all([
      get('/api/helpers').then(function (h) { state.helpers = h; }, function () {}),
      get('/api/copies').then(function (c) { state.copies = c; state.copiesAt = performance.now(); }, function () {})
    ]).then(function () {
      draw(true);   // one clock reading for the top bar, the panel and the drawing
      setTimeout(pollSlow, SLOW_EVERY_MS);
    });
  }

  build();
  window.addEventListener('hashchange', function () { draw(false); });
  draw(false);
  pollChanges();
  pollSlow();
  setInterval(function () { draw(true); }, 1000);   // the helpers' seconds keep time with the top bar
})();
