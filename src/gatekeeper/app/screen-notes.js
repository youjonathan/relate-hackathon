// The Notes screen (docs/app-screens.md): a page only the assistant writes, read by people. The document is the idea's
// name, then "What it is", "Who it is for", "What is in it", "What was dropped, and why", "Not decided yet" and
// "Where this came from". The signed sections are drawn from the frame's version; the two unsigned ones come from
// GET /api/notes (watched every 3 s). What is new since the person last looked shows as added lines (a plus and a
// tint) and gone lines struck with a minus; a Talk draft that waits for a confirmation shows the same way with a
// "Needs confirming" pill. The panel on the right is read-only: the line that only the assistant writes here, a
// button that opens Talk, and the log of what it wrote. Leaving the screen, or "Mark as seen", posts
// POST /api/notes/seen. Nothing here types, and nothing calls a language model. A classic script that registers
// with window.App.
(function () {
  'use strict';

  var U = App.util;
  var esc = U.esc, ico = U.ico, ICON = U.ICON, clockTime = U.clockTime, personName = U.personName;

  var NAME_LIMIT = 40;          // a part's name is cut at this many characters (the full name is its title)
  var INDENT_PX = 8;            // a nested part is moved in by this much for each level
  var SCROLLERS = ['.nt-doc'];  // the document scrolls; a redraw keeps where it was
  var watched = null;           // { loadWatch } of the shown screen
  var drawn = null;             // { edit, version } of what was last drawn: what leaving, or "Mark as seen", posts
  var cleared = null;           // the { edit, version } the person marked as seen: nothing is marked for it
  var root = null;              // the screen's container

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
      if (U.endedFor(h, ctx.ver)) return;   // a listing that ended before this change was signed builds nothing in it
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


  // ---- the lines of the document: a row is { k: 'same' | 'add' | 'del', name, depth, text, words, src } ----
  function rowHtml(r) {
    var cls = r.k === 'add' ? ' add' : r.k === 'del' ? ' del' : '';
    var g = r.k === 'add' ? '+' : r.k === 'del' ? '−' : '';
    var text = esc(r.text || '') + (r.words ? ' <span class="t3 nt-words">“' + esc(r.words) + '”</span>' : '') +
      (r.src ? '<span class="src nt-chip" title="Source ' + r.src + '">' + r.src + '</span>' : '');
    return '<div class="ln nt-ln' + cls + (r.name ? '' : ' nt-one') + '"' + (r.k !== 'same' ? ' data-mark="' + r.k + '"' : '') +
      '><span class="g" aria-hidden="true">' + g + '</span>' + (r.name ? nameHtml(r.name, r.depth || 0) : '') +
      '<span class="c">' + text + '</span></div>';
  }
  function headHtml(title, tag, pill) {
    return '<div class="nt-h">' + esc(title) + (tag ? '<span class="sg">' + esc(tag) + '</span>' : '') + (pill ? needsSig() : '') + '</div>';
  }
  // The design's pill for a signed section a Talk draft would change.
  function needsSig() { return U.pill('attn', 'Needs confirming'); }   // stand-in words (picks page)
  function textMap(list) {
    var m = {};
    (list || []).forEach(function (n) { if (n.part && n.text) m[n.part] = n.text; });
    return m;
  }

  // What it is: the statement; a draft's new statement replaces it, else the statement changed since the seen version.
  function whatRows(ver, base, pend, C) {
    var cur = ver.product || '', rows = [], pill = false;
    if (pend && pend.product && pend.product !== cur) {
      if (cur) { rows.push({ k: 'del', text: cur }); C.replaced++; } else C.added++;
      rows.push({ k: 'add', text: pend.product });
      pill = true;
    } else if (base && (base.product || '') !== cur && cur) {
      if (base.product) { rows.push({ k: 'del', text: base.product }); C.replaced++; } else C.added++;
      rows.push({ k: 'add', text: cur });
    } else if (cur) rows.push({ k: 'same', text: cur });
    return { rows: rows, pill: pill };
  }

  // What is in it: each signed part note in Product's order; a draft's dropped parts struck in place and its new parts
  // added; parts new, changed or gone since the seen version marked. Null while the graph (the order) has not come.
  function inItRows(ctx, ver, base, pend, C) {
    var notes = (ver.part_notes || []).filter(function (n) { return n.part && n.text; });
    var rows = [], pill = false, names = {}, text = {}, ids = [], pDrops = {};
    if (notes.length && !ctx.graph) return null;
    ((pend && pend.drops) || []).forEach(function (d) { pDrops[d.part] = true; });
    if (notes.length) {
      var graph = ctx.graph, parts = graph.parts || {}, parentOf = {}, bt = base ? textMap(base.part_notes) : null;
      (graph.items || []).forEach(function (it) { if (it.kind === 'Choice' && it.name) names[it.id] = it.name; });
      ((base && base.part_notes) || []).forEach(function (n) { if (n.name && !names[n.part]) names[n.part] = n.name; });
      notes.forEach(function (n) {
        if (n.name) names[n.part] = n.name;
        if (!(n.part in text)) ids.push(n.part);
        text[n.part] = n.text;
      });
      (graph.links || []).forEach(function (l) {
        if (l.link === 'PART_OF' && parts[l.from] && parts[l.to]) parentOf[l.from] = l.to;
      });
      orderParts(ids, parts, parentOf, startsOf(ctx), names).forEach(function (p) {
        var nm = names[p.id] || p.id, r = { name: nm, depth: p.depth, text: text[p.id] };
        if (pDrops[p.id]) { rows.push(Object.assign(r, { k: 'del' })); C.removed++; pill = true; return; }
        if (bt && !(p.id in bt)) { rows.push(Object.assign(r, { k: 'add' })); C.added++; return; }
        if (bt && bt[p.id] !== text[p.id]) {
          rows.push({ k: 'del', name: nm, depth: p.depth, text: bt[p.id] });
          rows.push(Object.assign(r, { k: 'add' })); C.replaced++; return;
        }
        rows.push(Object.assign(r, { k: 'same' }));
      });
      if (bt) Object.keys(bt).forEach(function (id) {
        if (id in text) return;
        rows.push({ k: 'del', name: names[id] || id, text: bt[id] }); C.removed++;
      });
    }
    ((pend && pend.drops) || []).forEach(function (d) {   // a dropped part with no note of its own
      if (d.part in text) return;
      rows.push({ k: 'del', name: d.name || d.part, text: '' }); C.removed++; pill = true;
    });
    ((pend && pend.adds) || []).forEach(function (a) {
      if (!a.title) return;
      rows.push({ k: 'add', name: a.title, text: a.description || '' }); C.added++; pill = true;
    });
    return { rows: rows, pill: pill };
  }

  // What was dropped, and why: each signed drop reason (the team's words when given); a draft's drops added with their
  // reasons; drops new, changed or gone since the seen version marked.
  function droppedRows(ver, base, pend, C) {
    var drops = (ver.drop_reasons || []).filter(function (d) { return d.part && d.reason; });
    var rows = [], pill = false, have = {}, bt = {};
    ((base && base.drop_reasons) || []).forEach(function (d) { if (d.part && d.reason) bt[d.part] = d; });
    drops.forEach(function (d) {
      have[d.part] = true;
      var r = { name: d.name || d.part, text: d.reason, words: d.words };
      if (base && !(d.part in bt)) { rows.push(Object.assign(r, { k: 'add' })); C.added++; return; }
      if (base && bt[d.part].reason !== d.reason) {
        rows.push({ k: 'del', name: r.name, text: bt[d.part].reason, words: bt[d.part].words });
        rows.push(Object.assign(r, { k: 'add' })); C.replaced++; return;
      }
      rows.push(Object.assign(r, { k: 'same' }));
    });
    if (base) Object.keys(bt).forEach(function (id) {
      if (have[id]) return;
      rows.push({ k: 'del', name: bt[id].name || id, text: bt[id].reason, words: bt[id].words }); C.removed++;
    });
    ((pend && pend.drops) || []).forEach(function (d) {
      if (have[d.part]) return;
      rows.push({ k: 'add', name: d.name || d.part, text: d.reason || '' }); C.added++; pill = true;
    });
    return { rows: rows, pill: pill };
  }

  // Who it is for, Not decided yet: the assistant's lines, with a plus when new and their source number; lines gone
  // since the seen state struck at the end.
  function unsignedRows(notes, key, C) {
    var rows = [];
    ((notes.sections || {})[key] || []).forEach(function (l) {
      if (!l || !l.text) return;
      rows.push({ k: l.added ? 'add' : 'same', text: l.text, src: l.src });
      if (l.added) { C.added++; C.notes++; }
    });
    ((notes.removed || {})[key] || []).forEach(function (t) { rows.push({ k: 'del', text: String(t) }); C.removed++; C.notes++; });
    return rows;
  }
  function unsignedHtml(title, rows) {
    return headHtml(title, 'from Talk', false) + (rows.length ? rows.map(rowHtml).join('') :
      '<div class="nt-quiet">The assistant writes this from what the team says in Talk.</div>');   // stand-in words (picks page)
  }

  // The version the signed lines are compared with: the one the person last saw, else the one before the drawn one.
  function baseVersion(ctx, ver, notes) {
    var list = ctx.versions.filter(function (v) { return sameIdea(v, ver); });
    var i = -1;
    list.forEach(function (v, k) { if (v.id === ver.id) i = k; });
    if (i < 0) return null;
    var older = list.slice(i + 1), seen = notes.seen;
    if (!seen) return older[0] || null;
    if (!seen.version || seen.version === ver.id) return null;
    return older.filter(function (v) { return v.id === seen.version; })[0] || null;
  }

  // Where this came from: the numbered sources of the assistant's own lines (the versions are on Product).
  function cameFromHtml(notes) {
    var list = (notes && notes.sources) || [];
    if (!list.length) return '';
    var h = '<div class="nt-h nt-from">Where this came from</div>';
    list.forEach(function (s) {
      var by = s.by ? personName(s.by) : '', at = s.at ? clockTime(s.at) : '';
      h += '<div class="nt-src nt-srcn"><span class="src nt-chip">' + esc(s.n) + '</span><span>' + esc((s.from || 'what the team said in Talk') +
        (by ? ', ' + by : '') + (at ? ' at ' + at : '')) + '</span></div>';
    });
    return h;
  }

  function plural(n, one, many) { return n + ' ' + (n === 1 ? one : many); }

  // The bar over the sections, only when something is marked.
  function barHtml(C, pend, notes) {
    if (!(C.added + C.replaced + C.removed) && !pend) return '';
    var log = notes.log || [], last = log.length ? log[log.length - 1] : null;
    var src = C.notes && last ? last : pend ? { by: pend.by, at: pend.at, from: 'draft' } : null;
    var from = '';
    if (src) {
      var whose = src.by ? personName(src.by) + '’s ' : 'the team’s ';
      from = ', from ' + esc(whose + String(src.from || 'words').replace(/^an? /, '')) + ' in Talk' + (src.at ? ' at ' + esc(clockTime(src.at)) : '');
    }
    var counts = plural(C.added, 'line', 'lines') + ' added' + (C.replaced ? ', ' + C.replaced + ' replaced' : '') + (C.removed ? ', ' + C.removed + ' removed' : '');
    return '<div class="nt-bar"><span class="nt-bt"><b>' + counts + '</b>' + from + '.' +
      (pend ? ' Some change the product and wait to be confirmed.' : '') + '</span><span class="grow"></span>' +   // stand-in words (picks page)
      (pend ? '<span class="lk" data-go="' + App.changeHref('/suggested/' + enc(pend.id)) + '">Review the change</span>' : '') +
      '<span class="btn sm ghost" data-nt="seen">Mark as seen</span></div>';
  }

  // The signed product is Product's; Notes draws it only as a change: rows of one pass that are marked, in groups.
  function changeGroups(passes) {
    var h = '';
    [['What it is', 'what'], ['What is in it', 'init'], ['What was dropped, and why', 'dropped']].forEach(function (g) {
      var rows = [];
      passes.forEach(function (p) { if (p[g[1]]) rows = rows.concat(p[g[1]].rows.filter(function (r) { return r.k !== 'same'; })); });
      if (rows.length) h += '<div class="nt-sub">' + esc(g[0]) + '</div>' + rows.map(rowHtml).join('');
    });
    return h;
  }

  function docHtml(ctx, ver, notes) {
    var live = !!(notes && !notes.off && !notes.no_kinds);
    var C = { added: 0, replaced: 0, removed: 0, notes: 0 };
    var seenHere = live && cleared && cleared.edit === (notes.newest || '') && cleared.version === ver.id;
    var base = live && !seenHere ? baseVersion(ctx, ver, notes) : null;
    var pend = live && notes.pending && notes.pending.length ? notes.pending[0] : null;
    var nlog = live && notes.log && notes.log.length ? notes.log[notes.log.length - 1] : null;
    var updAt = nlog && nlog.at ? nlog.at : ver.at;   // the newest Notes edit's time, else the signed version's
    var h = '<div class="nt-col"><div class="nt-ro">' + ico(ICON.notes) +
      '<span>Only the assistant writes here. People read it, and confirm what changes the product.</span><span class="grow"></span>' +   // stand-in words (picks page)
      (updAt ? '<span>Updated ' + esc(clockTime(updAt)) + '</span>' : '') + '</div>';
    h += '<div class="nt-t">' + esc(ver.idea || '') + '</div>';
    var who = live ? unsignedRows(seenHere ? { sections: noMarks(notes.sections) } : notes, 'who', C) : [];
    var undecided = live ? unsignedRows(seenHere ? { sections: noMarks(notes.sections) } : notes, 'undecided', C) : [];
    function passOf(b, p) {   // the signed product's lines for one comparison, counted into C
      return { what: whatRows(ver, b, p, C), init: inItRows(ctx, ver, b, p, C), dropped: droppedRows(ver, b, p, C) };
    }
    var waiting = pend ? changeGroups([passOf(null, pend)]) : '';
    var since = base ? changeGroups([passOf(base, null)]) : '';
    h += live ? barHtml(C, pend, notes) : '';
    if (live) h += unsignedHtml('Who it is for', who);
    if (waiting) h += headHtml('Waiting to be confirmed', '', true) + waiting;
    if (since) h += headHtml('Changed since you last looked', '', false) + since;
    if (!waiting && !since) {
      h += '<div class="nt-quiet nt-prod">The product as confirmed is on <span class="lk" data-go="#/product">Product</span>.</div>';   // stand-in words (picks page)
    }
    if (live) h += unsignedHtml('Not decided yet', undecided);
    return h + cameFromHtml(live ? notes : null) + '</div>';
  }
  function noMarks(sections) {   // the person marked it seen: the lines stay, nothing is marked
    var out = {};
    Object.keys(sections || {}).forEach(function (k) {
      out[k] = (sections[k] || []).map(function (l) { return Object.assign({}, l, { added: false }); });
    });
    return out;
  }

  // The same box Product shows before the first change.
  function emptyHtml() {
    return '<div class="nt nt-empty"><div class="emptyst"><span class="ic">' + ico('<path d="M2.5 4.5h8l-2-2M11.5 9.5h-8l2 2"/>') +
      '</span><b style="color:var(--text)">No changes yet</b>' +
      '<span class="s12">Say a change once. Every AI helper hears it at its next step.</span>' +
      '<span class="s12"><span class="lk" data-go="' + App.changeHref('') + '">Write a change in ' + App.changeIn() + '</span></span></div></div>';   // stand-in words (picks page)
  }

  // ---- the panel: read-only ----
  // The server's step when the assistant is not connected (`/api/assistant` `step`), read once the panel needs it (switch `app_setup`).
  var asked = null, stepSaid = null, lineSaid = '';
  function step() {
    if (asked === null) {
      asked = true;
      App.get('/api/assistant').then(function (a) {
        stepSaid = a && (a.step === 'install' && typeof a.install_line === 'string' && a.install_line || a.step === 'signin') ? a.step : null;
        lineSaid = stepSaid === 'install' ? a.install_line : '';
        if (stepSaid) App.redraw();
      }, function () { /* the usual words stay */ });
    }
    return stepSaid;
  }
  function panelHtml(notes) {
    var h = '<aside class="asst"><div class="asst-h">' + ico(ICON.helpers) + 'Assistant</div><div class="asst-b nt-pb">';
    h += '<div class="note">Only the assistant writes Notes, from what the team says in Talk.</div>';   // stand-in words (picks page)
    if (App.talkDock && App.talkDock.open && App.switchOn('talk')) {
      h += '<div><span class="btn sm" data-nt="talk">Open Talk</span></div>';
    }
    if (notes && !notes.off) {
      if (notes.no_kinds) h += '<div class="note nt-warn">' + esc(notes.reason || '') + '</div>';
      else if (!notes.source) {   // not connected
        if (App.switchOn('app_setup') && step() === 'install') {
          h += '<div class="note">The assistant needs Claude Code on this laptop, and it is not installed. Open Terminal and paste this line:<br>' +
            '<code style="font-size:11px">' + lineSaid.split(' ').map(function (w) { return '<span style="white-space:nowrap">' + esc(w) + '</span>'; }).join(' ') + '</code><br>Then run claude once and sign in.</div>';   // stand-in words (picks page)
        } else {
          h += '<div class="note">The assistant needs Claude Code on this laptop. Open Terminal, run claude once and sign in.</div>';
        }
        h += '' +
          '<div class="note">Nothing here writes Notes for you until then.</div>' +
          '<div class="note">To change the product, write the change yourself.</div>' +
          '<div><span class="lk" data-go="' + App.changeHref('') + '">Write a change in ' + App.changeIn() + '</span></div>';   // stand-in words (picks page)
      }
      (notes.log || []).forEach(function (e) {
        var by = e.by ? personName(e.by) : 'Someone';
        h += '<div class="msg hu"><div class="by">' + esc(by) + ' ' + esc(clockTime(e.at)) + '</div><div class="bub">' +
          '<span class="chipf">' + esc(e.from || '') + '</span></div></div>' +
          '<div class="msg"><div class="by">' + ico(ICON.helpers) + 'Assistant ' + esc(clockTime(e.at)) + '</div><div class="bub">' + esc(e.said || '') + '</div></div>';
      });
      if (notes.writing) h += '<div class="note nt-writing">The assistant is writing Notes from what was just said.</div>';   // stand-in words (picks page)
      if (notes.error) h += '<div class="note nt-warn">' + esc(notes.error) + '</div>';
    }
    return h + '</div></aside>';
  }

  function html(ctx, notes) {
    var ver = ctx.ver;
    if (!ver) {
      var loaded = ctx.versions.length > 0 || (watched && watched.loadWatch && watched.loadWatch.last());
      return loaded ? '<div class="split">' + emptyHtml() + panelHtml(notes) + '</div>' : '';
    }
    return '<div class="split"><div class="nt nt-doc">' + docHtml(ctx, ver, notes) + '</div>' + panelHtml(notes) + '</div>';
  }

  // ---- seen ----
  function postSeen() {
    if (!drawn) return;
    App.post('/api/notes/seen', { edit: drawn.edit, version: drawn.version }).then(function () { /* kept */ }, function () { /* the next visit asks again */ });
  }
  function closestOf(t, sel) { return t && t.closest ? t.closest(sel) : null; }
  function onClick(e) {
    var n = closestOf(e.target, '[data-nt]');
    var what = n && n.getAttribute('data-nt');
    if (what === 'seen') { postSeen(); cleared = drawn ? { edit: drawn.edit, version: drawn.version } : null; App.redraw(); }
    else if (what === 'talk' && App.talkDock && App.talkDock.open) App.talkDock.open('');
  }

  App.screen('notes', {
    built: true, nav: 'notes',
    topbar: function () { return '<div class="crumb"><span>Notes</span></div><span class="grow"></span>' + U.topRight('Search'); },
    mount: function (el) {
      root = el; drawn = null; cleared = null;
      watched = { loadWatch: App.watch('/api/changes', 5000),   // tells "no version yet" from "not loaded yet"
        notesWatch: App.watch('/api/notes', 3000) };
      if (!el._nt) {   // the container outlives the screen: listen once, the handlers check what is shown
        el._nt = true;
        el.addEventListener('click', onClick);
      }
    },
    draw: function (el, ctx) {
      var notes = watched && watched.notesWatch ? watched.notesWatch.last() : null;
      if (notes && typeof notes !== 'object') notes = null;
      drawn = notes && !notes.off && !notes.no_kinds ? { edit: notes.newest || '', version: ctx.ver ? ctx.ver.id : '' } : null;
      var h = html(ctx, notes);
      if (el._html === h) return;
      var kept = SCROLLERS.map(function (sel) { var n = el.querySelector(sel); return n ? n.scrollTop : 0; });
      U.setHtml(el, h);
      SCROLLERS.forEach(function (sel, i) {   // a redraw keeps the scrolled document where it was
        var n = el.querySelector(sel);
        if (n && kept[i]) n.scrollTop = kept[i];
      });
    },
    unmount: function () {
      postSeen();   // what was drawn is now seen
      if (watched) { if (watched.loadWatch) watched.loadWatch.stop(); if (watched.notesWatch) watched.notesWatch.stop(); }
      watched = null; drawn = null; cleared = null; root = null;
    }
  });
})();
