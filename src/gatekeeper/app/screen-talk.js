// The Talk screen (docs/app-screens.md), behind the switch `talk`: one box where anyone on the team asks about the plan
// or asks for a change. It reads GET /api/talk (the team's conversation, oldest first), asks GET /api/talk/<id> again
// every 1.5 s for a turn still being written, and writes only POST /api/talk. Each sentence of an answer carries
// numbered marks for the lines of the plan it rests on; pressing a sentence or a mark shows those lines word for word
// in the right column, each with a link to the screen that shows it. A drafted change is opened in New change
// (#/new/suggested/<id>), a drafted first plan, when the team has no plan yet, in New change too (#/new/plan/<id>);
// nothing here makes a change. A turn that carries an offer to hand a part to a laptop (only on the laptop that asked)
// has a button that posts to /api/talk/<id>/handout; the right column lists who has which part. A turn that carries an offer
// of a message to one named agent (only on the laptop that asked) shows its words in a box the person may edit and a button
// that posts them to /api/talk/<id>/message; a sent message shows on every laptop with where it stands. Under the box a tick
// box "Ask everyone" (off by default) makes the post carry everyone: true, and each turn says who it is for ("To Emma",
// "To Jonathan and Matthew", "To everyone") from its `for` names. Every text from the server is set as text, never as markup.
// A classic script that registers with window.App.
(function () {
  'use strict';

  var U = App.util;
  var esc = U.esc;

  var TURN_EVERY_MS = 1500;   // a turn being written is asked for again this often
  var LIST_EVERY_MS = 5000;   // the whole conversation is read again this often (the team's other questions)
  var ASK_MAX = 20000;        // the longest question the server takes (room for a pasted chat)
  var BOX_HINT = 'Ask about the plan, or ask for a change';
  var BOX_HINT_FIRST = 'What are you building? Your own words, or your team’s chat pasted';
  var HELD_BACK = 'This answer looked back through old chat, so it offers nothing to an AI helper. Type what you want sent in your own words.';
  var QUIET = 'Ask about the plan, or ask for a change. It answers only from what is in the plan, and a drafted change waits for someone to confirm it.';
  var QUIET_FIRST = 'Tell it what you are building, in your own words or by pasting your team’s chat, and it drafts your first plan. A person confirms it in New change.';
  var GROW_MAX = 320;         // the box grows with its words up to this many pixels, then scrolls
  var SENT = 'What you ask, and the plan’s lines (names of people and helpers included), go to Anthropic’s Claude through this laptop’s own Claude Code (or the key this page was started with).';   // stand-in words: Jonathan's pick
  var NO_KEY = 'Talk is not connected yet. It uses Claude Code on this laptop: open Terminal, run claude once and sign in. ' +   // stand-in words: Jonathan's pick
    'Until then you can read what the team has asked, but you cannot ask.';
  var REASONS = {
    422: 'That cannot be asked. It must have words, and be at most ' + ASK_MAX + ' characters.',
    429: 'Three questions are being answered already. Wait a moment, then ask again.',
    503: 'Talk is not connected: Claude Code on this laptop is not signed in, or no person is set.'   // stand-in words: Jonathan's pick
  };

  var CHANGED_A = 'This rested on “';        // stand-ins: the words for an answer whose line has changed
  var CHANGED_B = '”, which has changed. Now: “';
  var GONE_B = '”, which is no longer in the plan.';
  var HAND_WAIT = 'Handing it over…';
  var HAND_FAIL = 'The part could not be handed over.';
  var BRIEF_LABEL = 'Brief for the helper';
  var BRIEF_MAX = 2000;       // the longest brief the server takes

  var MSG_MAX = 500;          // the longest message the server takes
  var MSG_WAIT = 'Sending…';
  var MSG_FAIL = 'The message could not be sent.';

  var CALL = 'The team’s call: ';                         // then the class's label and a full stop
  var ASK_BUTTON = 'Ask the team';
  var ASK_WAIT = 'Asking…';
  var ASKED = 'Asked the team: ';                         // then the title in quotes and a full stop
  var ASK_FAIL = 'The question could not be asked: ';
  var DECIDED = 'Decided by ';                            // then the display name, a colon, the choice
  var DECIDED_TAIL = 'Anyone on the team can overturn it.';
  var WHY = 'Why: ';
  var DECIDED_PROBLEM = ' choice could not be written down: ';   // after "<display name>’s"
  var REASON_CUT = 200;       // the asked words kept in the reason of an open question

  var S = null;               // the shown screen's state; null when it is not shown
  var edited = {};            // the words of each unsent message, as the person left them
  var editedBrief = {};       // the brief of each unsent handout, as the person left it
  var asked = '';             // what is in the box; kept while the person moves between screens
  var lastCtx = null;
  var root = null;

  function enc(id) { return encodeURIComponent(id); }
  function displayName() {
    var m = typeof document !== 'undefined' && document.querySelector ? document.querySelector('meta[name="display-name"]') : null;
    return m && m.getAttribute('content') || '';
  }
  function turns() { return S && S.ans && Array.isArray(S.ans.turns) ? S.ans.turns : []; }
  function turnById(id) {
    var t = turns();
    for (var i = 0; i < t.length; i++) if (t[i].id === id) return t[i];
    return null;
  }
  function hasPlan() { return !(S && S.ans && S.ans.has_plan === false); }   // an older server says nothing: there is a plan
  function connected() { return !!(S && S.ans && (S.ans.source === 'key' || S.ans.source === 'claude')); }
  function grow(box) {   // browsers without field-sizing: the box takes the height of its words, up to GROW_MAX
    if (!box || !box.style || typeof CSS !== 'undefined' && CSS.supports && CSS.supports('field-sizing', 'content')) return;
    box.style.height = 'auto';
    box.style.height = Math.min(box.scrollHeight || 0, GROW_MAX) + 'px';
  }
  function askOff() { return S.busy || asked.trim() === ''; }

  // ---- where a cited line is shown ----
  function linkOf(r) {   // { to, word } for a cited line, or null when no screen shows it
    var id = r.item ? enc(r.item) : '';
    if (!id) return null;
    if (r.kind === 'Version') return { to: '#/change/' + id, word: 'Open the change' };
    if (r.kind === 'Choice') return { to: '#/product/' + id, word: 'Open the part' };
    if (r.kind === 'Agent') return { to: '#/helpers/' + id, word: 'Open the AI helper' };
    if (r.kind === 'ScoringLine' || r.kind === 'RequiredItem') return { to: '#/event', word: 'Open the event' };
    if (r.kind === 'TalkTurn') return { to: '#/talk/' + id, word: 'Open that question' };
    return null;
  }
  function readOf(r) { return r.read ? String(r.read).replace(/^GET\s+/, '') : ''; }

  // ---- the conversation ----
  function marksHtml(t, s) {
    var h = '';
    (s.rests || []).forEach(function (i) {
      var on = S.sel && S.sel.turn === t.id && S.sel.mark === i;
      h += '<span class="tag tk-m' + (on ? ' on' : '') + '" data-tk="mark" data-turn="' + esc(t.id) + '" data-i="' + i + '">' + (i + 1) + '</span>';
    });
    return h;
  }
  function sentenceHtml(t, s, i) {
    var on = S.sel && S.sel.turn === t.id && S.sel.sentence === i;
    return '<span class="tk-sn"><span class="tk-s' + (on ? ' on' : '') + '" data-tk="sentence" data-turn="' + esc(t.id) + '" data-i="' + i + '">' +
      esc(s.text) + '</span>' + marksHtml(t, s) + '</span>';
  }
  function isFirstPlan(t) {   // a drafted first plan: the asking laptop's draft says so, other laptops know it from the turn having no version
    return t.draft && typeof t.draft.first === 'boolean' ? t.draft.first : !t.version;
  }
  function draftHtml(t) {
    if (!t.drafted) return '';
    var first = isFirstPlan(t), what = first ? 'first plan' : 'change';
    if (t.draft && t.draft.id && t.mine) {
      return '<div class="tk-draft"><div class="tk-dh t3">Drafted ' + what + '</div><div>' + esc(t.drafted) + '</div>' +
        '<div class="note">Nothing changes until someone confirms it.</div>' +
        '<div><span class="btn sm" data-go="#/new/' + (first ? 'plan' : 'suggested') + '/' + enc(t.draft.id) + '">Open in New change</span></div></div>';
    }
    return '<div class="tk-draft t2">' + esc(U.personName(t.by)) + ' was given a drafted ' + what + ': “' + esc(t.drafted) + '”</div>';
  }
  function briefText(t) { return Object.prototype.hasOwnProperty.call(editedBrief, t.id) ? editedBrief[t.id] : String((t.offer && t.offer.brief) || ''); }
  function handoutHtml(t) {   // the offer of a handout: on the asking laptop only, a button until it is used
    if (!t.mine) return '';
    var o = t.offer, line = o && o.line ? o.line : '';
    if (t.handout && t.handout.id) {
      var hb = t.handout.brief ? '<div class="t3">' + BRIEF_LABEL + '</div><div class="tk-brief t2">' + esc(t.handout.brief) + '</div>' : '';
      return '<div class="tk-hand"><div class="tk-dh t3">Handed over.</div>' + (line ? '<div class="t2">' + esc(line) + '</div>' : '') + hb + '</div>';
    }
    if (!o || !line) return '';
    var gone = S.handGone[t.id], wait = !!S.handing[t.id], why = S.handErr[t.id];
    var area = o.laptop && !gone ? '<div class="t3">' + BRIEF_LABEL + '</div><textarea class="tk-in" rows="6" maxlength="' + BRIEF_MAX +
      '" data-tk-f="brief" data-turn="' + esc(t.id) + '">' + esc(briefText(t)) + '</textarea>' : '';
    return '<div class="tk-hand"><div>' + esc(line) + '</div>' + area +
      (wait ? '<div class="tk-wait t2">' + HAND_WAIT + '</div>' : '') +
      (why ? '<div class="note tk-warn">' + esc(why) + '</div>' : '') +
      (gone ? '' : '<div><span class="btn sm' + (wait ? ' off' : '') + '" data-tk="handout" data-turn="' + esc(t.id) + '">Hand it over</span></div>') + '</div>';
  }
  function msgWords(t) { return Object.prototype.hasOwnProperty.call(edited, t.id) ? edited[t.id] : String(t.message_offer.words || ''); }
  function msgOff(t) { return !!S.msgSending[t.id] || msgWords(t).trim() === ''; }
  function messageHtml(t) {   // a sent message on every laptop, else the offer on the asking laptop only
    var m = t.message;
    if (m && m.id) {
      var name = esc(m.name || m.agent || ''), me = S.ans && S.ans.person, h = '<div class="tk-hand">';
      if (me && m.by === me) h += '<div class="tk-dh t3">Sent to ' + name + '.</div><div>' + esc(m.words) + '</div>';
      else h += '<div>' + esc(U.personName(m.by)) + ' sent ' + name + ' a message: “' + esc(m.words) + '”</div>';
      h += '<div class="t2">' + (m.heard_at ? 'It heard it at ' + esc(U.clockTime(m.heard_at)) + '.' : 'It has not heard it yet.') + '</div>';
      if (m.said_back && m.said_back.line) h += '<div class="t2">It said back: “' + esc(m.said_back.line) + '”</div>';
      return h + '</div>';
    }
    var o = t.message_offer;
    if (!t.mine || !o || !o.agent) return '';
    var gone = S.msgGone[t.id], wait = !!S.msgSending[t.id], why = S.msgErr[t.id];
    return '<div class="tk-hand"><textarea class="tk-in" rows="3" maxlength="' + MSG_MAX + '" data-tk-f="msg" data-turn="' + esc(t.id) + '">' +
      esc(msgWords(t)) + '</textarea>' +
      (wait ? '<div class="tk-wait t2">' + MSG_WAIT + '</div>' : '') +
      (why ? '<div class="note tk-warn">' + esc(why) + '</div>' : '') +
      (gone ? '' : '<div><span class="btn sm' + (msgOff(t) ? ' off' : '') + '" data-tk="message" data-turn="' + esc(t.id) + '">Send to ' + esc(o.name || o.agent) + '</span></div>') + '</div>';
  }
  function wordsOf(r, what) {   // the server's one plain line, else a plain line of ours
    var b = r && r.body;
    if (b && (b.reason || b.headline)) return String(b.reason || b.headline);
    return what || 'The server answered ' + (r ? r.status : 'nothing') + '.';
  }
  function whoseHtml(t) {   // the team's call, the question it may ask, what All-Nighter decided, and why that could not be written down
    var h = '', c = t.team_call, d = t.decided, name = displayName() || 'All-Nighter';
    if (c && typeof c === 'object') {
      h += '<div class="tk-call t2">' + CALL + esc(c.label || c['class'] || '') + '.</div>';
      var a = c.ask;
      if (a && typeof a === 'object') {
        var opts = Array.isArray(a.options) ? a.options : [], done = S.askDone[t.id], wait = !!S.asking[t.id], why = S.askErr[t.id];
        h += '<div class="tk-hand"><div>' + esc(a.title) + '</div>';
        if (opts.length) h += '<ul class="tk-ul">' + opts.map(function (o) { return '<li>' + esc(o) + '</li>'; }).join('') + '</ul>';
        if (done) h += '<div class="tk-dh t3">' + ASKED + '“' + esc(a.title) + '”.</div>';
        else {
          if (wait) h += '<div class="tk-wait t2">' + ASK_WAIT + '</div>';
          if (why) h += '<div class="note tk-warn">' + ASK_FAIL + esc(why) + '</div>';
          h += '<div><span class="btn sm' + (wait ? ' off' : '') + '" data-tk="askteam" data-turn="' + esc(t.id) + '">' + (wait ? ASK_WAIT : ASK_BUTTON) + '</span></div>';
        }
        h += '</div>';
      }
    }
    if (d && typeof d === 'object') {
      h += '<div class="tk-hand"><div>' + DECIDED + esc(name) + ': ' + esc(d.chose) + '. ' + DECIDED_TAIL + '</div>' +
        (d.why ? '<div class="t2">' + WHY + esc(d.why) + '</div>' : '') + '</div>';
    }
    if (typeof t.decided_problem === 'string' && t.decided_problem !== '') {
      h += '<div class="tk-call t2">' + esc(name) + '’s' + DECIDED_PROBLEM + esc(t.decided_problem) + '</div>';
    }
    return h;
  }
  function changedHtml(t) {   // one quiet line for each line the answer rested on that has changed since
    if (!Array.isArray(t.changed)) return '';
    return t.changed.map(function (c) {
      if (!c || typeof c.was !== 'string') return '';
      var now = typeof c.now === 'string' ? c.now : '';
      return '<div class="tk-changed t3">' + CHANGED_A + esc(c.was) + (now ? CHANGED_B + esc(now) + '”.' : GONE_B) + '</div>';
    }).join('');
  }
  function answerHtml(t) {
    if (t.status === 'writing') return '<div class="tk-wait t2">Reading the plan…</div>';
    if (t.status === 'failed') return '<div class="tk-fail">' + esc(t.reason || 'No answer could be written.') + '</div>';
    var h = '';
    if (t.answered) {
      (t.sentences || []).forEach(function (s, i) { h += sentenceHtml(t, s, i); });
      h = '<div class="tk-ans">' + h + '</div>';
    } else {
      h = '<div class="tk-ans t3">The plan does not say.</div>';
    }
    h += changedHtml(t) + draftHtml(t) + handoutHtml(t) + messageHtml(t) + whoseHtml(t) + (App.videoOffer ? App.videoOffer(t) : '');   // "Check our video" (screen-video.js): nothing while its switch is off
    if (t.offers_held_back === true) h += '<div class="note tk-held">' + HELD_BACK + '</div>';
    if (t.shared === false) {
      h += '<div class="note tk-keep">Kept on this laptop only' + (t.shared_reason ? ': ' + esc(t.shared_reason) : '.') + '</div>';
    }
    return h;
  }
  function forHtml(t) {   // who a turn is for: its `for` names, or everyone when there are none; nothing from an older server
    if (!Array.isArray(t.for)) return '';
    var n = t.for.map(function (x) { return U.personName(x); }), to = 'everyone';
    if (n.length === 1) to = n[0];
    else if (n.length > 1) to = n.slice(0, -1).join(', ') + ' and ' + n[n.length - 1];
    return '<div class="tk-for s12 t3">To ' + esc(to) + '</div>';
  }
  function turnHtml(t) {
    var who = t.mine ? 'You' : U.personName(t.by);
    var at = t.at ? U.clockTime(t.at) : '';
    return '<div class="tk-turn' + (S.focus === t.id ? ' hit' : '') + '" id="tk-' + esc(t.id) + '"><div class="tk-who s12 t3">' +
      esc(who) + ' asked' + (at ? ' at ' + esc(at) : '') + '</div>' + forHtml(t) + '<div class="tk-q">' + esc(t.asked) + '</div>' + answerHtml(t) + '</div>';
  }

  // ---- the box ----
  function boxHtml() {
    if (!S.ans) return '';
    if (!connected()) {
      return '<div class="tk-off"><span class="dot attn"></span><span>' + esc(NO_KEY) + '</span></div>';
    }
    return '<div class="tk-box"><textarea class="tk-in" rows="3" maxlength="' + ASK_MAX + '" data-tk-f="ask" placeholder="' + esc(hasPlan() ? BOX_HINT : BOX_HINT_FIRST) + '">' +
      esc(asked) + '</textarea><div class="tk-bar"><span class="note tk-sent">' + esc(SENT) + '</span><span class="grow"></span>' +
      '<span class="btn sm' + (askOff() ? ' off' : '') + '" data-tk="ask">Ask</span></div>' +
      '<label class="tk-every s12 t2"><input type="checkbox" data-tk="everyone"' + (S.everyone ? ' checked' : '') + '> Ask everyone</label>' +
      (S.err ? '<div class="note tk-warn">' + esc(S.err) + '</div>' : '') + '</div>';
  }

  // ---- the right column ----
  function handoutsSide() {   // who has which part, from GET /api/talk's handouts; nothing when there are none
    var list = S.ans && Array.isArray(S.ans.handouts) ? S.ans.handouts : [];
    if (!list.length) return '';
    var h = '<div class="tk-sh">Who has which part</div><ul class="tk-ul">';
    list.forEach(function (x) {
      h += '<li><span class="tk-part">' + esc(x.name || x.part) + '</span>: ' + (x.laptop ? esc(x.laptop) + '\'s laptop' : 'taken back') +
        (x.by ? ' <span class="t3">(' + esc(U.personName(x.by)) + ' asked)</span>' : '') + '</li>';
    });
    return h + '</ul>';
  }
  function defaultSide() {
    return '<div class="tk-sh">What it answers from</div>' +
      '<ul class="tk-ul"><li>Who has heard the latest change</li><li>What each AI helper is working on</li>' +
      '<li>What answers each scoring line</li><li>What was dropped, and why</li><li>The team’s earlier questions</li></ul>' + handoutsSide() +
      '<div class="tk-never">It never makes a change: it drafts one, and a person confirms it in New change.</div>' +
      '<div class="note">Press a sentence, or a number beside it, to see the lines of the plan it rests on.</div>';
  }
  function restsSide(t) {
    var sel = S.sel, rest = t.rests_on || [], idx = [], quote = '';
    if (sel.mark != null) idx = [sel.mark];
    else if (t.sentences && t.sentences[sel.sentence]) {
      idx = t.sentences[sel.sentence].rests || [];
      quote = '<div class="tk-quote t2">“' + esc(t.sentences[sel.sentence].text) + '”</div>';
    }
    var h = '<div class="tk-sh">What this rests on</div>' + quote;
    idx.forEach(function (i) {
      var r = rest[i];
      if (!r) return;
      var l = linkOf(r), read = readOf(r);
      h += '<div class="tk-line"><span class="tag tk-m">' + (i + 1) + '</span><div class="tk-lb"><div class="tk-lt">' + esc(r.line) + '</div>' +
        (read ? '<div class="s12 t3 tk-read">Read from ' + esc(read) + '</div>' : '') +
        (l ? '<div><span class="lk s12" data-go="' + esc(l.to) + '">' + esc(l.word) + '</span></div>' : '') + '</div></div>';
    });
    return h + '<div><span class="lk s12" data-tk="clear">Back to what it answers from</span></div>';
  }
  function sideHtml() {
    var t = S.sel ? turnById(S.sel.turn) : null;
    return t ? restsSide(t) : defaultSide();
  }

  function html() {
    if (!S.ans) return '';
    var name = displayName();
    var list = turns(), h = '';
    list.forEach(function (t) { h += turnHtml(t); });
    if (!list.length) h = '<div class="note tk-none">Nobody has asked anything yet.</div>';
    return '<div class="tk-row"><div class="tk-wrap"><div class="tk-col"><div id="tn-slot"></div><div class="tk-name">Talk' + (name ? ' to ' + esc(name) : '') + '</div>' +
      '<div class="tk-quiet t2">' + esc(hasPlan() ? QUIET : QUIET_FIRST) + '</div>' +
      '<div class="tk-conv">' + h + '</div>' + boxHtml() + '</div></div><aside class="tk-side">' + sideHtml() + '</aside></div>';
  }

  // ---- reading ----
  function loadList(mine) {
    return App.get('/api/talk').then(function (a) {
      if (S !== mine) return;
      S.ans = a && typeof a === 'object' ? a : null;
      watchWriting(mine);
      App.redraw();
    }, function () { /* keep the last good answer */ });
  }
  function watchWriting(mine) {   // each turn still being written is asked for again until it is ready or failed
    turns().forEach(function (t) {
      if (t.status !== 'writing' || S.polling[t.id]) return;
      S.polling[t.id] = true;
      function tick() {
        if (S !== mine) return;
        App.get('/api/talk/' + enc(t.id)).then(function (j) {
          if (S !== mine) return;
          var n = j && j.turn ? j.turn : j;
          var list = turns();
          for (var i = 0; i < list.length; i++) if (list[i].id === t.id && n && n.id === t.id) list[i] = n;
          if (n && n.status !== 'writing') { delete S.polling[t.id]; App.redraw(); loadList(mine); return; }
          App.redraw();
          setTimeout(tick, TURN_EVERY_MS);
        }, function () { if (S === mine) setTimeout(tick, TURN_EVERY_MS); });
      }
      setTimeout(tick, TURN_EVERY_MS);
    });
  }
  function slow(mine) {
    setTimeout(function () {
      if (S !== mine) return;
      loadList(mine).then(function () { slow(mine); });
    }, LIST_EVERY_MS);
  }

  // ---- asking ----
  function ask() {
    var mine = S;
    if (!S || S.busy || asked.trim() === '') return;
    S.busy = true; S.err = null;
    var post = { asked: asked.trim() };
    if (S.everyone) post.everyone = true;
    App.post('/api/talk', post).then(function (r) {
      if (S !== mine) return;
      S.busy = false;
      if (r.status === 202 && r.body && r.body.id) { asked = ''; S.everyone = false; S.err = null; loadList(mine); return; }
      S.err = (r.body && r.body.reason) || REASONS[r.status] || 'The server answered ' + r.status + '.';
      App.redraw();
    }, function () {
      if (S !== mine) return;
      S.busy = false; S.err = 'The server could not be reached.'; App.redraw();
    });
    App.redraw();
  }

  function handOut(id) {
    var mine = S;
    if (!S || S.handing[id] || S.handGone[id]) return;
    S.handing[id] = true; delete S.handErr[id];
    var t = turnById(id), body = {};
    if (t && t.offer && t.offer.laptop) body.brief = briefText(t);
    App.post('/api/talk/' + enc(id) + '/handout', body).then(function (r) {
      if (S !== mine) return;
      if (r.status === 200 && r.body && r.body.ok !== false) {   // the button stays in its waiting state until the turn is read again
        loadList(mine).then(function () { if (S === mine) { delete S.handing[id]; App.redraw(); } });
        return;
      }
      delete S.handing[id];
      S.handErr[id] = (r.body && r.body.reason) || HAND_FAIL;
      if (r.status === 409) S.handGone[id] = true;
      App.redraw();
    }, function () {
      if (S !== mine) return;
      delete S.handing[id]; S.handErr[id] = 'The server could not be reached.'; App.redraw();
    });
    App.redraw();
  }

  function sendMessage(id) {
    var mine = S, t = turnById(id);
    if (!S || !t || !t.message_offer || S.msgSending[id] || S.msgGone[id]) return;
    var words = msgWords(t).trim();
    if (words === '') return;
    S.msgSending[id] = true; delete S.msgErr[id];
    App.post('/api/talk/' + enc(id) + '/message', { words: words }).then(function (r) {
      if (S !== mine) return;
      if (r.status === 200 && r.body && r.body.ok !== false) {   // the button stays in its waiting state until the turn is read again
        loadList(mine).then(function () { if (S === mine) { delete S.msgSending[id]; App.redraw(); } });
        return;
      }
      delete S.msgSending[id];
      S.msgErr[id] = (r.body && r.body.reason) || MSG_FAIL;
      if (r.status === 409) S.msgGone[id] = true;
      App.redraw();
    }, function () {
      if (S !== mine) return;
      delete S.msgSending[id]; S.msgErr[id] = 'The server could not be reached.'; App.redraw();
    });
    App.redraw();
  }

  function askTeam(id) {   // an open question draft, then the person's own confirm, as the question screen does
    var mine = S, t = turnById(id), a = t && t.team_call && t.team_call.ask;
    if (!S || !a || S.asking[id] || S.askDone[id]) return;
    S.asking[id] = true; delete S.askErr[id];
    var title = String(a.title || '');
    var body = { talk_turn: id, ask: { title: title, options: a.options, under: a.under || '' }, idea: a.idea,
      sentence: 'Open question: ' + title, reason: 'Asked in Talk: “' + String(t.asked || '').slice(0, REASON_CUT) + '”' };
    function fail(w) { S.askErr[id] = w; }
    App.post('/api/questions/drafts', body).then(function (r) {
      var st = null;
      if (r.status === 201 && r.body && r.body.id && typeof r.body.statement === 'string') st = r.body;
      if (!st) { if (S === mine) fail(wordsOf(r)); return null; }
      return App.signDraft(st.id, st.statement).then(function (res) {
        if (S !== mine) return;
        if (res && res.ok) S.askDone[id] = true;
        else if (res && res.passkey && App.signWords) fail(App.signWords().none);
        else fail(res && res.reason || 'It was not confirmed.');
      });
    }, function () { if (S === mine) fail('The server could not be reached.'); }).then(function () {
      if (S !== mine) return;
      delete S.asking[id]; App.redraw();
    });
    App.redraw();
  }

  // ---- events ----
  function onClick(e) {
    if (!S) return;
    var n = e.target && e.target.closest ? e.target.closest('[data-tk]') : null;
    if (!n) return;
    var a = n.getAttribute('data-tk');
    if (a === 'ask') { ask(); return; }
    if (a === 'handout') { handOut(n.getAttribute('data-turn')); return; }
    if (a === 'askteam') { askTeam(n.getAttribute('data-turn')); return; }
    if (a === 'message') { sendMessage(n.getAttribute('data-turn')); return; }
    if (a === 'everyone') {   // the tick box is not redrawn, so the cursor and the words stay; the cached drawing is brought level
      S.everyone = !S.everyone;
      if (root && lastCtx) root._html = html();
      return;
    }
    if (a === 'clear') { S.sel = null; App.redraw(); return; }
    if (a !== 'sentence' && a !== 'mark') return;
    var turn = n.getAttribute('data-turn'), i = Number(n.getAttribute('data-i'));
    var same = S.sel && S.sel.turn === turn && (a === 'mark' ? S.sel.mark === i : S.sel.mark == null && S.sel.sentence === i);
    S.sel = same ? null : { turn: turn, sentence: a === 'sentence' ? i : null, mark: a === 'mark' ? i : null };
    App.redraw();
  }
  function onInput(e) {
    var t = e.target;
    if (!S || !t || !t.getAttribute) return;
    var f = t.getAttribute('data-tk-f');
    if (f === 'brief') {   // the brief of an unsent handout: kept as typed, sent with the click
      var bid = t.getAttribute('data-turn'), bt = turnById(bid);
      if (!bt || !bt.offer) return;
      editedBrief[bid] = String(t.value == null ? '' : t.value);
      delete S.handErr[bid];
      grow(t);
      if (lastCtx && root) root._html = html();
      return;
    }
    if (f === 'msg') {   // the words of an unsent message: only its button is changed in place
      var id = t.getAttribute('data-turn'), turn = turnById(id);
      if (!turn || !turn.message_offer) return;
      edited[id] = String(t.value == null ? '' : t.value);
      delete S.msgErr[id];
      grow(t);
      var mb = root && root.querySelector ? root.querySelector('[data-tk="message"][data-turn="' + id + '"]') : null;
      if (mb) mb.className = 'btn sm' + (msgOff(turn) ? ' off' : '');
      if (lastCtx && root) root._html = html();
      return;
    }
    if (f !== 'ask') return;
    asked = String(t.value == null ? '' : t.value);
    S.err = null;
    grow(t);
    // Typing does not redraw: the box stays the same element, so an input method keeps its composition. Only the
    // Ask button, and a refusal's line, are changed in place; the cached drawing is brought level.
    if (!root) return;
    var b = root.querySelector ? root.querySelector('[data-tk="ask"]') : null;
    if (b) b.className = 'btn sm' + (askOff() ? ' off' : '');
    var w = root.querySelector ? root.querySelector('.tk-warn') : null;
    if (w && w.parentNode) w.parentNode.removeChild(w);
    if (lastCtx) root._html = html();
  }
  function onKey(e) {
    if (S && e.key === 'Enter' && (e.metaKey || e.ctrlKey) && !e.shiftKey && connected()) {
      if (e.preventDefault) e.preventDefault();
      ask();
    }
  }
  var listeners = null;

  function toTurn(el, ctx) {   // #/talk/<turn id> brings that turn into view once
    var id = ctx && ctx.params && ctx.params[0];
    if (!id || S.focus === id || !turnById(id)) return;
    S.focus = id;
    App.redraw();
    var n = el.querySelector ? el.querySelector('#tk-' + id) : null;
    if (n && n.scrollIntoView) n.scrollIntoView({ block: 'start' });
  }

  var SCROLLERS = ['.tk-wrap', '.tk-side'];
  App.screen('talk', {
    built: true, nav: 'talk',
    topbar: function () { return '<div class="crumb"><span>Talk</span></div><span class="grow"></span>' + U.topRight('Search'); },
    mount: function (el) {
      root = el;
      S = { ans: null, sel: null, busy: false, everyone: false, err: null, focus: null, polling: {}, handing: {}, handErr: {}, handGone: {}, msgSending: {}, msgErr: {}, msgGone: {}, asking: {}, askErr: {}, askDone: {} };
      var mine = S;
      loadList(mine).then(function () { slow(mine); });
      if (!el._tk) {   // the container outlives the screen: listen once, the handlers check what is shown
        el._tk = true;
        el.addEventListener('click', onClick);
        el.addEventListener('input', onInput);
      }
      listeners = [['keydown', onKey]];
      listeners.forEach(function (l) { document.addEventListener(l[0], l[1]); });
    },
    draw: function (el, ctx) {
      if (!S) return;
      lastCtx = ctx;
      var out = html();
      if (el._html === out) { toTurn(el, ctx); return; }
      var kept = SCROLLERS.map(function (sel) { var b = el.querySelector ? el.querySelector(sel) : null; return b ? b.scrollTop : 0; });
      var a = typeof document !== 'undefined' ? document.activeElement : null;
      var typing = !!(a && a.getAttribute && a.getAttribute('data-tk-f')), s0, s1;
      if (typing) { s0 = a.selectionStart; s1 = a.selectionEnd; }
      U.setHtml(el, out);
      if (App.talkNext) App.talkNext(el.querySelector('#tn-slot'));   // "one thing at a time" (talk-next.js) at the top
      SCROLLERS.forEach(function (sel, i) {   // a redraw keeps each column where it was
        var b = el.querySelector ? el.querySelector(sel) : null;
        if (b && kept[i]) b.scrollTop = kept[i];
      });
      if (typing) {   // and the cursor stays in the box
        var f = a.getAttribute('data-tk-f'), tid = a.getAttribute('data-turn');
        var box = el.querySelector ? el.querySelector(f === 'msg' ? '[data-tk-f="msg"][data-turn="' + tid + '"]' : '[data-tk-f="ask"]') : null;
        grow(box);
        if (box && box.focus) { box.focus(); try { box.setSelectionRange(s0, s1); } catch (x) { /* not a text field */ } }
      }
      toTurn(el, ctx);
    },
    unmount: function () {
      (listeners || []).forEach(function (l) { document.removeEventListener(l[0], l[1]); });
      listeners = null;
      S = null; lastCtx = null; root = null;
    },
    state: function () { return S; }   // for tests
  });
})();
