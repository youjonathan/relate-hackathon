// The queue (docs/app-screens.md, "The queue"): one list of everything a person must decide. The side bar's "Your turn"
// row carries the count; the panel under the top bar lists the items, one question each with the reason it is the
// team's call and a link to where it is answered. Five moments open the panel by themselves, once each: the event is
// confirmed, a crew report lands, before a cut, before the write-up, and on return. The panel is never a modal and
// never blocks anything. Everything is behind the `queue` switch; with it off nothing here draws or asks the server.
// A classic script; app.js and the screens reach it as App.queue. Text from the server is set as text.
(function () {
  'use strict';

  var App = window.App, U = App.util, esc = U.esc;
  var ICON_QUEUE = '<path d="M3 4h8M3 7h8M3 10h5"/><circle cx="10.6" cy="10" r="1.2"/>';
  var OPEN_WORD = { question: 'Pick', judgment: 'Answer', suggestion: 'Open in New change', marks: 'Check the marks', 'local-note': 'Decide',
    'same-thing': 'Same thing: make a change', raised: 'Ask the team' };
  var LEAVE_WORD = { 'local-note': 'Keep on this laptop', 'same-thing': 'Not the same', raised: 'Not now' };
  var HEADING = { event: 'The event is confirmed', report: 'The crew’s report has landed', cut: 'Before the cut',
    writeup: 'Before the write-up', 'return': 'Since you last looked' };
  var ORDER = ['return', 'report', 'event', 'cut', 'writeup'];   // which moment names the panel when several come at once

  var Q = { ans: null, open: false, heading: '', filter: null, fired: {}, pending: [], opened: {}, returned: false, jc: null, pinned: false };

  function on() { return App.switchOn('queue'); }
  function items() { return Q.ans && Array.isArray(Q.ans.items) ? Q.ans.items : []; }
  function helperWaits() { return !!(Q.ans && (Q.ans.waiting || items().some(function (i) { return i.helper_waiting; }))); }

  function take(r) {   // a queue answer from a write replaces the last read
    if (r && r.status === 200 && r.body && Array.isArray(r.body.items)) { Q.ans = r.body; App.redraw(); }
    return r;
  }
  function send(body) { return App.post('/api/queue/seen', body).then(take, function () { /* the next read tells */ }); }

  // ---- which items a moment shows ----
  function shown() {
    var f = Q.filter, all = items();
    if (!f) return all;
    return all.filter(function (i) {
      if (f.ids) return f.ids.indexOf(i.id) >= 0;
      if (f.kinds && f.kinds.indexOf(i.kind) < 0) return false;
      if (f.parts && i.kind !== 'judgment') return (i.parts || []).some(function (p) { return f.parts.indexOf(p) >= 0; });
      return true;
    });
  }

  // ---- the moments ----
  // The page's own moments come from the answer (the event, the report, the return); a screen asks for the other two
  // with App.queue.moment('cut' | 'writeup', { key, parts }). Each opens the panel at most once for its key, kept on the
  // server per person, and the panel opens only when it has something to show.
  function evaluate() {
    var a = Q.ans;
    if (!on() || !a) return;
    var why = {}, posts = [], parts = [], acted = a.acted || {}, marks = a.marks || {};
    if (!Q.returned) {
      Q.returned = true;
      if ((a.since || []).length) why['return'] = { ids: a.since.slice() };
      posts.push({});
    }
    [['event', marks.event], ['report', marks.report]].forEach(function (m) {
      var k = 'm:' + m[0] + ':' + m[1];
      if (!m[1] || m[1] === acted[m[0]] || Q.fired[k]) return;
      Q.fired[k] = true; why[m[0]] = { kinds: null }; posts.push({ moment: m[0], key: m[1] });
    });
    Q.pending.splice(0).forEach(function (p) {
      var k = 'm:' + p.name + ':' + p.key;
      if (Q.fired[k] || (acted[p.name] || []).indexOf(p.key) >= 0) return;
      Q.fired[k] = true; why[p.name] = { parts: p.parts || [], kinds: p.name === 'writeup' ? ['judgment'] : null };
      (p.parts || []).forEach(function (x) { parts.push(x); });
      posts.push({ moment: p.name, key: p.key });
    });
    var first = ORDER.filter(function (n) { return why[n]; })[0];
    if (first && !Q.pinned) {   // a person sent here by a waiting thing keeps that one card
      var wide = why['return'] || why.report || why.event;
      var filter = wide ? (why['return'] ? { ids: why['return'].ids } : null) : (first === 'cut' ? { parts: parts } : { kinds: ['judgment'] });
      var keep = { filter: Q.filter, heading: Q.heading };
      Q.filter = filter; Q.heading = HEADING[first];
      if (shown().length) Q.open = true; else { Q.filter = keep.filter; Q.heading = keep.heading; }
    }
    posts.reduce(function (p, b) { return p.then(function () { return send(b); }); }, Promise.resolve());
    if (first) App.redraw();
  }

  function moment(name, o) {   // for the screens: the draft or event the moment is for
    if (!on() || !o || !o.key) return;
    var k = 'm:' + name + ':' + o.key;
    if (Q.fired[k] || Q.pending.some(function (p) { return p.name === name && p.key === o.key; })) return;
    Q.pending.push({ name: name, key: String(o.key), parts: o.parts || [] });
    evaluate();
  }

  function refresh() {   // called with each slow read of the page; nothing is asked while the switch is off
    if (!on()) { Q.ans = null; Q.open = false; return Promise.resolve(); }
    return App.get('/api/queue').then(function (j) { Q.ans = j; evaluate(); }, function () { /* keep the last good answer */ });
  }

  // ---- the side bar row and the panel ----
  function row(nav) {
    if (!on()) return '';
    var n = items().length, amber = helperWaits();
    return '<div class="ni q-row' + (Q.open ? ' act' : '') + (amber ? ' q-amber' : '') + '" data-q="toggle" role="button" tabindex="0">' +
      U.ico(ICON_QUEUE) + 'Your turn<span class="cnt">' + (amber ? '<span class="dot attn"></span>' : '') + (n ? n : '') + '</span></div>';
  }
  // A scoring line that needs this person's view is answered right here (App.judgeCards): the line, the crew's check with its
  // proof when there is one, Yes / No / Unsure and their own words; Confirm drafts the same judgment and signs it by the
  // person's own signing path, so it is the same signed Judgment as before.
  function lineOf(id) {
    var f = null;
    items().forEach(function (i) { if (i.kind === 'judgment' && i.line && i.line.id === id) f = i.line; });
    return f;
  }
  function cards() {
    if (!Q.jc) Q.jc = App.judgeCards({ lines: function () { return items().filter(function (i) { return i.kind === 'judgment' && i.line; }).map(function (i) { return i.line; }); },
                                       redraw: App.redraw, refresh: function () { return refresh(); }, fold: true });
    return Q.jc;
  }
  function checkHtml(l) {   // the crew's check on the line, in its own words, with the proof behind "Show proof"
    var c = l.check, f = l.facts, h = '';
    if (c) {
      h += '<div class="qi-ck s12"><b>The crew checked it.</b> ' + (c.unreadable ? 'The check could not be read.' : esc(c.given) + ' of ' + esc(l.points) + ' points. ') +
        (c.found ? 'Found: ' + esc(c.found) : '') + '</div>';
      if (c.proof) h += U.proofHtml('qck:' + l.id, [['Proof', esc(c.proof)]]);
    } else if (f) {
      h += '<div class="qi-ck s12"><b>The crew listed the facts.</b> ' + esc(f.summary || f.title || '') + '</div>';
    }
    return h;
  }
  function judgmentHtml(i) {
    var l = i.line;
    return '<div class="qi qi-j" data-item="' + esc(i.id) + '"><div class="qi-w s12 t2">' + esc(i.why) + '</div>' + checkHtml(l) + cards().card(l) +
      '<div class="acts qi-a"><span class="btn sm ghost" data-q="leave" data-id="' + esc(i.id) + '">Not yet</span></div></div>';
  }
  function itemHtml(i) {
    if (i.kind === 'judgment' && i.line) return judgmentHtml(i);
    return '<div class="qi" data-item="' + esc(i.id) + '"><div class="qi-t">' + esc(i.title) + '</div>' +
      '<div class="qi-w s12 t2">' + esc(i.why) + '</div>' +
      (i.helper_waiting && i.kind !== 'ask' ? '<div class="qi-h s12"><span class="dot attn"></span> A helper is waiting for this.</div>' : '') +
      '<div class="acts qi-a"><span class="btn sm" data-q="go" data-go="' + esc(i.opens) + '" data-id="' + esc(i.id) + '">' + esc(OPEN_WORD[i.kind] || 'Open') + '</span>' +
      '<span class="btn sm ghost" data-q="leave" data-id="' + esc(i.id) + '">' + esc(LEAVE_WORD[i.kind] || 'Leave it') + '</span></div></div>';
  }
  function panelHtml() {
    var list = shown(), c = Q.ans.counts || {};
    var h = '<div class="qp" role="region" aria-label="Your turn"><div class="qp-h"><b>Your turn</b><span class="t3 s12">' +
      esc(Q.heading || (list.length ? 'Everything waiting for you' : '')) + '</span><span class="grow"></span>' +
      '<span class="btn sm ghost" data-q="close">Close</span></div><div class="qp-l">';
    h += list.length ? list.map(itemHtml).join('') : '<div class="qi-none t2">Nothing is waiting for you.</div>';
    h += '</div><div class="qp-f s12 t3">' + esc((c.asked || 0) + ' asked, ' + (c.answered || 0) + ' answered' +
      (c.dismissed ? ', ' + c.dismissed + ' left alone' : '')) + '</div></div>';
    return h;
  }
  function draw(el, ctx) {   // called by every draw of the frame; `ctx` names the route
    if (!el) return;
    if (on() && ctx && ctx.route === 'new' && ctx.params && ctx.params[0] === 'crew' && ctx.params[1] && ctx.params[2] != null) {
      var id = 'suggestion:' + ctx.params[1] + ':' + ctx.params[2];   // the person opened a suggested change
      if (!Q.opened[id] && items().some(function (i) { return i.id === id; })) { Q.opened[id] = true; send({ opened: id }); }
    }
    var html = on() && Q.open && Q.ans ? panelHtml() : '';
    if (App.keepJudgeFocus) App.keepJudgeFocus(el, function () { U.setHtml(el, html); }); else U.setHtml(el, html);   // typing in an answer box keeps its focus
  }

  function close() {
    Q.open = false; Q.filter = null; Q.heading = ''; Q.pinned = false;
    send({});   // the person has looked: the time is kept, and the items on the list are counted as asked
    App.redraw();
  }
  function onClick(e) {
    var n = e.target && e.target.closest ? e.target.closest('[data-q]') : null;
    if (!n || !on()) return;
    var a = n.getAttribute('data-q');
    if (a === 'toggle') {
      if (Q.open) close(); else { Q.open = true; Q.filter = null; Q.heading = ''; Q.pinned = false; App.redraw(); }
    } else if (a === 'close') close();
    else if (a === 'go') {
      var opened = n.getAttribute('data-id');   // making a change for a "same thing" card answers it: the card leaves
      if (opened && items().some(function (i) { return i.id === opened && i.kind === 'same-thing'; })) send({ opened: opened });
      Q.open = false; Q.filter = null; Q.heading = ''; Q.pinned = false; App.redraw();
    } else if (a === 'leave') send({ dismiss: n.getAttribute('data-id') });
  }
  function inPanel(e) { return !!(e.target && e.target.closest && e.target.closest('.qp')); }
  document.addEventListener('click', function (e) {   // the answer cards' own controls, inside this panel only
    if (on() && Q.jc && inPanel(e)) Q.jc.click(e);
  });
  document.addEventListener('input', function (e) {
    if (on() && Q.jc && inPanel(e)) Q.jc.input(e);
  });
  document.addEventListener('click', onClick);

  function show(id) {   // open the panel on the one waiting thing (Event's "answer it in Talk" link comes here)
    if (!on()) return false;
    var hit = items().filter(function (i) { return i.kind === 'judgment' && i.line && i.line.id === id; })[0];
    Q.open = true; Q.filter = hit ? { ids: [hit.id] } : null; Q.heading = hit ? 'Waiting for your view' : ''; Q.pinned = !!hit;
    App.redraw();
    return !!hit;
  }

  App.queue = { row: row, draw: draw, refresh: refresh, moment: moment, show: show, state: function () { return Q; } };
})();
