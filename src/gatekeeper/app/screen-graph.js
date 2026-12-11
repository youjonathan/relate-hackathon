// The Graph screen (docs/app-screens.md): the drawing area (bloom.js draws it), the filter chips, the
// legend, the zoom box, the toast and the side panel. A classic script that registers with window.App.
(function () {
  'use strict';

  var U = App.util;
  var esc = U.esc, ico = U.ico, ICON = U.ICON, dur = U.dur, plural = U.plural, cutShort = U.cutShort;
  var avatar = U.avatar, clockTime = U.clockTime;

  var selection = null;   // null (automatic), {type: 'card'} or {type: 'helper', id}
  var els = {};
  var hoverId = null;   // the node (data-node) the pointer or keyboard focus is on, or null
  var QUESTIONS_EVERY_MS = 10000;   // GET /api/questions, only while the `questions` switch is on
  function T7() { return !!(App.switchOn && App.switchOn('tabs_seven')); }   // with the switch on, AI helpers are called Agents
  var PINS_EVERY_MS = 10000;        // GET /api/pins, only while the `pins` switch is on
  var pwatch = null;   // the pins read (its `counts` are the open pins on each part), started and stopped by the switch
  var qwatch = null;   // { watch, idea } of the questions read, started and stopped by the switch
  var SORT_EVERY_MS = 3000;   // GET /api/changes/<version id>: the line a late helper will hear
  var sortRead = null;   // { id, watch } of that read, started by the drawn version and stopped on leaving
  var kept = null;   // the screen's own elements, kept while another screen is shown, so the drawing keeps its place

  function helperRecord(ctx, id) {
    var list = ctx.helpers && ctx.helpers.helpers;
    if (!list) return null;
    for (var i = 0; i < list.length; i++) if (list[i].id === id) return list[i];
    return null;
  }

  function versionTag(graph, id) {   // "v2" from Bloom's count of the version's place; no tag without it
    var B = window.Bloom;
    if (!B || typeof B.versionNumber !== 'function') return null;
    var n;
    try { n = B.versionNumber(graph, id); } catch (e) { return null; }
    if (n == null || n === '') return null;
    n = String(n);
    return /^v/.test(n) ? n : 'v' + n;
  }

  var WORD_OF = { stop: 'Stopped', warned: 'Warned', go: 'Carried on' };

  // The automatic choice, or the one the person pressed.
  function choose(work) {
    var late = work.rows.filter(function (r) { return r.kind === 'late'; });
    var sel = selection;
    if (sel && sel.type === 'card') return { focus: null, card: true };
    if (sel && sel.type === 'helper' && work.views[sel.id]) return { focus: sel.id, card: false };
    if (late.length) return { focus: late[0].path.helper, card: false };
    return { focus: null, card: true };
  }

  // ---- the side panel ----
  function heardCounts(rows) {
    var n = { stop: 0, warned: 0, go: 0, notHeard: 0, cannot: 0 };
    rows.forEach(function (r) {
      if (r.kind === 'stop' || r.kind === 'warned' || r.kind === 'go') n[r.kind]++;
      else if (r.kind === 'nohooks') n.cannot++;   // it cannot hear: never counted as not heard
      else n.notHeard++;
    });
    return n;
  }

  // a link to another screen: ids in a hash are written with encodeURIComponent
  function goAttr(route, id) {
    return ' data-go="#/' + route + '/' + esc(encodeURIComponent(id)) + '"';
  }

  function changePanel(ctx, ver, graph, work) {
    var rows = work.rows;
    var n = heardCounts(rows);
    var heard = n.stop + n.warned + n.go;
    var laptops = {};
    rows.forEach(function (r) {
      var rec = helperRecord(ctx, r.path.helper);
      if (rec && rec.laptop) laptops[rec.laptop] = true;
    });
    var nLaptops = Object.keys(laptops).length;
    var reaches = (T7() ? plural(rows.length, 'agent', 'agents') : plural(rows.length, 'AI helper', 'AI helpers')) +
      (nLaptops ? ', ' + plural(nLaptops, 'laptop', 'laptops') : '');
    var seg = '';
    rows.forEach(function (r) {
      if (r.kind === 'stop') seg += '<i style="flex:1;background:var(--stop)"></i>';
      else if (r.kind === 'warned') seg += '<i style="flex:1;background:var(--warned)"></i>';
      else if (r.kind === 'go') seg += '<i style="flex:1;background:var(--go)"></i>';
    });
    if (n.notHeard) seg += '<i style="flex:' + n.notHeard + ';background:var(--line2)"></i>';
    if (n.cannot) seg += '<i style="flex:' + n.cannot + ';background:var(--line2)"></i>';
    var words = [];
    if (n.stop) words.push(n.stop + ' stopped');
    if (n.warned) words.push(n.warned + ' warned');
    if (n.go) words.push(n.go + ' carried on');
    if (n.notHeard) words.push(n.notHeard + ' not heard yet');
    if (n.cannot) words.push(n.cannot + ' cannot hear');
    var h = '<div style="font:var(--weight-heading) 15px/20px var(--font-heading);letter-spacing:-.01em;margin:10px 0 8px">' +
      esc(ver.sentence) + '</div>';
    if (ver.signer) {
      var signer = U.personName(ver.signer);
      h += '<div class="pr"><span class="k">Made by</span><span class="v">' + avatar(U.first(signer)) +
        esc(signer) + (ver.at ? ' at ' + clockTime(ver.at) : '') + '</span></div>';
    }
    h += '<div class="pr"><span class="k">Reaches</span><span class="v">' + esc(reaches) + '</span></div>';
    h += '<div class="gapv"></div>';
    h += '<div class="hd">Heard<span class="n">' + heard + ' of ' + rows.length + '</span></div>';
    h += '<div class="stack">' + seg + '</div>';
    h += '<div class="note">' + esc(words.join(', ')) + '</div>';
    h += '<span class="grow"></span>';
    h += '<span class="btn sm ghost" style="align-self:flex-start" role="link" tabindex="0"' + goAttr('change', ver.id) + '>Open change</span>';
    return h;
  }

  var TAIL = { stop: 'will be stopped', 'carry on': 'carries on', warning: 'will be warned' };

  function chainHtml(ctx, ver, row, graph) {
    var parts = graph.parts || {};
    var h = '<div class="chain">';
    var items = (row.path.path && row.path.path.items) || [];
    items.forEach(function (it, i) {
      var arrow = i === 0 ? '' : '<span class="a">↓</span>';
      var rec;
      if (it.kind === 'Version') {
        var tag = versionTag(graph, it.id);
        h += '<div class="c">' + (tag ? '<span class="tag">' + esc(tag) + '</span>' : '') +
          '<span class="t2">' + esc(cutShort(ver.sentence)) + '</span></div>';
      } else if (it.kind === 'Choice') {
        var part = parts[it.id];
        var mk = part === 'dropped' ? 'goes' : part === 'new' ? 'new' : 'stays';
        h += '<div class="c">' + arrow + '<span class="mk ' + mk + '"><i></i></span>' + esc(it.name) +
          (part === 'dropped' ? '<span class="s12 red">dropped</span>' : '') + '</div>';
      } else if (it.kind === 'Work') {
        h += '<div class="c">' + arrow + '<span class="tk"><i></i></span>' + esc(it.name) +
          '<span class="s12 t3">task</span></div>';
      } else if (it.kind === 'Agent') {
        rec = helperRecord(ctx, it.id);
        h += '<div class="c">' + arrow + avatar(U.helperLetter({ person: rec && rec.person, name: it.name })) + esc(it.name) +
          (TAIL[row.path.answer] ? '<span class="s12 t3">' + TAIL[row.path.answer] + '</span>' : '') + '</div>';
      } else if (it.kind === 'File') {
        h += '<div class="c">' + arrow + esc(it.name) + '<span class="s12 t3">shares a file</span></div>';
      } else {
        h += '<div class="c">' + arrow + esc(it.name) + '</div>';
      }
    });
    return h + '</div>';
  }

  // The line the helper will hear at its next step: the sorting of the drawn version, read here (the same read the AI helpers screen makes).
  function openingLine(ctx, helperId) {
    var s = sortRead && ctx.ver && sortRead.id === ctx.ver.id ? sortRead.watch.last() : null;
    var o = s && s.opening;
    var t = o && Object.prototype.hasOwnProperty.call(o, helperId) ? o[helperId] : '';
    return typeof t === 'string' ? t : '';
  }
  function keepSorting(ctx) {
    var id = ctx.ver ? ctx.ver.id : null;
    if (sortRead && sortRead.id === id) return;
    if (sortRead) sortRead.watch.stop();
    sortRead = id ? { id: id, watch: App.watch('/api/changes/' + encodeURIComponent(id), SORT_EVERY_MS) } : null;
  }

  function helperPanel(ctx, ver, graph, row) {
    var p = row.path;
    var rec = helperRecord(ctx, p.helper);
    var person = U.ownerOf(rec);
    var h = '<div style="display:flex;align-items:center;gap:8px;font:var(--weight-heading) 15px/20px var(--font-heading);margin:10px 0 8px">' +
      avatar(U.helperLetter({ person: person, name: p.name })) + esc(p.name) + '</div>';
    var pill, secs = '';
    if (row.kind === 'late') {
      pill = U.pill('attn', 'Not heard yet');
      secs = '<span class="secs">' + dur(row.wait) + '</span>';
    } else if (row.kind === 'nohooks') {
      pill = U.noHooksPill();
    } else if (row.kind === 'soon') {
      pill = '<span class="pill soon"><span class="dot hollow"></span>Not heard yet</span>';
      if (row.wait != null && row.kind === 'soon') secs = '<span class="secs">waiting ' + dur(row.wait) + '</span>';
    } else {
      pill = U.pill(row.kind, WORD_OF[row.kind]);
      if (row.wait != null) secs = '<span class="secs">' + dur(row.wait) + '</span>';
    }
    h += '<div class="pr"><span class="k">This change</span><span class="v">' + pill + secs + '</span></div>';
    if (rec && rec.tool) {
      h += '<div class="pr"><span class="k">Program</span><span class="v">' + esc(U.programName(rec.tool)) +
        (rec.laptop ? ', on ' + esc(rec.laptop) : '') + '</span></div>';
    }
    var titles = rec && rec.works ? rec.works.map(function (w) { return w.title; }).filter(Boolean) : [];
    if (titles.length) {
      h += '<div class="pr"><span class="k">Task</span><span class="v">' + esc(titles.join(', ')) + '</span></div>';
    }
    h += '<div class="gapv"></div>';
    h += '<div class="hd">Why this change reaches it<span class="n"></span></div>';
    h += chainHtml(ctx, ver, row, graph);
    var bare = row.kind === 'nohooks', notHeard = row.kind === 'late' || row.kind === 'soon';
    if (bare) {
      h += '<div class="gapv"></div><div class="s12 t2" style="margin-top:4px">' + esc(U.noHooksLine(row.tool, row.listed_by)) + '</div>';
    }
    if (notHeard) {
      h += '<div class="gapv"></div>';
      var text = '';
      if (row.kind === 'late') {
        if (rec && rec.last_seen) text += 'No step since ' + clockTime(rec.last_seen) + '. ';
        text += 'It has stopped, or is still on work it started before the change. It hears at its next step. ' +
          'Nothing for you to do: if it has stopped, ' + (person || 'its owner') + ' starts it again.';
      } else {
        text = 'It hears at its next step.';
      }
      h += '<div class="s12 t2" style="margin-top:4px">' + esc(text) + '</div>';
    }
    h += '<div class="acts" style="margin-top:12px;flex-wrap:wrap;gap:8px">';
    var line = notHeard ? openingLine(ctx, p.helper) : '';
    if (line) h += U.copyButtonHtml(line, 'Copy a message for ' + (person || 'its owner'));
    h += '<span class="btn sm ghost" role="link" tabindex="0"' + goAttr('helpers', p.helper) + '>Open helper</span></div>';
    return h;
  }

  function toastHtml(ver, work) {
    if (work.elapsed == null || work.elapsed >= work.lateAfterS) return '';
    var n = heardCounts(work.rows), heard = n.stop + n.warned + n.go, total = work.rows.length - n.cannot;
    if (!total || heard >= total) return '';
    return '<div class="toast"><span class="dot acc"></span><b>' + (ver.signer ? esc(U.personName(ver.signer)) + ' made this change.' : 'Change confirmed.') + '</b><span class="t2">Each AI hears it at its next step: ' +
      heard + ' of ' + total + ' so far' + (n.cannot ? '; ' + n.cannot + ' cannot hear' : '') + '</span><span class="bar"><i style="width:' +
      Math.round(100 * heard / total) + '%"></i></span></div>';
  }

  // ---- the screen ----
  var reduced = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;

  function onCanvasClick(e) {
    if (e.target.closest('.glegend, .toast')) return;
    var h = e.target.closest('[data-helper]');
    if (h) selection = { type: 'helper', id: h.getAttribute('data-helper') };
    else if (e.target.closest('.gcard')) selection = { type: 'card' };
    else selection = null;
    App.redraw();
  }

  // ---- neighbour lighting (docs/app-screens.md, The Graph) ----
  // Bloom marks each mark group and label with data-node="<item id>" (the change card is "card") and each line and its tag
  // with data-ends="<id a> <id b>". With class g-focus on the wrapper, look.css dims every one of them that lacks g-near.
  // Only classes change here, never positions. The node lit is the one under the pointer, else the selected one.
  function litNode() {
    if (hoverId) return hoverId;
    if (selection && selection.type === 'card') return 'card';
    if (selection && selection.type === 'helper') return selection.id;
    return null;
  }
  function setClass(el, name, on) {
    var has = el.classList.contains(name);
    if (on && !has) el.classList.add(name);
    else if (!on && has) el.classList.remove(name);
  }
  function applyFocus() {
    var g = els.gwrap;
    if (!g || !g.classList || typeof g.querySelectorAll !== 'function') return;
    var id = litNode();
    var all = g.querySelectorAll('[data-node],[data-ends]');
    var near = {}, i, ends;
    if (id) {
      near[id] = true;
      for (i = 0; i < all.length; i++) {
        ends = all[i].getAttribute('data-ends');
        if (ends == null) continue;
        ends = String(ends).split(/\s+/);
        if (ends.indexOf(id) >= 0) ends.forEach(function (e) { if (e) near[e] = true; });
      }
    }
    for (i = 0; i < all.length; i++) {
      var node = all[i].getAttribute('data-node');
      var e2 = all[i].getAttribute('data-ends');
      var lit = false;
      if (id) {
        if (node != null) lit = !!near[node];
        else if (e2 != null) lit = String(e2).split(/\s+/).indexOf(id) >= 0;
      }
      setClass(all[i], 'g-near', lit);
    }
    setClass(g, 'g-focus', !!id);
  }
  function setHover(id) {
    if (id === hoverId) return;
    hoverId = id;
    applyFocus();
  }
  function nodeOf(e) {
    var t = e && e.target;
    var n = t && typeof t.closest === 'function' ? t.closest('[data-node]') : null;
    return n ? n.getAttribute('data-node') : null;
  }
  function onGraphOver(e) { if (!e || e.pointerType !== 'touch') setHover(nodeOf(e)); }
  function onGraphFocus(e) { setHover(nodeOf(e)); }
  function onGraphLeave() { setHover(null); }

  function topbar(ctx) {
    var h = '<div class="crumb"><span>Graph</span></div>';
    if (ctx.lateCount > 0) {
      h += '<span style="margin-left:8px"' + (ctx.ver ? goAttr('change', ctx.ver.id) : '') + '>' + U.pill('attn', ctx.lateCount + ' not heard for ' + dur(ctx.longestLate)) + '</span>';
    }
    return h + '<span class="grow"></span>' + U.topRight('Find in graph');
  }

  // The drawing is laid out for the room the area has (the Talk dock open or hidden, the window resized) and again when it changes.
  var resizer = null, onWin = null;
  function watchSize() {
    if (!els.canvas) return;
    if (window.ResizeObserver) {
      resizer = new window.ResizeObserver(function () { App.redraw(); });
      resizer.observe(els.canvas);
    } else if (window.addEventListener) {
      onWin = function () { App.redraw(); };
      window.addEventListener('resize', onWin);
    }
  }
  function areaSize() {   // the drawing area's own size; null when the page cannot say (the drawing keeps the design's size)
    var w = els.canvas && els.canvas.clientWidth, h = els.canvas && els.canvas.clientHeight;
    var lg = els.canvas && els.canvas.querySelector && els.canvas.querySelector('.glegend');
    if (lg && lg.offsetHeight > 16) h -= lg.offsetHeight + 22 - 56 + 4;   // a legend that wraps to a second row takes more of the bottom band than the layout keeps free
    return w > 0 && h > 0 ? { w: w, h: h } : null;
  }

  function lc(tone, hex) {   // a legend swatch colour from Bloom's table; the hex when Bloom is not loaded
    var c = window.Bloom && window.Bloom.colours;
    return (c && c[tone]) || hex;
  }

  function mount(el) {
    if (kept && el.appendChild) {   // back on the Graph: the same drawing area, so the opening light does not play again
      el.appendChild(kept.view);
      els = kept.els;
      watchSize();
      return;
    }
    el.innerHTML =
      '<div class="split" id="graphview"><div class="canvas" id="canvas"><div class="halo"></div>' +
      '<div class="gwrap" id="gwrap"></div>' +
      '<div id="toastbox"></div>' +
      // legend: one swatch per line colour in bloom.js (Bloom.colours; the hex is the fallback); dashed grey is the kind `soon`
      // (cannot hear and still inside the wait: "not heard yet"), dashed amber is `late`; stand-in words (picks page): "not heard yet", "late"
      '<div class="glegend" style="right:16px;flex-wrap:wrap;gap:6px 16px;color:var(--text2)">' +
      '<span><i style="border-top-color:' + lc('stop', '#FF7A73') + '"></i>stopped</span><span><i style="border-top-color:' + lc('warned', '#C6CEDD') + '"></i>warned</span>' +
      '<span><i style="border-top-color:' + lc('go', '#6DD6A2') + '"></i>carried on</span>' +
      '<span><i style="border-top:2px dashed ' + lc('wait', '#97A3BC') + '"></i>not heard yet</span>' +
      '<span><i style="border-top:2px dashed ' + lc('late', '#F2BE5C') + '"></i>late</span>' +
      '<span><i style="border-top-color:' + lc('dim', '#2A3552') + '"></i>not on the change\'s route</span>' +
      '<span style="display:flex;align-items:center;gap:6px;margin-left:8px"><span class="mk stays"><i></i></span>part</span>' +
      '<span style="display:flex;align-items:center;gap:6px"><span class="tk"><i style="background:none;border:1.5px solid var(--text3);box-sizing:border-box"></i></span>task</span>' +
      '<span style="display:flex;align-items:center;gap:6px"><span class="av" style="width:14px;height:14px;line-height:14px;font-size:9px">T</span>' + (T7() ? 'agent' : 'AI helper') + '</span></div>' +
      '</div><aside class="props" id="props" style="width:288px"></aside></div>';
    ['canvas', 'gwrap', 'toastbox', 'props'].forEach(function (id) { els[id] = el.querySelector('#' + id); });
    els.canvas.addEventListener('click', onCanvasClick);
    els.gwrap.addEventListener('pointerover', onGraphOver);   // delegated: one listener, whatever Bloom draws
    els.gwrap.addEventListener('pointerleave', onGraphLeave);
    els.gwrap.addEventListener('focusin', onGraphFocus);
    els.gwrap.addEventListener('focusout', onGraphLeave);
    watchSize();
    if (el.firstChild) kept = { view: el.firstChild, els: els };
  }

  function unmount() {   // the drawing is not cleared: Bloom keeps what it drew, and the elements are kept for the next visit
    els = {};
    hoverId = null;
    qwatch = null; pwatch = null; sortRead = null;   // the frame stops every watch on leaving
    if (resizer) { resizer.disconnect(); resizer = null; }
    if (onWin) { if (typeof window.removeEventListener === 'function') window.removeEventListener('resize', onWin); onWin = null; }
  }

  // The questions drawn on the Graph (docs/bloom.md): read for the idea of the version shown while the `questions` switch is on.
  function keepQuestions(ctx) {
    if (!App.switchOn('questions') || !ctx.ver) {
      if (qwatch) { qwatch.watch.stop(); qwatch = null; }
      return;
    }
    var idea = ctx.ver.idea_id || '';
    if (qwatch && qwatch.idea === idea) return;
    if (qwatch) qwatch.watch.stop();
    qwatch = { idea: idea, watch: App.watch('/api/questions' + (idea ? '?idea=' + encodeURIComponent(idea) : ''), QUESTIONS_EVERY_MS) };
  }
  function questionsToDraw() {   // the list to hand Bloom; null while the switch is off or nothing has been read
    var j = App.switchOn('questions') && qwatch ? qwatch.watch.last() : null;
    return j && Array.isArray(j.questions) ? j.questions : null;
  }

  // The count of open pins on each part's label (docs/pins.md, `counts` of GET /api/pins): read only while the `pins` switch is on.
  function keepPins() {
    if (!App.switchOn('pins')) {
      if (pwatch) { pwatch.stop(); pwatch = null; }
      return;
    }
    if (!pwatch) pwatch = App.watch('/api/pins', PINS_EVERY_MS);
  }
  function pinsToDraw() {   // { part id: open pins } for Bloom; null while the switch is off or nothing has been read
    var j = App.switchOn('pins') && pwatch ? pwatch.last() : null;
    return j && j.counts && typeof j.counts === 'object' ? j.counts : null;
  }

  function renderBloom(ctx, pick) {
    if (!window.Bloom || typeof window.Bloom.render !== 'function') return;
    var ver = ctx.ver, graph = ctx.graph, work = ctx.work;
    if (ver && (!graph || !work)) return;   // the newest version's graph is on its way: the drawing stays as it is
    if (!ver) {   // no change signed: Bloom clears its own area
      try { window.Bloom.render(els.gwrap, null); } catch (e) { console.error('Bloom.render failed: ' + e); }
      applyFocus();
      return;
    }
    var helpers = {};
    Object.keys(work.views).forEach(function (id) { helpers[id] = work.views[id]; });
    var size = areaSize();
    var data = {
      graph: graph,
      version: { id: ver.id, sentence: ver.sentence, at: ver.at },
      view: {
        helpers: helpers,
        focus: pick.focus,
        cardSelected: !!pick.card,
        justSigned: work.elapsed != null && work.elapsed < work.lateAfterS
      },
      reducedMotion: !!(reduced && reduced.matches)
    };
    if (size) data.size = size;
    var questions = questionsToDraw();
    if (questions) data.questions = questions;
    var pins = pinsToDraw();
    if (pins) data.pins = pins;
    var out;
    try { out = window.Bloom.render(els.gwrap, data); } catch (e) { console.error('Bloom.render failed: ' + e); }
    fitDrawing(out, size);
    applyFocus();   // a redraw makes new elements: the lighting is put back at once
  }

  // The drawing is as big as Bloom laid it out (look.css says 912 x 840); in a room smaller than that it is shrunk as a whole, in a bigger one centred.
  // While the toast shows, Bloom.fitInRoom keeps the drawn content 8 px below it (docs/bloom.md, "The area's size").
  function toastBox() {   // the toast's box in the canvas's own px, or null with no toast
    var t = els.toastbox && els.toastbox.querySelector && els.toastbox.querySelector('.toast');
    if (!t || !t.getBoundingClientRect || !els.canvas.getBoundingClientRect) return null;
    var a = t.getBoundingClientRect(), c = els.canvas.getBoundingClientRect();
    return { x: a.left - c.left, y: a.top - c.top, w: a.width, h: a.height, bottom: a.bottom - c.top };
  }
  function fitDrawing(out, size) {
    var g = els.gwrap;
    if (!g || !g.style || !size || !out || !out.size) return;
    var fit;
    try { fit = window.Bloom.fitInRoom(out, size, toastBox()); } catch (e) { fit = null; }
    if (!fit) {   // the old centring
      var sc = out.scale > 0 ? out.scale : 1;
      fit = { left: Math.max(0, Math.round((size.w - out.size.w * sc) / 2)), top: Math.max(0, Math.round((size.h - out.size.h * sc) / 2)), scale: sc };
    }
    g.style.width = out.size.w + 'px';
    g.style.height = out.size.h + 'px';
    g.style.transformOrigin = '0 0';
    g.style.transform = fit.scale < 1 ? 'scale(' + Math.round(fit.scale * 1000) / 1000 + ')' : '';
    g.style.left = fit.left + 'px';
    g.style.top = fit.top + 'px';
  }

  function draw(el, ctx) {
    keepQuestions(ctx);
    keepPins();
    keepSorting(ctx);
    var ver = ctx.ver, graph = ctx.graph, work = ctx.work;
    var pick = work ? choose(work) : { focus: null, card: false };
    var html;
    if (!ver || !work) {
      html = ver ? '' : '<div class="note" style="margin-top:10px">No change confirmed yet.</div>';
    } else if (pick.focus) {
      var row = work.rows.filter(function (r) { return r.path.helper === pick.focus; })[0];
      html = helperPanel(ctx, ver, graph, row);
    } else {
      html = changePanel(ctx, ver, graph, work);
    }
    U.setHtml(els.props, html);
    U.setHtml(els.toastbox, ver && work ? toastHtml(ver, work) : '');
    renderBloom(ctx, pick);
  }

  App.screen('graph', { built: true, nav: 'graph', topbar: topbar, mount: mount, draw: draw, unmount: unmount });
})();
