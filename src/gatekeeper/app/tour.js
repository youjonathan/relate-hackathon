// The judge's path (the switch `judge_path`, docs/judge-path.md): on a copy the desktop app made with "Try this out if
// you're a Relate judge", a small bar marks everything shown as "From the example's story" and carries a "Tour" link,
// and a tour of one card per main screen opens by itself the first time. It reuses the `.tour`, `.tourcard` and `.tt`
// rules in look.css. This file reads `GET /api/judge` once (with the switch off, or on any other copy, that address
// answers 404 or `{"judge": false}` and this file draws nothing at all) and writes only `POST /api/judge/tour-seen`.
// Every text from the server is set as text.
(function () {
  // stand-in words (picks page): the bar's line, the buttons and every card, until the owner picks the wording
  var WORDS = {
    mark: "From the example's story",   // stand-in words (picks page); the server's `mark` is used when it gives one
    line: 'Everything here was played from the saved Clipboard example; what you do from now on is your own.',   // stand-in words (picks page)
    tour: 'Tour',   // stand-in words (picks page)
    next: 'Next', back: 'Back', skip: 'Skip', done: 'Open Talk',   // stand-in words (picks page)
    of: ' of ',
    fix: 'To fix it: '   // stand-in words (picks page)
  };
  // stand-in words (picks page): one sentence per screen
  var CARDS = [
    { go: 'product', title: 'Product', text: 'What the team is building right now: the app drawn on the right, and on the left what it is and who it is for, with a link to the Product requirements.' },
    { go: 'graph', title: 'Graph', text: 'Every part, helper, file and change, and how one change reached each helper.' },
    { go: 'notes', title: 'Notes', text: 'The team’s notes, and the changes of plan that came out of them.' },
    { go: 'research', title: 'Research', text: 'The shelf of reports the helpers wrote from what they read for the project, each one open to read.', only: 'research' },   // stand-in words (picks page)
    { go: 'helpers', title: 'AI helpers', text: 'Each coding helper, what it is working on, and whether it has heard the latest change.' },
    { go: 'demo', title: 'Demo', text: 'The steps of the demo, and whether each still works after the latest changes.' },
    { go: 'talk', title: 'Ask Talk', text: 'Talk answers questions about Clipboard when this Mac has Claude Code. Everything here can be read without it.', only: 'talk', last: true }   // stand-in words (picks page)
  ];
  // stand-in words (picks page): the Event card, with `tabs_seven` on (it covers what the Demo card said)
  var EVENT_TEXT = 'The event, how its scoring lines stand, and the demo steps with whether each still works after the latest changes.';
  // With the switch `app_setup` on the tour walks the side bar's seven rows (one or two sentences each) and ends on "Now build on it".
  // Each card names the routes its row may have: the first one present in the side bar is used (the bar is being rebuilt
  // by the switch `tabs_seven`, which renames Design and Agents), and a card whose row is absent is left out.
  // stand-in words (picks page): every card below, and the two endings
  var SETUP_CARDS = [
    { routes: ['talk'], title: 'Talk', text: 'Ask for what to build next, in plain words. Talk reads this project and answers from it.' },   // stand-in words (picks page)
    { routes: ['event'], title: 'Event', text: 'What the event asks for, and how Clipboard answers each of its scoring lines.' },   // stand-in words (picks page)
    { routes: ['product'], title: 'Product', text: 'What Clipboard is, drawn on the right, and on the left what it is and who it is for, with a link to the Product requirements.' },   // stand-in words (picks page)
    { routes: ['design', 'pins'], title: 'Design', text: 'Where the team pins changes on a picture of Clipboard. The example has no picture yet, so this page starts empty: on Product, press Use a picture, then click on it here to pin a change.' },   // stand-in words (picks page)
    { routes: ['research'], title: 'Research', text: 'What helpers read for Clipboard, and how the event’s scoring lines stand.' },   // stand-in words (picks page)
    { routes: ['agents', 'helpers'], title: 'Agents', text: 'Each coding helper, what it is working on, and whether it has heard the latest change.' },   // stand-in words (picks page)
    { routes: ['graph'], title: 'Graph', text: 'Every part, helper, file and change, and how one change reached each helper.' }   // stand-in words (picks page)
  ];
  var BUILD = {   // stand-in words (picks page): the last card, with Claude Code and without it
    title: 'Now build on it',
    withClaude: 'Talk is where you ask for the next thing. Try: add a dark mode. Talk hands that part to your own Claude Code helper.',
    withoutClaude: 'Building on Clipboard needs your own Claude Code.',
    signIn: 'then run claude once to sign in',
    signInFirst: 'Claude Code is installed but not signed in: open Terminal, type claude and sign in once'
  };
  var RING_MS = 500;

  var S = { judge: null, sw: null, assist: null, open: false, at: 0, timer: null, ringed: null, wired: false };

  function esc(t) {
    return String(t == null ? '' : t).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  // The cards for this page's switches: 5 to 7, one per main screen, the last one always "Now build on it".
  function cards(switchOn) {
    var on = typeof switchOn === 'function' ? switchOn : function () { return false; };
    var seven = on('tabs_seven');   // seven side bar rows: no Notes card, and the Demo card is the Event card
    var out = CARDS.filter(function (c) { return (!c.only || c.last || on(c.only)) && !(seven && c.go === 'notes'); }).map(function (c) {
      if (seven && c.go === 'demo') return { go: 'event', title: 'Event', text: EVENT_TEXT, last: false };
      if (seven && c.go === 'helpers') return { go: 'agents', title: 'Agents', text: c.text, last: false };   // the Agents row's address
      return { go: c.go, title: c.title, text: c.text, last: !!c.last };
    });
    var last = out[out.length - 1];
    if (!on('talk')) last.go = 'product';   // with Talk off the last card opens Product
    return out;
  }

  function switchOn(name) { return !!(window.App && window.App.switchOn && window.App.switchOn(name)); }

  // The switches this file read itself at the start (so `app_setup` is known before the first card), else the page's own.
  function swOn(name) { return S.sw ? S.sw[name] === true : switchOn(name); }

  // The routes of the side bar's rows now drawn (null while the bar is not drawn yet).
  function barRoutes() {
    var sb = document.getElementById && document.getElementById('sb'), h = sb && typeof sb.innerHTML === 'string' ? sb.innerHTML : '', out = [];
    h.replace(/data-go="#\/([a-z-]+)"/g, function (m, r) { out.push(r); return m; });
    return out.length ? out : null;
  }

  // Whether a route has a row: in the drawn side bar, or (bar not drawn yet) by the switches that decide it.
  function routeThere(route, rows, on) {
    if (rows) return rows.indexOf(route) >= 0;
    var by = { talk: 'talk', research: 'research', pins: 'pins', design: 'tabs_seven', agents: 'tabs_seven' };
    return by[route] ? on(by[route]) : true;
  }

  // The seven cards for the side bar's rows (first present route each, absent rows left out) and the last "Now build on it"
  // card, which opens Talk (Product when Talk has no row) and says what building needs. `rows` is a list of routes or null.
  function setupCards(on, rows, assist) {
    var out = [];
    SETUP_CARDS.forEach(function (c) {
      var go = c.routes.filter(function (r) { return routeThere(r, rows, on); })[0];
      if (go) out.push({ go: go, title: c.title, text: c.text, last: false });
    });
    var a = assist && typeof assist === 'object' ? assist : {}, claude = a.source === 'claude', signin = !claude && a.step === 'signin';   // the answer's `step`: "signin", else (install, or none given) install
    var last = { go: routeThere('talk', rows, on) ? 'talk' : 'product', title: BUILD.title, text: claude ? BUILD.withClaude : signin ? BUILD.signInFirst : BUILD.withoutClaude, last: true };
    if (!claude && !signin) { last.after = BUILD.signIn; if (typeof a.install_line === 'string' && a.install_line) last.code = a.install_line; }
    out.push(last);
    return out;
  }

  // The cards now: the seven rows with `app_setup` on, else the old per-screen cards.
  function current() {
    return swOn('app_setup') ? setupCards(swOn, barRoutes(), S.assist) : cards(switchOn);
  }

  // The bar is a strip along the page's foot that takes its own space (look.css `#root.jt-on .screen` ends above it, by
  // the height this file measures into `--jt-h`); a note from the server is a line in the same strip.
  function barHtml(j) {
    var h = '<div class="jt-strip" style="position:fixed;left:0;right:0;bottom:0;z-index:6;box-sizing:border-box;padding:8px 16px;' +
      'background:var(--overlay);border-top:1px solid rgba(255,255,255,.08);font:400 12px/16px var(--font-text);color:var(--text2)">';
    (j.notes || []).forEach(function (n) {
      h += '<div class="jt-note" style="padding-bottom:6px"><b style="color:var(--text)">' + esc(n.line) + '</b> ' + esc(WORDS.fix) + esc(n.fix) + '</div>';
    });
    h += '<div class="jt-bar" style="display:flex;align-items:center;gap:10px">' +
      '<span class="pill" style="color:var(--accent);white-space:nowrap">' + esc(j.mark || WORDS.mark) + '</span>' +
      '<span class="jt-line" style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0">' + esc(WORDS.line) + '</span>' +
      '<span class="jt-open" role="button" tabindex="0" data-jt="open" style="margin-left:auto;color:var(--accent);cursor:pointer;white-space:nowrap">' +
      esc(WORDS.tour) + '</span></div></div>';
    return h;
  }

  function cardHtml(list, i) {
    var c = list[i];
    return '<div class="tourcard" role="dialog" aria-label="' + esc(c.title) + '">' +
      '<div class="th2">' + esc(String(i + 1) + WORDS.of + String(list.length)) +
      '<span class="skip" role="button" tabindex="0" data-jt="skip" style="cursor:pointer">' + esc(WORDS.skip) + '</span></div>' +
      '<b>' + esc(c.title) + '</b><span class="tx">' + esc(c.text) + '</span>' +
      (c.code ? '<code class="tcode">' + c.code.split(' ').map(function (w) { return '<span style="white-space:nowrap">' + esc(w) + '</span>'; }).join(' ') + '</code>' : '') + (c.after ? '<span class="tx">' + esc(c.after) + '</span>' : '') +
      '<div style="display:flex;gap:6px;justify-content:flex-end;margin-top:4px">' +
      (i > 0 ? '<span class="btn sm" role="button" tabindex="0" data-jt="back">' + esc(WORDS.back) + '</span>' : '') +
      '<span class="btn sm pri" role="button" tabindex="0" data-jt="' + (c.last ? 'done' : 'next') + '">' +
      esc(c.last ? WORDS.done : WORDS.next) + '</span></div></div>';
  }

  // What the host element shows now (the bar, and the open card), as HTML.
  function html() {
    if (!S.judge) return '';
    var h = barHtml(S.judge);
    if (S.open) {
      var list = current();
      h += '<div class="tour jt-card" style="position:fixed;left:12px;top:380px;width:210px;z-index:7">' + cardHtml(list, Math.min(S.at, list.length - 1)) + '</div>';
    }
    return h;
  }

  function host() {
    var el = document.getElementById('judge-tour');
    if (!el && document.createElement && document.body) {
      el = document.createElement('div'); el.id = 'judge-tour'; document.body.appendChild(el);
    }
    if (el && !S.wired && el.addEventListener) {
      S.wired = true;
      el.addEventListener('click', function (e) {
        var t = e.target && e.target.closest ? e.target.closest('[data-jt]') : null;
        if (t) act(t.getAttribute('data-jt'));
      });
      el.addEventListener('keydown', function (e) {
        var t = e.target && e.target.closest ? e.target.closest('[data-jt]') : null;
        if (t && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); act(t.getAttribute('data-jt')); }
      });
    }
    return el;
  }

  // The ring on the side bar's row for the card's screen (look.css `.tour .tt`, so the page's root is marked too).
  function ring() {
    if (!document.querySelector) return;
    var root = document.getElementById('root');
    var list = current(), c = S.open ? list[Math.min(S.at, list.length - 1)] : null;
    var row = c ? document.querySelector('.ni[data-go="#/' + c.go + '"]') : null;
    if (S.ringed && S.ringed !== row && S.ringed.classList) S.ringed.classList.remove('tt');
    if (row && row.classList) row.classList.add('tt');
    S.ringed = row;
    if (root && root.classList) root.classList.toggle('tour', !!S.open);
    place();
  }

  // The card sits in the side bar's column, in the empty space under the last row ("Invite a teammate"); in a window too
  // short for that it sits at the bottom left over the side bar's foot. Never over the main column.
  function place() {
    var card = document.querySelector('#judge-tour .jt-card'), strip = document.querySelector('#judge-tour .jt-strip');
    var root = document.getElementById('root');
    if (root && root.classList) root.classList.toggle('jt-on', !!S.judge);   // the screens end above the strip
    if (strip && root && root.style && root.style.setProperty && strip.offsetHeight) root.style.setProperty('--jt-h', strip.offsetHeight + 'px');
    if (!card || !card.getBoundingClientRect) return;
    var grow = document.querySelector('.sb .grow'), foot = strip && strip.offsetHeight ? strip.offsetHeight : 36;
    var low = (window.innerHeight || 900) - foot - 8, h = card.offsetHeight || 0;
    var top = grow && grow.getBoundingClientRect ? Math.round(grow.getBoundingClientRect().top) + 8 : 380;
    if (top + h > low) top = Math.max(8, low - h);   // too short: bottom left, above the strip
    card.style.left = '12px';
    card.style.top = top + 'px';
  }

  function show() {
    var el = host();
    if (el) el.innerHTML = html();
    ring();
  }

  function goTo(i) {
    var list = current();
    S.at = Math.max(0, Math.min(i, list.length - 1));
    if (window.App && window.App.go) window.App.go('#/' + list[S.at].go);
    show();
  }

  function seen() {
    if (S.judge && !S.judge.tour_seen && window.App && window.App.post) {
      S.judge.tour_seen = true;
      window.App.post('/api/judge/tour-seen', {}).catch(function () { /* shown once more next time: no harm */ });
    }
  }

  function open() {
    S.open = true;
    if (!S.timer && typeof setInterval === 'function' && typeof clearInterval === 'function') S.timer = setInterval(ring, RING_MS);   // the side bar is drawn again often
    goTo(0);
  }

  function close() {
    S.open = false;
    if (S.timer && typeof clearInterval === 'function') clearInterval(S.timer);
    S.timer = null;
    seen();
    show();
  }

  function act(what) {
    if (what === 'open') open();
    else if (what === 'skip') close();
    else if (what === 'next') goTo(S.at + 1);
    else if (what === 'back') goTo(S.at - 1);
    else if (what === 'done') {
      var list = current(), last = list[list.length - 1];
      close();
      if (window.App && window.App.go) window.App.go('#/' + last.go);
    }
  }

  function begin() {
    if (!window.App || !window.App.get) return;
    window.App.get('/api/judge').then(function (j) {
      if (!j || j.judge !== true) return;   // any other copy: nothing at all
      S.judge = { mark: typeof j.mark === 'string' ? j.mark : WORDS.mark, tour_seen: j.tour_seen === true,
        notes: Array.isArray(j.notes) ? j.notes.filter(function (n) { return n && typeof n.line === 'string' && typeof n.fix === 'string'; }) : [] };
      // with `app_setup` on, the last card says whether this laptop has Claude Code (what Talk answers with)
      return window.App.get('/api/switches').then(function (sw) { S.sw = sw && typeof sw === 'object' ? sw : null; }, function () { /* the page's own switches */ })
        .then(function () { return swOn('app_setup') ? window.App.get('/api/assistant').then(function (a) { S.assist = a && typeof a === 'object' ? a : null; }, function () { S.assist = null; }) : null; })
        .then(function () { if (!S.judge.tour_seen) open(); else show(); });
    }).catch(function () { /* switched off (404) or not reached: nothing at all */ });
  }

  window.JudgeTour = { cards: cards, setupCards: setupCards, current: current, html: html, act: act, begin: begin, state: function () { return { open: S.open, at: S.at, judge: S.judge }; }, WORDS: WORDS };
  if (document.readyState === 'loading' && document.addEventListener) document.addEventListener('DOMContentLoaded', begin);   // after app.js's own start, so App is there
  else setTimeout(begin, 0);
})();
