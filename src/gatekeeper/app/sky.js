/* The night sky behind the app (docs/app-screens.md, "The night sky"): a deep-blue sky with soft stars and a faint
   Milky Way, the moon on its arch by the event's time, first light low on the horizon only near the deadline, and the
   app's panels as frosted glass over it (sky.css). The side bar's "Sky behind the app" switch turns it off (solid navy
   panels, no sky). A classic script: it sets window.Sky, and module.exports when node loads it.
   The little things, each tied to data and drawn once, never looping: a star in a small constellation for each part
   whose demo step has a confirmed "it worked" run, and one shooting star when the last AI helper hears a change. */
(function (root) {
  'use strict';

  var KEY = 'relate.sky';              // the browser's memory of the switch: 'on' or 'off'
  var SPAN_HOURS = 30;                 // the moon's trip when the event has no start: the last 30 hours
  var EVENT_EVERY_MS = 10000, DEMO_EVERY_MS = 60000, TICK_MS = 30000;   // the demo's stars change only when a step's state does

  // ---------- the moon: one small function, so a new drawing drops in ----------
  // mx and my are the moon's centre in the window's own pixels (from the left, from the top); the answer is the moon's
  // background layers, fixed to the window, for the top of the glass's background: two faint grey patches on a soft-edged
  // disc about 30 px across, a close glow and a wide quiet halo.
  function moonLayers(mx, my, local) {
    function px(v) { return Math.round(v) + 'px'; }
    function at(x, y) { return 'circle at ' + px(x) + ' ' + px(y); }
    var fix = local ? '' : ' fixed';   // a page that scales or moves the frame places the layers itself (see paint)
    return 'radial-gradient(' + at(mx - 4, my - 3) + ',rgba(150,160,190,.22) 0,rgba(150,160,190,0) 6px)' + fix + ',' +
      'radial-gradient(' + at(mx + 5, my + 5) + ',rgba(150,160,190,.16) 0,rgba(150,160,190,0) 5px)' + fix + ',' +
      'radial-gradient(' + at(mx, my) + ',#F5F7FC 0,#EEF2FA 12px,#E4EAF7 15px,rgba(226,234,250,.5) 16.5px,' +
      'rgba(206,219,252,.24) 26px,rgba(190,206,255,.09) 56px,rgba(180,200,255,.035) 120px,rgba(180,200,255,0) 210px)' + fix;
  }
  // the moon as a small dot on the Event page's band (the band's own x and y, in percent)
  function moonBandGradient(xPct, yPct) {
    return 'radial-gradient(circle at ' + xPct.toFixed(1) + '% ' + yPct.toFixed(1) + '%,#F3F5FA 0,#F3F5FA 5px,rgba(220,230,255,.4) 9px,transparent 20px)';
  }

  // ---------- the arch: (0%, 25%) up, a level peak at (80%, 75%), (100%, 50%), measured from the bottom left ----------
  function archHeight(x) {
    if (x <= 80) { var u = x / 80; return 25 + 50 * (1 - (1 - u) * (1 - u)); }
    var v = (x - 80) / 20; return 75 - 25 * v * v;
  }

  // how far first light has come, by hours left: none at 30, .12 at 8, .22 at 6, .78 at 1, nearly full at the deadline
  var DAWN = [[30, 0], [8, .12], [6, .22], [1, .78], [0, .95]];
  function dawn(hours) {
    if (hours >= DAWN[0][0]) return 0;
    for (var i = 1; i < DAWN.length; i++) {
      if (hours >= DAWN[i][0]) {
        var a = DAWN[i - 1], b = DAWN[i];
        return a[1] + (b[1] - a[1]) * (a[0] - hours) / (a[0] - b[0]);
      }
    }
    return DAWN[DAWN.length - 1][1];
  }

  // The sky for a time: hoursLeft (null with no event: a fixed night, the moon at its peak) and spanHours (the event's
  // length, from its start to its deadline, or 30 when it has no start).
  function skyFor(hoursLeft, spanHours) {
    var span = spanHours > 0 ? spanHours : SPAN_HOURS;
    var x, d;
    if (hoursLeft == null || isNaN(hoursLeft)) { x = 80; d = 0; }
    else { x = Math.max(0, Math.min(1, (span - hoursLeft) / span)) * 100; d = dawn(hoursLeft); }
    var h = archHeight(x);
    // his arch is pulled in 3% at each end, so the whole disc shows: across = 3 + 0.94 x percent of the window's width
    return { x: x, h: h, up: 100 - h, dawn: d, mx: (3 + .94 * x) / 100 * 1440, my: (100 - h) / 100 * 900 };
  }

  // ---------- colours: a night set and a day set, mixed by first light in OKLab so blue never passes through green ----------
  var NIGHT = ['oklch(0.13 0.035 268)', 'oklch(0.17 0.045 265)', 'oklch(0.21 0.05 260)', 'oklch(0.24 0.05 257)', 'oklch(0.27 0.05 255)'];
  var DAY = ['oklch(0.16 0.04 266)', 'oklch(0.24 0.06 262)', 'oklch(0.36 0.07 255)', 'oklch(0.52 0.06 70)', 'oklch(0.66 0.11 55)'];
  var STOPS = [0, 40, 70, 90, 100];
  function mix(a, b, t) { return 'color-mix(in oklab, ' + b + ' ' + Math.round(t * 100) + '%, ' + a + ')'; }
  function skyGradient(d) {
    return 'linear-gradient(in oklab 180deg,' + NIGHT.map(function (n, i) { return mix(n, DAY[i], d) + ' ' + STOPS[i] + '%'; }).join(',') + ')';
  }

  // ---------- the stars and the faint Milky Way: one drawn picture, made once ----------
  function prng(seed) {   // mulberry32: the same stars every time
    var a = seed >>> 0;
    return function () {
      a = (a + 0x6D2B79F5) >>> 0;
      var t = a;
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  function starfieldSvg() {
    var rnd = prng(7);
    function uni(a, b) { return a + (b - a) * rnd(); }
    function pick(list) { return list[Math.floor(rnd() * list.length)]; }
    var p = ["<svg xmlns='http://www.w3.org/2000/svg' width='1440' height='900' viewBox='0 0 1440 900'>",
      "<defs><filter id='b' x='-50%' y='-50%' width='200%' height='200%'><feGaussianBlur stdDeviation='46'/></filter>",
      "<filter id='g' x='-200%' y='-200%' width='500%' height='500%'><feGaussianBlur stdDeviation='.8'/></filter>",
      "<linearGradient id='mw' x1='0' y1='1' x2='1' y2='0'><stop offset='0' stop-color='rgb(170,190,255)' stop-opacity='0'/>",
      "<stop offset='.35' stop-color='rgb(190,205,255)' stop-opacity='.16'/><stop offset='.6' stop-color='rgb(230,220,255)' stop-opacity='.20'/>",
      "<stop offset='1' stop-color='rgb(170,190,255)' stop-opacity='0'/></linearGradient></defs>",
      // the Milky Way: a soft diagonal band with a darker dust lane along it
      "<g filter='url(#b)'><ellipse cx='720' cy='430' rx='900' ry='120' transform='rotate(-24 720 430)' fill='url(#mw)'/>",
      "<ellipse cx='760' cy='420' rx='700' ry='34' transform='rotate(-24 760 420)' fill='rgb(6,10,26)' fill-opacity='.35'/></g>"];
    var i, x, y, r, o;
    for (i = 0; i < 240; i++) {
      x = uni(0, 1440); y = uni(0, 880); r = pick([1.0, 1.2, 1.4, 1.6, 1.8, 2.1]);
      o = uni(.35, .8) * (1 - .45 * y / 900);
      p.push("<circle cx='" + x.toFixed(0) + "' cy='" + y.toFixed(0) + "' r='" + r.toFixed(1) + "' fill='rgb(" +
        pick(['255,255,255', '220,230,255', '255,240,220']) + ")' fill-opacity='" + o.toFixed(2) + "' filter='url(#g)'/>");
    }
    for (i = 0; i < 14; i++) {   // a few brighter stars with a soft glow
      x = uni(40, 1400); y = uni(20, 620);
      p.push("<g filter='url(#g)'><circle cx='" + x.toFixed(0) + "' cy='" + y.toFixed(0) + "' r='3.4' fill='rgb(235,240,255)' fill-opacity='.8'/></g>");
      p.push("<circle cx='" + x.toFixed(0) + "' cy='" + y.toFixed(0) + "' r='1.3' fill='white' fill-opacity='.95'/>");
    }
    p.push('</svg>');
    return p.join('');
  }
  function svgUrl(svg) { return 'url("data:image/svg+xml;utf8,' + encodeURIComponent(svg) + '")'; }

  // ---------- the little things ----------
  // one star per finished part: a part is finished when a demo step that has it has a confirmed "it worked" run
  // (GET /api/demo: the step's state is 'worked'); a worked step with no parts counts as one finished part itself
  function finishedParts(demo) {
    var out = [], seen = {};
    ((demo && demo.steps) || []).forEach(function (st) {
      if (!st || st.state !== 'worked') return;
      var parts = st.parts && st.parts.length ? st.parts.map(function (p) { return 'part:' + p.id; }) : ['step:' + st.id];
      parts.forEach(function (id) { if (!seen[id]) { seen[id] = 1; out.push(id); } });
    });
    return out;
  }
  // where the constellation's stars sit, in the side bar's empty middle; the first finished part takes the first place
  var PLACES = [[48, 470], [92, 438], [140, 456], [168, 512], [204, 494], [196, 560], [150, 590], [104, 570], [60, 612], [40, 548], [112, 520], [30, 420]];
  function constellationSvg(ids, fresh) {
    var pts = ids.slice(0, PLACES.length).map(function (id, i) { return { id: id, x: PLACES[i][0], y: PLACES[i][1] }; });
    var s = ["<svg xmlns='http://www.w3.org/2000/svg' width='1440' height='900' viewBox='0 0 1440 900'><defs><filter id='cg'><feGaussianBlur stdDeviation='1.6'/></filter></defs>"];
    if (pts.length > 1) s.push("<polyline points='" + pts.map(function (q) { return q.x + ',' + q.y; }).join(' ') + "' fill='none' stroke='rgb(200,215,255)' stroke-opacity='.45' stroke-width='1.4'/>");
    pts.forEach(function (q) {
      s.push("<g class='" + (fresh[q.id] ? 'sky-born' : '') + "'><g filter='url(#cg)'><circle cx='" + q.x + "' cy='" + q.y + "' r='4.6' fill='rgb(255,236,190)' fill-opacity='.9'/></g>" +
        "<circle cx='" + q.x + "' cy='" + q.y + "' r='2.2' fill='white'/></g>");
    });
    s.push('</svg>');
    return s.join('');
  }
  var SHOOT = "<svg xmlns='http://www.w3.org/2000/svg' width='1440' height='900' viewBox='0 0 1440 900'><defs>" +
    "<linearGradient id='ss' x1='0' y1='0' x2='1' y2='0'><stop offset='0' stop-color='white' stop-opacity='0'/><stop offset='1' stop-color='white' stop-opacity='.9'/></linearGradient>" +
    "<filter id='sg'><feGaussianBlur stdDeviation='1.6'/></filter></defs>" +
    "<line x1='560' y1='14' x2='720' y2='40' stroke='url(#ss)' stroke-width='3' stroke-linecap='round'/>" +
    "<g filter='url(#sg)'><circle cx='720' cy='40' r='4.4' fill='white' fill-opacity='.8'/></g><circle cx='720' cy='40' r='2.6' fill='white'/></svg>";

  // ---------- the switch ----------
  var memory = null;   // the switch when the browser keeps nothing
  function readSwitch() {
    var v = memory;
    try { if (root.localStorage) v = root.localStorage.getItem(KEY) || v; } catch (e) { /* no storage */ }
    return v !== 'off';   // on by default
  }
  function writeSwitch(on) {
    memory = on ? 'on' : 'off';
    try { if (root.localStorage) root.localStorage.setItem(KEY, memory); } catch (e) { /* no storage */ }
  }

  var S = { now: null, on: true, mounted: false, event: null, eventAt: 0, idea: null, demo: null, timers: [], seen: null, drawn: null, heard: {}, parts: null };

  function doc() { return root.document; }
  function el(sel) { return doc().querySelector(sel); }

  // the hours left now, from the last event answer and the time since it arrived; null with no event or no deadline
  function hoursLeft() {
    var j = S.event;
    if (!j || !j.event || !j.clock || j.clock.hours_left == null || j.clock.at == null) return null;
    if (S.now) return (Date.parse(j.clock.at) - S.now()) / 3600000;   // a page with its own clock (the judges' page)
    return j.clock.hours_left - (root.performance.now() - S.eventAt) / 3600000;
  }
  function spanHours() {   // from the event's start to its deadline when the event has a start, else the last 30 hours
    var j = S.event, e = j && j.event;
    var start = e && e.start ? Date.parse(e.start) : NaN, end = j && j.clock && j.clock.at ? Date.parse(j.clock.at) : NaN;
    return !isNaN(start) && !isNaN(end) && end > start ? (end - start) / 3600000 : SPAN_HOURS;
  }

  // A page that scales or moves the app's frame cannot use fixed backgrounds (they follow the browser window, not the
  // frame), so there each glass panel is told where it sits in the frame and sky.css offsets the moon by that.
  function placeInFrame() {
    var screen = el('.screen');
    if (!screen) return;
    var fr = screen.getBoundingClientRect(), k = screen.offsetWidth ? fr.width / screen.offsetWidth : 1;
    [['.sb', 'sb'], ['.main', 'main']].forEach(function (p) {
      var n = el(p[0]);
      if (!n) return;
      var r = n.getBoundingClientRect();
      doc().documentElement.style.setProperty('--' + p[1] + '-ox', Math.round((r.left - fr.left) / k) + 'px');
      doc().documentElement.style.setProperty('--' + p[1] + '-oy', Math.round((r.top - fr.top) / k) + 'px');
    });
  }

  // the sky's numbers as CSS variables on the page (sky.css reads them)
  function paint() {
    if (!doc()) return;
    var de = doc().documentElement;
    de.classList.toggle('sky-on', S.on);
    var s = skyFor(hoursLeft(), spanHours());
    var st = de.style;
    st.setProperty('--sky-gradient', skyGradient(s.dawn));
    st.setProperty('--sky-moon-layers', moonLayers(s.mx, s.my, !!S.now));
    st.setProperty('--moon-attach', S.now ? 'scroll' : 'fixed');
    if (S.now) placeInFrame();
    st.setProperty('--moon-x', Math.round(s.mx) + 'px');
    st.setProperty('--moon-y', Math.round(s.my) + 'px');
    st.setProperty('--sky-star-opacity', (1 - .65 * s.dawn).toFixed(3));
    st.setProperty('--sky-band-moon', moonBandGradient(Math.max(2.5, Math.min(97.5, s.x)), 100 - (s.h - 15) * 1.25));
    S.last = s;
    scheduleMark();
  }

  // ---------- words near the moon are lit by it and stay readable (WCAG AA with a 10% margin) ----------
  // Each piece of text within 90 px of the moon's centre has its parent marked .near-moon; grey text there is also
  // marked .moonlit (moon-white; coloured status text keeps its colour). --plate is the least navy strength behind
  // that text, worked out from its own colour and size, that keeps it AA over the moon's brightest point.
  var NEAR = 90, NAVY = [10, 18, 46], MOONLIGHT = [245, 247, 252];
  function linear(c) { c /= 255; return c <= .03928 ? c / 12.92 : Math.pow((c + .055) / 1.055, 2.4); }
  function lumOf(c) { return .2126 * linear(c[0]) + .7152 * linear(c[1]) + .0722 * linear(c[2]); }
  function plateFor(el) {
    var cs = root.getComputedStyle(el), v = cs.color.match(/[\d.]+/g).map(Number), al = v.length > 3 ? v[3] : 1;
    var size = parseFloat(cs.fontSize), big = size >= 24 || (size >= 18.66 && +cs.fontWeight >= 700);
    var need = (big ? 3 : 4.5) * 1.1;
    for (var a = 0; a <= 1.0001; a += .02) {
      var bg = MOONLIGHT.map(function (m, i) { return a * NAVY[i] + (1 - a) * m; });
      var fg = v.slice(0, 3).map(function (c, i) { return al * c + (1 - al) * bg[i]; });
      var l1 = lumOf(fg), l2 = lumOf(bg);
      if ((Math.max(l1, l2) + .05) / (Math.min(l1, l2) + .05) >= need) return Math.min(1, a + .02);
    }
    return 1;
  }
  function markNearMoon() {
    var d = doc();
    if (!d) return 0;
    Array.prototype.forEach.call(d.querySelectorAll('.near-moon'), function (e) { e.classList.remove('near-moon', 'moonlit', 'near-moon-i'); e.style.removeProperty('--plate'); e.style.removeProperty('--moon-ex'); e.style.removeProperty('--moon-ey'); });
    var screen = el('.screen');
    var mx = S.last ? S.last.mx : NaN, my = S.last ? S.last.my : NaN;
    if (!S.on || !screen || isNaN(mx)) return 0;
    // the moon is placed in the frame's own 1440 x 900 pixels; a page that scales or moves the frame (the judges' page) gets the boxes measured back into them
    var fr = screen.getBoundingClientRect(), k = screen.offsetWidth ? fr.width / screen.offsetWidth : 1;
    var walker = d.createTreeWalker(screen, 4), n, count = 0;   // 4: text nodes
    while ((n = walker.nextNode())) {
      if (!n.textContent.trim()) continue;
      var p = n.parentElement;
      if (!p || p.closest('.btn.pri')) continue;
      var range = d.createRange();
      range.selectNodeContents(n);
      var boxes = range.getClientRects();
      for (var i = 0; i < boxes.length; i++) {
        var b = { left: (boxes[i].left - fr.left) / k, right: (boxes[i].right - fr.left) / k, top: (boxes[i].top - fr.top) / k, bottom: (boxes[i].bottom - fr.top) / k };
        var dx = Math.max(b.left - mx, 0, mx - b.right), dy = Math.max(b.top - my, 0, my - b.bottom);
        if (dx * dx + dy * dy < NEAR * NEAR) {
          var c = root.getComputedStyle(p).color.match(/[\d.]+/g).map(Number);
          if (Math.max(c[0], c[1], c[2]) - Math.min(c[0], c[1], c[2]) < 60) p.classList.add('moonlit');
          p.classList.add('near-moon');
          if (/^inline/.test(root.getComputedStyle(p).display)) p.classList.add('near-moon-i');   // a line of text is drawn over the font's own box, which can stick out of a short line box; the plate covers it
          p.style.setProperty('--plate', plateFor(p).toFixed(2));
          if (S.now) {   // the plate's centre in the word's own box, as the frame is scaled
            var pr = p.getBoundingClientRect();
            p.style.setProperty('--moon-ex', Math.round(mx - (pr.left - fr.left) / k) + 'px');
            p.style.setProperty('--moon-ey', Math.round(my - (pr.top - fr.top) / k) + 'px');
          }
          count++;
          break;
        }
      }
    }
    return count;
  }
  // A screen that redraws part of itself makes new elements without the marks: they are put back before the next frame
  // is drawn (a frame waiting on the 80 ms timer showed the words unlit), once for any number of changes.
  var markFrame = false;
  function markBeforeFrame() {
    if (markFrame) return;
    if (!root.requestAnimationFrame) { markNearMoon(); return; }
    markFrame = true;
    root.requestAnimationFrame(function () { markFrame = false; markNearMoon(); });
  }
  var markTimer = null;
  function scheduleMark() {   // at most once in a while, after the page has changed, scrolled or been resized
    if (markTimer || !root.setTimeout) return;
    markTimer = root.setTimeout(function () { markTimer = null; markNearMoon(); }, 80);
  }

  function layersHtml() {
    return '<div class="sky-stars"></div><div class="sky-fun"></div>';
  }

  // draws the constellation when the finished parts changed; a star that is new since the last read is born once (a soft fade-in)
  function drawFun() {
    var box = el('.sky-fun');
    if (!box || !S.parts) return;
    var key = S.parts.join('|');
    if (key === S.drawn) return;
    var fresh = {};
    S.parts.forEach(function (id) { if (S.seen && !S.seen[id]) fresh[id] = true; });
    S.seen = S.seen || {};
    S.parts.forEach(function (id) { S.seen[id] = true; });
    S.drawn = key;
    box.innerHTML = constellationSvg(S.parts, fresh);
  }

  function shoot() {
    var box = el('.screen');
    if (!box || !S.on) return;
    var n = doc().createElement('div');
    n.className = 'sky-shoot';
    n.innerHTML = SHOOT;
    n.addEventListener('animationend', function () { if (n.parentNode) n.parentNode.removeChild(n); });
    box.appendChild(n);
  }

  // True when every helper that can hear has heard (`cannot(id)` is true for one that cannot hear and has not heard; a
  // helper that has heard counts as heard whatever its program); false when no helper can hear.
  function allHeard(paths, cannot) {
    var hear = paths.filter(function (p) { return p.lit || !(cannot && cannot(p.helper)); });
    return hear.length > 0 && hear.every(function (p) { return p.lit; });
  }

  // The app's draw calls this with its context: when the last AI helper that can hear has heard the drawn version, one shooting star
  // (a version first seen already heard by everyone gets none).
  function update(ctx, cannot) {
    if (!ctx) return;
    var idea = ctx.ver && ctx.ver.idea_id ? ctx.ver.idea_id : '';
    if (S.idea !== idea) { S.idea = idea; S.event = null; S.demo = null; S.parts = null; S.seen = null; S.drawn = null; if (S.on) poll(); }
    var paths = ctx.graph && ctx.graph.paths, v = ctx.ver && ctx.ver.id;
    if (!paths || !paths.length || !v) return;
    var all = allHeard(paths, cannot);
    if (S.heard[v] === false && all) shoot();
    S.heard[v] = all;
  }

  function pollEvent() {
    var App = root.App, idea = S.idea, q = idea ? '?idea=' + encodeURIComponent(idea) : '';
    if (!App || !App.get) return;
    App.get('/api/event' + q).then(function (j) { if (S.idea !== idea) return; S.event = j; S.eventAt = root.performance.now(); paint(); }, function () { /* keep the last answer */ });
  }
  function pollDemo() {
    var App = root.App, idea = S.idea, q = idea ? '?idea=' + encodeURIComponent(idea) : '';
    if (!App || !App.get) return;
    App.get('/api/demo' + q).then(function (j) {
      if (S.idea !== idea) return;
      S.demo = j && j.demo; S.parts = finishedParts(S.demo);
      drawFun();
    }, function () { /* keep the last answer */ });
  }
  function poll() { pollEvent(); pollDemo(); }

  // the clock's repaint and the two polls run only while the switch is on
  function startTimers() {
    if (S.timers.length || !root.setInterval) return;
    S.timers.push(root.setInterval(paint, TICK_MS),
      root.setInterval(function () { if (S.idea != null) pollEvent(); }, EVENT_EVERY_MS),
      root.setInterval(function () { if (S.idea != null) pollDemo(); }, DEMO_EVERY_MS));
  }
  function stopTimers() {
    S.timers.forEach(function (t) { root.clearInterval(t); });
    S.timers = [];
  }

  function setOn(on) {
    S.on = !!on; writeSwitch(S.on); paint();
    if (S.on) { startTimers(); poll(); } else stopTimers();
    if (root.App && root.App.redraw) root.App.redraw();
    var sw = doc() && el('[data-sky]');   // the side bar is drawn again: keyboard focus stays on the new switch
    if (sw && sw.focus && S.pressedByKey) sw.focus();
  }

  function switchHtml() {
    return '<div class="foot sky-switch" role="switch" tabindex="0" aria-checked="' + (S.on ? 'true' : 'false') + '" data-sky="toggle">' +
      '<span>Sky behind the app</span><span class="sky-tog' + (S.on ? ' on' : '') + '"><i></i></span></div>';
  }

  // the page's own start: the sky on the page, the clock, the switch's presses
  function mount() {
    if (S.mounted || !doc()) return;
    S.mounted = true;
    S.on = readSwitch();
    var stars = el('.sky-stars');
    if (stars) stars.style.backgroundImage = svgUrl(starfieldSvg());
    paint();
    if (S.on) startTimers();
    function press(e) {
      var n = e.target && e.target.closest ? e.target.closest('[data-sky]') : null;
      if (!n) return;
      e.preventDefault();
      S.pressedByKey = e.type === 'keydown';
      setOn(!S.on);
      S.pressedByKey = false;
    }
    doc().addEventListener('scroll', scheduleMark, true);
    root.addEventListener('resize', scheduleMark);
    root.addEventListener('hashchange', scheduleMark);
    var scr = el('.screen');
    if (scr && root.MutationObserver) new root.MutationObserver(markBeforeFrame).observe(scr, { childList: true, subtree: true, characterData: true });
    doc().addEventListener('click', press);
    doc().addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') press(e); });
  }

  var Sky = {
    moonLayers: moonLayers, markNearMoon: markNearMoon, moonBandGradient: moonBandGradient, archHeight: archHeight, dawn: dawn, skyFor: skyFor,
    skyGradient: skyGradient, starfieldSvg: starfieldSvg, finishedParts: finishedParts, allHeard: allHeard, constellationSvg: constellationSvg,
    layersHtml: layersHtml, switchHtml: switchHtml, mount: mount, update: update, markBeforeFrame: markBeforeFrame, shoot: shoot,
    isOn: function () { return S.on; }, setOn: setOn,
    // a page with its own clock gives the time as milliseconds; the moon and the dawn then follow it, and repaint() draws them again
    setNow: function (fn) { S.now = fn; paint(); }, repaint: paint
  };
  root.Sky = Sky;
  if (typeof module !== 'undefined' && module.exports) module.exports = Sky;
})(typeof window !== 'undefined' ? window : globalThis);
