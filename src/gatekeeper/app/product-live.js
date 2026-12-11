// The live frame (docs/product-live.md, section "The screen"): shows the team's running product inside the Product screen's drawn frame, only while
// the switches `product_live` and `product_drawn` are on. The screen (screen-product-drawn.js) calls `sync` on every draw, then
// `wants` / `mount` for the holder on the right and `foot` for the line and buttons under it. A running web product is an iframe in
// the kit's empty frame; a command-line tool is an xterm.js terminal in the kit's terminal frame that talks to the page server's
// socket; when nothing runs the last picture (or the tool's last capture) shows, and when there is none the drawing is drawn as
// before. Every text is set with textContent, never as markup. A classic script that registers with window.App.
(function () {
  'use strict';

  var U = window.App.util;
  var POLL_MS = 3000;          // the answer is read again this often while something starts or runs
  var POLL_SLOW_MS = 15000;    // and this often otherwise
  var TOUCH_MS = 60000;        // the heartbeat while a live web product is shown
  var ALIVE_MS = 6000;         // the screen draws once a second; no sync for this long means it was left
  var MONO = 'ui-monospace,"SF Mono",Menlo,Consolas,monospace';   // the kit's --pk-mono, when the page cannot say
  var FONT_PX = 14.5, LINE_PX = 23;   // the kit's terminal text
  var PALETTE = { background: '#0e1013', foreground: '#d5d8e0', cursor: '#8C9EFF', dim: '#8e93a0' };   // the kit's terminal frame (product-kit.css .pk-terminal, .pk-term)
  var SANDBOX = 'allow-scripts allow-forms allow-same-origin';

  // the contract's words (docs/product-live.md): not stand-ins
  var LINES = { 'live-website': 'Live: website', 'live-cli': 'Live: command-line tool', 'live-phone-web': "Live: phone app's web build", 'live-desktop-web': "Live: desktop app's page" };
  var NATIVE_LINE = "Live (web build): features that need the desktop app won't respond here";
  var FRAME_OF = { website: 'browser', cli: 'terminal', 'phone-web': 'phone', 'desktop-web': 'desktop' };

  // stand-in words (picks page)
  var W = {
    run: 'Run',
    stop: 'Stop',
    showParts: 'Show parts',
    showDrawing: 'Show the drawing',   // stand-in words (picks page)
    showLive: 'Show it live',   // stand-in words (picks page)
    starting: 'Starting',   // stand-in words (picks page)
    measuring: 'Placing the parts',   // stand-in words (picks page)
    byAssistant: 'placed by the assistant',   // stand-in words (picks page)
    measureFailed: 'the parts could not be placed just now',   // stand-in words (picks page)
    liveTitle: 'The running product',   // stand-in words (picks page)
    pictureFrom: 'Picture from ',
    notRunning: ", the product isn't running",
    noPlace: 'Picture',   // stand-in words (picks page)
    notPlacedHead: 'Not placed yet',   // stand-in words (picks page)
    elsewhere: 'another All-Nighter on this laptop is running a product; stop it there first',   // stand-in words (picks page)
    unreached: 'The server could not be reached.'   // stand-in words (picks page)
  };

  var L = null;       // the one live state, made on the first sync and dropped on leaving
  var serial = 0;
  var listening = false;

  function enc(id) { return encodeURIComponent(id); }
  function now() { return Date.now(); }
  function el(tag, cls, text, parent) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null && text !== '') e.textContent = String(text);
    if (parent) parent.appendChild(e);
    return e;
  }
  function attr(e, k, v) { e.setAttribute(k, v); return e; }
  function clear(e) { while (e.firstChild) e.removeChild(e.firstChild); }
  function on() { return !!(window.App.switchOn && window.App.switchOn('product_live') && window.App.switchOn('product_drawn')); }
  function round4(x) { return Math.round(x * 10000) / 10000; }

  // ---- reading the answer ----
  function url(st) { return '/api/product/live?version=' + enc(st.verId); }
  function busy(st) {
    var a = st.answer;
    return !!(a && (a.starting || a.running)) || !!(st.T && st.T.mode !== 'idle');
  }
  function poll(st) {
    st.reading = true;
    window.App.get(url(st)).then(function (a) {
      if (L !== st) return;
      st.answer = a; st.failed = false;
      afterAnswer(st);
    }, function () { if (L === st) st.failed = true; }).then(function () {
      if (L !== st) return;
      st.reading = false;
      if (now() - st.lastSync > ALIVE_MS) { leave(); return; }
      st.timer = setTimeout(function () { st.timer = null; if (L === st) poll(st); }, busy(st) ? POLL_MS : POLL_SLOW_MS);
    });
  }
  function readNow(st) {
    if (L !== st) return;
    if (st.timer) { clearTimeout(st.timer); st.timer = null; }
    if (!st.reading) poll(st);
  }
  function changed(st) {
    if (L === st && st.redraw) st.redraw();
  }

  function afterAnswer(st) {
    var a = st.answer, f = a && a.found;
    if (st.wait) {   // "Show parts" was pressed: the overlay returns once the fresh measure is done
      if (a.measure === 'measuring') st.wait.saw = true;
      if (a.measure === 'done' && (st.wait.saw || (stampOf(a) && stampOf(a) > st.wait.at0))) { st.wait = null; st.hidden = false; }
      else if (a.measure === 'failed') { st.wait = null; st.measureFailed = true; }
    }
    if (f && !a.needs_click && !f.missing && !a.running && !a.starting && !a.error && !a.elsewhere && !st.runPosted && f.kind !== 'cli') {   // a static build runs no team code: it shows at once
      st.runPosted = true;
      postRun(st);
    }
    scheduleTouch(st);
  }
  function stampOf(a) { return String(a.measure_at || (a.picture && a.picture.at) || ''); }

  // ---- writes ----
  function reasonOf(r) {
    var b = r && r.body;
    return b && (b.reason || b.headline) ? String(b.reason || b.headline) : 'The server answered ' + (r ? r.status : 'nothing') + '.';   // stand-in words (picks page)
  }
  function postRun(st) {
    window.App.post('/api/product/live/run', {}).then(function (r) {
      if (L !== st) return;
      st.runError = r.status >= 400 ? reasonOf(r) : '';
      readNow(st); changed(st);
    }, function () { if (L === st) { st.runError = W.unreached; changed(st); } });
  }
  function postStop(st) {
    window.App.post('/api/product/live/stop', {}).then(function () { readNow(st); changed(st); }, function () { changed(st); });
  }
  function postMeasure(st) {
    var a = st.answer;
    st.measureFailed = false;
    st.wait = { at0: a ? stampOf(a) : '', saw: false };
    window.App.post('/api/product/live/measure', { version: st.verId }).then(function (r) {
      if (L !== st) return;
      if (r.status >= 400) { st.wait = null; st.runError = reasonOf(r); }
      readNow(st); changed(st);
    }, function () { if (L === st) { st.wait = null; st.runError = W.unreached; changed(st); } });
    changed(st);
  }
  function sendStopOnLeave() {   // the page is going: a fetch that outlives it
    try {
      var p = fetch('/api/product/live/stop', { method: 'POST', keepalive: true, cache: 'no-store', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      if (p && p.then) p.then(null, function () {});
    } catch (e) { /* the page is closing */ }
  }

  // ---- the heartbeat: the product runs while the screen shows it ----
  function scheduleTouch(st) {
    var a = st.answer;
    var want = !!(a && a.found && a.found.kind !== 'cli' && a.running);
    if (want && !st.touchTimer) {
      st.touchTimer = setTimeout(function tick() {
        st.touchTimer = null;
        if (L !== st) return;
        var b = st.answer;
        if (b && b.found && b.found.kind !== 'cli' && b.running) {
          window.App.post('/api/product/live/touch', {}).then(null, function () {});
          st.touchTimer = setTimeout(tick, TOUCH_MS);
        }
      }, TOUCH_MS);
    }
  }

  // ---- what is shown ----
  function kindOf(st) { return st.answer && st.answer.found ? st.answer.found.kind : ''; }
  function termActive(st) { return !!(st.T && st.T.mode !== 'idle'); }
  function modeOf(st, ctx) {   // 'web' | 'pic' | 'term' | 'none'
    var a = st && st.answer;
    if (!a || !a.found || !ctx || !ctx.ans) return 'none';
    var teammate = ctx.ans.shows === 'picture';   // a teammate's own picture keeps its place unless the live page runs
    if (a.found.kind === 'cli') {
      if (typeof window.Terminal !== 'function') return 'none';
      if (termActive(st)) return st.showDrawing ? 'none' : 'term';
      if (a.capture && a.capture.output != null && !teammate) return 'term';
      return 'none';
    }
    if (a.running && a.url) return st.showDrawing ? 'none' : 'web';
    if (a.picture && a.picture.url && !teammate) return 'pic';
    return 'none';
  }
  function frameName(st, mode) {
    var a = st.answer, f = a.found, kit = window.App.productKit;
    if (mode === 'term') return 'terminal';
    var names = ((kit && kit.FRAMES) || []).map(function (x) { return x.name; });
    var n = a.frame && names.indexOf(a.frame) >= 0 && a.frame !== 'terminal' && a.frame !== 'diagram' ? a.frame : (f.frame && names.indexOf(f.frame) >= 0 && f.frame !== 'terminal' ? f.frame : FRAME_OF[f.kind]);
    return names.indexOf(n) >= 0 && n !== 'terminal' ? n : 'browser';
  }
  function wants(ctx) {
    if (!on() || !L) return false;
    L.mode = modeOf(L, ctx);
    return L.mode !== 'none';
  }
  function holds(holder) { return !!(L && L.liveEl && L.liveEl.parentNode === holder); }

  // ---- the frame ----
  function dropFrame(st) {
    disposeTerm(st);
    if (st.kit && st.kit.destroy) st.kit.destroy();
    if (st.ro && st.ro.disconnect) st.ro.disconnect();
    if (st.liveEl && st.liveEl.parentNode) st.liveEl.parentNode.removeChild(st.liveEl);
    st.kit = null; st.liveEl = null; st.frameEl = null; st.screenEl = null; st.pageEl = null; st.iframe = null; st.img = null;
    st.over = null; st.side = null; st.frameName = ''; st.ro = null;
  }
  function ensureFrame(st, name) {
    if (st.liveEl && st.frameName === name) return;
    if (st.liveEl) dropFrame(st);
    st.liveEl = el('div', 'pl-live');
    st.frameEl = el('div', 'pl-frame', '', st.liveEl);
    st.kit = window.App.productKit.render(st.frameEl, { frame: name, tree: null, parts: [], selected: null, tags: false });
    st.screenEl = st.kit._screen;
    st.frameName = name;
    if (typeof window.ResizeObserver === 'function') {
      st.ro = new window.ResizeObserver(function () { if (L === st) fit(st); });
      st.ro.observe(st.liveEl);
    }
  }

  // the live page: a layer of the page's own CSS size, scaled to fill the frame's screen and centred (letterboxed when the shapes differ)
  function sizeOf(st) {
    var s = st.answer && st.answer.size;
    var w = s && Number(s.w) > 0 ? Number(s.w) : 1280, h = s && Number(s.h) > 0 ? Number(s.h) : 800;
    return { w: w, h: h };
  }
  // the part of a touch frame's screen a phone browser gives a page: below the drawn status bar, above the home indicator (product-kit.css:
  // .pk-status is 54px high, 36px on the tablet; .pk-home is 5px high at 8px (9px on the Android phone) from the bottom, plus a gap)
  var INSETS = { phone: { top: 54, bottom: 21 }, android: { top: 54, bottom: 22 }, tablet: { top: 36, bottom: 21 } };
  function fit(st) {
    if (!st.screenEl) return;
    if (st.pageEl) {
      var z = sizeOf(st), sw = st.screenEl.clientWidth || 0, sh = st.screenEl.clientHeight || 0;
      var ins = INSETS[st.frameName] || { top: 0, bottom: 0 };
      var ah = sh ? Math.max(0, sh - ins.top - ins.bottom) : 0;
      var s = sw && ah ? Math.min(sw / z.w, ah / z.h) : 1;
      st.pageEl.style.width = z.w + 'px';
      st.pageEl.style.height = z.h + 'px';
      st.pageEl.style.transform = 'scale(' + round4(s) + ')';
      st.pageEl.style.left = sw ? Math.round((sw - z.w * s) / 2) + 'px' : '0px';
      st.pageEl.style.top = sh ? Math.round(ins.top + (ah - z.h * s) / 2) + 'px' : '0px';
      fitOver(st);
    }
    if (st.T && st.T.term) fitTerm(st);
  }
  function fitOver(st) {   // the overlay lies over the page as it is on screen, not scaled with the frame, so its tags read at their size
    if (!st.over || !st.pageEl || !st.pageEl.getBoundingClientRect || !st.liveEl.getBoundingClientRect) return;
    var p = st.pageEl.getBoundingClientRect(), o = st.liveEl.getBoundingClientRect();
    if (!p || !p.width || !o) return;
    st.over.style.inset = 'auto';
    st.over.style.left = Math.round(p.left - o.left) + 'px';
    st.over.style.top = Math.round(p.top - o.top) + 'px';
    st.over.style.width = Math.round(p.width) + 'px';
    st.over.style.height = Math.round(p.height) + 'px';
  }
  function ensurePage(st, mode) {
    var a = st.answer;
    if (!st.pageEl) {
      st.pageEl = el('div', 'pl-page', '', st.screenEl);
      st.iframe = null; st.img = null;
    }
    if (mode === 'web') {
      if (st.img) { st.pageEl.removeChild(st.img); st.img = null; }
      if (!st.iframe) {
        var f = el('iframe', 'pl-iframe', '', st.pageEl);
        attr(f, 'sandbox', SANDBOX);
        attr(f, 'referrerpolicy', 'no-referrer');
        attr(f, 'title', W.liveTitle);
        st.iframe = f;
      }
      if (st.iframe.getAttribute('src') !== a.url) attr(st.iframe, 'src', a.url);
    } else {
      if (st.iframe) { st.pageEl.removeChild(st.iframe); st.iframe = null; }
      var src = String(a.picture.url) + (a.picture.at ? '?v=' + enc(a.picture.at) : '');
      if (!st.img) { st.img = el('img', 'pl-img', '', st.pageEl); attr(st.img, 'alt', ''); }
      if (st.img.getAttribute('src') !== src) attr(st.img, 'src', src);
    }
  }
  function dropPage(st) {
    if (st.pageEl && st.pageEl.parentNode) st.pageEl.parentNode.removeChild(st.pageEl);
    st.pageEl = null; st.iframe = null; st.img = null;
    if (st.over && st.over.parentNode) st.over.parentNode.removeChild(st.over);
    st.over = null;
  }

  // the part overlay: slice 1's boxes (pd-box) over the page; the ones the assistant placed carry that in their tag
  function overlay(st, ctx, mode) {
    var a = st.answer;
    var regions = Array.isArray(a.regions) ? a.regions : [];
    var shown = mode === 'web' && st.hidden
      ? regions.filter(function (r) { return ctx.selected != null && r.part === ctx.selected; })   // hidden: only the selected part's box
      : regions;
    if (!st.over) st.over = el('div', 'pd-regions pl-over', '', st.liveEl);
    ctx.regionMap(st.over, shown, ctx.model, ctx.ans, ctx.selected, false);
    var by = {};
    shown.forEach(function (r) { if (r.by === 'assistant') by[r.part] = true; });
    var boxes = st.over.children || [];
    for (var i = 0; i < boxes.length; i++) {
      var b = boxes[i], part = b.getAttribute('data-part');
      if (!by[part]) continue;
      b.className = b.className + ' pl-box-by';
      var tag = null;
      for (var j = 0; j < (b.children || []).length; j++) if (String(b.children[j].className).indexOf('pd-btag') >= 0) tag = b.children[j];
      if (tag) tag.textContent = tag.textContent + ' · ' + W.byAssistant;
      else el('span', 'pd-btag pl-btag-by', ctx.titleOf(part) + ' · ' + W.byAssistant, b);
    }
    if (!st.overClick) {
      st.overClick = function (e) {
        for (var n = e.target; n && n !== st.over; n = n.parentNode) {
          if (n.getAttribute && n.getAttribute('data-part') != null) { ctx.onSelect(n.getAttribute('data-part')); return; }
        }
      };
      st.over.addEventListener('click', st.overClick);
    }
    fitOver(st);
  }
  function notPlaced(st, ctx) {   // the parts the page has no box for yet, beside the frame
    var ids = Array.isArray(st.answer.not_placed) ? st.answer.not_placed : [];
    if (st.side && st.side.parentNode) st.side.parentNode.removeChild(st.side);
    st.side = null;
    if (!ids.length) return;
    st.side = el('div', 'pd-np', '', st.liveEl);
    el('div', 'pd-nph', W.notPlacedHead, st.side);
    ids.forEach(function (id) {
      var item = el('div', 'pd-npi' + (ctx.selected === id ? ' pd-on' : ''), ctx.titleOf(id), st.side);
      attr(attr(attr(item, 'data-part', id), 'role', 'button'), 'tabindex', '0');
    });
  }

  // ---- the terminal ----
  function monoFont(st) {
    try {
      if (window.getComputedStyle && st.frameEl && st.frameEl.firstChild) {
        var v = String(window.getComputedStyle(st.frameEl.firstChild).getPropertyValue('--pk-mono') || '').trim();
        if (v) return v;
      }
    } catch (e) { /* the default below */ }
    return MONO;
  }
  function cellOf(st) {   // the width of one character, measured; the line height is the kit's
    var T = st.T, w = FONT_PX * 0.6;
    try {
      var probe = el('span', '', 'MMMMMMMMMM', T.host);
      probe.style.position = 'absolute'; probe.style.visibility = 'hidden'; probe.style.whiteSpace = 'pre';
      probe.style.font = '400 ' + FONT_PX + 'px ' + T.font;
      var m = probe.offsetWidth ? probe.offsetWidth / 10 : 0;
      T.host.removeChild(probe);
      if (m > 0) w = m;
    } catch (e) { /* the estimate stands */ }
    return { w: w, h: LINE_PX };
  }
  function fitTerm(st) {
    var T = st.T;
    if (!T || !T.term || !T.host) return;
    var hw = T.host.clientWidth || 0, hh = T.host.clientHeight || 0;
    if (!hw || !hh) return;
    var c = cellOf(st);
    var cols = Math.max(20, Math.floor((hw - 14) / c.w)), rows = Math.max(5, Math.floor(hh / c.h));
    if (cols === T.cols && rows === T.rows) return;
    T.cols = cols; T.rows = rows;
    if (T.term.resize) T.term.resize(cols, rows);
    sendSize(st);
  }
  function sendSize(st) { sendJson(st, { t: 'size', cols: st.T.cols, rows: st.T.rows }); }
  function sendJson(st, o) {
    var ws = st.T && st.T.ws;
    if (ws && ws.readyState === 1) ws.send(JSON.stringify(o));
  }
  function ensureTerm(st, ctx) {
    var a = st.answer;
    if (!st.T) st.T = { mode: 'idle', line: '', prompt: '', ws: null, term: null, host: null, cols: 80, rows: 24, ran: false, want: false, atStart: true, capAt: null, font: MONO };
    var T = st.T;
    if (!T.term || !T.host || T.host.parentNode !== st.screenEl) {
      if (T.term && T.term.dispose) T.term.dispose();
      T.font = monoFont(st);
      T.host = el('div', 'pl-term', '', st.screenEl);
      var Term = window.Terminal;
      T.term = new Term({ cols: T.cols, rows: T.rows, fontFamily: T.font, fontSize: FONT_PX, lineHeight: LINE_PX / FONT_PX, cursorBlink: true,
        convertEol: true, scrollback: 1000, disableStdin: T.mode === 'idle',
        theme: { background: PALETTE.background, foreground: PALETTE.foreground, cursor: PALETTE.cursor } });
      T.term.open(T.host);
      T.term.onData(function (d) { onKeys(st, d); });
      T.capAt = null;
    }
    if (T.mode === 'idle' && !T.ran && a.capture && a.capture.output != null) {   // the last opening run, read only
      var stamp = String(a.capture.at || '') + '|' + String(a.capture.output).length;
      if (T.capAt !== stamp) { T.capAt = stamp; if (T.term.reset) T.term.reset(); T.term.write(String(a.capture.output)); }
    }
    if (T.want && !T.ws) openSocket(st);
  }
  function disposeTerm(st) {
    var T = st.T;
    if (!T) return;
    closeSocket(st);
    if (T.term && T.term.dispose) T.term.dispose();
    T.term = null; T.host = null;
  }
  function closeSocket(st) {
    var T = st.T;
    if (!T || !T.ws) return;
    var ws = T.ws;
    T.ws = null;
    ws.onclose = null; ws.onerror = null; ws.onmessage = null;
    try { ws.close(); } catch (e) { /* already closed */ }
  }
  function runTerm(st) {   // "Run": one terminal, opened by a click
    var a = st.answer;
    if (!a || !a.found || a.found.missing || !a.token) return;
    if (!st.T) st.T = { mode: 'idle', line: '', prompt: '', ws: null, term: null, host: null, cols: 80, rows: 24, ran: false, want: false, atStart: true, capAt: null, font: MONO };
    var T = st.T;
    if (T.ws) return;
    T.want = true; T.ran = true; T.mode = 'connecting'; T.line = ''; st.showDrawing = false;
    if (T.term) openSocket(st);
    changed(st);
  }
  function openSocket(st) {
    var T = st.T, a = st.answer;
    T.want = false;
    if (T.term.reset) T.term.reset();
    if (T.term.options) T.term.options.disableStdin = false;
    T.atStart = true;
    var ws = new WebSocket('ws://' + location.host + '/api/product/live/term', ['an-live', 'an-token.' + a.token]);
    T.ws = ws; T.mode = 'connecting';
    ws.onopen = function () { if (T.ws === ws) { fitTerm(st); sendSize(st); } };
    ws.onmessage = function (ev) {
      if (T.ws !== ws) return;
      var m = null;
      try { m = JSON.parse(ev.data); } catch (e) { return; }
      if (m && typeof m === 'object') onMessage(st, m);
    };
    ws.onclose = function () { if (T.ws === ws) endSession(st); };
    ws.onerror = function () { if (T.ws === ws) endSession(st); };
    if (T.term.focus) T.term.focus();
  }
  function endSession(st) {
    var T = st.T;
    closeSocket(st);
    T.mode = 'idle'; T.line = '';
    if (T.term && T.term.options) T.term.options.disableStdin = true;
    changed(st);
  }
  function lineStart(st) {   // the cursor is at a line's start: a new line is not needed before the next words
    var T = st.T;
    if (!T.atStart) { T.term.write('\r\n'); T.atStart = true; }
  }
  function writePrompt(st) { var T = st.T; T.mode = 'prompt'; T.line = ''; T.term.write(T.prompt); T.atStart = false; }
  function onMessage(st, m) {
    var T = st.T, name = st.answer && st.answer.found ? st.answer.found.name : '';
    if (m.t === 'ready') {
      T.prompt = typeof m.prompt === 'string' && m.prompt ? m.prompt : '$ ' + name + ' ';
      writePrompt(st);
      changed(st);
    } else if (m.t === 'out' && typeof m.d === 'string') {
      T.term.write(m.d);
      T.atStart = /[\r\n]$/.test(m.d);
    } else if (m.t === 'exit') {
      lineStart(st);
      writePrompt(st);
      changed(st);
    } else if (m.t === 'error' && typeof m.line === 'string') {
      lineStart(st);
      T.term.write('\x1b[38;2;142;147;160m' + m.line + '\x1b[0m\r\n');   // the dim colour of the terminal frame's title
      T.atStart = true;
      if (T.mode === 'running') writePrompt(st);
      else if (T.mode === 'connecting') endSession(st);
    } else if (m.t === 'bye') {
      endSession(st);
    }
  }
  function onKeys(st, d) {   // at the prompt the line is edited here; while a program runs every key goes to it as it is
    var T = st.T;
    if (!T) return;
    for (var i = 0; i < d.length; i++) {
      if (T.mode === 'running') { sendJson(st, { t: 'in', d: d.slice(i) }); return; }
      if (T.mode !== 'prompt') return;
      var c = d.charAt(i);
      if (c === '\r' || c === '\n') {
        T.term.write('\r\n'); T.atStart = true;
        var line = T.line;
        T.line = ''; T.mode = 'running';
        sendJson(st, { t: 'run', line: line });
        changed(st);
      } else if (c === '\x7f' || c === '\b') {
        if (T.line.length) { T.line = T.line.slice(0, -1); T.term.write('\b \b'); }
      } else if (c === '\x03') {
        T.term.write('^C\r\n'); T.atStart = true;
        writePrompt(st);
      } else if (c === '\x1b') {   // an arrow or another key sequence: not used at the prompt
        if (d.charAt(i + 1) === '[') { i += 2; while (i < d.length && !/[A-Za-z~]/.test(d.charAt(i))) i++; }
        else i++;
      } else if (c >= ' ') {
        T.line += c; T.term.write(c); T.atStart = false;
      }
    }
  }
  function stopTerm(st) {   // while a program runs "Stop" ends it; at the prompt it ends the terminal
    var T = st.T;
    if (!T) return;
    if (T.mode === 'running') sendJson(st, { t: 'stop' });
    else endSession(st);
  }

  // ---- the holder ----
  function mount(holder, ctx) {
    if (!on() || !L || !ctx) return false;
    var st = L, mode = modeOf(st, ctx);
    st.mode = mode;
    if (mode === 'none') return false;
    ensureFrame(st, frameName(st, mode));
    if (st.liveEl.parentNode !== holder) holder.appendChild(st.liveEl);
    if (mode === 'term') {
      dropPage(st);
      if (st.side && st.side.parentNode) st.side.parentNode.removeChild(st.side);
      st.side = null;
      ensureTerm(st, ctx);
    } else {
      if (st.T && st.T.term) disposeTerm(st);
      ensurePage(st, mode);
      overlay(st, ctx, mode);
      notPlaced(st, ctx);
    }
    fit(st);
    return true;
  }

  // ---- the line and the buttons under the frame ----
  function button(label, cls, onPress, parent) {
    var b = el('button', 'btn sm ' + (cls || ''), label, parent);
    attr(b, 'type', 'button');
    b.addEventListener('click', onPress);
    return b;
  }
  function pictureLine(at) {
    var t = at ? U.clockTime(at) : '';
    return (t ? W.pictureFrom + t : W.noPlace) + W.notRunning;
  }
  function liveLine(st) {
    var a = st.answer, f = a.found;
    if (a.shows_line && String(a.shows).indexOf('live') === 0) return String(a.shows_line);
    if (f.native_bridge) return NATIVE_LINE;
    return LINES[a.shows && String(a.shows).indexOf('live') === 0 ? a.shows : 'live-' + (f.kind === 'cli' ? 'cli' : f.kind === 'phone-web' ? 'phone-web' : f.kind === 'desktop-web' ? 'desktop-web' : 'website')] || '';
  }
  // draws the line's words and this state's buttons; answers null when the live part has nothing to add (the screen draws its own foot)
  function foot(line, acts, o) {
    var st = L;
    if (!on() || !st || !st.answer || !st.answer.found || (o && o.pick)) return null;
    var a = st.answer, f = a.found, cli = f.kind === 'cli', mode = st.mode || 'none', T = st.T;
    var active = cli ? termActive(st) : !!(a.running && a.url);
    var text;
    if (mode === 'web' || (mode === 'term' && active)) text = liveLine(st);
    else if (mode === 'pic') text = pictureLine(a.picture && a.picture.at);
    else if (mode === 'term') text = pictureLine(a.capture && a.capture.at);
    else text = o && o.base != null ? o.base : '';
    var reason = f.missing || a.error || st.runError || (a.elsewhere && !active ? W.elsewhere : '') || (st.measureFailed ? W.measureFailed : '');
    line.className = (line.className + ' pl-line').trim();   // the live foot keeps its line on one row, the buttons after it (product-live.css)
    if (line.parentNode) line.parentNode.className = (line.parentNode.className + ' pl-foot').trim();
    if (acts) acts.className = (acts.className + ' pl-acts').trim();
    el('span', 'pd-shows-t', text, line);
    if (reason) el('span', 'pd-shows-t pl-why', ' · ' + reason, line);
    var canRun = !f.missing && !active && !a.starting && (a.needs_click || st.runPosted || a.elsewhere || cli);
    if (cli) {
      if (active) {
        button(st.showDrawing ? W.showLive : W.showDrawing, '', function () { st.showDrawing = !st.showDrawing; changed(st); }, acts);
        button(W.stop, '', function () { stopTerm(st); }, acts);
      } else if (canRun && a.token) button(W.run, 'pri', function () { runTerm(st); }, acts);
    } else if (active) {
      button(st.showDrawing ? W.showLive : W.showDrawing, '', function () { st.showDrawing = !st.showDrawing; changed(st); }, acts);
      if (!st.showDrawing) {
        if (st.wait) el('span', 'pd-shows-t', W.measuring, acts);
        else button(W.showParts, '', function () { postMeasure(st); }, acts);
      }
      button(W.stop, '', function () { postStop(st); }, acts);
    } else if (a.starting) el('span', 'pd-shows-t', W.starting, acts);
    else if (canRun) button(W.run, 'pri', function () { postRun(st); }, acts);
    var shownLive = mode === 'web' || (mode === 'term' && active);
    return { menu: mode === 'none', picture: !shownLive };
  }

  // ---- the state that makes the screen draw again ----
  function key() {
    var st = L;
    if (!on() || !st) return 'off';
    return JSON.stringify([st.id, st.answer, st.failed, st.showDrawing, st.hidden, st.wait ? 1 : 0, st.runError, st.measureFailed, st.runPosted,
      st.T ? [st.T.mode, st.T.ran] : 0]);
  }

  // ---- sync: every draw of the screen says it is still shown ----
  function sync(verId, o) {
    if (!on()) return;
    if (L && L.verId !== verId) teardown(L, false);
    if (!L) {
      L = { id: ++serial, verId: verId, redraw: null, answer: null, failed: false, timer: null, touchTimer: null, reading: false, lastSync: now(),
        showDrawing: false, hidden: false, wait: null, runPosted: false, runError: '', measureFailed: false, mode: 'none', liveEl: null, T: null };
      listen();
    }
    L.redraw = o && o.redraw ? o.redraw : L.redraw;
    L.lastSync = now();
    if (!L.timer && !L.reading) poll(L);
    fit(L);
  }
  function teardown(st, stop) {
    var started = !!(st.answer && (st.answer.running || st.answer.starting)) || st.runPosted || !!(st.T && st.T.ran);
    if (st.timer) { clearTimeout(st.timer); st.timer = null; }
    if (st.touchTimer) { clearTimeout(st.touchTimer); st.touchTimer = null; }
    dropFrame(st);
    if (L === st) L = null;
    if (stop && started) sendStopOnLeave();
  }
  function leave() {   // the screen was left: the terminal closes and the product is told to stop
    if (L) teardown(L, true);
  }

  // ---- the page's listeners, made once ----
  function onBlur() {   // a click into the live page moves focus to its iframe: the window loses focus and the iframe is the active element
    var st = L;
    if (!st || !st.iframe || st.hidden) return;
    if (document.activeElement === st.iframe) { st.hidden = true; changed(st); }
  }
  function onHash() { if (!/^#\/product(\/|$)/.test(String(window.location.hash || ''))) leave(); }
  function listen() {
    if (listening || typeof window.addEventListener !== 'function') return;
    listening = true;
    window.addEventListener('blur', onBlur);
    window.addEventListener('hashchange', onHash);
    window.addEventListener('pagehide', leave);
  }

  window.App.productLive = { mount: mount, wants: wants, holds: holds, sync: sync, key: key, foot: foot, leave: leave };
})();
