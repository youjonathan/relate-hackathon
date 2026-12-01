// The Notes screen (docs/app-screens.md): the signed parts of the idea's current version as a document
// (what it is, what is in it, what was dropped and why, where it came from) and a panel that says the
// assistant is not connected. Nothing here saves notes or calls a language model. A classic script that
// registers with window.App.
(function () {
  'use strict';

  var U = App.util;
  var esc = U.esc, ico = U.ico, ICON = U.ICON, clockTime = U.clockTime, personName = U.personName;

  var NAME_LIMIT = 40;          // a part's name is cut at this many characters (the full name is its title)
  var INDENT_PX = 8;            // a nested part is moved in by this much for each level
  var SCROLLERS = ['.nt-doc'];  // the document scrolls; a redraw keeps where it was
  var watched = null;           // { loadWatch } of the shown screen

  var ROBOT = '<rect x="2.5" y="4.5" width="9" height="7" rx="2"/><path d="M7 4.5V2.5"/>' +
    '<circle cx="5.3" cy="8" r=".7" fill="currentColor" stroke="none"/><circle cx="8.7" cy="8" r=".7" fill="currentColor" stroke="none"/>';
  var BOOK = '<rect x="2.5" y="3" width="9" height="8" rx="1.5"/><path d="M8.5 3v8"/>';

  function enc(id) { return encodeURIComponent(id); }
  function ms(iso) { var t = Date.parse(iso); return isNaN(t) ? null : t; }
  function sameIdea(a, b) {
    if (a.idea_id && b.idea_id) return a.idea_id === b.idea_id;
    return !!a.idea && a.idea === b.idea;
  }
  function helperList(ctx) { return (ctx.helpers && ctx.helpers.helpers) || []; }

  // A name that fits its column: cut with an ellipsis, the whole name in a title.
  function nameHtml(name, depth) {
    var cut = name.length > NAME_LIMIT ? name.slice(0, NAME_LIMIT).replace(/\s+$/, '') + '…' : name;
    var pad = depth ? ' style="padding-left:' + (INDENT_PX * depth) + 'px"' : '';   // the name moves in; the description stays in its column
    return '<span class="n nt-nm"' + pad + ' title="' + esc(name) + '">' + esc(cut) + '</span>';
  }

  // ---- the order of the parts: Product's rule, copied from screen-product.js ----
  // Which helpers' work serves each part: { partId: [earliest start time in ms] }.
  function startsOf(ctx) {
    var starts = {};
    helperList(ctx).forEach(function (h) {
      (h.works || []).forEach(function (w) {
        var t = ms(w.at);
        if (t == null) return;
        (w.choices || []).forEach(function (c) { (starts[c.id] = starts[c.id] || []).push(t); });
      });
    });
    return starts;
  }

  // The parts of one list, in order, with their depth: nested parts sit under the part they are part of.
  // Order: new parts first, then by the earliest time the team started building the part or a part under
  // it, parts nobody has built last, ties by name.
  function orderParts(ids, parts, parentOf, starts, names) {
    var inList = {}, kids = {};
    ids.forEach(function (id) { inList[id] = true; });
    ids.forEach(function (id) {
      var p = parentOf[id];
      if (p && inList[p]) (kids[p] = kids[p] || []).push(id);
    });
    var started = {};
    function startedAt(id) {
      if (id in started) return started[id];
      started[id] = Infinity;   // guards a loop
      var best = Infinity;
      (starts[id] || []).forEach(function (t) { if (t < best) best = t; });
      (kids[id] || []).forEach(function (k) { best = Math.min(best, startedAt(k)); });
      started[id] = best;
      return best;
    }
    function cmp(a, b) {
      var na = parts[a] === 'new' ? 0 : 1, nb = parts[b] === 'new' ? 0 : 1;
      if (na !== nb) return na - nb;
      var sa = startedAt(a), sb = startedAt(b);
      if (sa !== sb) return sa === Infinity ? 1 : sb === Infinity ? -1 : sa - sb;
      return (names[a] || a).localeCompare(names[b] || b, undefined, { numeric: true });
    }
    var out = [], placed = {};
    function place(id, depth) {
      if (placed[id]) return;
      placed[id] = true;
      out.push({ id: id, depth: depth });
      (kids[id] || []).slice().sort(cmp).forEach(function (k) { place(k, depth + 1); });
    }
    ids.filter(function (id) { var p = parentOf[id]; return !(p && inList[p]); }).sort(cmp)
      .forEach(function (id) { place(id, 0); });
    ids.slice().sort(cmp).forEach(function (id) { place(id, 0); });   // a loop of parts still shows
    return out;
  }

  // ---- the document ----
  function headHtml(title, tag) {
    return '<div class="nt-h">' + esc(title) + '<span class="sg">' + esc(tag) + '</span></div>';
  }

  function inItHtml(ctx, ver, tag) {
    var notes = (ver.part_notes || []).filter(function (n) { return n.part && n.text; });
    if (!notes.length) return '';
    var graph = ctx.graph || {}, parts = graph.parts || {}, parentOf = {}, names = {}, text = {}, ids = [];
    (graph.items || []).forEach(function (it) { if (it.kind === 'Choice' && it.name) names[it.id] = it.name; });
    notes.forEach(function (n) {
      if (n.name) names[n.part] = n.name;
      if (!(n.part in text)) ids.push(n.part);
      text[n.part] = n.text;
    });
    (graph.links || []).forEach(function (l) {
      if (l.link === 'PART_OF' && parts[l.from] && parts[l.to]) parentOf[l.from] = l.to;
    });
    var h = headHtml('What is in it', tag);
    orderParts(ids, parts, parentOf, startsOf(ctx), names).forEach(function (p) {
      h += '<div class="nt-li">' + nameHtml(names[p.id] || p.id, p.depth) + '<span>' + esc(text[p.id]) + '</span></div>';
    });
    return h;
  }

  function droppedHtml(ver, tag) {
    var drops = (ver.drop_reasons || []).filter(function (d) { return d.part && d.reason; });
    if (!drops.length) return '';
    var h = headHtml('What was dropped, and why', tag);
    drops.forEach(function (d) {
      h += '<div class="nt-li">' + nameHtml(d.name || d.part) + '<span>' + esc(d.reason) +
        (d.words ? ' <span class="t3 nt-words">“' + esc(d.words) + '”</span>' : '') + '</span></div>';
    });
    return h;
  }

  function cameFromHtml(ctx, ver) {
    var list = ctx.versions.filter(function (v) { return sameIdea(v, ver); });
    var h = '<div class="nt-h nt-from">Where this came from</div>';
    list.forEach(function (v) {
      var n = U.versionNumber(ctx.versions, v.id);
      var signer = v.signer ? personName(v.signer) : '';
      var how = 'the change' + (signer ? ' ' + signer : '') + ' signed' + (v.at ? ' at ' + clockTime(v.at) : '');
      h += '<div class="nt-src">' + (n != null ? '<span class="tag">v' + n + '</span>' : '') +
        '<span class="lk" data-go="#/change/' + enc(v.id) + '">' + esc(how) + '</span></div>';
    });
    return h;
  }

  function docHtml(ctx, ver) {
    var n = U.versionNumber(ctx.versions, ver.id);
    var tag = 'signed' + (n != null ? ', v' + n : '');
    var h = '<div class="nt-col"><div class="nt-ro">' + ico(BOOK) +
      '<span>Notes shows what has been signed. Nothing else writes here yet.</span><span class="grow"></span>' +
      (ver.at ? '<span>Updated ' + esc(clockTime(ver.at)) + '</span>' : '') + '</div>';
    h += '<div class="nt-t">' + esc(ver.idea || '') + '</div>';
    if (ver.product != null && ver.product !== '') {
      h += headHtml('What it is', tag) + '<div class="nt-p" style="color:var(--text)">' + esc(ver.product) + '</div>';
    }
    h += inItHtml(ctx, ver, tag) + droppedHtml(ver, tag) + cameFromHtml(ctx, ver);
    return h + '</div>';
  }

  // The same box Product shows before the first change.
  function emptyHtml() {
    return '<div class="nt nt-empty"><div class="emptyst"><span class="ic">' + ico('<path d="M2.5 4.5h8l-2-2M11.5 9.5h-8l2 2"/>') +
      '</span><b style="color:var(--text)">No changes yet</b>' +
      '<span class="s12">Say a change once. Every AI helper hears it at its next step.</span>' +
      '<div class="acts" style="gap:8px"><span class="btn" data-go="#/new">' + ico(ICON.plus) + 'New change<kbd>C</kbd></span>' +
      '<span class="btn ghost inert">Show me around</span></div></div></div>';
  }

  // ---- the panel: the assistant is not connected ----
  function panelHtml() {
    return '<aside class="asst"><div class="asst-h">' + ico(ROBOT) + 'Assistant</div><div class="asst-b">' +
      '<div class="note">The assistant is not connected yet. Nothing here reads what you paste or writes Notes for you.</div>' +
      '<div class="note">To change the product, write the change yourself.</div>' +
      '<div><span class="btn sm" data-go="#/new">' + ico(ICON.plus) + 'New change<kbd>C</kbd></span></div></div></aside>';
  }

  function html(ctx) {
    var ver = ctx.ver;
    if (!ver) {
      var loaded = ctx.versions.length > 0 || (watched && watched.loadWatch && watched.loadWatch.last());
      return loaded ? '<div class="split">' + emptyHtml() + panelHtml() + '</div>' : '';
    }
    return '<div class="split"><div class="nt nt-doc">' + docHtml(ctx, ver) + '</div>' + panelHtml() + '</div>';
  }

  App.screen('notes', {
    built: true, nav: 'notes',
    topbar: function () { return '<div class="crumb"><span>Notes</span></div><span class="grow"></span>' + U.topRight('Search'); },
    mount: function () {
      watched = { loadWatch: App.watch('/api/changes', 5000) };   // tells "no version yet" from "not loaded yet"
    },
    draw: function (el, ctx) {
      var h = html(ctx);
      if (el._html === h) return;
      var kept = SCROLLERS.map(function (sel) { var n = el.querySelector(sel); return n ? n.scrollTop : 0; });
      U.setHtml(el, h);
      SCROLLERS.forEach(function (sel, i) {   // a redraw keeps the scrolled document where it was
        var n = el.querySelector(sel);
        if (n && kept[i]) n.scrollTop = kept[i];
      });
    },
    unmount: function () {
      if (watched && watched.loadWatch) watched.loadWatch.stop();
      watched = null;
    }
  });
})();
