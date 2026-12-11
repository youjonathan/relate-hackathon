// The Talk dock (docs/talk.md, the switch `talk`): the chat as a panel down the right side of every screen, and, on
// #/talk, the same chat wide in the main area. Its head has two tabs, Team and You (an amber dot on a tab that has
// unread messages and is not open) and Hide (the panel folds into a small "Talk" opener at the top right; the choice is
// kept in localStorage). Which tab opens: Team, except You on the first open of the day (the local date is kept in
// localStorage) and when You has unread lines as the dock first draws on a screen; a tab the person picks by hand is
// kept for that screen and replaces only the Team default afterwards. Its body is App.talkChat(el, conversation, feed, onReply) (talk-chat.js),
// which draws the turns; until that script is loaded a plain list of each message's text stands in. Its foot is the
// box with its round send arrow, and under it the small grey line of who sees the open conversation: in Team the post
// carries everyone: true, in You it does not; when the feed says can_ask is false the feed's cannot_ask line takes the
// box's place. It reads GET /api/talk/chat when the frame first draws it and every 4 s while the switch is on, and
// writes POST /api/talk and POST /api/talk/chat/read. The frame (app.js) mounts it in one place, talkHost(), and puts
// `td-open` on body while the panel is docked and open, `td-closed-pill` while it is closed (the small Talk opener then sits in
// the top bar's right end, which keeps room for it), `td-wide` on #/talk. Every text from the server is set as text,
// never as markup. With the switch `pins` on, a screenshot pasted or dropped on the dock is uploaded and recorded
// (App.pins, pin-layer.js) and opens #/pins/<picture id>, where the person pins it. A classic script.
(function () {
  'use strict';

  var U = App.util;
  var esc = U.esc;

  var EVERY_MS = 4000;      // the feed is read again this often
  var ASK_MAX = 20000;      // the longest question the server takes
  var KEY = 'td-open';      // localStorage: '0' when the person hid the panel
  var TAB_KEY = 'td-tab-';  // localStorage: the tab the person picked by hand on a screen (this plus the screen's name)
  var DAY_KEY = 'td-day';   // localStorage: the local date of the last day the dock opened
  var HINT = 'Ask about the plan, or ask for a change';
  var HINT_RESEARCH = 'Ask the team, or ask for research…';   // the final mock's words, with the switch `research` on
  var HINT_PICKED = 'Reply, or pick more reports…';   // the final mock's words, while report chips are in the box
  var QUOTE_GONE = 'Remove the quote';   // stand-in words (picks page)
  var CHIP_GONE = 'Leave this report out';   // stand-in words (picks page)
  var SEND = '<svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M7 11.5V2.5M3 6.5l4-4 4 4"/></svg>';   // the V1 drawing's arrow
  var REASONS = {
    422: 'That cannot be asked. It must have words, and be at most ' + ASK_MAX + ' characters.',
    429: 'Three questions are being answered already. Wait a moment, then ask again.',
    503: 'Talk needs Claude Code on this laptop. Open Terminal, run claude once and sign in, then ask again.'
  };

  // stand-in words (picks page)
  var W = {
    noPicture: 'The picture could not be saved.',
    installHead: 'Talk needs Claude Code on this laptop, and it is not installed. Open Terminal and paste this line:',
    installTail: 'Then run claude once and sign in. You can still read the chat.',
    writeChange: 'Write a change yourself'   // stand-in words (picks page)
  };

  var ui = { open: null, tab: 'team', feed: null, rev: 0, text: '', busy: false, err: '', started: false,
    reading: {}, readDone: {}, step: null, line: '', seq: 0, newest: {}, scrolled: 0, route: '', at: null, seen: {}, cmpSeen: {}, quote: null, picked: [], titles: {}, focus: false, pin: false, saving: false };

  function store() { try { return typeof localStorage !== 'undefined' ? localStorage : null; } catch (e) { return null; } }
  function isOpen() {
    if (ui.open === null) { var s = store(), v = s ? s.getItem(KEY) : null; ui.open = v !== '0'; }
    return ui.open;
  }
  function setOpen(on) {
    ui.open = on;
    var s = store();
    if (s) { try { s.setItem(KEY, on ? '1' : '0'); } catch (e) { /* the choice just is not kept */ } }
  }
  function bodyClass(name, on) {
    var b = typeof document !== 'undefined' ? document.body : null;
    if (b && b.classList) { if (on) b.classList.add(name); else b.classList.remove(name); }
  }

  // ---- which tab opens ----
  function today() {
    var d = new Date(), p = function (n) { return (n < 10 ? '0' : '') + n; };
    return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate());
  }
  function settle(route) {   // once the first feed is in, and again whenever the screen changes
    if (!ui.feed) return;
    if (ui.at === route) { ui.pin = false; return; }
    var first = !ui.seen[route], s = store(), kept = null, firstOfDay = false;
    ui.seen[route] = true; ui.at = route;
    if (s) {
      try {
        kept = s.getItem(TAB_KEY + route);
        if (s.getItem(DAY_KEY) !== today()) { firstOfDay = true; s.setItem(DAY_KEY, today()); }
      } catch (e) { /* the day just is not kept */ }
    }
    var unread = first && ui.feed.you && ui.feed.you.unread > 0;
    ui.tab = firstOfDay || unread ? 'you' : (kept === 'you' ? 'you' : 'team');   // the You rules win; otherwise the screen's remembered tab replaces only the Team default
    if (ui.pin) { ui.tab = 'team'; ui.pin = false; }   // openWith asked for Team: that wins on this first draw
  }
  function pick(tab) {   // a tab picked by hand is kept for this screen
    ui.tab = tab;
    var s = store();
    if (s) { try { s.setItem(TAB_KEY + (ui.route || ui.at || ''), tab); } catch (e) { /* the choice just is not kept */ } }
  }

  // ---- which one answers (GET /api/assistant `source`, read once when the dock mounts and again when can_ask changes) ----
  var answer = { src: null, ask: undefined };   // src: what the server said, '' when the call failed; null until the first read
  var ANSWER_WORDS = {
    key: 'Answering: your Anthropic key',   // stand-in words (picks page)
    claude: 'Answering: your Claude Code'   // stand-in words (picks page)
  };
  var ANSWER_NONE = 'None connected. Settings shows how to connect.';   // stand-in words (picks page)
  var answerSeq = 0;   // the newest read started; an answer to an older one is dropped
  function readAnswer(ask) {   // `ask` (the feed's can_ask) is marked as read only once the read succeeded, so a failed one is tried again
    var mine = ++answerSeq;
    return App.get('/api/assistant').then(function (a) { return a && typeof a.source === 'string' ? { ok: true, src: a.source } : { ok: false, src: '' }; }, function () { return { ok: false, src: '' }; }).then(function (r) {
      if (mine !== answerSeq) return;
      if (r.ok) answer.ask = ask;
      if (r.src !== answer.src) { answer.src = r.src; App.redraw(); }
    });
  }
  function answerHtml() {   // nothing until the first read is in; under the feed's own cannot_ask line orKeyHtml draws its own
    if (answer.src === null || !ui.feed || ui.feed.can_ask === false) return '';
    return '<div class="td-who td-answer">' + esc(ANSWER_WORDS[answer.src] || ANSWER_NONE) + '</div>';
  }

  var OR_KEY = ['Or use an Anthropic key. ', 'See Settings', '.'];   // stand-in words (picks page)
  function orKeyHtml() {   // under the feed's own cannot_ask box: only once the read is in and neither a key nor Claude Code answers
    if (answer.src === null || answer.src === 'key' || answer.src === 'claude') return '';
    return '<div class="td-who td-answer td-orkey">' + esc(OR_KEY[0]) + '<a class="td-lk" href="#/settings">' + esc(OR_KEY[1]) + '</a>' + esc(OR_KEY[2]) + '</div>';
  }

  // ---- reading ----
  function fresh(f, began) {
    // an answer the server worked out before a read of a conversation finished may still count it as unread: keep it read
    ['team', 'you'].forEach(function (k) {
      if (f[k] && f[k].unread > 0 && (ui.reading[k] || (ui.readDone[k] || 0) > began)) f[k] = Object.assign({}, f[k], { unread: 0 });
    });
    return f;
  }
  function load() {
    if (!App.switchOn('talk')) { setTimeout(load, EVERY_MS); return Promise.resolve(); }
    var began = ++ui.seq;
    return App.get('/api/talk/chat').then(function (f) {
      if (f && typeof f === 'object' && f.team && f.you) {
        f = fresh(f, began);
        var was = JSON.stringify(ui.feed);
        if (was !== JSON.stringify(f)) { ui.feed = f; ui.rev++; App.redraw(); }
        if (f.can_ask !== answer.ask) readAnswer(f.can_ask);   // a change of can_ask (Claude Code connected) reads who answers again
      }
    }, function () { /* keep the last good answer */ }).then(readStep).then(function () { setTimeout(load, EVERY_MS); });
  }
  // With `app_setup` on and Talk unable to ask, the server's own step (`/api/assistant` `step`: "install" or "signin") decides
  // which words the box shows; the feed's line is kept for "signin" and for everything that is not Claude Code (no person).
  function readStep() {
    var f = ui.feed;
    if (!App.switchOn('app_setup') || !f || f.can_ask !== false) { if (ui.step) { ui.step = null; ui.line = ''; App.redraw(); } return null; }
    return App.get('/api/assistant').then(function (a) {
      var step = a && (a.step === 'install' && typeof a.install_line === 'string' && a.install_line || a.step === 'signin') ? a.step : null;
      var line = step === 'install' ? a.install_line : '';   // the answer's own line, shown as text
      if (step !== ui.step || line !== ui.line) { ui.step = step; ui.line = line; ui.rev++; App.redraw(); }
    }, function () { /* the feed's own line stays */ });
  }
  function start() { if (!ui.started) { ui.started = true; load(); } }

  function reload() {
    var began = ++ui.seq;
    return App.get('/api/talk/chat').then(function (f) {
      if (f && f.team && f.you) { ui.feed = fresh(f, began); ui.rev++; App.redraw(); }
    }, function () { /* the next poll will show it */ });
  }

  // A reply button (talk-chat.js calls this with the message, the button and any edited text): the server does what the
  // button stands for and answers the whole feed again, which the dock shows; a refusal rejects with its one plain line.
  function onReply(message, button, text) {
    var body = { message: message, button: button };
    if (text !== undefined && text !== null) body.text = text;
    return App.post('/api/talk/reply', body).then(function (r) {
      var f = r.body;
      if (r.status === 200 && f && f.team && f.you) {
        ui.feed = Object.assign({}, ui.feed || {}, f); ui.rev++; App.redraw();
        return ui.feed;
      }
      throw new Error((f && f.reason) || REASONS[r.status] || 'The server answered ' + r.status + '.');
    });
  }

  function markRead() {   // the shown conversation is read: tell the server once, and show it as read at once
    var c = ui.feed && ui.feed[ui.tab];
    if (!c || !(c.unread > 0) || ui.reading[ui.tab]) return;
    var tab = ui.tab;
    ui.reading[tab] = true;
    ui.feed = Object.assign({}, ui.feed); ui.feed[tab] = Object.assign({}, c, { unread: 0 });
    var done = function () { ui.reading[tab] = false; ui.readDone[tab] = ++ui.seq; };
    var body = { conversation: tab };
    if (tab === 'you') {   // the news lines it drew, those folded into a news group too: the server keeps and counts read only those
      body.news = [];
      (c.messages || []).forEach(function (m) {
        (m && m.kind === 'news' && Array.isArray(m.lines) ? m.lines : [m]).forEach(function (l) { if (l && typeof l.id === 'string' && l.id.indexOf('news:') === 0) body.news.push(l.id); });
      });
    }
    App.post('/api/talk/chat/read', body).then(done, done);
  }

  // ---- asking ----
  function ask() {
    var q = ui.text.trim();
    if (ui.busy || q === '') return;
    var body = { asked: q };
    if (ui.tab === 'team') body.everyone = true;
    if (ui.quote) body.quote = ui.quote;   // the passage quoted from a report: the server keeps it as a Quote of this turn
    if (ui.picked.length) body.picked = ui.picked.slice();
    ui.busy = true; ui.err = '';
    App.post('/api/talk', body).then(function (r) {
      ui.busy = false;
      if (r.status === 202 && r.body && r.body.id) { ui.text = ''; ui.err = ''; ui.quote = null; setPicked([]); reload(); }
      else ui.err = (r.body && r.body.reason) || REASONS[r.status] || 'The server answered ' + r.status + '.';
      App.redraw();
    }, function () { ui.busy = false; ui.err = 'The server could not be reached.'; App.redraw(); });
    App.redraw();
  }

  // ---- a picture pasted or dropped (the switch `pins`) ----
  function inDock(e) { return !!(e && e.target && e.target.closest && e.target.closest('.td-in-wrap')); }
  function picturesOn() { return App.switchOn('pins') && !!App.pins && typeof App.pins.imageFrom === 'function' && typeof App.pins.upload === 'function'; }
  function fail(why) { ui.saving = false; ui.err = why || W.noPicture; App.redraw(); }
  function takePicture(e) {
    if (!picturesOn() || !inDock(e)) return;
    var blob = App.pins.imageFrom(e);
    if (!blob) return;   // not a picture: the text goes into the box as it always did
    e.preventDefault();
    if (ui.saving) return;
    ui.saving = true; ui.err = '';
    App.pins.upload(blob).then(function (up) {
      return App.post('/api/pictures/record', { hash: up.hash, ext: up.ext, source: 'pasted' });
    }).then(function (r) {
      var id = r && r.body && r.body.picture;
      if (r && r.status === 200 && typeof id === 'string' && id) { ui.saving = false; App.go('#/pins/' + encodeURIComponent(id)); App.redraw(); }
      else fail(r && r.body && r.body.reason);
    }, function (err) { fail(err && err.message); });
    App.redraw();
  }
  function overPicture(e) {   // a file dragged over the dock may be dropped on it
    var t = e && e.dataTransfer && e.dataTransfer.types;
    if (picturesOn() && inDock(e) && t && Array.prototype.indexOf.call(t, 'Files') >= 0) e.preventDefault();
  }

  // ---- drawing ----
  function headHtml(wide) {
    var f = ui.feed, h = '<div class="td-tabs" role="tablist">';
    ['team', 'you'].forEach(function (k) {
      var on = ui.tab === k, unread = f && f[k] && f[k].unread > 0 && !on;
      h += '<button class="td-tab' + (on ? ' act' : '') + '" role="tab" aria-selected="' + (on ? 'true' : 'false') +
        '" data-td="tab" data-tab="' + k + '">' + (k === 'team' ? 'Team' : 'You') +
        (unread ? '<i class="td-dot" aria-label="Unread messages"></i>' : '') + '</button>';
    });
    h += '</div>';
    if (!wide) h += '<button class="td-hide" data-td="hide">Hide</button>';
    return h;
  }

  // the passage quoted from a report sits above the words: a bar on its left, the words in italic, a small cross to take it away
  function quoteHtml() {
    if (!ui.quote) return '';
    return '<div class="td-quote"><span class="td-q-t">' + esc(ui.quote.text) + '</span><button type="button" class="td-x" data-td="unquote" aria-label="' +
      esc(QUOTE_GONE) + '">×</button></div>';
  }
  // the reports picked on the shelf, one chip each ("Clipboard, 11:18")
  function chipsHtml() {
    if (!ui.picked.length) return '';
    return '<div class="td-chips">' + ui.picked.map(function (id) {
      return '<span class="td-chip">' + esc(ui.titles[id] || id) + '<button type="button" class="td-x" data-td="unpick" data-id="' + esc(id) + '" aria-label="' +
        esc(CHIP_GONE) + '">×</button></span>';
    }).join('') + '</div>';
  }
  function chipWords(x) { return x.title + (x.at && U.clockTime ? ', ' + U.clockTime(x.at) : ''); }
  function nameThe(ids) {   // the chips' words come from the shelf (GET /api/research `shelf.reports`): title, time
    return App.get('/api/research').then(function (r) {
      var list = (r && r.shelf && r.shelf.reports) || [];
      list.forEach(function (x) {
        if (ids.indexOf(x.id) >= 0) ui.titles[x.id] = chipWords(x);
      });
    }, function () { /* a chip then says the report's id */ }).then(function () { App.redraw(); });
  }
  function takeQuote(d) {
    if (!d || typeof d.text !== 'string' || !d.text.trim() || typeof d.report !== 'string' || typeof d.section !== 'string') return;
    ui.quote = { report: d.report, section: d.section, start: d.start | 0, end: d.end | 0, text: d.text };
    if (!isOpen()) setOpen(true);
    App.redraw();
    var box = typeof document !== 'undefined' && document.getElementById ? document.getElementById('td-in') : null;
    if (box && box.focus) { try { box.focus(); } catch (x) { /* not a field */ } }
  }
  // the chips changed: the shelf mirrors them (`relate:shelf-pick`, `{reports: [ids]}`, also when they are none); nothing is sent when they are as they were
  function setPicked(ids) {
    var same = ids.length === ui.picked.length && ids.every(function (x, i) { return x === ui.picked[i]; });
    ui.picked = ids;
    if (same) return;
    try {
      if (typeof CustomEvent === 'function' && typeof window !== 'undefined' && window.dispatchEvent) window.dispatchEvent(new CustomEvent('relate:shelf-pick', { detail: { reports: ids.slice() } }));
    } catch (x) { /* the shelf is not on this screen */ }
  }
  function takePicks(d) {
    var ids = d && Array.isArray(d.reports) ? d.reports.filter(function (i) { return typeof i === 'string' && i; }) : [];
    setPicked(ids.slice(0, 6));   // an empty list clears the chips
    var named = d && d.named && typeof d.named === 'object' ? d.named : {};   // the shelf's own words for them, so a chip is named at once
    ui.picked.forEach(function (id) {
      var x = named[id];
      if (x && typeof x.title === 'string' && x.title) ui.titles[id] = chipWords(x);
    });
    if (ui.picked.length && !isOpen()) setOpen(true);
    App.redraw();
    if (ui.picked.length) nameThe(ui.picked);
  }

  function writeLink() { return '<a class="tc-lk" href="' + App.changeHref('') + '">' + esc(W.writeChange) + '</a>'; }   // a change is made in Talk without the assistant

  function footHtml() {
    var f = ui.feed;
    if (!f) return '';
    var who = f[ui.tab] && f[ui.tab].who ? '<div class="td-who">' + esc(f[ui.tab].who) + '</div>' : '';   // who sees the open conversation, small and grey under the box
    if (f.can_ask === false && ui.step === 'install' && /^Talk needs Claude Code/.test(f.cannot_ask || '')) {
      return '<div class="td-cant">' + esc(W.installHead) + '<br><code style="font-size:11px">' + ui.line.split(' ').map(function (w) { return '<span style="white-space:nowrap">' + esc(w) + '</span>'; }).join(' ') + '</code><br>' + esc(W.installTail) + '<br>' + writeLink() + '</div>' + who + orKeyHtml();
    }
    if (f.can_ask === false) return '<div class="td-cant">' + (f.cannot_ask || '').split(' ').map(function (w) { return '<span style="white-space:nowrap">' + esc(w) + '</span>'; }).join(' ') + '<br>' + writeLink() + '</div>' + who + orKeyHtml();
    var hint = ui.picked.length ? HINT_PICKED : App.switchOn('research') ? HINT_RESEARCH : HINT;
    return '<div class="td-box">' + quoteHtml() + chipsHtml() + '<div class="td-line"><textarea id="td-in" class="td-in" rows="1" data-td="in" placeholder="' + esc(hint) +
      '" aria-label="' + esc(hint) + '">' + esc(ui.text) + '</textarea><button class="td-ask' + (ui.busy ? ' off' : '') +
      '" data-td="ask" aria-label="' + (ui.busy ? 'Asking…' : 'Ask') + '">' + SEND + '</button></div></div>' + who + answerHtml() +
      (ui.err ? '<div class="td-err">' + esc(ui.err) + '</div>' : '');
  }

  function plainBody(el, c) {   // the stand-in until talk-chat.js is loaded: each message's text
    U.setHtml(el, ((c && c.messages) || []).map(function (m) { return '<div class="td-ph">' + esc(m.text) + '</div>'; }).join(''));
  }

  function newestKey(c) {
    var m = c && c.messages && c.messages.length ? c.messages[c.messages.length - 1] : null;
    if (!m) return '';
    var inside = m.lines || m.acts;   // a group's key also holds its line count and end lines, so a line joining it counts as new
    return m.id + ':' + m.status + (inside && inside.length ? ':' + inside.length + ':' + inside[0].id + ':' + inside[inside.length - 1].id : '');
  }

  function freshCompare(c) {   // a design round's message whose id the dock has not shown before, wherever it sits in the list
    var ms = (c && c.messages) || [], i, fresh = false;
    for (i = 0; i < ms.length; i++) if (ms[i].compare && ms[i].id != null && !ui.cmpSeen[ms[i].id]) { fresh = true; break; }
    return fresh;
  }

  function markCompareSeen(c) {
    ((c && c.messages) || []).forEach(function (m) { if (m.compare && m.id != null) ui.cmpSeen[m.id] = true; });
  }

  function cmpRow(el) {
    var cmp = el.querySelectorAll ? el.querySelectorAll('[data-tc-cmp]') : null;
    return cmp && cmp.length ? cmp[cmp.length - 1] : null;
  }

  function alignCmp(el) {   // the newest design round's row has its top at the top of the list; its place is kept to tell a later scroll by the person
    var row = cmpRow(el);
    if (!row || !row.getBoundingClientRect || !el.getBoundingClientRect) return false;
    el.scrollTop += row.getBoundingClientRect().top - el.getBoundingClientRect().top;
    ui.scrolled++;
    el._tdPin.top = el.scrollTop;
    return true;
  }

  function changeKey() {   // the block opened by hand (#/talk/change/<key>) is part of what the chat draws
    var p = ui.ctx && ui.ctx.route === 'talk' && ui.ctx.params;
    return p && p[0] === 'change' ? p.join('/') : '';
  }

  function drawBody(el) {
    var f = ui.feed;
    if (!f) return;
    var key = ui.rev + ':' + ui.tab + ':' + changeKey();
    var wasNear = el._tdTab !== ui.tab || !(el.scrollHeight > 0) || el.scrollHeight - el.scrollTop - el.clientHeight < 40;   // before a redraw changes the height
    // a person who scrolled since the pin was set (or who changed tab) ends it: the list is theirs from then on
    if (el._tdPin && (el._tdPin.tab !== ui.tab || Math.abs(el.scrollTop - el._tdPin.top) > 2)) { el._tdLeft = el._tdPin.tab === ui.tab; el._tdPin = null; }
    var redrawn = el._tdKey !== key;
    if (redrawn) {
      el._tdKey = key;
      if (App.talkChat) App.talkChat(el, ui.tab, f, onReply, ui.ctx); else plainBody(el, f[ui.tab]);
    } else if (App.talkChat && App.talkChat.changes) App.talkChat.changes(el, ui.ctx);   // a change block draws its own answers
    var fresh = freshCompare(f[ui.tab]) && !!cmpRow(el);   // a design round's versions: its top, not its end, is what the person reads first
    var a = typeof document !== 'undefined' ? document.activeElement : null;   // not while the person types in a box of the chat
    var inBox = !!(a && a.getAttribute && a.getAttribute('data-tc-edit') != null && el._tdTab === ui.tab);
    if (fresh) {
      markCompareSeen(f[ui.tab]);
      ui.newest[ui.tab] = newestKey(f[ui.tab]); el._tdTab = ui.tab;
      if (wasNear && !inBox) { el._tdPin = { tab: ui.tab, top: 0 }; alignCmp(el); }
      return;
    }
    var n = newestKey(f[ui.tab]);   // a new message (or a waiting one that is ready) scrolls the chat to the newest
    if (ui.newest[ui.tab] !== n || el._tdTab !== ui.tab) {
      ui.newest[ui.tab] = n;
      el._tdTab = ui.tab;
      if (el._tdPin) {   // later lines come after the round: its top stays in view until the person scrolls
        alignCmp(el);
      } else if (!inBox && !(el._tdLeft && !wasNear)) { el._tdLeft = false; el.scrollTop = el.scrollHeight || 0; ui.scrolled++; }   // a person who scrolled away from the round keeps their place
    } else if (redrawn && el._tdPin) alignCmp(el);
  }

  function render(host, mode, route, ctx) {   // mode: 'panel' or 'wide'; route: the screen's name; ctx: the frame's, for the change block
    var wide = mode === 'wide';
    ui.ctx = ctx || null;
    if (host._tdMode !== mode) {
      host._tdMode = mode;
      var sk = '<div class="td-in-wrap' + (wide ? ' td-wide-wrap' : '') + '"><div class="td-head" id="td-head"></div>' +
        '<div class="td-body" id="td-body"></div><div class="td-foot" id="td-foot"></div></div>';
      host.innerHTML = sk; host._html = sk;
    }
    var head = host.querySelector('#td-head'), body = host.querySelector('#td-body'), foot = host.querySelector('#td-foot');
    if (!head || !body || !foot) return;
    ui.route = route || '';
    settle(ui.route);
    markRead();
    U.setHtml(head, headHtml(wide));
    var a = typeof document !== 'undefined' ? document.activeElement : null;
    var typing = !!(a && a.getAttribute && a.getAttribute('data-td') === 'in'), s0, s1;
    if (typing) { s0 = a.selectionStart; s1 = a.selectionEnd; }
    var fh = footHtml();
    if (foot._html !== fh) {
      U.setHtml(foot, fh);
      if (typing) {
        var box = foot.querySelector('#td-in');
        if (box && box.focus) { box.focus(); try { box.setSelectionRange(s0, s1); } catch (x) { /* not a text field */ } }
      }
    }
    if (ui.focus) {   // openWith asked for the box: focus it once it is drawn
      var want = foot.querySelector('#td-in');
      if (want && want.focus) {
        ui.focus = false; want.focus();
        try { want.setSelectionRange(ui.text.length, ui.text.length); } catch (x) { /* not a text field */ }
      }
    }
    drawBody(body);
  }

  function shut(host) {   // the opener carries the same dot when something waits unread
    if (host._tdMode !== 'shut') { host._tdMode = 'shut'; host.innerHTML = ''; host._html = ''; }
    var f = ui.feed, dot = f && (f.team.unread > 0 || f.you.unread > 0);
    U.setHtml(host, '<button class="td-opener" data-td="show">Talk' + (dot ? '<i class="td-dot" aria-label="Unread messages"></i>' : '') + '</button>');
  }

  // Opens the dock on the Team conversation with its box focused; a text puts that text in the box (Notes' "Open Talk"
  // gives none).
  function openWith(text) {
    setOpen(true); ui.tab = 'team'; ui.focus = true; ui.pin = true;
    if (typeof text === 'string' && text !== '') ui.text = text.slice(0, ASK_MAX + 1);
    App.redraw();
  }

  // The frame calls this on every draw while the switch is on (host: the one element app.js mounts it in).
  function frame(host, ctx) {
    start();
    var wide = ctx && ctx.route === 'talk', open = isOpen();
    bodyClass('td-wide', !!wide);
    bodyClass('td-open', !wide && open);
    bodyClass('td-closed-pill', !wide && !open);
    if (wide) { host.style.display = 'none'; if (host._tdMode) { host.innerHTML = ''; host._html = ''; host._tdMode = null; } return; }
    host.style.display = '';
    host.className = open ? 'td' : 'td td-shut';
    if (open) render(host, 'panel', ctx && ctx.route, ctx); else shut(host);
  }
  // The frame calls this when the switch is off or unknown: nothing of the dock stays.
  function off(host) {
    bodyClass('td-wide', false); bodyClass('td-open', false); bodyClass('td-closed-pill', false);
    if (host) { host.style.display = 'none'; if (host._tdMode) { host.innerHTML = ''; host._html = ''; host._tdMode = null; } }
  }

  // ---- presses ----
  function target(e) { return e && e.target && e.target.closest ? e.target.closest('[data-td]') : null; }
  function onClick(e) {
    var t = target(e);
    if (!t) return;
    var what = t.getAttribute('data-td');
    if (what === 'tabnow') { var n = t.getAttribute('data-tab'); if (n === 'team' || n === 'you') { ui.tab = n; App.redraw(); } }   // a line that points to the other conversation: switch for now, not remembered
    else if (what === 'tab') { var k = t.getAttribute('data-tab'); if (k === 'team' || k === 'you') { pick(k); App.redraw(); } }
    else if (what === 'hide') { setOpen(false); App.redraw(); }
    else if (what === 'show') { setOpen(true); App.redraw(); }
    else if (what === 'ask') ask();
    else if (what === 'unquote') { ui.quote = null; App.redraw(); }
    else if (what === 'unpick') { var id = t.getAttribute('data-id'); setPicked(ui.picked.filter(function (x) { return x !== id; })); App.redraw(); }
  }
  function onInput(e) {
    var t = target(e);
    if (t && t.getAttribute('data-td') === 'in') ui.text = String(t.value || '').slice(0, ASK_MAX + 1);
  }
  function onKey(e) {
    var t = target(e);
    if (t && t.getAttribute('data-td') === 'in' && e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); ask(); }
  }
  if (typeof document !== 'undefined' && document.addEventListener) {
    document.addEventListener('click', onClick);
    document.addEventListener('input', onInput);
    document.addEventListener('keydown', onKey);
    document.addEventListener('paste', takePicture);
    document.addEventListener('drop', takePicture);
    document.addEventListener('dragover', overPicture);
  }
  if (typeof window !== 'undefined' && window.addEventListener) {   // the Research screen's two events (docs/research-shelf.md)
    window.addEventListener('relate:talk-quote', function (e) { takeQuote(e && e.detail); });
    window.addEventListener('relate:talk-pick', function (e) { takePicks(e && e.detail); });
  }

  App.talkDock = { frame: frame, off: off, state: function () { return ui; }, open: openWith, quote: takeQuote, pick: takePicks };

  // #/talk: the same chat, wide, as the main area's own screen
  App.screen('talk', {
    built: true, nav: 'talk',
    topbar: function () { return '<div class="crumb"><span>Talk</span></div><span class="grow"></span>' + U.topRight('Search'); },
    mount: function (el, ctx) { start(); render(el, 'wide', 'talk', ctx); },
    draw: function (el, ctx) { render(el, 'wide', 'talk', ctx); },
    unmount: function (el) { el._tdMode = null; }
  });
})();
