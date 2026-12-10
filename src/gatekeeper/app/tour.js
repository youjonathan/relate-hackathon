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
    { go: 'product', title: 'Product', text: 'What the team is building right now, as the latest confirmed change says it.' },
    { go: 'graph', title: 'Graph', text: 'Every part, helper, file and change, and how one change reached each helper.' },
    { go: 'notes', title: 'Notes', text: 'The team’s notes, and the changes of plan that came out of them.' },
    { go: 'research', title: 'Research', text: 'What helpers read for the project, and how the event’s scoring lines stand.', only: 'research' },
    { go: 'helpers', title: 'AI helpers', text: 'Each coding helper, what it is working on, and whether it has heard the latest change.' },
    { go: 'demo', title: 'Demo', text: 'The steps of the demo, and whether each still works after the latest changes.' },
    { go: 'talk', title: 'Now build on it', text: 'Talk shows what the team still has to settle; to build on it, open the Clipboard folder in Claude Code and start.', only: 'talk', last: true }
  ];
  var RING_MS = 500;

  var S = { judge: null, open: false, at: 0, timer: null, ringed: null, wired: false };

  function esc(t) {
    return String(t == null ? '' : t).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  // The cards for this page's switches: 5 to 7, one per main screen, the last one always "Now build on it".
  function cards(switchOn) {
    var on = typeof switchOn === 'function' ? switchOn : function () { return false; };
    var out = CARDS.filter(function (c) { return !c.only || c.last || on(c.only); }).map(function (c) {
      return { go: c.go, title: c.title, text: c.text, last: !!c.last };
    });
    var last = out[out.length - 1];
    if (!on('talk')) last.go = 'product';   // with Talk off the last card opens Product
    return out;
  }

  function switchOn(name) { return !!(window.App && window.App.switchOn && window.App.switchOn(name)); }

  function barHtml(j) {
    var h = '<div class="jt-bar" style="position:fixed;left:50%;bottom:16px;transform:translateX(-50%);z-index:6;display:flex;' +
      'align-items:center;gap:10px;max-width:760px;padding:8px 12px;border-radius:12px;background:var(--overlay);' +
      'border:1px solid rgba(255,255,255,.08);box-shadow:0 8px 28px rgba(0,0,0,.5);font:400 12px/16px var(--font-text);color:var(--text2)">' +
      '<span class="pill" style="color:var(--accent);white-space:nowrap">' + esc(j.mark || WORDS.mark) + '</span>' +
      '<span class="jt-line">' + esc(WORDS.line) + '</span>' +
      '<span class="jt-open" role="button" tabindex="0" data-jt="open" style="margin-left:auto;color:var(--accent);cursor:pointer;white-space:nowrap">' +
      esc(WORDS.tour) + '</span></div>';
    (j.notes || []).forEach(function (n) {
      h += '<div class="jt-note" style="position:fixed;left:50%;bottom:64px;transform:translateX(-50%);z-index:6;max-width:760px;' +
        'padding:8px 12px;border-radius:12px;background:var(--overlay);border:1px solid var(--accent);font:400 12px/16px var(--font-text);color:var(--text2)">' +
        '<b style="color:var(--text)">' + esc(n.line) + '</b> ' + esc(WORDS.fix) + esc(n.fix) + '</div>';
    });
    return h;
  }

  function cardHtml(list, i) {
    var c = list[i];
    return '<div class="tourcard" role="dialog" aria-label="' + esc(c.title) + '">' +
      '<div class="th2">' + esc(String(i + 1) + WORDS.of + String(list.length)) +
      '<span class="skip" role="button" tabindex="0" data-jt="skip" style="cursor:pointer">' + esc(WORDS.skip) + '</span></div>' +
      '<b>' + esc(c.title) + '</b><span class="tx">' + esc(c.text) + '</span>' +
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
      var list = cards(switchOn);
      h += '<div class="tour jt-card" style="position:fixed;left:240px;top:72px;z-index:7">' + cardHtml(list, Math.min(S.at, list.length - 1)) + '</div>';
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
    var list = cards(switchOn), c = S.open ? list[Math.min(S.at, list.length - 1)] : null;
    var row = c ? document.querySelector('.ni[data-go="#/' + c.go + '"]') : null;
    if (S.ringed && S.ringed !== row && S.ringed.classList) S.ringed.classList.remove('tt');
    if (row && row.classList) row.classList.add('tt');
    S.ringed = row;
    if (root && root.classList) root.classList.toggle('tour', !!S.open);
    var card = document.querySelector('#judge-tour .jt-card');
    if (row && card && row.getBoundingClientRect) {
      var r = row.getBoundingClientRect();
      card.style.left = Math.round(r.right + 12) + 'px';
      card.style.top = Math.max(8, Math.round(r.top - 8)) + 'px';
    }
  }

  function show() {
    var el = host();
    if (el) el.innerHTML = html();
    ring();
  }

  function goTo(i) {
    var list = cards(switchOn);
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
      var list = cards(switchOn), last = list[list.length - 1];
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
      if (!S.judge.tour_seen) open(); else show();
    }).catch(function () { /* switched off (404) or not reached: nothing at all */ });
  }

  window.JudgeTour = { cards: cards, html: html, act: act, begin: begin, state: function () { return { open: S.open, at: S.at, judge: S.judge }; }, WORDS: WORDS };
  if (document.readyState === 'loading' && document.addEventListener) document.addEventListener('DOMContentLoaded', begin);   // after app.js's own start, so App is there
  else setTimeout(begin, 0);
})();
