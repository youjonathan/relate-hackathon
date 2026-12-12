// The New change screen (docs/app-screens.md): a person types a change (step 1, "Review the change"),
// the server saves it as an unsigned draft, and the person reads exactly what the statement holds and
// signs it with their passkey (step 2, "Review and sign"). No language model is involved: what is
// shown on step 2 is read from the statement text the server returned, not from the form.
(function (Real) {
  'use strict';
  // The screen and the change block (App.changeBlock, below) share these functions. Each of them reads one state, S: the
  // screen's own, or the block's while the block's code runs. A block's asks and timers hand S back when they answer, through
  // this App, whose get, post, signDraft and watch do that while a block's code is running (bctx) and are Real's own otherwise.
  var App = Object.create(Real);
  var U = App.util, esc = U.esc;

  var S = null;          // this screen's own state, made fresh each time the screen is entered
  var bctx = null;       // the block whose code is running, or null (the screen's)
  var listeners = null;  // the document listeners to remove on leaving

  function inState(st, f) {   // f, run later with the block's state as S (nothing, once the block is gone)
    return function (v) {
      var ps = S, pb = bctx;
      S = st.dead ? null : st; bctx = S;
      try { return f(v); } finally { S = ps; bctx = pb; }
    };
  }
  function withState(st, f) {
    var ps = S, pb = bctx;
    S = st; bctx = st;
    try { return f(); } finally { S = ps; bctx = pb; }
  }
  function sticky(p, st) {   // a promise whose handlers run in the block's state
    return { then: function (ok, no) { return sticky(p.then(ok && inState(st, ok), no && inState(st, no)), st); } };
  }
  App.get = function (path) { var p = Real.get(path); return bctx ? sticky(p, bctx) : p; };
  App.post = function (path, obj) { var p = Real.post(path, obj); return bctx ? sticky(p, bctx) : p; };
  App.signDraft = function (id, shown) { var p = Real.signDraft(id, shown); return bctx ? sticky(p, bctx) : p; };
  App.watch = function (path, everyMs, onAnswer) { return Real.watch(path, everyMs, bctx && onAnswer ? inState(bctx, onAnswer) : onAnswer); };
  function later(f, ms) { setTimeout(bctx ? inState(bctx, f) : f, ms); }

  function fresh() {
    return {
      step: 1, name: '', sentence: '', reason: '', product: null,   // product: null until edited
      drops: {}, dropWhy: {}, adds: [], nextKey: 1,
      foot: null,          // { text } or { head, text }: the server's refusal, or a plain line
      busy: false,         // step 1: the draft is being made
      working: false,      // step 2: signing
      draft: null,         // { id, statement } as the server returned it
      preview: null,       // the preview's answer (null for an idea's first version)
      breaks: null,        // the preview's read of the demo steps a cut breaks (null: no demo steps yet, or see breaksNote)
      breaksNote: '',      // one plain line beside it: why the cut could not be read, or that all current versions were read
      based: {}, research: null,   // step 1: the research notes ticked in the Based on picker (by id), and GET /api/research's last answer
      needs: [], needOpen: {},   // step 1: [{ from, to }] (refs 'p:<part id>' | 'n:<added part's key>'), and the open pickers
      pk: null,            // the passkey panel: { open, working, result, error }
      pass: null,          // what GET /api/passkey last said: { person, state, fingerprint, slip_origin }
      admittedNow: false,  // the state turned to admitted while this screen was open
      ctx: null, changes: null,
      cb: null,            // a change block's own parts (App.changeBlock); null on the screen
      key: null,           // the route's own parameters, so a new suggestion starts the screen afresh
      sg: null,            // suggested mode: { id, data, status, acc, sugOf, filled, again }
      jd: null,            // judgment mode (#/new/judgment/<judgment id>): { judgment, filled, missing }
      qd: null,            // question mode (#/new/question/<draft id>): { id, data, missing, busy, done }
      jc: null,            // the judgment cards of "Before the cut" (App.judgeCards), made when first needed
      cr: null,            // crew mode (#/new/crew/<report id>/<n>): { report, index, filled, missing, left }
      pl: null,            // plan mode (#/new/plan/<suggestion id>): { id, data, filled, missing }
      ai: { text: {}, touched: {} }   // what an AI wrote into the form (by line key: sentence, reason, product, dw:<id>, at:<key>, ad:<key>, b:<note id>) and which of those lines the person then edited
    };
  }

  // ---- small helpers ----
  function b64u(buf) {
    var u = new Uint8Array(buf), bin = '';
    for (var i = 0; i < u.length; i++) bin += String.fromCharCode(u[i]);
    return btoa(bin).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  }
  function unb64u(s) {
    s = String(s).replace(/-/g, '+').replace(/_/g, '/');
    while (s.length % 4) s += '=';
    var bin = atob(s), u = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i);
    return u;
  }
  function oneLine(t) { return String(t == null ? '' : t).replace(/[\u0000-\u001f\u007f]+/g, ' '); }
  function list(names) {   // "A", "A and B", "A, B and C"
    if (names.length < 2) return names.join('');
    return names.slice(0, -1).join(', ') + ' and ' + names[names.length - 1];
  }
  function nonEmpty(t) { return String(t || '').trim() !== ''; }
  function why(r) {        // a server refusal as one plain line
    var b = r && r.body;
    if (r && r.status === 503 && App.noConfirmLine()) return { head: '', text: App.noConfirmLine() };   // no person on a judge's own copy: how to get one
    if (b && (b.headline || b.reason)) return { head: b.headline || '', text: b.reason || '' };
    return { head: '', text: 'The server answered ' + (r ? r.status : 'nothing') + '.' };
  }

  // ---- what the data holds about the version this change replaces ----
  // { ready, first, ver, live, top, kids, parent, nameOf, noteOf, dropped }
  function model(ctx) {
    var ver = ctx.ver;
    if (!ver) return { ready: !!S.changes, first: true, live: [], top: [], kids: {}, order: [], noteOf: {}, nameOf: function (id) { return id; } };
    if (!ctx.graph) return { ready: false };
    var g = ctx.graph, parts = g.parts || {}, item = {}, noteOf = {}, names = {}, parent = {}, isTop = {};
    (g.items || []).forEach(function (i) { item[i.id] = i; });
    (ver.part_notes || []).forEach(function (n) { noteOf[n.part] = n.text; names[n.part] = n.name; });
    var live = (g.items || []).filter(function (i) { return parts[i.id] === 'kept' || parts[i.id] === 'new'; })
      .map(function (i) { return i.id; });
    var isLive = {};
    live.forEach(function (id) { isLive[id] = true; });
    // /api/graph holds every version's links: a part is top-level when any PART_OF link of it goes to this
    // version; its parent is a PART_OF target that is itself a live part
    (g.links || []).forEach(function (l) {
      if (l.link !== 'PART_OF' || !isLive[l.from]) return;
      if (l.to === ver.id) isTop[l.from] = true;
      else if (isLive[l.to] && !parent[l.from]) parent[l.from] = l.to;
    });
    var top = [], kids = {};
    live.forEach(function (id) {
      if (isTop[id]) top.push(id);
      else if (parent[id]) (kids[parent[id]] = kids[parent[id]] || []).push(id);
    });
    function nameOf(id) { return names[id] || (item[id] && item[id].name) || id; }
    function natural(x, y) { return nameOf(x).localeCompare(nameOf(y), undefined, { numeric: true }); }
    top.sort(natural);
    Object.keys(kids).forEach(function (k) { kids[k].sort(natural); });
    var order = [];   // the parts in the order the list shows them: a parent, then what is nested under it
    (function walk(ids) { ids.forEach(function (id) { order.push(id); walk(kids[id] || []); }); })(top);
    return { ready: true, first: false, ver: ver, live: live, top: top, kids: kids, parent: parent, order: order, noteOf: noteOf, nameOf: nameOf };
  }
  function descendants(m, id) {
    var out = [];
    (m.kids[id] || []).forEach(function (k) { out.push(k); out = out.concat(descendants(m, k)); });
    return out;
  }
  function droppedSet(m, goes) {   // every part dropped: the named top-level parts and what is nested under them
    var d = {};
    goes.forEach(function (id) { d[id] = true; descendants(m, id).forEach(function (k) { d[k] = true; }); });
    return d;
  }
  function chosenGoes(m) { return m.top.filter(function (id) { return S.drops[id]; }); }
  // ---- the lines an AI wrote that the person has not touched (marked on step 2) ----
  function aiSet(key, text) { if (nonEmpty(text)) S.ai.text[key] = String(text).trim(); }
  function aiLine(key, shown) {   // the line is exactly what the AI wrote and was never edited
    var a = S.ai.text[key];
    return a != null && !S.ai.touched[key] && a === String(shown == null ? '' : shown).trim();
  }
  function aiBased(id) { return S.ai.text['b:' + id] != null && !S.ai.touched['b:' + id] && !!S.based[id]; }
  function aiMark() { return '<span class="nw-ai">Written by the AI; you have not changed it</span>'; }
  function addKeyOf(title) {   // the key of the added part with this title, or null
    var k = null;
    S.adds.forEach(function (a) { if (a.title.trim() === title && k == null) k = a.key; });
    return k;
  }
  function aiMarks(st) {   // { line key: true } for each line of the statement an AI wrote and nobody changed
    var out = {};
    if (aiLine('sentence', st.sentence)) out.sentence = true;
    if (aiLine('reason', st.reason)) out.reason = true;
    if (aiLine('product', st.product)) out.product = true;
    (st.drop_reasons || []).forEach(function (d) { var p = split(d, 3); if (aiLine('dw:' + p[0], p[1])) out['dw:' + p[0]] = true; });
    var titleOf = {};   // an added part's id in the statement, and its name
    (st.adds || []).forEach(function (a) {
      var p = split(a, 3), k = addKeyOf(p[2]);
      titleOf[p[0]] = p[2];
      if (k != null && aiLine('at:' + k, p[2])) out['add:' + p[0]] = true;
    });
    (st.part_notes || []).forEach(function (n) {
      var p = split(n, 2), k = titleOf[p[0]] != null ? addKeyOf(titleOf[p[0]]) : null;
      if (k != null && aiLine('ad:' + k, p[1])) out['note:' + p[0]] = true;
    });
    (st.based_on || []).forEach(function (id) { if (aiBased(id)) out['b:' + id] = true; });
    return out;
  }
  function titledAdds() { return S.adds.filter(function (a) { return nonEmpty(a.title); }); }

  // ---- step 1: which part needs which ----
  // A ref names one part of this draft: 'p:<id>' a part kept (not dropped), 'n:<key>' a part added here that has a title.
  function candidates(m) {   // [{ ref, name }] in the list's order: the kept parts, then the new ones
    var gone = m.first ? {} : droppedSet(m, chosenGoes(m)), out = [];
    m.order.forEach(function (id) { if (!gone[id]) out.push({ ref: 'p:' + id, name: m.nameOf(id) }); });
    titledAdds().forEach(function (a) { out.push({ ref: 'n:' + a.key, name: a.title.trim() }); });
    return out;
  }
  function inGraph(ctx, from, to) {   // the graph already holds this need (parts kept from the replaced version only)
    var links = (ctx && ctx.graph && ctx.graph.links) || [];
    return from.indexOf('p:') === 0 && to.indexOf('p:') === 0 && links.some(function (l) {
      return l.link === 'NEEDS' && l.from === from.slice(2) && l.to === to.slice(2);
    });
  }
  function needPairs(m) {   // the chosen needs that still hold: neither part dropped or removed, not itself, not twice
    var live = {}, seen = {};
    candidates(m).forEach(function (c) { live[c.ref] = true; });
    return S.needs.filter(function (n) {
      var k = n.from + '>' + n.to;
      if (!live[n.from] || !live[n.to] || n.from === n.to || seen[k]) return false;
      return (seen[k] = true);
    });
  }
  function refSent(m, ref) {   // a kept part is sent by id, a new part by its title
    if (ref.indexOf('p:') === 0) return ref.slice(2);
    var key = Number(ref.slice(2)), t = '';
    S.adds.forEach(function (a) { if (a.key === key) t = a.title.trim(); });
    return t;
  }
  function needsOf(m, ref) { return needPairs(m).filter(function (n) { return n.from === ref; }); }
  function needsControl(m, ref, depth) {   // { btn, row }: a quiet button on the part's row, and the row under it when open or set
    var mine = needsOf(m, ref), open = !!S.needOpen[ref], cands = candidates(m);
    var names = {};
    cands.forEach(function (c) { names[c.ref] = c.name; });
    var btn = '<span class="btn sm ghost nw-needb' + (open ? ' on' : '') + '" data-nw="need-open" data-id="' + esc(ref) + '" title="Say which other part this one needs">' +
      'Needs' + (mine.length ? ' <span class="t3">' + mine.length + '</span>' : '') + '</span>';
    var pad = ' style="padding-left:' + (24 * (depth + 1)) + 'px"', row = '';
    if (open) {
      var chips = '';
      cands.forEach(function (c) {
        if (c.ref === ref) return;
        var on = mine.some(function (n) { return n.to === c.ref; });
        if (!on && inGraph(S.ctx, ref, c.ref)) return;
        chips += '<span class="btn sm nw-chip' + (on ? ' on' : ' ghost') + '" data-nw="need" data-id="' + esc(ref) + '" data-to="' + esc(c.ref) + '">' +
          (on ? '<span class="dot acc"></span>' : '') + '<span class="nw-cut">' + esc(c.name) + '</span></span>';
      });
      row = '<div class="srow ind nw-need"' + pad + '><span class="t2">Needs</span><span class="nw-chips">' +
        (chips || '<span class="q">No other part to pick.</span>') + '</span></div>';
    } else if (mine.length) {
      row = '<div class="srow ind nw-need"' + pad + '><span class="q nw-cut">Needs ' + esc(mine.map(function (n) { return names[n.to]; }).join(', ')) + '</span></div>';
    }
    return { btn: btn, row: row };
  }
  function toggleNeed(from, to) {
    var before = S.needs.length;
    S.needs = S.needs.filter(function (n) { return !(n.from === from && n.to === to); });
    if (S.needs.length === before && from !== to) S.needs.push({ from: from, to: to });
  }

  // ---- step 1: the fields sent to POST /api/drafts ----
  function fields(m) {
    var out = { sentence: S.sentence.trim(), reason: S.reason.trim() };
    var notes = [], adds = titledAdds();
    if (m.first) {
      out.idea_title = S.name.trim();
    } else {
      out.replaces = m.ver.id;
      var goes = chosenGoes(m), gone = droppedSet(m, goes), why = [];
      if (goes.length) out.goes = goes;
      m.live.forEach(function (id) { if (!gone[id] && m.noteOf[id] != null) notes.push([id, m.noteOf[id]]); });
      goes.forEach(function (id) { if (nonEmpty(S.dropWhy[id])) why.push([id, S.dropWhy[id].trim(), '']); });
      if (why.length) out.drop_reasons = why;
    }
    if (adds.length) {
      out.add = adds.map(function (a) { return a.title.trim(); });
      adds.forEach(function (a) { if (nonEmpty(a.desc)) notes.push([a.title.trim(), a.desc.trim()]); });
    }
    if (notes.length) out.part_notes = notes;
    var needs = needPairs(m).map(function (n) { return [refSent(m, n.from), refSent(m, n.to)]; });
    if (needs.length) out.needs = needs;
    var based = basedIds();
    if (based.length) out.based_on = based;
    var tk = (S.sg && S.sg.data) || (S.pl && S.pl.data);   // a change Talk drafted: the turn's id goes with the draft, so the record ties them (only with the talk switch on: the draft route refuses the field with it off)
    if (tk && tk.kind === 'talk' && App.switchOn('talk') && typeof tk.turn === 'string' && tk.turn) out.talk_turn = tk.turn;
    var product = S.product != null ? S.product : (m.ver && m.ver.product) || '';
    if (nonEmpty(product)) out.product = product.trim();
    return out;
  }

  // ---- step 1: the "Based on" picker (the research notes, GET /api/research) ----
  function researchNotes() {   // the notes the picker offers: none when the switch is off, the kinds have no notes, the request failed or there are none
    var r = S && S.research;
    return App.switchOn('research') && r && r.kinds !== false && Array.isArray(r.notes) ? r.notes.filter(function (n) { return n && n.id; }) : [];
  }
  function basedIds() {        // the ticked notes that are still listed, sorted
    var have = {};
    researchNotes().forEach(function (n) { have[n.id] = true; });
    return Object.keys(S.based).filter(function (id) { return S.based[id] && have[id]; }).sort();
  }
  function basedPicker() {
    var notes = researchNotes();
    if (!notes.length) return '';
    var h = '<div class="hd nw-sh">Based on<span class="n">' + basedIds().length + '</span></div>' +
      '<div class="note nw-bnote">Tick the research notes this change rests on. The change cites them.</div>';
    notes.forEach(function (n) {
      var on = !!S.based[n.id];
      h += '<div class="srow nw-based" role="checkbox" aria-checked="' + (on ? 'true' : 'false') + '" data-nw="based" data-id="' + esc(n.id) + '">' +
        '<span class="nw-tick' + (on ? ' on' : '') + '"></span><span class="nw-bt2"><span class="nm">' + esc(n.title) + '</span>' +
        '<span class="q">' + esc(n.summary) + '</span></span></div>';
    });
    return h;
  }
  // ---- step 1 written from one of the crew's suggested changes (#/new/crew/<report id>/<n>) ----
  function crewSuggestion() {   // the suggestion the route names, from the last GET /api/research answer, or null
    var r = S.research, c = S.cr;
    if (!r || !c) return null;
    var found = null;
    (r.runs || []).forEach(function (run) {
      if (run && run.report && run.report.id === c.report && Array.isArray(run.report.suggestions)) found = run.report.suggestions[c.index] || null;
    });
    return found;
  }
  function crewActive() { return !!(S.cr && App.switchOn('research')); }
  function crewFill(ctx) {   // once: the sentence, the why, the parts to drop and the notes ticked; every field stays the person's to edit
    var c = S.cr;
    if (!c || c.filled || c.missing || !App.switchOn('research') || !S.research) return;
    var m = model(ctx), sug = crewSuggestion();
    if (!m.ready) return;
    if (!sug || m.first) { c.missing = true; return; }
    c.filled = true;
    S.sentence = oneLine(sug.sentence); S.reason = oneLine(sug.reason);
    aiSet('sentence', S.sentence); aiSet('reason', S.reason);
    (sug.goes || []).forEach(function (g) {
      if (g && m.top.indexOf(g.id) >= 0) S.drops[g.id] = true;
      else c.left.push({ id: g && g.id, title: String((g && (g.title || g.id)) || ''), parent: g && m.parent && m.parent[g.id] ? m.nameOf(m.parent[g.id]) : '' });
    });
    (sug.based_on || []).forEach(function (n) { if (n && n.id) { S.based[n.id] = true; aiSet('b:' + n.id, '1'); } });
  }
  function crewLines() {   // one plain line saying where the form came from, and one for a part it could not keep
    var c = S.cr;
    if (!crewActive()) return '';
    if (c.missing) return '<div class="note nw-warn nw-bnote">That suggestion is not in the crew\u2019s report any more. Write the change yourself.</div>';
    if (!c.filled) return '';
    var h = '<div class="note nw-bnote">Drafted from the crew\u2019s report. Check each line, change what you like, then review and confirm it yourself.</div>';
    var gone = c.left.filter(function (x) { return !x.parent; }), nested = c.left.filter(function (x) { return x.parent; });
    if (gone.length) {
      var gt = gone.map(function (x) { return x.title; });
      h += '<div class="note nw-warn nw-bnote">' + esc(list(gt)) + (gt.length === 1 ? ' is' : ' are') +
        ' no longer a live part of the product, so ' + (gt.length === 1 ? 'it is' : 'they are') + ' left out of this change.</div>';
    }
    nested.forEach(function (x) {   // a change drops only top-level parts; a nested one goes with its parent
      h += '<div class="note nw-warn nw-bnote">' + esc(x.title) + ' is part of ' + esc(x.parent) + ' and is dropped with it, not on its own.</div>';
    });
    return h;
  }

  // ---- step 1 written from a signed "no" (#/new/judgment/<judgment id>): the reason is their words, Based on is the evidence ----
  function judgmentLine() {   // { line, judgment } for the route's judgment, from the last GET /api/research answer, or null
    var r = S.research, d = S.jd, sc = r && r.scorecard, found = null;
    if (!d || !sc || !Array.isArray(sc.lines)) return null;
    sc.lines.forEach(function (l) { if (l && l.judgment && l.judgment.id === d.judgment && l.judgment.answer === 'no') found = l; });
    return found;
  }
  function judgmentActive() { return !!(S.jd && App.switchOn('research')); }
  function judgmentFill(ctx) {   // once: the reason and the notes ticked; the sentence and every field stay the person's to write
    var d = S.jd;
    if (!d || d.filled || d.missing || !App.switchOn('research') || !S.research) return;
    var m = model(ctx);
    if (!m.ready) return;
    var l = judgmentLine();
    if (!l) { d.missing = true; return; }
    d.filled = true; d.line = l.name;
    S.reason = oneLine(l.judgment.words);
    (l.judgment.evidence || []).forEach(function (n) { if (n && n.id) { S.based[n.id] = true; aiSet('b:' + n.id, '1'); } });   // the reason is the person's own words, so only these notes are marked
  }
  function judgmentLines() {
    var d = S.jd;
    if (!judgmentActive()) return '';
    if (d.missing) return '<div class="note nw-warn nw-bnote">That answer is not in the research record any more. Write the change yourself.</div>';
    if (!d.filled) return '';
    return '<div class="note nw-bnote">Started from your \u201cno\u201d on ' + esc(d.line) + '. The reason is your own words and the notes you weighed are ticked under Based on. Say the change, then review and confirm it yourself.</div>';
  }

  // ---- step 1 written from a first plan Talk drafted (#/new/plan/<suggestion id>) ----
  var PLAN_EVERY_MS = 1000;
  function planOf(d) {   // the drafted first plan a suggestion holds, or null
    var p = d && d.status === 'ready' && d.kind === 'talk' && d.first === true ? d.suggestion : null;
    return p && typeof p === 'object' && nonEmpty(p.idea) ? p : null;
  }
  function planFill(ctx) {   // once, when the plan is read and no version exists yet: the ordinary first-version form, every field the person's to edit
    var d = S.pl;
    if (!d || d.filled || !d.data) return;
    var p = planOf(d.data), m = model(ctx);
    if (!p || !m.ready || !m.first) return;
    d.filled = true;
    S.name = oneLine(p.idea); S.sentence = oneLine(p.sentence); S.reason = oneLine(p.reason); S.product = oneLine(p.product);
    aiSet('sentence', S.sentence); aiSet('reason', S.reason); aiSet('product', S.product);
    (Array.isArray(p.parts) ? p.parts : []).forEach(function (n) {
      if (!n || !nonEmpty(n.title)) return;
      var key = S.nextKey++;
      S.adds.push({ key: key, title: oneLine(n.title), desc: oneLine(n.description) });
      aiSet('at:' + key, oneLine(n.title)); aiSet('ad:' + key, oneLine(n.description));
    });
  }
  function planLines(ctx) {   // one plain line saying where the form came from, or why nothing was filled
    var d = S.pl;
    if (!d) return '';
    var talkOn = App.switchOn('talk');   // with the switch off the page names no Talk and links to none
    var back = '<span class="grow"></span><span class="btn sm ghost" data-go="#/talk">Back to Talk</span>';
    function line(text, warn, withBack) {
      return '<div class="acts nw-bnote"><span class="note' + (warn ? ' nw-warn' : '') + '">' + esc(text) + '</span>' + (withBack && talkOn ? back : '') + '</div>';
    }
    var x = d.data;
    if (!x) return d.missing ? line('That drafted plan is not on this laptop. Write the plan yourself.', true, false) : '';
    if (x.status === 'writing') return line('The plan is still being drafted.', false, false);
    if (x.status === 'failed') return line('That plan could not be drafted. Write the plan yourself.', true, false);
    if (!planOf(x)) return line('That is not a drafted first plan. Write the plan yourself.', true, false);
    if (ctx.ver) return line('A first plan has been confirmed since this was drafted.', true, true);
    if (!d.filled) return '';
    return talkOn ? line('Written from what you told Talk. It can be wrong: check each line.', false, true) : '';
  }
  function planFetch(id) {   // reads the drafted plan; asked again while it is still being written
    function tick() {
      if (!S || !S.pl || S.pl.id !== id) return;
      App.get('/api/suggestions/' + encodeURIComponent(id)).then(function (j) {
        if (S && S.pl && S.pl.id === id) S.pl.data = j && typeof j === 'object' ? j : null;
        if (S && S.pl && S.pl.id === id && !S.pl.data) S.pl.missing = true;
      }, function () { if (S && S.pl && S.pl.id === id) S.pl.missing = true; }).then(function () {
        if (!S || !S.pl || S.pl.id !== id) return;
        render();
        if (S.pl.data && S.pl.data.status === 'writing') later(tick, PLAN_EVERY_MS);
      });
    }
    tick();
  }

  // ---- step 2: "Before the cut" (the judgment cards; they never block signing) ----
  function cards() {
    if (!S.jc) S.jc = App.judgeCards({ lines: function () { var sc = S && S.research && S.research.scorecard; return sc && Array.isArray(sc.lines) ? sc.lines : []; },
      redraw: render, refresh: function () { App.get('/api/research').then(function (j) { if (S) { S.research = j; render(); } }, function () { /* the watch asks again */ }); } });
    return S.jc;
  }
  function cutCards(st) {
    var sc = S.research && S.research.scorecard;
    if (!App.switchOn('research') || !st || !(st.goes || []).length || !sc || !Array.isArray(sc.lines)) return '';
    var jc = cards(), asked = U.askedLines(sc);
    if (!asked.some(function (l) { return l.waiting || jc.st.done[l.id]; })) return '';
    return '<div class="gapv"></div><div class="jc-sec" id="nw-cut"><div class="hd nw-quiet">Before the cut<span class="n">' +
      jc.waiting(asked).length + '</span></div>' +
      '<div class="note">This change drops a part. Your answers on the scoring lines are yours; none of this stops you confirming.</div>' + jc.cards(asked) + '</div>';
  }

  function basedReview(st, ai) {   // step 2: the titles of the notes the statement cites
    var ids = st && Array.isArray(st.based_on) ? st.based_on : [];
    if (!ids.length) return '';
    var title = {};
    ((S.research && S.research.notes) || []).forEach(function (n) { if (n && n.id) title[n.id] = n.title; });
    var h = '<div class="gapv"></div><div class="hd nw-quiet">Based on<span class="n">' + ids.length + '</span></div><div class="nw-notes">';
    ids.forEach(function (id) { h += '<div class="acts" style="gap:8px"><span class="tag">Note</span><span class="s12 t2">' + esc(title[id] || id) + '</span>' + (ai && ai['b:' + id] ? aiMark() : '') + '</div>'; });
    return h + '</div>';
  }

  function counts(m) {
    var goes = m.first ? [] : chosenGoes(m), gone = droppedSet(m, goes);
    var nDrop = Object.keys(gone).length, nNew = titledAdds().length, nKept = m.live.length - nDrop;
    var bits = [];
    if (nDrop) bits.push(nDrop + ' dropped');
    if (nNew) bits.push(nNew + ' new');
    if (nKept) bits.push(nKept + ' kept');
    return bits.join(', ');
  }

  // ---- drawing, step 1 ----
  function pencil() { return '<span class="t3">' + U.ico(U.ICON.pencil) + '</span>'; }
  function field(key, value, ph, tag) {   // one editable line (a textarea so a long text wraps); never a line break
    return '<' + (tag || 'textarea') + ' class="nw-in" rows="1" data-f="' + esc(key) + '" placeholder="' + esc(ph) + '"' +
      (tag === 'input' ? ' value="' + esc(value) + '"/>' : '>' + esc(value) + '</textarea>');
  }
  function seg(id, dropped) {
    return '<span class="seg"><span class="' + (dropped ? '' : 'on') + '" data-nw="keep" data-id="' + esc(id) + '">Keep</span>' +
      '<span class="' + (dropped ? 'on goes' : '') + '" data-nw="drop" data-id="' + esc(id) + '">Drop</span></span>';
  }
  function partRows(m, id, depth, topOf, dropped) {
    var isTop = depth === 0, nm = m.nameOf(id), goes = !!dropped, nd = goes ? null : needsControl(m, 'p:' + id, depth);
    var h = '<div class="srow' + (isTop ? '' : ' ind') + '"' + (depth > 1 ? ' style="padding-left:' + (24 * depth) + 'px"' : '') + '>' +
      '<span class="mk ' + (goes ? 'goes' : 'stays') + '"><i></i></span><span class="nm">' + esc(nm) + '</span><span class="end">' +
      (nd ? nd.btn : '') + (isTop ? seg(id, goes) : (goes ? '<span class="q">dropped with ' + esc(m.nameOf(topOf)) + '</span>' : '')) + '</span></div>' +
      (nd ? nd.row : '');
    (m.kids[id] || []).forEach(function (k) { h += partRows(m, k, depth + 1, isTop ? id : topOf, goes); });
    if (isTop && goes) {
      h += '<div class="srow ind"><span class="t2">Why it goes</span>' + field('dw:' + id, S.dropWhy[id] || '', '', 'input') + pencil() + '</div>';
    }
    return h;
  }
  function addRows(m) {
    return S.adds.map(function (a) {
      var nd = nonEmpty(a.title) ? needsControl(m, 'n:' + a.key, 0) : null;
      return '<div class="srow nw-add"><span class="mk new"><i></i></span>' +
        field('at:' + a.key, a.title, 'Name', 'input') + field('ad:' + a.key, a.desc, 'Description', 'input') +
        '<span class="end"><span class="s12 acc">new</span>' + (nd ? nd.btn : '') + '<span class="btn sm ghost" data-nw="rm" data-key="' + a.key + '">Remove</span></span></div>' +
        (nd ? nd.row : '');
    }).join('');
  }
  function signingAs(ctx) {
    if (!ctx.person) return '';
    return '<span class="s12 t3" style="display:flex;align-items:center;gap:6px">Confirming as ' + U.avatar(U.first(U.personName(ctx.person))) +
      '<span class="t2">' + esc(U.personName(ctx.person)) + '</span></span>';
  }
  function footText(plain) {
    if (S.foot) return '<span class="note nw-warn">' + (S.foot.head ? esc(S.foot.head) + (S.foot.text ? ': ' : '') : '') + esc(S.foot.text) + '</span>';
    return '<span class="' + (plain.cls || 'note') + '">' + esc(plain.text) + '</span>';
  }
  var SPIN = '<svg class="ico nw-spin" width="14" height="14" viewBox="0 0 14 14" fill="none"><circle cx="7" cy="7" r="5" stroke="currentColor" ' +
    'stroke-opacity=".25" stroke-width="1.6"/><path d="M7 2a5 5 0 0 1 5 5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>';

  function fieldBlocks(m, idea) {   // the sentence, the why and the product: the same lines in both ways of writing a change
    var h = '';
    h += '<div class="nw-title">' + field('sentence', S.sentence, 'Say the change in one sentence') + pencil() + '</div>';
    h += '<div class="pbec"><div class="hd" style="height:24px">Why</div><div class="now nw-edit">' + field('reason', S.reason, 'Say why') + pencil() + '</div></div>';
    var cur = m.first ? '' : (m.ver.product || '');
    var shown = S.product != null ? S.product : cur;
    h += '<div class="pbec"><div class="hd" style="height:24px">' + (m.first ? 'What ' + (idea ? esc(idea) : 'it') + ' is' : 'What ' + esc(idea) + ' becomes') + '</div>';
    if (cur && S.product != null && S.product.trim() !== cur.trim()) h += '<div class="was">' + esc(cur) + '</div>';
    h += '<div class="now nw-edit">' + field('product', shown, '') + pencil() + '</div></div>';
    return h;
  }

  function step1(ctx) {
    var m = model(ctx);
    if (!m.ready) return '<div class="nw-wrap"></div>';
    var idea = m.first ? (nonEmpty(S.name) ? S.name.trim() : '') : m.ver.idea;
    var h = '<div class="nw-wrap"><div class="np"><div class="np-r nw-r nw-main"><div class="np-h hd">New change<span class="tag">Draft</span></div>';
    h += crewLines() + judgmentLines() + planLines(ctx);
    if (m.first) {
      h += '<div class="pbec"><div class="hd" style="height:24px">Name</div><div class="now nw-edit">' + field('name', S.name, '', 'input') + pencil() + '</div></div>';
    }
    h += fieldBlocks(m, idea);
    if (!m.first) {
      h += '<div class="hd" style="height:28px">What should change<span class="n">' + m.live.length + '</span></div>';
      m.top.forEach(function (id) { h += partRows(m, id, 0, id, !!S.drops[id]); });
    } else {
      h += '<div class="hd" style="height:28px">What should change</div>';
    }
    h += addRows(m);
    if (!m.first) {
      var gone = droppedSet(m, chosenGoes(m));
      var kept = m.order.filter(function (id) { return !gone[id]; }).map(m.nameOf);
      if (kept.length) h += '<div class="srow"><span class="mk stays"><i></i></span><span class="t2">Kept: ' + esc(kept.join(', ')) + '</span></div>';
    }
    h += '<div class="srow"><span class="btn sm ghost" data-nw="add">' + U.ico(U.ICON.plus) + 'Add a part</span></div>';
    h += '<div class="gapv"></div></div>';
    var side = passkeyFirst(ctx) + basedPicker();   // the right column holds what supports the change: the passkey prompt, then "Based on"
    if (side) h += '<aside class="nw-side">' + side + '</aside>';
    h += '</div><div class="np-f">' + footText({ text: counts(m) }) + '<span class="grow"></span>' + signingAs(ctx) +
      '<span class="btn pri' + (S.busy ? ' off' : '') + '" data-nw="review">' + (S.busy ? SPIN : '') + 'Review and confirm<kbd>⌘</kbd><kbd>↵</kbd></span></div></div>';
    return h;
  }

  // ---- drawing, step 1 written from a suggestion (#/new/suggested/<id>) ----
  var CHECK = U.ico('<path d="M3 7.5l2.5 2.5L11 4.5"/>');
  var SUG_EVERY_MS = 1000;
  function sk(w, h) { return '<span class="sk" style="width:' + w + 'px;height:' + (h || 8) + 'px"></span>'; }
  // Where a Talk draft came from, in Talk's own words: the record line (as talk-record.js draws it) and the asked lines.
  function sgSource(d) {
    if (!d || d.kind !== 'talk') return '';
    var lines = String(d.pasted || '').split(/\r?\n/).filter(function (l) { return l.trim() !== ''; });
    var first = lines.length ? lines[0].replace(/\s+/g, ' ').trim() : '';
    var at = d.created_at ? U.clockTime(d.created_at) : '';
    var go = typeof d.turn === 'string' && d.turn ? ' role="link" tabindex="0" data-go="#/talk/' + esc(encodeURIComponent(d.turn)) + '"' : '';
    var h = '<div class="np-l nw-l"><div class="np-h hd">From Talk</div><div class="tr-from t3">From <span class="tr-go"' + go + '>Talk</span>: ' +
      esc(d.person ? U.personName(d.person) : 'Someone') + ' asked' + (at ? ' at ' + esc(at) : '') + (first ? ': \u201c' +
      esc(first.length > 200 ? first.slice(0, 199).replace(/\s+$/, '') + '\u2026' : first) + '\u201d' : '') + '</div>';
    lines.forEach(function (ln) { h += '<div class="say"><span class="x">' + esc(ln) + '</span></div>'; });
    return h + '</div>';
  }
  function sgSeg(id, goes, sug) {
    var c = sug ? ' sug' : '';
    return '<span class="seg"><span class="' + (goes ? '' : 'on' + c) + '" data-nw="sg-stays" data-id="' + esc(id) + '">Keep</span>' +
      '<span class="' + (goes ? 'on goes' + c : '') + '" data-nw="sg-goes" data-id="' + esc(id) + '">Drop</span></span>';
  }
  function okMark() { return '<span class="okk">' + CHECK + 'Accepted</span>'; }
  function sgPartRows(m, id, depth, topOf, dropped) {
    var isTop = depth === 0, nm = m.nameOf(id), goes = !!dropped, s = isTop ? S.sg.sugOf[id] : null, acc = !!S.sg.acc['p:' + id];
    var nd = goes ? null : needsControl(m, 'p:' + id, depth);
    var end = (nd ? nd.btn : '') + (!isTop ? (goes ? '<span class="q">dropped with ' + esc(m.nameOf(topOf)) + '</span>' : '')
      : s ? (acc ? okMark() : '') + sgSeg(id, goes, !acc) : seg(id, goes));
    var h = '<div class="srow' + (isTop ? '' : ' ind') + '"' + (depth > 1 ? ' style="padding-left:' + (24 * depth) + 'px"' : '') + '>' +
      '<span class="mk ' + (goes ? 'goes' : 'stays') + '"><i></i></span>' +
      '<span class="nm">' + esc(nm) + '</span><span class="end">' + end + '</span></div>' + (nd ? nd.row : '');
    (m.kids[id] || []).forEach(function (k) { h += sgPartRows(m, k, depth + 1, isTop ? id : topOf, goes); });
    if (isTop && goes) {
      h += '<div class="srow ind"><span class="t2">Why it goes</span>' + field('dw:' + id, S.dropWhy[id] || '', '', 'input') + pencil() + '</div>';
    }
    return h;
  }
  function sgAddRows(m) {
    return S.adds.map(function (a) {
      var nd = nonEmpty(a.title) ? needsControl(m, 'n:' + a.key, 0) : null;
      var acc = a.sug && !!S.sg.acc['n:' + a.key];
      return '<div class="srow nw-add"><span class="mk new"><i></i></span>' +
        field('at:' + a.key, a.title, 'Name', 'input') + field('ad:' + a.key, a.desc, 'Description', 'input') +
        '<span class="end">' + (acc ? okMark() : '<span class="s12 acc">new</span>' +
          (a.sug ? '<span class="btn sm ghost" data-nw="sg-acc-new" data-key="' + a.key + '">Accept</span>' : '')) +
        (nd ? nd.btn : '') + '<span class="btn sm ghost" data-nw="rm" data-key="' + a.key + '">Remove</span></span></div>' + (nd ? nd.row : '');
    }).join('');
  }
  function sgTotals(m) {   // { rows, done }: the suggested rows and how many are accepted
    var rows = 0, done = 0;
    m.top.forEach(function (id) { if (S.sg.sugOf[id]) { rows++; if (S.sg.acc['p:' + id]) done++; } });
    S.adds.forEach(function (a) { if (a.sug) { rows++; if (S.sg.acc['n:' + a.key]) done++; } });
    return { rows: rows, done: done };
  }
  function sentence(t) { t = String(t || '').trim(); return t && !/[.!?]$/.test(t) ? t + '.' : t; }

  function sgNoFit(d) { return !!(d && d.status === 'ready' && d.suggestion && d.suggestion.fits === false); }
  function sgCurrent(ctx) {   // a ready suggestion that holds a change and was written for the version that is current now
    var d = S.sg && S.sg.data;
    return !!(d && d.status === 'ready' && d.suggestion && d.suggestion.fits !== false && ctx && ctx.ver && d.version === ctx.ver.id);
  }
  function sgHead() {
    if (sgFromTalk()) return sgTalkHead();   // with the talk switch off it names no Talk and links to none
    return '<div class="np-h hd">Suggested change<span class="tag">Draft</span>' +
      (sgCurrent(S.ctx) ? '<span class="n">It can be wrong: check each line.</span>' : '') + '</div>';
  }
  function sgFromTalk() { return !!(S.sg && S.sg.data && S.sg.data.kind === 'talk'); }   // a suggestion the Talk screen drafted
  function sgTalkHead() {
    return '<div class="np-h hd">Suggested change<span class="tag">Draft</span>' +
      (App.switchOn('talk') && sgCurrent(S.ctx) ? '<span class="n">Written from what you asked in Talk. It can be wrong: check each line.</span><span class="grow"></span>' +
        '<span class="btn sm ghost" data-go="#/talk">Back to Talk</span>' : '') + '</div>';
  }
  function sgShell(left, right, foot) {
    return '<div class="nw-wrap"><div class="np">' + left + '<div class="np-r nw-r">' + right + '</div></div><div class="np-f">' + foot + '</div></div>';
  }
  function sgWaiting() {
    function row(w) { return '<div class="srow">' + sk(16, 16) + sk(w) + '<span class="end">' + sk(104, 24) + '</span></div>'; }
    return '<div class="acts nw-wait">' + SPIN + 'Reading the draft…</div><div style="height:14px"></div>' + sk(220, 12) +
      '<div style="height:14px"></div>' + row(96) + row(112) + row(48) + row(80);
  }
  function sgFailBox(lead, text, buttons) {
    return '<div class="nw-fail"><span class="dot attn"></span><span><b>' + esc(lead) + '</b> <span class="t2">' + esc(text) + '</span></span></div>' +
      '<div class="acts nw-fail-b">' + buttons + '</div>' + (S.sg.again ? '<div class="note nw-warn nw-fail-b">' + esc(S.sg.again) + '</div>' : '');
  }
  var SELF = '<span class="btn sm" data-nw="sg-self">Write the sentence myself</span>';
  function sgWays(m) {   // what a person can do when no usable suggestion is shown
    return (m.first ? '' : '<span class="btn sm" data-nw="sg-again">Try again</span>') +
      '<span class="btn sm ghost" data-nw="sg-self">Write the sentence myself</span>';
  }
  function offFoot(ctx) {
    return '<span class="grow"></span>' + signingAs(ctx) + '<span class="btn pri off">Review and confirm<kbd>⌘</kbd><kbd>↵</kbd></span>';
  }

  function suggested(ctx) {
    var m = model(ctx), d = S.sg.data, src = sgSource(d);
    if (!m.ready) return '<div class="nw-wrap"></div>';
    if (!d) {
      return S.sg.missing
        ? sgShell('', sgHead() + sgFailBox('No suggestion was found.', 'It is not on this laptop.', SELF), offFoot(ctx))
        : sgShell('', sgHead() + sgWaiting(), offFoot(ctx));
    }
    if (d.status === 'writing') return sgShell(src, sgHead() + sgWaiting(), offFoot(ctx));
    if (d.status === 'failed') {
      var again = m.first ? '' : '<span class="btn sm" data-nw="sg-again">Try again</span>';
      return sgShell(src, sgHead() + sgFailBox('No suggestion could be written.', sentence(d.reason),
        again + (again ? '<span class="btn sm ghost" data-nw="sg-self">Write the sentence myself</span>' : SELF)), offFoot(ctx));
    }
    if (sgNoFit(d)) {
      return sgShell(src, sgHead() + sgFailBox('No suggestion could be written.',
        sentence(d.suggestion.why_not), sgWays(m)), offFoot(ctx));
    }
    if (m.first || m.ver.id !== d.version) {
      var idea = m.first ? '' : m.ver.idea;
      return sgShell(src, sgHead() + sgFailBox('This suggestion is out of date.', 'It was written for an earlier version' +
        (idea ? ' of ' + idea : '') + '. A newer one has been confirmed since.', sgWays(m)), offFoot(ctx));
    }
    var t = sgTotals(m);
    var pk = passkeyFirst(ctx), h = sgHead() + pk + (pk ? '<div class="gapv"></div>' : '') + fieldBlocks(m, m.ver.idea);
    h += '<div class="hd" style="height:28px">What should change<span class="n">' + t.rows + '</span><span class="grow"></span>' +
      '<span class="btn sm" data-nw="sg-all">' + CHECK + 'Accept all</span></div>';
    m.top.forEach(function (id) { h += sgPartRows(m, id, 0, id, !!S.drops[id]); });
    h += sgAddRows(m);
    h += '<div class="srow"><span class="btn sm ghost" data-nw="add">' + U.ico(U.ICON.plus) + 'Add a part</span></div><div class="gapv"></div>';
    var foot = footText({ text: t.done + ' of ' + t.rows + ' accepted. Confirming accepts the rest.' }) + '<span class="grow"></span>' + signingAs(ctx) +
      '<span class="btn pri' + (S.busy ? ' off' : '') + '" data-nw="review">' + (S.busy ? SPIN : '') + 'Review and confirm<kbd>⌘</kbd><kbd>↵</kbd></span>';
    return sgShell(src, h, foot);
  }

  // The suggestion's answer fills the form once: every field stays the person's to edit.
  function fillFrom(s) {   // never called for a suggestion that says the paste holds no change
    S.sentence = s.sentence || ''; S.reason = s.reason || ''; S.product = s.product || '';
    aiSet('sentence', S.sentence); aiSet('reason', S.reason); aiSet('product', S.product);
    (s.parts || []).forEach(function (p) {
      S.sg.sugOf[p.part] = p;
      if (p.keep === false) { S.drops[p.part] = true; S.dropWhy[p.part] = p.drop_reason || ''; aiSet('dw:' + p.part, S.dropWhy[p.part]); }
    });
    (s.new_parts || []).forEach(function (n) {
      var key = S.nextKey++;
      S.adds.push({ key: key, title: n.title || '', desc: n.description || '', quote: n.quote || '', sug: true });
      aiSet('at:' + key, n.title); aiSet('ad:' + key, n.description);
    });
  }
  function onSuggestion(id, j) {
    if (!S || !S.sg || S.sg.id !== id) return;
    S.sg.data = j;
    if (j && j.status === 'ready' && j.suggestion && j.suggestion.fits !== false && !S.sg.filled) { S.sg.filled = true; fillFrom(j.suggestion); }
  }
  function pollSuggestion(id) {
    function tick() {
      if (!S || !S.sg || S.sg.id !== id) return;
      if (S.sg.data && S.sg.data.status !== 'writing') return;
      App.get('/api/suggestions/' + encodeURIComponent(id)).then(function (j) {
        onSuggestion(id, j);
      }, function (e) {
        if (S && S.sg && S.sg.id === id && /answered 404/.test(String(e && e.message))) S.sg.missing = true;
      }).then(function () {
        if (S && S.sg && S.sg.id === id) {
          render();
          if (!S.sg.missing && (!S.sg.data || S.sg.data.status === 'writing')) later(tick, SUG_EVERY_MS);
        }
      });
    }
    tick();
  }
  // The route decides the mode: #/new/suggested/<id> starts from a suggestion, #/new from nothing. A new route
  // inside this screen (Try again, Write the sentence myself) starts it afresh.
  function syncRoute(ctx) {
    var params = ctx.params || [], key = params.join('/');
    if (S.key === key) return;
    var first = S.key === null;
    if (!first) { var kept = S.changes, pass = S.pass; S = fresh(); S.changes = kept; S.pass = pass; }
    S.key = key; S.ctx = ctx;
    if (params[0] === 'suggested' && params[1]) {
      S.sg = { id: params[1], data: null, acc: {}, sugOf: {}, filled: false, missing: false, again: null };
      pollSuggestion(params[1]);
    } else if (params[0] === 'crew' && params[1] && /^\d+$/.test(params[2] || '')) {
      S.cr = { report: params[1], index: Number(params[2]), filled: false, missing: false, left: [] };
    } else if (params[0] === 'judgment' && params[1]) {
      S.jd = { judgment: params[1], filled: false, missing: false, line: '' };
    } else if (params[0] === 'plan' && params[1]) {
      S.pl = { id: params[1], data: null, filled: false, missing: false };
      planFetch(params[1]);
    } else if (params[0] === 'question' && params[1]) {
      S.qd = { id: params[1], data: null, missing: false, busy: false, done: false };
      qdFetch(params[1]);
    }
  }

  // ---- a drafted question or pick (#/new/question/<draft id>): the draft is read as it is, shown in plain words, and
  // confirmed with App.signDraft, as the open question page confirms it ----
  function qdFetch(id) {
    App.get('/api/drafts/' + encodeURIComponent(id)).then(function (j) {
      if (!S || !S.qd || S.qd.id !== id) return;
      var ok = j && typeof j === 'object' && typeof j.statement === 'string';
      S.qd.data = ok ? j : null; S.qd.missing = !ok;
      render();
    }, function () { if (S && S.qd && S.qd.id === id) { S.qd.missing = true; render(); } });
  }
  function qdLines(d) {   // the question lines of the draft's statement, in plain words
    var s = {}, out = [];
    try { s = JSON.parse(d.statement) || {}; } catch (e) { s = {}; }
    function third(x) { return String(x).split('|').slice(2).join('|'); }
    (s.asks || []).forEach(function (x) { out.push('Asks: ' + third(x)); });
    (s.options || []).forEach(function (x) { out.push('Offers: ' + third(x)); });
    (s.picks || []).forEach(function (x) { out.push('Picks: ' + String(x).split('|')[2]); });
    return out;
  }
  function qdConfirm() {
    var q = S && S.qd;
    if (!q || !q.data || q.busy || q.done) return;
    q.busy = true; S.foot = null; render();
    App.signDraft(q.data.id, q.data.statement).then(function (res) {
      if (!S || S.qd !== q) return;
      q.busy = false;
      if (res.ok) { q.done = true; signedOk(res.outcome); return; }
      S.foot = { text: res.passkey ? App.signWords().none : res.reason };
      render();
    });
  }
  function questionDraft() {
    var q = S.qd, d = q.data, h = '';
    if (!d) {
      h = q.missing ? '<div class="nw-fail"><span class="dot attn"></span><span><b>That draft is not here.</b> <span class="t2">It is not on this laptop any more.</span></span></div>'
        : '<div class="acts nw-wait">' + SPIN + 'Reading the draft…</div>';
      return sgShell('', '<div class="np-h hd">Drafted question</div>' + h, '');
    }
    h = '<div class="np-h hd">' + (App.switchOn('talk') ? 'Drafted in Talk' : 'Drafted question') + '<span class="tag">Draft</span><span class="n">Nothing is made until you confirm it.</span></div>' +
      '<div class="note nw-bnote">' + esc(d.sentence || '') + '</div>' + (d.reason ? '<div class="note nw-bnote">Why: ' + esc(d.reason) + '</div>' : '') +
      qdLines(d).map(function (l) { return '<div class="srow">' + esc(l) + '</div>'; }).join('');
    var foot = footText({ text: 'Check the lines, then confirm it yourself.' }) + '<span class="grow"></span>' +
      '<span class="btn pri' + (q.busy ? ' off' : '') + '" data-nw="qd-confirm">' + (q.busy ? SPIN : '') + 'Confirm</span>';
    return sgShell('', h, foot);
  }

  function sgAccept(key) { S.sg.acc[key] = true; }
  function sgAll(ctx) {
    var m = model(ctx);
    if (!m.ready || m.first) return;
    m.top.forEach(function (id) { if (S.sg.sugOf[id]) sgAccept('p:' + id); });
    S.adds.forEach(function (a) { if (a.sug) sgAccept('n:' + a.key); });
  }
  function sgAgain() {
    var ctx = S.ctx, d = S.sg && S.sg.data;
    if (!d || !ctx || !ctx.ver) return;
    S.sg.again = null;
    App.post('/api/suggestions', { pasted: d.pasted, version: ctx.ver.id }).then(function (r) {
      if (!S) return;
      if (r.status === 202 && r.body && r.body.id) { App.go('#/new/suggested/' + encodeURIComponent(r.body.id)); return; }
      S.sg.again = (r.body && r.body.reason) || 'The server answered ' + r.status + '.';
      render();
    }, function () { if (S) { S.sg.again = 'The server could not be reached.'; render(); } });
  }
  // ---- drawing, step 2: everything is read from the statement text ----
  function parseStatement() { return JSON.parse(S.draft.statement); }
  function split(entry, n) {   // "a|b|c" cut at the first n-1 bars, the rest kept whole
    var parts = [], rest = String(entry);
    for (var i = 0; i < n - 1; i++) {
      var at = rest.indexOf('|');
      if (at < 0) { parts.push(rest); rest = ''; } else { parts.push(rest.slice(0, at)); rest = rest.slice(at + 1); }
    }
    parts.push(rest);
    return parts;
  }
  function previewGroups(ctx) {
    var kinds = [['stop', 'stop', 'Will stop'], ['warned', 'warning', 'Will be warned'], ['go', 'carry on', 'Will carry on']];
    var agents = (S.preview && S.preview.agents) || [], helpers = (ctx.helpers && ctx.helpers.helpers) || [];
    function rec(a) { return helpers.filter(function (x) { return x.id === a.id; })[0] || null; }
    var h = '<div class="gapv"></div><div class="hd">On confirming<span class="n"></span></div><div style="height:4px"></div>' +
      '<div style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));column-gap:24px">';
    var stopped = [];
    kinds.forEach(function (k) {
      var rows = agents.filter(function (a) { return a.answer === k[1]; })
        .sort(function (x, y) { return String(x.name).localeCompare(String(y.name), undefined, { numeric: true }); });
      if (k[0] === 'stop') stopped = rows;
      h += '<div><div class="pvh"><span class="dot ' + k[0] + '"></span>' + k[2] + '<span class="n">' + rows.length + '</span></div>';
      rows.forEach(function (a) {
        var r = rec(a);
        h += '<div class="pv">' + U.avatar((r && U.helperLetter(r)) || U.first(a.name)) + '<b>' + esc(a.name) + '</b>' +
          '<span class="o">' + (r && U.isMine(r) ? 'yours' : '') + '</span></div>';
      });
      h += '</div>';
    });
    h += '</div>';
    if (stopped.length) {
      var owners = [];
      stopped.forEach(function (a) { var r = rec(a), o = r && U.ownerOf(r); if (o && owners.indexOf(U.personName(o)) < 0) owners.push(U.personName(o)); });
      var every = stopped.every(function (a) { var r = rec(a); return r && U.ownerOf(r); });
      h += '<div class="note" style="margin-top:8px">A stopped helper pauses. Nothing is deleted.' +
        (every ? ' ' + esc(list(owners)) + (owners.length === 1 ? ' sees why on their laptop.' : ' see why on their laptops.') : '') + '</div>';
    }
    return h;
  }

  // What the cut would do to the demo steps (docs/demo-check.md), read from the answer's `breaks`:
  // { break: [{ number, text, reasons: [{ part, within, needed, via, cut_part, nested }] }],
  //   run_again: [{ number, text, dropped: [{ part, how, cut_part, nested }] }], already_broken: [{ number, text }] }.
  // Every name and text comes from the graph, so it is only ever set as text. Nothing here stops the signing.
  function q(p) { return '\u201c' + esc(p && (p.title || p.id) || '') + '\u201d'; }
  function dropState(r) { return r.cut_part && r.nested ? 'dropped with ' + q(r.cut_part) : r.cut_part ? 'dropped' : 'not kept'; }
  function reasonText(r) {   // one sentence: which part, and why it is gone
    var origin = r.within ? q(r.within) + ' (nested under the step\u2019s part ' + q(r.part) + ')' : q(r.part);
    if (r.needed) {
      var via = (r.via || []).length ? ', through ' + r.via.map(q).join(', ') : '';
      return origin + ' needs ' + q(r.needed) + via + ', which is ' + dropState(r) + '.';
    }
    return origin + ' is ' + dropState(r) + '.';
  }
  var HOW = { 'part': 'the step\u2019s part', 'nested under a part': 'nested under the step\u2019s part',
    'needed': 'a part the step needs', 'nested under a needed part': 'nested under a part the step needs',
    'needed by a part nested under a needed part': 'needed by a part nested under a part the step needs' };
  function againText(d) {
    return q(d.part) + ' (' + (HOW[d.how] || esc(d.how)) + ') is ' + dropState(d) + '.';
  }
  function stepRows(steps, why) {   // a step's number and text, then one line for each reason
    return steps.map(function (st) {
      return '<div class="nw-bk"><div class="nw-bh"><span class="tag">' + esc(st.number) + '</span><span class="nw-bt">' + esc(st.text) + '</span></div>' +
        why(st).map(function (t) { return '<div class="nw-bw">' + t + '</div>'; }).join('') + '</div>';
    }).join('');
  }
  function noteHtml(note) { return note ? '<div class="note nw-bn nw-quiet">' + esc(note) + '</div>' : ''; }
  function breaksHtml(b, note) {
    if (!b) return noteHtml(note);
    var br = b['break'] || [], again = b.run_again || [], already = b.already_broken || [];
    var h = '<div class="gapv"></div><div class="hd nw-loud"><span class="dot stop"></span>This cut breaks<span class="n">' + br.length + '</span></div>';
    h += br.length ? stepRows(br, function (st) { return (st.reasons || []).map(reasonText); })
      : '<div class="note nw-bn">No demo step is broken by this change.</div>';
    if (again.length) {
      h += '<div class="gapv"></div><div class="hd nw-quiet">It sends back to run it again<span class="n">' + again.length + '</span></div>' +
        stepRows(again, function (st) { return (st.dropped || []).map(againText); });
    }
    if (already.length) {
      h += '<div class="gapv"></div><div class="hd nw-quiet">Already broken<span class="n">' + already.length + '</span></div>' +
        stepRows(already, function () { return []; });
    }
    return h + noteHtml(note);
  }

  function step2(ctx) {
    var st;
    try { st = parseStatement(); } catch (e) { return '<div class="nw-wrap"><div class="np"><div class="np-r nw-r"><div class="note">The statement could not be read.</div></div></div></div>'; }
    var m = model(ctx);
    var prev = null;
    ctx.versions.forEach(function (v) { if (v.id === st.replaces) prev = v; });
    var idea = st.idea_title || (prev && prev.idea) || (ctx.ver && ctx.ver.idea) || '';
    var addTitle = {};
    (st.adds || []).forEach(function (a) { var p = split(a, 3); addTitle[p[0]] = p[2]; });
    var oldNote = {}, oldName = {};
    ((prev && prev.part_notes) || []).forEach(function (n) { oldNote[n.part] = n.text; oldName[n.part] = n.name; });
    function nameOf(id) { return addTitle[id] || oldName[id] || (m.ready && !m.first && m.nameOf(id)) || id; }

    var goes = st.goes || [], dropNames = [];
    var fits = m.ready && !m.first && m.ver.id === st.replaces;   // the data still describes the version the statement replaces
    var order = fits ? m.order.slice() : [];
    (st.adds || []).forEach(function (a) { order.push(split(a, 3)[0]); });
    function rank(id) { var i = order.indexOf(id); return i < 0 ? 1e6 : i; }
    function inListOrder(rows, idOf) {   // the parts list's order; what the list does not hold keeps the statement's order
      return rows.map(function (r, i) { return { r: r, k: rank(idOf(r)) * 1e3 + i }; })
        .sort(function (x, y) { return x.k - y.k; }).map(function (x) { return x.r; });
    }
    if (fits) {
      var gone = droppedSet(m, goes);
      m.order.forEach(function (id) { if (gone[id]) dropNames.push(m.nameOf(id)); });   // a parent, then what is nested under it
      goes.forEach(function (id) { if (m.live.indexOf(id) < 0) dropNames.push(nameOf(id)); });
    } else {
      goes.forEach(function (id) { dropNames.push(nameOf(id)); });
    }
    var newNames = (st.adds || []).map(function (a) { return split(a, 3)[2]; });
    var nKept = fits ? m.live.length - Object.keys(droppedSet(m, goes)).length : (st.stays || []).length;
    function names(list) {   // each name's own span holds its comma, so none is cut off from its name
      return list.map(function (t, i) {
        return '<span class="nw-cut" title="' + esc(t) + '">' + esc(t) + (i < list.length - 1 ? ',' : '') + '</span>';
      }).join(' ');
    }

    var ai = aiMarks(st), nAi = Object.keys(ai).length;
    function mk(key) { return ai[key] ? aiMark() : ''; }
    var h = '<div class="nw-wrap"><div class="np"><div class="np-r nw-r nw-main"><div class="np-h hd">You are about to confirm</div>';
    if (nAi) h += '<div class="note nw-bnote nw-aihead">' + nAi + (nAi === 1 ? ' line was' : ' lines were') + ' written by the AI and not changed: read ' + (nAi === 1 ? 'it' : 'them') + ' before you confirm.</div>';
    h += '<div class="field" style="padding-top:0;padding-bottom:6px">' + esc(st.sentence) + mk('sentence') + '</div>';
    if (st.idea_title) h += '<div class="s12 t2 nw-kv"><span class="t3">Name</span><span>' + esc(st.idea_title) + '</span></div>';
    if (nonEmpty(st.reason)) h += '<div class="s12 t2 nw-kv"><span class="t3">Why</span><span>' + esc(st.reason) + mk('reason') + '</span></div>';
    var sum = [];
    if (dropNames.length) sum.push('<span class="k red">Dropped</span>' + names(dropNames));
    if (newNames.length) sum.push('<span class="k acc">New</span>' + names(newNames));
    if (nKept) sum.push('<span class="k">' + nKept + ' kept</span>');
    if (sum.length) h += '<div class="sum" style="margin-top:0">' + sum.join('<span class="gap"></span>') + '</div>';
    if (nonEmpty(st.product)) {
      h += '<div class="s12 t2" style="margin-top:10px">' + esc(idea) + ' becomes: <span style="color:var(--text)">' + esc(st.product) + '</span>' + mk('product') + '</div>';
    }
    if (S.preview) h += previewGroups(ctx);
    h += breaksHtml(S.breaks, S.breaksNote);
    var rows = '';
    inListOrder((st.part_notes || []).map(function (n) { return split(n, 2); }), function (p) { return p[0]; }).forEach(function (p) {
      if (oldNote[p[0]] !== p[1]) rows += '<div class="acts" style="gap:8px"><span class="tag">Note</span><span class="s12 t2">' + esc(nameOf(p[0]) + ': ' + p[1]) + '</span>' + mk('note:' + p[0]) + '</div>';
    });
    // a kept part that had a description in the replaced version and has none in the statement
    var noted = {};
    (st.part_notes || []).forEach(function (n) { noted[split(n, 2)[0]] = true; });
    var keptIds = fits ? m.order.filter(function (id) { return !droppedSet(m, goes)[id]; }) : (st.stays || []);
    inListOrder(keptIds.filter(function (id) { return oldNote[id] != null && !noted[id]; }), function (id) { return id; }).forEach(function (id) {
      rows += '<div class="acts" style="gap:8px"><span class="tag">Note</span><span class="s12 t2">' + esc(nameOf(id)) + ': no description</span></div>';
    });
    inListOrder((st.drop_reasons || []).map(function (d) { return split(d, 3); }), function (p) { return p[0]; }).forEach(function (p) {
      rows += '<div class="acts" style="gap:8px"><span class="tag nw-cut" title="' + esc(nameOf(p[0])) + '">' + esc(nameOf(p[0])) + '</span><span class="s12 t2">' + esc(p[1]) +
        (nonEmpty(p[2]) ? ' The team said: ' + esc(p[2]) : '') + '</span>' + mk('dw:' + p[0]) + '</div>';
    });
    (st.adds || []).forEach(function (a) {
      var p = split(a, 3);
      if (ai['add:' + p[0]]) rows += '<div class="acts" style="gap:8px"><span class="tag">New</span><span class="s12 t2">' + esc(p[2]) + '</span>' + aiMark() + '</div>';
    });
    (st.needs || []).map(function (n) { return split(n, 2); }).forEach(function (p) {
      rows += '<div class="acts" style="gap:8px"><span class="tag">Needs</span><span class="s12 t2">' + esc(nameOf(p[0]) + ' needs ' + nameOf(p[1])) + '</span></div>';
    });
    if (rows) h += '<div class="gapv"></div><div class="nw-notes">' + rows + '</div>';
    h += basedReview(st, ai);
    h += cutCards(st);
    if (S.pk && S.pk.open) h += passkeyPanel();
    h += '</div></div>';
    var name = U.personName(ctx.person || st.person);
    var blocked = githubInBrowser();
    h += '<div class="np-f">' + footText(blocked ? { text: App.BROWSER_GITHUB, cls: 'nw-warn' } : !ctx.person && App.noConfirmLine() ? { text: App.noConfirmLine(), cls: 'nw-warn' } : { text: 'Confirmed changes can’t be edited, only replaced.', cls: 't2' }) + '<span class="grow"></span>' +
      (ctx.person && !(S.pass && S.pass.state === 'github') ? '<span class="btn sm ghost" data-nw="pk-open">Make a passkey for this laptop</span>' : '') +
      '<span class="btn ghost" data-nw="back">Back<kbd>Esc</kbd></span>' +
      '<span class="btn pri' + (S.working || blocked ? ' off' : '') + '" data-nw="sign">' + (S.working ? SPIN : '') + 'Confirm as ' + esc(name) +
      '<kbd>⌘</kbd><kbd>⇧</kbd><kbd>↵</kbd></span></div></div>';
    return h;
  }

  // a person admitted with GitHub confirms in the desktop app; a plain browser cannot sign for them
  function githubInBrowser() { return !!(S && S.pass && S.pass.state === 'github') && !App.inDesktop(); }

  // Step 1, before anything else, while the person has no admitted passkey (GET /api/passkey, polled while the screen is open).
  // The page only shows the state: the owner (or the start command) makes and installs the slip.
  function passkeyFirst(ctx) {
    var a = S.pass;
    if (!ctx.person || !a) return '';
    if (a.state === 'github') {   // admitted with GitHub: no passkey to make; a browser says where to confirm
      return App.inDesktop() ? '' : '<div class="note nw-warn">' + esc(App.signWords().none) + '</div>';
    }
    if (a.state === 'admitted') {
      return S.admittedNow ? '<div class="acts nw-adm"><span class="dot go"></span><span class="s12 t2">Your passkey is admitted. Write the change below and confirm it.</span></div>' : '';
    }
    var p = S.pk || {}, h = '<div class="nw-pk nw-pk1"><div class="lbl">Make a passkey for this laptop</div><div class="nw-pkbody">';
    // with a fingerprint to show, the why sits under the compare line and is the same size as it (s12)
    var withFp = a.state === 'waiting' && p.mine && p.mine.fingerprint;
    var intro = '<div class="' + (withFp ? 's12 t2' : 't2') + '">Changes on this laptop are confirmed with your passkey. You unlock it with your fingerprint, device password or PIN.</div>';
    if (!withFp) h += intro;   // with a fingerprint to show, that comes first
    if (a.state === 'waiting') {
      var mine = p.mine ? p.mine.fingerprint : '', who = esc(U.personName(ctx.person));
      if (mine) {
        // the one fingerprint shown as the person's is the one this page worked out from the key it made; the server's is only compared
        h += '<div class="s12 t3">Your passkey’s fingerprint, ' + who + '</div><div class="nw-fp">' + esc(mine) + '</div>';
        if (a.fingerprint && sameFp(a.fingerprint, mine)) {
          h += '<div class="acts"><span class="dot attn"></span><span class="t2">Waiting to be admitted. This page checks again every couple of seconds.</span></div>';
        } else if (a.fingerprint) {
          h += '<div class="note nw-warn">Another request for ' + who + ' arrived, with the fingerprint <b>' + esc(a.fingerprint) + '</b>. It is not the key this page made. ' +
            'Do not answer yes to it on the terminal; if the terminal lists more than one request, type the first four characters of the fingerprint above.</div>';
        }
        h += '<div class="s12 t2">If you started the kit with the start command, your terminal shows the fingerprint of the request it finds and asks you to compare it with the one above. If it lists more than one request, it asks for the first four characters of the one above.</div>';
        h += intro;
        if (p.result && p.result.owner_commands) {
          h += '<details class="nw-team"' + (S.teamOpen ? ' open' : '') + '><summary data-nw="team-toggle">On a team, the owner admits you with three commands.</summary>';
          p.result.owner_commands.forEach(function (c) { h += '<div class="nw-code">' + esc(c) + '</div>'; });
          h += '<div class="s12 t2">The owner runs the first command once on this laptop, the second once where the owner key is, and the third on every laptop, then restarts All-Nighter on each; then you can confirm.</div></details>';
        }
      } else {
        h += '<div class="note nw-warn">This page cannot show which key is yours: it did not make one in this visit (for example, it was reloaded), and a fingerprint from the server could belong to anyone’s request. Make a passkey again here, and compare the fingerprint this page then shows.</div>';
        h += '<span class="btn sm' + (p.working ? ' off' : '') + '" data-nw="pk-make">' + (p.working ? SPIN : '') + 'Make a passkey</span>';
      }
    } else {
      if (a.slip_origin) h += '<div class="s12 t2">The passkey you were admitted with was made for a different address than the one this page is opened from, so it cannot confirm changes here. Make a new passkey on this page.</div>';
      h += '<span class="btn sm' + (p.working ? ' off' : '') + '" data-nw="pk-make">' + (p.working ? SPIN : '') + 'Make a passkey</span>';
    }
    if (p.error) h += '<div class="note nw-warn">' + esc(p.error) + '</div>';
    return h + '</div></div>';
  }
  function sameFp(x, y) { return String(x).replace(/\s+/g, '').toLowerCase() === String(y).replace(/\s+/g, '').toLowerCase(); }
  // the fingerprint of a public key, worked out here as passkeys.key_fingerprint does: the first 16 hex characters of the
  // SHA-256 of the SubjectPublicKeyInfo, in four groups of four
  function fingerprintOf(spki) {
    return crypto.subtle.digest('SHA-256', spki).then(function (d) {
      var hex = Array.prototype.map.call(new Uint8Array(d), function (b) { return (b < 16 ? '0' : '') + b.toString(16); }).join('').slice(0, 16);
      return hex.replace(/(.{4})(?=.)/g, '$1 ');
    });
  }
  function onPasskey(j) {
    if (!S || !j || typeof j.state !== 'string') return;
    if (S.pass && S.pass.state !== 'admitted' && j.state === 'admitted') S.admittedNow = true;
    S.pass = j;
  }

  function passkeyPanel() {
    var p = S.pk, h = '<div class="gapv"></div><div class="box nw-pk"><div class="lbl">Make a passkey for this laptop</div><div class="nw-pkbody">';
    if (p.result) {
      h += '<div class="s12 t2">Fingerprint: <b>' + esc(p.mine ? p.mine.fingerprint : '') + '</b></div>';
      (p.result.owner_commands || []).forEach(function (c) { h += '<div class="nw-code">' + esc(c) + '</div>'; });
      h += '<div class="s12 t2">The owner runs the first command once on this laptop, the second once where the owner key is, and the third on every laptop, then restarts All-Nighter on each; then you can confirm.</div>';
    } else {
      h += '<span class="btn sm' + (p.working ? ' off' : '') + '" data-nw="pk-make">' + (p.working ? SPIN : '') + 'Make a passkey</span>';
    }
    if (p.error) h += '<div class="note nw-warn">' + esc(p.error) + '</div>';
    return h + '</div></div>';
  }

  // ---- doing things ----
  function render() { App.redraw(); }

  function refuse(r) { S.foot = why(r); }
  function signedOk(body) {   // the screen goes to the graph; a block turns into one settled line
    if (!S.cb) { App.go('#/graph'); return; }
    S.working = false;
    S.cb.settled = { id: (body && body.id) || (S.draft && S.draft.id) || (S.qd && S.qd.id) || '' };
    render();
  }

  function review() {
    var ctx = S.ctx;
    if (S.busy || S.step !== 1 || !ctx) return;
    var m = model(ctx);
    if (!m.ready) return;
    if (S.sg && !sgCurrent(ctx)) return;   // nothing is signed from a suggestion that is out of date, empty or still being written
    if (m.first && !nonEmpty(S.name)) { S.foot = { text: 'Give the idea a name' }; return render(); }
    if (!nonEmpty(S.sentence)) { S.foot = { text: 'Say the change in one sentence' }; return render(); }
    if (!m.first && !nonEmpty(S.reason)) { S.foot = { text: 'Say why' }; return render(); }
    S.busy = true; S.foot = null;
    render();
    var made = null;
    App.post('/api/drafts', fields(m)).then(function (r) {
      if (!S) return null;
      if (r.status !== 201 || !r.body || !r.body.id) { refuse(r); return null; }
      made = { id: r.body.id, statement: r.body.statement };
      if (m.first) return { status: 200, body: { preview: null } };
      return App.post('/api/drafts/' + encodeURIComponent(made.id) + '/preview', {}).then(function (p) {
        if (!S) return null;
        if (p.status !== 200 || !p.body || !p.body.preview) { refuse(p); return null; }
        return p;
      });
    }).then(function (p) {
      if (p && S) { S.draft = made; S.preview = p.body.preview; S.breaks = breaksOf(p.body); S.breaksNote = noteOf(p.body); S.step = 2; S.foot = null; if (S.sg) sgAll(ctx); }
    }, function () {
      if (S) S.foot = { text: 'The server could not be reached.' };
    }).then(function () { if (S) { S.busy = false; render(); } });
  }

  function breaksOf(body) {   // the cut's read of the demo steps: next to the preview in the answer, or inside it; null with no demo steps
    var b = body && body.breaks !== undefined ? body.breaks : body && body.preview ? body.preview.breaks : null;
    return b && typeof b === 'object' ? b : null;
  }

  function noteOf(body) {   // the one plain line the answer gives beside the cut's read, or ''
    return body && typeof body.breaks_note === 'string' ? body.breaks_note : '';
  }

  function back() { S.step = 1; S.foot = null; render(); }

  function discard() {
    if (typeof history !== 'undefined' && history.length > 1) history.back(); else App.go('#/product');
  }

  function digest(text) {
    return crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  }

  function sign() {
    var ctx = S.ctx;
    if (S.working || (!S.cb && S.step !== 2) || !S.draft || !ctx) return;
    if (githubInBrowser()) { S.foot = { text: App.BROWSER_GITHUB }; render(); return; }
    var text = S.draft.statement, id = encodeURIComponent(S.draft.id), got = null;
    S.working = true; S.foot = null;
    render();
    if (App.inDesktop()) {   // the desktop app confirms in its own dialog (App.signDraft)
      App.signDraft(S.draft.id, text).then(function (res) {
        if (!S) return;
        if (res.ok) { signedOk(res.outcome); return; }
        S.foot = { text: res.reason };
        S.working = false; render();
      });
      return;
    }
    App.post('/api/drafts/' + id + '/challenge', {}).then(function (r) {
      if (!S) return null;
      if (r.status !== 200 || !r.body || !r.body.challenge) {
        refuse(r);
        if (/person slip/i.test(String(r.body && r.body.reason))) { S.pk = S.pk || { open: true, working: false, result: null, error: null }; S.pk.open = true; }
        return null;
      }
      got = r.body;
      if (got.statement !== text) { S.foot = { text: 'Not confirmed: the server’s statement is not the one shown.' }; return null; }
      return digest(text).then(function (hash) {
        if (b64u(hash) !== got.challenge) { S.foot = { text: 'Not confirmed: the statement does not match its fingerprint.' }; return null; }
        if (typeof navigator === 'undefined' || !navigator.credentials) { S.foot = { text: 'Not confirmed: this browser cannot use a passkey here.' }; return null; }
        return navigator.credentials.get({ publicKey: {
          rpId: 'localhost', challenge: hash, userVerification: 'required',
          allowCredentials: [{ type: 'public-key', id: unb64u(got.credential) }]
        } }).then(function (cred) {
          var a = cred.response;
          return App.post('/api/drafts/' + id + '/sign', { statement: text, assertion: {
            authenticator_data: b64u(a.authenticatorData), client_data_json: b64u(a.clientDataJSON), signature: b64u(a.signature)
          } });
        }, function (e) {
          if (!S) return null;
          S.foot = { text: e && e.name === 'NotAllowedError' ? 'Not confirmed: the passkey was not used.' : 'Not confirmed: ' + (e && e.message ? e.message : 'the passkey was not used.') };
          return null;
        });
      });
    }).then(function (r) {
      if (!r || !S) return;
      if (r.status === 200 && r.body && r.body.ok) { signedOk(r.body); return; }
      refuse(r);
    }, function (e) {
      if (S) S.foot = { text: 'Not confirmed: ' + (e && e.message ? e.message : 'the server could not be reached.') };
    }).then(function () { if (S) { S.working = false; render(); } });
  }

  function makePasskey() {
    var ctx = S.ctx;
    if (!ctx || !ctx.person || !S.pk || S.pk.working) return;
    S.pk.working = true; S.pk.error = null;
    render();
    var pk = S.pk, fail = function (msg) { pk.error = msg; };
    var done = function () { pk.working = false; if (S) render(); };
    if (typeof navigator === 'undefined' || !navigator.credentials) {
      fail('This browser cannot make a passkey here.'); return done();
    }
    navigator.credentials.create({ publicKey: {
      rp: { id: 'localhost', name: 'All-Nighter' },
      user: { id: crypto.getRandomValues(new Uint8Array(16)), name: ctx.person, displayName: U.personName(ctx.person) },
      challenge: crypto.getRandomValues(new Uint8Array(32)),
      pubKeyCredParams: [{ type: 'public-key', alg: -7 }],
      authenticatorSelection: { userVerification: 'required' },
      attestation: 'none'
    } }).then(function (cred) {
      var spki = cred.response.getPublicKey();
      if (!spki) { fail('The browser gave no public key.'); return null; }
      return fingerprintOf(spki).then(function (mine) {
        return App.post('/api/admission', { name: ctx.person, passkey: b64u(spki), credential: b64u(cred.rawId), origin: location.origin })
          .then(function (r) {
            if (r.status !== 200 || !r.body || !r.body.ok) { fail(why(r).text); return null; }
            pk.result = r.body; pk.mine = { fingerprint: mine };
            if (r.body.fingerprint !== mine) fail('The server reports a different fingerprint for the key this page made. Trust the one shown here.');
            if (S && S.pass && S.pass.state === 'none') S.pass = Object.assign({}, S.pass, { state: 'waiting', fingerprint: mine });
          });
      });
    }, function (e) { fail('No passkey was made: ' + (e && e.message ? e.message : 'it was not used.')); })
      .then(done, function () { fail('The server could not be reached.'); done(); });
  }

  // ---- events (on the document, so the top bar and the foot are covered) ----
  function closestOf(t, sel) { return t && t.closest ? t.closest(sel) : null; }
  function onDocClick(e) {   // the top bar is outside the screen's container
    var n = closestOf(e.target, '[data-nw]');
    if (n && S && n.getAttribute('data-nw') === 'discard') discard();
  }
  function onClick(e) {
    if (S && S.jc && S.jc.click(e)) return;
    var n = closestOf(e.target, '[data-nw]');
    if (!n || !S) return;
    var a = n.getAttribute('data-nw'), id = n.getAttribute('data-id');
    if (a === 'keep') { delete S.drops[id]; render(); }
    else if (a === 'drop') { S.drops[id] = true; render(); }
    else if (a === 'based') { S.based[id] = !S.based[id]; S.ai.touched['b:' + id] = true; render(); }
    else if (a === 'need-open') { S.needOpen[id] = !S.needOpen[id]; render(); }
    else if (a === 'need') { toggleNeed(id, n.getAttribute('data-to')); render(); }
    else if (a === 'add') { S.adds.push({ key: S.nextKey++, title: '', desc: '' }); render(); }
    else if (a === 'rm') {
      var key = Number(n.getAttribute('data-key'));
      S.adds = S.adds.filter(function (x) { return x.key !== key; }); render();
    }
    else if (a === 'sg-stays' || a === 'sg-goes') { delete S.drops[id]; if (a === 'sg-goes') S.drops[id] = true; sgAccept('p:' + id); render(); }
    else if (a === 'sg-acc-new') { sgAccept('n:' + n.getAttribute('data-key')); render(); }
    else if (a === 'sg-all') { sgAll(S.ctx); render(); }
    else if (a === 'sg-again') sgAgain();
    else if (a === 'sg-self') App.go('#/new');
    else if (a === 'qd-confirm') qdConfirm();
    else if (a === 'review') review();
    else if (a === 'discard') discard();
    else if (a === 'back') back();
    else if (a === 'sign') sign();
    else if (a === 'team-toggle') { S.teamOpen = !S.teamOpen; render(); }
    else if (a === 'pk-open') { S.pk = S.pk && S.pk.open ? null : { open: true, working: false, result: null, error: null }; render(); }
    else if (a === 'pk-make') { S.pk = S.pk || { open: false, working: false, result: null, error: null }; makePasskey(); }
  }
  function onInput(e) {
    if (S && S.jc && S.jc.input(e)) return;
    var t = e.target, f = t && t.getAttribute ? t.getAttribute('data-f') : null;
    if (f == null || !S) return;
    var v = oneLine(t.value);
    if (f === 'name') S.name = v;
    else if (f === 'sentence') S.sentence = v;
    else if (f === 'reason') S.reason = v;
    else if (f === 'product') S.product = v;
    else if (f.indexOf('dw:') === 0) S.dropWhy[f.slice(3)] = v;
    else if (f.indexOf('at:') === 0 || f.indexOf('ad:') === 0) {
      var key = Number(f.slice(3));
      S.adds.forEach(function (x) { if (x.key === key) x[f.slice(0, 2) === 'at' ? 'title' : 'desc'] = v; });
    }
    S.ai.touched[f] = true;
    if (S.foot) S.foot = null;
    render();
  }
  function onKey(e) {
    if (!S) return;
    if (closestOf(e.target, '.cb')) return;   // a change block in Talk's list or dock has its own keys
    var t = e.target, isField = t && t.getAttribute && t.getAttribute('data-f') != null;
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
      if (e.preventDefault) e.preventDefault();
      if (S.step === 1 && !e.shiftKey) review();
      else if (S.step === 2 && e.shiftKey) sign();
    } else if (e.key === 'Enter' && isField && t.tagName === 'TEXTAREA') {
      if (e.preventDefault) e.preventDefault();   // a statement holds no line break
    } else if (e.key === 'Escape') {
      if (S.step === 1) discard(); else back();
    }
  }

  // The server answers 503 to /api/passkey without a person, so it is asked only once the page knows the person
  // (the copy's answer can arrive after the screen is mounted).
  function watchPasskey(ctx) {
    if (!S || (S.pw && !S.pw.stopped) || !ctx.person) return;
    S.pw = App.watch('/api/passkey', 2000, onPasskey);
    S.pass = S.pw.last() || S.pass;
  }

  // ---- the change block (App.changeBlock): one change, made inside Talk's conversation ----
  // The same fields, the same server asks and the same passkey steps as the screen above, drawn as one card. Every block has its
  // own state (made by fresh()) and its own persistent element; Talk calls attach after each redraw of its list.
  var blocks = {};       // key -> the block's state; S.cb holds its element and its own parts
  var blockKeys = false; // the document's key listener is added once
  var TYPING_MS = 1000;

  function plainAddress(h) {   // an address without its query or last slash, and with its escapes read
    h = String(h || '').split('?')[0].replace(/\/+$/, '');
    try { return decodeURIComponent(h); } catch (e) { return h; }
  }
  function handAddress(key) { return '#/talk/change' + (key ? '/' + key : ''); }
  function handOpen() {   // this block was opened by hand: the address is exactly #/talk/change, or #/talk/change/<its own key>
    return typeof location !== 'undefined' && !!S && !!S.cb && plainAddress(location.hash) === plainAddress(handAddress(S.cb.key));
  }
  function cbEmpty() {
    return !nonEmpty(S.sentence) && !nonEmpty(S.reason) && !nonEmpty(S.name) && !titledAdds().length && !Object.keys(S.drops).length;
  }
  function cbSigNow() {   // the fields as they are now, in the form the draft was made from; null when they cannot be drafted
    var m = S.ctx ? model(S.ctx) : null;
    return m && m.ready && cbFieldsOk(m) ? JSON.stringify(fields(m)) : null;
  }
  function cbReady() {   // the draft and its preview are for exactly the fields on show
    var now = cbSigNow();
    return !!S.draft && now !== null && S.cb.ready === now && !S.busy && !S.working;
  }
  function cbNeedsPasskey(ctx) {   // the passkey panel stands in place of Confirm
    var a = S.pass;
    if (!ctx.person || !a) return false;
    if (a.state === 'admitted') return false;
    if (a.state === 'github') return !App.inDesktop();
    return true;
  }
  function cbFieldsOk(m) {
    if (m.first && !nonEmpty(S.name)) return false;
    return nonEmpty(S.sentence) && (m.first || nonEmpty(S.reason));
  }

  // The draft and its preview are made by themselves once the sentence and the why are filled and the person is not typing;
  // a change to any field after that drops the old draft and makes a new one.
  function autoDraft() {
    var ctx = S.ctx, b = S.cb;
    if (!ctx || b.settled || S.qd || b.pending || !b.el.parentNode) return;   // a block that is not in the page makes no draft
    var m = model(ctx);
    if (!m.ready || (S.sg && !sgCurrent(ctx))) return;
    if (!cbFieldsOk(m)) {
      if (b.sig !== null) { b.seq++; b.sig = null; b.ready = null; S.draft = null; S.preview = null; S.breaks = null; S.breaksNote = ''; S.busy = false; }
      return;
    }
    var f = fields(m), sig = JSON.stringify(f);
    if (sig === b.sig) return;
    b.sig = sig; b.ready = null; b.seq++;
    S.draft = null; S.preview = null; S.breaks = null; S.breaksNote = ''; S.busy = true; S.foot = null;
    var seq = b.seq, made = null;
    App.post('/api/drafts', f).then(function (r) {
      if (!S || b.seq !== seq) return null;
      if (r.status !== 201 || !r.body || !r.body.id) { refuse(r); return null; }
      made = { id: r.body.id, statement: r.body.statement };
      if (m.first) return { status: 200, body: { preview: null } };
      return App.post('/api/drafts/' + encodeURIComponent(made.id) + '/preview', {}).then(function (p) {
        if (!S || b.seq !== seq) return null;
        if (p.status !== 200 || !p.body || !p.body.preview) { refuse(p); return null; }
        return p;
      });
    }).then(function (p) {
      if (p && S && b.seq === seq) {
        S.draft = made; S.preview = p.body.preview; S.breaks = breaksOf(p.body); S.breaksNote = noteOf(p.body); S.foot = null; b.ready = sig;
        if (S.sg) sgAll(ctx);
      }
    }, function () {
      if (S && b.seq === seq) S.foot = { text: 'The server could not be reached.' };
    }).then(function () { if (S && b.seq === seq) { S.busy = false; render(); } });
  }
  function cbAfter() { autoDraft(); render(); }

  // ---- drawing ----
  function cbLink(act, text, extra) { return '<span class="cb-link" role="link" tabindex="0" data-nw="' + act + '"' + (extra || '') + '>' + esc(text) + '</span>'; }
  function cbClose() { return handOpen() ? cbLink('cb-close', 'Close') : ''; }
  function cbQuiet(text) { return '<div class="cb-quiet">' + esc(text) + '</div>' + (handOpen() ? '<div class="cb-foot">' + cbClose() + '</div>' : ''); }
  function cbAi(key, shown) { return aiLine(key, shown) ? '<div class="cb-ai">' + aiMark() + '</div>' : ''; }
  function cbRow(label, inner, cls) { return '<div class="cb-r' + (cls ? ' ' + cls : '') + '"><div class="cb-k">' + label + '</div><div class="cb-v">' + inner + '</div></div>'; }

  function cbGate(ctx, m) {   // the one quiet line a suggestion, plan or draft shows while it cannot be confirmed; '' when the form shows
    if (S.sg) {
      var d = S.sg.data;
      if (!d) return cbQuiet(S.sg.missing ? 'No suggestion was found.' : 'Reading the draft.');   // stand-in words (picks page)
      if (d.status === 'writing') return cbQuiet('Writing the change.');   // stand-in words (picks page)
      if (d.status === 'failed') return cbQuiet('No change could be written. ' + sentence(d.reason));   // stand-in words (picks page)
      if (sgNoFit(d)) return cbQuiet(sentence(d.suggestion.why_not));
      if (!sgCurrent(ctx)) return cbQuiet('A newer version replaced this suggestion.');   // stand-in words (picks page)
    }
    if (S.pl) {
      var x = S.pl.data;
      if (!x) return cbQuiet(S.pl.missing ? 'That plan is not on this laptop.' : 'Reading the plan.');   // stand-in words (picks page)
      if (x.status === 'writing') return cbQuiet('Writing the plan.');   // stand-in words (picks page)
      if (x.status === 'failed') return cbQuiet('No plan could be written.');   // stand-in words (picks page)
      if (!planOf(x)) return cbQuiet('That is not a drafted plan.');   // stand-in words (picks page)
      if (ctx.ver) return cbQuiet('A newer version replaced this plan.');   // stand-in words (picks page)
    }
    if ((S.cr && S.cr.missing && crewActive()) || (S.jd && S.jd.missing && judgmentActive())) {
      return '<div class="cb-quiet">' + (S.cr ? crewLines() : judgmentLines()) + '</div>' + (handOpen() ? '<div class="cb-foot">' + cbClose() + '</div>' : '');
    }
    return '';
  }

  function cbParts(m) {
    var h = '<div class="cb-parts">';
    m.top.forEach(function (id) {
      var cut = !!S.drops[id];
      h += '<span class="cb-part' + (cut ? ' cut' : '') + '" role="checkbox" tabindex="0" aria-checked="' + (cut ? 'false' : 'true') + '" data-nw="cb-toggle" data-id="' + esc(id) + '">' + esc(m.nameOf(id)) + '</span>';
    });
    h += '</div>';
    return h + (m.top.length ? '<div class="cb-hint">Click a part to cut it. Click it again to keep it.</div>' : '');   // stand-in words (picks page)
  }
  function cbAdds() {
    return S.adds.map(function (a) {
      return '<div class="cb-add">' + field('at:' + a.key, a.title, 'Name of the part', 'input') + field('ad:' + a.key, a.desc, 'What it does', 'input') +   // stand-in words (picks page)
        cbLink('cb-rm', 'Remove', ' data-key="' + a.key + '"') + '</div>' + cbAi('at:' + a.key, a.title) + cbAi('ad:' + a.key, a.desc);
    }).join('');
  }
  function cbNeeds(m) {
    var b = S.cb, pairs = needPairs(m), names = {}, h = '';
    candidates(m).forEach(function (c) { names[c.ref] = c.name; });
    pairs.forEach(function (n) {
      h += '<div class="cb-need"><span>' + esc(names[n.from]) + ' needs ' + esc(names[n.to]) + '</span>' + cbLink('cb-needrm', 'Remove', ' data-id="' + esc(n.from) + '" data-to="' + esc(n.to) + '"') + '</div>';
    });
    if (b.needStep === 1) {
      h += '<div class="cb-pick"><span class="cb-hint">Pick the part that needs another.</span>' + candidates(m).map(function (c) {   // stand-in words (picks page)
        return '<span class="cb-opt" role="button" tabindex="0" data-nw="cb-needfrom" data-id="' + esc(c.ref) + '">' + esc(c.name) + '</span>';
      }).join('') + '</div>';
    } else if (b.needStep === 2) {
      h += '<div class="cb-pick"><span class="cb-hint">Pick the part it needs.</span>' + candidates(m).filter(function (c) {   // stand-in words (picks page)
        return c.ref !== b.needFrom && !inGraph(S.ctx, b.needFrom, c.ref);
      }).map(function (c) {
        return '<span class="cb-opt" role="button" tabindex="0" data-nw="cb-needto" data-id="' + esc(c.ref) + '">' + esc(c.name) + '</span>';
      }).join('') + '</div>';
    }
    return h;
  }
  function cbBased() {
    if (!S.cb.key) {   // the plain block: every research note is a quiet toggle, as the parts are; no notes (or research off): nothing
      var notes = researchNotes();
      if (!notes.length) return '';
      return cbRow('Based on', '<div class="cb-parts">' + notes.map(function (n) {
        var on = !!S.based[n.id];
        return '<span class="cb-bn' + (on ? ' on' : '') + '" role="checkbox" tabindex="0" aria-checked="' + (on ? 'true' : 'false') + '" data-nw="based" data-id="' + esc(n.id) + '" title="' + esc(n.summary || '') + '">' + esc(n.title) + '</span>';
      }).join('') + '</div><div class="cb-hint">Click the notes this change rests on.</div>');   // stand-in words (picks page)
    }
    var ids = basedIds();
    if (!ids.length) return '';
    var title = {};
    ((S.research && S.research.notes) || []).forEach(function (n) { if (n && n.id) title[n.id] = n.title; });
    return cbRow('Based on', ids.map(function (id) {
      return '<div class="cb-note"><span class="tag">Note</span><span>' + esc(title[id] || id) + '</span>' + (aiBased(id) ? aiMark() : '') + '</div>';
    }).join(''));
  }
  function cbCut(m) {   // "Before the cut": step 2's own reads of the preview, drawn from the draft's statement
    var b = S.cb;
    if (!S.draft || b.ready !== b.sig) return S.busy && cbFieldsOk(m) && !m.first ? '<div class="cb-quiet">Checking which demo steps this breaks.</div>' : '';   // stand-in words (picks page)
    var st = null, h = '';
    try { st = JSON.parse(S.draft.statement); } catch (e) { st = null; }
    if (S.preview) h += previewGroups(S.ctx);
    h += breaksHtml(S.breaks, S.breaksNote);
    if (h) h = '<div class="cb-lab">Before the cut</div>' + h;   // stand-in words (picks page)
    return (h ? '<div class="cb-cut">' + h + '</div>' : '') + cutCards(st);
  }

  function cbSettled(ctx) {
    var s = S.cb.settled, n = S.qd ? null : U.versionNumber(ctx.versions, s.id);
    var go = S.qd || !s.id ? '#/graph' : '#/change/' + encodeURIComponent(s.id);
    return '<div class="cb-done"><span class="dot go"></span><span>' + (S.qd ? 'Confirmed.' : 'Confirmed. ' + (n ? 'Version ' + n + ' is live.' : 'It is live.')) +   // stand-in words (picks page)
      '</span><span class="cb-link" role="link" tabindex="0" data-go="' + esc(go) + '">' + (S.qd ? 'See the graph' : 'See the change') + '</span></div>';   // stand-in words (picks page)
  }
  function cbQuestion() {
    var q = S.qd, d = q.data;
    if (!d) return cbQuiet(q.missing ? 'That draft is not here.' : 'Reading the draft.');   // stand-in words (picks page)
    var h = '<div class="nw-title"><span class="cb-s">' + esc(d.sentence || '') + '</span></div>';
    if (d.reason) h += cbRow('Why', esc(d.reason));
    h += qdLines(d).map(function (l) { return '<div class="cb-r"><div class="cb-v cb-line">' + esc(l) + '</div></div>'; }).join('');
    return h + '<div class="cb-foot">' + (S.foot ? footText({ text: '' }) : '<span class="cb-hint">Check the lines, then confirm it yourself.</span>') + '<span class="grow"></span>' + cbClose() +
      '<span class="btn pri' + (q.busy ? ' off' : '') + '" data-nw="qd-confirm">' + (q.busy ? SPIN : '') + 'Confirm</span></div>';
  }

  function blockHtml(ctx) {
    var b = S.cb;
    if (b.settled) return cbSettled(ctx);
    if (S.qd) return cbQuestion();
    var m = model(ctx);
    if (!m.ready) return cbQuiet('Reading the product.');   // stand-in words (picks page)
    var gate = cbGate(ctx, m);
    if (gate) return gate;
    var idea = m.first ? (nonEmpty(S.name) ? S.name.trim() : '') : m.ver.idea;
    var h = crewLines() + judgmentLines();
    h += '<div class="nw-title">' + field('sentence', S.sentence, 'Say the change in one sentence') + '</div>' + cbAi('sentence', S.sentence);
    if (m.first) h += cbRow('Name', field('name', S.name, 'Name the idea', 'input'));   // stand-in words (picks page)
    h += cbRow('Why', field('reason', S.reason, 'Say why') + cbAi('reason', S.reason));
    if (m.first || S.product != null) {
      h += cbRow(m.first ? 'What ' + (idea ? esc(idea) : 'it') + ' is' : 'What ' + esc(idea) + ' becomes', field('product', S.product != null ? S.product : '', '') + cbAi('product', S.product));
    }
    var parts = m.first ? '' : cbParts(m);
    parts += cbAdds();
    parts += '<div class="cb-links">' + cbLink('cb-add', 'Add a part') + (candidates(m).length > 1 ? cbLink('cb-need-add', b.needStep ? 'Cancel' : 'Add a need') : '') + '</div>';   // stand-in words (picks page)
    h += cbRow('Parts', parts);
    if (!m.first) {
      chosenGoes(m).forEach(function (id) {
        h += cbRow('Why ' + esc(m.nameOf(id)) + ' goes', field('dw:' + id, S.dropWhy[id] || '', 'Say why it goes', 'input') + cbAi('dw:' + id, S.dropWhy[id]), 'cb-sub');   // stand-in words (picks page)
      });
    }
    var needs = cbNeeds(m);
    if (needs) h += cbRow('Needs', needs);
    h += cbBased();
    h += cbCut(m);
    var hint = cbFieldsOk(m) ? '' : 'Add ' + (m.first ? 'a name, a sentence and a why' : 'a sentence and a why') + ' to confirm.';   // stand-in words (picks page)
    if (!ctx.person && App.noConfirmLine()) h += '<div class="cb-quiet cb-noperson">' + esc(App.noConfirmLine()) + '</div>';
    h += '<div class="cb-foot">';
    if (cbNeedsPasskey(ctx)) {
      h += '<div class="cb-pk">' + passkeyFirst(ctx) + '</div>' + cbClose();
    } else {
      h += (S.foot ? footText({ text: '' }) : hint ? '<span class="cb-hint">' + esc(hint) + '</span>' : '') + '<span class="grow"></span>' + cbClose() +
        '<span class="btn pri' + (cbReady() ? '' : ' off') + '" data-nw="cb-confirm">' + (S.working ? SPIN : '') + 'Confirm</span>';
    }
    return h + '</div>';
  }

  function cbDraw(st, ctx) {
    withState(st, function () {
      var b = S.cb;
      S.ctx = ctx;
      if (!b.started) { b.started = true; syncRoute({ params: b.key ? b.key.split('/') : [] }); S.ctx = ctx; }
      if (!b.settled) {
        if (!S.cw || S.cw.stopped) { S.cw = App.watch('/api/changes', 2000, function (j) { if (S) S.changes = j; }); S.changes = S.cw.last() || S.changes; }
        if (!S.sg && !S.qd && (!S.rw || S.rw.stopped)) { S.rw = App.watch('/api/research', 5000, function (j) { if (S) S.research = j; }); S.research = S.rw.last() || S.research; }
        watchPasskey(ctx);
        crewFill(ctx); judgmentFill(ctx); planFill(ctx);
        autoDraft();
      }
      var html = blockHtml(ctx), el = b.el;
      if (el._html === html) return;
      var a = typeof document !== 'undefined' ? document.activeElement : null;
      var key = a && a.getAttribute && el.contains && el.contains(a) ? a.getAttribute('data-f') : null, s0, s1;
      if (key != null) { s0 = a.selectionStart; s1 = a.selectionEnd; }
      App.keepJudgeFocus(el, function () { U.setHtml(el, html); });
      if (key != null && el.querySelector) {
        var n = el.querySelector('[data-f="' + key + '"]');
        if (n) { n.focus(); try { n.setSelectionRange(s0, s1); } catch (e) { /* not a text field */ } }
      }
    });
  }

  // ---- doing things ----
  function forgetBlock(key) {
    var st = blocks[key];
    if (!st) return;
    st.dead = true;
    [st.cw, st.rw, st.pw].forEach(function (w) { if (w && w.stop) w.stop(); });
    var el = st.cb.el;
    if (el.parentNode && el.parentNode.removeChild) el.parentNode.removeChild(el);
    delete blocks[key];
  }
  function cbShut(st) {   // the block's own Close: the block goes, and a hand-opened one takes its route off the address
    var hand = handOpen();
    forgetBlock(st.cb.key);
    if (hand) App.go(location.hash.replace(/\/change.*$/, ''));
  }
  function cbClick(e) {
    if (S.jc && S.jc.click(e)) return;
    var n = closestOf(e.target, '[data-nw]');
    if (!n) return;
    var a = n.getAttribute('data-nw'), id = n.getAttribute('data-id'), b = S.cb;
    if (a === 'cb-toggle') { if (S.drops[id]) delete S.drops[id]; else S.drops[id] = true; S.foot = null; }
    else if (a === 'cb-add') { S.adds.push({ key: S.nextKey++, title: '', desc: '' }); }
    else if (a === 'cb-rm') { var key = Number(n.getAttribute('data-key')); S.adds = S.adds.filter(function (x) { return x.key !== key; }); S.foot = null; }
    else if (a === 'cb-need-add') { b.needStep = b.needStep ? 0 : 1; b.needFrom = null; }
    else if (a === 'cb-needfrom') { b.needFrom = id; b.needStep = 2; }
    else if (a === 'cb-needto') { toggleNeed(b.needFrom, id); b.needStep = 0; b.needFrom = null; S.foot = null; }
    else if (a === 'cb-needrm') { toggleNeed(id, n.getAttribute('data-to')); S.foot = null; }
    else if (a === 'cb-confirm') { if (cbReady()) sign(); return; }
    else if (a === 'cb-close') { cbShut(S); return; }
    else { onClick(e); }
    cbAfter();
  }
  function cbInput(e) {
    var t = e.target, f = t && t.getAttribute ? t.getAttribute('data-f') : null;
    onInput(e);
    if (f == null) return;
    var b = S.cb, mine = ++b.typed;   // the draft waits until the person stops typing for a moment, or leaves the field
    b.pending = true;
    later(function () { if (S && b.typed === mine && b.pending) { b.pending = false; cbAfter(); } }, TYPING_MS);
  }
  function onBlockKey(e) {   // one listener on the document for every block: a key typed inside a block's own element
    if (e._cb) return;
    var ct = closestOf(e.target, '.cb'), st = null;
    if (!ct) return;
    Object.keys(blocks).forEach(function (k) { if (blocks[k].cb.el === ct) st = blocks[k]; });
    if (!st) return;
    e._cb = true;
    withState(st, function () {
      var t = e.target, isField = t && t.getAttribute && t.getAttribute('data-f') != null;
      if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
        if (e.preventDefault) e.preventDefault();
        if (S.qd) qdConfirm(); else if (cbReady()) sign();
      } else if (e.key === 'Enter' && isField && t.tagName === 'TEXTAREA') {
        if (e.preventDefault) e.preventDefault();   // a statement holds no line break
      } else if (e.key === 'Escape' && isField) {
        if (handOpen() && cbEmpty()) cbShut(st); else if (t.blur) t.blur();
      } else if ((e.key === 'Enter' || e.key === ' ') && !isField && !e.metaKey && !e.ctrlKey && !e.altKey) {   // a link or toggle answers Enter and Space as a click
        var lk = closestOf(t, '.cb-link, .cb-part, .cb-opt, .cb-bn');
        if (!lk) return;
        if (e.preventDefault) e.preventDefault();
        if (lk.getAttribute('data-go')) App.go(lk.getAttribute('data-go')); else cbClick({ target: lk });
      }
    });
  }
  function onBlockHash() {   // the block opened by hand is for one change: leaving #/talk/change, or coming back to it once it is confirmed, starts an empty one
    Object.keys(blocks).forEach(function (k) {
      var st = blocks[k];
      if (k === '' && (plainAddress(location.hash) !== plainAddress(handAddress('')) || st.cb.settled)) forgetBlock(k);
    });
  }
  function cbMake(key) {
    var st = fresh();
    var el = document.createElement('div');
    el.className = 'cb';
    st.cb = { key: key, el: el, started: false, pending: false, typed: 0, seq: 0, sig: null, ready: null, settled: null, needStep: 0, needFrom: null };
    el.addEventListener('click', function (e) { withState(st, function () { cbClick(e); }); });
    el.addEventListener('input', function (e) { withState(st, function () { cbInput(e); }); });
    el.addEventListener('focusout', function () { withState(st, function () { st.cb.pending = false; cbAfter(); }); });
    if (!blockKeys) {
      blockKeys = true; document.addEventListener('keydown', onBlockKey);
      if (typeof window !== 'undefined' && window.addEventListener) window.addEventListener('hashchange', onBlockHash);
    }
    return st;
  }

  Real.changeBlock = {
    attach: function (host, key, ctx) {
      key = key == null ? '' : String(key);
      if (!host || !ctx) return;
      var st = blocks[key] || (blocks[key] = cbMake(key));
      if (st.cb.el.parentNode !== host) host.appendChild(st.cb.el);
      cbDraw(st, ctx);
    },
    forget: function (key) { forgetBlock(key == null ? '' : String(key)); },
    open: function (key) { var st = blocks[key == null ? '' : String(key)]; return !!st && !st.dead && !st.cb.settled; }
  };

  // ---- the screen ----
  function crumb() {   // with tabs_seven on, the Notes row is gone and #/notes opens Product
    var on = !!(App.switchOn && App.switchOn('tabs_seven'));
    return '<div class="crumb"><span class="nw-link" data-go="#/' + (on ? 'product' : 'notes') + '">' + (on ? 'Product' : 'Notes') + '</span><span class="sep">›</span><span>New change</span></div><span class="grow"></span>';   // stand-in words (picks page)
  }

  App.screen('new', {
    built: true,
    get nav() { return App.switchOn && App.switchOn('tabs_seven') ? 'product' : 'notes'; },
    topbar: function () {
      return crumb() + (!S || S.step === 1 ? '<span class="btn ghost" data-nw="discard">Discard<kbd>Esc</kbd></span>' : '');
    },
    mount: function (el, ctx) {
      S = fresh();
      S.ctx = ctx;
      var w = App.watch('/api/changes', 2000, function (j) { if (S) S.changes = j; });
      S.changes = w.last();
      if (!(ctx.params && ctx.params[0] === 'suggested')) {   // the plain form only: no answer (an older server) means no picker
        var rw = App.watch('/api/research', 5000, function (j) { if (S) S.research = j; });
        S.research = rw.last();
      }
      watchPasskey(ctx);
      if (!el._nw) {   // the container outlives the screen: listen once, the handlers check the state
        el._nw = true;
        el.addEventListener('click', onClick);
        el.addEventListener('input', onInput);
      }
      listeners = [['click', onDocClick], ['keydown', onKey]];
      listeners.forEach(function (l) { document.addEventListener(l[0], l[1]); });
    },
    draw: function (el, ctx) {
      if (!S) S = fresh();
      S.ctx = ctx;
      watchPasskey(ctx);
      syncRoute(ctx);
      crewFill(ctx);
      judgmentFill(ctx);
      planFill(ctx);
      var html = S.qd ? questionDraft() : (S.step === 1 ? (S.sg ? suggested(ctx) : step1(ctx)) : step2(ctx));
      if (el._html === html) return;
      var box = el.querySelector ? el.querySelector('.nw-r') : null, scroll = box ? box.scrollTop : 0;
      var a = document.activeElement, key = a && a.getAttribute ? a.getAttribute('data-f') : null, s0, s1;
      if (key != null) { s0 = a.selectionStart; s1 = a.selectionEnd; }
      App.keepJudgeFocus(el, function () { U.setHtml(el, html); });
      var again = el.querySelector ? el.querySelector('.nw-r') : null;
      if (again && scroll) again.scrollTop = scroll;   // a redraw keeps the scroll position
      if (key != null && el.querySelector) {
        var n = el.querySelector('[data-f="' + key + '"]');
        if (n) { n.focus(); try { n.setSelectionRange(s0, s1); } catch (e) { /* not a text field */ } }
      }
    },
    // the logic as plain functions, so tests can call them
    state: function () { return S; },
    fields: function (ctx) { return fields(model(ctx)); },
    review: review, sign: sign, back: back, makePasskey: makePasskey,
    unmount: function () {
      (listeners || []).forEach(function (l) { document.removeEventListener(l[0], l[1]); });
      listeners = null;
      S = null;
    }
  });
})(App);
