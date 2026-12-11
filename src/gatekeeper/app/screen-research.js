// The Research screen (docs/app-screens.md, docs/research-shelf.md): a shelf of reports on the left (it folds away), the open
// report as writing in the middle, the Talk chat beside it. It reads only the `shelf` key of GET /api/research and writes
// only POST /api/research/reading. A quote or a pick leaves for Talk as a browser event on window (relate:talk-quote,
// relate:talk-pick); Talk records it. Every text from the server is set as text, never as markup; an address is a link only
// when it is http or https. A classic script that registers with window.App.
(function () {
  'use strict';

  var U = App.util, pointerMode = U.pointerMode, onPointer = U.onPointer, onAnyKey = U.onAnyKey;
  var esc = U.esc, ico = U.ico;

  var EVERY_MS = 3000;          // the answer is read again this often while the screen is shown
  var READING_MS = 300000;      // an open report's reading is posted again this often (5 minutes)
  var READING_HOLD_MS = 360000; // and each reading holds this long past its post (6 minutes); a closing reading holds to now
  var HIT_MS = 3000;            // a footnote a note's address names is lit this long
  var NEW_FLAG_MS = 3000;       // a flag on a quote that is new since the last draw shows this long
  var STANCE_WORD = { supports: 'supports', contradicts: 'contradicts', concerns: 'is about' };
  var KEY_FOLDED = 'relate.research.shelf-folded';
  var MARK = /\[\^([^\]\s]+)\]/g;

  var S = null;                 // the shown screen's state; null when it is not shown
  var listeners = null;

  function fresh() {
    return { ans: null, watch: null, root: null, picks: [], folded: readFolded(), sel: null, lit: null,
      seen: null, fresh: {}, readFor: null, readTimer: null, openId: null, scrolled: null, hidden: false, hit: null, hitKey: null };
  }

  // ---- the shelf's fold, remembered on this laptop ----
  function readFolded() {
    try { return !!(typeof localStorage !== 'undefined' && localStorage.getItem(KEY_FOLDED) === '1'); } catch (e) { return false; }
  }
  function writeFolded(on) {
    try { if (typeof localStorage !== 'undefined') localStorage.setItem(KEY_FOLDED, on ? '1' : '0'); } catch (e) { /* a private window keeps nothing */ }
  }

  // ---- small helpers ----
  function safeLink(address) {   // the address when it is an http or https one with no white space, else null
    var a = String(address == null ? '' : address).trim();
    return /^https?:\/\/[^\s]+$/i.test(a) ? a : null;
  }
  function reportRoute(id) { return '#/research/' + encodeURIComponent(id); }
  function shelf() {
    var s = S && S.ans && S.ans.shelf;
    return { reports: s && Array.isArray(s.reports) ? s.reports : [], people: s && Array.isArray(s.people) ? s.people : [] };
  }
  function byId(list, id) {
    for (var i = 0; i < list.length; i++) if (list[i].id === id) return list[i];
    return null;
  }
  function colourOf(name) {   // the person's colour index 0 to 7; the browser's own worked-out index, the server's when the browser has none
    if (App.personColour) return App.personColour(name);
    var p = shelf().people.filter(function (x) { return x.name === name; })[0];
    return p && typeof p.colour === 'number' ? p.colour : 7;
  }
  function pc(name) { return '--pc:var(--person-' + colourOf(name) + ');--pt:var(--person-' + colourOf(name) + '-tint)'; }
  function dayOf(iso) { var t = Date.parse(iso); if (isNaN(t)) return ''; var d = new Date(t); return d.getFullYear() + '-' + d.getMonth() + '-' + d.getDate(); }
  var MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  function dateWord(iso) {   // "Dec 4": the day, no year
    var t = Date.parse(iso);
    if (isNaN(t)) return '';
    var d = new Date(t);
    return MONTHS[d.getMonth()] + ' ' + d.getDate();
  }
  function whenWord(iso) {   // "11:18" today, else "Dec 4, 11:18"
    return dayOf(iso) === dayOf(new Date().toISOString()) ? U.clockTime(iso) : dateWord(iso) + ', ' + U.clockTime(iso);
  }

  // ---- the shelf: top-level reports newest first, each follow-up under the report it follows ----
  function rowsOf(reports) {   // [{r, depth, parent}] in shelf order
    var ids = {}, kids = {}, out = [];
    reports.forEach(function (r) { ids[r.id] = r; });
    reports.forEach(function (r) {
      var p = r.follows_up && r.follows_up.id && ids[r.follows_up.id] ? r.follows_up.id : null;
      if (p) (kids[p] = kids[p] || []).push(r);
    });
    function add(r, depth, parent) {
      out.push({ r: r, depth: depth, parent: parent });
      (kids[r.id] || []).forEach(function (c) { add(c, depth + 1, r); });
    }
    reports.forEach(function (r) {
      var p = r.follows_up && r.follows_up.id && ids[r.follows_up.id];
      if (!p) add(r, 0, null);
    });
    return out;
  }
  function shelfDate(row) {   // "today 11:18 · asked by Jonathan"; a follow-up the same day as its parent: "11:52 · follow-up to the report above"
    var r = row.r, when;
    if (row.parent && dayOf(r.at) === dayOf(row.parent.at)) when = U.clockTime(r.at);
    else if (dayOf(r.at) === dayOf(new Date().toISOString())) when = 'today ' + U.clockTime(r.at);
    else when = dateWord(r.at);
    var tail = row.parent ? 'follow-up to the report above' : (r.asked_by ? 'asked by ' + U.personName(r.asked_by) : 'written by the crew');
    return when + ' · ' + tail;
  }
  function shelfHtml(rows, open) {
    var h = '<nav class="rs-shelf" aria-label="Reports"><div class="rs-sh"><span>REPORTS</span>' +
      '<button type="button" class="rs-fold" data-rs="shelf-toggle" aria-expanded="true" aria-label="Hide the list of reports" title="Hide the list of reports">' +
      ico('<path d="M8.5 3.5L5 7l3.5 3.5"/>') + '</button></div><div class="rs-sl">';
    rows.forEach(function (row) {
      var r = row.r, on = open && r.id === open.id, picked = S.picks.indexOf(r.id) >= 0;
      h += '<div class="rs-si' + (on ? ' rs-on' : '') + (picked ? ' rs-pick' : '') + (row.depth ? ' rs-child' : '') + '"' + (row.depth ? ' style="margin-left:' + (14 * Math.min(row.depth, 3)) + 'px"' : '') + '>' +
        '<button type="button" class="rs-ck" role="checkbox" aria-checked="' + (picked ? 'true' : 'false') + '" data-rs="pick" data-id="' + esc(r.id) + '" aria-label="Pick ' + esc(r.title) + ' to ask Talk about it">' +
        (picked ? '<span aria-hidden="true">✓</span>' : '') + '</button>' +
        '<div class="rs-sit" role="link" tabindex="0" data-go="' + esc(reportRoute(r.id)) + '"' + (on ? ' aria-current="page"' : '') + '>' +
        '<span class="rs-st">' + esc(r.title) + '</span><span class="rs-sd">' + esc(shelfDate(row)) + '</span></div></div>';
    });
    h += '</div><div class="rs-pickline' + (S.picks.length ? ' rs-picked' : '') + '">' +
      (S.picks.length ? S.picks.length + ' picked · in your Talk message' : 'Pick reports to ask Talk about them.') + '</div></nav>';   // the final mock's words
    return h;
  }
  function railHtml() {   // the folded shelf: only its edge, with the way back
    return '<div class="rs-rail"><button type="button" class="rs-fold" data-rs="shelf-toggle" aria-expanded="false" aria-label="Show the list of reports" title="Show the list of reports">' +
      ico('<path d="M5.5 3.5L9 7l-3.5 3.5"/>') + '</button></div>';
  }

  // ---- the open report as writing ----
  function hitClass(n) { return S && S.hit && S.hit.n === n && S.hit.until > Date.now() ? ' rs-hit' : ''; }
  function shortHtml(r) {   // the short version as text, its footnote marks as the same superscript numbers the sections use
    var nums = {}, raw = String(r.short == null ? '' : r.short), out = '', at = 0, m;
    (r.sources || []).forEach(function (s) { nums[s.note_id] = s.n; });
    MARK.lastIndex = 0;
    while ((m = MARK.exec(raw))) {
      out += esc(raw.slice(at, m.index));
      at = m.index + m[0].length;
      var num = nums[m[1]];
      if (num) out += '<sup class="rs-fn' + hitClass(num) + '" role="link" tabindex="0" data-rs="fn" data-n="' + num + '" aria-label="Source ' + num + '">' + num + '</sup>';
    }
    return out + esc(raw.slice(at));
  }
  function pieces(sec, quotes, marksIn) {   // a section's paragraphs, each cut into text, footnote marks and quoted passages by raw offsets
    var raw = String(sec.text == null ? '' : sec.text), n = raw.length, marks = [], m, paras = [], pm;
    MARK.lastIndex = 0;
    while ((m = MARK.exec(raw))) marks.push({ s: m.index, e: m.index + m[0].length, id: m[1] });
    var para = /[^\n]+(?:\n(?!\n)[^\n]*)*/g;
    while ((pm = para.exec(raw))) paras.push({ s: pm.index, e: pm.index + pm[0].length });
    if (!paras.length) paras.push({ s: 0, e: n });
    function snap(c) {   // a quote edge inside a footnote mark moves to the mark's end
      for (var i = 0; i < marks.length; i++) if (c > marks[i].s && c < marks[i].e) return marks[i].e;
      return Math.max(0, Math.min(n, c));
    }
    var qs = quotes.map(function (q) { return { q: q, s: snap(+q.start), e: snap(+q.end) }; }).filter(function (x) { return x.e > x.s; });
    return paras.map(function (p) {
      var cuts = [p.s, p.e];
      marks.forEach(function (k) { if (k.s >= p.s && k.e <= p.e) { cuts.push(k.s, k.e); } });
      qs.forEach(function (x) { if (x.s > p.s && x.s < p.e) cuts.push(x.s); if (x.e > p.s && x.e < p.e) cuts.push(x.e); });
      cuts = cuts.sort(function (a, b) { return a - b; }).filter(function (c, i, all) { return i === 0 || c !== all[i - 1]; });
      var h = '', notes = [];
      for (var i = 0; i + 1 < cuts.length; i++) {
        var a = cuts[i], b = cuts[i + 1], mk = null;
        marks.forEach(function (k) { if (k.s === a && k.e === b) mk = k; });
        if (mk) {
          var num = marksIn(mk.id);
          if (num) h += '<sup class="rs-fn' + hitClass(num) + '" role="link" tabindex="0" data-rs="fn" data-n="' + num + '" data-s="' + a + '" data-e="' + b + '" aria-label="Source ' + num + '">' + num + '</sup>';
          continue;
        }
        var cov = qs.filter(function (x) { return x.s <= a && x.e >= b; });
        var txt = esc(raw.slice(a, b));
        if (cov.length) {
          var first = cov[0].q, lit = S.lit && cov.some(function (x) { return x.q.id === S.lit; });
          h += '<span class="rs-q' + (lit ? ' rs-lit' : '') + '" style="' + pc(first.by) + '" data-s="' + a + '" data-q="' + esc(cov.map(function (x) { return x.q.id; }).join(' ')) + '">' + txt + '</span>';
        } else h += '<span data-s="' + a + '">' + txt + '</span>';
        qs.forEach(function (x) {   // each quote's flag, after the passage's last piece: shown on pointing and for a moment when new
          if (x.e === b) {
            var isNew = S.fresh[x.q.id] > Date.now(), isLit = S.lit === x.q.id;
            h += '<span class="rs-flag' + (isNew ? ' rs-new' : '') + (isLit ? ' rs-lit' : '') + '" style="' + pc(x.q.by) + '" data-q="' + esc(x.q.id) + '" aria-hidden="true">' + esc(U.personName(x.q.by)) + '</span>';
          }
        });
      }
      qs.forEach(function (x) { if (x.s >= p.s && x.s < p.e) notes.push(x.q); });
      return { s: p.s, e: p.e, html: h, notes: notes };
    });
  }
  function noteHtml(q) {   // a person's words in the margin, level with the passage like a Docs comment: name, words, time
    var isNew = S.fresh[q.id] > Date.now();
    return '<div class="rs-note' + (S.lit === q.id ? ' rs-lit' : '') + (isNew ? ' rs-new' : '') + '" style="' + pc(q.by) + '" data-q="' + esc(q.id) + '">' +
      '<div class="rs-nh"><b>' + esc(U.personName(q.by)) + '</b><span class="rs-nt">' + esc(whenWord(q.at)) + '</span></div>' +
      '<div class="rs-nw">' + (q.words ? esc(q.words) : '<span class="rs-nq">quoted this passage</span>') + '</div></div>';   // stand-in words (picks page)
  }
  function sectionHtml(r, sec) {
    var nums = {};
    (r.sources || []).forEach(function (s) { nums[s.note_id] = s.n; });
    var quotes = (r.quotes || []).filter(function (q) { return q.section === sec.id; });
    var ps = pieces(sec, quotes, function (id) { return nums[id] || 0; });
    var h = '<section class="rs-sec" data-sec="' + esc(sec.id) + '"><h2 class="rs-h2">' + esc(sec.heading) + '</h2>';
    ps.forEach(function (p) {
      h += '<div class="rs-row"><p class="rs-p" data-ps="' + p.s + '" data-pe="' + p.e + '">' + p.html + '</p><div class="rs-margin">' + p.notes.map(noteHtml).join('') + '</div></div>';
    });
    return h + '</section>';
  }
  function linkTo(r) { return '<a class="rs-lk" role="link" tabindex="0" data-go="' + esc(reportRoute(r.id)) + '">' + esc(r.title) + '</a>'; }
  function originHtml(r, reports) {
    var f = r.follows_up, h = '';
    if (f) {
      var parent = byId(reports, f.id), who = r.asked_by ? U.personName(r.asked_by) : '', ask = r.asked_words || f.words || '';
      h += '<div class="rs-origin">A follow-up to ' + (parent ? linkTo(parent) : '<b>' + esc(f.title || f.id) + '</b>') + '.';
      if (who) h += ' <b>' + esc(who) + '</b> asked' + (f.quote ? ' about <i>“' + esc(f.quote) + '”</i>' : '') + (ask ? ': “' + esc(ask) + '”' : '');
      h += '</div>';
    }
    if (r.compares && r.compares.length) {
      var names = r.compares.map(function (id) { var c = byId(reports, id); return c ? linkTo(c) : '<b>' + esc(id) + '</b>'; });
      h += '<div class="rs-origin">Compares ' + (names.length > 1 ? names.slice(0, -1).join(', ') + ' and ' + names[names.length - 1] : names[0]) + '</div>';
    }
    return h;
  }
  function peopleHere(r) {   // who has it open now (a ring), who has read it (a Reading of theirs), and who only asked or quoted
    var out = [], seen = {};
    (r.readers || []).forEach(function (x) { if (!seen[x.by]) { seen[x.by] = 1; out.push({ by: x.by, role: x.open ? 'open' : 'read' }); } });
    var quoted = {};
    (r.quotes || []).forEach(function (q) { if (q.by) quoted[q.by] = true; });
    var others = [r.asked_by].concat((r.quotes || []).map(function (q) { return q.by; }));
    others.forEach(function (by) {
      if (!by || seen[by]) return;
      seen[by] = 1;
      out.push({ by: by, role: by === r.asked_by ? (quoted[by] ? 'asked and quoted' : 'asked') : 'quoted' });
    });
    return out;
  }
  function avatarsHtml(r) {
    var ps = peopleHere(r);
    if (!ps.length) return '';
    var WORDS = { open: 'has this open now', read: 'has read it' };   // stand-in words (picks page)
    return '<div class="rs-avs">' + ps.map(function (p) {
      var name = U.personName(p.by), says = WORDS[p.role] || p.role, cls = p.role === 'open' ? 'rs-av-open' : (p.role === 'read' ? 'rs-av-read' : 'rs-av-ask');
      return '<span class="rs-av ' + cls + '" style="' + pc(p.by) + '" title="' + esc(name + ' ' + says) + '">' +
        '<span aria-hidden="true">' + esc(name.charAt(0).toUpperCase()) + '</span><span class="rs-sr">' + esc(name + (p.role === 'open' ? ', open now' : ', ' + says)) + '</span></span>';
    }).join('') + '</div>';
  }
  function sourcesHtml(r) {
    if (!r.sources || !r.sources.length) return '';
    return '<div class="rs-sources">' + r.sources.map(function (s) {
      var link = safeLink(s.address), where = U.sourceName(s.address, ''), t = esc(s.title || s.note_id);
      return '<span class="rs-source' + hitClass(s.n) + '" id="rs-src-' + s.n + '"><span class="rs-sn">' + s.n + '</span> ' + (link ? '<a href="' + esc(link) + '" target="_blank" rel="noopener noreferrer">' + t + '</a>' : t) +
        (where ? ' <span class="rs-where">(' + esc(where) + ')</span>' : '') + '</span>';
    }).join('') + '</div>';
  }
  function articleHtml(r, reports) {
    var kick = (r.asked_by ? 'Asked by ' + esc(U.personName(r.asked_by)) + ' in Talk' : 'Written by the crew') + ' · ' + esc(whenWord(r.at));   // the final mock's words
    var h = '<article class="rs-art" id="rs-art"><div class="rs-top"><div class="rs-kick">' + kick + '</div>' + avatarsHtml(r) + '</div>' +
      '<h1 class="rs-h1">' + esc(r.title) + '</h1>' + originHtml(r, reports);
    if (r.short) h += '<div class="rs-short"><span class="rs-k">THE SHORT VERSION</span>' + shortHtml(r) + '</div>';   // the final mock's words
    (r.sections || []).slice().sort(function (a, b) { return (+a.order || 0) - (+b.order || 0); }).forEach(function (sec) { h += sectionHtml(r, sec); });
    return h + sourcesHtml(r) + '</article>';
  }
  function emptyHtml() {
    return '<div class="rs-empty"><div class="emptyst"><span class="ic">' + ico('<path d="M2.5 4h9M2.5 7h9M2.5 10h5"/>') + '</span>' +
      '<div class="t">No research reports yet</div>' +   // stand-in words (picks page)
      '<div class="d">Ask for research in Talk, in your own words, for example “Can you send researchers out on the keyboard row?”. The crew’s report lands here, on the shelf.</div></div></div>';   // stand-in words (picks page)
  }

  // ---- which report is open: the route's report, else the report that cites the note named, else a note no report cites, else the newest ----
  function openOf(reports, ctx) {
    var id = ctx && ctx.params && ctx.params[0] ? ctx.params[0] : null, note = null, r = id ? byId(reports, id) : null, only = null;
    if (!r && id) {
      reports.forEach(function (x) { if (!r && (x.sources || []).some(function (s) { if (s.note_id === id) { note = s.n; return true; } return false; })) r = x; });
      if (!r) only = byId(S && S.ans && Array.isArray(S.ans.notes) ? S.ans.notes : [], id);   // a note no report cites: shown as itself
    }
    return { report: r || (only ? null : reports[0]) || null, note: r && note ? note : null, only: only };
  }
  function noteViewHtml(n) {   // a note no report cites: title, summary, where it was read, its stance links and its proof, in the reading column
    var where = U.sourceName(n.address, n.sha256), link = safeLink(n.address);
    var stances = (n.links || []).map(function (l) { return '<li><span class="rs-stance">' + esc(STANCE_WORD[l.stance] || l.stance) + '</span> ' + esc(l.name || l.id) + '</li>'; }).join('');
    return '<article class="rs-art rs-noteview" id="rs-art"><div class="rs-top"><div class="rs-kick">A research note' + (n.read ? ' \u00b7 read ' + esc(n.read) : '') + '</div></div>' +   // stand-in words (picks page)
      '<h1 class="rs-h1">' + esc(n.title || n.id) + '</h1>' +
      '<div class="rs-origin">No report cites this note yet.</div>' +   // stand-in words (picks page)
      (n.summary ? '<div class="rs-short">' + esc(n.summary) + '</div>' : '') +
      '<div class="rs-sources"><span class="rs-source"><span class="rs-sn">Where read</span> ' + (link ? '<a href="' + esc(link) + '" target="_blank" rel="noopener noreferrer">' + esc(n.address) + '</a>' : esc(where || n.address || '')) +
      (where && link ? ' <span class="rs-where">(' + esc(where) + ')</span>' : '') + '</span></div>' +   // stand-in words (picks page)
      (stances ? '<ul class="rs-stances">' + stances + '</ul>' : '') +
      U.proofHtml('rs:note:' + n.id, U.noteProofRows(n)) + '</article>';
  }

  function html(ctx) {
    if (!S || !S.ans) return '';
    var sh = shelf(), reports = sh.reports, o = openOf(reports, ctx);
    S.openId = null;
    if (!reports.length && !o.only) return '<div class="rs-wrap rs-wrap-empty"><div class="rs-main">' + emptyHtml() + '</div></div>';
    var r = o.report, rows = rowsOf(reports);
    S.openId = r ? r.id : null;
    var key = r && o.note ? r.id + ':' + o.note : null;
    if (key && S.hitKey !== key) {   // a note's address lights its footnote for a moment
      var mine = S;
      S.hitKey = key;
      S.hit = { n: o.note, until: Date.now() + HIT_MS };
      setTimeout(function () { if (S === mine) { S.hit = null; App.redraw(); } }, HIT_MS);
    } else if (!key) S.hitKey = null;
    var h = '<div class="rs-wrap' + (S.folded ? ' rs-folded' : '') + '">' + (S.folded ? railHtml() : shelfHtml(rows, r)) + '<div class="rs-main" id="rs-main">';
    if (S.folded) h += '<div class="rs-bar"><button type="button" class="rs-back" data-rs="shelf-toggle" aria-label="Back to the list of reports">' + ico('<path d="M8.5 3.5L5 7l3.5 3.5"/>') + '<span>Reports</span></button><span class="rs-bt">' + esc(r ? r.title : o.only.title || o.only.id) + '</span></div>';
    h += '<div class="rs-inner">' + (r ? articleHtml(r, reports) : noteViewHtml(o.only)) + '</div>';
    h += '<button type="button" id="rs-quote" class="rs-quote" data-rs="quote" hidden>Quote in Talk</button>';   // the final mock's words ("in your Talk message") ; stand-in words (picks page)
    return h + '</div></div>';
  }

  // ---- talk: quotes, picks ----
  function send(type, detail) {
    try {
      if (typeof CustomEvent === 'function' && window.dispatchEvent) window.dispatchEvent(new CustomEvent(type, { detail: detail }));
    } catch (e) { /* the page has no events: nothing to tell */ }
  }
  function pickedNow() {   // the reports' titles and times go along, so Talk's chips never show an id while it fetches the shelf
    var named = {};
    S.picks.forEach(function (id) { var r = byId(shelf().reports, id); if (r) named[id] = { title: r.title, at: r.at }; });
    send('relate:talk-pick', { reports: S.picks.slice(), named: named });
  }

  function locate(node, off) {   // {sec, pos}: the section a selection edge is in and its raw offset there, or null
    if (!node) return null;
    var el = node.nodeType === 1 ? node : (node.parentElement || node.parentNode);
    if (!el || !el.closest) return null;
    var seg = el.closest('[data-s]'), sec = el.closest('[data-sec]');
    if (seg && sec) {
      var s = +seg.getAttribute('data-s'), e = seg.getAttribute('data-e');
      if (e != null) return { sec: sec, pos: off > 0 ? +e : s };   // a footnote mark: an edge inside it falls on its near side
      return { sec: sec, pos: s + off };
    }
    var p = el.closest('[data-ps]');
    if (p && sec) return { sec: sec, pos: node.nodeType === 1 && off > 0 ? +p.getAttribute('data-pe') : +p.getAttribute('data-ps') };
    return null;
  }
  function selection() {   // the quote a person has selected: {report, section, start, end, text}, or null
    var g = typeof window !== 'undefined' && window.getSelection ? window.getSelection() : null;
    if (!g || !g.rangeCount || g.isCollapsed) return null;
    var rg = g.getRangeAt(0), a = locate(rg.startContainer, rg.startOffset), b = locate(rg.endContainer, rg.endOffset);
    if (!a || !S.openId) return null;
    var id = a.sec.getAttribute('data-sec'), r = byId(shelf().reports, S.openId), sec = r && byId(r.sections || [], id);
    if (!sec) return null;
    var raw = String(sec.text), start = a.pos, end = b && b.sec.getAttribute('data-sec') === id ? b.pos : raw.length;
    if (end < start) { var t = start; start = end; end = t; }
    while (start < end && /\s/.test(raw.charAt(start))) start++;
    while (end > start && /\s/.test(raw.charAt(end - 1))) end--;
    var text = raw.slice(start, end).replace(MARK, '').replace(/\s+/g, ' ').trim();
    if (!text) return null;
    var box = rg.getBoundingClientRect ? rg.getBoundingClientRect() : null;
    return { report: S.openId, section: id, start: start, end: end, text: text, box: box ? { x: box.left, y: box.bottom } : null };
  }
  function showQuote() {   // the one small action, set by hand so the redraw never clears the person's selection
    var q = S && S.root && S.root.querySelector ? S.root.querySelector('#rs-quote') : null;
    if (!q) return;
    q.hidden = !S.sel;
    if (S.sel && S.sel.box && q.style) { q.style.left = Math.max(8, Math.round(S.sel.box.x)) + 'px'; q.style.top = Math.round(S.sel.box.y + 6) + 'px'; }
  }
  function onSelect() {
    if (!S) return;
    var was = S.sel, now = selection();
    if (!now && !was) return;
    S.sel = now;
    showQuote();
  }
  function quoteNow() {
    var s = S.sel;
    if (!s) return;
    send('relate:talk-quote', { report: s.report, section: s.section, start: s.start, end: s.end, text: s.text });
    S.sel = null;
    try { if (window.getSelection) window.getSelection().removeAllRanges(); } catch (e) { /* nothing selected */ }
    showQuote();
  }

  // ---- pointing: a quote and its margin note light together, by hand on the page so no redraw runs ----
  function light(id) {
    if (!S) return;
    S.lit = id || null;
    var root = S.root;
    if (!root || !root.querySelectorAll) return;
    var all = root.querySelectorAll('[data-q]');
    for (var i = 0; i < all.length; i++) {
      var ids = String(all[i].getAttribute('data-q')).split(' '), on = !!id && ids.indexOf(id) >= 0, c = all[i].classList;
      if (c) { if (on) c.add('rs-lit'); else c.remove('rs-lit'); }
    }
  }
  function onOver(e) {
    var n = e.target && e.target.closest ? e.target.closest('[data-q]') : null;
    light(n ? String(n.getAttribute('data-q')).split(' ')[0] : null);
  }

  // ---- the answer: which quotes are new since the last draw ----
  function take(json) {
    if (!S) return;
    S.ans = json;
    var mine = S, quotes = [];
    shelf().reports.forEach(function (r) { (r.quotes || []).forEach(function (q) { quotes.push(q.id); }); });
    if (S.seen) {
      quotes.forEach(function (id) {
        if (S.seen[id]) return;
        S.fresh[id] = Date.now() + NEW_FLAG_MS;
        setTimeout(function () { if (S === mine) { delete S.fresh[id]; App.redraw(); } }, NEW_FLAG_MS);
      });
    }
    S.seen = S.seen || {};
    quotes.forEach(function (id) { S.seen[id] = true; });
    S.picks = S.picks.filter(function (id) { return !!byId(shelf().reports, id); });
  }

  // ---- reading: written on opening, renewed every 5 minutes (holding 6), and closed (holding to now) when the report is left or the page hidden; no selection and no cursor is sent ----
  function stamp(ms) { return new Date(ms).toISOString().replace(/\.\d+Z$/, 'Z'); }   // UTC, whole seconds
  function postReading(id, until) {
    App.post('/api/research/reading', { report: id, until: until }).catch(function () { /* an old server: nothing to hold */ });
  }
  function holdReading() { if (S && S.readFor && !S.hidden) postReading(S.readFor, stamp(Date.now() + READING_HOLD_MS)); }
  function closeReading() { if (S && S.readFor && !S.hidden) postReading(S.readFor, stamp(Date.now())); }
  function syncReading() {
    if (!S) return;
    if (S.readFor !== S.openId) {   // another report opened, or none: the old one is closed first
      closeReading();
      S.readFor = S.openId;
      holdReading();
    }
    if (!S.readFor || S.readTimer) return;
    var mine = S;
    (function again() {
      S.readTimer = setTimeout(function () {
        if (S !== mine) return;
        holdReading();
        again();
      }, READING_MS);
    })();
  }
  function onVisible() {   // the page hidden closes the reading; shown again, the report is read again
    if (!S) return;
    var hide = typeof document !== 'undefined' && (document.hidden === true || document.visibilityState === 'hidden');
    if (hide === S.hidden) return;
    if (hide) { closeReading(); S.hidden = true; }
    else { S.hidden = false; holdReading(); }
  }
  function onShelfPick(e) {   // Talk's chips changed: the picks here follow them (an empty list clears them)
    if (!S) return;
    var ids = e && e.detail && Array.isArray(e.detail.reports) ? e.detail.reports : [];
    var next = ids.filter(function (id) { return !S.ans || !!byId(shelf().reports, id); });
    if (next.join('\n') === S.picks.join('\n')) return;
    S.picks = next;
    App.redraw();
  }

  function onClick(e) {
    if (!S) return;
    var n = e.target && e.target.closest ? e.target.closest('[data-rs]') : null;
    if (!n) { onSelect(); return; }
    var a = n.getAttribute('data-rs');
    if (a === 'quote') quoteNow();
    else if (a === 'shelf-toggle') { S.folded = !S.folded; writeFolded(S.folded); App.redraw(); }
    else if (a === 'pick') {
      var id = n.getAttribute('data-id'), i = S.picks.indexOf(id);
      if (i >= 0) S.picks.splice(i, 1); else S.picks.push(id);
      pickedNow();
      App.redraw();
    } else if (a === 'fn') {
      var t = typeof document !== 'undefined' && document.getElementById ? document.getElementById('rs-src-' + n.getAttribute('data-n')) : null;
      if (t && t.scrollIntoView) t.scrollIntoView({ block: 'center' });
    }
  }
  function onKey(e) {
    onAnyKey(e);
    if (!S) return;
    if (e.key === 'Enter') {
      var n = e.target && e.target.closest ? e.target.closest('[data-rs="fn"]') : null;
      if (n) onClick(e);
    }
    if (e.key && e.key.indexOf('Arrow') === 0 || e.key === 'Shift') onSelect();
  }
  function onDown(e) {   // pressing the quote action keeps the passage selected
    onPointer(e);
    var n = e && e.target && e.target.closest ? e.target.closest('[data-rs="quote"]') : null;
    if (n && e.preventDefault) e.preventDefault();
  }

  function toNote(ctx) {   // a link by a note's id scrolls to that note's line at the foot of the report, once
    var o = S && S.ans ? openOf(shelf().reports, ctx) : null, key = o && o.note ? o.report.id + ':' + o.note : null;
    if (!key || S.scrolled === key) return;
    var el = typeof document !== 'undefined' && document.getElementById ? document.getElementById('rs-src-' + o.note) : null;
    if (!el) return;
    S.scrolled = key;
    if (el.scrollIntoView) el.scrollIntoView({ block: 'center' });
  }

  var def = {
    built: true, nav: 'research',
    topbar: function () { return '<div class="crumb"><span>Research</span></div><span class="grow"></span>' + U.topRight('Search'); },
    mount: function (el, ctx) {
      S = fresh();
      S.root = el;
      var mine = S;
      S.watch = App.watch('/api/research', EVERY_MS, function (json) { if (S === mine) take(json); });
      var last = S.watch.last();
      if (last) take(last);
      listeners = [['click', onClick], ['keydown', onKey], ['keyup', onSelect], ['mouseup', onSelect], ['selectionchange', onSelect],
        ['pointerdown', onDown], ['mouseover', onOver], ['focusin', onOver]];
      listeners.forEach(function (l) { document.addEventListener(l[0], l[1]); });
      document.addEventListener('visibilitychange', onVisible);
      window.addEventListener('relate:shelf-pick', onShelfPick);
    },
    draw: function (el, ctx) {
      if (!S) return;
      S.root = el;
      var out = html(ctx);
      if (el._html !== out) {
        var main = el.querySelector ? el.querySelector('.rs-main') : null, top = main ? main.scrollTop : 0;
        U.setHtml(el, out);
        var again = el.querySelector ? el.querySelector('.rs-main') : null;
        if (again && top) again.scrollTop = top;
        showQuote();
      }
      syncReading();
      toNote(ctx);
    },
    unmount: function () {
      (listeners || []).forEach(function (l) { document.removeEventListener(l[0], l[1]); });
      listeners = null;
      document.removeEventListener('visibilitychange', onVisible);
      window.removeEventListener('relate:shelf-pick', onShelfPick);
      closeReading();
      pointerMode(false);
      if (S && S.watch) S.watch.stop();
      S = null;
    },
    // the plain functions, so tests can call them
    state: function () { return S; },
    onVisible: onVisible,
    onShelfPick: onShelfPick,
    light: light,
    safeLink: safeLink
  };
  App.screen('research', def);
})();
