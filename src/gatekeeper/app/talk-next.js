// "One thing at a time" (docs/talk.md), a block any screen can mount with App.talkNext(el): at the top of Talk the
// shared agent says what happened since the person last looked ("Since you last looked": at most four lines, or a few
// sentences when there are more, each line's demo check, "and N more" and "Seen"), the one call that is the team's with its options and the notes for and against each,
// the option it would pick and why, and how many more things wait. It reads GET /api/talk/next every 5 s while el is on
// the page and writes only POST /api/talk/next/dismiss ("Not now") and POST /api/talk/next/seen ("Seen"). It never picks: a person picks on the question's
// own page ("Open the question"). With no item it shows nothing at all. Every text from the server is set as text, never
// as markup. One block is mounted at a time: a screen that redraws its container calls App.talkNext again with the new
// element and the block carries on in it. A classic script that registers with window.App.
(function () {
  'use strict';

  var U = App.util;
  var esc = U.esc;

  var EVERY_MS = 5000;
  var WAITING = 'All-Nighter is reading the notes…';
  var NOT_NOW_FAILED = 'It could not be set aside. Try again.';
  var SEEN_FAILED = 'It could not be marked as seen. Try again.';
  var WRITING = 'All-Nighter is writing it up…';
  var ISO = /\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z/g;

  var S = null;           // { el, ans, busy, err, mine } while a block is mounted
  var listening = false;

  function enc(id) { return encodeURIComponent(id); }
  function onPage(el) { return !!el && el.isConnected !== false; }   // a plain test element has no isConnected: it is on the page
  function clock(text) {   // each UTC time in the words is shown as the person's own time of day, as the app does everywhere
    return String(text || '').replace(ISO, function (m) { return U.clockTime(m) || m; });
  }

  function noteHtml(n) {
    return '<span class="tn-note" role="link" tabindex="0" data-go="#/research/' + esc(enc(n.note)) + '">' + esc(n.title || n.note) + '</span>';
  }
  function notesHtml(label, list) {
    if (!list || !list.length) return '';
    return '<div class="tn-notes"><span class="tn-lab t3">' + esc(label) + '</span>' + list.map(noteHtml).join('') + '</div>';
  }
  function optionsHtml(q) {
    return '<div class="tn-opts">' + (q.options || []).map(function (o) {
      return '<div class="tn-opt"><div class="tn-ot">' + esc(o.title) + '</div>' + notesHtml('For', o.for) + notesHtml('Against', o.against) + '</div>';
    }).join('') + '</div>';
  }
  function suggestionHtml(s) {
    if (!s || s.state === 'none') return '';
    if (s.state === 'working') return '<div class="tn-wait t3">' + esc(WAITING) + '</div>';
    if (s.state === 'failed') return '<div class="tn-fail">' + esc(s.reason || '') + '</div>';
    if (s.state !== 'ready' || !s.option) return '';   // no option fits the notes: no pick is shown
    var n = 0;
    var words = (s.because || []).map(function (b) {
      var marks = (b.lines || []).map(function (line) { n++; return '<span class="tn-m" title="' + esc(line) + '">' + n + '</span>'; }).join('');
      return esc(b.text) + marks;
    }).join(' ');
    return '<div class="tn-pick">All-Nighter would pick “' + esc(s.option_title) + '”' + (words ? ', because ' + words : '') + '</div>';
  }
  function moreHtml(more) {
    if (!more) return '';
    return '<div class="tn-more t3">' + esc(more === 1 ? '1 more thing waits.' : more + ' more things wait.') + '</div>';
  }

  function checkHtml(c) { return c ? '<div class="tn-chk t3">' + esc(clock(c)) + '</div>' : ''; }
  function newsLinesHtml(lines) {
    return lines.map(function (l) {
      return '<div class="tn-nl"><div class="tn-nt">' + esc(clock(l.line)) + '</div>' + checkHtml(l.check) + '</div>';
    }).join('');
  }
  function newsSentencesHtml(sentences) {
    return sentences.map(function (s) {
      var marks = (s.lines || []).map(function (l, i) {
        return '<span class="tn-m" title="' + esc(clock(l.line + (l.check ? ' ' + l.check : ''))) + '">' + (i + 1) + '</span>';
      }).join('');
      var checks = (s.lines || []).map(function (l) { return checkHtml(l.check); }).join('');
      return '<div class="tn-nl"><div class="tn-nt">' + esc(clock(s.text)) + marks + '</div>' + checks + '</div>';
    }).join('');
  }
  function newsHtml(n) {
    if (!n || !n.lines || !n.lines.length) return '';
    var sum = n.summary, ready = sum && sum.state === 'ready' && sum.sentences && sum.sentences.length;
    var h = '<div class="tn-news"><div class="tn-lab t3">Since you last looked</div>';
    if (ready) h += newsSentencesHtml(sum.sentences);
    else {
      h += newsLinesHtml(n.lines);
      if (n.more) h += '<div class="tn-more t3">' + esc('and ' + n.more + ' more') + '</div>';
      if (sum && sum.state === 'working') h += '<div class="tn-wait t3">' + esc(WRITING) + '</div>';
      else if (sum && sum.state === 'failed') h += '<div class="tn-fail">' + esc(sum.reason || '') + '</div>';
    }
    h += '<div class="tn-acts"><span class="btn sm ghost' + (S.busy ? ' off' : '') + '" data-tn="seen">Seen</span></div>';
    if (S.seenErr) h += '<div class="tn-fail">' + esc(S.seenErr) + '</div>';
    return h + '</div>';
  }

  function html() {
    var a = S && S.ans;
    if (!a) return '';
    var news = newsHtml(a.news);
    if (!a.item && !news) return '';
    var h = '<div class="tn">' + news;
    if (!a.item || a.item.kind === 'ask') return news ? h + '</div>' : '';   // an ask is answered by the chat's own buttons, not here
    var it = a.item, q = it.question || null;
    if (a.happened) h += '<div class="tn-said t2">' + esc(clock(a.happened)) + '</div>';
    h += '<div class="tn-call">The team’s call: ' + esc(q ? q.title : it.title) + '</div>';
    if (!q && it.why) h += '<div class="tn-why t2">' + esc(it.why) + '</div>';
    if (q) h += optionsHtml(q);
    if (q) h += suggestionHtml(a.suggestion);
    h += '<div class="tn-acts"><span class="btn sm" data-go="' + esc(it.opens || '') + '">' + (q ? 'Open the question' : 'Open it') + '</span>' +
      '<span class="btn sm ghost' + (S.busy ? ' off' : '') + '" data-tn="dismiss" data-item="' + esc(it.id) + '">Not now</span></div>';
    if (S.err) h += '<div class="tn-fail">' + esc(S.err) + '</div>';
    return h + moreHtml(a.more) + '</div>';
  }

  function draw() {
    if (!S) return;
    var out = html();
    if (S.el._html !== out) { S.el._html = out; S.el.innerHTML = out; }
  }

  function load(mine) {
    return App.get('/api/talk/next').then(function (a) {
      if (S !== mine) return;
      mine.ans = a && typeof a === 'object' && a.ok !== false ? a : null;
      draw();
    }, function () { /* keep the last good answer */ });
  }
  function tick(mine) {
    setTimeout(function () {
      if (S !== mine) return;
      if (!onPage(mine.el)) { S = null; return; }
      load(mine).then(function () { tick(mine); });
    }, EVERY_MS);
  }

  function dismiss(id) {
    var mine = S;
    if (!S || S.busy || !id) return;
    S.busy = true; S.err = null;
    App.post('/api/talk/next/dismiss', { item: id }).then(function (r) {
      if (S !== mine) return;
      mine.busy = false;
      if (r.status === 200 && r.body && r.body.ok !== false) mine.ans = r.body;
      else if (r.status === 404) { load(mine); return; }   // it was answered already: show what is next
      else mine.err = (r.body && r.body.reason) || NOT_NOW_FAILED;
      draw();
    }, function () {
      if (S !== mine) return;
      mine.busy = false; mine.err = NOT_NOW_FAILED; draw();
    });
    draw();
  }
  function seen() {
    var mine = S;
    if (!S || S.busy) return;
    S.busy = true; S.seenErr = null;
    App.post('/api/talk/next/seen', {}).then(function (r) {
      if (S !== mine) return;
      mine.busy = false;
      if (r.status === 200 && r.body && r.body.ok !== false) mine.ans = r.body;
      else mine.seenErr = (r.body && r.body.reason) || SEEN_FAILED;
      draw();
    }, function () {
      if (S !== mine) return;
      mine.busy = false; mine.seenErr = SEEN_FAILED; draw();
    });
    draw();
  }
  function onClick(e) {
    var c = e && e.target && e.target.closest ? e.target.closest('[data-tn]') : null;
    if (!c || !S) return;
    if (c.getAttribute('data-tn') === 'dismiss') dismiss(c.getAttribute('data-item'));
    else if (c.getAttribute('data-tn') === 'seen') seen();
  }

  // Draws the block into el and keeps it fresh while el is on the page.
  function talkNext(el) {
    if (!el) return;
    if (!listening && typeof document !== 'undefined' && document.addEventListener) {
      listening = true;
      document.addEventListener('click', onClick);
    }
    if (S && S.el !== el) { S.el = el; draw(); return; }   // the screen redrew its container: carry on in the new element
    if (S) return;
    var mine = S = { el: el, ans: null, busy: false, err: null };
    load(mine).then(function () { tick(mine); });
  }

  App.talkNext = talkNext;
  App.talkNextState = function () { return S; };   // for tests
})();
