// The chat's turns (switch `talk`): App.talkChat(el, conversation, feed, onReply) draws one conversation of
// GET /api/talk/chat (feed[conversation].messages, oldest first) into el, then, in Team, the choice log line.
// An agent's message is a bubble on the left under a small "A" mark (shown once, beside the first agent message of the conversation); the
// person's own message and another person's are bubbles on the right (another person's with their name above).
// A reply button is a pill under its bubble: a tap calls onReply(messageId, buttonId, editedText), the pills go away and
// the tapped label shows at once as the person's own bubble; when the call fails (it rejects, or answers
// { error: "one plain line" }) the pills come back with that line. When it answers a whole feed ({ team, you }), that
// feed is drawn. An edit with a `placeholder` is a small box (two rows) with that placeholder and no label (an AI helper's
// question to the team: its answer box). The agent names no pick: no pill is marked. An "open" button is a link. A "report" button (a part report's
// news line in You, id news:report:<id>) reads GET /api/reports/<id> and shows the full report under its bubble until it is closed. Every word is the feed's, but
// the few fixed words below; every text is escaped. The dock calls this again with each new feed on the same element;
// the listeners are put on the element once. A classic script that registers with window.App.
(function () {
  'use strict';

  var esc = App.util.esc;

  var RESTS_ON = 'What this rests on';
  var READING = 'Reading the plan…';
  var CHOICE_LOG = 'See the choice log';
  var NOT_SENT = 'That did not go through. Try again.';
  var MARK = 'A';
  var REPORT_ID = 'news:report:';
  var CLOSE_REPORT = 'Close';   // stand-in words (picks page)
  var LOADING_REPORT = 'Reading the report…';   // stand-in words (picks page)
  var REPORT_FAILED = 'The report could not be opened. Try again.';   // stand-in words (picks page)
  var BRANCH_LABEL = 'Branch';   // stand-in words (picks page)
  var COMMIT_LABEL = 'Last commit';   // stand-in words (picks page)
  var TESTS_LABEL = 'Last test result';   // stand-in words (picks page)
  var NO_TESTS = 'none ran';   // stand-in words (picks page)

  function nb(text) {   // a helper's name does not break at its hyphen
    return esc(text).replace(/[A-Za-z0-9]+(?:-[A-Za-z0-9]+)+/g, '<span class="tc-nb">$&</span>');
  }
  function safeHref(h) { return /^(#|\/|https?:)/.test(String(h || '')) ? String(h) : ''; }

  function bubble(m, cls) {
    var text = m.status === 'waiting' && !m.text ? READING : m.text;
    return '<div class="tc-b ' + cls + (m.status === 'waiting' ? ' tc-wait' : '') + '">' + nb(text) + '</div>';
  }

  function restsOn(m) {
    var rows = (m.rests_on || []).map(function (r) {
      var href = safeHref(r.href);
      return '<li>' + (href ? '<a class="tc-lk" href="' + esc(href) + '">' + nb(r.label) + '</a>' : nb(r.label)) + '</li>';
    }).join('');
    return rows ? '<details class="tc-rests"><summary>' + RESTS_ON + '</summary><ul>' + rows + '</ul></details>' : '';
  }

  function pills(m) {
    return '<div class="tc-pills">' + (m.buttons || []).map(function (b) {
      if (b.kind === 'open') {
        var href = safeHref(b.href);
        return '<a class="tc-pill tc-open" href="' + esc(href) + '">' + nb(b.label) + '</a>';
      }
      if (b.kind === 'report') return '<button type="button" class="tc-pill" data-tc-report="' + esc(String(m.id).slice(REPORT_ID.length)) + '">' + nb(b.label) + '</button>';
      return '<button type="button" class="tc-pill" data-tc-reply="' + esc(b.id) + '" data-tc-msg="' + esc(m.id) + '">' + nb(b.label) + '</button>';
    }).join('') + '</div>';
  }

  function reportBox(S, m) {   // the full report of a part report's line, once opened: its words as plain text, then where the work is
    var r = String(m.id).indexOf(REPORT_ID) === 0 ? S.reports[String(m.id).slice(REPORT_ID.length)] : null;
    if (!r) return '';
    if (r.state === 'loading') return '<span class="tc-note">' + nb(LOADING_REPORT) + '</span>';
    if (r.state === 'failed') return '<span class="tc-err">' + nb(REPORT_FAILED) + '</span>';
    var d = r.data || {};
    return '<div class="tc-report"><pre class="tc-rtext">' + esc(d.text || '') + '</pre><span class="tc-note">' +
      nb(BRANCH_LABEL + ': ' + (d.branch || '') + '. ' + COMMIT_LABEL + ': ' + (d.commit || '') + '. ' + TESTS_LABEL + ': ' + (d.tests || NO_TESTS)) +
      '</span><div class="tc-pills"><button type="button" class="tc-pill tc-small" data-tc-rclose="' + esc(String(m.id).slice(REPORT_ID.length)) + '">' + nb(CLOSE_REPORT) + '</button></div></div>';
  }

  function editBox(S, conversation, m, n) {
    var e = m.edit, max = e.max || 2000;
    var v = S.edits[m.id] != null ? S.edits[m.id] : String(e.text || '');
    return '<label class="tc-edit">' + (e.label ? '<span class="tc-edit-l">' + esc(e.label) + '</span>' : '') +
      '<textarea class="tc-edit-t' + (e.placeholder ? ' tc-edit-s' : '') + '" rows="' + (e.placeholder ? 2 : 4) + '"' +
      (e.placeholder ? ' placeholder="' + esc(e.placeholder) + '"' : '') + ' maxlength="' + esc(max) + '" data-tc-edit="' + esc(m.id) + '">' + esc(v) + '</textarea>' +
      '<span class="tc-count" id="' + countId(conversation, n) + '">' + v.length + ' / ' + esc(max) + '</span></label>';
  }
  function countId(conversation, n) { return 'tc-count-' + conversation + '-' + n; }

  function message(S, conversation, m, n, firstOfRun) {
    var pend = S.pending[m.id];
    var live = !pend && m.status !== 'waiting' && m.buttons && m.buttons.length;
    // an edit with an `opener` keeps its box shut: the brief shows once, as the note, and one small button opens the box
    var shut = !!(m.edit && m.edit.opener && !S.editing[m.id]);
    var open = !!(m.edit && m.edit.opener && S.editing[m.id]);
    var cmp = m.compare && App.compare && App.switchOn('pins_options') ? (App.compare.attach(S.el), App.compare.html(m.compare, { compact: true })) : '';   // a design round's versions side by side
    var body = (m.to ? '<span class="tc-to">' + nb(m.to) + '</span>' : '') + bubble(m, m.status === 'failed' ? 'tc-failed' : '') + cmp +
      (m.note && !open ? '<span class="tc-note">' + nb(m.note) + '</span>' : '') + restsOn(m) +
      (live && shut ? '<div class="tc-pills"><button type="button" class="tc-pill tc-small" data-tc-open="' + esc(m.id) + '">' + nb(m.edit.opener) + '</button></div>' : '') +
      (live && m.edit && !shut ? editBox(S, conversation, m, n) : '') + (live && !shut ? pills(m) : '') +
      reportBox(S, m) + (S.errors[m.id] && !pend ? '<span class="tc-err">' + nb(S.errors[m.id]) + '</span>' : '');
    var out;
    if (m.from === 'me' || m.from === 'person') {
      out = '<div class="tc-row tc-' + (m.from === 'me' ? 'me' : 'other') + '"><div class="tc-col">' +
        (m.from === 'person' && m.by ? '<span class="tc-by">' + nb(m.by) + '</span>' : '') + body + '</div></div>';
    } else {
      out = '<div class="tc-row tc-agent"' + (cmp ? ' data-tc-cmp="1"' : '') + '><span class="tc-mark' + (firstOfRun ? '' : ' tc-gap') + '">' + (firstOfRun ? MARK : '') +
        '</span><div class="tc-col">' + body + '</div></div>';
    }
    if (pend) out += '<div class="tc-row tc-me"><div class="tc-col"><div class="tc-b">' + nb(pend.label) + '</div></div></div>';
    return out;
  }

  function decided(d) {
    if (!d || !(d.count > 0) || !d.line) return '';
    var href = App.switchOn('decided') && typeof d.link === 'string' && d.link.indexOf('#/') === 0 ? safeHref(d.link) : '';   // Product draws the choices only while `decided` is on; off, the line has no link
    return '<div class="tc-decided">' + nb(d.line) + (href ? ' <a class="tc-lk" href="' + esc(href) + '">' + CHOICE_LOG + '</a>' : '') + '</div>';
  }

  function draw(S) {
    var el = S.el, conv = S.feed && S.feed[S.conversation];
    var msgs = (conv && conv.messages) || [];
    var marked = false, html = '';
    msgs.forEach(function (m, n) {
      var first = m.from === 'agent' && !marked;   // the mark sits only beside the conversation's first agent message
      if (first) marked = true;
      html += message(S, S.conversation, m, n, first);
    });
    var near = !(el.scrollHeight > 0) || el.scrollHeight - el.scrollTop - el.clientHeight < 40;
    // a person typing in one of the chat's boxes keeps it: the same box is found again after the redraw, focused, with the
    // same caret or selection, and the chat is not scrolled away from it
    var act = typeof document !== 'undefined' ? document.activeElement : null;
    var typing = act && act.getAttribute ? act.getAttribute('data-tc-edit') : null, s0, s1, top = el.scrollTop;
    if (typing != null) { s0 = act.selectionStart; s1 = act.selectionEnd; }
    el.innerHTML = '<div class="tc" data-tc-conv="' + esc(S.conversation) + '">' + html +
      (S.conversation === 'team' ? decided(S.feed && S.feed.decided) : '') + '</div>';
    if (typing != null && el.querySelectorAll) {
      var boxes = el.querySelectorAll('[data-tc-edit]');
      for (var i = 0; i < boxes.length; i++) {
        if (boxes[i].getAttribute('data-tc-edit') !== typing) continue;
        try { boxes[i].focus({ preventScroll: true }); } catch (x) { boxes[i].focus(); }
        try { boxes[i].setSelectionRange(s0, s1); } catch (x) { /* not a text field */ }
        el.scrollTop = top;
        return;
      }
    }
    if (near && el.scrollHeight > 0) el.scrollTop = el.scrollHeight;
  }

  function findMessage(S, id) {
    var conv = S.feed && S.feed[S.conversation];
    var ms = (conv && conv.messages) || [];
    for (var i = 0; i < ms.length; i++) if (ms[i].id === id) return ms[i];
    return null;
  }

  function openReport(S, id) {
    var r = S.reports[id] = { state: 'loading', data: null };
    draw(S);
    App.get('/api/reports/' + encodeURIComponent(id)).then(function (d) {
      if (S.reports[id] !== r) return;
      if (d && typeof d === 'object' && d.ok !== false && typeof d.text === 'string') { r.state = 'ready'; r.data = d; } else r.state = 'failed';
      draw(S);
    }, function () { if (S.reports[id] === r) { r.state = 'failed'; draw(S); } });
  }

  function failureLine(x) {
    if (!x) return NOT_SENT;
    if (typeof x === 'string') return x;
    return String(x.error || x.message || x.line || NOT_SENT);
  }

  function tap(S, msgId, btnId) {
    var m = findMessage(S, msgId);
    if (!m || S.pending[msgId]) return;
    var b = (m.buttons || []).filter(function (x) { return x.id === btnId && x.kind !== 'open'; })[0];
    if (!b) return;
    var text = m.edit ? (S.edits[msgId] != null ? S.edits[msgId] : String(m.edit.text || '')) : undefined;
    var token = {};
    S.pending[msgId] = { label: b.label, token: token };
    delete S.errors[msgId];
    draw(S);
    function fail(x) {
      if (S.pending[msgId] && S.pending[msgId].token === token) delete S.pending[msgId];
      S.errors[msgId] = failureLine(x);
      draw(S);
    }
    var p;
    try { p = S.onReply(msgId, btnId, text); } catch (e) { fail(e); return; }
    Promise.resolve(p).then(function (res) {
      if (res && typeof res === 'object' && res.error) { fail(res); return; }
      if (res && typeof res === 'object' && (res.team || res.you)) {
        S.feed = Object.assign({}, S.feed, res);
        S.pending = {};
        S.editing = {};
      } else if (S.pending[msgId] && S.pending[msgId].token === token) S.pending[msgId].done = true;
      draw(S);
    }, fail);
  }

  function talkChat(el, conversation, feed, onReply) {
    var S = el.__talkChat;
    if (!S) {
      S = el.__talkChat = { el: el, pending: {}, edits: {}, errors: {}, editing: {}, reports: {} };
      el.addEventListener('click', function (e) {
        var o = e.target && e.target.closest && e.target.closest('[data-tc-open]');
        if (o) { S.editing[o.getAttribute('data-tc-open')] = true; draw(S); return; }
        var rp = e.target && e.target.closest && e.target.closest('[data-tc-report]');
        if (rp) { openReport(S, rp.getAttribute('data-tc-report')); return; }
        var rc = e.target && e.target.closest && e.target.closest('[data-tc-rclose]');
        if (rc) { delete S.reports[rc.getAttribute('data-tc-rclose')]; draw(S); return; }
        var t = e.target && e.target.closest && e.target.closest('[data-tc-reply]');
        if (t) tap(S, t.getAttribute('data-tc-msg'), t.getAttribute('data-tc-reply'));
      });
      el.addEventListener('input', function (e) {
        var t = e.target && e.target.closest && e.target.closest('[data-tc-edit]');
        if (!t) return;
        var m = findMessage(S, t.getAttribute('data-tc-edit'));
        var max = (m && m.edit && m.edit.max) || 2000;
        var v = String(t.value == null ? '' : t.value).slice(0, max);
        S.edits[m ? m.id : t.getAttribute('data-tc-edit')] = v;
        var n = 0, ms = (S.feed && S.feed[S.conversation] && S.feed[S.conversation].messages) || [];
        ms.forEach(function (x, i) { if (m && x.id === m.id) n = i; });
        var c = el.querySelector('#' + countId(S.conversation, n));
        if (c) c.textContent = v.length + ' / ' + max;
      });
    }
    // a tap that was answered is now in the new feed as a message of its own; one still going keeps its pills away
    if (S.conversation !== conversation) { S.pending = {}; S.errors = {}; S.edits = {}; S.editing = {}; }
    else Object.keys(S.pending).forEach(function (id) { if (S.pending[id].done) delete S.pending[id]; });
    S.conversation = conversation;
    S.feed = feed || {};
    S.onReply = onReply || function () { return Promise.reject(new Error(NOT_SENT)); };
    draw(S);
  }

  App.talkChat = talkChat;
})();
