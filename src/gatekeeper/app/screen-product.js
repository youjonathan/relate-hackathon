// The Product screen (docs/app-screens.md): the idea's statement, the parts that are in the current
// version and the ones it drops with who builds each, the right-hand panel ("Right now" and "How it got
// here"), a part pressed, and the empty state. A classic script that registers with window.App.
(function () {
  'use strict';

  // The two headings of the right-hand panel: one line each to change.
  var HEAD_NOW = 'Right now';
  var HEAD_HOW = 'How it got here';
  var LINK_HOW = HEAD_HOW;   // the lead layout's link down to that section says the same words

  var U = App.util;
  var esc = U.esc, ico = U.ico, ICON = U.ICON, plural = U.plural, clockTime = U.clockTime, avatar = U.avatar;
  var personName = U.personName;

  var DESC_LIMIT = 46;        // a part's description is cut at this many characters, at a word
  var OLDER_EVERY_MS = 10000; // an older version's graph is read once; this is the slow rate it is asked again
  var DECIDED_EVERY_MS = 5000; // the helpers' decided lines (GET /api/decided), only while the `decided` switch is on
  var LOOKED_KEY = 'relate.decided.looked';
  var SORT_EVERY_MS = 2000;   // the current version's sorting
  var EVENT_EVERY_MS = 5000;  // the event's hours left and scoring lines (GET /api/event)
  var QUESTIONS_EVERY_MS = 5000;   // the idea's open questions (GET /api/questions), only while the `questions` switch is on
  var DEMO_EVERY_MS = 5000;        // the demo's steps (GET /api/demo), only while the `product_lead` switch is on

  var PILL_OF = { stop: 'Stopped', warned: 'Warned', go: 'Carried on' };
  var KIND_OF_ANSWER = { 'stop': 'stop', 'warning': 'warned', 'carry on': 'go' };

  var SCROLLERS = ['.pr-ov', '.pr-side', '.pl-ov'];
  var watched = null;   // { loaded, sortId, sort, older: {id: watch}, event: {json, failed} } of the shown screen

  function T7() { return !!(App.switchOn && App.switchOn('tabs_seven')); }   // with the switch on, AI helpers are called Agents
  function AIH(n) { return T7() ? (n === 1 ? 'agent' : 'agents') : (n === 1 ? 'AI helper' : 'AI helpers'); }
  function enc(id) { return encodeURIComponent(id); }
  function ms(iso) { var t = Date.parse(iso); return isNaN(t) ? null : t; }

  function joinNames(list) {   // "A", "A and B", "A, B and C"
    if (list.length < 2) return list.join('');
    return list.slice(0, -1).join(', ') + ' and ' + list[list.length - 1];
  }

  function cutDesc(text) {     // "A row above the keyboard shows your latest…"
    text = String(text || '').trim();
    if (text.length <= DESC_LIMIT) return text;
    var cut = text.slice(0, DESC_LIMIT), at = cut.lastIndexOf(' ');
    if (at > 0) cut = cut.slice(0, at);
    return cut.replace(/[\s,;:.\-]+$/, '') + '…';
  }

  // A description that still does not fit its column is cut again at a word, so it ends in one ellipsis with no
  // space before it, never where the style sheet would clip it.
  function fitDescs(el) {
    if (!el || !el.querySelectorAll) return;
    var cells = el.querySelectorAll('.pr-row>.ds');
    for (var i = 0; i < cells.length; i++) {
      var n = cells[i], full = n.getAttribute('data-full') || n.textContent || '';
      n.textContent = full;
      if (!(n.clientWidth > 0)) continue;
      var words = String(full).replace(/…$/, '').split(' ');
      while (n.scrollWidth > n.clientWidth && words.length > 1) {
        words.pop();
        n.textContent = words.join(' ').replace(/[\s,;:.\-]+$/, '') + '…';
      }
    }
  }

  function helperList(ctx) { return (ctx.helpers && ctx.helpers.helpers) || []; }
  function helperById(ctx, id) {
    var list = helperList(ctx);
    for (var i = 0; i < list.length; i++) if (list[i].id === id) return list[i];
    return null;
  }

  function sameIdea(a, b) {
    if (a.idea_id && b.idea_id) return a.idea_id === b.idea_id;
    return !!a.idea && a.idea === b.idea;
  }

  function replacesOther(v) { return !!(v && v.replaces && v.replaces.length); }

  // ---- what each part is called, and what is said of it ----
  function partNames(graph, ver) {
    var names = {};
    (ver.part_notes || []).forEach(function (n) { if (n.name) names[n.part] = n.name; });
    (ver.drop_reasons || []).forEach(function (n) { if (n.name) names[n.part] = n.name; });
    (graph.items || []).forEach(function (it) { if (it.kind === 'Choice' && it.name) names[it.id] = it.name; });
    return names;
  }

  // ---- the parts lists ----
  // Which helpers' work serves each part: { partId: [{helper, work}] }, earliest work first.
  function servingOf(ctx) {
    var serving = {};
    helperList(ctx).forEach(function (h) {
      if (U.endedFor(h, ctx.ver)) return;   // a listing that ended before this change was signed builds nothing in it
      (h.works || []).forEach(function (w) {
        (w.choices || []).forEach(function (c) {
          (serving[c.id] = serving[c.id] || []).push({ helper: h, work: w });
        });
      });
    });
    Object.keys(serving).forEach(function (id) {
      serving[id].sort(function (a, b) {
        var x = ms(a.work.at), y = ms(b.work.at);
        if (x == null) x = Infinity;
        if (y == null) y = Infinity;
        return x !== y ? x - y : String(a.helper.name).localeCompare(String(b.helper.name), undefined, { numeric: true });
      });
    });
    return serving;
  }

  // One line per helper whose work serves the part.
  function helperLines(serving, id) {
    var seen = {}, out = [];
    (serving[id] || []).forEach(function (s) {
      if (seen[s.helper.id]) return;
      seen[s.helper.id] = 1;
      out.push(s);
    });
    return out;
  }

  // The parts of one list, in order, with their depth: nested parts sit under the part they are part of.
  // Order: new parts first, then by the earliest time the team started building the part or a part under
  // it, parts nobody has built last, ties by name.
  function orderParts(ids, parts, parentOf, serving, names) {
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
      (serving[id] || []).forEach(function (s) {
        var t = ms(s.work.at);
        if (t != null && t < best) best = t;
      });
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

  // The pill for one helper on one part: its answer for the work that serves the part once it has
  // heard, "Not heard yet" while it has not.
  function pillFor(ctx, line, rows, sort, partId) {
    var row = rows[line.helper.id];
    if (!row) return '';
    if (row.kind === 'late') return U.pill('attn', 'Not heard yet');
    if (row.kind === 'nohooks') return U.noHooksPill();
    if (row.kind === 'soon') return '<span class="pill soon"><span class="dot hollow"></span>Not heard yet</span>';
    var kind = row.kind;
    var sorted = sort && (sort.helpers || []).filter(function (h) { return h.id === line.helper.id; })[0];
    if (sorted) {
      var w = (sorted.works || []).filter(function (x) { return x.id === line.work.id; })[0];
      if (w && KIND_OF_ANSWER[w.answer]) kind = KIND_OF_ANSWER[w.answer];
    }
    return PILL_OF[kind] ? U.pill(kind, PILL_OF[kind]) : '';
  }

  // Does the part, or any part under it, have a helper?
  function anyoneUnder(o, id) {
    function under(x) {
      for (var at = x, n = 0; at && n < 50; at = o.parentOf[at], n++) if (at === id) return true;
      return false;
    }
    return Object.keys(o.parts).some(function (x) { return under(x) && helperLines(o.serving, x).length > 0; });
  }

  // Who a tap on Talk's "Who takes <part>?" handed the part to, until that helper's claim arrives: the Talk dock's own
  // feed holds the hand-off as the Team message `handed:<part id>`, whose field `handed_to` is the helper's name.
  function handedTo(partId) {
    var feed = App.talkDock && App.talkDock.state ? App.talkDock.state().feed : null;
    var msgs = (feed && feed.team && feed.team.messages) || [];
    for (var i = 0; i < msgs.length; i++) {   // the hand-off sits in an actions group once the feed is folded
      var inside = msgs[i].kind === 'acts' ? msgs[i].acts || [] : [msgs[i]];
      for (var j = 0; j < inside.length; j++) if (inside[j].id === 'handed:' + partId) return String(inside[j].handed_to || '');
    }
    return '';
  }

  function rowHtml(ctx, ver, o) {
    var id = o.id, dropped = o.dropped, after = o.after;
    var selected = ctx.params[0] === id;
    var lines = helperLines(o.serving, id);
    var status = o.parts[id];
    var cls = 'o1 pr-row' + (o.depth ? ' ind' : '') + (dropped ? ' pr-gone' : '') + (selected ? ' sel' : '');
    var pad = o.depth ? ' style="padding-left:' + (24 * o.depth) + 'px"' : '';   // only the name is indented
    var desc = dropped ? o.reasons[id] : o.notes[id];
    var mk = dropped ? 'goes' : (after && status === 'new' ? 'new' : 'stays');
    var who = '', end = '';
    if (lines.length) {
      lines.forEach(function (l) {
        var h = l.helper;
        who += '<div class="pr-hl">' + avatar(U.helperLetter(h)) + '<span class="pr-hn">' + esc(h.name) + '</span>' +
          (h.tool ? '<span class="pr-pg">' + esc(U.programName(h.tool)) + '</span>' : '') +
          (U.isMine(h) ? '<span class="mine">yours</span>' : '') + '</div>';
        if (after) end += '<div class="pr-hl">' + pillFor(ctx, l, o.rows, o.sort, id) + '</div>';
      });
    } else {
      if (!dropped && !anyoneUnder(o, id)) {
        var handed = handedTo(id);
        who = '<div class="pr-hl"><span class="t3">' + (handed ? 'Handed to ' + esc(handed) : 'No one is building this yet') + '</span></div>';
      }
      if (after && !dropped && status === 'new') end = '<div class="pr-hl"><span class="s12 acc">new</span></div>';
    }
    var to = selected ? '#/product' : '#/product/' + enc(id);
    return '<div class="' + cls + '" data-go="' + esc(to) + '">' +
      '<span class="mk ' + mk + '"><i></i></span><span class="nm"' + pad + '>' + esc(o.names[id] || id) + openMark(o.openUnder, id) + '</span>' +
      '<span class="who">' + who + '</span><span class="ds" data-full="' + esc(cutDesc(desc)) + '">' + esc(cutDesc(desc)) + '</span>' +
      '<span class="end">' + end + '</span></div>';
  }

  function listHtml(ctx, ver, o) {
    var h = '';
    var after = o.after;
    var ids = Object.keys(o.parts).filter(function (id) { return (o.parts[id] === 'dropped') === o.dropped; });
    if (o.dropped && !after) return '';
    if (o.dropped && !ids.length) return '';
    var ordered = orderParts(ids, o.parts, o.parentOf, o.serving, o.names);
    h += '<div style="margin-top:' + (o.dropped ? 16 : 20) + 'px"></div>';
    h += '<div class="o1h"><span class="c1">' + (o.dropped ? 'Dropped' : 'In it now') + '<span class="n">' + ids.length +
      '</span></span><span class="c3 n">' + (o.dropped ? 'was built by' : 'built by') +
      '</span><span class="c4 n">' + (!o.dropped && after ? 'last change' : '') + '</span></div>';
    ordered.forEach(function (p) {
      h += rowHtml(ctx, ver, Object.assign({}, o, { id: p.id, depth: p.depth }));
    });
    return h;
  }

  // ---- the open questions (docs/questions.md), only while the `questions` switch is on ----
  function questionsOn() { return App.switchOn('questions'); }
  function questionList() {   // the questions read for the idea shown; null until the first answer or while the switch is off
    var j = questionsOn() && watched && watched.qWatch ? watched.q : null;
    return j && Array.isArray(j.questions) ? j.questions : null;
  }
  function quoted(t) { return '\u2018' + t + '\u2019'; }
  function openMark(openUnder, partId) {   // "1 open question" beside the part row a question is asked under
    var n = openUnder && openUnder[partId];
    return n ? '<span class="pr-qmark s12 acc">' + esc(plural(n, 'open question', 'open questions')) + '</span>' : '';
  }
  function openUnderOf(list) {
    var out = null;
    (list || []).forEach(function (q) {
      if (q.state !== 'open' || !q.under || !q.under.id) return;
      out = out || {};
      out[q.under.id] = (out[q.under.id] || 0) + 1;
    });
    return out;
  }
  function evidenceCount(q) {
    var seen = {}, n = 0;
    (q.options || []).forEach(function (op) {
      (op.evidence || []).forEach(function (e) { if (!seen[e.note]) { seen[e.note] = 1; n++; } });
    });
    return n;
  }
  function helpersOn(q) {   // the names of the helpers building any option, once each
    var seen = {}, out = [];
    (q.options || []).forEach(function (op) {
      (op.work || []).forEach(function (w) {
        var name = w.agent_name || w.agent;
        if (name && !seen[name]) { seen[name] = 1; out.push(name); }
      });
    });
    return out;
  }
  function settledLine(q) {   // "Picked ‘A’; rested on ‘note’" or "...; best call"
    var p = q.pick;
    if (!p) return '';
    var how = p.rested === 'best call' ? 'best call'
      : p.rested === 'evidence'
        ? ((p.rested_on || []).length
          ? 'rested on ' + joinNames(p.rested_on.map(function (n) { return quoted(n.title); }))
          : 'rested on notes this laptop does not hold')
        : '';
    return 'Picked ' + quoted(p.option_title) + (how ? '; ' + how : '');
  }
  function setAside(q) {
    return (q.options || []).filter(function (op) { return op.state === 'set aside'; })
      .map(function (op) { return quoted(op.title); });
  }
  function questionRow(q) {
    var open = q.state === 'open';
    var meta = [(q.under && q.under.title ? 'About ' + q.under.title : 'About the whole product')];
    if (open) {
      var notes = evidenceCount(q);
      meta.push(plural((q.options || []).length, 'option', 'options') + ', ' + plural(notes, 'note', 'notes'));
      var who = helpersOn(q);
      if (who.length) meta.push('Building: ' + who.join(', '));
    }
    var h = '<div class="pr-q' + (open ? '' : ' pr-qdone') + '" data-go="#/question/' + esc(enc(q.id)) + '"><div class="pr-qt">' + esc(q.title) + '</div>';
    h += '<div class="pr-qm s12 t3">' + esc(meta.join(' \u00b7 ')) + '</div>';
    if (!open) {
      h += '<div class="pr-qm s12 t2">' + esc(settledLine(q)) + '</div>';
      var aside = setAside(q);
      if (aside.length) h += '<div class="pr-qm s12 t3">' + esc('Set aside, kept: ' + aside.join(', ')) + '</div>';
    }
    return h + '</div>';
  }
  function questionsHtml() {   // nothing while the switch is off or before the first answer
    var list = questionList();
    if (!list) return '';
    var open = list.filter(function (q) { return q.state === 'open'; });
    var done = list.filter(function (q) { return q.state !== 'open'; });
    var h = '<div style="margin-top:20px"></div><div class="o1h pr-qh"><span class="c1">Questions<span class="n">' + list.length +
      '</span></span><span class="pr-qask"><span class="lk" data-go="#/question/new">Ask a question</span></span></div>';
    if (!list.length) return h + '<div class="pr-qnone s12 t3">Nothing is waiting for a pick.</div>';
    return h + open.concat(done).map(questionRow).join('');
  }

  // ---- the statement ----
  function statementHtml(ctx, ver, tag) {
    var after = replacesOther(ver);
    var signer = ver.signer ? personName(ver.signer) : '';
    var at = ver.at ? clockTime(ver.at) : '';
    var atPart = at ? ' at ' + at : '';
    var how = after ? 'the change' + (signer ? ' ' + signer : '') + (signer ? ' made' : ' confirmed') + atPart
      : (signer ? 'the first version, which ' + signer + ' made' + atPart : 'the first version, confirmed' + atPart);
    var to = '#/change/' + enc(ver.id);
    var h = '<div class="ov-name">' + esc(ver.idea || '') + '</div>';
    if (ver.product != null && ver.product !== '') h += '<div class="ov-st">' + esc(ver.product) + '</div>';
    h += '<div class="ov-as">As of <span class="lk" data-go="' + esc(to) + '">' + esc(how) + '</span>' +
      (tag ? '<span class="tag pr-tag" data-go="' + esc(to) + '">' + esc(tag) + '</span>' : '') + '</div>';
    if (after) {
      h += '<div class="ov-as"><button type="button" class="btn sm" data-go="' + esc(to) + '">' + ico('<path d="M4.5 3.2v7.6l6-3.8z"/>') +
        'See how it came to this version</button></div>';
    }
    return h;
  }

  // ---- the right-hand panel ----
  function rowMap(ctx) {
    var rows = {};
    ((ctx.work && ctx.work.rows) || []).forEach(function (r) { rows[r.helper] = r; });
    return rows;
  }

  // How many helpers have heard the current version: from the frame's rows, else (a first version has no
  // sorting) from each helper's own record of hearing it.
  function heardCount(ctx, ver, rows) {
    if (rows.length) {
      return { total: rows.length, heard: rows.filter(function (r) { return r.kind === 'stop' || r.kind === 'warned' || r.kind === 'go'; }).length };
    }
    var list = helperList(ctx).filter(function (h) { return !U.endedFor(h, ver); });
    return { total: list.length, heard: list.filter(function (h) {
      return (h.heard || []).some(function (x) { return x.version === ver.id && x.heard; });
    }).length };
  }

  function rightNow(ctx, ver, names) {
    var rows = (ctx.work && ctx.work.rows) || [];
    var h = '<div class="hd">' + esc(HEAD_NOW) + '</div>';
    var n = heardCount(ctx, ver, rows);
    if (!n.total) return h;
    if (n.heard === n.total) return h + '<div style="display:flex">' + U.pill('go', 'Every ' + AIH(1) + ' has heard') + '</div>';
    var bare = U.noHooksLead(rows.filter(function (r) { return r.kind === 'nohooks'; }).map(function (r) { return r.tool; }), rows.filter(function (r) { return r.kind === 'nohooks'; }).map(function (r) { return r.listed_by; }));
    var waits = U.notHeardWords(rows);
    h += '<div class="s12 t2 pr-pre">' + n.heard + ' of ' + n.total + ' ' + AIH(2) + ' have heard the last change.' +
      (waits ? ' ' + esc(waits) : '') + (bare ? ' ' + esc(bare) : '') + '</div>';
    var parts = (ctx.graph && ctx.graph.parts) || {};
    rows.filter(function (r) { return r.kind === 'late'; }).forEach(function (r) {
      var rec = helperById(ctx, r.helper);
      var name = (r.path && r.path.name) || (rec && rec.name) || r.helper;
      var gone = [], seen = {};
      ((rec && rec.works) || []).forEach(function (w) {
        (w.choices || []).forEach(function (c) {
          if (parts[c.id] === 'dropped' && !seen[c.id]) { seen[c.id] = 1; gone.push(names[c.id] || c.title || c.id); }
        });
      });
      var owner = rec && U.ownerOf(rec) ? personName(U.ownerOf(rec)) : '';
      var lead = gone.length
        ? name + ' has not heard that ' + joinNames(gone) + (gone.length === 1 ? ' was' : ' were') + ' dropped.'
        : name + ' has not heard the last change.';
      var since = rec && rec.last_seen ? clockTime(rec.last_seen) : '';
      var rest = (since ? 'No step since ' + since + ': it has stopped' : 'It has stopped') +
        ', or is still on work it started before the change. It hears at its next step, and what it builds ' +
        'before then is marked “built before it heard”. If it has stopped, ' + (owner || 'its owner') + ' starts it again.';
      h += '<div class="pr-late"><span class="dot attn"></span><div class="s12 t2 pr-pre"><b>' + esc(lead) + '</b> ' +
        esc(rest) + '</div></div>';
      var said = watched && watched.sort && watched.sort.opening && typeof watched.sort.opening[r.helper] === 'string' ? watched.sort.opening[r.helper] : '';
      h += '<div class="acts pr-acts">' + (said ? U.copyButtonHtml(said, 'Copy a message for ' + (owner || 'its owner')) : '') +
        '<span class="btn sm ghost" data-go="#/helpers/' + enc(r.helper) + '">Open ' + esc(name) + '</span></div>';
    });
    return h;
  }

  function changeLine(g) {      // "Dropped A, B and C. New: X. 4 kept." from a version's graph parts
    var parts = g.parts || {}, names = {};
    (g.items || []).forEach(function (it) { if (it.kind === 'Choice') names[it.id] = it.name; });
    function by(status) {
      return Object.keys(parts).filter(function (id) { return parts[id] === status; })
        .map(function (id) { return names[id] || id; }).sort();
    }
    var dropped = by('dropped'), added = by('new'), kept = by('kept').length;
    var t = '';
    if (dropped.length) t += 'Dropped ' + joinNames(dropped) + '. ';
    if (added.length) t += 'New: ' + joinNames(added) + '. ';
    return t + kept + ' kept.';
  }

  function howItGotHere(ctx, ver) {
    var list = ctx.versions.filter(function (v) { return sameIdea(v, ver); });
    var h = '<div class="hd" style="margin-top:20px">' + esc(HEAD_HOW) + '<span class="n">' + list.length + '</span></div>';
    list.forEach(function (v) {
      var g = v.id === ver.id ? ctx.graph : (watched && watched.older[v.id] ? watched.older[v.id].last() : null);
      var tag = U.versionNumber(ctx.versions, v.id);
      var signer = v.signer ? personName(v.signer) : '';
      h += '<div class="och"><div class="cmeta">' + (signer ? avatar(U.first(signer)) : '') + '<span>' +
        (signer ? '<b style="color:var(--text2)">' + esc(signer) + '</b> made this' : 'Confirmed') +
        (v.at ? ' at ' + clockTime(v.at) : '') + '</span>' + (tag != null ? '<span class="tag">v' + tag + '</span>' : '') + '</div>';
      h += '<div class="s">' + esc(v.sentence) + '</div>';
      if (g) {
        var line;
        if (replacesOther(v)) line = changeLine(g);
        else {
          var n = Object.keys(g.parts || {}).filter(function (id) { return g.parts[id] === 'new' || g.parts[id] === 'kept'; }).length;
          line = 'The first version: ' + plural(n, 'part', 'parts') + '.';
        }
        h += '<div class="note">' + esc(line) + '</div>';
      }
      if (v.reason) {
        h += '<div class="note"><span class="t2">' + esc(signer ? signer + ': ' : '') + '“' + esc(v.reason) + '”</span></div>';
      }
      h += '<div class="s12"><span class="lk" data-go="#/change/' + enc(v.id) + '">Open this change</span></div></div>';
    });
    return h;
  }

  // ---- the event at the top: one quiet line, the time left and how many scoring lines are answered ----
  function timeLeft(clock) {   // "13 days left" from the server's seconds, "" when there is no deadline it can read
    var sec = clock && clock.seconds_left;
    if (typeof sec !== 'number') return '';
    if (sec < 0) return 'The deadline has passed.';
    var h = sec / 3600;
    if (h >= 48) return plural(Math.floor(h / 24), 'day', 'days') + ' left.';
    if (h >= 1) return plural(Math.floor(h), 'hour', 'hours') + ' left.';
    return plural(Math.max(1, Math.floor(sec / 60)), 'minute', 'minutes') + ' left.';
  }

  function eventHtml() {   // one quiet line above the statement; the event's full detail is on the Event screen
    var st = watched && watched.event;
    if (!st || (!st.json && !st.failed)) return '';   // nothing before the first answer
    if (st.failed) return '<div class="pr-ev pr-evq s12 t3">The event could not be read just now.</div>';
    var j = st.json;
    if (!j.event) return '<div class="pr-ev s12 t3">No event yet. <span class="lk" data-go="#/event">Set the event</span></div>';
    var lines = j.lines || [], done = lines.filter(function (l) { return (l.answered_by || []).length; }).length;
    var parts = [timeLeft(j.clock)];
    if (lines.length) parts.push(done + ' of ' + plural(lines.length, 'scoring line', 'scoring lines') + ' answered.');
    return '<div class="pr-ev s12 t3">' + parts.filter(Boolean).map(esc).join(' ') + ' <span class="lk" data-go="#/event">See the event.</span></div>';
  }

  // With a version shown, the event is one block at the top of the right column: its name, the server's own deadline
  // line and how many scoring lines are answered. The five lines themselves are on the Event screen.
  function eventBlock() {
    var st = watched && watched.event;
    if (!st || (!st.json && !st.failed)) return '';
    if (st.failed) return '<div class="pr-ev pr-evb"><div class="s12 t3">The event could not be read just now.</div></div>';
    var j = st.json;
    if (!j.event) return '<div class="pr-ev pr-evb"><div class="s12 t3">No event yet. <span class="lk" data-go="#/event">Set the event</span></div></div>';
    var lines = j.lines || [], done = lines.filter(function (l) { return (l.answered_by || []).length; }).length;
    var line = j.clock && j.clock.line ? String(j.clock.line).replace(/ \(\d{4}-\d\d-\d\dT[^)]*\)/, '') : timeLeft(j.clock);
    var sum = !lines.length ? '' : done === 0 ? plural(lines.length, 'scoring line', 'scoring lines') + ', nothing answers ' + (lines.length === 1 ? 'it' : 'them') + ' yet.'
      : done + ' of ' + plural(lines.length, 'scoring line', 'scoring lines') + ' answered.';
    return '<div class="pr-ev pr-evb"><div class="pr-evt">' + esc(j.event.name || 'The event') + '</div>' +
      (line ? '<div class="pr-evd">' + esc(line) + '</div>' : '') +
      '<div class="s12 t2">' + (sum ? esc(sum) + ' ' : '') + '<span class="lk" data-go="#/event">See the event</span></div></div>';
  }

  function pollEvent(w, idea) {   // asked for one idea; a poll for an idea no longer shown stops itself
    if (watched !== w || w.eventIdea !== idea) return;   // a copy with two ideas refuses a question that names none
    App.get('/api/event' + (idea ? '?idea=' + enc(idea) : '')).then(function (json) { w.event = { json: json, failed: false }; },
      function () { w.event = { json: null, failed: true }; }).then(function () {
      if (watched !== w || w.eventIdea !== idea) return;
      App.redraw();
      w.eventTimer = setTimeout(function () { pollEvent(w, idea); }, EVENT_EVERY_MS);
    });
  }


  // ---- the AI decided feed (docs/decided.md, docs/app-screens.md), only while the `decided` switch is on ----
  var lastDecided = null;    // the newest /api/decided answer, kept while the person is on another screen
  var lookedMemory = null;   // the time the person last left this screen, when the browser keeps nothing
  function readLooked() {
    try { var v = window.localStorage && window.localStorage.getItem(LOOKED_KEY); if (v) return v; } catch (e) { /* no storage */ }
    return lookedMemory;
  }
  function writeLooked(iso) {
    lookedMemory = iso;
    try { if (window.localStorage) window.localStorage.setItem(LOOKED_KEY, iso); } catch (e) { /* no storage */ }
  }

  function decidedOn() { return App.switchOn('decided'); }

  // A helper's name for the feed: its own name, or from the helpers list when the record's name is a bare id
  // ("helper 450acfb1"); with no name to show, the program, else "an AI helper".
  function bareName(n) { return !n || /^(helper|project|agent)[ -][0-9a-f]{6,}$/i.test(String(n).trim()) || /^agent-/.test(String(n).trim()); }
  function helperWords(ctx, h) {
    if (!h) return 'an ' + AIH(1);
    var rec = h.agent && ctx ? helperById(ctx, h.agent) : null;
    if (h.name && !bareName(h.name)) return h.name;
    if (rec && rec.name && !bareName(rec.name)) return rec.name;
    var prog = U.programName(h.program || (rec && rec.tool) || '');
    return prog || 'an ' + AIH(1);
  }

  function decidedLine(ctx, d, ov) {
    var left = d.type === 'left out';
    var what = d.chose + '.';
    var why = d.why ? ' Why: ' + d.why + '.' : '';
    var over = d.over ? (left ? ' Asked for: ' : ' Over: ') + d.over + '.' : '';
    var meta = [helperWords(ctx, d.helper)];
    if (d.task && d.task.title) meta.push(d.task.title);
    if (d.at && clockTime(d.at)) meta.push(clockTime(d.at));
    return '<div class="pr-dl' + (left ? ' pr-dleft' : '') + '"><div class="pr-dt">' +
      (left ? '<span class="tag">Left out</span> ' : '') + esc((left ? what : 'Chose ' + what) + why + over) + '</div>' +
      '<div class="s12 t3 pr-dm">' + esc(meta.join(' · ')) + '</div>' + ov.box(d.id, d.overturned) + '</div>';
  }

  function decidedHtml(ctx) {
    if (!decidedOn() || !watched || !watched.ov) return '';
    var j = watched.decided;
    if (!j || typeof j !== 'object') return '';   // not asked yet, or not readable just now: nothing, quietly
    var list = j.decided || [], quiet = j.no_choices_logged || [];
    var base = watched.looked == null ? null : ms(watched.looked), fresh = 0;
    list.forEach(function (d) { var t = ms(d.at); if (base == null || (t != null && t > base)) fresh++; });
    var h = '<div class="pr-dec"><div class="pr-dech">AI decided, ' + fresh + ' since you last looked</div>';
    if (!list.length) h += '<div class="s12 t3 pr-dnone">No choices have been logged yet.</div>';
    list.forEach(function (d) { h += decidedLine(ctx, d, watched.ov); });
    if (quiet.length) {
      h += '<div class="pr-dq"><div class="pr-dqh s12 t2">Work with no choice logged</div>';
      quiet.forEach(function (w) {
        h += '<div class="pr-dqr s12 t3"><span class="pr-dqp">' + esc(w.title || w.work) + '</span><span class="pr-dqh2">' +
          esc(helperWords(ctx, w.helper)) + '</span><span class="pr-dqf">' + (w.files != null ? esc(plural(w.files, 'file', 'files')) : '') +
          '</span><span class="pr-dqt">' + (w.at && clockTime(w.at) ? esc(clockTime(w.at)) : '') + '</span></div>';
      });
      h += '</div>';
    }
    return h + '</div>';
  }

  function onClick(e) {
    if (watched && watched.demoWatch) onScrollLink(e);
    if (watched && watched.ov) watched.ov.click(e);
  }
  function onInput(e) { if (watched && watched.ov) watched.ov.input(e); }
  var listeners = null;
  // The Talk dock changes the column's width with no redraw and no window resize: the descriptions refit when it changes.
  var sizer = null, sized = null;
  function watchWidth(el) {
    if (sized === el || typeof window.ResizeObserver !== 'function') return;
    if (sizer) sizer.disconnect();
    sized = el;
    sizer = new window.ResizeObserver(function () { fitDescs(el); });
    sizer.observe(el);
  }
  function onResize() { var scr = document.querySelector && document.querySelector('.scr'); if (watched && scr) fitDescs(scr); }

  function keepDecided() {   // started and stopped by the switch
    if (!watched) return;
    if (decidedOn() && !watched.decidedWatch) {
      var w = watched;
      w.looked = readLooked();
      w.ov = App.overturns({ redraw: App.redraw, refresh: function () { if (watched === w) pollDecided(w); } });
      w.decidedWatch = App.watch('/api/decided', DECIDED_EVERY_MS, function (json) { lastDecided = json; if (watched === w) w.decided = json; });
      w.decided = w.decidedWatch.last() || lastDecided;   // coming back from another screen, the last answer shows at once
    } else if (!decidedOn() && watched.decidedWatch) {
      watched.decidedWatch.stop();
      watched.decidedWatch = null; watched.decided = null; watched.ov = null;
    }
  }
  function pollDecided(w) {   // one more read at once, after an Overturn
    App.get('/api/decided').then(function (json) { if (watched === w) { w.decided = json; App.redraw(); } }, function () {});
  }

  // ---- the empty state ----
  function emptyHtml() {
    return '<div class="pr-empty"><div class="emptyst"><span class="ic">' + ico('<path d="M2.5 4.5h8l-2-2M11.5 9.5h-8l2 2"/>') +
      '</span><b style="color:var(--text)">No changes yet</b>' +
      '<span class="s12">Say a change once. Every ' + AIH(1) + ' hears it at its next step.</span>' +
      '<div class="acts" style="gap:8px"><span class="lk" data-go="' + App.changeHref('') + '">Write a change yourself</span></div></div></div>';   // stand-in words (picks page)
  }

  // ---- watches: the current version's sorting, and each older version's graph once ----
  function keepEvent(ctx) {   // the event is asked for the idea of the version shown, once versions are known
    var last = watched.loadWatch && watched.loadWatch.last();
    if (!ctx.ver && !(last && !(last.changes || []).length)) return;   // wait for the version, unless there truly is none
    var idea = (ctx.ver && ctx.ver.idea_id) || '';
    if (watched.eventIdea === idea) return;
    watched.eventIdea = idea;
    pollEvent(watched, idea);
  }

  function keepQuestions(ctx) {   // started and stopped by the switch, asked for the idea of the version shown
    if (!watched) return;
    if (!questionsOn()) {
      if (watched.qWatch) { watched.qWatch.stop(); watched.qWatch = null; watched.q = null; watched.qIdea = null; }
      return;
    }
    var idea = (ctx.ver && ctx.ver.idea_id) || '';
    if (!ctx.ver || (watched.qWatch && watched.qIdea === idea)) return;
    if (watched.qWatch) watched.qWatch.stop();
    var w = watched;
    w.qIdea = idea; w.q = null;
    w.qWatch = App.watch('/api/questions' + (idea ? '?idea=' + enc(idea) : ''), QUESTIONS_EVERY_MS, function (json) {
      if (watched === w && w.qIdea === idea) w.q = json;
    });
  }

  function keepDemo(ctx) {   // started and stopped by the `product_lead` switch, asked for the idea of the version shown
    if (!watched) return;
    if (!leadOn()) {
      if (watched.demoWatch) { watched.demoWatch.stop(); watched.demoWatch = null; watched.demo = null; watched.demoIdea = null; }
      return;
    }
    var idea = (ctx.ver && ctx.ver.idea_id) || '';
    if (!ctx.ver || (watched.demoWatch && watched.demoIdea === idea)) return;
    if (watched.demoWatch) watched.demoWatch.stop();
    var w = watched;
    w.demoIdea = idea; w.demo = null;
    w.demoWatch = App.watch('/api/demo' + (idea ? '?idea=' + enc(idea) : ''), DEMO_EVERY_MS, function (json) {
      if (watched === w && w.demoIdea === idea) w.demo = json;
    });
  }

  function keepWatches(ctx) {
    if (!watched) return;
    keepEvent(ctx);
    keepDecided();
    keepQuestions(ctx);
    keepDemo(ctx);
    var ver = ctx.ver;
    if (!ver) return;
    if (watched.sortId !== ver.id) {
      if (watched.sortWatch) watched.sortWatch.stop();
      watched.sortId = ver.id;
      watched.sort = null;
      watched.sortWatch = App.watch('/api/changes/' + enc(ver.id), SORT_EVERY_MS, function (json) {
        if (watched && watched.sortId === ver.id) watched.sort = json;
      });
    }
    ctx.versions.forEach(function (v) {
      if (v.id === ver.id || !sameIdea(v, ver) || watched.older[v.id]) return;
      watched.older[v.id] = App.watch('/api/graph?version=' + enc(v.id), OLDER_EVERY_MS);
    });
  }

  // What the parts lists and the lead layout both read: the current version's parts, who builds each, the notes.
  function partsModel(ctx, ver) {
    var graph = ctx.graph, parts = graph.parts || {}, after = replacesOther(ver);
    var parentOf = {};
    (graph.links || []).forEach(function (l) {
      if (l.link === 'PART_OF' && parts[l.from] && parts[l.to]) parentOf[l.from] = l.to;
    });
    var notes = {}, reasons = {};
    (ver.part_notes || []).forEach(function (n) { notes[n.part] = n.text; });
    (ver.drop_reasons || []).forEach(function (n) { reasons[n.part] = n.reason; });
    var o = {
      parts: parts, parentOf: parentOf, serving: servingOf(ctx), names: partNames(graph, ver), notes: notes,
      reasons: reasons, rows: rowMap(ctx), sort: watched && watched.sort, after: after, dropped: false
    };
    o.openUnder = openUnderOf(questionList());
    return o;
  }

  // ---- the layout that leads with the scoring lines, only while the `product_lead` switch is on ----
  function leadOn() { return App.switchOn('product_lead'); }

  function leadStatement(ver, tag) {   // the idea's name, what it is, "<Person> made this at HH:MM" with the tag and the link down the page
    var signer = ver.signer ? personName(ver.signer) : '';
    var made = (signer ? signer + ' made this' : 'Confirmed') + (ver.at ? ' at ' + clockTime(ver.at) : '');
    var to = '#/change/' + enc(ver.id);
    var h = '<div class="ov-name pl-name">' + esc(ver.idea || '') + '</div>';
    if (ver.product != null && ver.product !== '') h += '<div class="ov-st">' + esc(ver.product) + '</div>';
    h += '<div class="pl-ver s12 t3"><span>' + esc(made) + '</span>' +
      (tag ? '<span class="tag pr-tag" data-go="' + esc(to) + '">' + esc(tag) + '</span>' : '') +
      '<span class="lk" data-pl-scroll="pl-how">' + esc(LINK_HOW) + '</span></div>';
    return h;
  }

  function hasBuilder(model, id) { return helperLines(model.serving, id).length > 0 || anyoneUnder(model, id) || !!handedTo(id); }

  // How many scoring lines have a part answering them that no one is building (the rule "No one is building this yet" uses).
  function waitingLines(lines, model) {
    return lines.filter(function (l) {
      return (l.answered_by || []).some(function (a) { return !hasBuilder(model, a.id); });
    }).length;
  }

  function countLine(lines, model) {   // "4 of 5 scoring lines wait on a part no one is building."; '' when none wait
    if (!model || !lines.length) return '';
    var n = waitingLines(lines, model);
    if (!n) return '';
    return n + ' of ' + plural(lines.length, 'scoring line', 'scoring lines') + (n === 1 ? ' waits' : ' wait') +
      ' on a part no one is building.';
  }

  // The hours-left block: the number and its unit from the server's span, the deadline's own words, the count, the way to the event.
  function clockBlock(lines, model) {
    var st = watched && watched.event;
    if (!st || (!st.json && !st.failed)) return '';   // nothing before the first answer
    if (st.failed) return '<div class="pl-ev s12 t3">The event could not be read just now.</div>';
    var j = st.json;
    if (!j.event) return '<div class="pl-ev s12 t3">No event yet. <span class="lk" data-go="#/event">Set the event</span></div>';
    var c = j.clock || {}, span = typeof c.span === 'string' ? c.span : '', count, m;
    if (span && c.passed) count = '<span class="pl-words pl-past">passed ' + esc(span) + ' ago.</span>';
    else if (span && (m = /^(\d+(?:\.\d+)?) (.+)$/.exec(span))) {
      count = '<span class="pl-num">' + esc(m[1]) + '</span><span class="pl-unit">' + esc(m[2]) + ' left.</span>';
    } else if (span) count = '<span class="pl-words">' + esc(span) + ' left.</span>';
    else {
      var said = c.line ? String(c.line).replace(/ \(\d{4}-\d\d-\d\dT[^)]*\)/, '') : timeLeft(c);
      count = said ? '<span class="pl-words pl-none">' + esc(said) + '</span>' : '';
    }
    var h = count ? '<div class="pl-count">' + count + '</div>' : '';
    if (c.words) h += '<div class="pl-dead">Deadline ' + esc(c.words) + '</div>';
    var n = countLine(lines, model);
    return h + '<div class="pl-sum s12 t2">' + (n ? esc(n) + ' ' : '') + '<span class="lk" data-go="#/event">See the event</span></div>';
  }

  function scoringHtml(lines) {   // one row per line in the event's order: its points, its name, which parts answer it
    if (!lines.length) return '';
    var total = 0;
    lines.forEach(function (l) { total += Number(l.points) || 0; });
    var h = '<div class="pl-sh">Scoring lines<span class="t3">out of ' + esc(plural(total, 'point', 'points')) + '</span></div>';
    lines.forEach(function (l) {
      var names = (l.answered_by || []).map(function (a) { return a.title || a.id; });
      var ans = names.length ? joinNames(names) + (names.length === 1 ? ' answers it.' : ' answer it.') : 'Nothing in the plan answers it yet.'; // stand-in words (picks page)
      h += '<div class="pl-line"><div class="pl-pts">' + esc(l.points) + '<span class="pl-unit">pts</span></div><div class="pl-lb"><div class="pl-ln">' + esc(l.name) +
        '</div><div class="s12 t2">' + esc(ans) + '</div></div></div>';
    });
    return h;
  }

  function builtBy(o, id) {   // "<helper> on <laptop>", several joined with ", "; "No one is building this yet" by the built rule; '' otherwise
    var lines = helperLines(o.serving, id);
    if (lines.length) {
      return lines.map(function (l) { return l.helper.name + (l.helper.laptop ? ' on ' + l.helper.laptop : ''); }).join(', ');
    }
    return anyoneUnder(o, id) ? '' : 'No one is building this yet';
  }

  function inNowHtml(ctx, o) {
    if (!o) return '<div class="pl-sh">In it now</div>';
    var ids = Object.keys(o.parts).filter(function (id) { return o.parts[id] !== 'dropped'; });
    var h = '<div class="pl-sh">In it now<span class="t3">' + ids.length + '</span></div>';
    orderParts(ids, o.parts, o.parentOf, o.serving, o.names).forEach(function (p) {
      var sel = ctx.params[0] === p.id, who = builtBy(o, p.id);
      h += '<div class="pl-p' + (sel ? ' sel' : '') + '" data-go="' + esc(sel ? '#/product' : '#/product/' + enc(p.id)) + '"' +
        (p.depth ? ' style="padding-left:' + (16 * p.depth) + 'px"' : '') + '><div class="pl-pn">' + esc(o.names[p.id] || p.id) +
        openMark(o.openUnder, p.id) + '</div>' + (who ? '<div class="pl-who s12 t2">' + esc(who) + '</div>' : '') + '</div>';
    });
    return h;
  }

  function demoSteps() {
    var j = watched && watched.demoWatch && watched.demo;
    var steps = j && j.demo && Array.isArray(j.demo.steps) ? j.demo.steps.slice() : null;
    return steps && steps.sort(function (a, b) { return (a.number || 0) - (b.number || 0); });
  }

  function demoHtml(items) {
    var steps = demoSteps(), none = !!(watched && watched.demoWatch && watched.demo) && !(steps && steps.length);   // read, and nothing in it
    var h = '<div class="pl-sh">Demo' + (steps && steps.length ? '<span class="t3">' + esc(plural(steps.length, 'step', 'steps')) + '</span>' : '') +
      '<span class="lk s12 pl-shr" data-go="#/demo">Open the demo</span></div>';
    if (none) h += '<div class="pl-nod s12 t2">No demo steps yet</div>';
    (steps || []).forEach(function (st) {
      h += '<div class="pl-ds"><span class="pl-dn">' + esc(st.number) + '</span><span class="pl-dt">' + esc(st.text) + '</span>' +
        '<span class="pl-dst s12 t2"><span class="dot' + (st.state === 'worked' ? ' go' : '') + '"></span>' + esc(App.demoStateLabel ? App.demoStateLabel(st.state) : st.state) + '</span></div>';
    });
    if (items && items.length) {
      var shown = items.filter(function (i) { return (i.shown_by || []).length; }).length;
      h += '<div class="pl-req s12 t2">Required submission items: ' + shown + ' of ' + items.length + ' shown. ' +
        '<span class="lk" data-go="#/event">See the event</span></div>';
    }
    return h;
  }

  // One column that scrolls: the head with the hours left, the scoring lines, In it now beside Demo, then what moved off the top.
  function leadHtml(ctx, ver, tag) {
    var model = ctx.graph ? partsModel(ctx, ver) : null;
    var st = watched && watched.event, ej = st && st.json && st.json.event ? st.json : null;
    var lines = ej ? (ej.lines || []) : [];
    var h = '<div class="ov pl-ov"><div class="ov-col pl-col"><div class="pl-head"><div class="pl-id">' +
      leadStatement(ver, tag != null ? 'v' + tag : '') + '</div><div class="pl-clock">' + clockBlock(lines, model) + '</div></div>';
    h += scoringHtml(lines);
    h += '<div class="pl-two"><div class="pl-c">' + inNowHtml(ctx, model) + '</div><div class="pl-c">' + demoHtml(ej ? ej.items : null) + '</div></div>';
    h += '<div class="pl-below"><div class="pr-lists pl-lists">' + (model ? questionsHtml() : '') + decidedHtml(ctx) +
      (model ? listHtml(ctx, ver, Object.assign({}, model, { dropped: true })) : '') + '</div>';
    if (model) h += '<div class="pl-now">' + rightNow(ctx, ver, model.names) + '</div>';
    return h + '<div class="pl-how" id="pl-how">' + howItGotHere(ctx, ver) + '</div></div></div></div>';
  }

  function onScrollLink(e) {   // the link to the history scrolls down the page; the hash is the router's, so it is not used
    var t = e.target && e.target.closest ? e.target.closest('[data-pl-scroll]') : null;
    var n = t && document.getElementById(t.getAttribute('data-pl-scroll'));
    if (n && n.scrollIntoView) n.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  function html(ctx) {
    var ver = ctx.ver;
    if (!ver) {
      var loaded = ctx.versions.length > 0 || (watched && watched.loadWatch && watched.loadWatch.last());
      return loaded ? '<div class="pr-noev">' + eventHtml() + decidedHtml(ctx) + emptyHtml() + '</div>' : '';
    }
    var tag = U.versionNumber(ctx.versions, ver.id);
    if (leadOn()) return leadHtml(ctx, ver, tag);
    var left = '<div class="ov-top"><div class="ov-tl pr-tl">' + statementHtml(ctx, ver, tag != null ? 'v' + tag : '') + '</div></div>' + decidedHtml(ctx);
    var right = '';
    if (ctx.graph) {
      var o = partsModel(ctx, ver);
      left += '<div class="pr-lists" data-go="#/product">' + listHtml(ctx, ver, o) + questionsHtml() +
        listHtml(ctx, ver, Object.assign({}, o, { dropped: true })) + '</div>';
      right = rightNow(ctx, ver, o.names);
    }
    right = eventBlock() + right + howItGotHere(ctx, ver);
    return '<div class="ov pr-ov"><div class="ov-col pr-col">' + left + '</div></div><aside class="ovp pr-side">' + right + '</aside>';
  }

  App.screen('product', {
    built: true, nav: 'product',
    topbar: function () { return '<div class="crumb"><span>Product</span></div><span class="grow"></span>' + U.topRight('Search'); },
    mount: function () {
      watched = { older: {}, sortId: null, sort: null, sortWatch: null, event: null, eventTimer: null, eventIdea: null };
      watched.loadWatch = App.watch('/api/changes', 5000);   // tells "no version yet" from "not loaded yet"
      listeners = [['click', onClick], ['input', onInput]];
      if (typeof window.addEventListener === 'function') window.addEventListener('resize', onResize);
      listeners.forEach(function (l) { document.addEventListener(l[0], l[1]); });
    },
    draw: function (el, ctx) {
      keepWatches(ctx);
      // the product drawn (docs/product-drawing.md): with its switch on, App.productDrawn.draw draws the split; false means it did not
      if (App.switchOn && App.switchOn('product_drawn') && App.productDrawn && App.productDrawn.draw && App.productDrawn.draw(el, ctx) !== false) return;
      var h = html(ctx);
      if (el._html === h) return;
      // Whatever scrolls is kept where it was: the inner lists, and the screen itself (with Talk's dock open the lists
      // stack and the screen element is the scroller). Put back at once and again after the next layout, for an engine
      // that clamps the position while the HTML is replaced.
      var kept = SCROLLERS.map(function (sel) { var n = el.querySelector(sel); return n ? n.scrollTop : 0; });
      var keptSelf = el.scrollTop;
      function putBack() {
        if (keptSelf && el.scrollTop !== keptSelf) el.scrollTop = keptSelf;
        SCROLLERS.forEach(function (sel, i) {
          var n = el.querySelector(sel);
          if (n && kept[i] && n.scrollTop !== kept[i]) n.scrollTop = kept[i];
        });
      }
      App.keepJudgeFocus(el, function () { U.setHtml(el, h); });
      fitDescs(el);
      watchWidth(el);
      putBack();
      if (typeof window.requestAnimationFrame === 'function') window.requestAnimationFrame(function () { if (watched) putBack(); });
    },
    unmount: function () {
      (listeners || []).forEach(function (l) { document.removeEventListener(l[0], l[1]); });
      if (typeof window.removeEventListener === 'function') window.removeEventListener('resize', onResize);
      listeners = null;
      if (sizer) sizer.disconnect();
      sizer = null; sized = null;
      if (watched) {
        if (watched.decidedWatch) { watched.decidedWatch.stop(); writeLooked(new Date().toISOString()); }
        if (watched.qWatch) watched.qWatch.stop();
        if (watched.demoWatch) watched.demoWatch.stop();
        if (watched.sortWatch) watched.sortWatch.stop();
        if (watched.loadWatch) watched.loadWatch.stop();
        if (watched.eventTimer) clearTimeout(watched.eventTimer);
        Object.keys(watched.older).forEach(function (k) { watched.older[k].stop(); });
      }
      watched = null;
    }
  });
})();
