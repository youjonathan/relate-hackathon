// The AI helpers screen (docs/app-screens.md): the table of helpers grouped by laptop, the three filter
// chips in the top bar and the side panel for one helper. A classic script that registers with window.App.
(function () {
  'use strict';

  var U = App.util;
  var esc = U.esc, ico = U.ico, ICON = U.ICON, dur = U.dur, clockTime = U.clockTime;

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

  function natural(a, b) { return String(a).localeCompare(String(b), undefined, { numeric: true }); }
  function ms(iso) { var t = Date.parse(iso); return isNaN(t) ? null : t; }

  // What the frame says about a helper on the drawn version: its row, or null.
  function rowOf(ctx, h) {
    var rows = ctx.work ? ctx.work.rows : [];
    for (var i = 0; i < rows.length; i++) if (rows[i].helper === h.id) return rows[i];
    return null;
  }
  function notHeard(row) { return !!row && (row.kind === 'soon' || row.kind === 'late'); }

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

  function helperList(ctx) { return (ctx.helpers && ctx.helpers.helpers) || []; }

  function tasks(h) {
    return (h.works || []).map(function (w) { return w.title; }).filter(Boolean).join(', ');
  }

  // The pill of the current version: Stopped, Warned, Carried on, or "Not heard yet" (dashed grey for the
  // first 30 seconds, dashed amber once the frame calls the helper late).
  function pillOf(row) {
    if (row.kind === 'soon') return '<span class="pill soon"><span class="dot hollow"></span>Not heard yet</span>';
    return row.kind === 'late' ? U.pill('attn', 'Not heard yet') : U.pill(row.kind, WORD_OF[row.kind]);
  }

  // ---- the first line a helper hears ----
  // The same sentence the hooks tell a helper first (hooks.opening_text), worked out here from the version and the
  // helper's entry in its sorting: who made the change and when, and, for a stopped helper, which dropped part its
  // task served.
  function plainName(t) { t = String(t == null ? '' : t).replace(/[\u0000-\u001f\u007f\s]+/g, ' ').trim(); return t.length <= 40 ? t : t.slice(0, 39).replace(/\s+$/, '') + '…'; }
  function listOf(names) { return names.length === 1 ? names[0] : names.slice(0, -1).join(', ') + ' and ' + names[names.length - 1]; }
  function uniq(list) { return list.filter(function (x, i) { return list.indexOf(x) === i; }); }

  function droppedRoot(entry, ver, choiceId) {   // the part the version drops itself that this one is dropped under, from the helper's path
    var links = (entry.path && entry.path.links) || [], names = {};
    ((entry.path && entry.path.items) || []).forEach(function (it) { names[it.id] = it.name; });
    var at = choiceId;
    for (var n = 0; n < 30; n++) {
      var up = null;
      for (var i = 0; i < links.length; i++) {
        if (links[i].link === 'DROPS' && links[i].from === ver.id && links[i].to === at) return names[at] || null;
        if (links[i].link === 'PART_OF' && links[i].from === at) up = links[i].to;
      }
      if (!up || up === ver.id) return null;
      at = up;
    }
    return null;
  }

  function openingLine(ver, entry) {
    if (!ver || !entry) return '';
    var who = plainName(U.personName(ver.signer) || 'someone'), at = ver.at ? clockTime(ver.at) : '';
    var made = who + ' made a change' + (at ? ' at ' + at + '.' : '.');
    if (entry.answer === 'stop') {
      var served = [], roots = [];
      (entry.why || []).forEach(function (w) {
        if (w.way !== 'dropped choice') return;
        var root = droppedRoot(entry, ver, w.choice);
        if (root) { served.push(plainName(w.choice_title)); roots.push(plainName(root)); }
      });
      served = uniq(served); roots = uniq(roots);
      if (!served.length) return made + ' The part your task serves is no longer in the product. Stop.';
      var withs = served.filter(function (x) { return roots.indexOf(x) < 0; });
      var first = listOf(roots) + (roots.length === 1 ? ' was' : ' were') + ' dropped by ' + who + (at ? ' at ' + at : '');
      var task;
      if (withs.length) {
        first += ', and ' + listOf(withs) + ' with ' + (roots.length === 1 ? 'it' : 'them');
        task = listOf(served) + (served.length === 1 ? ' was your task.' : ' were your tasks.');
      } else task = served.length === 1 ? 'That was your task.' : 'Those were your tasks.';
      return first + '. ' + task + ' Stop.';
    }
    if (entry.answer === 'warning') return made + ' Your task may be affected.';
    if (entry.answer === 'carry on') return made + ' Your task carries on.';
    return made;
  }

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
    if (rows.length) sub += ' ' + (heard === rows.length ? 'Every AI helper has heard it.' : heard + ' of ' + rows.length + ' AI helpers have heard it.');
    return '<div class="hp-lead"><div class="hp-q">' + (ver.sentence ? '“' + esc(ver.sentence) + '”' : '') + '</div><div class="hp-sub">' + esc(sub) + '</div></div>';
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
    var row = rowOf(ctx, h), s = sortedOf(ctx, h), line = openingLine(ctx.ver, s), said = saidOf(ctx, h);
    var late = notHeard(row);
    var told = late ? (line ? 'Waiting for its next step. It will hear: “' + line + '”' : 'Waiting for its next step.') : line;
    return '<div class="tr h6 hp-row' + (h.id === selectedId ? ' sel' : '') + '" data-go="#/helpers/' +
      encodeURIComponent(h.id) + '"><span class="nm">' + U.avatar(U.helperLetter(h)) +
      '<span class="hp-name" title="' + esc(h.name) + '">' + esc(h.name) + '</span>' +
      (U.isMine(h) ? '<span class="mine">yours</span>' : '') +
      '<span class="hp-prog">' + esc(U.programName(h.tool)) + '</span></span>' +
      '<span class="hp-task">' + esc(tasks(h)) + '</span>' +
      '<span class="hp-told' + (late ? ' pending' : '') + '">' + (row ? pillOf(row) : '') + (told ? '<span class="hp-line">' + esc(told) + '</span>' : '') +
      (said ? '<span class="hp-said">' + esc('It said back: “' + said + '”') + '</span>' : '') + '</span>' +
      (built ? '<span class="hp-built">' + (builtOf(ctx, h) ? esc(builtOf(ctx, h)) : '<span class="t3">—</span>') + '</span>' : '') + '</div>';
  }

  function filtered(ctx) {
    return helperList(ctx).filter(function (h) {
      if (filter === 'mine') return U.isMine(h);
      if (filter === 'notheard') return notHeard(rowOf(ctx, h));
      return true;
    });
  }

  function tableHtml(ctx, list, selectedId) {
    var built = list.some(function (h) { return !!builtOf(ctx, h); });   // the column shows only when something is in it
    var h = '<div class="tfull hp-table' + (built ? ' hp-hasbuilt' : '') + '"><div class="hp-col">' + leadHtml(ctx) +
      '<div class="th h6"><span>Helper</span><span>Task</span><span>What it heard</span>' + (built ? '<span>Built before it heard</span>' : '') + '</div>';
    groups(ctx, list).forEach(function (g) {
      h += '<div class="thd">' + ico(LAPTOP_ICON) + esc(g.name) + '<span class="n">' + g.list.length + '</span>' +
        (g.here ? '<span class="n">(this laptop)</span>' : '') + '</div>';
      g.list.forEach(function (x) { h += rowHtml(ctx, x, selectedId, built); });
    });
    if (!list.length && ctx.helpers) h += '<div class="hp-empty t3 s12">No AI helpers here.</div>';
    return h + '</div></div>';
  }

  // ---- the side panel ----
  function secsHtml(row, ticks) {   // the panel's seconds: a ticking one for a helper that has not heard
    if (row.wait == null) return '';
    if (!notHeard(row)) return '<span class="secs">' + esc(dur(row.wait)) + '</span>';
    ticks.push(['hp-pwait', dur(row.wait)]);
    return '<span class="secs" id="hp-pwait"></span>';
  }

  function panelHtml(ctx, h, ticks) {
    var row = rowOf(ctx, h), ver = ctx.ver;
    var owner = U.ownerOf(h), name = owner ? U.personName(owner) : null;
    var out = '<aside class="hpanel"><div class="ph">' + U.avatar(U.helperLetter(h)) +
      '<span class="hp-pname" title="' + esc(h.name) + '">' + esc(h.name) + '</span><span class="ib" data-go="#/helpers">' + ico(CLOSE_ICON) + '</span></div>';
    if (h.tool) {
      out += '<div class="pr"><span class="k">Program</span><span class="v">' + esc(U.programName(h.tool)) +
        (h.laptop ? ', on ' + esc(h.laptop) : '') + '</span></div>';
    }
    var task = tasks(h);
    if (task) out += '<div class="pr"><span class="k">Task</span><span class="v">' + esc(task) + '</span></div>';
    out += '<div class="pr"><span class="k">Last change</span><span class="v">' +
      (row ? pillOf(row) + secsHtml(row, ticks) : '<span class="t3">—</span>') + '</span></div>';
    var wait = notHeard(row);
    if (wait) {
      var text = '';
      if (h.last_seen) text += 'No step since ' + clockTime(h.last_seen) + '. ';
      text += 'It has either stopped or is in the middle of work it started before the change. ' +
        'It will hear at its next step, and anything it builds before then is marked “built before it heard”. ' +
        'Nothing for you to do: if it has stopped, ' + (name || 'its owner') + ' starts it again.';
      out += '<div class="s12 t2 hp-text" style="margin-top:12px">' + esc(text) + '</div>';
    }
    if (ver) {
      out += '<div class="acts" style="margin-top:12px">';
      if (wait) out += '<span class="btn sm inert">' + ico(ICON.copy) + 'Copy a message for ' + esc(name || 'its owner') + '</span>';
      out += '<span class="btn sm ghost" data-go="#/change/' + encodeURIComponent(ver.id) + '">Open the change</span></div>';
    }
    if (ver && row) {
      var tl = '', seen = h.last_seen && ms(h.last_seen), at = ms(ver.at);
      if (seen != null && at != null && seen < at) {
        tl += '<div class="tl"><span class="t">' + clockTime(h.last_seen) + '</span><span>Last reported step</span></div>';
      }
      tl += '<div class="tl"><span class="t">' + clockTime(ver.at) + '</span><span>The change was confirmed.' +
        (wait ? ' It has not heard.' : '') + '</span></div>';
      if (!wait && row.path && row.path.heard_at) {
        tl += '<div class="tl"><span class="t">' + clockTime(row.path.heard_at) + '</span><span>It heard.</span></div>';
      }
      var said = saidOf(ctx, h), saidAt = saidAtOf(ctx, h);
      if (said) {
        tl += '<div class="tl"><span class="t">' + (typeof saidAt === 'string' && ms(saidAt) != null ? clockTime(saidAt) : '') +
          '</span><span class="hp-saidtl">' + esc(saidText(said)) + '</span></div>';
        var entry = saidEntry(ctx, h);
        if (ov && App.switchOn('decided') && entry && entry.said_id) {   // the same Overturn as on the Product feed
          tl += '<div class="hp-ov">' + ov.box(entry.said_id, entry.said_overturned) + '</div>';
        }
      }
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
    var n = e.target && e.target.closest ? e.target.closest('[data-go]') : null;
    var to = n ? n.getAttribute('data-go') : null;
    if (to === '#/helpers') closed = true;
    else if (to && to.indexOf('#/helpers/') === 0) closed = false;
    else return;
    App.redraw();
  }

  function topbar() {
    var h = '<div class="crumb"><span>AI helpers</span></div><span style="width:8px"></span>';
    FILTERS.forEach(function (f) {
      h += '<span class="chip' + (filter === f[0] ? ' on' : '') + '" data-hp-filter="' + f[0] + '">' + f[1] + '</span>';
    });
    return h + '<span class="grow"></span>' + U.topRight('Find a helper');
  }

  function stopWatching() {
    if (watching) watching.w.stop();
    watching = null; sort = null;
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
    watchSorting(ctx);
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
    var html = '<div class="split">' + tableHtml(ctx, list, picked ? picked.id : null) +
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
