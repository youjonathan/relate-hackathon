// The Agents screen: start, watch, review and merge AI coding helpers (Claude Code and Codex) on parts of the
// plan, and "Pull an all-nighter" (the All-Nighter run, docs/overnight.md). The left column lists the parts of
// the plan with their Start buttons; the main column shows the agents grouped by part (state, whether each is on
// the current plan, what it waits on a person for, the choices it logged, its live output, Review and Merge);
// the run settings panel opens on the right. #/agents/<run>/<n> is the review of one agent: the plan part it
// answers beside its changes. It reads GET /api/agents every 2 seconds (its own loop, so a refusal's reason can be
// shown) and GET /api/agents/<run>/<n>/diff once on entering the review and again when the agent's state changes;
// it writes through POST /api/agents/start, /api/agents/overnight and /api/agents/<run>/<n>/merge. Every text
// from the server is set as text, never as markup. A classic script that registers with window.App.
(function () {
  'use strict';

  var U = App.util;
  var esc = U.esc, ico = U.ico, ICON = U.ICON, plural = U.plural;

  var EVERY_MS = 2000;           // the agents answer is read again this often while the screen is shown
  var OUT_LINES = 60;            // the last lines of an agent's output that a card shows
  var NO_WEEK = 'Claude gave no weekly reading under this sign-in, so this run is capped in helper-hours.';
  var ASKING_WEEK = 'Asking Claude for its weekly reading.';
  var TAKES_NEXT = 'Take the plan’s next parts itself';   // stand-in words (picks page)
  var TAKES_NEXT_NOTE = 'It starts each ready part, handed-out ones first.';   // stand-in words (picks page)
  var NO_TEST = 'No test command, so nothing merges tonight: each branch waits for you by name in the morning.';

  var S = null;                  // the shown screen's state; null when it is not shown

  function decides() { return App.switchOn('orchestrator_decides'); }   // All-Nighter chooses its settings: no Agents screen, only the review of a part

  function freshPanel() {
    return { open: false, fromStart: false, program: null, parts: {}, next: false, until: '', capKind: 'hours', cap: '', test: '', codex: false,
      helpers: 2, busy: false, error: null, lines: null, week: null, weekReq: null };
  }
  function fresh() {
    return { ans: null, noProject: null, loaded: false, bad: false, panel: freshPanel(), startErr: {}, starting: {}, merging: {},
      mergeErr: {}, diff: null, diffKey: null, diffState: null, diffFail: false, diffHtml: null, pin: {}, top: {} };
  }

  // ---- small helpers ----
  function oneLine(t) { return String(t == null ? '' : t).replace(/[\u0000-\u001f\u007f]+/g, ' '); }
  function cut(text, n) {
    text = oneLine(text).trim();
    if (text.length <= n) return text;
    var c = text.slice(0, n), at = c.lastIndexOf(' ');
    if (at > n / 2) c = c.slice(0, at);
    return c.replace(/[\s,;:.\-]+$/, '') + '…';
  }
  function refusal(r) {   // a server refusal as one plain line
    var b = r && r.body;
    if (b && (b.reason || b.headline)) return String(b.reason || b.headline);
    return 'The server answered ' + (r ? r.status : 'nothing') + '.';
  }
  function plan() {
    var p = (S && S.ans && S.ans.plan) || { version: null, fork: false, parts: [], not_live: [] };
    if (!p.parts) p.parts = [];
    return p;
  }
  function agents() { return (S && S.ans && S.ans.agents) || []; }
  function agentByKey(key) {
    var out = null;
    agents().forEach(function (a) { if (a.key === key) out = a; });
    return out;
  }
  function reviewKey(ctx) {   // "<run>/<n>" for #/agents/<run>/<n>, else null
    var p = (ctx && ctx.params) || [];
    return p.length >= 2 ? p[0] + '/' + p[1] : null;
  }
  function reviewPath(a) { return '#/agents/' + encodeURIComponent(a.run) + '/' + encodeURIComponent(a.n); }
  function partTitle(id) {
    var out = null;
    plan().parts.forEach(function (p) { if (p.id === id) out = p.title; });
    return out;
  }

  // ---- the answer ----
  function takeAnswer(res) {
    if (!S) return;
    var b = res && res.body;
    if (res.status === 200 && b && b.ok) {
      S.ans = b; S.noProject = null; S.loaded = true;
      (b.agents || []).forEach(function (a) { if (a.merge && a.merge.state === 'done') delete S.merging[a.key]; });
    } else if (res.status === 409 && b && b.reason) {
      S.ans = null; S.noProject = String(b.reason); S.loaded = true;
    } else if (!S.loaded) S.bad = true;   // any other answer keeps the last good one; before one, the screen says so
  }
  function poll(mounted) {
    fetch('/api/agents', { cache: 'no-store' }).then(function (r) {
      return r.json().then(function (b) { return { status: r.status, body: b }; });
    }).then(function (res) {
      if (S !== mounted) return;
      takeAnswer(res);
      loadWeek();
      App.redraw();
    }).catch(function () {
      if (S === mounted && !S.loaded) { S.bad = true; App.redraw(); }   // later failures keep the last good answer
    }).then(function () {
      if (S === mounted) setTimeout(function () { poll(mounted); }, EVERY_MS);
    });
  }

  // the diff of the shown review: asked once on entering and again when the agent's state changes
  function ensureDiff(ctx) {
    var key = reviewKey(ctx);
    if (!S || !key) { if (S) { S.diffKey = null; S.diff = null; S.diffHtml = null; S.diffFail = false; S.diffState = null; } return; }
    if (!S.loaded) return;   // the first answer says which agent this is
    var a = agentByKey(key), st = a ? a.state : null;
    if (S.diffKey === key && (!a || S.diffState === st)) return;
    var first = S.diffKey !== key;
    S.diffKey = key; S.diffState = st;
    if (first) { S.diff = null; S.diffHtml = null; S.diffFail = false; }
    var mounted = S, p = ctx.params;
    App.get('/api/agents/' + encodeURIComponent(p[0]) + '/' + encodeURIComponent(p[1]) + '/diff').then(function (d) {
      if (S !== mounted || S.diffKey !== key) return;
      S.diff = d; S.diffHtml = null; S.diffFail = false;
      App.redraw();
    }, function () {
      if (S !== mounted || S.diffKey !== key) return;
      S.diffFail = true;
      App.redraw();
    });
  }

  // ---- the run strip ----
  // The strip of a run: while it runs, when it stops and what it may spend; after it, the ending sentence. `pfx` is the
  // class prefix of the screen that draws it ("ag" here, "hp" on the AI helpers screen, which draws it too).
  function runStripHtml(run, pfx) {
    if (!run) return '';
    if (run.running) {
      var until = U.clockTime(run.until) || oneLine(run.until);
      return '<div class="' + pfx + '-strip"><span class="dot go"></span><div class="' + pfx + '-strip-t"><b>All-Nighter is running: it stops at ' + esc(until) +   // stand-in words (picks page)
        ', at the cap of ' + esc(run.cap_text) + '.</b>' + (run.usage_line ? '<span class="t3">Used so far: ' + esc(oneLine(run.usage_line).replace(/\.$/, '')) + '.</span>' : '') + '</div></div>';
    }
    if (run.ended_line) {
      return '<div class="' + pfx + '-strip"><span class="dot"></span><div class="' + pfx + '-strip-t"><span class="t2">' + esc(oneLine(run.ended_line)) + '</span></div></div>';
    }
    return '';
  }
  function stripHtml() { return runStripHtml(S.ans && S.ans.run, 'ag'); }

  // ---- the parts of the plan (left column) ----
  function partPill(p, fork) {
    return p.can_start && !fork ? U.pill('go', 'Can start') : '<span class="pill soon"><span class="dot hollow"></span>Cannot start</span>';
  }
  function workingOf(id) {   // the agents now on this part when two or more are (the server counts only running ones)
    var out = [];
    plan().parts.forEach(function (p) { if (p.id === id) out = p.working || []; });
    return out.length >= 2 ? out : [];
  }
  function workingLine(list) {   // "2 agents on this part: emma-claude, matthew-codex-1"
    return plural(list.length, 'agent', 'agents') + ' on this part: ' + list.map(function (w) { return esc(oneLine(w.name)); }).join(', ');
  }
  function workingTitle(list) {   // each agent's program and laptop, as the AI helpers screen names them
    return list.map(function (w) { return oneLine(w.name) + ': ' + U.programName(w.program) + (w.laptop ? ', on ' + oneLine(w.laptop) : ''); }).join('; ');
  }
  function partHtml(p, kids, byParent, a) {
    var fork = a.plan.fork, h = '<div class="ag-part"><div class="ag-pt"><b class="ag-ptitle">' + esc(oneLine(p.title)) + '</b>' + partPill(p, fork) + '</div>';
    if (p.note) h += '<div class="ag-pnote t3">' + esc(cut(p.note, 110)) + '</div>';
    if (!p.can_start && p.why_not) h += '<div class="ag-pnote t3">' + esc(oneLine(p.why_not)) + '</div>';
    if (p.needs && p.needs.length) h += '<div class="ag-pnote t3">Needs ' + p.needs.map(function (n) { return esc(oneLine(n.title)); }).join(', ') + '</div>';
    var on = workingOf(p.id);
    if (on.length) h += '<div class="ag-pnote ag-on t3" title="' + esc(workingTitle(on)) + '">' + workingLine(on) + '</div>';
    if (on.length && p.working_why) h += '<div class="ag-pnote ag-why t3">' + esc(oneLine(p.working_why)) + '</div>';   // why the check could not stop it (switch no_double_take)
    if (p.can_start && !fork) {
      h += '<div class="acts ag-pacts"><span class="btn sm" data-ag="start" data-part="' + esc(p.id) + '" data-program="claude">Start Claude Code</span>';
      if (a.codex) h += '<span class="btn sm" data-ag="start" data-part="' + esc(p.id) + '" data-program="codex">Start Codex</span>';
      h += '</div>';
    }
    if (S.startErr[p.id]) h += '<div class="ag-err">' + esc(oneLine(S.startErr[p.id])) + '</div>';
    var sub = kids.map(function (k) { return partHtml(k, byParent[k.id] || [], byParent, a); }).join('');
    if (sub) h += '<div class="ag-kids">' + sub + '</div>';
    return h + '</div>';
  }
  function partsHtml() {
    var pl = plan(), a = { plan: pl, codex: !!(S.ans && S.ans.codex) };
    var h = '<div class="ag-parts"><div class="hd ag-h">Parts of the plan</div>';
    var err = S.ans && S.ans.plan_error;
    if (err) h += '<div class="note ag-quiet">' + esc(oneLine(err)) + '</div>';
    if (pl.fork) {
      h += '<div class="ag-fork attn">This plan has two current versions: a person must pick one before agents can start.</div>';
      (pl.versions || []).forEach(function (v) {
        h += '<div class="note ag-quiet">' + esc(cut(v.sentence, 120)) + (v.signer ? '<span class="t3"> Confirmed by ' + esc(oneLine(v.signer)) + '</span>' : '') + '</div>';
      });
      return h + '</div>';
    }
    if (!pl.version) return h + (err ? '' : '<div class="note ag-quiet">No plan is confirmed yet.</div>') + '</div>';
    h += '<div class="note ag-quiet">' + esc(cut(pl.version.sentence, 120)) + '</div>';
    var ids = {}, byParent = {}, roots = [];
    pl.parts.forEach(function (p) { ids[p.id] = true; });
    pl.parts.forEach(function (p) {
      if (p.parent && ids[p.parent]) (byParent[p.parent] = byParent[p.parent] || []).push(p);
      else roots.push(p);
    });
    if (!pl.parts.length) h += '<div class="note ag-quiet">The plan has no parts.</div>';
    h += roots.map(function (p) { return partHtml(p, byParent[p.id] || [], byParent, a); }).join('');
    return h + '</div>';
  }

  // ---- the agents (main column) ----
  function mergeHtml(a) {
    var key = a.key, m = a.merge, h = '<span class="ag-merge">';
    if ((m && m.state === 'running') || S.merging[key]) {
      h += '<span class="btn sm off">Merging…</span>';
    } else if (m && m.state === 'done' && m.merged) {
      h += U.pill('go', 'Merged');
    } else {
      if (m && m.state === 'done') h += '<span class="ag-why attn">' + esc(oneLine(m.reason || 'It was not merged.')) + '</span>';
      if (a.can_merge) h += '<span class="btn sm" data-ag="merge" data-key="' + esc(key) + '">Merge</span>';
      else {
        h += '<span class="btn sm off">Merge</span>';
        if (a.merge_why_not && !(m && m.state === 'done')) h += '<span class="ag-why t3">' + esc(oneLine(a.merge_why_not)) + '</span>';
      }
    }
    if (S.mergeErr[key]) h += '<span class="ag-why attn">' + esc(oneLine(S.mergeErr[key])) + '</span>';
    return h + '</span>';
  }
  function planLineHtml(a) {
    var p = a.plan || {}, on = p.on_current;
    if (!p.line) return '';
    if (on === true) return '<div class="ag-plan"><span class="dot go"></span><span class="t2">' + esc(oneLine(p.line)) + '</span></div>';
    if (on === false) return '<div class="ag-plan"><span class="dot hollow attn"></span><span class="attn">' + esc(oneLine(p.line)) + '</span></div>';
    return '<div class="ag-plan"><span class="dot"></span><span class="t3">' + esc(oneLine(p.line)) + '</span></div>';
  }
  function waitingHtml(a) {
    var w = a.waiting || [];
    if (!w.length) return '';
    var h = '<div class="ag-sec"><div class="ag-lab attn">Waiting for you</div>';
    w.forEach(function (q) {
      h += '<div class="ag-q"><div class="ag-qt">' + esc(oneLine(q.question)) + '</div>' +
        (q.why_person ? '<div class="t3 ag-qw">' + esc(oneLine(q.why_person)) + '</div>' : '') + '</div>';
    });
    return h + '</div>';
  }
  function decidedHtml(a) {
    var d = a.decided || [];
    if (!d.length) return '';
    var h = '<div class="ag-sec"><div class="ag-lab t3">Decided</div>';
    d.forEach(function (x) {
      h += '<div class="ag-dec">' + (x.left_out ? '<span class="tag ag-left">Left out</span>' : '') + '<div class="ag-dt"><b>' + esc(oneLine(x.chose)) + '</b>' +
        (x.over ? '<span class="t2"> over ' + esc(oneLine(x.over)) + '</span>' : '') +
        (x.why ? '<div class="t3">' + esc(oneLine(x.why)) + '</div>' : '') + '</div></div>';
    });
    return h + '</div>';
  }
  function outputHtml(a) {
    var out = (a.output || []).slice(-OUT_LINES), h = '<div class="ag-out" data-out="' + esc(a.key) + '">';
    if (!out.length) h += '<div class="ag-l t3">No output yet.</div>';
    out.forEach(function (l) {
      var k = l.kind === 'error' || l.kind === 'tool' || l.kind === 'result' ? l.kind : 'text';
      h += '<div class="ag-l ag-k-' + k + '">' + esc(oneLine(l.text)) + '</div>';
    });
    return h + '</div>';
  }
  function stateHtml(a) {   // the agent's state words, as a pill (the AI helpers screen draws them too)
    return a.state === 'running' ? U.pill('go', a.state_text || 'Running') :
      '<span class="pill"><span class="dot warned"></span>' + esc(oneLine(a.state_text || a.state)) + '</span>';
  }
  function cardHtml(a) {
    var h = '<div class="ag-card"><div class="ag-ct"><b>' + esc(oneLine(a.program_name || a.program)) + '</b>' + stateHtml(a) +
      '<span class="grow"></span><span class="t3 ag-br" title="' + esc(a.branch) + '">' + esc(oneLine(a.branch)) + '</span></div>';
    h += planLineHtml(a) + waitingHtml(a) + decidedHtml(a) + outputHtml(a);
    h += '<div class="acts ag-acts"><span class="btn sm" data-go="' + esc(reviewPath(a)) + '">Review changes</span>' + mergeHtml(a) + '</div></div>';
    return h;
  }
  function newest(x, y) {
    var tx = Date.parse(x.started_at) || 0, ty = Date.parse(y.started_at) || 0;
    return ty - tx || (y.n - x.n);
  }
  function mainHtml() {
    var list = agents(), h = '<div class="ag-main">';
    if (!list.length) {
      return h + '<div class="ag-empty"><div class="emptyst"><span class="ic">' + ico(ICON.helpers) + '</span><div>No agents yet. Start one on a part, or pull an all-nighter.</div></div></div></div>';
    }
    var order = [], groups = {};
    plan().parts.forEach(function (p) { order.push(p.id); });
    list.forEach(function (a) {
      var id = a.part.id;
      if (!groups[id]) { groups[id] = { title: a.part.title, list: [] }; if (order.indexOf(id) < 0) order.push(id); }
      groups[id].list.push(a);
    });
    order.forEach(function (id) {
      var g = groups[id];
      if (!g) return;
      g.list.sort(newest);
      var on = workingOf(id);
      h += '<div class="ag-group"><div class="hd ag-gh"><b class="ag-gt">' + esc(oneLine(g.title)) + '</b><span class="n">' + plural(g.list.length, 'agent', 'agents') + '</span>' +
        (on.length ? '<span class="n ag-on" title="' + esc(workingTitle(on)) + '">' + plural(on.length, 'agent', 'agents') + ' on this part</span>' : '') + '</div>';
      h += g.list.map(cardHtml).join('') + '</div>';
    });
    return h + '</div>';
  }

  // ---- the run settings panel ----
  function pickable() { return plan().parts.filter(function (p) { return p.can_start; }); }
  function pickedIds() { return pickable().filter(function (p) { return S.panel.parts[p.id]; }).map(function (p) { return p.id; }); }
  function capKind() { return S.panel.capKind === 'percent' && S.ans && S.ans.token_stored && S.panel.week === true && S.panel.program !== 'codex' ? 'percent' : 'hours'; }
  function needHints() {   // a picked part whose needed part is not picked is skipped tonight
    var picked = {}, out = [];
    pickedIds().forEach(function (id) { picked[id] = true; });
    pickable().forEach(function (p) {
      if (!picked[p.id]) return;
      (p.needs || []).forEach(function (n) {
        if (!picked[n.id]) out.push(oneLine(p.title) + ' needs ' + oneLine(n.title) + ', which is not picked: it is skipped tonight.');
      });
    });
    return out;
  }
  function takesNext() {   // the choice counts only while it is shown: the switch is on and the panel was not opened from a part's Start
    var P = S.panel;
    return !!(P.next && S.ans && S.ans.takes_next && !P.fromStart);
  }
  function ready() {
    var P = S.panel;
    return !P.busy && (takesNext() || pickedIds().length > 0) && P.until.trim() !== '' && P.cap.trim() !== '';
  }
  function check(on, action, attrs, label) {
    return '<div class="ag-check' + (on ? ' on' : '') + '" role="checkbox" aria-checked="' + (on ? 'true' : 'false') + '" data-ag="' + action + '"' + attrs + '>' +
      '<span class="ag-box">' + (on ? ico('<path d="M3.5 7.2l2.3 2.3 4.7-4.9"/>') : '') + '</span><span>' + label + '</span></div>';
  }
  function panelHtml() {
    var P = S.panel, ans = S.ans;
    var h = '<div class="ag-panel"><div class="ag-ph"><b>' + (P.lines ? 'The all-nighter has started' : 'Pull an all-nighter') + '</b><span class="grow"></span>' +
      '<span class="ib" data-ag="close-panel" title="Close">' + ico('<path d="M4 4l6 6M10 4l-6 6"/>') + '</span></div>';
    if (P.lines) {
      h += '<div class="ag-lines">' + P.lines.map(function (l) { return '<div>' + esc(oneLine(l)) + '</div>'; }).join('') + '</div>';
      return h + '<div class="acts ag-pacts"><span class="btn" data-ag="done">Close</span></div></div>';
    }
    var takes = !!(ans && ans.takes_next) && !P.fromStart;   // the switch runner_next is on
    if (takes) h += check(P.next, 'next', '', TAKES_NEXT);
    if (takes && P.next) h += '<div class="note ag-quiet">' + TAKES_NEXT_NOTE + '</div>';
    else {
      h += '<div class="ag-lab t3">Parts to work</div>';
      var can = pickable();
      if (!can.length) h += '<div class="note">No part can start now.</div>';
      can.forEach(function (p) { h += check(!!P.parts[p.id], 'pick', ' data-part="' + esc(p.id) + '"', esc(oneLine(p.title))); });
      needHints().forEach(function (t) { h += '<div class="note ag-quiet">' + esc(t) + '</div>'; });
    }
    h += '<div class="ag-lab t3">Stop time</div><input class="ag-in" type="time" data-f="until" value="' + esc(P.until) + '" aria-label="Stop time">';
    h += '<div class="ag-lab t3">Cap</div>';
    var kind = capKind();
    if (ans && ans.token_stored && P.week === false && P.program !== 'codex') h += '<div class="note ag-quiet">' + NO_WEEK + '</div>';
    else if (ans && ans.token_stored && P.week === null && P.program !== 'codex') h += '<div class="note ag-quiet">' + ASKING_WEEK + '</div>';
    if (ans && ans.token_stored && P.week === true && P.program !== 'codex') {
      h += '<div class="ag-kinds"><span class="chip' + (kind === 'hours' ? ' on' : '') + '" data-ag="cap-kind" data-value="hours">Helper-hours</span>' +
        '<span class="chip' + (kind === 'percent' ? ' on' : '') + '" data-ag="cap-kind" data-value="percent">% of the Claude subscription’s week</span></div>';
    }
    h += '<input class="ag-in" type="text" inputmode="decimal" data-f="cap" value="' + esc(P.cap) + '" aria-label="Cap">';
    h += '<div class="note ag-quiet">' + (kind === 'percent' ? '% of the Claude subscription’s week' : 'helper-hours, all helpers together') + '</div>';
    h += '<div class="ag-lab t3">Test command</div><input class="ag-in" type="text" data-f="test" value="' + esc(P.test) + '" placeholder="Optional" aria-label="Test command">';
    if (P.test.trim() === '') h += '<div class="note ag-quiet">' + NO_TEST + '</div>';
    if (P.program === 'codex') h += '<div class="ag-gap"></div><div class="note ag-quiet">Codex only</div>';
    else if (ans && ans.codex) h += '<div class="ag-gap"></div>' + check(P.codex, 'codex', '', 'Also start Codex helpers');
    h += '<div class="ag-lab t3">Helpers at once</div><div class="ag-kinds">';
    [1, 2, 3, 4].forEach(function (n) { h += '<span class="chip' + (P.helpers === n ? ' on' : '') + '" data-ag="helpers" data-value="' + n + '">' + n + '</span>'; });
    h += '</div>';
    if (P.error) h += '<div class="ag-err">' + esc(oneLine(P.error)) + '</div>';
    h += '<div class="acts ag-pacts"><span class="btn pri' + (ready() ? '' : ' off') + '"' + (ready() ? ' data-ag="go"' : '') + '>' +
      (P.fromStart ? 'Start' : 'Pull an all-nighter') + '</span></div></div>';
    return h;
  }

  // ---- the review of one agent ----
  function diffHtml(d) {
    var h = '<div class="ag-files">';
    (d.files || []).forEach(function (f) {
      h += '<div class="ag-file"><span class="ag-fp">' + esc(oneLine(f.path)) + '</span><span class="ag-add">+' + esc(f.added) + '</span><span class="ag-del">−' + esc(f.removed) + '</span></div>';
    });
    if (!(d.files || []).length) h += '<div class="note">No file has changed yet.</div>';
    h += '</div><div class="ag-diff">';
    String(d.diff == null ? '' : d.diff).split('\n').forEach(function (l) {
      var c = 'ag-dl';
      if (/^(\+\+\+|---|diff |index |new file mode|deleted file mode|old mode|new mode|similarity index|rename from|rename to|Binary files)/.test(l)) c += ' ag-dm';
      else if (l.charAt(0) === '+') c += ' ag-dp';
      else if (l.charAt(0) === '-') c += ' ag-dn';
      else if (l.indexOf('@@') === 0) c += ' ag-dh';
      h += '<div class="' + c + '">' + esc(l) + '</div>';
    });
    h += '</div>';
    if (d.cut) h += '<div class="note ag-cut">The diff is cut here.</div>';
    return h;
  }
  function reviewHtml(key) {
    var a = agentByKey(key), d = S.diff, planPart = null;
    var pid = a ? a.part.id : (d && d.part ? d.part.id : null);
    plan().parts.forEach(function (p) { if (p.id === pid) planPart = p; });
    var back = '<span class="lk ag-back" data-go="' + (decides() ? '#/helpers' : '#/agents') + '">' + (decides() ? 'Back to AI helpers' : 'Back to Agents') + '</span>';   // stand-in words (picks page)
    var part = d && d.part ? d.part : planPart;   // the title and note; the Done when list is always the plan's own (the diff's is the run's settings)
    var doneWhen = planPart && planPart.done_when && planPart.done_when.items ? planPart.done_when.items : null;
    var left = '<div class="ag-rev-l">' + back;
    if (!a && !d) left += '<div class="note ag-quiet">' + (S.diffFail ? 'No agent with this number here.' : 'Reading the changes…') + '</div>';
    if (part) {
      left += '<div class="ag-rt">' + esc(oneLine(part.title)) + '</div><div class="ag-lab t3">The plan part it answers</div>';
      left += part.note ? '<div class="ag-rnote">' + esc(String(part.note)) + '</div>' : '<div class="note">This part has no note.</div>';
      if (doneWhen && doneWhen.length) {
        left += '<div class="ag-lab t3">Done when' + (planPart.done_when.status === 'draft' ? ' (not accepted yet)' : '') + '</div>';
        doneWhen.forEach(function (it) { left += '<div class="ag-li"><span class="tk"><i></i></span><span>' + esc(oneLine(it)) + '</span></div>'; });
      }
    }
    if (a) {
      left += '<div class="ag-lab t3">The agent</div><div class="ag-ct"><b>' + esc(oneLine(a.program_name || a.program)) + '</b>' + stateHtml(a) + '</div>' +
        planLineHtml(a) + waitingHtml(a);
    }
    left += '</div>';
    var right = '<div class="ag-rev-r">';
    if (a) right += '<div class="ag-rtop">' + mergeHtml(a) + '</div>';
    if (d) {
      right += '<div class="note ag-quiet">' + esc(oneLine(d.branch)) + (d.against ? ' against ' + esc(oneLine(d.against)) : '') + '</div>';
      if (a && a.state === 'running' && !(d.files || []).length) {
        right += '<div class="note ag-quiet">Its changes show here once it ends: the run commits its work when the agent stops.</div>';
      } else {
        if (S.diffHtml == null) S.diffHtml = diffHtml(d);
        right += S.diffHtml;
      }
    } else right += '<div class="note ag-quiet">' + (S.diffFail ? 'The changes could not be read just now.' : 'Reading the changes…') + '</div>';
    return left + right + '</div>';
  }

  // ---- the page ----
  function html(ctx) {
    if (!S.loaded) return S.bad ? '<div class="ag-wrap"><div class="ag-noproj note">The Agents screen could not be read just now.</div></div>' : '';
    if (S.noProject) return '<div class="ag-wrap"><div class="ag-noproj note">' + esc(oneLine(S.noProject)) + '</div></div>';
    var key = reviewKey(ctx);
    if (key) return '<div class="ag-wrap"><div class="ag-body">' + reviewHtml(key) + '</div></div>';
    if (decides()) return '';   // no Agents screen: #/agents opens AI helpers
    return '<div class="ag-wrap">' + stripHtml() + '<div class="ag-body">' + partsHtml() + mainHtml() + (S.panel.open ? panelHtml() : '') + '</div></div>';
  }

  var SCROLLS = ['.ag-parts', '.ag-main', '.ag-panel', '.ag-rev-l', '.ag-rev-r'];
  function draw(el, ctx) {
    ensureDiff(ctx);
    var out = html(ctx);
    if (el._html === out) return;
    var saved = {};
    if (el.querySelector) SCROLLS.forEach(function (sel) { var n = el.querySelector(sel); if (n && n.scrollTop) saved[sel] = n.scrollTop; });
    var typing = typeof document !== 'undefined' ? document.activeElement : null;
    var field = typing && typing.getAttribute ? typing.getAttribute('data-f') : null, s0, s1;
    if (field != null) { s0 = typing.selectionStart; s1 = typing.selectionEnd; }
    U.setHtml(el, out);
    if (!el.querySelector) return;
    SCROLLS.forEach(function (sel) { if (saved[sel]) { var n = el.querySelector(sel); if (n) n.scrollTop = saved[sel]; } });
    if (el.querySelectorAll) {   // each output box stays at the newest line unless the person scrolled up
      var boxes = el.querySelectorAll('.ag-out');
      for (var i = 0; i < boxes.length; i++) {
        var b = boxes[i], k = b.getAttribute('data-out');
        if (S.pin[k] === false) b.scrollTop = S.top[k] || 0;
        else b.scrollTop = b.scrollHeight;
      }
    }
    if (field != null) {
      var n2 = el.querySelector('[data-f="' + field + '"]');
      if (n2) { n2.focus(); try { n2.setSelectionRange(s0, s1); } catch (e) { /* not a text field */ } }
    }
  }
  function onScroll(e) {
    var t = e && e.target, k = t && t.getAttribute ? t.getAttribute('data-out') : null;
    if (!S || k == null) return;
    S.top[k] = t.scrollTop;
    S.pin[k] = t.scrollHeight - t.scrollTop - t.clientHeight < 8;
  }

  // ---- doing things ----
  function render() { App.redraw(); }
  function openPanel(partId, program) {
    var P = S.panel;
    P.open = true; P.lines = null; P.error = null;
    if (partId) {
      P.next = false;
      P.fromStart = true; P.parts = {}; P.parts[partId] = true;
      P.program = program === 'codex' ? 'codex' : null;
      if (P.program === 'codex') {   // Codex has no percent cap: a cap typed as a percent is dropped
        if (P.capKind === 'percent') P.cap = '';
        P.capKind = 'hours';
      }
    } else { P.fromStart = false; P.program = null; }
    loadWeek();
  }
  function loadWeek() {   // asked once when the form opens (or when the first answer comes), kept for the form's life; never in the background
    var P = S.panel;
    if (!P.open || P.week !== null || P.weekReq || P.program === 'codex' || !(S.ans && S.ans.token_stored)) return;
    var req = P.weekReq = {}, mounted = S;
    function got(r) {
      if (S !== mounted || P.weekReq !== req) return;   // the form was closed meanwhile
      if (r && r.status === 'reading' && r.id) { setTimeout(function () { ask(r.id); }, 700); return; }
      P.weekReq = null; P.week = !!(r && r.weekly_reading);
      if (!P.week && P.capKind === 'percent') { P.capKind = 'hours'; P.cap = ''; }   // a number typed as a percent is never read as hours
      render();
    }
    function ask(id) { App.get('/api/agents/weekly/' + encodeURIComponent(id)).then(got, function () { got(null); }); }
    App.post('/api/agents/weekly', {}).then(function (res) { got(res && res.status === 202 ? res.body : null); }, function () { got(null); });
  }
  function closeForm() {   // the form's life ends: the weekly answer and a percent typed under it go
    var P = S.panel;
    P.open = false; P.week = null; P.weekReq = null;
    if (P.capKind === 'percent') { P.capKind = 'hours'; P.cap = ''; }
  }
  function doStart(partId, program) {
    var id = partId + '\u0000' + program;
    if (S.starting[id]) return;
    S.starting[id] = true;
    var mounted = S;
    App.post('/api/agents/start', { part: partId, program: program }).then(function (r) {
      if (S !== mounted) return;
      delete S.starting[id];
      var b = r.body || {};
      if (r.status === 200 && b.ok && b.started === false && b.needs_settings) {
        delete S.startErr[partId];
        openPanel(partId, program);
      } else if (r.status === 200 && b.ok && b.started === false) {
        S.startErr[partId] = refusal(r);
      } else if (r.status === 200 && b.ok) {
        delete S.startErr[partId];
        if (b.agent && S.ans && !agentByKey(b.agent.key)) S.ans.agents = (S.ans.agents || []).concat([b.agent]);
      } else S.startErr[partId] = refusal(r);
      render();
    }, function () {
      if (S !== mounted) return;
      delete S.starting[id];
      S.startErr[partId] = 'The server could not be reached.';
      render();
    });
  }
  function doOvernight() {
    var P = S.panel;
    if (!ready()) return;
    P.busy = true; P.error = null;
    var body = { parts: takesNext() ? [] : pickedIds(), until: P.until.trim(), cap: P.cap.trim() + (capKind() === 'percent' ? '%' : ''),
      test: P.test.trim() === '' ? null : P.test.trim(), codex: !!(P.codex && S.ans && S.ans.codex), helpers: P.helpers };
    if (P.program === 'codex') { body.codex = true; body.program = 'codex'; }
    var mounted = S;
    App.post('/api/agents/overnight', body).then(function (r) {
      if (S !== mounted) return;
      P.busy = false;
      var b = r.body || {};
      if (r.status === 200 && b.ok) P.lines = (b.lines || []).map(String);
      else P.error = refusal(r);
      render();
    }, function () {
      if (S !== mounted) return;
      P.busy = false; P.error = 'The server could not be reached.';
      render();
    });
    render();
  }
  function doMerge(key) {
    if (S.merging[key]) return;
    var a = agentByKey(key);
    if (!a) return;
    delete S.mergeErr[key];
    S.merging[key] = true;
    var mounted = S;
    App.post('/api/agents/' + encodeURIComponent(a.run) + '/' + encodeURIComponent(a.n) + '/merge', {}).then(function (r) {
      if (S !== mounted) return;
      if (!(r.status === 202 && r.body && r.body.ok)) { delete S.merging[key]; S.mergeErr[key] = refusal(r); }
      render();
    }, function () {
      if (S !== mounted) return;
      delete S.merging[key]; S.mergeErr[key] = 'The server could not be reached.';
      render();
    });
    render();
  }

  // ---- events (on the document, so the top bar is covered too) ----
  function onClick(e) {
    if (!S) return;
    var n = e.target && e.target.closest ? e.target.closest('[data-ag]') : null;
    if (!n) return;
    var a = n.getAttribute('data-ag'), P = S.panel;
    if (a === 'start') doStart(n.getAttribute('data-part'), n.getAttribute('data-program'));
    else if (a === 'open-panel') {
      openPanel(null);
      if ((location.hash || '').replace(/\/+$/, '') !== '#/agents') App.go('#/agents'); else render();
    }
    else if (a === 'close-panel') { if (P.lines) S.panel = freshPanel(); else closeForm(); render(); }
    else if (a === 'done') { S.panel = freshPanel(); render(); }
    else if (a === 'pick') { var id = n.getAttribute('data-part'); P.parts[id] = !P.parts[id]; P.error = null; render(); }
    else if (a === 'next') { P.next = !P.next; P.error = null; render(); }
    else if (a === 'cap-kind') { P.capKind = n.getAttribute('data-value') === 'percent' ? 'percent' : 'hours'; P.error = null; render(); }
    else if (a === 'codex') { P.codex = !P.codex; render(); }
    else if (a === 'helpers') { P.helpers = Math.max(1, Math.min(4, parseInt(n.getAttribute('data-value'), 10) || 2)); render(); }
    else if (a === 'go') doOvernight();
    else if (a === 'merge') doMerge(n.getAttribute('data-key'));
  }
  function onInput(e) {
    if (!S) return;
    var t = e.target, f = t && t.getAttribute ? t.getAttribute('data-f') : null;
    if (f == null) return;
    var P = S.panel, v = t.value == null ? '' : String(t.value);
    if (f === 'until') P.until = v;
    else if (f === 'cap') P.cap = v;
    else if (f === 'test') P.test = oneLine(v);
    else return;
    P.error = null;
    render();
  }
  function onKey(e) {
    if (!S || e.key !== 'Escape') return;
    if (S.panel.open && !S.panel.busy) { if (S.panel.lines) S.panel = freshPanel(); else closeForm(); render(); }
  }

  var listeners = null;
  var def = {
    built: true,
    get nav() { return decides() ? 'helpers' : 'agents'; },   // with the switch on the review belongs to AI helpers: there is no Agents row
    topbar: function (ctx) {
      var key = reviewKey(ctx), crumb;
      if (key) {
        var a = S ? agentByKey(key) : null, title = a ? a.part.title : (S && S.diff && S.diff.part ? S.diff.part.title : null);
        crumb = '<div class="crumb"><span class="lk" data-go="' + (decides() ? '#/helpers' : '#/agents') + '">' + (decides() ? 'AI helpers' : 'Agents') + '</span><span class="sep">›</span><span>' + esc(oneLine(title == null ? key : title)) + '</span></div>';   // stand-in words (picks page)
      } else crumb = '<div class="crumb"><span>Agents</span></div>';
      var btn = S && S.noProject || decides() ? '' : '<span class="btn pri" data-ag="open-panel">Pull an all-nighter</span>';   // stand-in words (picks page)
      return crumb + '<span class="grow"></span>' + btn;
    },
    mount: function (el) {
      S = fresh();
      listeners = [['click', onClick], ['input', onInput], ['keydown', onKey]];
      listeners.forEach(function (l) { document.addEventListener(l[0], l[1]); });
      if (el.addEventListener) el.addEventListener('scroll', onScroll, true);
      poll(S);
    },
    draw: function (el, ctx) { if (S) draw(el, ctx); },
    unmount: function (el) {
      (listeners || []).forEach(function (l) { document.removeEventListener(l[0], l[1]); });
      listeners = null;
      if (el && el.removeEventListener) el.removeEventListener('scroll', onScroll, true);
      S = null;
    },
    // the plain functions, so tests can call them
    state: function () { return S; },
    cut: cut,
    runStripHtml: runStripHtml,
    stateHtml: stateHtml,
    reviewPath: reviewPath
  };
  App.screen('agents', def);
})();
