// The change screen: the page for one change, #/change/<version id> (docs/app-screens.md). It reads
// /api/changes/<id> (each helper's answer, the laptops that have the change), the version list the
// frame holds, /api/graph?version=<id> (the version's parts) and the frame's helpers and session clock.
// Every word is a fixed word of the design or a value read from the page server; a slot the data does
// not fill is left out.
(function () {
  'use strict';
  var U = App.util, esc = U.esc;
  var QUESTIONS_EVERY_MS = 5000;   // GET /api/questions, only while the `questions` switch is on
  var LATE_AFTER_S = 30;      // a helper not heard this many seconds after the signing is late
  var EVERY_MS = 2000;
  var CHEVRON_RIGHT = '<path d="M5.5 4.5L8 7l-2.5 2.5"/>';
  var KIND_OF = { 'stop': ['stop', 'Stopped'], 'warning': ['warned', 'Warned'], 'carry on': ['go', 'Carried on'] };

  var ov = null;              // the Overturn box of a said-back line (App.overturns), made on mount
  var st = null;              // { id, answer, graph, missing } for the version shown

  function T7() { return !!(App.switchOn && App.switchOn('tabs_seven')); }   // with the switch on, AI helpers are called Agents
  function ms(iso) { var t = Date.parse(iso); return isNaN(t) ? null : t; }
  function byId(list, id) {
    for (var i = 0; i < (list || []).length; i++) if (list[i].id === id) return list[i];
    return null;
  }
  function natural(a, b) { return String(a).localeCompare(String(b), undefined, { numeric: true }); }
  function goto(id) { return '#/change/' + encodeURIComponent(id); }
  function tag(n) { return '<span class="tag">v' + n + '</span>'; }
  function linkTag(ctx, id) {
    var n = U.versionNumber(ctx.versions, id);
    return n == null ? '' : '<span class="tag" data-go="' + esc(goto(id)) + '">v' + n + '</span>';
  }
  function route(ctx) { return ctx.params && ctx.params[0] ? ctx.params[0] : null; }

  // Ask for the change once: a good answer starts the two watches; a 404 says the id is unknown and nothing
  // asks again (until the version list holds the id); any other failure starts them anyway (they retry).
  function ensure(ctx) {
    var id = route(ctx);
    if (st && st.id === id) {
      if (!st.missing || !byId(ctx.versions, id)) return;
    }
    if (st) st.watches.forEach(function (w) { w.stop(); });
    st = { id: id, answer: null, graph: null, missing: false, watches: [] };
    if (!id) return;
    var s = st, path = '/api/changes/' + encodeURIComponent(id);
    function start() {
      if (st !== s) return;
      s.watches.push(App.watch(path, EVERY_MS, function (json) { if (st === s) { s.answer = json; s.missing = false; } }));
      s.watches.push(App.watch('/api/graph?version=' + encodeURIComponent(id), EVERY_MS, function (json) { if (st === s) s.graph = json; }));
    }
    App.get(path).then(function (json) {
      if (st !== s) return;
      s.answer = json; start(); App.redraw();
    }, function (e) {
      if (st !== s) return;
      if (/answered 404/.test(String(e && e.message))) { s.missing = true; App.redraw(); } else start();
    });
  }

  // The questions this change asks, adds options to or picks (docs/questions.md), only while the `questions` switch is on:
  // one plain line each under the sentence, linking to the question. Read from GET /api/questions for the change's idea.
  function keepQuestions(ctx) {
    if (!st || !st.id) return;
    if (!App.switchOn('questions')) {
      if (st.qWatch) { st.qWatch.stop(); st.qWatch = null; st.q = null; st.qIdea = null; }
      return;
    }
    var ver = byId(ctx.versions, st.id);
    if (!ver || (st.qWatch && st.qIdea === (ver.idea_id || ''))) return;
    if (st.qWatch) st.qWatch.stop();
    var s = st, idea = ver.idea_id || '';
    s.qIdea = idea; s.q = null;
    s.qWatch = App.watch('/api/questions' + (idea ? '?idea=' + encodeURIComponent(idea) : ''), QUESTIONS_EVERY_MS, function (json) {
      if (st === s && s.qIdea === idea) s.q = json;
    });
    s.watches.push(s.qWatch);
  }
  function quoted(t) { return '\u2018' + t + '\u2019'; }
  function questionLines(versionId) {
    var list = App.switchOn('questions') && st && st.qWatch && st.q && Array.isArray(st.q.questions) ? st.q.questions : [];
    var out = '';
    function line(q, text) {
      return '<div class="ch-ql s12 t2" data-go="#/question/' + esc(encodeURIComponent(q.id)) + '"><span class="lk">' + esc(text) + '</span></div>';
    }
    list.forEach(function (q) {
      var opts = q.options || [];
      if (q.asked_in === versionId) out += line(q, 'Asked: ' + quoted(q.title) + ', ' + U.plural(opts.length, 'option', 'options'));
      var offered = opts.filter(function (o) { return o.offered_in === versionId; });
      if (offered.length && q.asked_in !== versionId) {
        out += line(q, 'Offered ' + offered.map(function (o) { return quoted(o.title); }).join(', ') + ' for ' + quoted(q.title));
      }
      var picks = Array.isArray(q.all_picks) && q.all_picks.length ? q.all_picks : (q.pick ? [q.pick] : []);
      picks.forEach(function (p) {
        if (p.version !== versionId) return;
        var how = p.rested === 'best call' ? '; best call'
          : p.rested === 'evidence'
            ? ((p.rested_on || []).length ? '; rested on: ' + p.rested_on.map(function (n) { return quoted(n.title); }).join(', ')
              : '; rested on notes this laptop does not hold')
            : '';
        out += line(q, 'Picked ' + quoted(p.option_title) + ' for ' + quoted(q.title) + how);
        var aside = opts.filter(function (o) { return o.id !== p.option; });
        if (aside.length) out += line(q, 'Set aside, kept: ' + aside.map(function (o) { return quoted(o.title); }).join(', '));
      });
    });
    return out ? '<div class="ch-qs">' + out + '</div>' : '';
  }

  // Reads the scroll position of the page's column and right panel; the function it returns puts them back.
  function keepScroll(el) {
    var sel = ['.ch-detail', '.ch-props'];
    var tops = sel.map(function (q) { var n = el.querySelector && el.querySelector(q); return n ? n.scrollTop : 0; });
    return function () {
      sel.forEach(function (q, i) {
        var n = el.querySelector && el.querySelector(q);
        if (n && tops[i]) n.scrollTop = tops[i];
      });
    };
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

  function summaryHtml(graph, answer, replacing, canOpen) {
    var parts = graph && graph.parts, ids = parts ? Object.keys(parts) : [];
    if (!ids.length) return '';
    var names = partNames(graph, answer);
    function list(kind) {
      return ids.filter(function (k) { return parts[k] === kind; }).map(function (k) { return names[k] || k; })
        .sort(natural);
    }
    var all = canOpen ? '<span class="lnk ch-allp" data-ch-tab="parts">All ' + ids.length + ' parts</span>' : '';
    if (!replacing) return all ? '<div class="sum">' + all + '</div>' : '';
    var dropped = list('dropped'), added = list('new'), kept = list('kept'), bits = [];
    if (dropped.length) bits.push('<span class="k red">Dropped</span>' + esc(dropped.join(', ')));
    if (added.length) bits.push('<span class="k acc">New</span>' + esc(added.join(', ')));
    bits.push('<span class="k">' + kept.length + ' kept</span>');
    return '<div class="sum">' + bits.join('<span class="gap"></span>') + all + '</div>';
  }

  // The Parts tab: each part of this version, under Dropped, New or Kept (what /api/graph?version= holds in `parts`).
  var PART_KINDS = [['dropped', 'Dropped'], ['new', 'New'], ['kept', 'Kept']];
  function partsHtml(graph, answer) {
    var parts = graph && graph.parts, ids = parts ? Object.keys(parts) : [], names = partNames(graph, answer), out = '';
    PART_KINDS.forEach(function (k) {
      var list = ids.filter(function (id) { return parts[id] === k[0]; }).map(function (id) { return names[id] || id; }).sort(natural);
      if (!list.length) return;
      out += '<div class="thd">' + k[1] + '<span class="n">' + list.length + '</span></div>';
      list.forEach(function (n) { out += '<div class="ch-part" title="' + esc(n) + '">' + esc(n) + '</div>'; });
    });
    return out;
  }

  function becameHtml(ver, before) {
    if (!ver.product) return '';
    return '<div class="pbec ch-became"><div class="hd">What ' + esc(ver.idea || 'it') + ' became</div>' +
      (before && before.product ? '<div class="was">' + esc(before.product) + '</div>' : '') +
      '<div class="now"><span>' + esc(ver.product) + '</span></div></div>';
  }

  function openHtml(h, rec, line) {   // line: what the helper hears at its next step (/api/changes/<id> `opening`)
    var owner = rec && U.ownerOf(rec) ? U.personName(U.ownerOf(rec)) : null;
    var seen = rec && rec.last_seen ? U.clockTime(rec.last_seen) : '';
    var who = owner || 'its owner';
    return '<div class="open"><span>' + (seen ? '<b>No step since ' + esc(seen) + '.</b> ' : '') +
      'It has either stopped or is in the middle of work it started before the change. It will hear at its next ' +
      'step, and anything it builds before then is marked “built before it heard”. Nothing for you to do: if it has ' +
      'stopped, ' + esc(who) + ' starts it again.</span>' +
      '<div class="acts">' + (line ? U.copyButtonHtml(line, 'Copy a message for ' + who) : '') +
      '<span class="btn sm" data-go="#/helpers/' + encodeURIComponent(h.id) + '">Open ' + esc(h.name) + '</span></div></div>';
  }

  function rowHtml(ctx, h, at, f, n) {   // f: the page's facts; n: the row's place among the not heard (for its ticking wait)
    var rec = byId(ctx.helpers && ctx.helpers.helpers, h.id), who = rec || h;
    var task = (h.works || []).map(function (w) { return w.title; }).join(', ');
    var name = '<span class="nm">' + U.avatar(U.helperLetter(who)) + '<span class="ch-nm" title="' + esc(h.name) + '">' +
      esc(h.name) + '</span>' + (U.isMine(who) ? '<span class="mine">yours</span>' : '') + '</span>';
    var taskCell = '<span class="ch-task">' + esc(task) + '</span>';
    if (!h.heard && U.noHooks(who.tool, who.listed_by)) {   // no hooks: it never hears, so no waiting and no "will hear"
      return '<div class="tr g5 unheard">' + name + taskCell + '<span>' + U.noHooksPill() + '</span>' +
        '<span class="secs"></span><span class="t3">' + U.ico(U.ICON.chevron) + '</span></div>' +
        '<div class="open"><span>' + esc(U.noHooksLine(who.tool, who.listed_by)) + '</span><div class="acts"><span class="btn sm" data-go="#/helpers/' +
        encodeURIComponent(h.id) + '">Open ' + esc(h.name) + '</span></div></div>';
    }
    if (!h.heard) {
      var pill = f.late ? U.pill('attn', 'Not heard yet') :
        '<span class="pill soon"><span class="dot hollow"></span>Not heard yet</span>';
      var wait = f.elapsed == null ? '' : 'waiting <span class="ch-tick" id="ch-wait-' + n + '"></span>';
      if (f.elapsed != null) f.ticks.push(['ch-wait-' + n, U.dur(f.elapsed)]);
      return '<div class="tr g5 unheard">' + name + taskCell + '<span>' + pill + '</span>' +
        '<span class="secs">' + wait + '</span><span class="t3">' + U.ico(U.ICON.chevron) + '</span></div>' +
        openHtml(h, rec, f.opening && typeof f.opening[h.id] === 'string' ? f.opening[h.id] : '');
    }
    var k = KIND_OF[h.answer], heardAt = ms(h.heard_at);
    // the helper's own line for this version, an untrusted text: only through esc
    var said = typeof h.said === 'string' && h.said ? 'Said back: \u201c' + h.said + '\u201d' : '';
    var after = heardAt != null && at != null ? U.dur(Math.max(0, (heardAt - at) / 1000)) : '';
    return '<div class="tr g5" data-go="#/helpers/' + encodeURIComponent(h.id) + '">' + name + taskCell + '<span>' +
      (k ? U.pill(k[0], k[1]) : '') + '</span><span class="secs">' + esc(after) + '</span><span class="t3">' +
      U.ico(CHEVRON_RIGHT) + '</span></div>' +
      (said ? '<div class="ch-sayline" title="' + esc(said) + '">' + esc(said) + '</div>' : '') +
      (said && ov && h.said_id && App.switchOn('decided') ? '<div class="ch-ov">' + ov.box(h.said_id, h.said_overturned) + '</div>' : '');
  }

  // The research notes the signed change cites (`based_on`) and, apart and smaller, the ones helpers linked to it
  // (`supported_by`). A missing or empty list leaves its section out.
  function researchLink(id) { return '#/research/' + encodeURIComponent(id); }
  function basedOnHtml(list) {
    if (!Array.isArray(list) || !list.length) return '';
    var h = '<div class="ch-based"><div class="hd">Based on<span class="n">' + list.length + '</span></div>';
    list.forEach(function (n) {
      var name = U.sourceName(n.address, n.sha256);
      var src = name || n.read ? '<div class="ch-nm2 t3">' + esc([name, n.read ? 'read on ' + n.read : ''].filter(Boolean).join(', ')) + '</div>' : '';
      h += '<div class="ch-notew"><div class="ch-note" data-go="' + esc(researchLink(n.id)) + '"><div class="ch-nt">' + esc(n.title) + '</div>' +
        (n.summary ? '<div class="ch-ns t2">' + esc(n.summary) + '</div>' : '') +
        (n.flags || []).map(function (f) {
          return '<div class="ch-nf"><span class="dot hollow attn"></span><span>' + esc(U.flagWords(f)) + '</span></div>';
        }).join('') + '</div>' + U.foldHtml('based-src:' + n.id, 'Source', src + U.proofHtml('based:' + n.id, U.noteProofRows(n))) + '</div>';
    });
    return h + '</div>';
  }
  var STANCE_WORD = { supports: 'supports', contradicts: 'contradicts', concerns: 'is about' };
  function addedName(a) { return a && typeof a === 'object' ? a.name : a; }
  function linkedHtml(list) {
    if (!Array.isArray(list) || !list.length) return '';
    var h = '<div class="ch-linked"><div class="hd">Linked by helpers<span class="n">' + list.length + '</span></div>';
    list.forEach(function (n) {
      h += '<div class="ch-lk" data-go="' + esc(researchLink(n.id)) + '"><span class="lk">' + esc(n.title) + '</span>' +
        (addedName(n.added_by) ? '<span class="t3">' + esc(addedName(n.added_by)) + '</span>' : '') +
        (STANCE_WORD[n.stance] ? '<span class="t3">' + STANCE_WORD[n.stance] + '</span>' : '') + '</div>';
    });
    return h + '</div>';
  }

  function tableHtml(ctx, helpers, at, f) {
    if (!helpers.length) return '';
    function sorted(list) { return list.slice().sort(function (a, b) { return natural(a.name, b.name); }); }
    var out = '<div class="th g5"><span>Name</span><span>Task</span><span>What it did</span><span>Heard</span><span></span></div>';
    function cannot(h) { var r = byId(ctx.helpers && ctx.helpers.helpers, h.id) || h; return !h.heard && U.noHooks(r.tool, r.listed_by); }
    [['Has not heard', sorted(helpers.filter(function (h) { return !h.heard && !cannot(h); }))],
     ['Cannot hear', sorted(helpers.filter(cannot))],
     ['Heard', sorted(helpers.filter(function (h) { return h.heard; }))]].forEach(function (g) {
      if (!g[1].length) return;
      out += '<div class="thd">' + g[0] + '<span class="n">' + g[1].length + '</span></div>';
      g[1].forEach(function (h, n) { out += rowHtml(ctx, h, at, f, n); });
    });
    return out;
  }

  function laptopsHtml(ctx, a, at, notHeard) {
    var out = '<div class="hd">Laptops that have it<span class="n"></span></div>';
    (a.laptops || []).forEach(function (l) {
      var v;
      if (l.signed_here) v = 'made here';
      else {
        var t = ms(l.has_it_at);
        v = t != null && at != null ? '<span class="secs">' + esc(U.dur((t - at) / 1000)) + '</span>' : '';
      }
      var n = notHeard.filter(function (h) {
        var rec = byId(ctx.helpers && ctx.helpers.helpers, h.id);
        return rec && rec.laptop === l.copy;
      }).length;
      if (n) v += '<span class="attn s12">' + esc(U.plural(n, 'helper', 'helpers')) + ' not heard</span>';
      out += '<div class="pr"><span class="k" title="' + esc(l.copy) + '">' + esc(l.copy) + '</span><span class="v">' + v + '</span></div>';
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
        '<div class="ch-was">' + esc(before.sentence) + (before.at ? ' Confirmed at ' + esc(U.clockTime(before.at)) + '.' : '') + '</div>';
    }
    var after = (ctx.versions || []).filter(function (v) { return (v.replaces || []).indexOf(ver.id) >= 0; })[0];
    out += '<div class="pr"><span class="k">Replaced by</span>' + (after ?
      '<span class="v">' + linkTag(ctx, after.id) + (after.signer ? '<span class="t2">by ' + esc(U.personName(after.signer)) + '</span>' : '') + '</span>' :
      '<span class="v t3">Nothing yet</span>') + '</div>';
    return out + '<span class="grow"></span><span class="btn sm ghost ch-graph" data-go="#/graph">See it in the Graph</span></aside>';
  }

  function pageHtml(ctx) {
    var a = st.answer, ver = byId(ctx.versions, st.id);
    if (!a || !ver) return { html: '', ticks: [] };
    var at = ms(ver.at), now = ctx.now;
    var elapsed = now != null && at != null ? Math.max(0, (now - at) / 1000) : null;
    var replaced = a.current === false;
    var helpers = replaced ? [] : (a.helpers || []);
    var notHeard = helpers.filter(function (h) { return !h.heard; });
    var lateAfter = ctx.work && ctx.work.lateAfterS != null ? ctx.work.lateAfterS : LATE_AFTER_S;
    var waiting = notHeard.filter(function (h) { var r = byId(ctx.helpers && ctx.helpers.helpers, h.id); return !U.noHooks((r || h).tool, (r || h).listed_by); });
    var late = waiting.length > 0 && elapsed != null && elapsed >= lateAfter;
    var n = U.versionNumber(ctx.versions, ver.id);
    var rid = (ver.replaces || [])[0], before = rid ? byId(ctx.versions, rid) : null;
    var signer = ver.signer ? U.personName(ver.signer) : '';
    // what changes every second is in its own small element (an id), filled in place after the page is set
    var f = { late: late, elapsed: elapsed, ticks: [], opening: a.opening };
    if (elapsed != null) f.ticks.push(['ch-ago', U.dur(elapsed)]);

    var h = '<section class="detail one ch-detail"><div class="onec">';
    h += '<div class="d-head">' + (n == null ? '' : tag(n)) +
      (late ? '<span class="pill attn"><span class="dot hollow attn"></span><span>' + waiting.length + ' not heard for <span class="ch-tick" id="ch-late"></span></span></span>' : '') +
      '<span class="grow"></span></div>';
    h += '<h1 class="d-title">' + esc(ver.sentence) + '</h1>';
    h += questionLines(ver.id);
    h += '<div class="d-meta">' + (signer ? U.avatar(U.first(signer)) : '') + '<span>' +
      (signer ? '<b class="ch-who">' + esc(signer) + '</b> made' : 'Confirmed') + ' this' +
      (at != null ? ' at ' + esc(U.clockTime(ver.at)) : '') + (elapsed != null ? ', <span class="ch-tick" id="ch-ago"></span> ago' : '') +
      (before && linkTag(ctx, before.id) ? ', replacing' : '') + '</span>' + (before ? linkTag(ctx, before.id) : '') + '</div>';
    if (ver.reason) h += '<div class="ch-said">' + (signer ? esc(signer) + ': ' : '') + '“' + esc(ver.reason) + '”</div>';
    h += App.talkRecord ? App.talkRecord(ver.id) : '';   // "From Talk": the turn whose words led to this change (talk-record.js, switch talk)
    var nParts = st.graph && st.graph.parts ? Object.keys(st.graph.parts).length : 0;
    if (st.tab === 'parts' && (replaced || !nParts)) st.tab = null;
    h += summaryHtml(st.graph, a, !!before, !replaced);
    h += becameHtml(ver, before);
    h += basedOnHtml(a.based_on);
    if (!replaced) {
      var onParts = st.tab === 'parts';
      h += '<div class="tabs" id="ch-tabs"><span class="tab' + (onParts ? '' : ' act') + '" data-ch-tab="helpers">' + (T7() ? 'Agents' : 'AI helpers') + '<span class="n">' + helpers.length + '</span></span>' +
        (nParts ? '<span class="tab' + (onParts ? ' act' : '') + '" data-ch-tab="parts">Parts<span class="n">' + nParts + '</span></span>' : '') + '</div>';
      h += onParts ? partsHtml(st.graph, a) : tableHtml(ctx, helpers, at, f);
    }
    if (App.switchOn('research')) h += linkedHtml(a.linked_by_helpers);   // a helper's claim, not a signed fact: shown with the research switch on
    h += '</div></section>' + sideHtml(ctx, ver, a, at, waiting);
    if (late) f.ticks.push(['ch-late', U.dur(elapsed)]);
    return { html: '<div class="split">' + h + '</div>', ticks: f.ticks };
  }

  function onTabClick(e) {   // the AI helpers / Parts tabs, and "All N parts" (which opens Parts and brings the tabs into view)
    var t = e.target && e.target.closest ? e.target.closest('[data-ch-tab]') : null;
    if (!t || !st) return;
    st.tab = t.getAttribute('data-ch-tab') === 'parts' ? 'parts' : null;
    App.redraw();
    var bar = document.getElementById('ch-tabs');
    if (bar && t.classList && t.classList.contains('ch-allp') && bar.scrollIntoView) bar.scrollIntoView({ block: 'start' });
  }
  function onOvClick(e) { if (ov) ov.click(e); }
  function onOvInput(e) { if (ov) ov.input(e); }

  App.screen('change', {
    built: true, nav: '',
    topbar: function (ctx) { return crumbs(ctx) + '<span class="grow"></span>' + U.topRight('Search'); },
    mount: function (el, ctx) {
      st = null; ensure(ctx);
      ov = App.overturns({ redraw: App.redraw, refresh: function () {   // read the page's answer again at once, after an Overturn
        var s = st;
        if (!s || !s.id) return;
        App.get('/api/changes/' + encodeURIComponent(s.id)).then(function (json) { if (st === s) { s.answer = json; App.redraw(); } }, function () {});
      } });
      document.addEventListener('click', onOvClick);
      document.addEventListener('click', onTabClick);
      document.addEventListener('input', onOvInput);
    },
    draw: function (el, ctx) {
      ensure(ctx);
      keepQuestions(ctx);
      if (!st.answer && st.missing) { U.setHtml(el, '<div class="nb note">No change with this id here.</div>'); return; }
      var page = pageHtml(ctx);
      var scrolls = el._html !== page.html ? keepScroll(el) : null;
      App.keepJudgeFocus(el, function () { U.setHtml(el, page.html); });
      if (scrolls) scrolls();
      page.ticks.forEach(function (t) {   // the counters, set in place
        var n = document.getElementById(t[0]), html = esc(t[1]);
        if (n && n.innerHTML !== html) n.innerHTML = html;
      });
    },
    unmount: function () {
      document.removeEventListener('click', onOvClick);
      document.removeEventListener('click', onTabClick);
      document.removeEventListener('input', onOvInput);
      ov = null; st = null;
    }
  });
})();
