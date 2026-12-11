// The Event screen (docs/event-screen.md): the hackathon's event at the top of the record. It shows the deadline,
// each scoring line with its points and what answers it, and each required submission item with the demo steps
// that show it, all in the page's own words; lets a person paste the page, check the lines against it and sign the
// event with their passkey; and mark which part answers which scoring line and which demo step shows which item.
// It reads GET /api/event and GET /api/assistant and writes through POST /api/event/suggest (answered at once; the
// screen asks GET /api/event/suggest/<id> until the suggestion is ready), /api/event/drafts and /api/answers/drafts,
// then App.signDraft. With the research switch on it also reads GET /api/research and shows the crew judge's drafted
// marks for the idea (unsigned, each with a checkmark, one Confirm). Text from the graph or the page is set as text, never as markup.
// A classic script that registers with window.App.
(function () {
  'use strict';

  var U = App.util, pointerMode = U.pointerMode, onPointer = U.onPointer, onAnyKey = U.onAnyKey;
  var esc = U.esc, ico = U.ico, ICON = U.ICON, plural = U.plural, personName = U.personName;

  var SUGGEST_EVERY_MS = 1500;      // a suggestion being written is asked about this often
  var EVERY_MS = 3000;              // the event answer is read again this often while the screen is shown
  var MAX_SOURCES = 5, MAX_LINES = 30, MAX_ITEMS = 30, MAX_MARKS = 100;   // the limits docs/event.md gives
  var PASTE_MAX = 60000, WORDS_MAX = 2000, NAME_MAX = 200;                // and docs/assistant.md
  var KEYS = 'abcde';
  var BOX = '\u2610';
  var MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  var SPIN = '<svg class="ico ev-spin" width="14" height="14" viewBox="0 0 14 14" fill="none"><circle cx="7" cy="7" r="5" stroke="currentColor" ' +
    'stroke-opacity=".25" stroke-width="1.6"/><path d="M7 2a5 5 0 0 1 5 5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>';

  var S = null;          // the shown screen's state; null when it is not shown
  var listeners = null;

  function fresh() {
    return { ans: null, loaded: false, idea: null, watch: null, ctx: null, mode: 'read', key: false,
      ed: null, mk: null, seeOpen: false, nextKey: 1,
      cd: null, cdTimer: null,   // the countdown's anchor ({left, at}: the server's seconds_left and the monotonic reading it came with) and its pending tick
      research: null, rw: null,   // GET /api/research's last answer and its watch (only with the research switch on)
      queue: null, qw: null,      // GET /api/queue's last answer and its watch: this person's own waiting scoring lines (with the research switch on)
      cm: { off: {}, busy: false, foot: null, passkey: false, done: false } };   // the crew's drafted marks: the unticked, a call running, a plain line
  }

  // ---- small helpers ----
  function pad(n) { return (n < 10 ? '0' : '') + n; }
  function when(iso) {   // "28 Nov, 11:02" in the browser's own time zone, as the other screens write a record's time
    var t = Date.parse(iso);
    if (isNaN(t)) return '';
    var d = new Date(t);
    return d.getDate() + ' ' + MONTHS[d.getMonth()] + ', ' + pad(d.getHours()) + ':' + pad(d.getMinutes());
  }
  function readDate(d) {   // "2026-11-27" as "27 Nov"
    var m = /^\d{4}-(\d\d)-(\d\d)$/.exec(String(d == null ? '' : d));
    return m && MONTHS[+m[1] - 1] ? (+m[2]) + ' ' + MONTHS[+m[1] - 1] : String(d == null ? '' : d);
  }
  function mine(iso) {   // "Dec 11, 2026 @ 6:00pm PST": a deadline the way the event page writes it, in the browser's own time zone
    var t = Date.parse(iso);
    if (isNaN(t)) return '';
    var d = new Date(t), h = d.getHours() % 12 || 12;
    var zone = '';
    try {
      var parts = new Intl.DateTimeFormat('en-US', { timeZoneName: 'short' }).formatToParts(d);
      parts.forEach(function (p) { if (p.type === 'timeZoneName') zone = p.value; });
    } catch (e) { /* no zone name: the time stands alone */ }
    return MONTHS[d.getMonth()] + ' ' + d.getDate() + ', ' + d.getFullYear() + ' @ ' + h + ':' + pad(d.getMinutes()) + (d.getHours() < 12 ? 'am' : 'pm') + (zone ? ' ' + zone : '');
  }
  // The white space eventtext.normal folds: Python's str.split() set (not JavaScript's \s, which has U+FEFF and
  // lacks U+001C to U+001F and U+0085).
  var WS = '\\t\\n\\v\\f\\r\\u001c-\\u001f \\u0085\\u00a0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000';
  var WS_RUN = new RegExp('[' + WS + ']+'), WS_LEAD = new RegExp('^[' + WS + ']+'), WS_TRAIL = new RegExp('[' + WS + ']+$');
  var INVISIBLE = /[\p{Cc}\p{Cf}]/u;   // a name may hold none (eventtext.name_ok)
  function localTimes(t) {   // a UTC time inside a server line is shown as the person's own time
    return String(t == null ? '' : t).replace(/\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ/g, function (m) { return when(m) || m; });
  }
  function oneLine(t) { return String(t == null ? '' : t).replace(/[\u0000-\u001f\u007f\u0085\u2028\u2029]+/g, ' '); }
  function normal(t) { return String(t == null ? '' : t).split(WS_RUN).filter(Boolean).join(' '); }
  function cleanItem(t) {   // a leading checklist box and the white space after it are dropped
    t = String(t == null ? '' : t).replace(WS_LEAD, '');
    if (t.charAt(0) === BOX) t = t.slice(1);
    return t.replace(WS_LEAD, '').replace(WS_TRAIL, '');
  }
  function found(paste, words) {   // the words, once normal, are not empty and occur in the normal paste
    var w = normal(words);
    return w !== '' && normal(paste).indexOf(w) >= 0;
  }
  function pointsIn(words) {   // the whole numbers in the words (not one inside a decimal such as 2.5)
    var out = [], re = /(^|[^\d.])(\d+)(?!\d|\.\d)/g, m;
    var t = String(words || '');
    while ((m = re.exec(t)) !== null) { out.push(parseInt(m[2], 10)); re.lastIndex = m.index + m[1].length + m[2].length; }
    return out;
  }
  function today() {
    var d = new Date();
    return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate());
  }
  function refusal(r) {   // a server refusal as one plain line
    var b = r && r.body;
    if (b && (b.reason || b.headline)) return String(b.reason || b.headline);
    return 'The server answered ' + (r ? r.status : 'nothing') + '.';
  }
  function ev() { return S && S.ans && S.ans.event ? S.ans.event : null; }
  function signer() { return (S && S.ans && S.ans.person) || (S && S.ctx && S.ctx.person) || null; }
  function utcOk(t) { return /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/.test(t) && !isNaN(Date.parse(t)); }
  function bar(html) { return '<div class="acts ev-bar">' + html + '</div>'; }
  function btn(label, action, extra, cls) {
    return '<span class="btn ' + (cls || '') + '"' + (/(^| )off( |$)/.test(cls || '') ? ' aria-disabled="true"' : '') + ' data-ev="' + action + '"' + (extra || '') + '>' + label + '</span>';
  }

  // ---- the read view ----
  var ITEM_STATE = [[/worked/i, 'worked'], [/never run/i, 'never run'], [/run it again/i, 'run again'], [/broken by a cut/i, 'broken by a cut'], [/broken \(test failed\)/i, 'test failed']];   // the last is the state with the switch demo_tests on
  function andList(a) { return a.length <= 1 ? (a[0] || '') : a.slice(0, -1).join(', ') + ' and ' + a[a.length - 1]; }
  function notCounting(r) {   // a mark that does not count, with the server's reason
    return (r.not_counting || []).map(function (n) {
      return '<div class="ev-det t3">A mark on “' + esc(n.title) + '” does not count: ' + esc(localTimes(n.why)) + '.</div>';
    }).join('');
  }
  function itemStatus(it) {   // a short status for a required item: what shows it and how that step stands
    var by = it.shown_by || [];
    if (!by.length) return ['Not shown yet', true];
    var seen = [];
    by.forEach(function (s) {
      var w = ''; ITEM_STATE.forEach(function (x) { if (!w && x[0].test(String(s.state || ''))) w = x[1]; });
      if (w && seen.indexOf(w) < 0) seen.push(w);
    });
    return [(by.length === 1 ? 'A demo step' : by.length + ' demo steps') + (seen.length ? ', ' + andList(seen) : ''), false];
  }
  // The crew's check and each person's answer beside a scoring line (research switch on): found, proof and points for a
  // checked line, the facts the crew listed for a mixed one, then every person's own answer in their colour with their words.
  // The colour is never alone: the name and the answer word sit beside it.
  function besideHtml(l) {
    var sc = S.research && S.research.scorecard, w = null;
    if (!App.switchOn('research') || !sc || !Array.isArray(sc.lines)) return '';
    sc.lines.forEach(function (x) { if (x && x.id === l.id) w = x; });
    if (!w) return '';
    var h = '', c = w.check, f = w.facts;
    if (c) {
      h += '<div class="ev-ck s12"><b>The crew checked it.</b> ' + (c.unreadable ? 'The check could not be read.' : esc(c.given) + ' of ' + esc(w.points) + ' points.') +
        (c.found ? ' Found: ' + esc(c.found) : '') + '</div>' + (c.proof ? U.proofHtml('evck:' + l.id, [['Proof', esc(c.proof)]]) : '');
    } else if (w.kind === 'checkable') h += '<div class="ev-ck s12 t3">The crew has not checked this line yet.</div>';
    else if (f) h += '<div class="ev-ck s12"><b>The crew listed the facts.</b> ' + esc(f.summary || f.title || '') + '</div>';
    if (w.kind !== 'checkable') {
      var list = Array.isArray(w.answers) ? w.answers : (w.judgment ? [w.judgment] : []);
      list.forEach(function (a) {
        var who = a.by ? personName(a.by) : 'A person', n = a.by ? App.personColour(a.by) : null;
        h += '<div class="ev-pa s12">' + (n == null ? '' : '<span class="ev-pc" style="background:var(--person-' + n + ')"></span>') + '<b>' + esc(who) + '</b> ' +
          '<span class="ev-pw"><span aria-hidden="true">' + esc(U.ANSWER_MARK[a.answer] || '') + '</span> ' + esc(U.ANSWER_WORD[a.answer] || a.answer) + '</span>' +
          (a.words ? ': ' + esc(a.words) : '') + '</div>';
      });
      if (!list.length) h += '<div class="ev-pa s12 t3">No one has answered yet.</div>';
    }
    return h ? '<div class="ev-beside">' + h + '</div>' : '';
  }
  function lineHtml(l) {
    var parts = (l.answered_by || []).map(function (p) { return esc(p.title); });
    var ans = parts.length ? '<div class="ev-ans">' + andList(parts) + (parts.length === 1 ? ' answers it.' : ' answer it.') + '</div>'
      : '<div class="ev-ans ev-none">Nothing answers it.</div>';
    return '<div class="ev-row" data-line="' + esc(l.id) + '"><span class="ev-big">' + esc(l.points) + '</span><div class="ev-b">' +
      '<div class="ev-top"><span class="ev-text">' + esc(l.name) + '</span></div>' + ans +
      besideHtml(l) + notCounting(l) +   // a mark that does not count is said in the row, under what answers it; the fold holds the contest's words only
      U.foldHtml('evw:' + l.id, 'The contest’s words', '<div class="ev-words">' + esc(l.words) + '</div>') + '</div></div>';
  }
  function itemHtml(it, i) {
    var st = itemStatus(it), line = '<span class="ev-words">' + esc(it.words) + '</span><span class="ev-st' + (st[1] ? ' ev-none' : '') + '">' + esc(st[0]) + '</span>';
    var det = '';   // the fold holds what shows the item; a mark that does not count is said in the row, under the line
    if ((it.shown_by || []).length) det = '<div class="ev-det">Shown by ' + it.shown_by.map(function (s) {
      var tl = s.test && s.test.line ? ': ' + esc(oneLine(localTimes(s.test.line))) : '';   // a step's test result, in one line (never its output); the line comes from another laptop's record
      var sq = /broken \(test failed\)/i.test(String(s.state || '')) ? '<span class="dot stop ev-sq"></span>' : '';   // a square mark, not the cut's round dot
      return '\u201c' + esc(s.title) + '\u201d' + (s.state ? ', ' + sq + esc(s.state) : '') + tl;
    }).join('; ') + '.</div>';
    return '<div class="ev-row" data-item="' + esc(it.id) + '"><span class="ev-n">' + (i + 1) + '</span><div class="ev-b">' +
      (det ? U.foldHtml('evi:' + it.id, line, det) : '<div class="ev-irow">' + line + '</div>') + notCounting(it) + '</div></div>';
  }
  function readHtml() {
    var a = S.ans, e = a.event, clock = a.clock || {};
    var h = '<div class="ev-row2"><div class="ev-wrap"><div class="ev-col" id="ev-col">' +
      (S.cd ? '<div class="ev-cd" id="ev-cd" role="timer" aria-live="off"></div>' : '') +   // the countdown on the band: its words are set by the ticker, never by a redraw
      '<div class="ev-name">' + esc(e.name) + '</div>';
    h += '<div class="ev-dl">' + esc(String(clock.line || 'No deadline is set.').replace(/ \(\d{4}-\d\d-\d\dT[^)]*\)/, '')) + '</div>';
    var side = '<div class="ev-sec">Where the rules came from</div>';   // the right column: where the rules came from, the small print, what this cannot see
    (e.sources || []).forEach(function (s) {
      side += '<div class="ev-src"><span class="tag">' + esc(s.key) + '</span><span class="ev-lt">' +
        (s.address ? esc(s.address) : 'No address given') + ', read on ' + esc(readDate(s.read)) + '.</span></div>';
    });
    side += '<div class="ev-sec">About this event</div>';
    if (e.deadline_words) side += '<div class="s12 t2 ev-note">The page says: “' + esc(e.deadline_words) + '”' +
      (e.deadline && mine(e.deadline) && mine(e.deadline).toLowerCase() !== String(e.deadline_words).toLowerCase() ? ', which is ' + esc(mine(e.deadline)) + ' in your time zone' : '') + '.</div>';
    side += '<div class="s12 t3 ev-note">Made by ' + esc(personName(e.signed_by) || 'someone') + (e.at ? ' at ' + esc(when(e.at)) : '') + '.</div>';
    side += '<details class="ev-see"' + (S.seeOpen ? ' open' : '') + '><summary data-ev="see-toggle">What this cannot see</summary><div class="ev-seeb">';
    (a.cannot_see || []).forEach(function (t) { side += '<div class="ev-li"><span class="tk"><i></i></span><span class="ev-lt">' + esc(t) + '</span></div>'; });
    side += '</div></details>';
    var total = 0; (a.lines || []).forEach(function (l) { total += parseInt(l.points, 10) || 0; });
    h += '<div class="ev-sec">Scoring lines <span class="t3">out of ' + esc(total) + ' points</span></div><div class="ev-list ev-score">';
    (a.lines || []).forEach(function (l) { h += lineHtml(l); });
    h += '</div><div class="ev-sec">Required submission items <span class="t3">' + esc(plural((a.items || []).length, 'item', 'items')) + '</span></div><div class="ev-list">';
    (a.items || []).forEach(function (it, i) { h += itemHtml(it, i); });
    h += '</div>' + crewMarksHtml() + writeUpHtml();
    if (!signer()) h += '<div class="note ev-warn">No one is set to confirm changes on this laptop, so nothing here can be confirmed. <span class="lk ev-link" data-go="' + App.changeHref('') + '">Open ' + App.changeIn() + '</span></div>';   // stand-in words (picks page)
    return h + slotHtml() + '</div></div><aside class="ev-side">' + side + '</aside></div>';
  }

  function emptyHtml() {
    return '<div class="ev-wrap"><div class="ev-col"><div class="ev-empty"><div class="emptyst"><span class="ic">' + ico(ICON.event) + '</span>' +
      '<b style="color:var(--text)">No event is set yet</b>' +
      '<span class="s12">The event is the hackathon this work is for: its deadline, its scoring lines with their points and the items a submission must have, ' +
      'copied word for word from the hackathon\u2019s own page and confirmed with your passkey. Once it is confirmed, this page says what answers each line and what shows each item.</span>' +
      '<div class="acts" style="gap:8px">' + btn('Set the event', 'start-edit', '', 'pri') + '</div></div></div>' + slotHtml() + '</div></div>';
  }

  // ---- Demo's content as a section (the switch tabs_seven): Demo keeps its own element and this slot receives it after each draw ----
  function demoSec() { return App.switchOn('tabs_seven') && App.demoSection ? App.demoSection : null; }
  function slotHtml() { return demoSec() ? '<div class="ev-demo" id="ev-demo-slot"></div>' : ''; }
  function attachSection(el, ctx) {
    var sec = demoSec();
    if (!sec) { if (S.sec) { App.demoSection.unmount(); S.sec = false; } return; }
    var slot = el.querySelector ? el.querySelector('#ev-demo-slot') : null;
    if (!S.sec) { sec.mount(slot, ctx); S.sec = true; }
    sec.draw(slot, ctx, { noSignerShown: S.mode === 'read' && !!ev() && !signer() });   // Event's own "No one is set" note stands in for the section's
  }
  function revealSection(el, ctx) {   // opened from #/demo: the section scrolls into view once
    var sec = demoSec(), slot = sec && el.querySelector ? el.querySelector('#ev-demo-slot') : null;
    if (!slot || (ctx.section !== 'demo' && !S.wantDemo)) { S.revealed = false; return; }
    if (!S.revealed && sec.ready() && slot.scrollIntoView) { slot.scrollIntoView({ block: 'start' }); S.revealed = true; S.wantDemo = false; }
  }

  // ---- the event editor ----
  function blankLine(source) { return { key: S.nextKey++, id: null, source: source, name: '', points: '', words: '', kind: '', orig: null }; }
  function blankItem(source) { return { key: S.nextKey++, id: null, source: source, words: '', orig: null }; }
  function nextSourceKey(ed) {
    for (var i = 0; i < KEYS.length; i++) if (!ed.sources.some(function (s) { return s.key === KEYS.charAt(i); })) return KEYS.charAt(i);
    return null;
  }
  function blankSource(ed) { return { key: nextSourceKey(ed), address: '', read: today(), paste: '', sha256: null, busy: false, from: null }; }

  // ---- the scoring lines' tags (research switch on): checkable, judgment or mixed ----
  var KINDS = [['checkable', 'Checkable', 'Facts the AI can check with proof.'], ['judgment', 'Judgment', 'Taste: the team decides.'],
    ['mixed', 'Mixed', 'The AI lists the facts, the team judges.']];
  function kindName(k) { var f = ''; KINDS.forEach(function (x) { if (x[0] === k) f = x[1]; }); return f; }
  function kindOk(k) { return KINDS.some(function (x) { return x[0] === k; }); }
  function kindOf(l) {   // what the signed event or the research answer says about this line; '' when nothing was chosen
    if (!App.switchOn('research')) return '';
    var a = S.ans, m = a && a.line_kinds, k = m && !Array.isArray(m) && l.id ? m[l.id] : '';
    if (!kindOk(k)) k = kindOk(l.kind) && l.tagged !== false ? l.kind : '';
    if (!kindOk(k) && S.research && S.research.scorecard && Array.isArray(S.research.scorecard.lines)) {
      S.research.scorecard.lines.forEach(function (x) { if (x && x.id === l.id && x.tagged === true && kindOk(x.kind)) k = x.kind; });
    }
    return kindOk(k) ? k : '';
  }
  function kindsPayload() {   // {line id: kind} for the chosen lines that keep their id; null when there is none to send
    var out = {}, n = 0;
    if (!App.switchOn('research')) return null;
    S.ed.lines.forEach(function (l) { if (kindOk(l.kind) && l.id && !lineChanged(l)) { out[l.id] = l.kind; n++; } });
    return n ? out : null;
  }
  function kindsHtml(l) {
    var h = '<div class="ev-kinds" role="radiogroup" aria-label="What kind of line this is">';
    KINDS.forEach(function (k) {
      var on = l.kind === k[0];
      h += '<span class="btn sm ev-kind' + (on ? ' on' : '') + '" role="radio" aria-checked="' + on + '" data-ev="ln-kind" data-key="' + l.key + '" data-kind="' + k[0] + '" title="' + esc(k[2]) + '">' +
        (on ? '<span aria-hidden="true">\u2713</span>' : '') + k[1] + '</span>';
    });
    return h + '</div>';
  }

  function openEditor(blank) {
    var e = blank ? null : ev();
    var ed = { sources: [], lines: [], items: [], name: '', words: '', utc: '', draft: null, busy: false, foot: null, left: [], passkey: false };
    if (e) {
      ed.name = e.name; ed.words = e.deadline_words || ''; ed.utc = e.deadline || '';
      (e.sources || []).forEach(function (s) {
        var kept = s.saved !== false;   // an answer that says nothing about it is read as saved
        ed.sources.push({ key: s.key, address: s.address || '', read: s.read, paste: kept ? null : '', sha256: kept ? s.sha256 : null, busy: false, unsaved: !kept });
      });
      (S.ans.lines || []).forEach(function (l) {
        ed.lines.push({ key: S.nextKey++, id: l.id, source: l.source, name: l.name, points: String(l.points), words: l.words, kind: kindOf(l),
          orig: [l.source, l.name, String(l.points), l.words] });
      });
      (S.ans.items || []).forEach(function (it) {
        ed.items.push({ key: S.nextKey++, id: it.id, source: it.source, words: it.words, orig: [it.source, it.words] });
      });
    }
    if (!ed.sources.length) ed.sources.push({ key: 'a', address: '', read: today(), paste: '', sha256: null, busy: false });
    S.ed = ed; S.mk = null; S.mode = 'edit';
    render();
  }

  function sourceOf(ed, key) { var f = null; ed.sources.forEach(function (s) { if (s.key === key) f = s; }); return f; }
  function lineByKey(k) { var f = null; S.ed.lines.forEach(function (x) { if (String(x.key) === String(k)) f = x; }); return f; }
  function itemByKey(k) { var f = null; S.ed.items.forEach(function (x) { if (String(x.key) === String(k)) f = x; }); return f; }
  function srcByKey(k) { return sourceOf(S.ed, k); }

  // What is wrong with a row, as one plain line, or '' (the server's check is the one that counts).
  function lineProblem(ed, l) {
    var s = sourceOf(ed, l.source);
    if (!s) return 'Pick the page this line is from.';
    if (l.words.trim() === '') return '';
    if (s.paste !== null && s.paste !== '' && !found(s.paste, l.words)) return 'Not in the page.';
    if (l.name.trim() !== '' && normal(l.words).indexOf(normal(l.name)) < 0) return 'The name is not inside the line\u2019s words.';
    if (l.points.trim() !== '' && !/^[1-9]\d{0,3}$/.test(l.points.trim())) return 'The points are a whole number from 1 to 1000.';
    if (/^[1-9]\d{0,3}$/.test(l.points.trim()) && pointsIn(l.words).indexOf(parseInt(l.points, 10)) < 0) return 'The points are not a number in the line\u2019s words.';
    return '';
  }
  function itemProblem(ed, it) {
    var s = sourceOf(ed, it.source);
    if (!s) return 'Pick the page this item is from.';
    var w = cleanItem(it.words);
    if (w === '') return '';
    if (s.paste !== null && s.paste !== '' && !found(s.paste, w)) return 'Not in the page.';
    return '';
  }
  function usedBy(ed, key) {
    return ed.lines.some(function (l) { return l.source === key; }) || ed.items.some(function (i) { return i.source === key; });
  }
  function lineChanged(l) { return !!l.id && (l.orig[0] !== l.source || l.orig[1] !== l.name || l.orig[2] !== l.points || l.orig[3] !== l.words); }
  function itemChanged(i) { return !!i.id && (i.orig[0] !== i.source || i.orig[1] !== i.words); }

  function problem() {   // the first thing in the way of reviewing, as one plain line, or null
    var ed = S.ed;
    if (ed.name.trim() === '') return 'The event has no name yet. Copy it from the page.';
    if (ed.name.length > NAME_MAX) return 'The name is longer than ' + NAME_MAX + ' characters.';
    if (INVISIBLE.test(ed.name)) return 'The name has a character that cannot be seen. Copy it from the page again.';
    var i;
    for (i = 0; i < ed.sources.length; i++) {
      var s = ed.sources[i];
      if (s.paste !== null && s.paste.trim() === '') return 'Page ' + s.key + ' has nothing pasted.';
      if (s.paste !== null && s.paste.length > PASTE_MAX) return 'Page ' + s.key + ' is longer than ' + PASTE_MAX + ' characters.';
      if (!/^\d{4}-\d\d-\d\d$/.test(s.read) || isNaN(Date.parse(s.read))) return 'The date page ' + s.key + ' was read is like 2026-12-03.';
    }
    if (ed.lines.length > MAX_LINES) return 'An event has at most ' + MAX_LINES + ' scoring lines.';
    if (ed.items.length > MAX_ITEMS) return 'An event has at most ' + MAX_ITEMS + ' required items.';
    for (i = 0; i < ed.lines.length; i++) {
      var l = ed.lines[i];
      if (l.words.trim() === '' || l.name.trim() === '' || l.points.trim() === '') return 'Scoring line ' + (i + 1) + ' needs its words, its name and its points.';
      if (l.words.length > WORDS_MAX) return 'Scoring line ' + (i + 1) + ' is longer than ' + WORDS_MAX + ' characters.';
      if (INVISIBLE.test(l.name)) return 'Scoring line ' + (i + 1) + ': the name has a character that cannot be seen. Copy it from the page again.';
      var p = lineProblem(ed, l);
      if (p) return 'Scoring line ' + (i + 1) + ': ' + p;
    }
    for (i = 0; i < ed.items.length; i++) {
      var it = ed.items[i];
      if (cleanItem(it.words) === '') return 'Required item ' + (i + 1) + ' has no words yet.';
      if (it.words.length > WORDS_MAX) return 'Required item ' + (i + 1) + ' is longer than ' + WORDS_MAX + ' characters.';
      var q = itemProblem(ed, it);
      if (q) return 'Required item ' + (i + 1) + ': ' + q;
    }
    if (ed.words.trim() === '' && ed.utc.trim() !== '') return 'A deadline needs the page\u2019s words for it. Copy them from the page.';
    if (ed.utc.trim() !== '' && !utcOk(ed.utc.trim())) return 'The UTC time is like 2026-12-12T02:00:00Z.';
    return null;
  }

  function payload() {   // the draft as POST /api/event/drafts takes it; a changed row has no id
    var ed = S.ed;
    var out = {
      name: ed.name.trim(), deadline_words: normal(ed.words), deadline: ed.utc.trim(),
      sources: ed.sources.map(function (s) {
        var o = { key: s.key, address: s.address.trim(), read: s.read };
        if (s.paste !== null) o.paste = s.paste; else o.sha256 = s.sha256;
        return o;
      }),
      lines: ed.lines.map(function (l) {
        var o = { source: l.source, name: l.name.trim(), points: l.points.trim(), words: l.words.trim() };
        if (l.id && !lineChanged(l)) o.id = l.id;
        if (App.switchOn('research') && kindOk(l.kind)) o.kind = l.kind;   // every chosen line carries its kind, new and changed ones too
        return o;
      }),
      items: ed.items.map(function (i) {
        var o = { source: i.source, words: cleanItem(i.words) };
        if (i.id && !itemChanged(i)) o.id = i.id;
        return o;
      })
    };
    var kinds = kindsPayload();
    if (kinds) out.line_kinds = kinds;
    return out;
  }

  function review() {
    var ed = S && S.ed;
    if (!ed || ed.busy) return;
    var why = problem();
    if (why) { ed.foot = why; render(); return; }
    ed.busy = true; ed.foot = null;
    render();
    App.post('/api/event/drafts', payload()).then(function (r) {
      if (r.status === 201 && r.body && r.body.id && typeof r.body.statement === 'string') {
        ed.draft = { id: r.body.id, statement: r.body.statement }; S.mode = 'review';
      } else ed.foot = refusal(r);
    }, function () { ed.foot = 'The server could not be reached.'; })
      .then(function () { ed.busy = false; if (S && S.ed === ed) render(); });
  }

  function fillFrom(ed, key, b) {   // the suggestion's rows join the editor's; a row already there is skipped
    ed.lines = ed.lines.filter(function (l) { return l.words.trim() !== '' || l.name.trim() !== '' || l.points.trim() !== ''; });
    ed.items = ed.items.filter(function (i) { return i.words.trim() !== ''; });
    if (ed.name.trim() === '' && b.name) ed.name = b.name;
    if (ed.words.trim() === '' && b.deadline) { ed.words = b.deadline.words; ed.utc = b.deadline.utc || ''; }
    (b.lines || []).forEach(function (l) {
      if (ed.lines.some(function (x) { return x.source === key && normal(x.words) === normal(l.words); })) return;
      if (ed.lines.length < MAX_LINES) ed.lines.push({ key: S.nextKey++, id: null, source: key, name: l.name, points: String(l.points), words: l.words,
        kind: App.switchOn('research') && kindOk(l.kind) ? l.kind : '', orig: null });
    });
    (b.items || []).forEach(function (i) {
      if (ed.items.some(function (x) { return x.source === key && cleanItem(x.words) === i.words; })) return;
      if (ed.items.length < MAX_ITEMS) ed.items.push({ key: S.nextKey++, id: null, source: key, words: i.words, orig: null });
    });
    ed.left = b.left_out || [];
    ed.foot = 'The assistant\u2019s lines are filled in below. Check each one against the page before you confirm.';
  }

  function suggest(key) {
    var ed = S && S.ed, s = ed && srcByKey(key);
    if (!s || s.busy || s.paste === null || s.paste.trim() === '') return;
    s.busy = true; ed.foot = null;
    render();
    function done() { s.busy = false; if (S && S.ed === ed) render(); }
    // the server answers at once with an id, then the suggestion is asked for until it is written
    function ask(id) {
      if (!S || S.ed !== ed) { s.busy = false; return; }
      App.get('/api/event/suggest/' + encodeURIComponent(id)).then(function (b) {
        if (!S || S.ed !== ed) { s.busy = false; return; }
        if (b && b.status === 'writing') { setTimeout(function () { ask(id); }, SUGGEST_EVERY_MS); return; }
        if (b && b.ok && b.status === 'ready') fillFrom(ed, key, b);
        else ed.foot = b && b.status === 'failed' && b.reason ? String(b.reason) : 'The suggestion could not be read.';
        done();
      }, function (e) { ed.foot = String(e && e.message || '') || 'The server could not be reached.'; done(); });
    }
    App.post('/api/event/suggest', { source: key, paste: s.paste }).then(function (r) {
      var b = r.body;
      if (r.status !== 202 || !b || !b.ok || !b.id) { ed.foot = refusal(r); done(); return; }
      ask(b.id);
    }, function () { ed.foot = 'The server could not be reached.'; done(); });
  }

  function parseEvent(text) {   // the statement read back, or null
    var o = null;
    try { o = JSON.parse(text); } catch (e) { return null; }
    if (!o || o.what !== 'event' || !Array.isArray(o.lines) || !Array.isArray(o.items) || !Array.isArray(o.sources)) return null;
    function cut(s, n) {
      var parts = [], rest = String(s);
      for (var i = 0; i < n; i++) { var at = rest.indexOf('|'); parts.push(rest.slice(0, at)); rest = rest.slice(at + 1); }
      parts.push(rest);
      return parts;
    }
    return { person: o.person, name: o.name, deadline: o.deadline, words: o.deadline_words, replaces: o.replaces,
      sources: o.sources.map(function (s) { var p = cut(s, 3); return { key: p[0], read: p[1], sha: p[2], address: p[3] }; }),
      lines: o.lines.map(function (s) { var p = cut(s, 4); return { id: p[0], source: p[1], points: p[2], name: p[3], words: p[4] }; }),
      kinds: (function () {   // "<line id>|<kind>", the kind after the last bar
        var m = {};
        (Array.isArray(o.line_kinds) ? o.line_kinds : []).forEach(function (s) { var at = String(s).lastIndexOf('|'); if (at > 0) m[String(s).slice(0, at)] = String(s).slice(at + 1); });
        return m;
      })(),
      items: o.items.map(function (s) { var p = cut(s, 2); return { id: p[0], source: p[1], words: p[2] }; }) };
  }

  function signEvent() {
    var ed = S && S.ed;
    if (!ed || !ed.draft || ed.busy || !parseEvent(ed.draft.statement)) return;
    ed.busy = true; ed.foot = null;
    render();
    App.signDraft(ed.draft.id, ed.draft.statement).then(function (res) {
      ed.busy = false;
      if (res.ok) { S.ed = null; S.mode = 'read'; refresh(); }
      else if (res.passkey) ed.passkey = true;
      else ed.foot = res.reason;
      if (S) render();
    });
  }

  function sourceBlock(ed, s) {
    var h = '<div class="ev-source" data-source="' + esc(s.key) + '"><div class="ev-sh"><span class="tag">' + esc(s.key) + '</span>' +
      '<span class="s12 t2">Page ' + esc(s.key) + '</span><span class="grow"></span>';
    if (ed.sources.length > 1 && !usedBy(ed, s.key)) h += btn('Remove this page', 'src-rm', ' data-key="' + esc(s.key) + '"', 'sm ghost');
    h += '</div>';
    if (s.paste === null) {
      h += '<div class="s12 t2 ev-note">This page is saved on this laptop (read ' + esc(readDate(s.read)) + '). Lines from it are checked by the server when you press Review and confirm.</div>' +
        '<div class="acts">' + btn('Paste this page again', 'src-repaste', ' data-key="' + esc(s.key) + '"', 'sm') + '</div>';
    } else {
      if (s.unsaved && s.paste.trim() === '') h += '<div class="s12 t2 ev-note">This page is not saved on this laptop; paste it again to check new lines.</div>';
      h += '<textarea class="ev-in ev-paste" rows="4" data-f="paste:' + esc(s.key) + '" placeholder="Paste the hackathon\u2019s page here" maxlength="' + PASTE_MAX + '">' + esc(s.paste) + '</textarea>';
    }
    h += '<div class="ev-two"><label class="s12 t2">Address<input class="ev-in" type="text" data-f="address:' + esc(s.key) + '" value="' + esc(s.address) +
      '" placeholder="https://\u2026" maxlength="500"></label><label class="s12 t2">Date read<input class="ev-in" type="text" data-f="read:' + esc(s.key) + '" value="' + esc(s.read) + '" placeholder="2026-12-03"></label></div>';
    if (S.key && s.paste !== null) {
      h += '<div class="acts">' + btn((s.busy ? SPIN : '') + 'Suggest from this page', 'suggest', ' data-key="' + esc(s.key) + '"',
        'sm' + (s.busy || s.paste.trim() === '' ? ' off' : '')) + '</div>';
    }
    return h + '</div>';
  }

  function sourceSelect(ed, field, row) {
    if (ed.sources.length < 2) return '';
    return '<select class="ev-sel" data-f="' + field + ':' + row.key + '" title="Which page this is from">' + ed.sources.map(function (s) {
      return '<option value="' + esc(s.key) + '"' + (s.key === row.source ? ' selected' : '') + '>Page ' + esc(s.key) + '</option>';
    }).join('') + '</select>';
  }

  function editHtml() {
    var ed = S.ed;
    var h = '<div class="ev-wrap"><div class="ev-col" id="ev-col"><div class="ev-name">' + (ev() ? 'Correct the event' : 'Set the event') + ' <span class="tag">Draft</span></div>';
    h += '<div class="s12 t2 ev-note">Paste the hackathon\u2019s page, then copy each scoring line, each required item and the deadline from it, word for word. ' +
      'Never type a line that is not on the page: the server refuses any line it cannot find in the page you pasted. ' +
      (S.key ? 'Or press \u201cSuggest from this page\u201d and check what it fills in.' : 'Fill the rows from the page by hand.') + '</div>';
    h += '<div class="ev-sec">The page</div>' + ed.sources.map(function (s) { return sourceBlock(ed, s); }).join('');
    if (ed.sources.length < MAX_SOURCES) h += '<div class="acts ev-acts">' + btn(ico(ICON.plus) + 'Paste another page', 'src-add') + '</div>';
    h += '<div class="ev-sec">The event\u2019s name</div><input class="ev-in" type="text" data-f="name" value="' + esc(ed.name) + '" placeholder="Copy the name from the page" maxlength="' + NAME_MAX + '">';
    var nameBad = ed.name.trim() !== '' && ed.sources.every(function (s) { return s.paste !== null && s.paste.trim() !== ''; }) &&
      !ed.sources.some(function (s) { return found(s.paste, ed.name); });
    if (nameBad) h += '<div class="s12 ev-warn ev-note">Not in the page.</div>';
    h += '<div class="ev-sec">The deadline</div><div class="ev-two"><label class="s12 t2">The page\u2019s words<input class="ev-in" type="text" data-f="words" value="' + esc(ed.words) +
      '" placeholder="For example: Dec 11, 2026 @ 6:00pm PST" maxlength="200"></label>' +
      '<label class="s12 t2">As a UTC time<input class="ev-in" type="text" data-f="utc" value="' + esc(ed.utc) + '" placeholder="2026-12-12T02:00:00Z"></label></div>';
    var u = ed.utc.trim();
    if (u !== '' && utcOk(u)) h += '<div class="s12 t2 ev-note">That is ' + esc(mine(u)) + ' in your time zone.</div>';
    else if (u !== '') h += '<div class="s12 ev-warn ev-note">Not a UTC time like 2026-12-12T02:00:00Z.</div>';
    else if (ed.words.trim() !== '') h += '<div class="s12 t3 ev-note">Left empty, the server reads the words (for example \u201cDec 11, 2026 @ 6:00pm PST\u201d). If it cannot read them with certainty it says so and you type the UTC time.</div>';
    h += '<div class="ev-sec">Scoring lines <span class="t3">' + esc(plural(ed.lines.length, 'line', 'lines')) + '</span></div>';
    var tagging = App.switchOn('research');
    if (tagging) h += '<div class="s12 t2 ev-note">Say what kind of line each one is. Checkable: facts the AI can check with proof. Judgment: taste, the team decides. Mixed: the AI lists the facts, the team judges. A line with no choice is treated as a judgment line.</div>';
    ed.lines.forEach(function (l, i) {
      var why = lineProblem(ed, l), changed = lineChanged(l);
      h += '<div class="ev-row ev-ed"><span class="ev-n">' + (i + 1) + '</span><div class="ev-b">' +
        '<textarea class="ev-in" rows="2" data-f="lwords:' + l.key + '" placeholder="The whole line, copied from the page" maxlength="' + WORDS_MAX + '">' + esc(l.words) + '</textarea>' +
        '<div class="ev-two"><input class="ev-in" type="text" data-f="lname:' + l.key + '" value="' + esc(l.name) + '" placeholder="Its name, a part of the words" maxlength="' + NAME_MAX + '">' +
        '<input class="ev-in ev-pt" type="text" data-f="lpoints:' + l.key + '" value="' + esc(l.points) + '" placeholder="Points"></div>' +
        (tagging ? kindsHtml(l) : '') +
        '<div class="ev-mini">' + sourceSelect(ed, 'lsource', l) + (why ? '<span class="s12 ev-warn">' + esc(why) + '</span>' :
          (l.id ? '<span class="s12 t3">' + (changed ? 'Changed: becomes a new line.' : 'Unchanged: keeps its marks.') + '</span>' : '')) +
        '<span class="grow"></span>' + btn('Move up', 'ln-up', ' data-key="' + l.key + '"', 'sm ghost' + (i === 0 ? ' off' : '')) +
        btn('Move down', 'ln-down', ' data-key="' + l.key + '"', 'sm ghost' + (i === ed.lines.length - 1 ? ' off' : '')) +
        btn('Remove', 'ln-rm', ' data-key="' + l.key + '"', 'sm ghost') + '</div></div></div>';
    });
    h += '<div class="acts ev-acts">' + btn(ico(ICON.plus) + 'Add a scoring line', 'ln-add', '', ed.lines.length >= MAX_LINES ? 'off' : '') + '</div>';
    h += '<div class="ev-sec">Required submission items <span class="t3">' + esc(plural(ed.items.length, 'item', 'items')) + '</span></div>';
    ed.items.forEach(function (it, i) {
      var why = itemProblem(ed, it), changed = itemChanged(it);
      h += '<div class="ev-row ev-ed"><span class="ev-n">' + (i + 1) + '</span><div class="ev-b">' +
        '<textarea class="ev-in" rows="2" data-f="iwords:' + it.key + '" placeholder="The item, copied from the page" maxlength="' + WORDS_MAX + '">' + esc(it.words) + '</textarea>' +
        '<div class="ev-mini">' + sourceSelect(ed, 'isource', it) + (why ? '<span class="s12 ev-warn">' + esc(why) + '</span>' :
          (it.id ? '<span class="s12 t3">' + (changed ? 'Changed: becomes a new item.' : 'Unchanged: keeps its marks.') + '</span>' : '')) +
        '<span class="grow"></span>' + btn('Move up', 'it-up', ' data-key="' + it.key + '"', 'sm ghost' + (i === 0 ? ' off' : '')) +
        btn('Move down', 'it-down', ' data-key="' + it.key + '"', 'sm ghost' + (i === ed.items.length - 1 ? ' off' : '')) +
        btn('Remove', 'it-rm', ' data-key="' + it.key + '"', 'sm ghost') + '</div></div></div>';
    });
    h += '<div class="acts ev-acts">' + btn(ico(ICON.plus) + 'Add a required item', 'it-add', '', ed.items.length >= MAX_ITEMS ? 'off' : '') + '</div>';
    if (ed.left.length) {
      h += '<div class="ev-sec">Left out by the check</div>';
      ed.left.forEach(function (x) { h += '<div class="ev-li s12 t2"><span class="tk"><i></i></span><span class="ev-lt">' + esc(x.what) + ': ' + esc(x.reason) + (x.words ? ' (\u201c' + esc(x.words) + '\u201d)' : '') + '</span></div>'; });
    }
    if (ed.foot) h += '<div class="note ev-foot' + (/filled in/.test(ed.foot) ? '' : ' ev-warn') + '">' + esc(ed.foot) + '</div>';
    h += bar(btn((ed.busy ? SPIN : '') + 'Review and confirm', 'ed-review', '', 'pri' + (ed.busy ? ' off' : '')) + btn('Cancel<kbd>Esc</kbd>', 'ed-cancel', '', 'ghost'));
    return h + '</div></div>';
  }

  function reviewHtml() {
    var ed = S.ed, st = ed.draft.statement, p = parseEvent(st);
    var h = '<div class="ev-wrap"><div class="ev-col" id="ev-col"><div class="ev-name">You are about to confirm <span class="tag">Draft</span></div>';
    if (p) {
      h += '<div class="s12 t2 ev-note"><b>' + esc(personName(p.person)) + '</b> confirms this event' + (p.replaces ? ', which replaces the one now confirmed' : '') + ':</div>';
      h += '<div class="ev-dl"><b>' + esc(p.name) + '</b></div>';
      h += '<div class="ev-note">' + (p.deadline === '' ? 'No deadline is set.' : 'Deadline: \u201c' + esc(p.words) + '\u201d, which is ' + esc(mine(p.deadline)) + ' in your time zone.') + '</div>';
      h += '<div class="ev-sec">Pages</div>' + p.sources.map(function (s) {
        return '<div class="ev-src"><span class="tag">' + esc(s.key) + '</span><span class="ev-lt" title="sha256 ' + esc(s.sha) + '">' + (s.address ? esc(s.address) : 'No address given') + ', read ' + esc(readDate(s.read)) +
          '.</span></div>'; }).join('');
      h += '<div class="ev-sec">Scoring lines</div><div class="ev-list">' + p.lines.map(function (l, i) {
        return '<div class="ev-row"><span class="ev-n">' + (i + 1) + '</span><div class="ev-b"><div class="ev-top"><span class="ev-text">' + esc(l.name) +
          '</span><span class="tag ev-pts">' + esc(l.points) + ' points</span>' + (kindOk(p.kinds[l.id]) ? '<span class="tag ev-pts">' + esc(kindName(p.kinds[l.id])) + '</span>' : '') +
          '</div><div class="ev-words">' + esc(l.words) + '</div></div></div>'; }).join('') + '</div>';
      h += '<div class="ev-sec">Required submission items</div><div class="ev-list">' + p.items.map(function (it, i) {
        return '<div class="ev-row"><span class="ev-n">' + (i + 1) + '</span><div class="ev-b"><div class="ev-words">' + esc(it.words) + '</div></div></div>'; }).join('') + '</div>';
    } else {
      h += '<div class="note ev-warn">This page could not read the statement, so nothing can be confirmed. The exact text is below.</div>';
    }
    var w = App.signWords();
    h += '<div class="s12 t2 ev-note">' + esc(w.will) + ':</div><div class="ev-code">' + esc(st) + '</div>';
    if (ed.passkey) h += '<div class="note ev-warn">' + esc(w.none) + (w.desktop || w.github ? '' : ' Make one in ' + App.changeIn() + '. <span class="lk ev-link" data-go="' + App.changeHref('') + '">Open ' + App.changeIn() + '</span>') + '</div>';   // stand-in words (picks page)
    if (ed.foot) h += '<div class="note ev-foot ev-warn">' + esc(ed.foot) + '</div>';
    h += bar(btn((ed.busy ? SPIN : '') + 'Confirm as ' + esc(personName(p ? p.person : signer() || '')), 'ed-sign', '', 'pri' + (ed.busy || !p ? ' off' : '')) +
      btn('Back<kbd>Esc</kbd>', 'ed-back', '', 'ghost' + (ed.busy ? ' off' : '')));
    return h + '</div></div>';
  }

  // ---- the marks editor ----
  function markKey(thing, target) { return thing + '|' + target; }

  function openMarks() {
    var a = S.ans;
    if (!ev()) return;
    var parts = {}, steps = {}, lines = {}, items = {}, set = {}, dropped = 0;
    (a.parts || []).forEach(function (p) { parts[p.id] = 1; });
    (a.steps || []).forEach(function (p) { steps[p.id] = 1; });
    (a.lines || []).forEach(function (l) { lines[l.id] = 1; });
    (a.items || []).forEach(function (l) { items[l.id] = 1; });
    ((a.answers && a.answers.marks) || []).forEach(function (m) {
      if ((parts[m[0]] && lines[m[1]]) || (steps[m[0]] && items[m[1]])) set[markKey(m[0], m[1])] = [m[0], m[1]]; else dropped++;
    });
    S.mk = { set: set, dropped: dropped, draft: null, busy: false, foot: null, passkey: false };
    S.ed = null; S.mode = 'marks';
    render();
  }

  function markListOf(set) {   // the marks in a set, in the order the lines and items, then the parts and steps, are shown
    var out = [], a = S.ans;
    (a.lines || []).forEach(function (l) { (a.parts || []).forEach(function (p) { if (set[markKey(p.id, l.id)]) out.push([p.id, l.id]); }); });
    (a.items || []).forEach(function (it) { (a.steps || []).forEach(function (s) { if (set[markKey(s.id, it.id)]) out.push([s.id, it.id]); }); });
    return out;
  }
  function markList() { return markListOf(S.mk.set); }   // the ticked marks

  function tick(thing, target, title) {
    var on = !!S.mk.set[markKey(thing, target)];
    return '<span class="ev-tickrow" data-ev="mk-toggle" data-thing="' + esc(thing) + '" data-target="' + esc(target) + '" role="checkbox" aria-checked="' + on + '">' +
      '<span class="ev-tick' + (on ? ' on' : '') + '"></span><span class="ev-tt">' + esc(title) + '</span></span>';
  }

  function marksHtml() {
    var a = S.ans, mk = S.mk;
    var h = '<div class="ev-wrap"><div class="ev-col" id="ev-col"><div class="ev-name">What answers what <span class="tag">Draft</span></div>';
    h += '<div class="s12 t2 ev-note">Tick the parts of the product that answer each scoring line, and the demo steps that show each required item. A mark says what you think; nothing checks that it is true.</div>';
    if (mk.dropped) h += '<div class="s12 t3 ev-note">' + esc(plural(mk.dropped, 'earlier mark', 'earlier marks')) + ' left out of the ticks because the part, step, line or item is no longer there.</div>';
    h += '<div class="ev-sec">Scoring lines</div>';
    if (!(a.parts || []).length) h += '<div class="s12 t2 ev-note">No part of the product is live yet, so there is nothing to tick. <span class="lk ev-link" data-go="' + App.changeHref('') + '">Open ' + App.changeIn() + '</span></div>';   // stand-in words (picks page)
    (a.lines || []).forEach(function (l) {
      h += '<div class="ev-row"><div class="ev-b"><div class="ev-top"><span class="ev-text">' + esc(l.name) + '</span><span class="tag ev-pts">' + esc(l.points) + ' points</span></div>' +
        '<div class="ev-ticks">' + (a.parts || []).map(function (p) { return tick(p.id, l.id, p.title); }).join('') + '</div></div></div>';
    });
    h += '<div class="ev-sec">Required submission items</div>';
    if (!(a.steps || []).length) h += '<div class="s12 t2 ev-note">The demo has no steps yet, so there is nothing to tick. ' + (demoSec() ? '<span class="lk ev-link" data-ev="mk-demo">Demo steps</span>' : '<span class="lk ev-link" data-go="#/demo">Open Demo</span>') + '</div>';   // stand-in words (picks page): with tabs_seven on the link closes the editor and scrolls to the Demo section
    (a.items || []).forEach(function (it) {
      h += '<div class="ev-row"><div class="ev-b"><div class="ev-words">' + esc(it.words) + '</div>' +
        '<div class="ev-ticks">' + (a.steps || []).map(function (s) { return tick(s.id, it.id, s.title); }).join('') + '</div></div></div>';
    });
    var n = markList().length;
    if (n > MAX_MARKS) h += '<div class="note ev-warn">An answers list holds at most ' + MAX_MARKS + ' marks.</div>';
    if (mk.foot) h += '<div class="note ev-foot ev-warn">' + esc(mk.foot) + '</div>';
    h += bar(btn((mk.busy ? SPIN : '') + 'Review and confirm', 'mk-review', '', 'pri' + (mk.busy || n > MAX_MARKS ? ' off' : '')) + btn('Cancel<kbd>Esc</kbd>', 'mk-cancel', '', 'ghost') +
      '<span class="s12 t3">' + esc(plural(n, 'mark', 'marks')) + ' ticked</span>');
    return h + '</div></div>';
  }

  function titleOf(id) {
    var a = S.ans, out = id;
    (a.parts || []).concat(a.steps || []).forEach(function (p) { if (p.id === id) out = p.title; });
    (a.lines || []).forEach(function (p) { if (p.id === id) out = p.name; });
    (a.items || []).forEach(function (p) { if (p.id === id) out = p.words; });
    (a.lines || []).concat(a.items || []).forEach(function (r) { (r.not_counting || []).forEach(function (n) { if (n.id === id && n.title) out = n.title; }); });   // a part that is cut keeps its name here
    return out;
  }

  function parseAnswers(text) {
    var o = null;
    try { o = JSON.parse(text); } catch (e) { return null; }
    if (!o || o.what !== 'answers' || !Array.isArray(o.marks)) return null;
    return { person: o.person, replaces: o.replaces, marks: o.marks.map(function (m) { var at = String(m).indexOf('|'); return [String(m).slice(0, at), String(m).slice(at + 1)]; }) };
  }

  function markBody(list) {   // the idea the screen shows goes with the marks (a copy with two ideas needs it)
    var idea = (S.ans && S.ans.idea) || S.idea, o = { marks: list };
    if (idea) o.idea = idea;
    return o;
  }

  function reviewMarks() {
    var mk = S && S.mk;
    if (!mk || mk.busy) return;
    var list = markList();
    if (list.length > MAX_MARKS) return;
    mk.busy = true; mk.foot = null;
    render();
    App.post('/api/answers/drafts', markBody(list)).then(function (r) {
      if (r.status === 201 && r.body && r.body.id && typeof r.body.statement === 'string') {
        mk.draft = { id: r.body.id, statement: r.body.statement }; S.mode = 'marks-review';
      } else mk.foot = refusal(r);
    }, function () { mk.foot = 'The server could not be reached.'; })
      .then(function () { mk.busy = false; if (S && S.mk === mk) render(); });
  }

  function signMarks() {
    var mk = S && S.mk;
    if (!mk || !mk.draft || mk.busy || !parseAnswers(mk.draft.statement)) return;
    mk.busy = true; mk.foot = null;
    render();
    App.signDraft(mk.draft.id, mk.draft.statement).then(function (res) {
      mk.busy = false;
      if (res.ok) { S.mk = null; S.mode = 'read'; refresh(); }
      else if (res.passkey) mk.passkey = true;
      else mk.foot = res.reason;
      if (S) render();
    });
  }

  function marksReviewHtml() {
    var mk = S.mk, st = mk.draft.statement, p = parseAnswers(st);
    var h = '<div class="ev-wrap"><div class="ev-col" id="ev-col"><div class="ev-name">You are about to confirm <span class="tag">Draft</span></div>';
    if (p) {
      h += '<div class="s12 t2 ev-note"><b>' + esc(personName(p.person)) + '</b> confirms ' + esc(plural(p.marks.length, 'mark', 'marks')) + (p.replaces ? ', replacing the list now confirmed' : '') + ':</div><div class="ev-list">';
      if (!p.marks.length) h += '<div class="ev-row"><div class="ev-b"><div class="ev-words">No marks: nothing answers any line and nothing shows any item.</div></div></div>';
      p.marks.forEach(function (m, i) {
        h += '<div class="ev-row"><span class="ev-n">' + (i + 1) + '</span><div class="ev-b"><div class="ev-words">\u201c' + esc(titleOf(m[0])) + '\u201d answers or shows \u201c' + esc(titleOf(m[1])) + '\u201d</div></div></div>';
      });
      h += '</div>';
    } else {
      h += '<div class="note ev-warn">This page could not read the statement, so nothing can be confirmed. The exact text is below.</div>';
    }
    var w = App.signWords();
    h += '<div class="s12 t2 ev-note">' + esc(w.will) + ':</div><div class="ev-code">' + esc(st) + '</div>';
    if (mk.passkey) h += '<div class="note ev-warn">' + esc(w.none) + (w.desktop || w.github ? '' : ' Make one in ' + App.changeIn() + '. <span class="lk ev-link" data-go="' + App.changeHref('') + '">Open ' + App.changeIn() + '</span>') + '</div>';   // stand-in words (picks page)
    if (mk.foot) h += '<div class="note ev-foot ev-warn">' + esc(mk.foot) + '</div>';
    h += bar(btn((mk.busy ? SPIN : '') + 'Confirm as ' + esc(personName(p ? p.person : signer() || '')), 'mk-sign', '', 'pri' + (mk.busy || !p ? ' off' : '')) +
      btn('Back<kbd>Esc</kbd>', 'mk-back', '', 'ghost' + (mk.busy ? ' off' : '')));
    return h + '</div></div>';
  }


  // ---- "Before the write-up": where the questions wait (research switch on) ----
  function writeUpHtml() {   // one line saying where the waiting questions are; nothing at all while the research switch is off
    var sc = S.research && S.research.scorecard;
    if (!App.switchOn('research') || S.mode !== 'read' || !sc || !Array.isArray(sc.lines)) return '';
    var asked = U.askedLines(sc);
    if (!asked.length) return '';
    var mine = S.queue && Array.isArray(S.queue.items) ? S.queue.items.filter(function (i) { return i.kind === 'judgment' && i.line; }) : null;   // this person's own waiting things
    var waiting = mine ? mine.length : asked.filter(function (l) { return l.waiting; }).length;
    var first = mine && mine.length ? mine[0].line.id : (asked.filter(function (l) { return l.waiting; })[0] || {}).id;
    var link = App.switchOn('talk') && first ? ' <span class="lk ev-link" data-go="#/talk/ask/' + esc(encodeURIComponent(first)) + '">' + (waiting === 1 ? 'Answer it' : 'Answer them') + '</span>' : '';
    return '<div class="ev-sec" id="ev-write">Before the write-up</div><div class="ev-ptr">' +   // stand-in words (picks page)
      (waiting ? esc(plural(waiting, 'question waits', 'questions wait')) + ' for you in Talk\u2019s waiting things.' + link : 'Nothing is waiting for you. Every answer is above, beside its line.') + '</div>';
  }

  // ---- the crew judge's drafted marks (docs/app-screens.md): unsigned, shown with the research switch on ----
  function fits(thing, target) {   // a part answers a scoring line, or a demo step shows a required item, in the answer on screen
    var a = S.ans, has = function (list, id) { return (list || []).some(function (x) { return x.id === id; }); };
    return (has(a.parts, thing) && has(a.lines, target)) || (has(a.steps, thing) && has(a.items, target));
  }
  function signedSet() {   // the current answers list's marks that still fit
    var set = {};
    ((S.ans.answers && S.ans.answers.marks) || []).forEach(function (m) { if (fits(m[0], m[1])) set[markKey(m[0], m[1])] = [m[0], m[1]]; });
    return set;
  }
  function leftOutMarks() {   // the current answers list's marks that no longer fit, named: Confirm does not carry them into the new list
    var out = [];
    ((S.ans.answers && S.ans.answers.marks) || []).forEach(function (m) { if (!fits(m[0], m[1])) out.push('“' + titleOf(m[0]) + '” answering or showing “' + titleOf(m[1]) + '”'); });
    return out;
  }
  // The newest report (for the idea on screen) with the marks it drafted, as { rows: [{ key, thing, target, why, fits, signed }] }, or null.
  function crewMarks() {
    if (!S || !S.ans || !App.switchOn('research') || !S.research || !Array.isArray(S.research.runs)) return null;
    var v = S.ctx && S.ctx.ver, mine = [S.ans.idea, S.idea, v && v.idea_id, v && v.idea].filter(Boolean), report = null;
    S.research.runs.forEach(function (r) {
      if (!report && r && r.report && mine.indexOf(r.idea) >= 0) report = r.report;
    });
    var marks = report && Array.isArray(report.marks) ? report.marks : [];
    var signed = signedSet(), seen = {}, rows = [];
    marks.forEach(function (m) {
      var t = m && m.thing && m.thing.id, g = m && m.target && m.target.id;
      if (!t || !g) return;
      var key = markKey(t, g);
      if (seen[key]) return;
      seen[key] = true;
      rows.push({ key: key, thing: t, target: g, tname: m.thing.name || titleOf(t), gname: m.target.name || titleOf(g), why: m.why || '',
        fits: fits(t, g), signed: !!signed[key] });
    });
    return rows.length ? { rows: rows } : null;
  }
  function ticked(row) { return row.fits && !S.cm.off[row.key]; }
  function mergedMarks(v) {   // the current answers list's marks and the ticked drafted ones, none twice
    var set = signedSet();
    v.rows.forEach(function (r) { if (ticked(r)) set[r.key] = [r.thing, r.target]; });
    return markListOf(set);
  }
  function newMarks(v) { return v.rows.filter(function (r) { return ticked(r) && !r.signed; }).length; }

  function crewMarksHtml() {
    var v = crewMarks();
    if (!v || S.mode !== 'read') return '';
    var cm = S.cm, n = newMarks(v), merged = mergedMarks(v);
    var h = '<div class="ev-sec" id="ev-crew">Marks drafted by the crew’s judge <span class="tag">Not confirmed yet</span></div>' +
      '<div class="s12 t2 ev-note">The crew’s stand-in judge drafted which part answers each scoring line and which demo step shows each required item. ' +
      'Nothing here is confirmed. Untick any mark you do not agree with, then press Confirm.</div><div class="ev-list">';
    v.rows.forEach(function (r) {
      var on = ticked(r);
      h += '<div class="ev-cm"><span class="ev-tickrow" data-ev="cm-toggle" data-key="' + esc(r.key) + '" role="checkbox" aria-checked="' + on + '"' + (r.fits ? '' : ' aria-disabled="true"') + '>' +
        '<span class="ev-tick ev-ck' + (on ? ' on' : '') + '"></span><span class="ev-tt">“' + esc(r.tname) + '” answers or shows “' + esc(r.gname) + '”</span></span>' +
        (r.why ? '<div class="ev-det ev-cwhy">' + esc(r.why) + '</div>' : '') +
        (r.signed ? '<div class="ev-det t3 ev-cwhy">Already in the confirmed list.</div>' : '') +
        (r.fits ? '' : '<div class="ev-det ev-warn ev-cwhy">This part, step, line or item is no longer there, so this mark is left out.</div>') + '</div>';
    });
    h += '</div>';
    var left = leftOutMarks();
    if (left.length) h += '<div class="s12 t3 ev-note">' + esc(plural(left.length, 'earlier mark', 'earlier marks')) + ' left out of the new list because the part, step, line or item is no longer there: ' + esc(left.join('; ')) + '.</div>';
    if (merged.length > MAX_MARKS) h += '<div class="note ev-warn">An answers list holds at most ' + MAX_MARKS + ' marks.</div>';
    if (cm.done) h += '<div class="s12 t2 ev-note">Confirmed. The ticked marks are now in the answers list.</div>';
    if (cm.passkey) { var w = App.signWords(); h += '<div class="note ev-warn">' + esc(w.none) + '</div>'; }
    if (cm.foot) h += '<div class="note ev-foot ev-warn">' + esc(cm.foot) + '</div>';
    var off = cm.busy || n === 0 || merged.length > MAX_MARKS;
    h += bar(btn((cm.busy ? SPIN : '') + 'Confirm ' + esc(plural(n, 'mark', 'marks')), 'cm-confirm', '', 'pri' + (off ? ' off' : '')) +
      (n === 0 ? '<span class="s12 t3">Nothing new is ticked.</span>' : ''));
    return h;
  }

  function confirmCrewMarks() {
    var cm = S && S.cm, v = crewMarks();
    if (!cm || !v || cm.busy || S.mode !== 'read' || newMarks(v) === 0) return;
    var list = mergedMarks(v);
    if (list.length > MAX_MARKS) return;
    cm.busy = true; cm.foot = null; cm.passkey = false; cm.done = false;
    render();
    // the same two steps as the marks editor: the draft, then the signing path every answers list takes (App.signDraft)
    App.post('/api/answers/drafts', markBody(list)).then(function (r) {
      if (!(r.status === 201 && r.body && r.body.id && typeof r.body.statement === 'string')) { cm.foot = refusal(r); return null; }
      var p = parseAnswers(r.body.statement), want = list.map(function (m) { return m[0] + '|' + m[1]; }).sort().join('\n');
      if (!p || p.marks.map(function (m) { return m[0] + '|' + m[1]; }).sort().join('\n') !== want) {
        cm.foot = 'Not confirmed: the server’s draft is not the marks shown.'; return null;
      }
      return App.signDraft(r.body.id, r.body.statement).then(function (res) {
        if (res.ok) { cm.off = {}; cm.done = true; refresh(); }
        else if (res.passkey) cm.passkey = true;
        else cm.foot = res.reason;
      });
    }, function () { cm.foot = 'The server could not be reached.'; })
      .then(function () { cm.busy = false; if (S) render(); });
  }

  // ---- drawing ----
  function answerPath() { return '/api/event' + (S && S.idea ? '?idea=' + encodeURIComponent(S.idea) : ''); }
  // ---- the countdown on the Event page's band ----
  // It counts from the server's clock: each answer's `clock.seconds_left` and a monotonic reading are kept, and the screen shows
  // seconds_left minus the time elapsed since. A new answer within a second of where the count already is keeps the count (no jump).
  function nowMs() { return typeof performance !== 'undefined' && performance.now ? performance.now() : Date.now(); }
  function secondsLeft(cd, at) { return cd.left - (at - cd.at) / 1000; }
  function span(n) {   // whole seconds as "30 hr 10 min 5 sec": hours keep counting past 24; no hours or minutes when they are 0 and nothing larger
    var h = Math.floor(n / 3600), m = Math.floor(n % 3600 / 60), sec = n % 60;
    return h > 0 ? h + ' hr ' + m + ' min ' + sec + ' sec' : m > 0 ? m + ' min ' + sec + ' sec' : sec + ' sec';
  }
  function countdownText(left) {   // time left rounds down, time already past rounds up: "1 sec left", "0 sec left", "Deadline passed 1 sec ago"
    return left >= 0 ? span(Math.floor(left)) + ' left' : 'Deadline passed ' + span(Math.ceil(-left)) + ' ago';
  }
  function anchor(j) {
    var sl = j && j.clock ? j.clock.seconds_left : null, at = nowMs();
    if (typeof sl !== 'number' || !isFinite(sl)) { S.cd = null; return; }
    if (S.cd && Math.abs(secondsLeft(S.cd, at) - sl) <= 1) return;
    S.cd = { left: sl, at: at };
  }
  function stopTimer() {
    if (S && S.cdTimer != null && typeof window !== 'undefined' && window.clearTimeout) window.clearTimeout(S.cdTimer);
    if (S) S.cdTimer = null;
  }
  function paintTimer(el) {
    var n = S && S.cd && el && el.querySelector ? el.querySelector('#ev-cd') : null, t;
    if (!n) return false;
    t = countdownText(secondsLeft(S.cd, nowMs()));
    if (n.textContent !== t) n.textContent = t;
    return true;
  }
  function tickTimer(el) {   // one timeout at a time, set for the moment the shown second changes; it touches only the timer's text
    var owner = S, left, f, wait;
    if (!owner || owner.cdTimer != null || !owner.cd) return;
    left = secondsLeft(owner.cd, nowMs());
    f = left >= 0 ? left - Math.floor(left) : Math.ceil(-left) - (-left);
    wait = Math.max(50, Math.round((f === 0 || f === 1 ? 1 : f) * 1000));
    var id = setTimeout(function () {
      if (owner.cdTimer === id) owner.cdTimer = null;
      if (S !== owner || !paintTimer(el)) return;
      tickTimer(el);
    }, wait);
    owner.cdTimer = id;
  }
  function syncTimer(el) {   // after a draw: show the countdown now and keep it ticking while the band has one
    if (!paintTimer(el)) { stopTimer(); return; }
    tickTimer(el);
  }
  function takeAnswer(j) { if (S) { S.ans = j; S.loaded = true; anchor(j); } }
  function refresh() {
    App.get(answerPath()).then(function (j) { takeAnswer(j); if (S) render(); }, function () { /* the watch asks again */ });
  }
  function startWatch(idea) {
    if (S.watch) S.watch.stop();
    S.idea = idea;
    S.watch = App.watch(answerPath(), EVERY_MS, takeAnswer);
    if (S.watch.last()) { S.ans = S.watch.last(); S.loaded = true; }
  }
  function render() { App.redraw(); }

  function html() {
    if (!S.loaded) return '';
    if (S.mode === 'edit' && S.ed) return editHtml();
    if (S.mode === 'review' && S.ed && S.ed.draft) return reviewHtml();
    if (S.mode === 'marks' && S.mk && ev()) return marksHtml();
    if (S.mode === 'marks-review' && S.mk && S.mk.draft) return marksReviewHtml();
    return ev() ? readHtml() : emptyHtml();
  }

  var CRUMB = '<div class="crumb"><span>Event</span></div><span class="grow"></span>';

  // ---- events (on the document, so the top bar is covered too) ----
  function closestOf(t, sel) { return t && t.closest ? t.closest(sel) : null; }
  function attr(n, name) { return n.getAttribute(name); }
  function move(list, row, by) {
    var i = list.indexOf(row), j = i + by;
    if (i < 0 || j < 0 || j >= list.length) return;
    list.splice(i, 1); list.splice(j, 0, row);
  }
  function leave() {   // back to the read view from the editor or the marks editor (not while a call is running)
    if (!S || (S.ed && S.ed.busy) || (S.mk && S.mk.busy)) return;
    S.ed = null; S.mk = null; S.mode = 'read'; render();
  }
  function back() {
    if (S.mode === 'review' && S.ed && !S.ed.busy) { S.mode = 'edit'; S.ed.draft = null; S.ed.foot = null; S.ed.passkey = false; render(); }
    else if (S.mode === 'marks-review' && S.mk && !S.mk.busy) { S.mode = 'marks'; S.mk.draft = null; S.mk.foot = null; S.mk.passkey = false; render(); }
  }

  function onClick(e) {
    if (!S) return;
    var n = closestOf(e.target, '[data-ev]');
    if (!n) return;
    var a = attr(n, 'data-ev'), key = attr(n, 'data-key'), ed = S.ed;
    if (a === 'start-edit') openEditor(true);
    else if (a === 'edit') openEditor(false);
    else if (a === 'marks') openMarks();
    else if (a === 'see-toggle') { S.seeOpen = !S.seeOpen; render(); }
    else if (a === 'ed-cancel' || a === 'mk-cancel') leave();
    else if (a === 'mk-demo') { if (demoSec() && S.mk && !S.mk.busy) { S.wantDemo = true; S.revealed = false; leave(); } }
    else if (a === 'ed-review') review();
    else if (a === 'ed-sign') signEvent();
    else if (a === 'mk-review') reviewMarks();
    else if (a === 'mk-sign') signMarks();
    else if (a === 'ed-back' || a === 'mk-back') back();
    else if (a === 'cm-confirm') confirmCrewMarks();
    else if (a === 'cm-toggle' && S.mode === 'read') {
      var ck = attr(n, 'data-key'), v = crewMarks(), row = v && v.rows.filter(function (r) { return r.key === ck; })[0];
      if (row && row.fits) { if (S.cm.off[ck]) delete S.cm.off[ck]; else S.cm.off[ck] = true; S.cm.foot = null; S.cm.done = false; render(); }
    }
    else if (a === 'mk-toggle' && S.mode === 'marks' && S.mk) {
      var k = markKey(attr(n, 'data-thing'), attr(n, 'data-target'));
      if (S.mk.set[k]) delete S.mk.set[k]; else S.mk.set[k] = [attr(n, 'data-thing'), attr(n, 'data-target')];
      S.mk.foot = null; render();
    } else if (ed && S.mode === 'edit') {
      var l = key != null ? lineByKey(key) : null, it = key != null ? itemByKey(key) : null, s = key != null ? srcByKey(key) : null;
      if (a === 'suggest') suggest(key);
      else if (a === 'src-add') { var nk = nextSourceKey(ed); if (nk) { ed.sources.push(blankSource(ed)); render(); } }
      else if (a === 'src-rm' && s && ed.sources.length > 1 && !usedBy(ed, key)) { ed.sources.splice(ed.sources.indexOf(s), 1); render(); }
      else if (a === 'src-repaste' && s) { s.paste = ''; s.sha256 = null; render(); }
      else if (a === 'ln-add') { if (ed.lines.length < MAX_LINES) { ed.lines.push(blankLine(ed.sources[0].key)); ed.foot = null; render(); } }
      else if (a === 'it-add') { if (ed.items.length < MAX_ITEMS) { ed.items.push(blankItem(ed.sources[0].key)); ed.foot = null; render(); } }
      else if (a === 'ln-kind' && l && App.switchOn('research') && kindOk(attr(n, 'data-kind'))) { l.kind = l.kind === attr(n, 'data-kind') ? '' : attr(n, 'data-kind'); ed.foot = null; render(); }
      else if (a === 'ln-rm' && l) { ed.lines.splice(ed.lines.indexOf(l), 1); ed.foot = null; render(); }
      else if (a === 'it-rm' && it) { ed.items.splice(ed.items.indexOf(it), 1); ed.foot = null; render(); }
      else if (a === 'ln-up' && l) { move(ed.lines, l, -1); render(); }
      else if (a === 'ln-down' && l) { move(ed.lines, l, 1); render(); }
      else if (a === 'it-up' && it) { move(ed.items, it, -1); render(); }
      else if (a === 'it-down' && it) { move(ed.items, it, 1); render(); }
    }
  }

  function onInput(e) {
    if (!S || !S.ed || S.mode !== 'edit') return;
    var t = e.target, f = t && t.getAttribute ? t.getAttribute('data-f') : null;
    if (f == null) return;
    var ed = S.ed, i = f.indexOf(':'), name = i < 0 ? f : f.slice(0, i), key = i < 0 ? null : f.slice(i + 1);
    var v = t.value == null ? '' : String(t.value), l = key != null ? lineByKey(key) : null, it = key != null ? itemByKey(key) : null, s = key != null ? srcByKey(key) : null;
    if (name === 'name') ed.name = oneLine(v);
    else if (name === 'words') { var w = oneLine(v); if (normal(w) !== normal(ed.words)) ed.utc = ''; ed.words = w; }   // the old UTC time is not the new words'
    else if (name === 'utc') ed.utc = oneLine(v);
    else if (name === 'paste' && s) s.paste = v;
    else if (name === 'address' && s) s.address = oneLine(v);
    else if (name === 'read' && s) s.read = oneLine(v).trim();
    else if (name === 'lwords' && l) l.words = oneLine(v);
    else if (name === 'lname' && l) l.name = oneLine(v);
    else if (name === 'lpoints' && l) l.points = oneLine(v);
    else if (name === 'lsource' && l) l.source = v;
    else if (name === 'iwords' && it) it.words = oneLine(v);
    else if (name === 'isource' && it) it.source = v;
    else return;
    ed.foot = null;
    render();
  }

  function onKey(e) {
    if (!S || e.key !== 'Escape') return;
    if (S.mode === 'edit' || S.mode === 'marks') leave();
    else if (S.mode === 'review' || S.mode === 'marks-review') back();
  }

  var def = {
    built: true, nav: 'event',
    topbar: function () {
      var b = '';
      if (S && S.mode === 'read' && ev()) {
        b = '<span class="btn" data-ev="marks">' + ico(ICON.pencil) + 'Mark what answers what</span><span class="btn" data-ev="edit">' + ico(ICON.pencil) + 'Correct the event</span>';
      }
      return CRUMB + b + U.topRight('Search');
    },
    mount: function (el, ctx) {
      S = fresh();
      S.ctx = ctx;
      startWatch(ctx.ver && ctx.ver.idea_id ? ctx.ver.idea_id : null);
      var mounted = S;
      App.get('/api/assistant').then(function (a) { if (S === mounted) { S.key = !!a && (a.source === 'key' || a.source === 'claude'); render(); } }, function () { /* no suggest button */ });
      listeners = [['click', onClick], ['input', onInput], ['keydown', onKey], ['pointerdown', onPointer], ['keydown', onAnyKey]];
      listeners.forEach(function (l) { document.addEventListener(l[0], l[1]); });
    },
    draw: function (el, ctx) {
      if (!S) return;
      S.ctx = ctx;
      var idea = ctx.ver && ctx.ver.idea_id ? ctx.ver.idea_id : null;
      if (idea && idea !== S.idea) startWatch(idea);
      if (App.switchOn('research') && !S.rw) {   // the research answer is read only while the switch is on
        var owner = S;
        S.rw = App.watch('/api/research', EVERY_MS, function (j) { if (S === owner) S.research = j; });
        S.research = S.rw.last();
        S.qw = App.watch('/api/queue', EVERY_MS, function (j) { if (S === owner) S.queue = j; });
        S.queue = S.qw.last();
      }
      var out = html();
      if (el._html === out) { syncTimer(el); attachSection(el, ctx); revealSection(el, ctx); return; }
      var keep = S.sec && App.demoSection ? App.demoSection.keep() : null;
      var cols = ['.ev-wrap', '.ev-side'], scrolls = cols.map(function (c) { var b = el.querySelector ? el.querySelector(c) : null; return b ? b.scrollTop : 0; });
      var a = typeof document !== 'undefined' ? document.activeElement : null;
      var key = a && a.getAttribute ? a.getAttribute('data-f') : null, s0, s1;
      if (key != null) { s0 = a.selectionStart; s1 = a.selectionEnd; }
      App.keepJudgeFocus(el, function () { U.setHtml(el, out); });
      attachSection(el, ctx);
      if (keep) keep();
      cols.forEach(function (c, i) {   // a redraw keeps each column's scroll position
        var again = el.querySelector ? el.querySelector(c) : null;
        if (again && scrolls[i]) again.scrollTop = scrolls[i];
      });
      if (key != null && el.querySelector) {
        var n = el.querySelector('[data-f="' + key + '"]');
        if (n) { n.focus(); try { n.setSelectionRange(s0, s1); } catch (e2) { /* not a text field */ } }
      }
      stopTimer();   // a redraw makes a new timer node: the old tick ends and a new one starts on it
      syncTimer(el);
      revealSection(el, ctx);
    },
    unmount: function () {
      (listeners || []).forEach(function (l) { document.removeEventListener(l[0], l[1]); });
      listeners = null;
      pointerMode(false);
      stopTimer();
      if (S && S.watch) S.watch.stop();
      if (S && S.rw) S.rw.stop();
      if (S && S.sec && App.demoSection) App.demoSection.unmount();
      if (S && S.qw) S.qw.stop();
      S = null;
    },
    // the plain functions, so tests can call them
    state: function () { return S; },
    countdownText: countdownText,
    payload: function () { return S && S.ed ? payload() : null; },
    found: found, pointsIn: pointsIn, cleanItem: cleanItem, markList: function () { return S && S.mk ? markList() : null; }
  };
  App.screen('event', def);
})();
