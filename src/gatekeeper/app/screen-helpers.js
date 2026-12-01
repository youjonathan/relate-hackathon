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
  function secsOf(row) {   // the table's Heard cell: seconds to hear, or the wait
    if (row.wait == null) return null;
    return notHeard(row) ? 'waiting ' + dur(row.wait) : dur(row.wait);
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
      return a < b ? -1 : a > b ? 1 : 0;
    });
    var out = names.map(function (n) { return { name: n, here: n === ctx.thisLaptop, list: by[n] }; });
    if (none.length) out.push({ name: '', here: false, list: none });
    out.forEach(function (g) {
      g.list.sort(function (a, b) { return a.name < b.name ? -1 : a.name > b.name ? 1 : 0; });
    });
    return out;
  }

  function rowHtml(ctx, h, selectedId) {
    var row = rowOf(ctx, h), s = sortedOf(ctx, h);
    var heard = row && secsOf(row), built = row && s ? s.built_before_heard : null;
    return '<div class="tr h6 hp-row' + (h.id === selectedId ? ' sel' : '') + '" data-go="#/helpers/' +
      encodeURIComponent(h.id) + '"><span class="nm">' + U.avatar(U.helperLetter(h)) + esc(h.name) +
      (U.isMine(h) ? '<span class="mine">yours</span>' : '') + '</span>' +
      '<span class="t2">' + esc(U.programName(h.tool)) + '</span><span>' + esc(tasks(h)) + '</span>' +
      '<span>' + (row ? pillOf(row) : '<span class="t3">—</span>') + '</span>' +
      '<span class="secs">' + (heard == null ? '<span class="t3">—</span>' : esc(heard)) + '</span>' +
      '<span>' + (built ? esc(built) : '<span class="t3">—</span>') + '</span></div>';
  }

  function tableHtml(ctx, selectedId) {
    var list = helperList(ctx).filter(function (h) {
      if (filter === 'mine') return U.isMine(h);
      if (filter === 'notheard') return notHeard(rowOf(ctx, h));
      return true;
    });
    var h = '<div class="tfull"><div class="th h6"><span>Name</span><span>Program</span><span>Task</span>' +
      '<span>Last change</span><span>Heard</span><span>Built before it heard</span></div>';
    groups(ctx, list).forEach(function (g) {
      h += '<div class="thd">' + ico(LAPTOP_ICON) + esc(g.name) + '<span class="n">' + g.list.length + '</span>' +
        (g.here ? '<span class="n">(this laptop)</span>' : '') + '</div>';
      g.list.forEach(function (x) { h += rowHtml(ctx, x, selectedId); });
    });
    return h + '</div>';
  }

  // ---- the side panel ----
  function panelHtml(ctx, h) {
    var row = rowOf(ctx, h), ver = ctx.ver;
    var owner = U.ownerOf(h), name = owner ? U.personName(owner) : null;
    var out = '<aside class="hpanel"><div class="ph">' + U.avatar(U.helperLetter(h)) + esc(h.name) +
      '<span class="grow"></span><span class="ib" data-go="#/helpers">' + ico(CLOSE_ICON) + '</span></div>';
    if (h.tool) {
      out += '<div class="pr"><span class="k">Program</span><span class="v">' + esc(U.programName(h.tool)) +
        (h.laptop ? ', on ' + esc(h.laptop) : '') + '</span></div>';
    }
    var task = tasks(h);
    if (task) out += '<div class="pr"><span class="k">Task</span><span class="v">' + esc(task) + '</span></div>';
    out += '<div class="pr"><span class="k">Last change</span><span class="v">' +
      (row ? pillOf(row) + (row.wait == null ? '' : '<span class="secs">' + esc(dur(row.wait)) + '</span>') :
        '<span class="t3">—</span>') + '</span></div>';
    var wait = notHeard(row);
    if (wait) {
      var text = '';
      if (h.last_seen) text += 'No step since ' + clockTime(h.last_seen) + '. ';
      text += 'It has either stopped or is in the middle of work it started before the change. ' +
        'It will hear at its next step, and anything it builds before then is marked “built before it heard”. ' +
        'Nothing for you to do: if it has stopped, ' + (name || 'its owner') + ' starts it again.';
      out += '<div class="s12 t2" style="margin-top:12px">' + esc(text) + '</div>';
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
      tl += '<div class="tl"><span class="t">' + clockTime(ver.at) + '</span><span>The change was signed.' +
        (wait ? ' It has not heard.' : '') + '</span></div>';
      if (!wait && row.path && row.path.heard_at) {
        tl += '<div class="tl"><span class="t">' + clockTime(row.path.heard_at) + '</span><span>It heard.</span></div>';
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

  function mount() {
    filter = 'all'; closed = false; hadId = false;
    stopWatching();
    tb = document.getElementById('tb');
    if (tb) tb.addEventListener('click', onTopBar);
  }

  function unmount() {
    stopWatching();
    if (tb && tb.removeEventListener) tb.removeEventListener('click', onTopBar);
    tb = null;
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

  function draw(el, ctx) {
    watchSorting(ctx);
    var list = helperList(ctx), id = ctx.params && ctx.params[0] ? ctx.params[0] : null;
    if (id) closed = false;
    else if (hadId) closed = true;   // from a selected helper to #/helpers: the panel is closed
    hadId = !!id;
    var selectedId = id;
    if (!id && !closed && ctx.work) {   // the first helper the frame calls late
      for (var i = 0; i < ctx.work.rows.length; i++) {
        if (ctx.work.rows[i].kind === 'late') { selectedId = ctx.work.rows[i].helper; break; }
      }
    }
    var picked = null;
    list.forEach(function (h) { if (h.id === selectedId) picked = h; });
    U.setHtml(el, '<div class="split">' + tableHtml(ctx, picked ? picked.id : null) + (picked ? panelHtml(ctx, picked) : '') + '</div>');
  }

  App.screen('helpers', { built: true, nav: 'helpers', topbar: topbar, mount: mount, draw: draw, unmount: unmount });
})();
