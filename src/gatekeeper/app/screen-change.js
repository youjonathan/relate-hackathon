// The change screen: the page for one change, #/change/<version id> (docs/app-screens.md). It reads
// /api/changes/<id> (each helper's answer, the laptops that have the change), the version list the
// frame holds, /api/graph?version=<id> (the version's parts) and the frame's helpers and session clock.
// Every word is a fixed word of the design or a value read from the page server; a slot the data does
// not fill is left out.
(function () {
  'use strict';
  var U = App.util, esc = U.esc;
  var LATE_AFTER_S = 30;      // a helper not heard this many seconds after the signing is late
  var EVERY_MS = 2000;
  var DOTS = '<circle cx="3.5" cy="7" r=".9" fill="currentColor" stroke="none"/>' +
    '<circle cx="7" cy="7" r=".9" fill="currentColor" stroke="none"/>' +
    '<circle cx="10.5" cy="7" r=".9" fill="currentColor" stroke="none"/>';
  var CHEVRON_RIGHT = '<path d="M5.5 4.5L8 7l-2.5 2.5"/>';
  var COPY = '<rect x="5" y="5" width="6.5" height="6.5" rx="1.2"/>' +
    '<path d="M9 5V3.7a1.2 1.2 0 0 0-1.2-1.2H3.7a1.2 1.2 0 0 0-1.2 1.2v4.1A1.2 1.2 0 0 0 3.7 9H5"/>';
  var KIND_OF = { 'stop': ['stop', 'Stopped'], 'warning': ['warned', 'Warned'], 'carry on': ['go', 'Carried on'] };

  var st = null;              // { id, answer, graph, missing } for the version shown

  function ms(iso) { var t = Date.parse(iso); return isNaN(t) ? null : t; }
  function byId(list, id) {
    for (var i = 0; i < (list || []).length; i++) if (list[i].id === id) return list[i];
    return null;
  }
  function goto(id) { return '#/change/' + encodeURIComponent(id); }
  function tag(n) { return '<span class="tag">v' + n + '</span>'; }
  function linkTag(ctx, id) {
    var n = U.versionNumber(ctx.versions, id);
    return n == null ? '' : '<span class="tag" data-go="' + esc(goto(id)) + '">v' + n + '</span>';
  }
  function route(ctx) { return ctx.params && ctx.params[0] ? ctx.params[0] : null; }

  // Start (or restart, for another version id) the two watches and the one probe that says the id is unknown.
  function ensure(ctx) {
    var id = route(ctx);
    if (st && st.id === id) return;
    if (st) st.watches.forEach(function (w) { w.stop(); });
    st = { id: id, answer: null, graph: null, missing: false, watches: [] };
    if (!id) return;
    var s = st, path = '/api/changes/' + encodeURIComponent(id);
    s.watches.push(App.watch(path, EVERY_MS, function (json) { s.answer = json; s.missing = false; }));
    s.watches.push(App.watch('/api/graph?version=' + encodeURIComponent(id), EVERY_MS, function (json) { s.graph = json; }));
    App.get(path).catch(function (e) {
      if (st === s && /answered 404/.test(String(e && e.message))) { s.missing = true; App.redraw(); }
    });
  }

  function crumbs(ctx) {
    var id = route(ctx), n = id ? U.versionNumber(ctx.versions, id) : null;
    return '<div class="crumb"><span data-go="#/product">Product</span><span class="sep">›</span>' +
      '<span data-go="#/product">How it got here</span>' +
      (n == null ? '' : '<span class="sep">›</span><span>' + tag(n) + '</span>') + '</div>';
  }

  function partNames(graph, answer) {
    var names = {};
    ((answer && answer.part_notes) || []).forEach(function (p) { if (p.name) names[p.part] = p.name; });
    ((graph && graph.items) || []).forEach(function (i) { if (i.kind === 'Choice' && i.name) names[i.id] = i.name; });
    return names;
  }

  function summaryHtml(graph, answer, replacing) {
    var parts = graph && graph.parts, ids = parts ? Object.keys(parts) : [];
    if (!ids.length) return '';
    var names = partNames(graph, answer);
    function list(kind) {
      return ids.filter(function (k) { return parts[k] === kind; }).map(function (k) { return names[k] || k; })
        .sort(function (a, b) { return a.localeCompare(b); });
    }
    var all = '<span class="lnk inert">All ' + ids.length + ' parts</span>';
    if (!replacing) return '<div class="sum">' + all + '</div>';
    var dropped = list('dropped'), added = list('new'), kept = list('kept'), bits = [];
    if (dropped.length) bits.push('<span class="k red">Dropped</span>' + esc(dropped.join(', ')));
    if (added.length) bits.push('<span class="k acc">New</span>' + esc(added.join(', ')));
    bits.push('<span class="k">' + kept.length + ' kept</span>');
    return '<div class="sum">' + bits.join('<span class="gap"></span>') + all + '</div>';
  }

  function becameHtml(ver, before) {
    if (!ver.product) return '';
    return '<div class="pbec ch-became"><div class="hd">What ' + esc(ver.idea || 'it') + ' became</div>' +
      (before && before.product ? '<div class="was">' + esc(before.product) + '</div>' : '') +
      '<div class="now"><span>' + esc(ver.product) + '</span></div></div>';
  }

  function openHtml(h, rec) {
    var owner = rec && U.ownerOf(rec) ? U.personName(U.ownerOf(rec)) : null;
    var seen = rec && rec.last_seen ? U.clockTime(rec.last_seen) : '';
    var who = owner || 'its owner';
    return '<div class="open"><span>' + (seen ? '<b>No step since ' + esc(seen) + '.</b> ' : '') +
      'It has either stopped or is in the middle of work it started before the change. It will hear at its next ' +
      'step, and anything it builds before then is marked “built before it heard”. Nothing for you to do: if it has ' +
      'stopped, ' + esc(who) + ' starts it again.</span>' +
      '<div class="acts"><span class="btn sm inert">' + U.ico(COPY) + 'Copy a message for ' + esc(who) + '</span>' +
      '<span class="btn sm ghost" data-go="#/helpers/' + encodeURIComponent(h.id) + '">Open ' + esc(h.name) +
      '<kbd>↵</kbd></span></div></div>';
  }

  function rowHtml(ctx, h, at, elapsed) {
    var rec = byId(ctx.helpers && ctx.helpers.helpers, h.id), who = rec || h;
    var task = (h.works || []).map(function (w) { return w.title; }).join(', ');
    var name = '<span class="nm">' + U.avatar(U.helperLetter(who)) + esc(h.name) +
      (U.isMine(who) ? '<span class="mine">yours</span>' : '') + '</span>';
    var taskCell = '<span class="ch-task">' + esc(task) + '</span>';
    if (!h.heard) {
      var wait = elapsed == null ? '' : 'waiting ' + U.dur(elapsed);
      return '<div class="tr g5 unheard">' + name + taskCell + '<span>' + U.pill('attn', 'Not heard yet') + '</span>' +
        '<span class="secs">' + esc(wait) + '</span><span class="t3">' + U.ico(U.ICON.chevron) + '</span></div>' +
        openHtml(h, rec);
    }
    var k = KIND_OF[h.answer], heardAt = ms(h.heard_at);
    var after = heardAt != null && at != null ? U.dur(Math.max(0, (heardAt - at) / 1000)) : '';
    return '<div class="tr g5" data-go="#/helpers/' + encodeURIComponent(h.id) + '">' + name + taskCell + '<span>' +
      (k ? U.pill(k[0], k[1]) : '') + '</span><span class="secs">' + esc(after) + '</span><span class="t3">' +
      U.ico(CHEVRON_RIGHT) + '</span></div>';
  }

  function tableHtml(ctx, helpers, at, elapsed) {
    if (!helpers.length) return '';
    function sorted(list) { return list.slice().sort(function (a, b) { return String(a.name).localeCompare(String(b.name)); }); }
    var out = '<div class="th g5"><span>Name</span><span>Task</span><span>What it did</span><span>Heard</span><span></span></div>';
    [['Has not heard', sorted(helpers.filter(function (h) { return !h.heard; }))],
     ['Heard', sorted(helpers.filter(function (h) { return h.heard; }))]].forEach(function (g) {
      if (!g[1].length) return;
      out += '<div class="thd">' + g[0] + '<span class="n">' + g[1].length + '</span></div>';
      g[1].forEach(function (h) { out += rowHtml(ctx, h, at, elapsed); });
    });
    return out;
  }

  function laptopsHtml(ctx, a, at, notHeard) {
    var out = '<div class="hd">Laptops that have it<span class="n"></span></div>';
    (a.laptops || []).forEach(function (l) {
      var v;
      if (l.signed_here) v = 'signed here';
      else {
        var t = ms(l.has_it_at);
        v = t != null && at != null ? '<span class="secs">' + esc(U.dur((t - at) / 1000)) + '</span>' : '';
      }
      var n = notHeard.filter(function (h) {
        var rec = byId(ctx.helpers && ctx.helpers.helpers, h.id);
        return rec && rec.laptop === l.copy;
      }).length;
      if (n) v += '<span class="attn s12">' + esc(U.plural(n, 'helper', 'helpers')) + ' not heard</span>';
      out += '<div class="pr"><span class="k">' + esc(l.copy) + '</span><span class="v">' + v + '</span></div>';
    });
    return out;
  }

  function sideHtml(ctx, ver, a, at, notHeard) {
    var out = '<aside class="props ch-props">' + laptopsHtml(ctx, a, at, notHeard);
    var rid = (ver.replaces || [])[0], before = rid ? byId(ctx.versions, rid) : null;
    out += '<div class="gapv"></div>';
    if (before) {
      out += '<div class="pr"><span class="k">Replaces</span><span class="v">' + linkTag(ctx, before.id) +
        (before.signer ? '<span class="t2">by ' + esc(U.personName(before.signer)) + '</span>' : '') + '</span></div>' +
        '<div class="ch-was">' + esc(before.sentence) + (before.at ? ' Signed at ' + esc(U.clockTime(before.at)) + '.' : '') + '</div>';
    }
    var after = (ctx.versions || []).filter(function (v) { return (v.replaces || []).indexOf(ver.id) >= 0; })[0];
    out += '<div class="pr"><span class="k">Replaced by</span>' + (after ?
      '<span class="v">' + linkTag(ctx, after.id) + (after.signer ? '<span class="t2">by ' + esc(U.personName(after.signer)) + '</span>' : '') + '</span>' :
      '<span class="v t3">Nothing yet</span>') + '</div>';
    return out + '<span class="grow"></span><span class="btn sm ghost ch-graph" data-go="#/graph">See it in the Graph' +
      '<kbd>G</kbd><kbd>G</kbd></span></aside>';
  }

  function pageHtml(ctx) {
    var a = st.answer, ver = byId(ctx.versions, st.id);
    if (!a || !ver) return '';
    var at = ms(ver.at), now = ctx.now;
    var elapsed = now != null && at != null ? Math.max(0, (now - at) / 1000) : null;
    var replaced = a.current === false;
    var helpers = replaced ? [] : (a.helpers || []);
    var notHeard = helpers.filter(function (h) { return !h.heard; });
    var lateAfter = ctx.work && ctx.work.lateAfterS != null ? ctx.work.lateAfterS : LATE_AFTER_S;
    var late = notHeard.length > 0 && elapsed != null && elapsed >= lateAfter;
    var n = U.versionNumber(ctx.versions, ver.id);
    var rid = (ver.replaces || [])[0], before = rid ? byId(ctx.versions, rid) : null;
    var signer = ver.signer ? U.personName(ver.signer) : '';

    var h = '<section class="detail one ch-detail"><div class="onec">';
    h += '<div class="d-head">' + (n == null ? '' : tag(n)) +
      (late ? U.pill('attn', notHeard.length + ' not heard for ' + U.dur(elapsed)) : '') +
      '<span class="grow"></span><span class="ib inert">' + U.ico(DOTS) + '</span></div>';
    h += '<h1 class="d-title">' + esc(ver.sentence) + '</h1>';
    h += '<div class="d-meta">' + (signer ? U.avatar(U.first(signer)) : '') + '<span>' +
      (signer ? '<b class="ch-who">' + esc(signer) + '</b> signed' : 'Signed') + ' this' +
      (at != null ? ' at ' + esc(U.clockTime(ver.at)) : '') + (elapsed != null ? ', ' + esc(U.dur(elapsed)) + ' ago' : '') +
      (before && linkTag(ctx, before.id) ? ', replacing' : '') + '</span>' + (before ? linkTag(ctx, before.id) : '') + '</div>';
    if (ver.reason) h += '<div class="ch-said">' + (signer ? esc(signer) + ': ' : '') + '“' + esc(ver.reason) + '”</div>';
    h += summaryHtml(st.graph, a, !!before);
    h += becameHtml(ver, before);
    if (!replaced) {
      var parts = st.graph && st.graph.parts ? Object.keys(st.graph.parts).length : null;
      h += '<div class="tabs"><span class="tab act">AI helpers<span class="n">' + helpers.length + '</span></span>' +
        '<span class="tab inert">Parts' + (parts ? '<span class="n">' + parts + '</span>' : '') + '</span></div>';
      h += tableHtml(ctx, helpers, at, elapsed);
    }
    h += '</div></section>' + sideHtml(ctx, ver, a, at, notHeard);
    return '<div class="split">' + h + '</div>';
  }

  App.screen('change', {
    built: true, nav: '',
    topbar: function (ctx) { return crumbs(ctx) + '<span class="grow"></span>' + U.topRight('Search'); },
    mount: function (el, ctx) { st = null; ensure(ctx); },
    draw: function (el, ctx) {
      ensure(ctx);
      if (!st.answer && st.missing) { U.setHtml(el, '<div class="nb note">No change with this id here.</div>'); return; }
      U.setHtml(el, pageHtml(ctx));
    },
    unmount: function () { st = null; }
  });
})();
