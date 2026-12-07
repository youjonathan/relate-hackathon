// The Graph screen (docs/app-screens.md): the drawing area (bloom.js draws it), the filter chips, the
// legend, the zoom box, the toast and the side panel. A classic script that registers with window.App.
(function () {
  'use strict';

  var U = App.util;
  var esc = U.esc, ico = U.ico, ICON = U.ICON, dur = U.dur, plural = U.plural, cutShort = U.cutShort;
  var avatar = U.avatar, clockTime = U.clockTime;

  var selection = null;   // null (automatic), {type: 'card'} or {type: 'helper', id}
  var els = {};
  var QUESTIONS_EVERY_MS = 10000;   // GET /api/questions, only while the `questions` switch is on
  var qwatch = null;   // { watch, idea } of the questions read, started and stopped by the switch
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
    var reaches = plural(rows.length, 'AI helper', 'AI helpers') +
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
    var h = '<div style="font:700 15px/20px var(--font-heading);letter-spacing:-.01em;margin:10px 0 8px">' +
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
    h += '<span class="btn sm ghost" style="align-self:flex-start"' + goAttr('change', ver.id) + '>Open change<kbd>↵</kbd></span>';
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

  function helperPanel(ctx, ver, graph, row) {
    var p = row.path;
    var rec = helperRecord(ctx, p.helper);
    var person = U.ownerOf(rec);
    var h = '<div style="display:flex;align-items:center;gap:8px;font:700 15px/20px var(--font-heading);margin:10px 0 8px">' +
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
    if (notHeard) {
      h += '<span class="btn sm inert">' + ico(ICON.copy) + 'Copy a message for ' + esc(person || 'its owner') + '</span>';
    }
    h += '<span class="btn sm ghost"' + goAttr('helpers', p.helper) + '>Open helper<kbd>↵</kbd></span></div>';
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
    if (e.target.closest('.gtools, .gzoom, .glegend, .toast')) return;
    var h = e.target.closest('[data-helper]');
    if (h) selection = { type: 'helper', id: h.getAttribute('data-helper') };
    else if (e.target.closest('.gcard')) selection = { type: 'card' };
    else selection = null;
    App.redraw();
  }

  function topbar(ctx) {
    var h = '<div class="crumb"><span>Graph</span></div>';
    if (ctx.lateCount > 0) {
      h += '<span style="margin-left:8px"' + (ctx.ver ? goAttr('change', ctx.ver.id) : '') + '>' + U.pill('attn', ctx.lateCount + ' not heard for ' + dur(ctx.longestLate)) + '</span>';
    }
    return h + '<span class="grow"></span>' + U.topRight('Find in graph');
  }

  function mount(el) {
    if (kept && el.appendChild) {   // back on the Graph: the same drawing area, so the opening light does not play again
      el.appendChild(kept.view);
      els = kept.els;
      return;
    }
    el.innerHTML =
      '<div class="split" id="graphview"><div class="canvas" id="canvas"><div class="halo"></div>' +
      '<div class="gwrap" id="gwrap"></div>' +
      '<div class="gtools"><span class="chip on inert">Parts</span><span class="chip on inert">Tasks</span>' +
      '<span class="chip inert">Files</span><span class="chip on inert">AI helpers</span>' +
      '<span class="chip inert">Finished tasks</span><span class="chip inert">' + ico(ICON.laptop) + 'Laptop</span></div>' +
      '<div id="toastbox"></div>' +
      '<div class="glegend"><span><i></i>heard</span><span><i class="dim"></i>not affected</span>' +
      '<span><i class="dash"></i>not heard yet</span>' +
      '<span style="display:flex;align-items:center;gap:6px;margin-left:8px"><span class="mk stays"><i></i></span>part</span>' +
      '<span style="display:flex;align-items:center;gap:6px"><span class="tk"><i></i></span>task</span>' +
      '<span style="display:flex;align-items:center;gap:6px"><span class="av" style="width:14px;height:14px;line-height:14px;font-size:9px">T</span>AI helper</span></div>' +
      '<div class="gzoom inert"><span>−</span><span>100%</span><span>+</span><span>Fit<kbd>1</kbd></span></div>' +
      '</div><aside class="props" id="props" style="width:288px"></aside></div>';
    ['canvas', 'gwrap', 'toastbox', 'props'].forEach(function (id) { els[id] = el.querySelector('#' + id); });
    els.canvas.addEventListener('click', onCanvasClick);
    if (el.firstChild) kept = { view: el.firstChild, els: els };
  }

  function unmount() {   // the drawing is not cleared: Bloom keeps what it drew, and the elements are kept for the next visit
    els = {};
    qwatch = null;   // the frame stops every watch on leaving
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

  function renderBloom(ctx, pick) {
    if (!window.Bloom || typeof window.Bloom.render !== 'function') return;
    var ver = ctx.ver, graph = ctx.graph, work = ctx.work;
    if (ver && (!graph || !work)) return;   // the newest version's graph is on its way: the drawing stays as it is
    if (!ver) {   // no change signed: Bloom clears its own area
      try { window.Bloom.render(els.gwrap, null); } catch (e) { console.error('Bloom.render failed: ' + e); }
      return;
    }
    var helpers = {};
    Object.keys(work.views).forEach(function (id) { helpers[id] = work.views[id]; });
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
    var questions = questionsToDraw();
    if (questions) data.questions = questions;
    try { window.Bloom.render(els.gwrap, data); } catch (e) { console.error('Bloom.render failed: ' + e); }
  }

  function draw(el, ctx) {
    keepQuestions(ctx);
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
