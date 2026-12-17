// The AI helpers screen (docs/app-screens.md): the table of helpers grouped by laptop, the three filter
// chips in the top bar and the side panel for one helper. A classic script that registers with window.App.
(function () {
  'use strict';

  var U = App.util;
  var esc = U.esc, ico = U.ico, ICON = U.ICON, dur = U.dur, clockTime = U.clockTime;

  var DAY_MS = 24 * 3600 * 1000;
  var FILTERS = [['mine', 'Mine'], ['all', 'All laptops'], ['notheard', 'Not heard']];
  var WORD_OF = { stop: 'Stopped', warned: 'Warned', go: 'Carried on' };
  var LAPTOP_ICON = '<rect x="3" y="3.5" width="8" height="5.5" rx="1"/><path d="M1.8 11h10.4"/>';
  var CLOSE_ICON = '<path d="M4 4l6 6M10 4l-6 6"/>';

  var filter = 'all';      // 'mine', 'all' or 'notheard': one lit at a time
  var closed = false;      // the person closed the panel: it stays closed until a row is pressed
  var hadId = false;       // the last draw had a helper in the hash
  var sort = null;         // {id, json}: the sorting for the drawn version
  var watching = null;     // {id, w}: the watch on that sorting
  var tb = null;           // the frame's top bar, where the chips are
  var root = null;         // the page, where the links are pressed
  var lastPicked = null;   // the helper the panel was drawn for last
  var ov = null;           // the Overturn box of a said-back line (App.overturns), made on mount
  var pending = [];        // the listings a person has asked for that nobody has confirmed (GET /api/listings)
  var listing = null;      // the watch on that list
  var busy = {};           // listing id -> true while its confirming or dropping is under way
  var said = {};           // listing id -> the plain reason the last Confirm or Drop was refused
  var ending = {};         // listed helper id -> true while its "End this listing" is waiting for the one confirm
  var tonight = null;      // the newest GET /api/agents answer, read only while the switch orchestrator_decides is on
  var tonightOn = false;   // the reading of it is going
  var tonightGen = 0;   // counts the starts of the reading; see readTonight
  var asking = null;       // the watch on /api/questions, only while the questions switch is on (the raised clashes)

  function natural(a, b) { return String(a).localeCompare(String(b), undefined, { numeric: true }); }
  function ms(iso) { var t = Date.parse(iso); return isNaN(t) ? null : t; }

  // What the frame says about a helper on the drawn version: its row, or null.
  function rowOf(ctx, h) {
    var rows = ctx.work ? ctx.work.rows : [];
    for (var i = 0; i < rows.length; i++) if (rows[i].helper === h.id) return rows[i];
    return null;
  }
  function notHeard(row) { return !!row && (row.kind === 'soon' || row.kind === 'late' || row.kind === 'nohooks'); }
  function noHooksRow(row) { return !!row && row.kind === 'nohooks'; }   // a helper whose program has no hooks: it never hears, so it never waits

  function sortedOf(ctx, h) {   // the helper's entry in the sorting of the drawn version
    if (!sort || !ctx.ver || sort.id !== ctx.ver.id || !sort.json) return null;
    var list = sort.json.helpers || [];
    for (var i = 0; i < list.length; i++) if (list[i].id === h.id) return list[i];
    return null;
  }

  // The line the helper wrote for the drawn version, or '' (the page server cleans it; it is still
  // untrusted text, so it only ever goes into the page through esc).
  function saidOf(ctx, h) {
    if (!ctx.ver) return '';
    var list = h.heard || [];
    for (var i = 0; i < list.length; i++) {
      if (list[i] && list[i].version === ctx.ver.id) {
        return typeof list[i].said === 'string' ? list[i].said : '';
      }
    }
    return '';
  }
  function saidAtOf(ctx, h) {
    var list = h.heard || [];
    for (var i = 0; i < list.length; i++) {
      if (list[i] && ctx.ver && list[i].version === ctx.ver.id) return list[i].said_at;
    }
    return null;
  }
  function saidEntry(ctx, h) {   // the helper's record for the drawn version: the id of its said-back line and any Overturn of it
    var list = h.heard || [];
    for (var i = 0; i < list.length; i++) if (list[i] && ctx.ver && list[i].version === ctx.ver.id) return list[i];
    return null;
  }
  function saidText(line) { return 'Said back: \u201c' + line + '\u201d'; }

  // ---- a raised clash (docs/app-screens.md, "The raised clash") ----
  // Only with the `questions` switch on: the helper's said-back line for the drawn version is a raise when
  // GET /api/questions holds one for that helper and that version. The ways and the line are the helper's words, set as text.
  function raisedOf(ctx, h) {
    var a = asking && asking.w.last();
    if (!a || !Array.isArray(a.raised) || !ctx.ver) return null;
    for (var i = 0; i < a.raised.length; i++) {
      var r = a.raised[i];
      if (r && r.agent && r.agent.id === h.id && r.version === ctx.ver.id && typeof r.id === 'string') return r;
    }
    return null;
  }
  function questionTitle(id) {
    var a = asking && asking.w.last(), list = a && Array.isArray(a.questions) ? a.questions : [];
    for (var i = 0; i < list.length; i++) if (list[i] && list[i].id === id) return String(list[i].title || '');
    return '';
  }
  function raisedHtml(r) {
    var h = '<span class="hp-raise"><span class="hp-mark">Raised a clash</span>';
    var ways = Array.isArray(r.options) ? r.options.filter(function (o) { return typeof o === 'string' && o; }) : [];
    if (ways.length) h += '<span class="hp-ways">' + ways.map(function (o) { return '<span class="hp-way">' + esc(o) + '</span>'; }).join('') + '</span>';
    if (r.question) {
      var t = questionTitle(r.question);
      h += '<span class="hp-asked">The team was asked: <span class="lk" role="link" tabindex="0" data-go="#/question/' +
        esc(encodeURIComponent(r.question)) + '">' + esc(t || 'the question') + '</span></span>';
    } else {
      h += '<span class="btn sm hp-ask" role="button" tabindex="0" data-go="#/question/new?raised=' + esc(encodeURIComponent(r.id)) + '">Ask the team</span>';
    }
    return h + '</span>';
  }

  function helperList(ctx) { return (ctx.helpers && ctx.helpers.helpers) || []; }

  function listedAtOf(h) {   // the time of the listing: the time its one task was taken
    var ws = h.works || [];
    return ws.length && typeof ws[0].at === 'string' ? ws[0].at : null;
  }

  // Two helpers can hold one name (two laptops each listed or added one): the laptop is shown beside the name.
  function sameName(ctx, h, cls) {
    if (!h.laptop) return '';
    var same = helperList(ctx).filter(function (o) { return o.name === h.name; });
    return same.length > 1 ? '<span class="' + cls + '">on ' + esc(h.laptop) + '</span>' : '';
  }

  // ---- ending a confirmed listing ----
  // A listed helper sends no signal, so only the person who listed it can say it is gone. The button asks once; the
  // confirm makes the draft on the server (POST /api/listings/<id>/end) and confirms it the way every person's draft is
  // (App.signDraft). An ended listing shows the way the app shows a part that is no longer there (`pr-gone`) and
  // the dashed grey pill of a helper that cannot hear.
  function endedAtOf(h) { return h.ended && typeof h.ended.at === 'string' ? clockTime(h.ended.at) : ''; }
  function endedWords(h) {   // "Jonathan ended this listing at 11:20."; a finished sub-helper: "Finished at 11:20, before it heard this change."
    if (!h.ended && h.finished) { var fa = h.finished.at ? clockTime(h.finished.at) : ''; return 'Finished' + (fa ? ' at ' + fa : '') + ', before it heard this change.'; }   // stand-in words (picks page)
    return U.personName(h.ended.by) + ' ended this listing' + (endedAtOf(h) ? ' at ' + endedAtOf(h) : '') + '.';
  }
  function endHtml(h) {
    if (!h.listed_by || h.ended || !U.isMine(h)) return '';
    var id = esc(h.id);
    if (!ending[h.id]) return '<div class="acts" style="margin-top:12px"><span class="btn sm ghost" data-hp-end="' + id + '">End this listing</span></div>';
    return '<div class="s12 t2 hp-text" style="margin-top:12px">' + esc('End the listing of ' + h.name + '? Changes made after this leave it out of their counts. ' +
      'Earlier changes keep saying it could not hear.') + '</div>' +
      (said[h.id] ? '<div class="s12 hp-text" style="margin-top:6px">' + esc(stop(said[h.id])) + '</div>' : '') +
      '<div class="acts" style="margin-top:8px"><span class="btn sm pri" data-hp-end-yes="' + id + '">' + (busy[h.id] ? 'Ending\u2026' : 'End this listing') + '</span>' +
      '<span class="btn sm ghost" data-hp-end-no="' + id + '">Keep it</span></div>';
  }
  function endListing(id) {
    if (busy[id]) return;
    busy[id] = true; said[id] = '';
    App.redraw();
    App.post('/api/listings/' + encodeURIComponent(id) + '/end', {}).then(function (r) {
      if (!(r.status === 201 && r.body && r.body.ok)) {
        busy[id] = false; said[id] = r.body && r.body.reason ? r.body.reason : 'The listing could not be ended.';
        return null;
      }
      return App.signDraft(r.body.id, r.body.statement).then(function (res) {
        busy[id] = false;
        if (res.ok) delete ending[id]; else said[id] = res.reason || 'Not confirmed.';
      });
    }, function () { busy[id] = false; said[id] = 'The listing could not be ended.'; }).then(App.redraw);
  }

  function tasks(h) {
    return (h.works || []).map(function (w) { return w.title; }).filter(Boolean).join(', ');
  }

  // The pill of the current version: Stopped, Warned, Carried on, or "Not heard yet" (dashed grey for the
  // first 30 seconds, dashed amber once the frame calls the helper late).
  function pillOf(row) {
    if (row.kind === 'nohooks') return U.noHooksPill();
    if (row.kind === 'soon') return '<span class="pill soon"><span class="dot hollow"></span>Not heard yet</span>';
    return row.kind === 'late' ? U.pill('attn', 'Not heard yet') : U.pill(row.kind, WORD_OF[row.kind]);
  }

  // ---- the first line a helper hears ----
  // The server works it out with the hooks' own code (the change answer's `opening`, one line for each helper), so the
  // page shows the words a hook tells and builds none. It is null for a helper that has already heard when the graph
  // cannot say the line is still the one it heard; the page then shows only when it heard.
  function openingOf(ctx, h) {   // the line, or null (heard, line not known), or '' (nothing is known for this helper)
    if (!sort || !ctx.ver || sort.id !== ctx.ver.id || !sort.json || !sort.json.opening) return '';
    var o = sort.json.opening;
    return Object.prototype.hasOwnProperty.call(o, h.id) ? o[h.id] : '';
  }
  function heardAtOf(ctx, h, row, s) {
    if (s && s.heard_at) return s.heard_at;
    return row && row.path && row.path.heard_at ? row.path.heard_at : null;
  }

  function listOf(names) { return names.length === 1 ? names[0] : names.slice(0, -1).join(', ') + ' and ' + names[names.length - 1]; }

  // The change being told, at the top: its sentence, who made it and when, what it dropped, and how many have heard it.
  function leadHtml(ctx) {
    var ver = ctx.ver;
    if (!ver) return '';
    var who = ver.signer ? U.personName(ver.signer) : '', at = ver.at ? clockTime(ver.at) : '';
    var rows = (ctx.work && ctx.work.rows) || [], heard = rows.filter(function (r) { return r.kind === 'stop' || r.kind === 'warned' || r.kind === 'go'; }).length;
    var after = !!(ver.replaces && ver.replaces.length);
    var sub = after ? (who ? who + '’s change' : 'The change') + (at ? ' at ' + at : '') : (who ? who + ' made the first version' : 'The first version was confirmed') + (at ? ' at ' + at : '');
    if (after && sort && sort.id === ver.id && sort.json && sort.json.dropped) {
      var gone = sort.json.dropped.map(function (d) { return d.title; }).filter(Boolean);
      sub += gone.length ? ' dropped ' + listOf(gone) + '.' : ' drops no part.';
    } else sub += '.';
    var bare = U.noHooksLead(rows.filter(noHooksRow).map(function (r) { return r.tool; }), rows.filter(noHooksRow).map(function (r) { return r.listed_by; })), waits = U.notHeardWords(rows);
    if (rows.length) sub += ' ' + (heard === rows.length ? 'Every ' + AIH(1) + ' has heard it.' : heard + ' of ' + rows.length + ' ' + AIH(2) + ' have heard it.') + (waits ? ' ' + waits : '') + (bare ? ' ' + bare : '');
    return '<div class="hp-lead"><div class="hp-q">' + (ver.sentence ? '“' + esc(ver.sentence) + '”' : '') + '</div><div class="hp-sub">' + esc(sub) + '</div></div>';
  }

  // ---- tonight's run (switch orchestrator_decides) ----
  // What All-Nighter chose for the newest run, its strip and the run's agents, each with the link to the review of its part.
  // The strip, the state words and the review link come from the Agents screen's own functions (screen-agents.js).
  function agentsDef() { return App.screenDef('agents'); }
  var TONIGHT_FAST = 4000, TONIGHT_SLOW = 30000, TONIGHT_DAY = DAY_MS;
  function readTonight() {
    if (tonightOn) return;
    tonightOn = true;
    var gen = ++tonightGen;   // each start of the loop has its own number; a loop whose number is no longer the newest ends, so a quick unmount and remount never leaves two loops asking
    function live() { return tonightOn && gen === tonightGen; }
    (function again() {
      if (!live()) return;
      var gone = false;
      fetch('/api/agents', { cache: 'no-store' }).then(function (r) {
        if (r.status === 404 || r.status === 409) gone = true;   // no project here: not asked again until the screen is opened again
        return r.ok ? r.json() : null;
      }).then(function (j) {
        if (live() && j && j.ok) { tonight = j; App.redraw(); }   // a 404 or 409 shows nothing new and no error
      }).catch(function () { /* keep the last good answer */ }).then(function () {
        if (!live() || gone) return;
        setTimeout(again, tonight && tonight.run && tonight.run.running ? TONIGHT_FAST : TONIGHT_SLOW);   // quick only while a run is running
      });
    })();
  }
  function stopTonight() { tonightOn = false; tonightGen++; tonight = null; }
  function tonightRecent(run) {   // a run that is running, or ended (else began) within the last 24 hours
    if (run.running) return true;
    var at = Date.parse(run.stopped_at || run.started_at || '');
    return !isNaN(at) && Date.now() - at <= TONIGHT_DAY;
  }
  function tonightHtml() {
    var def = agentsDef(), run = tonight && tonight.run;
    if (!def || !run || !tonightRecent(run)) return '';
    var list = (tonight.agents || []).filter(function (a) { return a.run === run.id; });
    var line = tonight.choice && tonight.choice.line ? '<div class="hp-choice">' + esc(String(tonight.choice.line)) + '</div>' : '';
    var h = '<div class="hp-tonight"><div class="hp-tlab">Tonight’s run</div>' + line + def.runStripHtml(run, 'hp');   // stand-in words (picks page)
    list.slice().sort(function (a, b) { return a.n - b.n; }).forEach(function (a) {
      h += '<div class="hp-trow"><span class="hp-tname">' + esc(String(a.name || U.programName(a.program))) + '</span>' +
        '<span class="hp-prog hp-tprog">' + esc(U.programName(a.program)) + '</span>' +
        '<span class="hp-tpart">' + esc(String(a.part && a.part.title || '')) + '</span>' + def.stateHtml(a) +
        '<span class="lk hp-tgo" data-go="' + esc(def.reviewPath(a)) + '">Review changes</span></div>';   // stand-in words (picks page)
    });
    return h + '</div>';
  }

  // ---- listings waiting to be confirmed ----
  // A person's listing of a helper that has no hooks is saved as an unsigned draft (`list-helper`). Each one is a row here
  // that says what confirming records; nothing is recorded until the person presses Confirm and uses their passkey.
  function stop(reason) { return /[.!?]$/.test(reason) ? reason : reason + '.'; }
  function pendingHtml(ctx) {   // a played copy is named "jonathan-replay" but shows the laptop it replays, as the rest of the screen does
    if (!pending.length) return '';
    var h = '<div class="hp-pend">';
    pending.forEach(function (p) {
      var by = U.personName(p.person), id = esc(p.id);
      var laptop = ctx.copies && p.laptop === ctx.copies.copy && ctx.thisLaptop ? ctx.thisLaptop : p.laptop;
      var line = 'Confirming records that ' + by + ' lists ' + p.name + ' (' + U.programName(p.program) + ') with the task \u201c' + p.task +
        '\u201d under the part \u201c' + (p.part_title || p.part) + '\u201d, on the laptop ' + laptop + '. ' + U.noHooksLine(p.program, true) +
        ' Nothing is recorded until it is confirmed.';
      h += '<div class="hp-pr" data-hp-pending="' + id + '"><div class="hp-pt">Listing of ' + esc(p.name) + ' waiting for ' + esc(by) + '</div>' +
        '<div class="hp-ps">' + esc(line) + '</div>';
      if (p.problem) h += '<div class="hp-pp">' + esc('This cannot be confirmed now: ' + stop(p.problem)) + '</div>';
      else if (said[p.id]) h += '<div class="hp-pp">' + esc(stop(said[p.id])) + '</div>';
      h += '<div class="acts">' + (p.problem ? '' :   // a listing that cannot be confirmed has no button: the line above says why, and Drop clears it
        '<span class="btn sm pri" data-hp-confirm="' + id + '">' + (busy[p.id] ? 'Confirming\u2026' : 'Confirm') + '</span>') +
        '<span class="btn sm ghost" data-hp-drop="' + id + '">Drop</span></div></div>';
    });
    return h + '</div>';
  }
  function pendingOf(id) {
    for (var i = 0; i < pending.length; i++) if (pending[i].id === id) return pending[i];
    return null;
  }
  function reloadListings() {
    return App.get('/api/listings').then(function (j) { pending = j && j.listings ? j.listings : []; }, function () { /* keep the list */ });
  }
  function confirmListing(id) {   // the same confirming path every person statement takes (App.signDraft: the person's passkey)
    var p = pendingOf(id);
    if (!p || busy[id]) return;
    busy[id] = true; said[id] = '';
    App.redraw();
    App.signDraft(id, p.statement).then(function (res) {
      busy[id] = false;
      if (!res.ok) said[id] = res.reason || 'Not confirmed.';
      return reloadListings();
    }).then(App.redraw);
  }
  function dropListing(id) {   // removes the unsigned draft and nothing else (POST /api/drafts/<id>/drop)
    if (!pendingOf(id) || busy[id]) return;
    busy[id] = true; said[id] = '';
    App.post('/api/drafts/' + encodeURIComponent(id) + '/drop', {}).then(function (r) {
      busy[id] = false;
      if (!(r.status === 200 && r.body && r.body.ok)) said[id] = r.body && r.body.reason ? r.body.reason : 'The listing could not be dropped.';
      return reloadListings();
    }, function () { busy[id] = false; said[id] = 'The listing could not be dropped.'; }).then(App.redraw);
  }

  // ---- the side column: who heard the change, and the work over time ----
  // Both panels are built from the frame's rows and the helpers' works only; a panel with nothing to say is not drawn.
  var HEARD_KINDS = { stop: 1, warned: 1, go: 1 };
  var WINDOW_MS = DAY_MS;
  var MARK_PCT = 1.5;   // a work with no later time to run to is drawn as a short mark this wide (a share of the axis)

  function heardHtml(ctx, list, ticks) {
    var ver = ctx.ver;
    if (!ver || !ctx.work || !ctx.work.rows.length) return '';
    var items = [];
    list.forEach(function (h) {
      var row = rowOf(ctx, h);
      if (!row || U.endedFor(h, ver)) return;
      var rank = HEARD_KINDS[row.kind] ? 0 : noHooksRow(row) ? 2 : 1;
      items.push({ h: h, row: row, rank: rank });
    });
    if (!items.length) return '';
    items.sort(function (a, b) {
      if (a.rank !== b.rank) return a.rank - b.rank;
      var aw = a.row.wait == null ? Infinity : a.row.wait, bw = b.row.wait == null ? Infinity : b.row.wait;
      if (a.rank === 0 && aw !== bw) return aw - bw;                                  // heard: shortest first
      if (a.rank === 1 && aw !== bw) return aw === Infinity ? 1 : bw === Infinity ? -1 : bw - aw;   // waiting: longest first
      return natural(a.h.name, b.h.name);
    });
    var slowest = 0;
    items.forEach(function (it) { if (it.rank === 0 && it.row.wait != null && it.row.wait > slowest) slowest = it.row.wait; });
    var out = '<div class="hp-card hp-heard"><div class="hd">Who heard the change</div>';   // stand-in words (picks page)
    items.forEach(function (it, i) {
      var row = it.row, secs = '', bar = '';
      if (it.rank === 0 && row.wait != null) {
        secs = '<span class="secs">' + esc(dur(row.wait)) + '</span>';
        bar = '<span class="hp-bar"><span style="width:' + (slowest > 0 ? Math.max(2, Math.round(row.wait / slowest * 100)) : 2) + '%"></span></span>';
      } else if (it.rank === 1 && row.wait != null) {
        ticks.push(['hp-sw-' + i, dur(row.wait)]);
        secs = '<span class="secs" id="hp-sw-' + i + '"></span>';
      }
      out += '<div class="hp-hrow"><span class="hp-hname lk" role="link" tabindex="0" title="' + esc(it.h.name) + '" data-go="#/helpers/' + encodeURIComponent(it.h.id) + '">' +
        esc(it.h.name) + '</span>' + pillOf(row) + secs + bar + '</div>';
    });
    return out + '</div>';
  }

  function partsOf(w) {
    return (w.choices || []).map(function (c) { return c && c.title; }).filter(Boolean);
  }

  function overTimeHtml(ctx, list) {
    var real = ctx.now != null ? ctx.now : Date.now(), now = Math.floor(real / 60000) * 60000, from = now - WINDOW_MS, rows = [], t0 = null;   // the axis end is the whole minute: the screen's html must not change every second
    list.forEach(function (h) {
      var ws = (h.works || []).map(function (w) { return { w: w, at: typeof w.at === 'string' ? ms(w.at) : null }; })
        .filter(function (x) { return x.at != null && x.at >= from && x.at <= real; })
        .sort(function (a, b) { return a.at - b.at; });
      if (!ws.length) return;
      if (t0 == null || ws[0].at < t0) t0 = ws[0].at;
      rows.push({ h: h, ws: ws });
    });
    if (!rows.length) return '';
    rows.sort(function (a, b) { return a.ws[0].at - b.ws[0].at || natural(a.h.name, b.h.name); });
    var span = Math.max(now - t0, 60000), leftT = clockTime(new Date(t0).toISOString()), rightT = clockTime(new Date(t0 + span).toISOString());
    function pct(t) { return Math.min(100, Math.max(0, (t - t0) / span * 100)); }
    var out = '<div class="hp-card hp-over"><div class="hd">Work over time</div>' +   // stand-in words (picks page)
      '<div class="hp-axis"><span class="secs">' + esc(leftT) + '</span>' + (rightT !== leftT ? '<span class="secs">' + esc(rightT) + '</span>' : '') + '</div>';
    rows.forEach(function (r) {
      var seen = r.h.last_seen ? ms(r.h.last_seen) : null;
      var track = '<div class="hp-track">';
      r.ws.forEach(function (x, i) {
        var left = pct(x.at), end = i + 1 < r.ws.length ? r.ws[i + 1].at : (seen != null && seen > x.at ? seen : null);
        var width = end == null ? MARK_PCT : Math.max(MARK_PCT, pct(end) - left);
        if (left + width > 100) left = Math.max(0, 100 - width);
        var parts = partsOf(x.w);
        var tip = String(x.w.title || '') + ', ' + clockTime(x.w.at) + (parts.length ? '. Parts: ' + parts.join(', ') : '');   // stand-in words (picks page)
        track += '<span class="hp-seg" title="' + esc(tip) + '" style="left:' + left.toFixed(2) + '%;width:' + width.toFixed(2) + '%"></span>';
      });
      if (seen != null && seen >= t0) track += '<span class="hp-seen" title="' + esc('Last step ' + clockTime(r.h.last_seen)) + '" style="left:' + pct(seen).toFixed(2) + '%"></span>';   // stand-in words (picks page)
      track += '</div>';
      out += '<div class="hp-orow"><span class="hp-hname lk" role="link" tabindex="0" title="' + esc(r.h.name) + '" data-go="#/helpers/' + encodeURIComponent(r.h.id) + '">' + esc(r.h.name) + '</span>' + track;
      r.ws.forEach(function (x) {
        var parts = partsOf(x.w);
        out += '<div class="tl"><span class="t">' + esc(clockTime(x.w.at)) + '</span><span class="hp-wt">' + esc(String(x.w.title || '')) +
          (parts.length ? '<span class="hp-parts">' + esc('Parts: ' + parts.join(', ')) + '</span>' : '') + '</span></div>';   // stand-in words (picks page)
      });
      out += '</div>';
    });
    return out + '</div>';
  }

  function sideHtml(ctx, list, ticks) {
    var inner = heardHtml(ctx, list, ticks) + overTimeHtml(ctx, list);
    return inner ? '<aside class="hp-side">' + inner + '</aside>' : '';
  }

  // ---- the table ----
  function groups(ctx, list) {   // this laptop's group first, then by name; no laptop last
    var by = {}, names = [], none = [];
    list.forEach(function (h) {
      if (!h.laptop) { none.push(h); return; }
      if (!by[h.laptop]) { by[h.laptop] = []; names.push(h.laptop); }
      by[h.laptop].push(h);
    });
    names.sort(function (a, b) {
      var ah = a === ctx.thisLaptop, bh = b === ctx.thisLaptop;
      if (ah !== bh) return ah ? -1 : 1;
      return natural(a, b);
    });
    var out = names.map(function (n) { return { name: n, here: n === ctx.thisLaptop, list: by[n] }; });
    if (none.length) out.push({ name: '', here: false, list: none });
    out.forEach(function (g) {
      g.list.sort(function (a, b) { return natural(a.name, b.name); });
    });
    return out;
  }

  // One row per helper: its name with the program under it, its task, and what it heard: the pill, the first line it
  // heard and what it said back. The seconds it took to hear are not shown here (the panel has them).
  function builtOf(ctx, h) {
    var row = rowOf(ctx, h), s = sortedOf(ctx, h);
    return row && s && s.built_before_heard ? String(s.built_before_heard) : '';
  }

  function rowHtml(ctx, h, selectedId, built) {
    var row = rowOf(ctx, h), s = sortedOf(ctx, h), line = openingOf(ctx, h), said = saidOf(ctx, h);
    var bare = noHooksRow(row), late = notHeard(row) && !bare, over = U.endedFor(h, ctx.ver), before = !!h.ended && !over;   // `before`: ended, but this change was signed before the ending
    var raised = raisedOf(ctx, h);
    if (raised && !said) said = String(raised.line || '');
    if (line === null) {   // heard, and the log shows a change since: no quote (a row the frame still calls not heard has none to show)
      var at = heardAtOf(ctx, h, row, s);
      line = !late && at && ms(at) != null ? 'Heard at ' + clockTime(at) + '.' : '';
    }
    var told = over ? endedWords(h) : bare ? U.noHooksLine(row.tool, row.listed_by) : late ? (line ? 'Waiting for its next step. It will hear: “' + line + '”' : 'Waiting for its next step.') : line;
    return '<div class="tr h6 hp-row' + (over ? ' pr-gone' : '') + (h.id === selectedId ? ' sel' : '') + '" data-go="#/helpers/' +
      encodeURIComponent(h.id) + '"><span class="nm">' + U.avatar(U.helperLetter(h)) +
      '<span class="hp-name" title="' + esc(h.name) + '">' + esc(h.name) + '</span>' +
      (U.isMine(h) ? '<span class="mine">yours</span>' : '') +
      '<span class="hp-prog">' + esc(U.programName(h.tool)) + '</span>' +
      (h.listed_by ? '<span class="hp-prog hp-listed">' + esc('Listed by ' + U.personName(h.listed_by)) + '</span>' : '') + sameName(ctx, h, 'hp-prog') + '</span>' +
      '<span class="hp-task">' + esc(tasks(h)) + '</span>' +
      '<span class="hp-told' + (late ? ' pending' : '') + '">' + (over ? U.endedPill(h) : row ? pillOf(row) : '') + (told ? '<span class="hp-line">' + esc(told) + '</span>' : '') +
      (before ? ' <span class="hp-line">' + esc(endedWords(h)) + '</span>' : '') +
      (said && !over ? '<span class="hp-said">' + esc('It said back: “' + said + '”') + '</span>' : '') +
      (raised && !over ? raisedHtml(raised) : '') + '</span>' +
      (built ? '<span class="hp-built">' + (builtOf(ctx, h) ? esc(builtOf(ctx, h)) : '<span class="t3">—</span>') + '</span>' : '') + '</div>';
  }

  function filtered(ctx) {
    return helperList(ctx).filter(function (h) {
      if (filter === 'mine') return U.isMine(h);
      if (filter === 'notheard') return notHeard(rowOf(ctx, h));
      return true;
    });
  }

  function tableHtml(ctx, list, selectedId, ticks) {
    var built = list.some(function (h) { return !!builtOf(ctx, h); });   // the column shows only when something is in it
    var h = '<div class="tfull hp-table' + (built ? ' hp-hasbuilt' : '') + '"><div class="hp-col">' + (App.connection ? App.connection.html() : '') + leadHtml(ctx) + tonightHtml() + pendingHtml(ctx) +
      '<div class="th h6"><span>Helper</span><span>Task</span><span>What it heard</span>' + (built ? '<span>Built before it heard</span>' : '') + '</div>';
    groups(ctx, list).forEach(function (g) {
      h += '<div class="thd">' + ico(LAPTOP_ICON) + esc(g.name) + '<span class="n">' + g.list.length + '</span>' +
        (g.here ? '<span class="n">(this laptop)</span>' : '') + '</div>';
      g.list.forEach(function (x) { h += rowHtml(ctx, x, selectedId, built); });
    });
    if (!list.length && ctx.helpers) h += '<div class="hp-empty t3 s12">No ' + AIH(2) + ' here.</div>';
    return h + '</div>' + sideHtml(ctx, list, ticks) + '</div>';
  }

  // ---- the side panel ----
  function secsHtml(row, ticks) {   // the panel's seconds: a ticking one for a helper that has not heard
    if (row.wait == null || noHooksRow(row)) return '';
    if (!notHeard(row)) return '<span class="secs">' + esc(dur(row.wait)) + '</span>';
    ticks.push(['hp-pwait', dur(row.wait)]);
    return '<span class="secs" id="hp-pwait"></span>';
  }

  function panelHtml(ctx, h, ticks) {
    var row = rowOf(ctx, h), ver = ctx.ver;
    var owner = U.ownerOf(h), name = owner ? U.personName(owner) : null;
    var out = '<aside class="hpanel"><div class="ph">' + U.avatar(U.helperLetter(h)) +
      '<span class="hp-pname" title="' + esc(h.name) + '">' + esc(h.name) + '</span>' + sameName(ctx, h, 'hp-prog') + '<span class="ib" data-go="#/helpers">' + ico(CLOSE_ICON) + '</span></div>';
    if (h.tool) {
      out += '<div class="pr"><span class="k">Program</span><span class="v">' + esc(U.programName(h.tool)) +
        (h.laptop ? ', on ' + esc(h.laptop) : '') + '</span></div>';
    }
    if (h.listed_by) {
      var listedWhen = listedAtOf(h);
      var listedEnd = h.ended ? ', ended' + (endedAtOf(h) ? ' at ' + endedAtOf(h) : '') : '';
      out += '<div class="pr"><span class="k">Listed</span><span class="v">' + esc('by ' + U.personName(h.listed_by) + (listedWhen ? ' at ' + clockTime(listedWhen) : '') + listedEnd) + '</span></div>';
    }
    var task = tasks(h);
    if (task) out += '<div class="pr"><span class="k">Task</span><span class="v">' + esc(task) + '</span></div>';
    var over = U.endedFor(h, ver), before = !!h.ended && !over;
    out += '<div class="pr"><span class="k">Last change</span><span class="v">' +
      (over ? U.endedPill(h) : row ? pillOf(row) + secsHtml(row, ticks) : '<span class="t3">—</span>') + '</span></div>';
    var bare = noHooksRow(row), wait = notHeard(row);
    if (over) {
      out += '<div class="s12 t2 hp-text" style="margin-top:12px">' + esc(endedWords(h) + (h.ended ? ' Changes made after that do not count it.' : '')) + '</div>';
    } else if (bare) {
      out += '<div class="s12 t2 hp-text" style="margin-top:12px">' + esc(U.noHooksLine(row.tool, row.listed_by)) + '</div>';
    } else if (wait) {
      var text = '';
      if (h.last_seen) text += 'No step since ' + clockTime(h.last_seen) + '. ';
      text += 'It has either stopped or is in the middle of work it started before the change. ' +
        'It will hear at its next step, and anything it builds before then is marked “built before it heard”. ' +
        'Nothing for you to do: if it has stopped, ' + (name || 'its owner') + ' starts it again.';
      out += '<div class="s12 t2 hp-text" style="margin-top:12px">' + esc(text) + '</div>';
    }
    if (before) out += '<div class="s12 t2 hp-text" style="margin-top:6px">' + esc(endedWords(h)) + '</div>';
    out += endHtml(h);
    if (ver) {
      out += '<div class="acts" style="margin-top:12px">';
      var msg = wait && !bare ? openingOf(ctx, h) : '';   // the exact line the helper will hear; with none known there is nothing to copy
      if (msg) out += U.copyButtonHtml(msg, 'Copy a message for ' + (name || 'its owner'));
      out += '<span class="btn sm ghost" data-go="#/change/' + encodeURIComponent(ver.id) + '">Open the change</span></div>';
    }
    if (ver && (row || h.ended)) {
      var lines = [], seen = h.last_seen && ms(h.last_seen), at = ms(ver.at);
      if (h.listed_by) {   // a listed helper writes no steps: its first line is the listing
        var listedAt = listedAtOf(h);
        lines.push({ m: listedAt ? ms(listedAt) : null, h: '<div class="tl"><span class="t">' + (listedAt ? clockTime(listedAt) : '') + '</span><span>' + esc('Listed by ' + U.personName(h.listed_by) + '.') + '</span></div>' });
      } else if (seen != null && at != null && seen < at) {
        lines.push({ m: seen, h: '<div class="tl"><span class="t">' + clockTime(h.last_seen) + '</span><span>Last reported step</span></div>' });
      }
      if (row) lines.push({ m: at, h: '<div class="tl"><span class="t">' + clockTime(ver.at) + '</span><span>The change was confirmed.' +
        (bare ? ' It cannot hear.' : wait ? ' It has not heard.' : '') + '</span></div>' });
      if (row && !wait && row.path && row.path.heard_at) {
        lines.push({ m: ms(row.path.heard_at), h: '<div class="tl"><span class="t">' + clockTime(row.path.heard_at) + '</span><span>It heard.</span></div>' });
      }
      var said = saidOf(ctx, h), saidAt = saidAtOf(ctx, h);
      if (said) {
        lines.push({ m: typeof saidAt === 'string' ? ms(saidAt) : null, h: '<div class="tl"><span class="t">' + (typeof saidAt === 'string' && ms(saidAt) != null ? clockTime(saidAt) : '') +
          '</span><span class="hp-saidtl">' + esc(saidText(said)) + '</span></div>' });
        var entry = saidEntry(ctx, h);
        if (ov && App.switchOn('decided') && entry && entry.said_id) {   // the same Overturn as on the Product feed
          lines.push({ m: null, h: '<div class="hp-ov">' + ov.box(entry.said_id, entry.said_overturned) + '</div>' });
        }
      }
      if (h.ended) {   // the lines go by time: a line after the ending comes after it
        var endLine = { m: h.ended.at ? ms(h.ended.at) : null, h: '<div class="tl"><span class="t">' + endedAtOf(h) + '</span><span>' + esc('Listing ended by ' + U.personName(h.ended.by) + '.') + '</span></div>' };
        var pos = lines.length;
        if (endLine.m != null) for (var k = 0; k < lines.length; k++) if (lines[k].m != null && lines[k].m > endLine.m) { pos = k; break; }
        lines.splice(pos, 0, endLine);
      }
      var tl = lines.map(function (l) { return l.h; }).join('');
      out += '<div class="hd">Timeline<span class="n"></span></div>' + tl;
    }
    return out + '</aside>';
  }

  // ---- the screen ----
  function onTopBar(e) {   // the three chips are the only things in the top bar this screen answers
    var chip = e.target && e.target.closest ? e.target.closest('[data-hp-filter]') : null;
    if (!chip) return;
    filter = chip.getAttribute('data-hp-filter');
    App.redraw();
  }

  // Pressing the X (or any link to #/helpers) closes the panel, also when it opened by itself and the hash
  // does not change; pressing a row opens it again. The frame follows the link; this only keeps the state.
  function onPress(e) {
    var en = e.target && e.target.closest ? (e.target.closest('[data-hp-end]') || e.target.closest('[data-hp-end-yes]') || e.target.closest('[data-hp-end-no]')) : null;
    if (en) {
      var eid = en.getAttribute('data-hp-end') || en.getAttribute('data-hp-end-yes') || en.getAttribute('data-hp-end-no');
      if (en.getAttribute('data-hp-end-yes')) endListing(eid);
      else { if (en.getAttribute('data-hp-end')) ending[eid] = true; else { delete ending[eid]; said[eid] = ''; } App.redraw(); }
      return;
    }
    var c = e.target && e.target.closest ? (e.target.closest('[data-hp-confirm]') || e.target.closest('[data-hp-drop]')) : null;
    if (c) {
      if (c.getAttribute('data-hp-confirm')) confirmListing(c.getAttribute('data-hp-confirm'));
      else dropListing(c.getAttribute('data-hp-drop'));
      return;
    }
    var n = e.target && e.target.closest ? e.target.closest('[data-go]') : null;
    var to = n ? n.getAttribute('data-go') : null;
    if (to === '#/helpers') closed = true;
    else if (to && to.indexOf('#/helpers/') === 0) closed = false;
    else return;
    App.redraw();
  }

  function T7() { return !!(App.switchOn && App.switchOn('tabs_seven')); }
  function AIH(n) { return T7() ? (n === 1 ? 'agent' : 'agents') : (n === 1 ? 'AI helper' : 'AI helpers'); }

  function topbar() {
    var h = '<div class="crumb"><span>' + (T7() ? 'Agents' : 'AI helpers') + '</span></div><span style="width:8px"></span>';
    FILTERS.forEach(function (f) {
      h += '<span class="chip' + (filter === f[0] ? ' on' : '') + '" data-hp-filter="' + f[0] + '">' + f[1] + '</span>';
    });
    return h + '<span class="grow"></span>' + U.topRight('Find a helper');
  }

  function stopWatching() {
    if (watching) watching.w.stop();
    watching = null; sort = null;
  }
  function stopListings() {
    if (listing) listing.stop();
    listing = null; pending = []; busy = {}; said = {}; ending = {};
  }
  function watchRaised() {   // the raised clashes: asked for only while the questions switch is on
    var want = App.switchOn('questions');
    if (!want && asking) { asking.w.stop(); asking = null; }
    if (want && !asking) asking = { w: App.watch('/api/questions', 5000, null) };
  }

  function onOvClick(e) { if (ov) ov.click(e); }
  function onOvInput(e) { if (ov) ov.input(e); }

  function mount() {
    ov = App.overturns({ redraw: App.redraw });
    document.addEventListener('click', onOvClick);
    document.addEventListener('input', onOvInput);
    filter = 'all'; closed = false; hadId = false;
    stopWatching();
    lastPicked = null;
    stopListings();
    if (App.connection) App.connection.mount();
    listing = App.watch('/api/listings', 3000, function (json) { pending = json && json.listings ? json.listings : []; });
    tb = document.getElementById('tb');
    if (tb) tb.addEventListener('click', onTopBar);
    root = document.getElementById('root');
    if (root) root.addEventListener('click', onPress);
  }

  function unmount() {
    document.removeEventListener('click', onOvClick);
    document.removeEventListener('input', onOvInput);
    ov = null;
    stopWatching();
    stopListings();
    stopTonight();
    if (App.connection) App.connection.unmount();
    if (asking) asking.w.stop();
    asking = null;
    if (tb && tb.removeEventListener) tb.removeEventListener('click', onTopBar);
    if (root && root.removeEventListener) root.removeEventListener('click', onPress);
    tb = null; root = null;
  }

  function watchSorting(ctx) {   // the sorting of the drawn version, asked for again while the screen is shown
    var id = ctx.ver ? ctx.ver.id : null;
    if (watching && watching.id === id) return;
    stopWatching();
    if (!id) return;
    watching = { id: id, w: App.watch('/api/changes/' + encodeURIComponent(id), 2000, function (json) {
      if (watching && watching.id === id) sort = { id: id, json: json };
    }) };
  }

  // The scroll positions of the table and the panel; the function it returns puts them back.
  function keepScroll(el, keepPanel) {
    var sel = ['.hp-table', keepPanel ? '.hpanel' : null];
    var tops = sel.map(function (q) { var n = q && el.querySelector && el.querySelector(q); return n ? n.scrollTop : 0; });
    return function () {
      sel.forEach(function (q, i) {
        var n = q && el.querySelector && el.querySelector(q);
        if (n && tops[i]) n.scrollTop = tops[i];
      });
    };
  }

  function draw(el, ctx) {
    if (App.switchOn('orchestrator_decides')) readTonight(); else if (tonightOn) stopTonight();
    watchSorting(ctx);
    watchRaised();
    var id = ctx.params && ctx.params[0] ? ctx.params[0] : null;
    if (id) closed = false;
    else if (hadId) closed = true;   // from a selected helper to #/helpers (back, the side bar): the panel is closed
    hadId = !!id;
    var list = filtered(ctx);
    var selectedId = id;
    if (!id && !closed && ctx.work) {   // the first helper the frame calls late
      for (var i = 0; i < ctx.work.rows.length; i++) {
        if (ctx.work.rows[i].kind === 'late') { selectedId = ctx.work.rows[i].helper; break; }
      }
    }
    var picked = null;   // the panel shows only for a helper in the table as filtered
    list.forEach(function (h) { if (h.id === selectedId) picked = h; });
    var ticks = [];
    var html = '<div class="split">' + tableHtml(ctx, list, picked ? picked.id : null, ticks) +
      (picked ? panelHtml(ctx, picked, ticks) : '') + '</div>';
    var scrolls = el._html !== html ? keepScroll(el, picked && lastPicked === picked.id) : null;
    App.keepJudgeFocus(el, function () { U.setHtml(el, html); });
    if (scrolls) scrolls();
    lastPicked = picked ? picked.id : null;
    ticks.forEach(function (t) {   // the counters, set in place
      var n = document.getElementById(t[0]), text = esc(t[1]);
      if (n && n.innerHTML !== text) n.innerHTML = text;
    });
  }

  App.screen('helpers', { built: true, nav: 'helpers', topbar: topbar, mount: mount, draw: draw, unmount: unmount });
})();
