// The work list (#/work, switch work_list; docs/work-list.md): every part of the current plan, one row each, in one of
// five states (done, held, ready, waiting, given back), and the sign-ins below them. It reads GET /api/work again every
// few seconds and draws only what the answer holds: nothing is worked out here but the words. A given-back part shows
// its note's path and branch as text; the app does not know the repository's web address, so there is no link.
// Every text from the server is set through esc, never as markup. A classic script that registers with window.App.
(function () {
  'use strict';

  var U = App.util;
  var esc = U.esc;

  var EVERY_MS = 5000;   // the list is read again this often while the screen is shown
  var W = {
    heading: 'Work list',   // stand-in words (picks page)
    lead: 'Every part of the plan, and where it stands.',   // stand-in words (picks page)
    signinsHeading: 'Sign-ins',   // stand-in words (picks page)
    signinsLead: 'Each sign-in a helper can run under, with how much room it has left.',   // stand-in words (picks page)
    noParts: 'The plan has no parts yet.',   // stand-in words (picks page)
    noSignins: 'No sign-ins are recorded yet.',   // stand-in words (picks page)
    unreadable: 'The work list could not be read just now.',   // stand-in words (picks page)
    done: 'Done',   // stand-in words (picks page)
    held: 'Held',   // stand-in words (picks page)
    ready: 'Ready',   // stand-in words (picks page)
    waiting: 'Waiting',   // stand-in words (picks page)
    given_back: 'Given back',   // stand-in words (picks page)
    readyWhy: 'Nothing it needs is undone.',   // stand-in words (picks page)
    doneWhy: 'A run on this laptop merged it.',   // stand-in words (picks page)
    waitsFor: 'Waits for ',   // stand-in words (picks page)
    on: ' on ',   // stand-in words (picks page)
    since: 'since ',   // stand-in words (picks page)
    notStarted: 'Handed to ',   // stand-in words (picks page)
    notStartedTail: ', not started yet',   // stand-in words (picks page)
    note: 'Note ',   // stand-in words (picks page)
    onBranch: ' on branch ',   // stand-in words (picks page)
    givenBy: 'Given back by ',   // stand-in words (picks page)
    byProgram: 'the program',   // stand-in words (picks page)
    noSignin: 'no named sign-in',   // stand-in words (picks page)
    holds: 'holds ',   // stand-in words (picks page)
    part: 'part',   // stand-in words (picks page)
    parts: 'parts',   // stand-in words (picks page)
    leftOf: '% left',   // stand-in words (picks page)
    linesText: function (l) { return 'takes nothing new at ' + l.stop_new_at + '%, gives back at ' + l.give_back_at + '%'; },   // stand-in words (picks page)
    reading: { room: 'Has room', near: 'Near its limit', unknown: 'Room not known' },   // stand-in words (picks page)
    tool: { claude: 'Claude Code', codex: 'Codex', opencode: 'OpenCode' }   // stand-in words (picks page)
  };
  var DOT = { done: 'go', held: 'acc', ready: 'hollow go', waiting: 'warned', given_back: 'attn' };
  var READING_DOT = { room: 'go', near: 'attn', unknown: 'hollow' };

  var S = null;   // the shown screen's state; null when it is not shown

  function read(mounted) {
    return App.get('/api/work').then(function (a) {
      if (S !== mounted) return;
      mounted.ans = a; mounted.loaded = true; mounted.bad = false;
      App.redraw();
    }, function () {
      if (S === mounted && !mounted.loaded) { mounted.bad = true; App.redraw(); }   // later failures keep the last good answer
    });
  }
  function poll(mounted) {
    read(mounted).then(function () {
      if (S === mounted) setTimeout(function () { poll(mounted); }, EVERY_MS);
    });
  }

  // ---- drawing ----
  function toolName(t) { return Object.prototype.hasOwnProperty.call(W.tool, t) ? W.tool[t] : (t || ''); }
  function signinName(s) {   // "personal (Claude Code)"
    if (!s) return W.noSignin;
    var tool = toolName(s.tool);
    return (s.label ? s.label : '') + (s.label && tool ? ' (' + tool + ')' : tool);
  }
  function pill(state) {
    return '<span class="pill"><span class="dot ' + DOT[state] + '"></span>' + esc(W[state]) + '</span>';
  }
  function since(iso) { var t = U.clockTime(iso); return t ? ', ' + W.since + t : ''; }
  function detail(p) {
    var h = '';
    if (p.state === 'held' && p.held) {
      var x = p.held;
      if (x.claimed) h = esc(x.name || x.helper) + esc(W.on) + esc(x.laptop) + ' · ' + esc(signinName(x.signin)) + esc(since(x.since));
      else h = esc(W.notStarted) + esc(x.laptop) + ' · ' + esc(signinName(x.signin)) + esc(W.notStartedTail) + esc(since(x.since));
    } else if (p.state === 'waiting') {
      h = esc(W.waitsFor) + (p.waiting_for || []).map(function (n) { return '<span class="wk-need" data-need="' + esc(n.id) + '">' + esc(n.title) + '</span>'; }).join(', ');
    } else if (p.state === 'given_back' && p.given_back) {
      var g = p.given_back;
      h = esc(g.why || '') + (g.why ? ' ' : '') + esc(W.givenBy) + esc(g.helper || W.byProgram) + esc(since(g.at)) + '.' +
        (g.note ? '<div class="wk-note s12 t2">' + esc(W.note) + '<code class="wk-path">' + esc(g.note) + '</code>' +
          esc(W.onBranch) + '<code class="wk-branch">' + esc(g.branch || '') + '</code></div>' : '');
    } else if (p.state === 'done') h = esc(W.doneWhy);
    else h = esc(W.readyWhy);
    return h;
  }
  function row(p) {
    return '<li class="wk-row" data-part="' + esc(p.id) + '" data-state="' + esc(p.state) + '">' +
      '<div class="wk-title">' + esc(p.title) + '</div>' + pill(p.state) +
      '<div class="wk-why s12 t2">' + detail(p) + '</div></li>';
  }
  function signinRow(s) {
    var r = Object.prototype.hasOwnProperty.call(W.reading, s.reading) ? s.reading : 'unknown';
    var left = typeof s.left === 'number' ? ' · ' + s.left + W.leftOf : '';
    var n = (s.holds || []).length;
    return '<li class="wk-row wk-signin" data-signin="' + esc(s.id) + '">' +
      '<div class="wk-title">' + esc(s.copy) + ' · ' + esc(toolName(s.tool)) + ' · ' + esc(s.label) + '</div>' +
      '<span class="pill"><span class="dot ' + READING_DOT[r] + '"></span>' + esc(W.reading[r]) + esc(left) + '</span>' +
      (s.lines ? '<div class="wk-lines s12 t2">' + esc(W.linesText(s.lines)) + '</div>' : '') +
      (n ? '<div class="wk-why s12 t2">' + esc(W.holds + U.plural(n, W.part, W.parts)) + '</div>' : '') + '</li>';
  }
  function html() {
    if (!S.loaded) return S.bad ? '<div class="wk-wrap"><div class="wk-main"><div class="note">' + esc(W.unreadable) + '</div></div></div>' : '';
    var a = S.ans, parts = a.parts || [], sis = a.signins || [];
    var h = '<div class="wk-wrap"><div class="wk-main"><h1 class="wk-h1">' + esc(W.heading) + '</h1>' +
      '<div class="wk-lead t2">' + esc(W.lead) + '</div>';
    h += parts.length ? '<ul class="wk-list">' + parts.map(row).join('') + '</ul>' :
      '<div class="wk-empty note">' + esc(W.noParts) + '</div>';
    h += '<h2 class="wk-h2">' + esc(W.signinsHeading) + '</h2><div class="wk-lead t2">' + esc(W.signinsLead) + '</div>';
    h += sis.length ? '<ul class="wk-list wk-signins">' + sis.map(signinRow).join('') + '</ul>' :
      '<div class="wk-empty note">' + esc(W.noSignins) + '</div>';
    return h + '</div></div>';
  }

  var def = {
    built: true, nav: 'work',
    topbar: function () { return '<div class="crumb"><span>' + esc(W.heading) + '</span></div><span class="grow"></span>'; },
    mount: function (el) {
      S = { ans: null, loaded: false, bad: false };
      poll(S);
    },
    draw: function (el) {
      if (!S) return;
      U.setHtml(el, html());
    },
    unmount: function () { S = null; },
    state: function () { return S; }   // for tests
  };
  App.screen('work', def);
})();
