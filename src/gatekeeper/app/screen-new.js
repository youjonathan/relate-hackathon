// The New change screen (docs/app-screens.md): a person types a change (step 1, "Review the change"),
// the server saves it as an unsigned draft, and the person reads exactly what the statement holds and
// signs it with their passkey (step 2, "Review and sign"). No language model is involved: what is
// shown on step 2 is read from the statement text the server returned, not from the form.
(function () {
  'use strict';
  var U = App.util, esc = U.esc;

  var S = null;          // this screen's own state, made fresh each time the screen is entered
  var listeners = null;  // the document listeners to remove on leaving

  function fresh() {
    return {
      step: 1, name: '', sentence: '', reason: '', product: null,   // product: null until edited
      drops: {}, dropWhy: {}, adds: [], nextKey: 1,
      foot: null,          // { text } or { head, text }: the server's refusal, or a plain line
      busy: false,         // step 1: the draft is being made
      working: false,      // step 2: signing
      draft: null,         // { id, statement } as the server returned it
      preview: null,       // the preview's answer (null for an idea's first version)
      pk: null,            // the passkey panel: { open, working, result, error }
      ctx: null, changes: null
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
  function titledAdds() { return S.adds.filter(function (a) { return nonEmpty(a.title); }); }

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
    var product = S.product != null ? S.product : (m.ver && m.ver.product) || '';
    if (nonEmpty(product)) out.product = product.trim();
    return out;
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
    var isTop = depth === 0, nm = m.nameOf(id), goes = !!dropped;
    var h = '<div class="srow' + (isTop ? '' : ' ind') + '"' + (depth > 1 ? ' style="padding-left:' + (24 * depth) + 'px"' : '') + '>' +
      '<span class="mk ' + (goes ? 'goes' : 'stays') + '"><i></i></span><span class="nm">' + esc(nm) + '</span><span class="end">' +
      (isTop ? seg(id, goes) : (goes ? '<span class="q">dropped with ' + esc(m.nameOf(topOf)) + '</span>' : '')) + '</span></div>';
    (m.kids[id] || []).forEach(function (k) { h += partRows(m, k, depth + 1, isTop ? id : topOf, goes); });
    if (isTop && goes) {
      h += '<div class="srow ind"><span class="t2">Why it goes</span>' + field('dw:' + id, S.dropWhy[id] || '', '', 'input') + pencil() + '</div>';
    }
    return h;
  }
  function addRows() {
    return S.adds.map(function (a) {
      return '<div class="srow nw-add"><span class="mk new"><i></i></span>' +
        field('at:' + a.key, a.title, 'Name', 'input') + field('ad:' + a.key, a.desc, 'Description', 'input') +
        '<span class="end"><span class="s12 acc">new</span><span class="btn sm ghost" data-nw="rm" data-key="' + a.key + '">Remove</span></span></div>';
    }).join('');
  }
  function signingAs(ctx) {
    if (!ctx.person) return '';
    return '<span class="s12 t3" style="display:flex;align-items:center;gap:6px">Signing as ' + U.avatar(U.first(U.personName(ctx.person))) +
      '<span class="t2">' + esc(U.personName(ctx.person)) + '</span></span>';
  }
  function footText(plain) {
    if (S.foot) return '<span class="note nw-warn">' + (S.foot.head ? esc(S.foot.head) + (S.foot.text ? ': ' : '') : '') + esc(S.foot.text) + '</span>';
    return '<span class="' + (plain.cls || 'note') + '">' + esc(plain.text) + '</span>';
  }
  var SPIN = '<svg class="ico nw-spin" width="14" height="14" viewBox="0 0 14 14" fill="none"><circle cx="7" cy="7" r="5" stroke="currentColor" ' +
    'stroke-opacity=".25" stroke-width="1.6"/><path d="M7 2a5 5 0 0 1 5 5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>';

  function step1(ctx) {
    var m = model(ctx);
    if (!m.ready) return '<div class="nw-wrap"></div>';
    var idea = m.first ? (nonEmpty(S.name) ? S.name.trim() : '') : m.ver.idea;
    var h = '<div class="nw-wrap"><div class="np"><div class="np-r nw-r"><div class="np-h hd">New change<span class="tag">Draft</span></div>';
    if (m.first) {
      h += '<div class="pbec"><div class="hd" style="height:24px">Name</div><div class="now nw-edit">' + field('name', S.name, '', 'input') + pencil() + '</div></div>';
    }
    h += '<div class="nw-title">' + field('sentence', S.sentence, 'Say the change in one sentence') + pencil() + '</div>';
    h += '<div class="pbec"><div class="hd" style="height:24px">Why</div><div class="now nw-edit">' + field('reason', S.reason, 'Say why') + pencil() + '</div></div>';
    var cur = m.first ? '' : (m.ver.product || '');
    var shown = S.product != null ? S.product : cur;
    h += '<div class="pbec"><div class="hd" style="height:24px">' + (m.first ? 'What ' + (idea ? esc(idea) : 'it') + ' is' : 'What ' + esc(idea) + ' becomes') + '</div>';
    if (cur && S.product != null && S.product.trim() !== cur.trim()) h += '<div class="was">' + esc(cur) + '</div>';
    h += '<div class="now nw-edit">' + field('product', shown, '') + pencil() + '</div></div>';
    if (!m.first) {
      h += '<div class="hd" style="height:28px">What should change<span class="n">' + m.live.length + '</span></div>';
      m.top.forEach(function (id) { h += partRows(m, id, 0, id, !!S.drops[id]); });
    } else {
      h += '<div class="hd" style="height:28px">What should change</div>';
    }
    h += addRows();
    if (!m.first) {
      var gone = droppedSet(m, chosenGoes(m));
      var kept = m.order.filter(function (id) { return !gone[id]; }).map(m.nameOf);
      if (kept.length) h += '<div class="srow"><span class="mk stays"><i></i></span><span class="t2">Kept: ' + esc(kept.join(', ')) + '</span></div>';
    }
    h += '<div class="srow"><span class="btn sm ghost" data-nw="add">' + U.ico(U.ICON.plus) + 'Add a part</span></div>';
    h += '<div class="gapv"></div></div></div>';
    h += '<div class="np-f">' + footText({ text: counts(m) }) + '<span class="grow"></span>' + signingAs(ctx) +
      '<span class="btn pri' + (S.busy ? ' off' : '') + '" data-nw="review">' + (S.busy ? SPIN : '') + 'Review and sign<kbd>⌘</kbd><kbd>↵</kbd></span></div></div>';
    return h;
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
    var h = '<div class="gapv"></div><div class="hd">On signing<span class="n"></span></div><div style="height:4px"></div>' +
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

    var h = '<div class="nw-wrap"><div class="np"><div class="np-r nw-r"><div class="np-h hd">You are about to sign</div>';
    h += '<div class="field" style="padding-top:0;padding-bottom:6px">' + esc(st.sentence) + '</div>';
    if (st.idea_title) h += '<div class="s12 t2" style="margin-bottom:6px"><span class="t3">Name</span> ' + esc(st.idea_title) + '</div>';
    if (nonEmpty(st.reason)) h += '<div class="s12 t2" style="margin-bottom:10px"><span class="t3">Why</span> ' + esc(st.reason) + '</div>';
    var sum = [];
    if (dropNames.length) sum.push('<span class="k red">Dropped</span>' + names(dropNames));
    if (newNames.length) sum.push('<span class="k acc">New</span>' + names(newNames));
    if (nKept) sum.push('<span class="k">' + nKept + ' kept</span>');
    if (sum.length) h += '<div class="sum" style="margin-top:0">' + sum.join('<span class="gap"></span>') + '</div>';
    if (nonEmpty(st.product)) {
      h += '<div class="s12 t2" style="margin-top:10px">' + esc(idea) + ' becomes: <span style="color:var(--text)">' + esc(st.product) + '</span></div>';
    }
    if (S.preview) h += previewGroups(ctx);
    var rows = '';
    inListOrder((st.part_notes || []).map(function (n) { return split(n, 2); }), function (p) { return p[0]; }).forEach(function (p) {
      if (oldNote[p[0]] !== p[1]) rows += '<div class="acts" style="gap:8px"><span class="tag">Note</span><span class="s12 t2">' + esc(nameOf(p[0]) + ': ' + p[1]) + '</span></div>';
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
        (nonEmpty(p[2]) ? ' The team said: ' + esc(p[2]) : '') + '</span></div>';
    });
    if (rows) h += '<div class="gapv"></div><div class="nw-notes">' + rows + '</div>';
    h += '<div style="margin-top:16px"><span class="btn sm ghost">' + U.ico(U.ICON.graph) + 'See what it reaches</span></div>';
    if (S.pk && S.pk.open) h += passkeyPanel();
    h += '</div></div>';
    var name = U.personName(ctx.person || st.person);
    h += '<div class="np-f">' + footText({ text: 'Signed changes can’t be edited, only replaced.', cls: 't2' }) + '<span class="grow"></span>' +
      (ctx.person ? '<span class="btn sm ghost" data-nw="pk-open">Make a passkey for this laptop</span>' : '') +
      '<span class="btn ghost" data-nw="back">Back<kbd>Esc</kbd></span>' +
      '<span class="btn pri' + (S.working ? ' off' : '') + '" data-nw="sign">' + (S.working ? SPIN : '') + 'Sign as ' + esc(name) +
      '<kbd>⌘</kbd><kbd>⇧</kbd><kbd>↵</kbd></span></div></div>';
    return h;
  }

  function passkeyPanel() {
    var p = S.pk, h = '<div class="gapv"></div><div class="box nw-pk"><div class="lbl">Make a passkey for this laptop</div><div class="nw-pkbody">';
    if (p.result) {
      h += '<div class="s12 t2">Fingerprint: <b>' + esc(p.result.fingerprint) + '</b></div>';
      (p.result.owner_commands || []).forEach(function (c) { h += '<div class="nw-code">' + esc(c) + '</div>'; });
      h += '<div class="s12 t2">The owner runs the first command once on this laptop, the second once where the owner key is, and the third on every laptop, then restarts the gatekeeper on each; then you can sign.</div>';
    } else {
      h += '<span class="btn sm' + (p.working ? ' off' : '') + '" data-nw="pk-make">' + (p.working ? SPIN : '') + 'Make a passkey</span>';
    }
    if (p.error) h += '<div class="note nw-warn">' + esc(p.error) + '</div>';
    return h + '</div></div>';
  }

  // ---- doing things ----
  function render() { App.redraw(); }

  function refuse(r) { S.foot = why(r); }

  function review() {
    var ctx = S.ctx;
    if (S.busy || S.step !== 1 || !ctx) return;
    var m = model(ctx);
    if (!m.ready) return;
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
      if (p && S) { S.draft = made; S.preview = p.body.preview; S.step = 2; S.foot = null; }
    }, function () {
      if (S) S.foot = { text: 'The server could not be reached.' };
    }).then(function () { if (S) { S.busy = false; render(); } });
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
    if (S.working || S.step !== 2 || !S.draft || !ctx) return;
    var text = S.draft.statement, id = encodeURIComponent(S.draft.id), got = null;
    S.working = true; S.foot = null;
    render();
    App.post('/api/drafts/' + id + '/challenge', {}).then(function (r) {
      if (!S) return null;
      if (r.status !== 200 || !r.body || !r.body.challenge) {
        refuse(r);
        if (/person slip/i.test(String(r.body && r.body.reason))) S.pk = S.pk || { open: true, working: false, result: null, error: null };
        return null;
      }
      got = r.body;
      if (got.statement !== text) { S.foot = { text: 'Not signed: the server’s statement is not the one shown.' }; return null; }
      return digest(text).then(function (hash) {
        if (b64u(hash) !== got.challenge) { S.foot = { text: 'Not signed: the statement does not match its fingerprint.' }; return null; }
        if (typeof navigator === 'undefined' || !navigator.credentials) { S.foot = { text: 'Not signed: this browser cannot use a passkey here.' }; return null; }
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
          S.foot = { text: e && e.name === 'NotAllowedError' ? 'Not signed: the passkey was not used.' : 'Not signed: ' + (e && e.message ? e.message : 'the passkey was not used.') };
          return null;
        });
      });
    }).then(function (r) {
      if (!r || !S) return;
      if (r.status === 200 && r.body && r.body.ok) { App.go('#/graph'); return; }
      refuse(r);
    }, function (e) {
      if (S) S.foot = { text: 'Not signed: ' + (e && e.message ? e.message : 'the server could not be reached.') };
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
      rp: { id: 'localhost', name: 'Relate' },
      user: { id: crypto.getRandomValues(new Uint8Array(16)), name: ctx.person, displayName: U.personName(ctx.person) },
      challenge: crypto.getRandomValues(new Uint8Array(32)),
      pubKeyCredParams: [{ type: 'public-key', alg: -7 }],
      authenticatorSelection: { userVerification: 'required' },
      attestation: 'none'
    } }).then(function (cred) {
      var spki = cred.response.getPublicKey();
      if (!spki) { fail('The browser gave no public key.'); return null; }
      return App.post('/api/admission', { name: ctx.person, passkey: b64u(spki), credential: b64u(cred.rawId), origin: location.origin })
        .then(function (r) {
          if (r.status !== 200 || !r.body || !r.body.ok) { fail(why(r).text); return null; }
          pk.result = r.body;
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
    var n = closestOf(e.target, '[data-nw]');
    if (!n || !S) return;
    var a = n.getAttribute('data-nw'), id = n.getAttribute('data-id');
    if (a === 'keep') { delete S.drops[id]; render(); }
    else if (a === 'drop') { S.drops[id] = true; render(); }
    else if (a === 'add') { S.adds.push({ key: S.nextKey++, title: '', desc: '' }); render(); }
    else if (a === 'rm') {
      var key = Number(n.getAttribute('data-key'));
      S.adds = S.adds.filter(function (x) { return x.key !== key; }); render();
    }
    else if (a === 'review') review();
    else if (a === 'discard') discard();
    else if (a === 'back') back();
    else if (a === 'sign') sign();
    else if (a === 'pk-open') { S.pk = S.pk && S.pk.open ? null : { open: true, working: false, result: null, error: null }; render(); }
    else if (a === 'pk-make') makePasskey();
  }
  function onInput(e) {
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
    if (S.foot) S.foot = null;
    render();
  }
  function onKey(e) {
    if (!S) return;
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

  // ---- the screen ----
  var CRUMB = '<div class="crumb"><span class="nw-link" data-go="#/notes">Notes</span><span class="sep">›</span><span>New change</span></div><span class="grow"></span>';

  App.screen('new', {
    built: true, nav: 'notes',
    topbar: function () {
      return CRUMB + (!S || S.step === 1 ? '<span class="btn ghost" data-nw="discard">Discard<kbd>Esc</kbd></span>' : '');
    },
    mount: function (el, ctx) {
      S = fresh();
      S.ctx = ctx;
      var w = App.watch('/api/changes', 2000, function (j) { S.changes = j; });
      S.changes = w.last();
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
      var html = S.step === 1 ? step1(ctx) : step2(ctx);
      if (el._html === html) return;
      var box = el.querySelector ? el.querySelector('.nw-r') : null, scroll = box ? box.scrollTop : 0;
      var a = document.activeElement, key = a && a.getAttribute ? a.getAttribute('data-f') : null, s0, s1;
      if (key != null) { s0 = a.selectionStart; s1 = a.selectionEnd; }
      U.setHtml(el, html);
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
})();
