// The chat's turns (switch `talk`): App.talkChat(el, conversation, feed, onReply, ctx) draws one conversation of
// GET /api/talk/chat (feed[conversation].messages, oldest first) into el, then, in Team, the choice log line.
// The look is Claude's chat: the person's own message is a bubble on the right; another person's is a bubble on the left
// with their name above in small grey; All-Nighter's replies are plain text with no bubble and no mark. There is no button and
// no text box in the list: the one place to type is the dock's box at the bottom, and a choice is answered there in words (the
// server puts the answer words in the message text). The sentences of one answer (ids ending :s0, :s1) read as one paragraph,
// and their "What this rests on" rows merge into one fold under it.
// A message may carry `link: {label, href}` (or `{label, href: "", report: <id>}`, which opens that report in the chat), drawn
// as one plain inline link after its text; an old "open" or "report" button is drawn the same way, at most one link a message.
// A message of kind "acts" (what All-Nighter did in the turn) is one grey summary line with a chevron, folded; opened, it is a
// box of rows, one per act (its `line` with each of `names` brighter); a row opens in place to its detail, "Brief: ...",
// and the quiet links "Reassign" (puts the act's reassign words in the Talk box and focuses it), "Stop" and the act's open
// links. Which lines and rows are open is kept per id while the page lives.
// A message of kind "news" (a run of the news lines in You) is drawn the same way: one summary line, folded, opening into its
// `lines`, each an ordinary message. A message with a `change` key carries the New change block (App.changeBlock, screen-new.js)
// under it: one block with its own confirm, attached after the list is drawn.
// A line with `goto` (a turn answered in the other conversation) is one quiet line that switches to it.
// A report link (a part report's news line in You, id news:report:<id>) reads GET /api/reports/<id> and shows the full report
// under its text until it is closed. Every word is the feed's, but the few fixed words below; every text is escaped. The dock
// calls this again with each new feed on the same element; the listeners are put on the element once. A classic script that
// registers with window.App.
(function () {
  'use strict';

  var esc = App.util.esc;

  var RESTS_ON = 'What this rests on';
  var READING = 'Reading the plan…';
  var CHOICE_LOG = 'See the choice log';
    var BRIEF = 'Brief: ';
  var REASSIGN = 'Reassign';   // stand-in words (picks page)
  var STOP = 'Stop';   // stand-in words (picks page)
  var CHEVRON = {   // the V1 drawing's own chevrons: right (folded), down (open)
    right: '<svg class="tc-chev" width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><path d="M3.8 2.2L6.6 5 3.8 7.8"/></svg>',
    down: '<svg class="tc-chev" width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><path d="M2.2 3.8L5 6.6 7.8 3.8"/></svg>'
  };

  var OPEN = {};   // which summary lines and act rows are open, by id: kept while the page lives, across redraws and conversations
  var REPORT_ID = 'news:report:';
  var WRITE_CHANGE = 'Write a change yourself';   // stand-in words (picks page)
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

  function named(line, names) {   // the line as text, with each of its names (found by plain substring) in a brighter element
    var out = '', rest = String(line || ''), list = (names || []).filter(function (n) { return typeof n === 'string' && n; });
    while (rest) {
      var at = -1, len = 0;
      list.forEach(function (n) {
        var i = rest.indexOf(n);
        if (i >= 0 && (at < 0 || i < at || (i === at && n.length > len))) { at = i; len = n.length; }
      });
      if (at < 0) { out += nb(rest); break; }
      out += nb(rest.slice(0, at)) + '<b class="tc-name">' + nb(rest.slice(at, at + len)) + '</b>';
      rest = rest.slice(at + len);
    }
    return out;
  }

  function bubble(m, cls) {   // a message that quotes a report passage shows the passage above the words
    var q = m.quote && m.quote.text ? '<div class="tc-q">' + nb(m.quote.text) + '</div>' : '';
    return '<div class="tc-b' + (cls ? ' ' + cls : '') + '">' + q + nb(m.text) + '</div>';
  }
  function byName(name) {   // another person's name, in their own colour (App.personColour, people.js); the name is always written out
    var swatch = App.personSwatch ? App.personSwatch(name) : '';
    return '<span class="tc-by"' + (swatch ? ' style="color:' + esc(swatch) + '"' : '') + '>' + nb(name) + '</span>';
  }
  var CARD_ICON = '<svg class="tc-card-i" width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"><path d="M4 1.8h5.6L12.5 4.7v9.5H4z"/><path d="M9.4 1.8v3h3M6 8h4.5M6 10.5h4.5"/></svg>';
  function card(c) {   // a report that came back: icon, title, "follow-up · 11:52", Open (to its place on the shelf)
    var href = safeHref(c.href);
    return '<a class="tc-card" href="' + esc(href) + '">' + CARD_ICON + '<span class="tc-card-t"><b>' + nb(c.title) + '</b><span>' + nb(c.meta) +
      '</span></span><span class="tc-card-o">' + nb(c.open || 'Open') + '</span></a>';
  }
  function say(m, link) {   // the agent's own words: plain text, no bubble; its one link, if any, follows the words
    var wait = m.status === 'waiting', text = wait && !m.text ? READING : m.text;
    return '<div class="tc-say' + (wait ? ' tc-wait' : '') + (m.status === 'failed' ? ' tc-failed' : '') + '">' + nb(text) + (link ? ' ' + link : '') + '</div>';
  }

  function restsOn(rests) {
    var seen = {};
    var rows = (rests || []).filter(function (r) {   // the same line, said by two sentences, shows once
      var k = r.label + '\n' + (r.href || '');
      if (seen[k]) return false;
      seen[k] = true;
      return true;
    }).map(function (r) {
      var href = safeHref(r.href);
      return '<li>' + (href ? '<a class="tc-lk" href="' + esc(href) + '">' + nb(r.label) + '</a>' : nb(r.label)) + '</li>';
    }).join('');
    return rows ? '<details class="tc-rests"><summary>' + RESTS_ON + '</summary><ul>' + rows + '</ul></details>' : '';
  }

  function reportId(m) {   // the report a message opens: its link's, or (an old button) the id of a part report's news line
    if (m.link && typeof m.link.report === 'string' && m.link.report) return m.link.report;
    var old = (m.buttons || []).some(function (b) { return b.kind === 'report'; });
    return old && String(m.id).indexOf(REPORT_ID) === 0 ? String(m.id).slice(REPORT_ID.length) : '';
  }
  function linkOf(m) {   // the one plain link of a message, drawn inline after its text ('' when it has none)
    var l = m.link, rid = reportId(m);
    if (l && typeof l.label === 'string' && l.label) {
      if (rid) return '<a class="tc-lk" href="#" data-tc-report="' + esc(rid) + '">' + nb(l.label) + '</a>';
      var href = safeHref(l.href);
      if (href) return '<a class="tc-lk" href="' + esc(href) + '">' + nb(l.label) + '</a>';
    }
    var found = '';
    (m.buttons || []).some(function (b) {
      if (b.kind === 'report' && rid) { found = '<a class="tc-lk" href="#" data-tc-report="' + esc(rid) + '">' + nb(b.label) + '</a>'; return true; }
      if (b.kind === 'open' && /^#\//.test(String(b.href || '')) && safeHref(b.href)) { found = '<a class="tc-lk" href="' + esc(safeHref(b.href)) + '">' + nb(b.label) + '</a>'; return true; }
      return false;
    });
    return found;
  }

  function reportBox(S, m) {   // the full report of a message's report link, once opened: its words as plain text, then where the work is
    var id = reportId(m), r = id ? S.reports[id] : null;
    if (!r) return '';
    if (r.state === 'loading') return '<span class="tc-note">' + nb(LOADING_REPORT) + '</span>';
    if (r.state === 'failed') return '<span class="tc-err">' + nb(REPORT_FAILED) + '</span>';
    var d = r.data || {};
    return '<div class="tc-report"><pre class="tc-rtext">' + esc(d.text || '') + '</pre><span class="tc-note">' +
      nb(BRANCH_LABEL + ': ' + (d.branch || '') + '. ' + COMMIT_LABEL + ': ' + (d.commit || '') + '. ' + TESTS_LABEL + ': ' + (d.tests || NO_TESTS)) +
      '</span><div class="tc-links"><a class="tc-link" href="#" data-tc-rclose="' + esc(id) + '">' + nb(CLOSE_REPORT) + '</a></div></div>';
  }

  function refreshFeed(S) {   // a confirmed answer: the feed is read at once, so the answered item leaves without waiting for the next poll
    return App.get('/api/talk/chat').then(function (f) {
      if (!(f && f.team && f.you)) return;
      var ui = App.talkDock && App.talkDock.state ? App.talkDock.state() : null;
      if (ui) { ui.feed = f; ui.rev = (ui.rev || 0) + 1; App.redraw(); } else { S.feed = f; draw(S); }
    }, function () { /* the next poll shows it */ });
  }

  // a design round's versions in Talk are pictures: no Pick button, no mix box (a pick is typed) and no Pin a note link (pins are made on the Design screen)
  function plainCompare(c) {
    var out = {};
    Object.keys(c).forEach(function (k) { out[k] = c[k]; });
    out.can_pick = false;
    out.items = (c.items || []).map(function (it) { var o = {}; Object.keys(it).forEach(function (k) { o[k] = it[k]; }); o.picture = ''; return o; });
    return out;
  }

  // one message that is not a group and not a sentence of an answer
  function message(S, m) {
    var mine = m.from === 'me' || m.from === 'person';
    var cmp = m.compare && App.compare && App.switchOn('pins_options') ? (App.compare.attach(S.el), App.compare.html(plainCompare(m.compare), { compact: true })) : '';   // a design round's versions side by side
    var lk = m.card ? '' : linkOf(m);   // a card is its own link: a message has at most one
    var text = mine ? bubble(m, m.status === 'failed' ? 'tc-failed' : '') : say(m, lk);
    var body = (m.to ? '<span class="tc-to">' + nb(m.to) + '</span>' : '') + text + (mine && lk ? lk : '') + cmp +
      (m.note ? '<span class="tc-note">' + nb(m.note) + '</span>' : '') + restsOn(m.rests_on) +
      (m.change && S.liveChange === m.id ? changeHost(S, m.change) : '') + reportBox(S, m);
    if (mine) {
      return '<div class="tc-row tc-' + (m.from === 'me' ? 'me' : 'other') + '"><div class="tc-col">' +
        (m.from === 'person' && m.by ? byName(m.by) : '') + body + '</div></div>';
    }
    return '<div class="tc-row tc-agent"' + (cmp ? ' data-tc-cmp="1"' : '') + '><div class="tc-col">' + body + (m.card ? card(m.card) : '') + '</div></div>';
  }

  // the sentences of one answer: one paragraph, their notes under it, their "What this rests on" rows merged into one fold
  function sentenceOf(m) {
    return m.from === 'agent' && m.status === 'ready' && !m.kind && !m.link && !(m.buttons && m.buttons.length) && !m.edit && !m.goto && /:s\d+$/.test(String(m.id));
  }
  function answer(run) {
    var rests = [], notes = '';
    run.forEach(function (m) {
      rests = rests.concat(m.rests_on || []);
      if (m.note) notes += '<span class="tc-note">' + nb(m.note) + '</span>';
    });
    var text = run.map(function (m) { return nb(m.text); }).join(' ');
    return '<div class="tc-row tc-agent"><div class="tc-col">' + (run[0].to ? '<span class="tc-to">' + nb(run[0].to) + '</span>' : '') +
      '<div class="tc-say">' + text + '</div>' + notes + restsOn(rests) + '</div></div>';
  }

  // what All-Nighter did in a turn: the grey summary line, and, opened, the box of rows
  function actRow(S, a) {
    var act = a.act || {}, on = !!OPEN['row:' + a.id];
    var h = '<button type="button" class="tc-step' + (on ? ' tc-on' : '') + '" aria-expanded="' + (on ? 'true' : 'false') + '" data-tc-row="' + esc(a.id) + '">' +
      '<span>' + named(act.line || a.text, act.names) + '</span>' + (on ? CHEVRON.down : CHEVRON.right) + '</button>';
    if (!on) return h;
    var d = '';
    if (act.detail) d += '<span>' + nb(act.detail) + '</span>';
    if (act.brief) d += '<span class="tc-brief">' + nb(BRIEF + act.brief) + '</span>';
    if (!act.detail && !act.brief && a.note) d += '<span>' + nb(a.note) + '</span>';
    var links = '';
    if (act.reassign) links += '<a class="tc-link" href="#" data-tc-reassign="' + esc(a.id) + '">' + REASSIGN + '</a>';
    if (act.stop) links += '<a class="tc-link" href="#" data-tc-stop="' + esc(a.id) + '">' + STOP + '</a>';
    (a.buttons || []).forEach(function (b) {
      if (b.kind === 'open' && safeHref(b.href)) links += '<a class="tc-link" href="' + esc(safeHref(b.href)) + '">' + nb(b.label) + '</a>';
    });
    if (links) d += '<div class="tc-links">' + links + '</div>';
    return h + '<div class="tc-detail">' + d + '</div>';
  }
  function acts(S, m) {
    var on = !!OPEN['line:' + m.id];
    var h = '<div class="tc-row tc-agent"><div class="tc-col"><button type="button" class="tc-sum" aria-expanded="' + (on ? 'true' : 'false') +
      '" data-tc-line="' + esc(m.id) + '"><span>' + nb(m.summary || m.text) + '</span>' + (on ? CHEVRON.down : CHEVRON.right) + '</button>';
    if (on) h += '<div class="tc-steps">' + (m.acts || []).map(function (a) { return actRow(S, a); }).join('') + '</div>';
    return h + '</div></div>';
  }

  // the news lines of You, folded: one quiet summary line like the acts' (same OPEN map), opened into the lines, each drawn as
  // an ordinary message so its buttons work
  function news(S, m) {
    var on = !!OPEN['line:' + m.id];
    var h = '<div class="tc-row tc-agent"><div class="tc-col"><button type="button" class="tc-sum" aria-expanded="' + (on ? 'true' : 'false') +
      '" data-tc-line="' + esc(m.id) + '"><span>' + nb(m.summary || m.text) + '</span>' + (on ? CHEVRON.down : CHEVRON.right) + '</button></div></div>';
    if (on) h += (m.lines || []).map(function (l) { return message(S, l); }).join('');
    return h;
  }

  // a turn answered in the other conversation: one quiet line that goes there
  function goto(m) {
    var to = m.goto === 'you' ? 'you' : 'team';
    return '<div class="tc-row tc-agent"><div class="tc-col"><a class="tc-goto" href="#" data-td="tabnow" data-tab="' + to + '">' + nb(m.text) + '</a></div></div>';
  }

  function decided(d) {
    if (!d || !(d.count > 0) || !d.line) return '';
    var href = App.switchOn('decided') && typeof d.link === 'string' && d.link.indexOf('#/') === 0 ? safeHref(d.link) : '';   // Product draws the choices only while `decided` is on; off, the line has no link
    return '<div class="tc-decided">' + nb(d.line) + (href ? ' <a class="tc-lk" href="' + esc(href) + '">' + CHOICE_LOG + '</a>' : '') + '</div>';
  }

  // A change block (App.changeBlock, screen-new.js) sits in an element made here and is attached after the list is drawn:
  // under the person's newest drafted message (its `change` is the block's key) and, on #/talk/change[/<key>], after the last message.
  function changeHost(S, key) {
    S.hosts.push(key);
    return '<div class="tc-change" id="tc-change-' + esc(S.conversation) + '-' + (S.hosts.length - 1) + '"></div>';
  }
  function newestChange(msgs) {   // the id of the last message that carries a change key
    for (var i = msgs.length - 1; i >= 0; i--) if (typeof msgs[i].change === 'string' && msgs[i].change) return msgs[i].id;
    return null;
  }
  function openedKey(S) {   // the key of a block opened by hand: #/talk/change/<key>, '' for an empty one; null when none is open
    var p = S.ctx && S.ctx.route === 'talk' && S.ctx.params;
    return p && p[0] === 'change' ? p.slice(1).join('/') : null;
  }
  function attachChanges(S) {
    if (!App.changeBlock || !S.ctx) return;
    S.hosts.forEach(function (key, n) {
      var host = S.el.querySelector ? S.el.querySelector('#tc-change-' + S.conversation + '-' + n) : null;
      if (host) App.changeBlock.attach(host, key, S.ctx);
    });
  }

  function messagesOf(S) {
    var conv = S.feed && S.feed[S.conversation];
    return (conv && conv.messages) || [];
  }

  function draw(S) {
    var el = S.el, msgs = messagesOf(S), html = '', i = 0;
    S.hosts = []; S.liveChange = newestChange(msgs);
    while (i < msgs.length) {
      var m = msgs[i];
      if (m.kind === 'acts') { html += acts(S, m); i++; }
      else if (m.kind === 'news') { html += news(S, m); i++; }
      else if (m.goto) { html += goto(m); i++; }
      else if (sentenceOf(m)) {
        var run = [m], prefix = String(m.id).replace(/:s\d+$/, '');
        while (i + run.length < msgs.length && sentenceOf(msgs[i + run.length]) && String(msgs[i + run.length].id).replace(/:s\d+$/, '') === prefix) run.push(msgs[i + run.length]);
        html += answer(run);
        i += run.length;
      } else { html += message(S, m); i++; }
    }
    var opened = openedKey(S);
    if (opened !== null && !(opened && opened === (msgs.filter(function (x) { return x.id === S.liveChange; })[0] || {}).change)) {
      html += '<div class="tc-row tc-agent"><div class="tc-col">' + changeHost(S, opened) + '</div></div>';   // a block opened by hand, after the last message
    }
    if (!msgs.length && opened === null) html += '<div class="tc-row tc-agent"><div class="tc-col"><a class="tc-lk" href="#/talk/change">' + WRITE_CHANGE + '</a></div></div>';
    var near = !(el.scrollHeight > 0) || el.scrollHeight - el.scrollTop - el.clientHeight < 40;
    var act = typeof document !== 'undefined' ? document.activeElement : null, top = el.scrollTop;
    var all = '<div class="tc" data-tc-conv="' + esc(S.conversation) + '">' + html +
      (S.conversation === 'team' ? decided(S.feed && S.feed.decided) : '') + '</div>';
    // a change block's element is lifted out before the write and put back by attachChanges, so the write does not take the
    // block's field with it: the field the person is in is found again afterwards, with its caret, and the list is not scrolled
    var cbs = el.querySelectorAll ? Array.prototype.slice.call(el.querySelectorAll('.cb')) : [], inCb = null, cbField = null, c0, c1;
    cbs.forEach(function (c) {
      if (act && c.contains && c.contains(act) && act.getAttribute && act.getAttribute('data-f') != null) {
        inCb = c; cbField = act.getAttribute('data-f'); c0 = act.selectionStart; c1 = act.selectionEnd;
      }
      if (c.parentNode && c.parentNode.removeChild) c.parentNode.removeChild(c);
    });
    if (App.compare && App.compare.keepPics) App.compare.keepPics(el, function () { el.innerHTML = all; }); else el.innerHTML = all;   // the versions' pictures already drawn stay, so a redraw never blanks them
    attachChanges(S);
    if (inCb && inCb.querySelector) {
      var field = inCb.querySelector('[data-f="' + String(cbField).replace(/["\\]/g, '') + '"]');
      if (field) {
        try { field.focus({ preventScroll: true }); } catch (x) { field.focus(); }
        try { field.setSelectionRange(c0, c1); } catch (x) { /* not a text field */ }
        el.scrollTop = top;
        return;
      }
    }
    if (near && el.scrollHeight > 0) el.scrollTop = el.scrollHeight;
  }

  function findMessage(S, id) {   // a message of the conversation, or an act inside one of its groups
    var ms = messagesOf(S);
    for (var i = 0; i < ms.length; i++) {
      if (ms[i].id === id) return ms[i];
      if (ms[i].kind === 'acts') for (var j = 0; j < (ms[i].acts || []).length; j++) if (ms[i].acts[j].id === id) return ms[i].acts[j];
      if (ms[i].kind === 'news') for (var k = 0; k < (ms[i].lines || []).length; k++) if (ms[i].lines[k].id === id) return ms[i].lines[k];
    }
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

  function reassign(S, id) {   // the act's words go into the Talk box, which gets the focus with the caret at the end
    var m = findMessage(S, id), words = m && m.act && m.act.reassign;
    var box = words && typeof document !== 'undefined' && document.getElementById ? document.getElementById('td-in') : null;
    if (!box) return;
    box.value = words;
    try { box.dispatchEvent(new Event('input', { bubbles: true })); } catch (x) { /* the dock reads the box when it is asked */ }
    try { box.focus(); } catch (x) { /* not a field */ }
    try { box.setSelectionRange(words.length, words.length); } catch (x) { /* not a text field */ }
  }

  // "Stop" on a running research run: the run is asked to stop (POST /api/research/crew/stop) and the feed is read again
  function stopRun(S, id) {
    if (!findMessage(S, id)) return;
    var done = function () { return refreshFeed(S); };
    App.post('/api/research/crew/stop', {}).then(done, done);
  }

  function talkChat(el, conversation, feed, onReply, ctx) {   // onReply is no longer used: a reply is typed in the composer
    var S = el.__talkChat;
    if (!S) {
      S = el.__talkChat = { el: el, reports: {} };
      el.addEventListener('click', function (e) {
        var c = e.target && e.target.closest ? function (sel) { return e.target.closest(sel); } : function () { return null; };
        var stop = function () { if (e.preventDefault) e.preventDefault(); };
        var l = c('[data-tc-line]');
        if (l) { var lid = 'line:' + l.getAttribute('data-tc-line'); OPEN[lid] = !OPEN[lid]; draw(S); return; }
        var r = c('[data-tc-row]');
        if (r) { var rid = 'row:' + r.getAttribute('data-tc-row'); OPEN[rid] = !OPEN[rid]; draw(S); return; }
        var st = c('[data-tc-stop]');
        if (st) { stop(); stopRun(S, st.getAttribute('data-tc-stop')); return; }
        var g = c('[data-tc-reassign]');
        if (g) { stop(); reassign(S, g.getAttribute('data-tc-reassign')); return; }
        var rp = c('[data-tc-report]');
        if (rp) { stop(); openReport(S, rp.getAttribute('data-tc-report')); return; }
        var rc = c('[data-tc-rclose]');
        if (rc) { stop(); delete S.reports[rc.getAttribute('data-tc-rclose')]; draw(S); return; }
      });
    }
    S.conversation = conversation;
    S.feed = feed || {};
    S.ctx = ctx || null;
    draw(S);
  }

  // A change block redraws itself when its own answers arrive (App.redraw): the list is not drawn again then, so the dock and the
  // Talk screen call this on every draw to hand the blocks the frame's context again.
  talkChat.changes = function (el, ctx) {
    var S = el && el.__talkChat;
    if (!S || !S.hosts || !S.hosts.length) return;
    if (ctx) S.ctx = ctx;
    attachChanges(S);
  };
  App.talkChat = talkChat;
})();
